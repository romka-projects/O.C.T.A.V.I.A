"""
actions/session_briefing.py — Briefing "Cosa è cambiato" su richiesta per O.C.T.A.V.I.A.

Aggrega su richiesta esplicita dell'utente ("Aggiornami", "Cosa è cambiato?", "Da dove ripartiamo?"):
1. Tempo trascorso offline e file `.py` modificati (`core/system_awareness.py`).
2. Stato dell'Active Workspace (`memory/memory_manager.py`).
3. Eventuali errori recenti dai log di sistema (`core/diagnostics.py`).
4. Scadenze di ripasso SM-2 universitarie (`core/spaced_repetition.py`) e tattiche S.T.R.A.T.O.S. (`memory/stratos_tracker.py`).

Non genera mai saluti ripetitivi all'avvio: interviene solo quando invocato esplicitamente.
"""
from __future__ import annotations

from typing import Any


def _field(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def build_session_briefing(
    *,
    awareness_tracker: Any = None,
    memory_data: dict[str, Any] | None = None,
    srs_engine: Any = None,
    blunders_file: Any = None,
    errors_log_path: Any = None,
) -> dict[str, Any]:
    """Raccoglie i dati aggregati di rientro e costruisce scheda HUD + sintesi vocale."""
    # 1. Consapevolezza temporale & diff codice sorgente
    boot_report: Any = {}
    try:
        tracker = awareness_tracker
        if tracker is None:
            from core.system_awareness import get_default_tracker
            tracker = get_default_tracker()
        if tracker is not None:
            boot_report = tracker.get_boot_report() or {}
    except Exception:
        boot_report = {}

    downtime_human = str(_field(boot_report, "downtime_human", "") or "").strip()
    added_files = list(_field(boot_report, "added_files", ()) or ())
    modified_files = list(_field(boot_report, "modified_files", ()) or ())
    removed_files = list(_field(boot_report, "removed_files", ()) or ())
    total_code_changes = len(added_files) + len(modified_files) + len(removed_files)

    # 2. Active Workspace State
    ws: dict[str, Any] = {}
    try:
        mem = memory_data
        if mem is None:
            from memory.memory_manager import load_memory
            mem = load_memory()
        if isinstance(mem, dict):
            raw_ws = mem.get("workspace_state")
            if isinstance(raw_ws, dict):
                ws = raw_ws
            elif isinstance(mem.get("projects"), dict) and isinstance(mem["projects"].get("active_workspace_state"), dict):
                ws = mem["projects"]["active_workspace_state"]
    except Exception:
        ws = {}

    active_project = str(ws.get("active_project") or "").strip()
    last_task = str(ws.get("last_task") or "").strip()
    next_step = str(ws.get("next_step") or "").strip()
    ws_summary = str(ws.get("summary") or "").strip()

    # 3. Diagnostica errori recenti (lettura locale istantanea senza chiamate LLM)
    diag_summary = "Nessun errore critico recente."
    has_recent_error = False
    try:
        from core.diagnostics import read_recent_errors
        entries = (
            read_recent_errors(limit=1, log_path=errors_log_path)
            if errors_log_path
            else read_recent_errors(limit=1)
        )
        if entries:
            last_err = entries[-1]
            has_recent_error = True
            err_lvl = last_err.get("level") or "ERROR"
            err_src = last_err.get("source") or "octavia"
            err_msg = str(last_err.get("message") or "")[:120]
            diag_summary = f"[{err_lvl}] {err_src}: {err_msg}"
    except Exception:
        pass

    # 4. Scadenze SM-2 universitarie
    srs_due_count = 0
    srs_titles: list[str] = []
    try:
        eng = srs_engine
        if eng is None:
            from core.spaced_repetition import SpacedRepetitionEngine
            eng = SpacedRepetitionEngine()
        due_items = eng.get_due_items() or []
        srs_due_count = len(due_items)
        srs_titles = [str(getattr(it, "title", "") or getattr(it, "subject", "")) for it in due_items[:3]]
    except Exception:
        pass

    # 5. Blunder S.T.R.A.T.O.S. in scadenza SM-2
    stratos_due = 0
    stratos_total = 0
    try:
        from memory.stratos_tracker import get_blunder_sm2_stats
        st = get_blunder_sm2_stats(blunders_file=blunders_file)
        stratos_due = int(st.get("due_today", 0))
        stratos_total = int(st.get("total", 0))
    except Exception:
        pass

    # Costruzione scheda HUD leggibile
    lines = ["=== BRIEFING DI RIENTRO ===", ""]
    lines.append("1. ATTIVITÀ OFFLINE & CODICE:")
    lines.append(f"   - Tempo trascorso offline: {downtime_human or 'prima sessione registrata'}")
    if total_code_changes > 0:
        changed_preview = ", ".join((modified_files + added_files)[:5])
        lines.append(
            f"   - Modifiche sorgenti: {len(modified_files)} modificati, "
            f"{len(added_files)} aggiunti, {len(removed_files)} rimossi ({changed_preview})"
        )
    else:
        lines.append("   - Modifiche sorgenti: nessuna modifica rilevata dall'ultima sessione.")

    lines.append("")
    lines.append("2. ACTIVE WORKSPACE:")
    if active_project or last_task or next_step or ws_summary:
        if active_project:
            lines.append(f"   - Progetto attivo: {active_project}")
        if last_task:
            lines.append(f"   - Ultimo task: {last_task}")
        if next_step:
            lines.append(f"   - Prossimo passo: {next_step}")
        if ws_summary:
            lines.append(f"   - Sintesi: {ws_summary}")
    else:
        lines.append("   - Nessun contesto workspace salvato di recente.")

    lines.append("")
    lines.append("3. STATO SISTEMA & DIAGNOSTICA:")
    lines.append(f"   - {diag_summary}")

    lines.append("")
    lines.append("4. SCADENZE SM-2 (STUDIO & SCACCHI):")
    if srs_due_count > 0:
        preview = ", ".join(t for t in srs_titles if t)
        lines.append(f"   - Ripassi studio in scadenza oggi: {srs_due_count}" + (f" ({preview})" if preview else ""))
    else:
        lines.append("   - Ripassi studio in scadenza oggi: 0.")
    lines.append(f"   - Puzzle tattici S.T.R.A.T.O.S. in scadenza oggi: {stratos_due} (su {stratos_total} archiviati).")

    hud_report = "\n".join(lines)

    # Sintesi vocale compatta (2-3 frasi naturali)
    voice_parts: list[str] = []
    if downtime_human:
        if total_code_changes > 0:
            voice_parts.append(
                f"Dall'ultima sessione sono passati {downtime_human} e risultano {total_code_changes} file di codice aggiornati."
            )
        else:
            voice_parts.append(f"Dall'ultima sessione sono passati {downtime_human}, senza modifiche al codice.")
    elif total_code_changes > 0:
        voice_parts.append(f"Risultano {total_code_changes} file di codice aggiornati.")

    if active_project or next_step:
        ws_bit = f"Sul workspace attivo ({active_project or 'progetto corrente'})"
        if next_step:
            ws_bit += f" il prossimo passo segnato è: {next_step}."
        else:
            ws_bit += f" eri fermo su: {last_task or ws_summary}."
        voice_parts.append(ws_bit)

    due_bits: list[str] = []
    if srs_due_count > 0:
        due_bits.append(f"{srs_due_count} ripassi di studio")
    if stratos_due > 0:
        due_bits.append(f"{stratos_due} puzzle scacchistici")
    if due_bits:
        voice_parts.append(f"Oggi hai in scadenza {' e '.join(due_bits)}.")
    elif has_recent_error:
        voice_parts.append(f"Nota diagnostica: {diag_summary}.")

    if not voice_parts:
        voice_parts.append("Tutto in ordine: nessun errore recente e nessuna scadenza arretrata.")

    return {
        "downtime_human": downtime_human,
        "code_changes": total_code_changes,
        "active_project": active_project,
        "next_step": next_step,
        "has_recent_error": has_recent_error,
        "srs_due_count": srs_due_count,
        "stratos_due_count": stratos_due,
        "hud_report": hud_report,
        "voice_summary": " ".join(voice_parts),
    }


def session_briefing(parameters: dict | None = None, player=None, **_kwargs) -> str:
    """Handler tool `session_briefing`: mostra la scheda HUD e restituisce la sintesi vocale."""
    brief = build_session_briefing()
    if player is not None and hasattr(player, "show_content"):
        try:
            player.show_content("BRIEFING DI RIENTRO", brief["hud_report"])
        except Exception:
            pass
    if player is not None and hasattr(player, "write_log"):
        try:
            player.write_log("SYS: Briefing di rientro generato e mostrato nel pannello contenuti.")
        except Exception:
            pass
    return brief["voice_summary"]


TOOL = {
    "name": "session_briefing",
    "description": (
        "Genera un briefing 'Cosa è cambiato' su richiesta esplicita dell'utente ('Aggiornami', "
        "'Cosa è cambiato?', 'Da dove ripartiamo?'), aggregando tempo offline, modifiche al codice, "
        "Active Workspace, diagnostica errori e scadenze SM-2 di studio e scacchi."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {},
        "required": [],
    },
    "handler": session_briefing,
    "permissions": ["fs_read", "ui"],
}

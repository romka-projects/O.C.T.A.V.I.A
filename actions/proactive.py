"""
ProactiveEngine 2.1 — Iniziativa controllata e non-disturbante in stile J.A.R.V.I.S.
Distingue rigorosamente tra notifiche CRITICHE (allarmi hardware, scadenze imminenti)
e notifiche INFORMATIVE/OPPORTUNITÀ (check-in, suggerimenti non urgenti, monitor).
Le notifiche informative non interrompono mai l'utente a voce mentre lavora: vengono
registrate silenziosamente nel log UI e accodate in `pending_notes` per essere
menzionate brevemente solo al termine della prossima risposta richiesta dall'utente.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime
from typing import Callable


CRITICAL_KEYWORDS = (
    "[system_alert]",
    "temperatura critica",
    "cpu oltre",
    "ram oltre",
    "memoria esaurita",
    "surriscaldamento",
    "scadenza imminente",
    "urgente",
    "allarme",
    "critical",
)


class ProactiveEngine:
    """
    Gestisce la proattività di Octavia con filtro anti-interruzione:
      - Notifiche CRITICHE (CRITICAL): allarmi hardware CPU/RAM/Temp oltre soglia
        o scadenze imminenti -> consentono notifica vocale immediata.
      - Notifiche INFORMATIVE (INFO): check-in periodici, suggerimenti di pausa,
        curiosità o spunti -> registrate silenziosamente nel log UI e messe in coda
        in `pending_notes` per essere citate brevemente alla fine della prossima
        risposta quando è l'utente a rivolgere la parola a Octavia.
    """

    def __init__(
        self,
        min_silence_secs: int = 900,
        check_cooldown: int = 1200,
        max_pending_notes: int = 5,
    ):
        self.min_silence_secs = min_silence_secs
        self.check_cooldown = check_cooldown
        self.max_pending_notes = max_pending_notes
        self._last_triggered = 0.0
        self._rotation = 0
        self._lock = threading.Lock()
        self.pending_notes: list[str] = []
        self.focus_quiet_mode: bool = False
        _register_active_engine(self)

    def set_focus_quiet_mode(self, active: bool) -> bool:
        """Attiva o disattiva la coda silenziosa Focus Autopilot (sopprime interruzioni non critiche)."""
        with self._lock:
            self.focus_quiet_mode = bool(active)
            return self.focus_quiet_mode

    def flush_deferred_notes(self) -> list[str]:
        """Estrae e svuota tutte le note accodate durante la sessione focus."""
        with self._lock:
            notes = list(self.pending_notes)
            self.pending_notes.clear()
            return notes

    # ── Classificazione notifiche (Critiche vs Informative) ──────────────────

    def classify_notification(self, text: str, severity: str = "info") -> str:
        """
        Restituisce 'CRITICAL' per allarmi hardware / scadenze imminenti,
        oppure 'INFO' per check-in, opportunità e suggerimenti non urgenti.
        """
        try:
            if str(severity or "").strip().upper() == "CRITICAL":
                return "CRITICAL"
            low = str(text or "").lower()
            if any(k in low for k in CRITICAL_KEYWORDS):
                return "CRITICAL"
        except Exception:
            pass
        return "INFO"

    def is_critical(self, text: str, severity: str = "info") -> bool:
        return self.classify_notification(text, severity) == "CRITICAL"

    # ── Gestione coda silenziosa `pending_notes` ─────────────────────────────

    def enqueue_note(
        self,
        note: str,
        ui_log_cb: Callable[[str], None] | None = None,
    ) -> None:
        """
        Accoda una notifica informativa senza interrompere l'utente a voce
        e la registra silenziosamente nel log della UI.
        """
        try:
            clean = (note or "").strip()
            if not clean:
                return
            with self._lock:
                if clean not in self.pending_notes:
                    self.pending_notes.append(clean)
                    if len(self.pending_notes) > self.max_pending_notes:
                        self.pending_notes = self.pending_notes[-self.max_pending_notes :]
            if ui_log_cb:
                try:
                    ui_log_cb(f"SYS: [NOTA PROATTIVA IN CODA] {clean}")
                except Exception:
                    pass
        except Exception as e:
            print(f"[Proactive] ⚠️ Errore accodamento nota: {e}")

    def has_pending_notes(self) -> bool:
        with self._lock:
            return bool(self.pending_notes)

    def pop_pending_notes(self) -> list[str]:
        """Estrae e svuota tutte le note informative in attesa."""
        try:
            with self._lock:
                items = list(self.pending_notes)
                self.pending_notes.clear()
                return items
        except Exception:
            return []

    def consume_pending_context(self, suppress_in_chess: bool = False) -> str:
        """
        Se ci sono note informative in coda, le estrae e restituisce un suffisso
        contestuale da allegare al turno dell'utente affinché Octavia le menzioni
        brevemente in chiusura della sua risposta. Deduplica ed evita cicli ridondanti.
        Se suppress_in_chess è True, non consuma né inietta note per non distrarre la partita.
        """
        if suppress_in_chess:
            return ""
        notes = self.pop_pending_notes()
        if not notes:
            return ""
        last_emitted = getattr(self, "_last_emitted_note", "")
        unique = []
        for n in notes:
            if n != last_emitted and n not in unique:
                unique.append(n)
        if not unique:
            return ""
        self._last_emitted_note = unique[-1]
        joined = " | ".join(unique)
        return (
            f"\n\n[NOTE INFORMATIVE IN CODA: {joined} — "
            f"Rispondi prima alla richiesta dell'utente; solo in chiusura aggiungi "
            f"un cenno telegrafico di mezza frase su questa nota, se pertinente.]"
        )

    # ── Trigger gate ─────────────────────────────────────────────────────────

    def should_trigger(self, last_user_speech: float, is_chess_active: bool = False) -> bool:
        if is_chess_active:
            return False
        now = time.monotonic()
        return (
            (now - last_user_speech) >= self.min_silence_secs
            and (now - self._last_triggered) >= self.check_cooldown
        )

    def mark_triggered(self) -> None:
        self._last_triggered = time.monotonic()
        self._rotation += 1

    # ── Costruzione nota silenziosa / prompt ─────────────────────────────────

    def build_silent_note(
        self,
        memory: dict | None = None,
        monitors: list[str] | None = None,
        recent_turns: list[str] | None = None,
    ) -> str:
        """
        Costruisce una breve nota informativa contestuale in italiano da registrare
        nel log UI e accodare in `pending_notes` senza attivare il sintetizzatore vocale.
        """
        try:
            from memory.memory_manager import get_workspace_state

            now = datetime.now()
            hour = now.hour
            time_str = now.strftime("%H:%M")
            ws = get_workspace_state(memory)
            active_proj = ws.get("active_project") or ""
            next_step = ws.get("next_step") or ""

            focus_index = self._rotation % 3
            if focus_index == 0 and (active_proj or next_step):
                target = f"progetto '{active_proj}'" if active_proj else "task corrente"
                step_info = f" (prossimo step: {next_step})" if next_step else ""
                candidate = f"Promemoria operativo [{time_str}]: {target}{step_info}."
                if candidate == getattr(self, "_last_silent_note", ""):
                    return f"Check-in operativo ({time_str}): monitoraggio attivo."
                self._last_silent_note = candidate
                return candidate
            if focus_index == 1 or hour >= 23 or hour < 5:
                if hour >= 23 or hour < 5:
                    return f"Check-in orario notturno ({time_str}): consigliata una pausa o chiusura sessione."
                return f"Check-in operativo ({time_str}): sessione prolungata in silenzio, verificare se serve una pausa."
            if monitors:
                return f" Argomenti monitorati attivi ({', '.join(monitors[:3])}).".strip()
            return f"Check-in silenzioso ({time_str}): in attesa di istruzioni operative."
        except Exception as e:
            print(f"[Proactive] ⚠️ Errore creazione nota silenziosa: {e}")
            return "Check-in operativo in coda."

    def build_prompt(
        self,
        memory: dict,
        monitors: list[str] | None = None,
        recent_turns: list[str] | None = None,
    ) -> str:
        """
        Costruisce uno snapshot di contesto per Gemini in lingua italiana.
        """
        try:
            from memory.memory_manager import format_memory_for_prompt

            now = datetime.now()
            hour = now.hour
            time_str = now.strftime("%d/%m/%Y — %H:%M")

            if 6 <= hour < 12:
                period = "mattina"
            elif 12 <= hour < 18:
                period = "pomeriggio"
            elif 18 <= hour < 23:
                period = "sera"
            else:
                period = "notte fonda"

            mem_str = format_memory_for_prompt(memory) or "(nessun dato in memoria)"

            focus_index = self._rotation % 3
            if focus_index == 0:
                focus = (
                    "Concentrati sui progetti attivi o sullo stato dell'area di lavoro in memoria. "
                    "Offri un suggerimento pratico e sintetico."
                )
            elif focus_index == 1:
                focus = (
                    "Concentrati sull'orario e sulla gestione del focus di Romano. "
                    "Un richiamo asciutto in stile J.A.R.V.I.S. per una pausa rapida se opportuno."
                )
            else:
                focus = (
                    "Concentrati su un dettaglio tecnico o operativo utile in base al contesto recente."
                )

            monitor_ctx = ""
            if monitors:
                monitor_ctx = (
                    f"\nArgomenti monitorati: {', '.join(monitors[:4])}."
                )

            # In sessioni continue e con session_resumption / sliding-window attivo,
            # non reinseriamo i vecchi buffer di conversazione nel prompt per evitare loop di contesto.
            return "\n".join([
                "[PROACTIVE_CHECK] Verifica proattiva discreta.",
                f"Orario attuale: {time_str} ({period})",
                "",
                "Contesto in memoria:",
                mem_str,
                monitor_ctx,
                "",
                "Compito:",
                focus,
                "",
                "Regole:",
                "- Parla esclusivamente in italiano.",
                "- Massimo 1 frase breve, asciutta e operativa in stile J.A.R.V.I.S.",
                "- NON menzionare mai il tag [PROACTIVE_CHECK].",
                "- NON chiamare alcuno strumento.",
                "- Se non c'è nulla di realmente utile o urgente, resta in silenzio.",
            ])
        except Exception as e:
            print(f"[Proactive] ⚠️ Errore build_prompt: {e}")
            return ""


# ── Registry globale Focus Autopilot (coda silenziosa) ───────────────────────

_GLOBAL_PROACTIVE_LOCK = threading.Lock()
_ACTIVE_PROACTIVE_ENGINE: ProactiveEngine | None = None
_GLOBAL_FOCUS_QUIET_MODE: bool = False


def _register_active_engine(engine: ProactiveEngine) -> None:
    global _ACTIVE_PROACTIVE_ENGINE
    with _GLOBAL_PROACTIVE_LOCK:
        _ACTIVE_PROACTIVE_ENGINE = engine
        engine.focus_quiet_mode = _GLOBAL_FOCUS_QUIET_MODE


def set_global_focus_quiet_mode(active: bool) -> bool:
    """Attiva o disattiva la modalità silenziosa Focus Autopilot sull'istanza ProactiveEngine attiva."""
    global _GLOBAL_FOCUS_QUIET_MODE
    with _GLOBAL_PROACTIVE_LOCK:
        _GLOBAL_FOCUS_QUIET_MODE = bool(active)
        if _ACTIVE_PROACTIVE_ENGINE is not None:
            _ACTIVE_PROACTIVE_ENGINE.set_focus_quiet_mode(_GLOBAL_FOCUS_QUIET_MODE)
        return _GLOBAL_FOCUS_QUIET_MODE


def is_global_focus_quiet_mode() -> bool:
    with _GLOBAL_PROACTIVE_LOCK:
        return _GLOBAL_FOCUS_QUIET_MODE


def flush_global_pending_notes() -> list[str]:
    """Estrae tutte le note accodate nell'istanza attiva di ProactiveEngine."""
    with _GLOBAL_PROACTIVE_LOCK:
        eng = _ACTIVE_PROACTIVE_ENGINE
    if eng is None:
        return []
    return eng.flush_deferred_notes()


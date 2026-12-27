"""
core/diagnostics.py — Modulo di Auto-Diagnosi e Telemetria Interna per O.C.T.A.V.I.A.

Collegato al sistema di logging strutturato (`core/logger.py` e `logs/errors.log`):
- `get_system_health()`: stato connessione API, microfono/TTS, numero di plugin/azioni attivi,
  memoria RSS del processo e ultimi 3 errori registrati.
- `diagnose_last_error()`: legge l'ultimo errore/traceback da `logs/errors.log` e lo invia
  al core LLM (con fallback locale offline) per produrre causa radice e fix consigliata.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Callable, Optional

from core.logger import get_errors_log_path, get_logger

logger = get_logger("octavia.core")

# Pattern del formato di core/logger.py:
# [2026-12-04 21:30:00] [ERROR   ] [octavia.core] [MainThread] Messaggio...
_LOG_ENTRY_RE = re.compile(
    r"^\[(?P<timestamp>\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})\]\s+"
    r"\[(?P<level>[A-Z]+)\s*\]\s+"
    r"\[(?P<logger>[^\]]+)\]\s+"
    r"(?:\[(?P<thread>[^\]]+)\]\s+)?"
    r"(?P<message>.*)$"
)


def read_recent_errors(
    log_path: Optional[Path | str] = None,
    *,
    limit: int = 3,
) -> list[dict[str, str]]:
    """
    Legge gli ultimi `limit` blocchi di errore (inclusi traceback multilinea) da `logs/errors.log`.
    Restituisce una lista di dizionari dal più vecchio al più recente (ultimo = errore più recente).
    """
    target = Path(log_path) if log_path is not None else get_errors_log_path()
    if not target.exists():
        return []

    try:
        raw_text = target.read_text(encoding="utf-8", errors="replace")
    except Exception as exc:
        logger.warning("Impossibile leggere %s: %s", target, exc)
        return []

    entries: list[dict[str, str]] = []
    current: Optional[dict[str, Any]] = None

    for line in raw_text.splitlines():
        m = _LOG_ENTRY_RE.match(line)
        if m:
            if current is not None:
                entries.append({
                    "timestamp": current["timestamp"],
                    "level": current["level"],
                    "logger": current["logger"],
                    "message": "\n".join(current["lines"]).strip(),
                    "raw": "\n".join(current["raw_lines"]).strip(),
                })
            current = {
                "timestamp": m.group("timestamp").strip(),
                "level": m.group("level").strip(),
                "logger": m.group("logger").strip(),
                "lines": [m.group("message")],
                "raw_lines": [line],
            }
        elif current is not None:
            current["lines"].append(line)
            current["raw_lines"].append(line)
        elif line.strip():
            # Fallback per righe di traceback non prefissate
            current = {
                "timestamp": "",
                "level": "ERROR",
                "logger": "octavia",
                "lines": [line],
                "raw_lines": [line],
            }

    if current is not None:
        entries.append({
            "timestamp": current["timestamp"],
            "level": current["level"],
            "logger": current["logger"],
            "message": "\n".join(current["lines"]).strip(),
            "raw": "\n".join(current["raw_lines"]).strip(),
        })

    if limit <= 0:
        return []
    return entries[-limit:]


def _process_memory_mb() -> float:
    try:
        import psutil

        rss = psutil.Process(os.getpid()).memory_info().rss
        return round(rss / (1024 * 1024), 2)
    except Exception:
        return 0.0


def _check_api_status(engine: Any = None) -> dict[str, Any]:
    key_configured = False
    try:
        from core import gemini

        key_configured = bool(gemini.api_key())
    except Exception:
        pass
    live_connected = bool(getattr(engine, "session", None) is not None) if engine is not None else False
    return {
        "api_key_configured": key_configured,
        "live_session_connected": live_connected,
        "ok": key_configured,
    }


def _check_audio_tts_status(engine: Any = None) -> dict[str, Any]:
    mic_status = "ready"
    muted = False
    if engine is not None:
        state = getattr(engine, "state", None)
        muted = bool(getattr(state, "muted", False))
        mic_status = "muted" if muted else "listening"

    tts_available = False
    tts_speaking = False
    try:
        import edge_voice_manager as evm

        tts_available = bool(getattr(evm, "EDGE_TTS_AVAILABLE", False))
        inst = getattr(evm, "_instance", None)
        if inst is not None and callable(getattr(inst, "is_speaking", None)):
            tts_speaking = bool(inst.is_speaking())
    except Exception:
        pass

    return {
        "microphone": mic_status,
        "muted": muted,
        "tts_available": tts_available,
        "tts_speaking": tts_speaking,
    }


def get_system_health(
    *,
    engine: Any = None,
    dispatcher: Any = None,
    log_path: Optional[Path | str] = None,
) -> dict[str, Any]:
    """
    Restituisce lo stato di salute complessivo di O.C.T.A.V.I.A.:
    - Connessione API
    - Stato microfono / TTS
    - Numero di plugin e azioni attivi
    - Utilizzo memoria RAM del processo (MB)
    - Ultimi 3 errori registrati in `logs/errors.log`
    """
    disp = dispatcher or getattr(engine, "dispatcher", None)
    active_plugins = 0
    active_actions = 0
    if disp is not None:
        preg = getattr(disp, "plugin_registry", None)
        if preg is not None and hasattr(preg, "get_tool_declarations"):
            active_plugins = len(preg.get_tool_declarations())
        areg = getattr(disp, "action_registry", None)
        if areg is not None and hasattr(areg, "names"):
            active_actions = len(areg.names())

    api_status = _check_api_status(engine)
    audio_status = _check_audio_tts_status(engine)
    mem_mb = _process_memory_mb()
    recent_errors = read_recent_errors(log_path=log_path, limit=3)

    overall = "healthy"
    if not api_status["ok"] or recent_errors:
        overall = "degraded"

    return {
        "status": overall,
        "api": api_status,
        "audio_tts": audio_status,
        "active_plugins": active_plugins,
        "active_actions": active_actions,
        "process_memory_mb": mem_mb,
        "recent_errors": recent_errors,
    }


def _fallback_local_diagnosis(entry: dict[str, str]) -> str:
    """Sintesi diagnostica locale deterministica se l'LLM non è raggiungibile offline."""
    msg = entry.get("message") or entry.get("raw") or "Errore sconosciuto"
    lines = [ln.strip() for ln in msg.splitlines() if ln.strip()]
    tail = lines[-1] if lines else msg[:180]
    src = entry.get("logger") or "octavia"
    return (
        f"Causa Radice (offline): errore intercettato in `{src}` — {tail}\n"
        "Suggerimento: verifica la configurazione/dipendenze del modulo interessato, "
        "correggi la riga segnalata nel traceback ed esegui 'Ricarica i moduli'."
    )


def diagnose_last_error(
    *,
    log_path: Optional[Path | str] = None,
    model_call_fn: Optional[Callable[[str], str]] = None,
) -> dict[str, Any]:
    """
    Legge l'ultimo errore/traceback da `logs/errors.log` e lo passa al core LLM
    per generare una spiegazione chiara del problema e il suggerimento di fix.
    """
    recent = read_recent_errors(log_path=log_path, limit=1)
    if not recent:
        return {
            "ok": True,
            "has_error": False,
            "last_error": None,
            "diagnosis": "Nessun errore registrato in logs/errors.log: tutti i sottosistemi risultano nominali.",
        }

    last = recent[-1]
    prompt = (
        "Sei il modulo di Auto-Diagnosi di O.C.T.A.V.I.A. Analizza questo errore/traceback "
        "estratto da logs/errors.log e rispondi in italiano in modo conciso e strutturato:\n"
        "1) Causa Radice: spiega in 1-2 frasi cosa è andato storto.\n"
        "2) Impatto: quale modulo o funzione è coinvolta.\n"
        "3) Fix Consigliata: azione concreta o correzione di codice immediata.\n\n"
        f"Timestamp: {last.get('timestamp', 'n/d')}\n"
        f"Logger: {last.get('logger', 'octavia')}\n"
        f"Livello: {last.get('level', 'ERROR')}\n"
        f"Dettaglio/Traceback:\n{last.get('raw', last.get('message', ''))[:3000]}"
    )

    diagnosis_text = ""
    try:
        if model_call_fn is not None:
            diagnosis_text = str(model_call_fn(prompt) or "").strip()
        else:
            from core import gemini

            diagnosis_text = gemini.text(prompt, tier=gemini.SMART, timeout_ms=20_000).strip()
    except Exception as exc:
        logger.warning("Diagnosi LLM non disponibile, uso fallback locale: %s", exc)

    if not diagnosis_text:
        diagnosis_text = _fallback_local_diagnosis(last)

    return {
        "ok": True,
        "has_error": True,
        "last_error": last,
        "diagnosis": diagnosis_text,
    }


def format_health_report(health: dict[str, Any]) -> str:
    api = health.get("api") or {}
    audio = health.get("audio_tts") or {}
    errs = health.get("recent_errors") or []
    lines = [
        f"STATO SISTEMA: {str(health.get('status', 'unknown')).upper()}",
        f"- API Gemini: {'configurata' if api.get('api_key_configured') else 'chiave mancante'}"
        + (" (sessione Live attiva)" if api.get("live_session_connected") else ""),
        f"- Microfono: {audio.get('microphone', 'n/d')} | Edge-TTS: {'pronto' if audio.get('tts_available') else 'non disponibile'}",
        f"- Moduli attivi: {health.get('active_plugins', 0)} plugin, {health.get('active_actions', 0)} azioni",
        f"- Memoria processo: {health.get('process_memory_mb', 0.0):.1f} MB",
        f"- Ultimi errori in log: {len(errs)}",
    ]
    for e in errs:
        first_line = (e.get("message") or "").splitlines()[0][:100]
        lines.append(f"  · [{e.get('timestamp', '')}] {e.get('logger', '')}: {first_line}")
    return "\n".join(lines)


def format_diagnosis_report(diag: dict[str, Any]) -> str:
    if not diag.get("has_error"):
        return str(diag.get("diagnosis") or "Nessun errore rilevato.")
    last = diag.get("last_error") or {}
    hdr = f"[AUTO-DIAGNOSI · {last.get('logger', 'octavia')} · {last.get('timestamp', '')}]"
    return f"{hdr}\n{diag.get('diagnosis', '')}"

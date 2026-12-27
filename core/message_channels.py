"""
core/message_channels.py — Smistamento centralizzato dei messaggi di O.C.T.A.V.I.A.
su due canali distinti:
  - channel="chat": dialogo puro tra utente e Octavia (entra nella history conversazionale LLM)
  - channel="notification": feed dedicato ad avvisi proattivi, promemoria, timer Z.O.N.E.,
    monitoraggio sistema, protocolli e diagnostica (NON sporca la history LLM).
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

CHANNEL_CHAT = "chat"
CHANNEL_NOTIFICATION = "notification"

CAT_ZONE = "Z.O.N.E."
CAT_PROACTIVE = "PROACTIVE"
CAT_REMINDER = "REMINDER"
CAT_SYSTEM = "SYSTEM"

VALID_CATEGORIES = (CAT_ZONE, CAT_PROACTIVE, CAT_REMINDER, CAT_SYSTEM)

_CHAT_PREFIXES = (
    "tu:",
    "user:",
    "utente:",
    "octavia:",
    "tavi:",
    "octy:",
    "[telefono]:",
)

_NOTIFICATION_PREFIXES = (
    "sys:",
    "err:",
    "error:",
    "alert:",
    "protocol:",
    "vision:",
    "audio:",
    "music:",
    "proactive:",
    "reminder:",
    "z.o.n.e.:",
    "zone:",
    "[reminder]",
    "[open_app]",
    "[system_alert]",
    "[proactive]",
)


def infer_notification_category(text: str, explicit_category: Optional[str] = None) -> str:
    """Determina la categoria normalizzata (`Z.O.N.E.`, `PROACTIVE`, `REMINDER`, `SYSTEM`)."""
    if explicit_category:
        up = str(explicit_category).strip().upper()
        if up in ("ZONE", "Z.O.N.E", "Z.O.N.E.", "POMODORO", "TIMER"):
            return CAT_ZONE
        if up in ("PROACTIVE", "PROATTIVO", "MONITOR"):
            return CAT_PROACTIVE
        if up in ("REMINDER", "PROMEMORIA"):
            return CAT_REMINDER
        if up in VALID_CATEGORIES:
            return up

    low = str(text or "").lower()
    if any(k in low for k in ("z.o.n.e", "pomodoro", "timer", "sessione di studio")):
        return CAT_ZONE
    if any(k in low for k in ("reminder", "promemoria", "scadut")):
        return CAT_REMINDER
    if any(k in low for k in ("proactiv", "proattiv", "monitor", "allerta", "briefing")):
        return CAT_PROACTIVE
    return CAT_SYSTEM


def classify_message(
    text: str,
    *,
    channel: Optional[str] = None,
    category: Optional[str] = None,
    assistant_name: str = "Octavia",
) -> tuple[str, str]:
    """
    Classifica un messaggio in `(channel, category)`:
    - `("chat", "CHAT")` per la conversazione pura utente <-> assistente
    - `("notification", <categoria>)` per tutti gli avvisi di sistema/timer/promemoria/proattivi.
    """
    if channel is not None:
        ch = str(channel).strip().lower()
        if ch == CHANNEL_CHAT:
            return CHANNEL_CHAT, "CHAT"
        if ch == CHANNEL_NOTIFICATION:
            return CHANNEL_NOTIFICATION, infer_notification_category(text, category)

    stripped = str(text or "").strip()
    low = stripped.lower()

    asst_prefix = f"{str(assistant_name or 'octavia').strip().lower()}:"
    if low.startswith(_CHAT_PREFIXES) or (asst_prefix != ":" and low.startswith(asst_prefix)):
        return CHANNEL_CHAT, "CHAT"

    if low.startswith(_NOTIFICATION_PREFIXES):
        return CHANNEL_NOTIFICATION, infer_notification_category(stripped, category)

    # Default conservativo: se contiene tag di sistema noti va in notification, altrimenti in chat
    if any(tag in low for tag in ("[in corso]", "[completato]", "[errore]", "protocollo ", "hot-reload")):
        return CHANNEL_NOTIFICATION, infer_notification_category(stripped, category)

    return CHANNEL_CHAT, "CHAT"


def strip_notification_prefix(text: str) -> str:
    """Rimuove prefissi tecnici ridondanti (`SYS:`, `ERR:`, `AUDIO:`) per una card più pulita."""
    cleaned = str(text or "").strip()
    for prefix in ("SYS:", "ERR:", "PROTOCOL:", "VISION:", "AUDIO:", "MUSIC:", "PROACTIVE:", "REMINDER:", "Z.O.N.E.:"):
        if cleaned.upper().startswith(prefix):
            return cleaned[len(prefix):].strip()
    return cleaned


def make_notification_record(
    text: str,
    *,
    category: Optional[str] = None,
    ts: Optional[str] = None,
) -> dict:
    """Crea un payload strutturato standard per il canale `notification` (UI + WebSocket + REST)."""
    now = datetime.now()
    iso_ts = ts or now.isoformat(timespec="seconds")
    hhmm = now.strftime("%H:%M")
    cat = infer_notification_category(text, category)
    return {
        "id": uuid.uuid4().hex[:12],
        "type": "notification",
        "channel": CHANNEL_NOTIFICATION,
        "category": cat,
        "text": strip_notification_prefix(text),
        "ts": iso_ts,
        "time": hhmm,
    }


def make_chat_record(
    speaker: str,
    text: str,
    *,
    ts: Optional[str] = None,
) -> dict:
    """Crea un payload strutturato standard per il canale `chat` (dialogo puro)."""
    now = datetime.now()
    iso_ts = ts or now.isoformat(timespec="seconds")
    return {
        "id": uuid.uuid4().hex[:12],
        "type": "log",
        "channel": CHANNEL_CHAT,
        "speaker": str(speaker or "octavia").lower(),
        "text": str(text or "").strip(),
        "ts": iso_ts,
        "time": now.strftime("%H:%M"),
    }

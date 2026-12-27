"""
core/session_state.py — Stato centralizzato, thread-safe e async-safe della sessione O.C.T.A.V.I.A.

Incapsula tutto lo stato di runtime della conversazione e della connessione:
- Stato di veglia/standby (wake word, awake, mute, ultimo parlato utente).
- Modalità attive (es. modalità studio biologia, single-turn context).
- Contesto conversazionale (resume handle, session log con limite single-turn).
- Ciclo di vita della connessione Live (backoff, flag capability, eventi asyncio).
"""
from __future__ import annotations

import asyncio
import threading
import time
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class SessionState:
    """Contenitore thread-safe e async-safe dello stato di sessione di OctaviaEngine."""

    assistant_name: str = "Octavia"
    wake_enabled: bool = False
    awake: bool = True
    muted: bool = False
    wake_sleep_timeout: float = 45.0
    followup_window_seconds: float = 6.0
    followup_active: bool = False
    followup_deadline: float = 0.0

    # Contesto conversazionale e modalità attive
    single_turn_context: bool = True
    resume_handle: Optional[str] = None
    focus_mode: bool = False
    active_protocol: str = ""
    study_mode: bool = False
    study_action: str = ""
    study_topic: str = ""
    session_log: list[str] = field(default_factory=list)
    summary_log: list[str] = field(default_factory=list)
    last_user_speech: float = field(default_factory=time.monotonic)

    # Stato connessione Live e bootstrap
    reconnect_keep: bool = True
    conn_backoff: int = 3
    enhanced_live: bool = True
    tuned_live: bool = True
    briefing_sent: bool = False
    startup_greeting_sent: bool = False

    # Eventi asyncio legati al loop attivo
    reconnect_event: Optional[asyncio.Event] = field(default=None, repr=False)
    turn_done_event: Optional[asyncio.Event] = field(default=None, repr=False)

    # Lock rientrante per sincronizzazione multi-thread (UI Qt, audio, dashboard, loop asyncio)
    _lock: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.wake_enabled:
            self.awake = False

    # ── Veglia, standby, mute e attività utente ─────────────────────────────

    def touch_user_speech(self) -> float:
        """Aggiorna il timestamp monotonic dell'ultima interazione utente."""
        with self._lock:
            now = time.monotonic()
            self.last_user_speech = now
            return now

    def mark_awake(self) -> bool:
        """Imposta lo stato su attivo; restituisce True solo se c'è stata transizione da standby."""
        with self._lock:
            if self.awake:
                return False
            self.awake = True
            self.last_user_speech = time.monotonic()
            return True

    def mark_asleep(self, reason: str = "timeout", force: bool = False) -> bool:
        """
        Imposta lo stato su standby rispettando le regole della wake word.
        Restituisce True solo se c'è stata transizione effettiva ad addormentato.
        """
        with self._lock:
            if not force and not self.wake_enabled and reason in ("timeout", "inattività"):
                return False
            if not self.awake:
                return False
            self.awake = False
            return True

    def set_wake_enabled(self, enabled: bool) -> None:
        with self._lock:
            self.wake_enabled = bool(enabled)

    def set_muted(self, muted: bool) -> None:
        with self._lock:
            self.muted = bool(muted)

    # ── Barge-In e Follow-up Window (Conversazione Continua) ────────────────

    def enter_listening_on_barge_in(self) -> None:
        """Passa istantaneamente la sessione in ascolto diretto a seguito di un Barge-In."""
        with self._lock:
            self.awake = True
            self.followup_active = False
            self.followup_deadline = 0.0
            self.last_user_speech = time.monotonic()

    def open_followup_window(
        self,
        duration_seconds: Optional[float] = None,
        *,
        now: Optional[float] = None,
    ) -> float:
        """
        Apre la finestra di conversazione continua (default 6s) mantenendo l'ascolto diretto
        senza richiedere nuovamente la wake word.
        """
        with self._lock:
            dur = float(duration_seconds if duration_seconds is not None else self.followup_window_seconds)
            dur = max(0.1, dur)
            base = time.monotonic() if now is None else float(now)
            self.awake = True
            self.followup_active = True
            self.followup_deadline = base + dur
            return dur

    def is_followup_active(self, now: Optional[float] = None) -> bool:
        """True se la finestra di follow-up è attiva e non ancora scaduta."""
        with self._lock:
            if not self.followup_active:
                return False
            cur = time.monotonic() if now is None else float(now)
            return cur < self.followup_deadline

    def followup_remaining(self, now: Optional[float] = None) -> float:
        """Restituisce i secondi rimanenti della finestra di follow-up (0.0 se inattiva/scaduta)."""
        with self._lock:
            if not self.followup_active:
                return 0.0
            cur = time.monotonic() if now is None else float(now)
            return max(0.0, self.followup_deadline - cur)

    def consume_followup_speech(self, now: Optional[float] = None) -> bool:
        """
        Registra una nuova domanda pronunciata entro la finestra di follow-up:
        mantiene `awake=True`, aggiorna `last_user_speech` e chiude il timer pendente.
        """
        with self._lock:
            cur = time.monotonic() if now is None else float(now)
            was_active = self.followup_active and cur < self.followup_deadline
            self.followup_active = False
            self.followup_deadline = 0.0
            self.last_user_speech = cur
            if was_active:
                self.awake = True
            return was_active

    def expire_followup_window(self, now: Optional[float] = None) -> bool:
        """
        Verifica la scadenza della finestra di follow-up.
        Restituisce True solo se la finestra era attiva ed è effettivamente scaduta.
        """
        with self._lock:
            if not self.followup_active:
                return False
            cur = time.monotonic() if now is None else float(now)
            if cur < self.followup_deadline:
                return False
            self.followup_active = False
            self.followup_deadline = 0.0
            return True

    def close_followup_window(self) -> None:
        """Chiude esplicitamente la finestra di follow-up."""
        with self._lock:
            self.followup_active = False
            self.followup_deadline = 0.0

    def wake_snapshot(self, *, wake_ready: bool, detector_active: bool) -> dict:
        """Restituisce uno snapshot coerente dello stato wake word per la UI."""
        with self._lock:
            return {
                "enabled": self.wake_enabled,
                "awake": self.awake,
                "installed": wake_ready,
                "ready": wake_ready,
                "active": detector_active,
            }

    # ── Modalità studio e contesto conversazionale ──────────────────────────

    def set_focus_mode(self, active: bool, protocol: str = "") -> None:
        """Attiva o disattiva la modalità Focus e registra l'eventuale protocollo operativo attivo."""
        with self._lock:
            self.focus_mode = bool(active)
            self.active_protocol = str(protocol).strip() if active else ""

    def set_study_mode(self, active: bool, action: str = "", topic: str = "") -> None:
        """Aggiorna lo stato della modalità studio attiva."""
        with self._lock:
            self.study_mode = bool(active)
            self.study_action = action if active else ""
            self.study_topic = topic if active else ""

    def record_user_message(self, text: str) -> None:
        """Aggiunge un turno utente al log di sessione e aggiorna l'attività."""
        with self._lock:
            entry = f"User: {text}"
            self.session_log.append(entry)
            self.summary_log.append(entry)
            if len(self.summary_log) > 40:
                self.summary_log = self.summary_log[-40:]
            self.last_user_speech = time.monotonic()

    def record_assistant_message(self, text: str) -> None:
        """Aggiunge una risposta dell'assistente applicando il cap `single_turn_context`."""
        with self._lock:
            entry = f"{self.assistant_name}: {text}"
            self.session_log.append(entry)
            self.summary_log.append(entry)
            if len(self.summary_log) > 40:
                self.summary_log = self.summary_log[-40:]
            if self.single_turn_context and len(self.session_log) > 2:
                self.session_log = self.session_log[-2:]

    def get_session_log_snapshot(self) -> list[str]:
        """Restituisce una copia thread-safe del log di sessione."""
        with self._lock:
            return list(self.session_log)

    def get_summary_log_snapshot(self) -> list[str]:
        """Restituisce una copia thread-safe della cronologia completa per Active Workspace State."""
        with self._lock:
            return list(self.summary_log)

    def clear_session_log(self) -> None:
        with self._lock:
            self.session_log.clear()
            self.summary_log.clear()

    def update_resume_handle(self, new_handle: Optional[str]) -> bool:
        """
        Aggiorna l'handle di ripristino sessione.
        Restituisce True se questa chiamata attiva il ripristino per la prima volta.
        """
        with self._lock:
            if self.single_turn_context:
                self.resume_handle = None
                return False
            first_time = self.resume_handle is None
            self.resume_handle = new_handle
            return first_time

    def clear_resume_handle(self) -> None:
        with self._lock:
            self.resume_handle = None

    def reset_context(self) -> None:
        """Azzera handle di ripristino, cronologia di sessione e stato studio/focus."""
        with self._lock:
            self.resume_handle = None
            self.session_log.clear()
            self.focus_mode = False
            self.active_protocol = ""
            self.study_mode = False
            self.study_action = ""
            self.study_topic = ""

    def build_user_payload(self, text: str, pending_context: str = "") -> str:
        """Compone il payload testuale da inviare al modello includendo eventuale contesto e direttive single-turn."""
        payload_text = f"{text}{pending_context}" if pending_context else text
        with self._lock:
            if self.single_turn_context:
                return (
                    "[COMANDO ATTUALE — Rispondi esclusivamente a questo comando "
                    f"ignorando qualsiasi residuo o discorso precedente]:\n{payload_text}"
                )
        return payload_text

    # ── Bootstrap e ciclo di vita eventi asyncio ────────────────────────────

    def claim_startup_greeting(self) -> bool:
        """Garantisce atomicamente che il saluto iniziale venga pronunciato una sola volta."""
        with self._lock:
            if self.startup_greeting_sent:
                return False
            self.startup_greeting_sent = True
            return True

    def claim_briefing(self) -> bool:
        """Garantisce atomicamente che il briefing di avvio venga pianificato una sola volta."""
        with self._lock:
            if self.briefing_sent:
                return False
            self.briefing_sent = True
            return True

    def init_reconnect_event(self) -> asyncio.Event:
        """Inizializza l'evento asyncio di riconnessione sul loop corrente."""
        evt = asyncio.Event()
        with self._lock:
            self.reconnect_event = evt
        return evt

    def init_turn_done_event(self) -> asyncio.Event:
        """Inizializza l'evento asyncio di completamento turno sul loop corrente."""
        evt = asyncio.Event()
        with self._lock:
            self.turn_done_event = evt
        return evt

    def signal_reconnect(
        self,
        *,
        keep_context: bool = True,
        loop: Optional[asyncio.AbstractEventLoop] = None,
    ) -> None:
        """Segnala una richiesta di riconnessione in modo thread-safe."""
        with self._lock:
            self.reconnect_keep = keep_context
            evt = self.reconnect_event
        if evt is not None and loop is not None:
            loop.call_soon_threadsafe(evt.set)

    def clear_reconnect(self) -> None:
        with self._lock:
            evt = self.reconnect_event
        if evt is not None:
            evt.clear()

    def mark_turn_started(self) -> None:
        with self._lock:
            evt = self.turn_done_event
        if evt is not None and evt.is_set():
            evt.clear()

    def mark_turn_complete(self) -> None:
        with self._lock:
            evt = self.turn_done_event
        if evt is not None:
            evt.set()

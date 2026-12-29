"""
Orchestratore del Core Engine per Octavia AI.

Integra AudioStreamer, ToolDispatcher, PromptBuilder, BackgroundServices,
SessionState e ResponsePipeline in un loop di connessione live con Gemini.
"""
from __future__ import annotations

import asyncio
import gc
import os
import platform as _platform
import re
import subprocess as _subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

_sys = sys

from core.logger import get_logger, install_global_excepthook, setup_logging

logger = get_logger("core")
_voice_logger = get_logger("voice")
_ui_logger = get_logger("ui")

# Patch per subprocess su Windows
if _platform.system() == "Windows":
    _OrigPopen = _subprocess.Popen

    class _Popen(_OrigPopen):
        def __init__(self, args, **kw):
            kw["creationflags"] = kw.get("creationflags", 0) | _subprocess.CREATE_NO_WINDOW
            kw.pop("startupinfo", None)
            super().__init__(args, **kw)

    _subprocess.Popen = _Popen

# Configurazione UTF-8 per la console
for _stream in ("stdout", "stderr"):
    try:
        _s = getattr(_sys, _stream, None)
        if _s is not None and hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from google import genai
from google.genai import errors, types

_LIVE_NETWORK_ERRORS: tuple[type[BaseException], ...] = (
    ConnectionError,
    TimeoutError,
    asyncio.TimeoutError,
    OSError,
    errors.APIError,
)

try:
    import websockets

    _LIVE_NETWORK_ERRORS = (
        *_LIVE_NETWORK_ERRORS,
        websockets.ConnectionClosed,
    )
except Exception:
    pass

from core import audio_devices
from core import confirm as confirm_gate
from core import gemini as _gemini
from core.audio_io import (
    RECEIVE_SAMPLE_RATE,
    SEND_SAMPLE_RATE,
    AudioStreamer,
)
from core.background_services import BackgroundServices
from core.prompt_builder import (
    LIVE_MODEL,
    WAKE_SLEEP_TIMEOUT,
    PromptBuilder,
    get_api_key,
    get_base_dir,
)
from core.model_router import model_router
from core.remote_approval import remote_approval
from core.response_pipeline import ResponsePipeline
from core.schedule_runner import ScheduleRunner
from core.session_state import SessionState
from core.study_biologia import StudyBiologiaManager
from core.system_awareness import get_default_tracker
from core.tool_dispatcher import ToolDispatcher
from core.trace_recorder import trace_recorder
from core.wake_word import (
    WakeWordDetector,
    install_and_download as wake_install,
    is_ready as wake_is_ready,
)
from memory.config_manager import (
    get_assistant_name,
    get_push_to_talk_enabled,
    get_wake_word_enabled,
    load_api_keys,
    save_wake_word_enabled,
)
from memory.memory_manager import set_trim_notifier
from ui import OctaviaUI


class _ReconnectSignal(Exception):
    def __init__(self, keep_context: bool = True):
        self.keep_context = keep_context
        super().__init__(f"reconnect(keep_context={keep_context})")


def _is_reconnect_signal(exc: BaseException) -> bool:
    if isinstance(exc, _ReconnectSignal):
        return True
    if isinstance(exc, BaseExceptionGroup):
        return any(_is_reconnect_signal(sub) for sub in exc.exceptions)
    return False


def _keep_context_of(exc: BaseException) -> bool:
    if isinstance(exc, _ReconnectSignal):
        return exc.keep_context
    if isinstance(exc, BaseExceptionGroup):
        for sub in exc.exceptions:
            if _is_reconnect_signal(sub):
                return _keep_context_of(sub)
    return True


def _unwrap_exception(exc: BaseException) -> BaseException:
    """Estrae l'eccezione radice più specifica da un eventuale ExceptionGroup."""
    if isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        return _unwrap_exception(exc.exceptions[0])
    return exc


class OctaviaEngine:
    """Orchestratore di runtime centrale tra Gemini Live, UI, Audio, Stato e Pipeline risposte."""

    def __init__(self, ui: OctaviaUI):
        self.ui = ui
        self.session: Any = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._dashboard = None
        self._wake_detector: WakeWordDetector | None = None

        wake_enabled = get_wake_word_enabled()
        followup_sec = float(load_api_keys().get("followup_window_seconds", 6.0) or 6.0)
        self.state = SessionState(
            assistant_name=get_assistant_name(),
            wake_enabled=wake_enabled,
            awake=not wake_enabled,
            muted=bool(getattr(ui, "muted", False)),
            wake_sleep_timeout=WAKE_SLEEP_TIMEOUT,
            followup_window_seconds=followup_sec,
        )
        self._followup_timer: threading.Timer | None = None
        self._followup_lock = threading.Lock()
        self._bg_tasks: set[asyncio.Task] = set()

        self.audio = AudioStreamer(
            ui,
            session_state=self.state,
            on_barge_in_cb=self._on_barge_in,
            on_speech_end_cb=self._on_speech_finished,
        )
        self.awareness = get_default_tracker()
        threading.Thread(
            target=self.awareness.ensure_booted,
            daemon=True,
            name="octavia-boot-awareness",
        ).start()
        self.prompt_builder = PromptBuilder(
            self.state.assistant_name,
            awareness_tracker=self.awareness,
        )
        self.services = BackgroundServices()
        self.study_biologia = StudyBiologiaManager(ui=self.ui)

        base_dir = get_base_dir()

        def _speak_threadsafe(txt: str):
            loop = self.loop or self._loop
            if loop and loop.is_running():
                asyncio.run_coroutine_threadsafe(
                    self.audio.speak(txt, lambda: self.session),
                    loop,
                )
            else:
                try:
                    loop = asyncio.get_running_loop()
                    loop.create_task(self.audio.speak(txt, lambda: self.session))
                except RuntimeError:
                    pass

        self.dispatcher = ToolDispatcher(
            ui=self.ui,
            base_dir=base_dir,
            speak_cb=_speak_threadsafe,
            speak_error_cb=self.audio.speak_error,
            save_session_summary_cb=lambda: self.services.save_session_summary(
                self.state.get_summary_log_snapshot()
            ),
            get_session_cb=lambda: self.session,
            sleep_cb=self.sleep,
            shutdown_cb=self.shutdown,
            reset_context_cb=self.reset_context,
            session_state=self.state,
            get_dashboard_cb=lambda: self._dashboard,
            engine_ref=self,
        )

        self.response_pipeline = ResponsePipeline(
            state=self.state,
            audio=self.audio,
            dispatcher=self.dispatcher,
            ui=self.ui,
            live_network_errors=_LIVE_NETWORK_ERRORS,
            request_reconnect_cb=self.request_reconnect,
            on_user_transcript_cb=self._handle_transcribed_user_input,
            get_dashboard_cb=lambda: self._dashboard,
            trace_recorder=trace_recorder,
        )

        self.scheduler = ScheduleRunner(
            config_path=base_dir / "config" / "schedules.json",
            on_protocol=self._on_scheduled_protocol,
            on_action=self._on_scheduled_action,
            on_notify=self._on_scheduled_notify,
        )

        remote_approval.set_hooks(
            on_created=self._on_remote_approval_created,
            on_resolved=self._on_remote_approval_resolved,
        )

        # Connessioni dei callback della UI
        self.ui.on_push_to_talk = self.audio.set_push_to_talk
        self.ui.ptt_hold = self.audio.on_ptt
        self.ui.on_text_command = self._on_text_command
        self.ui.on_remote_clicked = self._make_remote_key
        self.ui.on_interrupt = self.audio.interrupt
        self.ui.on_audio_device_change = self._on_audio_device_change
        self.ui.on_mute_change = self._on_mute_change
        self.ui.get_plugins = self.dispatcher.plugin_registry.list_for_ui
        self.ui.get_plugin_settings = self.dispatcher.plugin_registry.settings_schemas
        self.ui.request_say = _speak_threadsafe

        if get_push_to_talk_enabled():
            try:
                self.audio.set_push_to_talk(True)
            except Exception as e:
                logger.warning("Push-to-talk non disponibile: %s", e)

        self.ui.wake_is_ready = wake_is_ready
        self.ui.wake_get_state = self._wake_state
        self.ui.on_wake_toggle = self._ui_wake_toggle
        self.ui.on_wake_manual = self._ui_wake_manual
        self.ui.on_wake_install = self._ui_wake_install

        # Active Vision hotkey globale su richiesta (zero carico CPU/visione in background)
        self._vision_hotkey = None
        self._vision_hotkey_busy = False
        self.ui.on_active_vision = self.trigger_active_vision
        self.ui.on_reload_modules = lambda: threading.Thread(
            target=self.dispatcher.reload_modules,
            daemon=True,
            name="octavia-hot-reload",
        ).start()
        self.ui.on_diagnose_error = self.trigger_self_diagnosis

    # ── Property di retrocompatibilità delegate a `self.state` ───────────────

    @property
    def _asst_name(self) -> str:
        return self.state.assistant_name

    @_asst_name.setter
    def _asst_name(self, value: str) -> None:
        self.state.assistant_name = value

    @property
    def _wake_enabled(self) -> bool:
        return self.state.wake_enabled

    @_wake_enabled.setter
    def _wake_enabled(self, value: bool) -> None:
        self.state.set_wake_enabled(value)

    @property
    def _awake(self) -> bool:
        return self.state.awake

    @_awake.setter
    def _awake(self, value: bool) -> None:
        self.state.awake = bool(value)

    @property
    def _wake_sleep_timeout(self) -> float:
        return self.state.wake_sleep_timeout

    @_wake_sleep_timeout.setter
    def _wake_sleep_timeout(self, value: float) -> None:
        self.state.wake_sleep_timeout = value

    @property
    def _last_user_speech(self) -> float:
        return self.state.last_user_speech

    @_last_user_speech.setter
    def _last_user_speech(self, value: float) -> None:
        self.state.last_user_speech = value

    @property
    def _resume_handle(self) -> str | None:
        return self.state.resume_handle

    @_resume_handle.setter
    def _resume_handle(self, value: str | None) -> None:
        self.state.resume_handle = value

    @property
    def _single_turn_context(self) -> bool:
        return self.state.single_turn_context

    @_single_turn_context.setter
    def _single_turn_context(self, value: bool) -> None:
        self.state.single_turn_context = bool(value)

    @property
    def _session_log(self) -> list[str]:
        return self.state.session_log

    @_session_log.setter
    def _session_log(self, value: list[str]) -> None:
        self.state.session_log = value

    @property
    def _reconnect_event(self) -> asyncio.Event | None:
        return self.state.reconnect_event

    @_reconnect_event.setter
    def _reconnect_event(self, value: asyncio.Event | None) -> None:
        self.state.reconnect_event = value

    @property
    def _reconnect_keep(self) -> bool:
        return self.state.reconnect_keep

    @_reconnect_keep.setter
    def _reconnect_keep(self, value: bool) -> None:
        self.state.reconnect_keep = bool(value)

    @property
    def _turn_done_event(self) -> asyncio.Event | None:
        return self.state.turn_done_event

    @_turn_done_event.setter
    def _turn_done_event(self, value: asyncio.Event | None) -> None:
        self.state.turn_done_event = value

    @property
    def _briefing_sent(self) -> bool:
        return self.state.briefing_sent

    @_briefing_sent.setter
    def _briefing_sent(self, value: bool) -> None:
        self.state.briefing_sent = bool(value)

    @property
    def _startup_greeting_sent(self) -> bool:
        return self.state.startup_greeting_sent

    @_startup_greeting_sent.setter
    def _startup_greeting_sent(self, value: bool) -> None:
        self.state.startup_greeting_sent = bool(value)

    @property
    def _conn_backoff(self) -> int:
        return self.state.conn_backoff

    @_conn_backoff.setter
    def _conn_backoff(self, value: int) -> None:
        self.state.conn_backoff = value

    @property
    def _enhanced_live(self) -> bool:
        return self.state.enhanced_live

    @_enhanced_live.setter
    def _enhanced_live(self, value: bool) -> None:
        self.state.enhanced_live = bool(value)

    @property
    def _tuned_live(self) -> bool:
        return self.state.tuned_live

    @_tuned_live.setter
    def _tuned_live(self, value: bool) -> None:
        self.state.tuned_live = bool(value)

    # ── Wake word e controlli ────────────────────────────────────────────────

    def _wake_state(self) -> dict:
        return self.state.wake_snapshot(
            wake_ready=wake_is_ready(),
            detector_active=self._wake_detector is not None and self._wake_detector.is_active(),
        )

    def _ensure_wake_detector(self) -> bool:
        if self._wake_detector is not None:
            return True
        if not wake_is_ready():
            return False
        try:
            self._wake_detector = WakeWordDetector(
                on_wake=self._on_wake_detected,
                threshold=0.5,
            )
            self._wake_detector.start()
            return True
        except Exception as e:
            logger.warning("Rilevatore parola chiave fallito: %s", e)
            return False

    def _on_wake_detected(self) -> None:
        self.wake(reason="parola chiave rilevata")

    def wake(self, reason: str = "wake word") -> None:
        if not self.state.mark_awake():
            return

        self.ui.set_state("LISTENING")
        self.ui.write_log(f"SYS: {self.state.assistant_name} attivata ({reason}).")

        # Barge-in vocale e Audio Ducking rapido della musica in riproduzione
        try:
            from edge_voice_manager import OctaviaVoice

            OctaviaVoice.stop()
        except Exception:
            pass
        try:
            from music_engine import engine_instance

            engine_instance.duck(level=15)
        except Exception:
            pass

    def sleep(self, reason: str = "timeout", force: bool = False) -> None:
        if not self.state.mark_asleep(reason=reason, force=force):
            return

        self.ui.set_state("SLEEPING")

        # Ripristino immediato del volume musicale dopo la fine dell'interazione
        try:
            from music_engine import engine_instance

            engine_instance.unduck()
        except Exception:
            pass

        if reason in ("timeout", "inattività"):
            self.ui.write_log(f"SYS: {self.state.assistant_name} è entrata in standby per inattività.")
        else:
            self.ui.write_log(f"SYS: {self.state.assistant_name} in standby ({reason}).")

        try:
            gc.collect()
        except Exception:
            pass

    def _ui_wake_toggle(self, enable: bool) -> str:
        if enable and not wake_is_ready():
            return "Modello parola chiave non installato."

        self.state.set_wake_enabled(enable)
        save_wake_word_enabled(enable)

        if enable:
            self._ensure_wake_detector()
            self.sleep(reason="attivazione parola chiave")
            return "Parola chiave ATTIVA (in standby)"

        if self._wake_detector:
            self._wake_detector.stop()
            self._wake_detector = None

        self.state.awake = True
        self.ui.set_state("LISTENING")
        return "Microfono sempre attivo (senza parola chiave)"

    def _ui_wake_manual(self) -> None:
        if self.state.awake:
            self.sleep(reason="pulsante interfaccia")
        else:
            self.wake(reason="pulsante interfaccia")

    def _ui_wake_install(self) -> tuple[bool, str]:
        return wake_install()

    def _track_task(self, coro) -> asyncio.Task:
        """Crea un task asyncio mantenendo uno strong reference fino al completamento."""
        task = asyncio.create_task(coro)
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)
        return task

    def shutdown(self) -> None:
        """Arresto pulito dell'applicazione assistente."""
        logger.info("Chiusura controllata dell'applicazione...")
        try:
            self.cancel_followup_window()
            if getattr(self, "awareness", None) is not None:
                self.awareness.record_shutdown(refresh_snapshot=True)
            if self.audio:
                self.audio.set_speaking(False)
            if self._wake_detector:
                self._wake_detector.stop()
            if getattr(self, "scheduler", None) is not None:
                self.scheduler.stop()
            if getattr(self, "dispatcher", None) is not None and getattr(self.dispatcher, "mcp_manager", None) is not None:
                self.dispatcher.mcp_manager.stop_all()
            if self._vision_hotkey:
                self._vision_hotkey.stop()
            try:
                from core.http_client import close_clients
                close_clients()
            except Exception:
                pass
            try:
                from core import undo as _undo
                if hasattr(_undo, "clear"):
                    _undo.clear()
            except Exception:
                pass
        except Exception:
            pass

        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance()
        if app:
            app.quit()
        else:
            sys.exit(0)

    def start_vision_hotkey(self, chord: str | tuple[str, ...] = "Ctrl+Alt+V") -> str:
        """Avvia la scorciatoia globale su richiesta per Active Vision (default Ctrl+Alt+V)."""
        from core.hotkey import GlobalActionHotkey

        if self._vision_hotkey is not None:
            self._vision_hotkey.stop()
        self._vision_hotkey = GlobalActionHotkey(
            on_trigger=self.trigger_active_vision,
            chord=chord,
        )
        scope = self._vision_hotkey.start()
        logger.info("Active Vision hotkey '%s' attiva (scope=%s)", self._vision_hotkey.label, scope)
        return scope

    def trigger_active_vision(self, mode: str = "auto", custom_question: str = "") -> None:
        """Esegue `analyze_screen_context` su richiesta in un thread dedicato senza bloccare la UI."""
        if self._vision_hotkey_busy:
            return
        self._vision_hotkey_busy = True

        def _worker() -> None:
            try:
                from actions.screen_processor import analyze_screen_context, format_screen_context_result

                self.ui.write_log("VISION: Analisi finestra attiva avviata (hotkey)...")
                res = analyze_screen_context(mode=mode, custom_question=custom_question)
                formatted = format_screen_context_result(res)
                if hasattr(self.ui, "show_content"):
                    ctx_lbl = str(res.get("context", "general")).upper()
                    win_title = str((res.get("window") or {}).get("title") or "Finestra attiva")
                    self.ui.show_content(f"VISION ({ctx_lbl}) — {win_title[:36]}", formatted)
                say_cb = getattr(self.ui, "request_say", None)
                if callable(say_cb) and res.get("analysis"):
                    summary_line = str(res["analysis"]).splitlines()[0][:240]
                    say_cb(summary_line)
            except Exception as exc:
                logger.error("Active Vision hotkey fallita: %s", exc)
            finally:
                self._vision_hotkey_busy = False

        threading.Thread(target=_worker, daemon=True, name="active-vision-worker").start()

    def trigger_self_diagnosis(self) -> None:
        """Esegue `diagnose_last_error()` in background e mostra il risultato nell'HUD."""
        def _worker() -> None:
            try:
                from core.diagnostics import diagnose_last_error, format_diagnosis_report

                res = diagnose_last_error()
                formatted = format_diagnosis_report(res)
                if hasattr(self.ui, "show_content"):
                    self.ui.show_content("AUTO-DIAGNOSI SISTEMA", formatted)
                self.ui.write_log("SYS: Auto-diagnosi completata.")
            except Exception as exc:
                logger.error("Auto-diagnosi fallita: %s", exc)

        threading.Thread(target=_worker, daemon=True, name="octavia-self-diagnosis").start()

    def reset_context(self, reason: str = "reset contesto"):
        """Azzera la memoria a breve termine della sessione attiva e forza una nuova connessione pulita."""
        self.state.reset_context()
        if hasattr(self, "audio") and self.audio:
            self.audio.last_out_logged = ""
            if hasattr(self.audio, "echo"):
                self.audio.echo.reset()
        self.request_reconnect(keep_context=False, reason=reason)
        self.ui.write_log("SYS: Memoria di sessione e contesto azzerati.")

    def request_reconnect(self, keep_context: bool = True, reason: str = ""):
        if reason:
            logger.info("Richiesta riconnessione: %s", reason)
        loop = self.loop or self._loop
        self.state.signal_reconnect(keep_context=keep_context, loop=loop)

    def _on_audio_device_change(self):
        self.ui.write_log("SYS: Dispositivo audio modificato — riconnessione...")
        self.request_reconnect(keep_context=True, reason="cambio dispositivo audio")

    def _on_mute_change(self, muted: bool):
        self.state.set_muted(muted)
        if muted:
            logger.info("Microfono disattivato dall'utente.")
            return

        logger.info("Microfono riattivato — ripristino ascolto immediato.")
        self.wake(reason="microfono riattivato")
        self.state.touch_user_speech()

        if self.audio:
            self.audio.set_speaking(False)
            self.audio.tail_until = 0.0
            if hasattr(self.audio, "echo"):
                self.audio.echo.reset()
            if self.audio.out_queue:
                while not self.audio.out_queue.empty():
                    try:
                        self.audio.out_queue.get_nowait()
                    except Exception:
                        break

        self.ui.set_state("LISTENING")
        if not self.session:
            self.request_reconnect(keep_context=True, reason="microfono riattivato")

    # ── Saluto iniziale e briefing ───────────────────────────────────────────

    def say_initial(self, message: str, log_message: str = None) -> None:
        """Invia e pronuncia il messaggio iniziale all'avvio solo ed esclusivamente una volta."""
        if not self.state.claim_startup_greeting():
            return

        display_msg = log_message or message
        if self.ui and hasattr(self.ui, "write_log"):
            self.ui.write_log(f"OCTAVIA: {display_msg}")

        if hasattr(self, "ui") and hasattr(self.ui, "request_say") and callable(self.ui.request_say):
            self.ui.request_say(message)
        elif hasattr(self, "audio") and hasattr(self.audio, "speak"):
            loop = self.loop or self._loop
            if loop and loop.is_running():
                asyncio.run_coroutine_threadsafe(
                    self.audio.speak(message, lambda: self.session),
                    loop,
                )

    def handle_startup_greeting(self):
        """
        Invia un saluto iniziale in stile JARVIS solo ed esclusivamente all'avvio.
        Evita qualsiasi ripetizione nei messaggi successivi.
        """
        try:
            from core.startup_manager import OctaviaStartupManager

            manager = OctaviaStartupManager()
            phrase = manager.get_random_phrase()
            formatted_log = manager.generate_startup_response(phrase)
            self.say_initial(phrase, log_message=formatted_log)
        except Exception as e:
            logger.error("Errore in handle_startup_greeting: %s", e)
            self.say_initial("Sistema operativo online. Tutti i moduli di Octavia sono operativi.")

    async def _play_startup_briefing(self):
        """Attende la stabilizzazione dei loop audio e pronuncia il saluto iniziale all'avvio."""
        await asyncio.sleep(1.0)
        try:
            self.handle_startup_greeting()
        except Exception as e:
            logger.error("Saluto iniziale di avvio fallito: %s", e)

    async def _watch_reconnect(self):
        evt = self.state.reconnect_event
        if not evt:
            return
        await evt.wait()
        raise _ReconnectSignal(keep_context=self.state.reconnect_keep)

    def _make_remote_key(self):
        if not self._dashboard:
            try:
                from dashboard.server import DashboardServer

                self._dashboard = DashboardServer()
                self._dashboard.set_connect_callback(
                    lambda: (
                        self.ui.write_log("SYS: Telefono connesso tramite Dashboard remota."),
                        self.ui.notify_phone_connected(),
                    )
                )
                self._dashboard.set_wake_callback(
                    lambda: self.wake(reason="comando remoto da smartphone")
                )
                loop = self.loop or self._loop
                if loop and loop.is_running():
                    asyncio.run_coroutine_threadsafe(self._dashboard.serve(), loop)
                    asyncio.run_coroutine_threadsafe(self._process_dashboard_commands(), loop)
                    asyncio.run_coroutine_threadsafe(self._relay_phone_audio(), loop)
            except Exception as e:
                self.ui.write_log(f"SYS: Errore inizializzazione dashboard: {e}")
                return None

        try:
            pin = self._dashboard.get_dashboard_pin()
            url = self._dashboard.get_url()
            manual = self._dashboard.get_manual_url()
            auto = f"{url}/auto-login?key={pin}"
            return (url, pin, auto, manual, self._dashboard.get_remote_connection_info)
        except Exception as e:
            self.ui.write_log(f"SYS: Errore chiave remota: {e}")
            return None

    # ── Vault, S.T.R.A.T.O.S. e modalità studio ──────────────────────────────

    def _is_chess_active(self) -> bool:
        """Verifica se la modalità scacchi o una partita S.T.R.A.T.O.S. è attualmente attiva."""
        try:
            if hasattr(self.ui, "is_stratos_game_active") and callable(self.ui.is_stratos_game_active):
                return bool(self.ui.is_stratos_game_active())
            if hasattr(self.ui, "is_chess_active") and callable(self.ui.is_chess_active):
                return bool(self.ui.is_chess_active())
            if hasattr(self.ui, "is_stratos_active") and callable(self.ui.is_stratos_active):
                return bool(self.ui.is_stratos_active())
        except Exception:
            pass
        return False

    def _handle_transcribed_user_input(self, text: str) -> None:
        """Hook invocato dalla ResponsePipeline alla chiusura di un turno utente vocale."""
        if self.audio.check_stop_keyword(text):
            return
        if self.state.consume_followup_speech():
            self.cancel_followup_window()
        self.handle_user_command(text)
        self._check_study_biologia_intent(text)

    # ── Barge-In & Follow-up Window (Conversazione Continua) ────────────────

    def _on_barge_in(self, reason: str = "voice_vad") -> None:
        """Callback invocato da AudioStreamer su Barge-In universale."""
        self.cancel_followup_window()
        self.state.enter_listening_on_barge_in()
        logger.info("Barge-In universale eseguito (%s) — passaggio immediato in ascolto.", reason)
        if hasattr(self.ui, "write_log"):
            try:
                self.ui.write_log(f"AUDIO: Barge-In attivo ({reason}) — in ascolto.")
            except Exception:
                pass

    def _on_speech_finished(self) -> None:
        """Al termine di una risposta parlata di Octavia, apre la Follow-up Window (6s)."""
        if self.state.muted or not self.state.awake:
            return
        self.open_followup_window()

    def open_followup_window(self, duration_seconds: float | None = None) -> float:
        """
        Mantiene l'ascolto diretto senza richiedere nuovamente la wake word per una
        finestra configurabile (default 6s) notificando visivamente l'HUD.
        """
        dur = self.state.open_followup_window(duration_seconds)
        if hasattr(self.ui, "set_followup_window"):
            try:
                self.ui.set_followup_window(True, dur)
            except Exception:
                pass
        with self._followup_lock:
            if self._followup_timer is not None:
                self._followup_timer.cancel()
            timer = threading.Timer(dur, self._on_followup_timeout)
            timer.daemon = True
            timer.name = "octavia-followup-window"
            self._followup_timer = timer
            timer.start()
        return dur

    def cancel_followup_window(self) -> None:
        """Annulla il timer di follow-up pendente e rimuove l'indicatore visivo dall'HUD."""
        with self._followup_lock:
            if self._followup_timer is not None:
                self._followup_timer.cancel()
                self._followup_timer = None
        self.state.close_followup_window()
        if hasattr(self.ui, "set_followup_window"):
            try:
                self.ui.set_followup_window(False, 0.0)
            except Exception:
                pass

    def _on_followup_timeout(self) -> None:
        """Alla scadenza della Follow-up Window torna silenziosamente in attesa della wake word."""
        with self._followup_lock:
            self._followup_timer = None
        if not self.state.expire_followup_window():
            return
        if hasattr(self.ui, "set_followup_window"):
            try:
                self.ui.set_followup_window(False, 0.0)
            except Exception:
                pass
        if self.audio.is_any_tts_speaking():
            return
        if self.state.wake_enabled:
            self.sleep(reason="followup_timeout")
        else:
            self.ui.set_state("LISTENING")

    def process_vault_command(self, text: str) -> bool:
        """Intercetta e gestisce in sicurezza i comandi vocali del Vault con gestione completa delle eccezioni."""
        try:
            from core.contact_manager import ContactManager
            from edge_voice_manager import OctaviaVoice

            cleaned = (text or "").lower().strip()
            manager = getattr(self, "contact_manager", None) or ContactManager()

            # Comando: "crea scheda per [nome]" o "nuova scheda [nome]"
            match = re.search(r"(?:crea scheda|nuova scheda)(?:\s+per)?\s+(.+)", cleaned)
            if match:
                name = match.group(1).strip().capitalize()
                file_path = manager.create_or_get_contact(name)
                try:
                    OctaviaVoice.speak(f"Scheda per {name} creata e pronta nel Vault, Romano.")
                except Exception as ve:
                    _voice_logger.error("Errore voce: %s", ve)
                logger.info("[Vault] File %s pronto e catalogato.", file_path.name)
                if hasattr(self, "ui") and hasattr(self.ui, "write_log"):
                    self.ui.write_log(f"SYS: [Vault] Scheda per {name} pronta nel Vault.")
                return True

            # Comando: "modifica scheda [nome]" / "apri editor [nome]"
            match_edit = re.search(
                r"(?:modifica|edita|aggiorna)\s+(?:la\s+)?scheda\s+(?:di\s+)?([a-zA-Z0-9_\s]+)",
                cleaned,
            )
            if match_edit:
                target_name = match_edit.group(1).strip()
                if self.show_contact_by_name(target_name):
                    try:
                        OctaviaVoice.speak(
                            f"Apro il pannello di modifica per la scheda di {target_name.capitalize()}, Romano."
                        )
                    except Exception:
                        pass
                    if hasattr(self, "ui") and hasattr(self.ui, "_win"):
                        w = getattr(self.ui._win, "_contact_hud_window", None)
                        if w:
                            w.open_editor()
                    return True

            # Comando: "apri file scheda [nome]" / "apri markdown [nome]"
            match_open_file = re.search(
                r"(?:apri\s+file(?:\s+scheda)?|apri\s+markdown)\s+(?:di\s+)?([a-zA-Z0-9_\s]+)",
                cleaned,
            )
            if match_open_file:
                target_name = match_open_file.group(1).strip()
                p = manager.get_contact_filepath(target_name)
                if p and p.exists():
                    os.startfile(str(p.resolve()))
                    try:
                        OctaviaVoice.speak(
                            f"Apro il file Markdown di {target_name.capitalize()} nell'editor, Romano."
                        )
                    except Exception:
                        pass
                    if hasattr(self, "ui") and hasattr(self.ui, "write_log"):
                        self.ui.write_log(f"SYS: [Vault] File {p.name} aperto nell'editor.")
                    return True

            # Comando rapido: "aggiorna [nome] [campo]: [valore]"
            match_quick_update = re.search(
                r"(?:aggiorna|imposta|modifica)\s+([a-zA-Z0-9_]+)\s+([a-zA-Z0-9_/\s]+):\s*(.+)",
                text.strip(),
                re.IGNORECASE,
            )
            if match_quick_update:
                p_name = match_quick_update.group(1).strip()
                f_name = match_quick_update.group(2).strip()
                f_val = match_quick_update.group(3).strip()
                if manager.update_contact_field(p_name, f_name, f_val):
                    try:
                        OctaviaVoice.speak(
                            f"Ho aggiornato il campo {f_name} per {p_name.capitalize()} nel Vault, Romano."
                        )
                    except Exception:
                        pass
                    if hasattr(self, "ui") and hasattr(self.ui, "write_log"):
                        self.ui.write_log(f"SYS: [Vault] Aggiornato {p_name.capitalize()} -> {f_name}: {f_val}")
                    return True

            # Comando vocale per aprire TUTTE le schede a griglia (controllato prima di list_triggers)
            if any(
                cmd in cleaned
                for cmd in (
                    "mostrami tutte le schede", "apri tutte le schede", "mostra tutti i contatti",
                    "tutte le schede", "schede a griglia", "disponi schede",
                )
            ):
                try:
                    OctaviaVoice.speak("Dispongo tutte le schede dei contatti sullo schermo, Romano.")
                except Exception as ve:
                    _voice_logger.error("Errore voce: %s", ve)
                self.show_all_contact_huds()
                return True

            # Comando: "elenco schede" / "lista schede"
            list_triggers = [
                "elenco schede", "lista schede", "elenco contatti",
                "lista contatti", "quali schede ci sono", "mostrami tutti i contatti", "schede salvate",
            ]
            if any(k in cleaned for k in list_triggers):
                contacts = manager.list_contacts()
                all_names = ["Romano (Romka)"] + contacts
                nomi_str = ", ".join(all_names)
                msg_vocale = (
                    f"Nel Vault sono presenti {len(all_names)} schede: {nomi_str}. "
                    "Quale desideri consultare, Romano?"
                )
                try:
                    OctaviaVoice.speak(msg_vocale)
                except Exception:
                    pass
                if hasattr(self, "ui") and hasattr(self.ui, "write_log"):
                    self.ui.write_log(f"SYS: [Vault Database] Schede registrate: {nomi_str}")
                return True

            # Comando: "apri scheda di [nome]" o "scheda [nome]"
            match_single = re.search(
                r"(?:mostra(?:mi)?|apri)\s+(?:la\s+)?scheda\s+(?:di\s+|per\s+)?([a-zA-Z0-9_\s]+)",
                cleaned,
            )
            if not match_single:
                match_single = re.search(r"^scheda\s+(?:di\s+)?([a-zA-Z0-9_\s]+)", cleaned)

            if match_single:
                target_name = match_single.group(1).strip()
                if target_name not in ("contatti", "schede", "generale", ""):
                    if self.show_contact_by_name(target_name):
                        try:
                            OctaviaVoice.speak(
                                f"Apro subito la scheda di {target_name.capitalize()}, Romano."
                            )
                        except Exception:
                            pass
                        if hasattr(self, "ui") and hasattr(self.ui, "write_log"):
                            self.ui.write_log(
                                f"SYS: [Vault] Scheda profilo di {target_name.capitalize()} aperta a video."
                            )
                        return True
                    msg_not_found = (
                        f"Non ho trovato alcuna scheda per {target_name.capitalize()} nel Vault, Romano. "
                        f"Puoi crearla dicendo: crea scheda per {target_name.capitalize()}."
                    )
                    try:
                        OctaviaVoice.speak(msg_not_found)
                    except Exception:
                        pass
                    if hasattr(self, "ui") and hasattr(self.ui, "write_log"):
                        self.ui.write_log(f"SYS: [Vault] {msg_not_found}")
                    return True

            # Comando: "mostrami le schede" o "apri contatti" (evita falsi positivi su 'chiudi le schede del browser')
            vault_exact_triggers = {"contatti", "schede", "/schede", "/contatti", "/hud"}
            vault_phrase_triggers = (
                "mostrami le schede", "apri le schede", "apri contatti", "mostrami i contatti",
                "apri i contatti", "apri scheda contatti", "scheda contatti", "schede contatti",
                "mostra contatti", "apri schede", "mostra schede", "database contatti", "apri il vault",
            )
            if (
                cleaned in vault_exact_triggers
                or any(k in cleaned for k in vault_phrase_triggers)
                or (
                    ("schede contatto" in cleaned or "contatti del vault" in cleaned)
                    and any(v in cleaned for v in ("apri", "mostra", "vedi", "carica"))
                )
            ):
                try:
                    OctaviaVoice.speak("Apro subito il database delle schede contatto, Romano.")
                except Exception as ve:
                    _voice_logger.error("Errore voce: %s", ve)
                self.show_contact_hud()
                return True

        except Exception as e:
            logger.error("[Vault Command Error] Impossibile processare il comando: %s", e)
            if hasattr(self, "ui") and hasattr(self.ui, "write_log"):
                self.ui.write_log(f"SYS: [Vault Command Error] {e}")

        return False

    def handle_command(self, text: str) -> bool:
        """Elabora i comandi vocali e testuali per Octavia (inclusa apertura a griglia)."""
        return self.process_vault_command(text)

    def handle_user_command(self, text: str):
        """Intercetta e gestisce i comandi della chat o della voce per Octavia."""
        if not text:
            return False
        return self.process_vault_command(text)

    def handle_voice_command(self, text: str):
        """Intercetta il comando vocale per il Vault."""
        return self.process_vault_command(text)

    def show_contact_hud(
        self,
        name: str = None,
        role: str = None,
        location: object = None,
        details: dict = None,
        comments: str = None,
        avatar_path: str = None,
    ):
        """Mostra la finestra olografica HUD delegando al main thread UI per evitare invisibilità o crash."""
        default_profile_details = {
            "ROLE": "Utente Principale O.C.T.A.V.I.A.",
            "NOTE": "Compila la scheda nel Vault (memory/vault/relazioni/conoscenti/) per visualizzare i dettagli.",
        }
        default_profile_locations = ["Base Locale"]
        default_profile_comments = (
            "Profilo principale. I dati personali vengono letti dinamicamente dal Vault locale."
        )

        if not name or name.strip().lower() in ("romano", "romka", "me"):
            from core.contact_manager import ContactManager
            cm = ContactManager()
            vault_data = cm.get_contact_data("romano") or {}
            name = vault_data.get("nome") or "Romano"
            role = role or vault_data.get("relazione") or "Utente Principale"
            location = location or vault_data.get("location") or default_profile_locations
            details = details if (details and len(details) > 2) else (vault_data.get("details") or default_profile_details)
            comments = comments or vault_data.get("comments") or default_profile_comments

        if hasattr(self, "ui") and hasattr(self.ui, "show_contact_hud"):
            self.ui.show_contact_hud(
                name=name,
                role=role,
                location=location,
                details=details,
                comments=comments,
                avatar_path=avatar_path,
            )
            return

        try:
            from ui_components.contact_hud_widget import ContactHUDWidget, QApplication

            if QApplication.instance() is None:
                self._app = QApplication(sys.argv)
            self.hud = ContactHUDWidget(
                name=name,
                role=role,
                location=location,
                details=details,
                comments=comments,
                avatar_path=avatar_path,
            )
            self.hud.show()
        except Exception as e:
            _ui_logger.error("[HUD Error] Impossibile aprire il pannello: %s", e)
            if hasattr(self, "ui") and hasattr(self.ui, "write_log"):
                self.ui.write_log(f"SYS: [HUD Error] Impossibile aprire il pannello: {e}")

    def show_contact_by_name(self, name: str) -> bool:
        """Carica e apre la scheda HUD di un contatto specifico già presente nel Vault o di Romano."""
        clean_name = (name or "").strip()
        if not clean_name:
            return False

        if clean_name.lower() in ("romano", "romka", "me", "architetto", "sviluppatore"):
            self.show_contact_hud()
            return True

        from core.contact_manager import ContactManager

        manager = getattr(self, "contact_manager", None) or ContactManager()
        data = manager.get_contact_data(clean_name)
        if not data:
            return False

        contact_name = data.get("nome") or data.get("name") or clean_name.title()
        role = data.get("relazione") or "Contatto archiviato nel Vault"
        location = (
            data.get("città")
            or data.get("details", {}).get("Città / Luogo")
            or "Settore non specificato"
        )
        details = data.get("details") or {}
        comments = data.get("comments") or "Nessuna nota personale presente nel registro."
        avatar = data.get("avatar_path")
        self.show_contact_hud(
            name=contact_name,
            role=role,
            location=location,
            details=details,
            comments=comments,
            avatar_path=avatar,
        )
        return True

    def create_contact_vault_sheet(self, name: str) -> str:
        """Crea una nuova scheda Markdown nel Vault, cercando eventuali dati pregressi."""
        from core.contact_manager import ContactManager

        cm = getattr(self, "contact_manager", None)
        if cm is None:
            cm = ContactManager()
            self.contact_manager = cm
        file_path = cm.create_or_get_contact(name)
        return f"File {file_path.name} catalogato con successo nel Vault."

    def search_existing_memory_for_person(self, name: str) -> dict:
        """Cerca nei file di memoria o nel database se ci sono informazioni su questa persona."""
        found_data = {}
        vault_root = Path("memory/vault")
        if not vault_root.exists():
            return found_data

        for md_file in vault_root.glob("**/*.md"):
            try:
                text = md_file.read_text(encoding="utf-8")
                if name.lower() in text.lower():
                    found_data["note"] = f"Menzioni trovate nell'archivio ({md_file.name})."
            except Exception:
                pass
        return found_data

    def process_command(self, text: str) -> bool:
        """Alias retrocompatibile per handle_user_command / process_vault_command."""
        return self.process_vault_command(text)

    def show_contact_hud_panel(
        self,
        name: str = "Romano",
        role: str = "Developer & Student",
        location: str = "Naples, Italy",
        details: dict = None,
    ):
        """Alias retrocompatibile per show_contact_hud."""
        return self.show_contact_hud(name=name, role=role, location=location, details=details)

    def show_all_contacts_hud(self):
        """Apre la schermata olografica con tutte le schede personali e i dati."""
        if hasattr(self, "ui") and hasattr(self.ui, "show_all_contacts_hud"):
            return self.ui.show_all_contacts_hud()
        return self.show_contact_hud()

    def show_all_contact_huds(self):
        """Dispone tutte le schede contatto a griglia sullo schermo."""
        if hasattr(self, "ui") and hasattr(self.ui, "show_all_contact_huds"):
            return self.ui.show_all_contact_huds()
        return self.show_contact_hud()

    def _check_study_biologia_intent(self, text: str) -> None:
        """Attivazione automatica guidata dall'intento del modulo studio biologia."""
        testo_utente = (text or "").lower().strip()
        if "studia biologia" not in testo_utente:
            return

        azione = "feynman"
        argomento = "sintesi proteica"
        resto = testo_utente.split("studia biologia", 1)[1].strip(" :,-")

        if resto:
            for act in ("quiz", "feynman", "schema"):
                if resto.startswith(act):
                    azione = act
                    resto = resto[len(act) :].strip(" :,-")
                    break
            if resto:
                argomento = resto

        self.state.set_study_mode(True, action=azione, topic=argomento)

        if hasattr(self, "study_biologia") and self.study_biologia:
            risposta = self.study_biologia.process_command(azione, argomento)
            self.ui.write_log(f"SYS: {risposta}")

    # ── Gestione input testuale e streaming I/O ──────────────────────────────

    def _notify_log(self, text: str, category: str | None = None) -> None:
        """Smista un avviso di sistema/proattivo sul canale `notification` (HUD + Dashboard/Android) senza sporcare la history LLM."""
        from core.message_channels import infer_notification_category, make_notification_record

        cat = infer_notification_category(text, category)
        if hasattr(self.ui, "push_notification"):
            self.ui.push_notification(text, category=cat)
        else:
            self.ui.write_log(text)
        if self._dashboard is not None:
            rec = make_notification_record(text, category=cat)
            loop = self.loop or self._loop
            if loop and loop.is_running():
                asyncio.run_coroutine_threadsafe(
                    self._dashboard.broadcast(rec),
                    loop,
                )
            elif hasattr(self._dashboard, "add_notification"):
                self._dashboard.add_notification(text, category=cat)

    # ── Routine pianificate (ScheduleRunner) ─────────────────────────────────

    def _on_scheduled_protocol(self, target: str) -> None:
        """Esegue un protocollo pianificato da `config/schedules.json` sul loop asyncio attivo."""
        proto_name = str(target or "").strip()
        if not proto_name:
            return
        loop = self.loop or self._loop
        if not (loop and loop.is_running()):
            return

        async def _run_proto() -> None:
            try:
                report = await self.dispatcher.protocol_runner.run_protocol(proto_name)
                self._notify_log(f"[Routine] {report.to_summary()}", category="SYSTEM")
            except Exception as exc:
                logger.error("[ScheduleRunner] Errore protocollo '%s': %s", proto_name, exc)

        asyncio.run_coroutine_threadsafe(_run_proto(), loop)

    def _on_scheduled_action(self, target: str) -> None:
        """Esegue un'azione pianificata (registrata in `action_registry` oppure comando testuale)."""
        act_name = str(target or "").strip()
        if not act_name:
            return
        if self.dispatcher.action_registry.has(act_name):
            ctx = {
                "player": self.ui,
                "speak": self.dispatcher.speak,
                "response": None,
                "session_memory": None,
            }
            res = self.dispatcher.action_registry.run(act_name, {}, ctx)
            if res:
                self._notify_log(f"[Routine:{act_name}] {str(res)[:160]}", category="SYSTEM")
        else:
            self._on_text_command(act_name)

    def _on_scheduled_notify(self, target: str) -> None:
        """Invia una notifica pianificata sull'HUD desktop e sulla Dashboard remota."""
        msg = str(target or "").strip()
        if msg:
            self._notify_log(msg, category="REMINDER")

    def _on_remote_approval_created(self, payload: dict) -> None:
        """Inoltra su Dashboard/Android la notifica di una nuova approvazione critica pendente."""
        if self._dashboard is None:
            return
        loop = self.loop or self._loop
        if loop and loop.is_running():
            asyncio.run_coroutine_threadsafe(
                self._dashboard.broadcast({
                    "type": "approval_requested",
                    "channel": "notification",
                    "category": "SECURITY",
                    "request_id": payload.get("request_id", ""),
                    "action": payload.get("action", ""),
                    "details": payload.get("details", ""),
                    "expires_at": payload.get("expires_at", 0.0),
                    "text": f"Conferma richiesta: {payload.get('action', '')}",
                }),
                loop,
            )

    def _on_remote_approval_resolved(self, payload: dict) -> None:
        """Sincronizza i client remoti quando una richiesta di approvazione viene risolta (anche dal PC)."""
        if self._dashboard is None:
            return
        loop = self.loop or self._loop
        if loop and loop.is_running():
            asyncio.run_coroutine_threadsafe(
                self._dashboard.broadcast({
                    "type": "approval_resolved",
                    "request_id": payload.get("request_id", ""),
                    "approved": payload.get("status") == "approved",
                    "status": payload.get("status", ""),
                    "resolved_by": payload.get("resolved_by", ""),
                }),
                loop,
            )

    async def _reply_via_ollama_fallback(self, text: str) -> bool:
        """Risponde a un comando testuale tramite Ollama locale quando Gemini Live è offline o in errore."""
        from memory.config_manager import (
            DEFAULT_OLLAMA_MODEL,
            DEFAULT_OLLAMA_URL,
            get_ollama_model,
            get_ollama_url,
        )

        eff_model = model_router.ollama_model
        cfg_model = get_ollama_model()
        if eff_model == DEFAULT_OLLAMA_MODEL and cfg_model:
            eff_model = cfg_model
        eff_url = model_router.ollama_url
        cfg_url = get_ollama_url()
        if eff_url == DEFAULT_OLLAMA_URL and cfg_url:
            eff_url = cfg_url

        ctx = trace_recorder.start_trace(text, model=f"ollama:{eff_model}")
        t0 = time.perf_counter()
        try:
            reply_text, t_in, t_out = await asyncio.to_thread(
                model_router.call_ollama_with_usage,
                text,
                f"Sei {self.state.assistant_name}, assistente AI personale. Rispondi in italiano in modo conciso.",
                eff_model,
                eff_url,
            )
            llm_ms = (time.perf_counter() - t0) * 1000.0
            if not reply_text:
                raise RuntimeError("risposta vuota da Ollama")

            trace_recorder.finish_trace(
                ctx,
                model=f"ollama:{eff_model}",
                llm_ms=llm_ms,
                tokens_in=t_in,
                tokens_out=t_out,
                estimated_cost_usd=0.0,
                status="ok",
            )
            self.ui.write_log(f"{self.state.assistant_name} [Offline]: {reply_text}")
            self.state.record_assistant_message(reply_text)
            if self._dashboard is not None:
                from core.message_channels import make_chat_record
                await self._dashboard.broadcast(make_chat_record("octavia", reply_text))
            return True
        except Exception as exc:
            trace_recorder.finish_trace(
                ctx,
                model=f"ollama:{eff_model}",
                status="error",
                error=str(exc),
            )
            logger.warning("[ModelRouter] Fallback Ollama non disponibile: %s", exc)
            return False

    def _on_text_command(self, text: str):
        if not text:
            return

        if self.state.wake_enabled and not self.state.awake:
            self.wake(reason="comando testuale")

        self.ui.write_log(f"Tu: {text}")
        self.state.record_user_message(text)
        if self._dashboard is not None:
            loop = self.loop or self._loop
            if loop and loop.is_running():
                from core.message_channels import make_chat_record

                asyncio.run_coroutine_threadsafe(
                    self._dashboard.broadcast(make_chat_record("user", text)),
                    loop,
                )

        clean_cmd = text.strip().lower()
        if clean_cmd in (
            "reset", "/reset", "cancella contesto", "pulisci contesto",
            "clear", "nuova sessione", "nuova conversazione",
        ):
            self.reset_context("richiesta esplicita utente")
            return

        if clean_cmd in (
            "nascondi chat", "chiudi chat", "nascondi la chat", "chiudi la chat", "/hidechat",
        ):
            if hasattr(self.ui, "toggle_chat_visibility"):
                self.ui.toggle_chat_visibility(visible=False)
                self._notify_log("Cronologia chat nascosta.", category="SYSTEM")
                return

        if clean_cmd in (
            "mostra chat", "apri chat", "mostra la chat", "apri la chat", "riapri chat", "/showchat",
        ):
            if hasattr(self.ui, "toggle_chat_visibility"):
                self.ui.toggle_chat_visibility(visible=True)
                self._notify_log("Chat di dialogo ripristinata.", category="SYSTEM")
                return

        if clean_cmd in ("toggle chat", "/chat"):
            if hasattr(self.ui, "toggle_chat_visibility"):
                visible = self.ui.toggle_chat_visibility()
                self._notify_log(
                    "Chat di dialogo mostrata." if visible else "Cronologia chat nascosta.",
                    category="SYSTEM",
                )
                return

        if self.handle_user_command(text):
            return

        chess_triggers = (
            "stratos", "s.t.r.a.t.o.s.", "/stratos", "scacchi", "/scacchi", "scacchiera",
            "apri scacchi", "gioca a scacchi", "avvia scacchi", "mostra scacchi",
            "attiva stratos", "apri stratos", "avvia stratos", "modalità stratos",
            "modalita stratos", "chess", "/chess", "zone chess", "partita a scacchi",
        )
        if any(clean_cmd == trig for trig in chess_triggers) or (
            ("scacchi" in clean_cmd or "stratos" in clean_cmd or "scacchiera" in clean_cmd)
            and any(v in clean_cmd for v in ("apri", "avvia", "gioca", "attiva", "mostra", "inizia"))
        ):
            if hasattr(self.ui, "show_chess"):
                self.ui.show_chess()
                return

        if any(
            clean_cmd == trig
            for trig in ("chiudi scacchi", "chiudi stratos", "esci da stratos", "stop scacchi", "nascondi scacchi")
        ):
            if hasattr(self.ui, "hide_chess"):
                self.ui.hide_chess()
                return

        self._check_study_biologia_intent(text)

        pending_ctx = ""
        try:
            chess_active = self._is_chess_active()
            pending_ctx = self.services.proactive.consume_pending_context(suppress_in_chess=chess_active) or ""
        except Exception:
            pass

        payload_text = self.state.build_user_payload(text, pending_context=pending_ctx)

        loop = self.loop or getattr(self, "_loop", None)
        offline_active = model_router.offline_mode
        if not offline_active:
            try:
                from memory.config_manager import get_offline_mode
                offline_active = get_offline_mode()
            except Exception:
                offline_active = False

        if not offline_active and self.session and loop and loop.is_running():
            async def _safe_send_content():
                try:
                    try:
                        self.response_pipeline.start_request_trace(text)
                        await self.session.send_client_content(
                            turns={"role": "user", "parts": [{"text": payload_text}]},
                            turn_complete=True,
                        )
                    except _LIVE_NETWORK_ERRORS as net_err:
                        logger.warning("[Dashboard] Invio comando interrotto (%s): %s", type(net_err).__name__, net_err)
                        await self._reply_via_ollama_fallback(text)
                    except Exception as send_err:
                        logger.error("[Dashboard] Errore invio comando remoto: %s", send_err)
                except _LIVE_NETWORK_ERRORS as e:
                    logger.warning("Errore invio comando testo (%s): %s", type(e).__name__, e)
                    self.request_reconnect(keep_context=True, reason="errore rete invio testo")
                except Exception as e:
                    logger.error("Errore imprevisto invio testo: %s", e)

            asyncio.run_coroutine_threadsafe(_safe_send_content(), loop)
        elif loop and loop.is_running():
            asyncio.run_coroutine_threadsafe(self._reply_via_ollama_fallback(text), loop)

    async def _send_realtime(self):
        while True:
            try:
                if not self.audio.out_queue or not self.session:
                    await asyncio.sleep(0.05)
                    continue

                msg = await self.audio.out_queue.get()
                try:
                    await self.session.send_realtime_input(
                        audio=types.Blob(
                            data=msg["data"],
                            mime_type=msg.get("mime_type", "audio/pcm"),
                        )
                    )
                except _LIVE_NETWORK_ERRORS as e:
                    logger.warning("Errore rete invio audio realtime (%s): %s", type(e).__name__, e)
                    self.request_reconnect(
                        keep_context=True,
                        reason=f"errore rete invio audio ({type(e).__name__})",
                    )
                    break
                except Exception as e:
                    logger.error("Errore invio audio realtime: %s", e)
                    await asyncio.sleep(0.05)
            except asyncio.CancelledError:
                break

    async def _receive_audio(self):
        """Delega lo streaming delle risposte del modello a `ResponsePipeline`."""
        await self.response_pipeline.consume_session(self.session)

    async def _relay_phone_audio(self) -> None:
        """Inoltra i blocchi PCM del microfono del telefono dalla coda della dashboard nella sessione Gemini Live."""
        if not self._dashboard:
            return

        q = self._dashboard._phone_audio_queue
        while True:
            try:
                chunk = await asyncio.wait_for(q.get(), timeout=1.0)
            except asyncio.TimeoutError:
                self.audio.phone_active = False
                continue

            self.audio.phone_active = True
            with self.audio.speaking_lock:
                speaking = self.audio.is_speaking

            if not speaking and not self.ui.muted and self.audio.out_queue:
                try:
                    self.audio.out_queue.put_nowait(chunk)
                except asyncio.QueueFull:
                    pass

    async def _process_dashboard_commands(self) -> None:
        """Elabora i comandi in arrivo inviati dalla dashboard dello smartphone."""
        if not self._dashboard:
            return

        while True:
            try:
                text = await asyncio.wait_for(
                    self._dashboard._command_queue.get(), timeout=0.5
                )
                if not text:
                    continue

                for _ in range(80):
                    if self.session:
                        break
                    await asyncio.sleep(0.1)

                if self.session:
                    if self.state.wake_enabled and not self.state.awake:
                        self.wake(reason="comando remoto da smartphone")

                    self.ui.write_log(f"[Telefono]: {text}")
                    self.state.record_user_message(text)
                    try:
                        from core.message_channels import make_chat_record

                        await self._dashboard.broadcast(make_chat_record("user", text))
                    except Exception:
                        pass

                    clean_phone_cmd = text.strip().lower()
                    if clean_phone_cmd in (
                        "nascondi chat", "chiudi chat", "nascondi la chat", "chiudi la chat", "/hidechat",
                    ):
                        if hasattr(self.ui, "toggle_chat_visibility"):
                            self.ui.toggle_chat_visibility(visible=False)
                            self._notify_log("Cronologia chat nascosta.", category="SYSTEM")
                            continue

                    if clean_phone_cmd in (
                        "mostra chat", "apri chat", "mostra la chat", "apri la chat", "riapri chat", "/showchat",
                    ):
                        if hasattr(self.ui, "toggle_chat_visibility"):
                            self.ui.toggle_chat_visibility(visible=True)
                            self._notify_log("Chat di dialogo ripristinata.", category="SYSTEM")
                            continue

                    if clean_phone_cmd in ("toggle chat", "/chat"):
                        if hasattr(self.ui, "toggle_chat_visibility"):
                            visible = self.ui.toggle_chat_visibility()
                            self._notify_log(
                                "Chat di dialogo mostrata." if visible else "Cronologia chat nascosta.",
                                category="SYSTEM",
                            )
                            continue

                    if self.handle_user_command(text):
                        continue

                    self._check_study_biologia_intent(text)

                    payload_text = text
                    try:
                        chess_active = self._is_chess_active()
                        pending_ctx = self.services.proactive.consume_pending_context(
                            suppress_in_chess=chess_active
                        )
                        if pending_ctx:
                            payload_text = f"{text}{pending_ctx}"
                    except Exception:
                        pass

                    try:
                        self.response_pipeline.start_request_trace(text)
                        await self.session.send_client_content(
                            turns={"role": "user", "parts": [{"text": payload_text}]},
                            turn_complete=True,
                        )
                    except _LIVE_NETWORK_ERRORS as net_err:
                        logger.warning("[Dashboard] Invio comando interrotto (%s): %s", type(net_err).__name__, net_err)
                        await self._reply_via_ollama_fallback(text)
                    except Exception as send_err:
                        logger.error("[Dashboard] Errore invio comando remoto: %s", send_err)
                else:
                    ok = await self._reply_via_ollama_fallback(text)
                    if not ok:
                        logger.warning("[Dashboard] Comando perso (nessuna sessione attiva e Ollama non disponibile): %s", text)
            except asyncio.TimeoutError:
                pass

    # ── Ciclo di esecuzione principale ───────────────────────────────────────

    async def run(self):
        self.loop = asyncio.get_running_loop()
        self._loop = self.loop
        self.state.init_reconnect_event()

        confirm_gate.bind(
            show=self.ui.show_confirm,
            hide=self.ui.hide_confirm,
            log=self.ui.write_log,
        )
        set_trim_notifier(self.ui.write_log)
        audio_devices.configure(SEND_SAMPLE_RATE, RECEIVE_SAMPLE_RATE)
        audio_devices.prefetch()

        # Consapevolezza temporale + diff sorgente .py (non bloccante sul loop asyncio)
        try:
            await asyncio.to_thread(self.awareness.ensure_booted)
        except Exception as e:
            logger.warning("Inizializzazione system awareness fallita: %s", e)

        # Avvio scorciatoia rapida configurabile per Active Vision (default Ctrl+Alt+V)
        try:
            vision_chord = load_api_keys().get("vision_hotkey", "Ctrl+Alt+V")
            self.start_vision_hotkey(vision_chord)
        except Exception as e:
            logger.warning("Scorciatoia Active Vision non avviata: %s", e)

        if load_api_keys().get("auto_start_dashboard", False):
            try:
                from dashboard.server import DashboardServer

                if self._dashboard is None:
                    self._dashboard = DashboardServer()
                    self._dashboard.set_connect_callback(
                        lambda: (
                            self.ui.write_log("SYS: Telefono connesso tramite Dashboard remota."),
                            self.ui.notify_phone_connected(),
                        )
                    )
                    self._dashboard.set_wake_callback(
                        lambda: self.wake(reason="comando remoto da smartphone")
                    )

                self._track_task(self._dashboard.serve())
                self._track_task(self._process_dashboard_commands())
            except Exception as e:
                logger.warning("[Dashboard] Disabilitata: %s", e)

        global LIVE_MODEL
        while True:
            live_model = LIVE_MODEL
            resumed_with = False
            try:
                logger.info("Connessione in corso...")
                self.ui.set_state("THINKING")

                LIVE_MODEL = _gemini.live_model()
                live_model = LIVE_MODEL
                self.response_pipeline.set_active_model(live_model)
                logger.info("Modello Live: %s", live_model)

                resumed_with = self.state.resume_handle is not None
                all_tools = self.dispatcher.get_all_declarations()

                config = self.prompt_builder.build_config(
                    tool_declarations=all_tools,
                    resume_handle=self.state.resume_handle,
                    enhanced_live=self.state.enhanced_live,
                    tuned_live=self.state.tuned_live,
                    single_turn_context=self.state.single_turn_context,
                )

                client = genai.Client(
                    api_key=get_api_key(),
                    http_options={"api_version": "v1alpha" if self.state.enhanced_live else "v1beta"},
                )

                async with (
                    client.aio.live.connect(model=live_model, config=config) as session,
                    asyncio.TaskGroup() as tg,
                ):
                    self.session = session
                    self.audio.audio_in_queue = asyncio.Queue()
                    self.audio.out_queue = asyncio.Queue(maxsize=200)
                    turn_done_evt = self.state.init_turn_done_event()

                    self.dispatcher.pending_vision = None
                    self.dispatcher.vision_cam_active = False
                    self.dispatcher.vision_close_pending = False
                    self.dispatcher.vision_busy = False
                    self.dispatcher.vision_last_time = 0.0
                    self.audio.interrupted = False

                    logger.info("Connessa con successo.")
                    self.state.conn_backoff = 3
                    if resumed_with:
                        self.ui.write_log("SYS: Riconnessa — conversazione ripristinata.")
                    else:
                        self.state.clear_session_log()

                    if self.state.wake_enabled:
                        self._ensure_wake_detector()
                        self.state.awake = False
                        self.ui.set_state("SLEEPING")
                        self.ui.write_log(
                            f"SYS: {self.state.assistant_name} online — in standby. "
                            f"Di' 'Hey {self.state.assistant_name}' per attivarmi."
                        )
                    else:
                        self.state.awake = True
                        self.ui.set_state("LISTENING")
                        self.ui.write_log(f"SYS: {self.state.assistant_name} pronta e in ascolto.")

                    if self._dashboard:
                        await self._dashboard.broadcast({"type": "status", "state": "active"})

                    if self.state.claim_briefing():
                        tg.create_task(self._play_startup_briefing())

                    self.state.clear_reconnect()

                    tg.create_task(self._watch_reconnect())
                    tg.create_task(self._send_realtime())
                    tg.create_task(
                        self.audio.listen_audio(
                            is_awake_cb=lambda: self.state.awake,
                            is_wake_enabled_cb=lambda: self.state.wake_enabled,
                            get_wake_detector_cb=lambda: self._wake_detector,
                        )
                    )
                    tg.create_task(self._receive_audio())
                    tg.create_task(self.audio.play_audio(turn_done_evt))
                    tg.create_task(
                        self.services.run_system_monitor(
                            get_session_cb=lambda: self.session,
                            is_awake_cb=lambda: self.state.awake,
                            is_speaking_cb=lambda: self.audio.is_speaking,
                            get_last_user_speech_cb=lambda: self.state.last_user_speech,
                            ui_log_cb=self._notify_log,
                        )
                    )
                    tg.create_task(
                        self.services.run_background_monitor(
                            get_session_cb=lambda: self.session,
                            is_awake_cb=lambda: self.state.awake,
                            is_speaking_cb=lambda: self.audio.is_speaking,
                            get_last_user_speech_cb=lambda: self.state.last_user_speech,
                            ui_log_cb=self._notify_log,
                            is_chess_active_cb=self._is_chess_active,
                        )
                    )
                    tg.create_task(
                        self.services.run_proactive_mode(
                            get_session_cb=lambda: self.session,
                            is_awake_cb=lambda: self.state.awake,
                            is_speaking_cb=lambda: self.audio.is_speaking,
                            get_last_user_speech_cb=lambda: self.state.last_user_speech,
                            get_session_log_cb=self.state.get_session_log_snapshot,
                            ui_log_cb=self._notify_log,
                            is_chess_active_cb=self._is_chess_active,
                        )
                    )
                    tg.create_task(
                        self.services.run_sleep_watch(
                            is_awake_cb=lambda: self.state.awake,
                            timeout=self.state.wake_sleep_timeout,
                            get_last_user_speech_cb=lambda: self.state.last_user_speech,
                            sleep_cb=self.sleep,
                            is_chess_active_cb=self._is_chess_active,
                        )
                    )
                    tg.create_task(self.services.run_memory_trimmer())
                    tg.create_task(
                        self.services.run_state_heartbeat(
                            self.awareness.record_heartbeat,
                            interval=60.0,
                        )
                    )
                    tg.create_task(
                        self.services.run_scheduler(
                            self.scheduler,
                            interval=20.0,
                        )
                    )
                    tg.create_task(
                        self.services.run_cenerentola_watch(
                            ui_log_cb=self._notify_log,
                            player=self.ui,
                        )
                    )
                    if self._dashboard:
                        tg.create_task(self._relay_phone_audio())

            except asyncio.CancelledError:
                raise
            except KeyboardInterrupt:
                raise
            except SystemExit:
                raise
            except BaseException as e:
                root_exc = _unwrap_exception(e)
                if _is_reconnect_signal(e) or _is_reconnect_signal(root_exc):
                    logger.info("Riconnessione volontaria richiesta.")
                    if not _keep_context_of(e) or not _keep_context_of(root_exc):
                        self.state.clear_resume_handle()
                    self.state.conn_backoff = 0
                    continue

                err_str = str(root_exc if root_exc is not e else e)
                exc_type_name = type(root_exc).__name__

                if resumed_with and (
                    "resum" in err_str.lower()
                    or "handle" in err_str.lower()
                    or "INVALID_ARGUMENT" in err_str
                    or "NOT_FOUND" in err_str
                ):
                    logger.warning("Ripristino sessione respinto — avvio sessione pulita")
                    self.ui.write_log(
                        "SYS: Impossibile ripristinare la conversazione precedente — avvio nuova sessione."
                    )
                    self.state.clear_resume_handle()
                    self.state.clear_session_log()
                    self.state.conn_backoff = 0
                    continue

                logger.error("Errore (%s): %s", exc_type_name, err_str)

                if _gemini.note_live_failure(live_model, err_str):
                    nxt = _gemini.live_model()
                    self.ui.write_log(
                        f"SYS: Passaggio al modello {nxt.split('/')[-1]} per esaurimento quota."
                        if nxt != live_model
                        else "SYS: Tutti i modelli live sono al limite — nuovo tentativo in corso."
                    )
                    self.state.conn_backoff = 0 if nxt != live_model else 15
                    if nxt == live_model:
                        await asyncio.sleep(self.state.conn_backoff)
                    continue

                if self.state.tuned_live and (
                    "INVALID_ARGUMENT" in err_str
                    or "Unknown name" in err_str
                    or "unexpected keyword" in err_str
                    or "realtime_input" in err_str.lower()
                    or "media_resolution" in err_str.lower()
                    or "thinking" in err_str.lower()
                ):
                    self.state.tuned_live = False
                    logger.warning("Parametri di tuning respinti — riconnessione standard.")
                    continue

                if self.state.enhanced_live and (
                    "INVALID_ARGUMENT" in err_str
                    or "proactiv" in err_str.lower()
                    or "Unknown name" in err_str
                    or "unexpected keyword" in err_str
                ):
                    self.state.enhanced_live = False
                    logger.warning("Audio proattivo respinto — riconnessione senza audio proattivo.")
                    continue

                self.ui.write_log(f"SYS: Errore di connessione ({e}) — riconnessione in corso...")
                self.state.conn_backoff = min(30, max(3, int(self.state.conn_backoff or 3) * 2))

            finally:
                self.session = None
                log_snapshot = self.state.get_summary_log_snapshot()
                if len(log_snapshot) >= 3:
                    self._track_task(self.services.save_session_summary(log_snapshot))

            self.audio.set_speaking(False)
            self.ui.set_state("SLEEPING")
            delay = self.state.conn_backoff
            logger.info("Riconnessione tra %ss...", delay)
            await asyncio.sleep(delay)


OctaviaLive = OctaviaEngine
JarvisLive = OctaviaEngine  # Alias per retrocompatibilità


def main():
    setup_logging()
    install_global_excepthook(logger)
    logger.info("Inizializzazione motore principale O.C.T.A.V.I.A.")

    ui = OctaviaUI()

    def runner():
        ui.wait_for_api_key()
        while True:
            try:
                octavia = OctaviaEngine(ui)
                asyncio.run(octavia.run())
            except KeyboardInterrupt:
                logger.info("Spegnimento manuale...")
                break
            except SystemExit:
                break
            except Exception as e:
                logger.critical(
                    "Errore nel motore principale: %s. Riavvio automatico in 3 secondi...",
                    e,
                    exc_info=True,
                )
                try:
                    ui.write_log(f"SYS: Errore del motore ({e}) — riavvio automatico in corso...")
                except Exception:
                    pass
                time.sleep(3)

    threading.Thread(target=runner, daemon=True, name="OctaviaEngineRunner").start()

    ui.root.mainloop()

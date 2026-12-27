"""
tests/test_barge_in.py — Test suite per Audio Full-Duplex, Barge-In Universale
e Follow-up Window (conversazione continua post-risposta).
"""
from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.audio_io import AudioStreamer, SEND_SAMPLE_RATE, pcm_level
from core.echo import EchoGuard, is_stop_keyword
from core.engine import OctaviaEngine
from core.session_state import SessionState


def _sine_pcm(freq_hz: float, duration_s: float = 0.064, sr: int = SEND_SAMPLE_RATE, amp: float = 4000.0) -> np.ndarray:
    t = np.arange(int(sr * duration_s), dtype=np.float32) / sr
    return (np.sin(2.0 * np.pi * freq_hz * t) * amp).astype(np.int16)


class _DummyUI:
    def __init__(self) -> None:
        self.muted = False
        self.states: list[str] = []
        self.logs: list[str] = []
        self.visemes_stopped = 0
        self.followup_events: list[tuple[bool, float]] = []
        self.audio_levels: list[float] = []
        self.on_push_to_talk = None
        self.ptt_hold = None
        self.on_text_command = None
        self.on_remote_clicked = None
        self.on_interrupt = None
        self.on_audio_device_change = None
        self.on_mute_change = None
        self.get_plugins = None
        self.get_plugin_settings = None
        self.request_say = None
        self.wake_is_ready = None
        self.wake_get_state = None
        self.on_wake_toggle = None
        self.on_wake_manual = None
        self.on_wake_install = None
        self.on_active_vision = None

    def set_state(self, st: str) -> None:
        self.states.append(st)

    def write_log(self, msg: str) -> None:
        self.logs.append(msg)

    def stop_visemes(self) -> None:
        self.visemes_stopped += 1

    def set_followup_window(self, active: bool, remaining_s: float = 0.0) -> None:
        self.followup_events.append((bool(active), float(remaining_s)))

    def set_audio_level(self, lvl: float) -> None:
        self.audio_levels.append(float(lvl))


def test_echo_guard_dynamic_vad_rejects_echo_and_triggers_barge_in_after_280ms():
    guard = EchoGuard()
    assert 250.0 <= guard.barge_in_duration_ms <= 300.0

    # La soglia VAD dinamica sale quando l'audio in uscita dalle casse è alto
    low_thr = guard.dynamic_vad_threshold(out_level=0.0)
    high_thr = guard.dynamic_vad_threshold(out_level=0.8)
    assert high_thr > low_thr

    # Simula output TTS a 300 Hz e warmup su puro eco della stessa banda
    tts_tone = _sine_pcm(300.0, duration_s=0.064, amp=3500.0)
    t = 100.0
    for _ in range(20):
        guard.note_output(tts_tone, SEND_SAMPLE_RATE, level=0.65, when=t)
        assert guard.detect_barge_in(
            tts_tone, SEND_SAMPLE_RATE, pcm_level(tts_tone), out_level=0.65, block_ms=64.0, when=t + 0.01
        ) is False
        t += 0.064

    # Ora l'utente parla in una banda spettrale distinta (2200 Hz, forte sopra soglia dinamica)
    user_voice = _sine_pcm(2200.0, duration_s=0.064, amp=6000.0)
    triggered_at = None
    for idx in range(1, 8):
        guard.note_output(tts_tone, SEND_SAMPLE_RATE, level=0.65, when=t)
        if guard.detect_barge_in(
            user_voice, SEND_SAMPLE_RATE, pcm_level(user_voice), out_level=0.65, block_ms=64.0, when=t + 0.01
        ):
            triggered_at = idx
            break
        t += 0.064

    # 5 blocchi da 64 ms = 320 ms (>= 280 ms), mai al primo blocco (<250 ms)
    assert triggered_at is not None
    assert triggered_at >= 4


def test_universal_barge_in_stops_audio_edge_tts_visemes_and_switches_session_state():
    ui = _DummyUI()
    state = SessionState(wake_enabled=True, awake=False)
    barge_reasons: list[str] = []

    streamer = AudioStreamer(
        ui,
        session_state=state,
        on_barge_in_cb=barge_reasons.append,
    )
    streamer.audio_in_queue = asyncio.Queue()
    streamer.audio_in_queue.put_nowait(b"\x01\x02" * 512)
    streamer.set_speaking(True)
    streamer.out_level = 0.5

    fake_edge = MagicMock()
    fake_edge.is_speaking.return_value = True

    # Forza una voce utente distinta (nessun eco in _hist -> passa subito is_user_speech)
    user_voice = _sine_pcm(1800.0, duration_s=0.064, amp=6500.0)

    with patch("edge_voice_manager._instance", fake_edge):
        triggered = False
        for _ in range(6):
            if streamer.process_mic_chunk_for_barge_in(user_voice, SEND_SAMPLE_RATE):
                triggered = True
                break

    assert triggered is True
    assert streamer.is_speaking is False
    assert streamer.audio_in_queue.empty()
    fake_edge.stop.assert_called_once()
    assert ui.visemes_stopped >= 1
    assert state.awake is True
    assert ui.states[-1] == "LISTENING"
    assert barge_reasons == ["voice_vad"]


def test_stop_keyword_barge_in():
    assert is_stop_keyword("Stop!") is True
    assert is_stop_keyword("Fermati") is True
    assert is_stop_keyword("Basta così") is True
    assert is_stop_keyword("Spiegami la glicolisi cellulare passo passo") is False

    ui = _DummyUI()
    state = SessionState(wake_enabled=True, awake=True)
    streamer = AudioStreamer(ui, session_state=state)
    streamer.set_speaking(True)

    assert streamer.check_stop_keyword("fermati") is True
    assert streamer.is_speaking is False
    assert ui.visemes_stopped >= 1


def test_followup_window_direct_question_and_timeout_to_wake_standby():
    ui = _DummyUI()
    with (
        patch("core.engine.get_wake_word_enabled", return_value=True),
        patch("core.engine.load_api_keys", return_value={"followup_window_seconds": 0.15}),
    ):
        engine = OctaviaEngine(ui)

    try:
        # 1. Simula risposta parlata terminata normalmente -> apre Follow-up Window
        engine.state.awake = True
        engine.audio.set_speaking(True)
        engine.audio.set_speaking(False)

        assert engine.state.is_followup_active() is True
        assert engine.state.awake is True
        assert ui.followup_events and ui.followup_events[-1][0] is True

        # 2. Se l'utente parla dentro la finestra -> consuma il follow-up e resta sveglio
        with patch.object(engine, "handle_user_command", return_value=False) as mock_cmd:
            engine._handle_transcribed_user_input("E dimmi anche la temperatura della CPU")
            mock_cmd.assert_called_once()

        assert engine.state.is_followup_active() is False
        assert engine.state.awake is True
        assert ui.followup_events[-1][0] is False

        # 3. Se l'utente NON parla entro la finestra -> scade e torna silenziosamente in attesa wake word
        engine.open_followup_window(duration_seconds=0.12)
        assert engine.state.is_followup_active() is True

        time.sleep(0.28)
        assert engine.state.is_followup_active() is False
        assert engine.state.awake is False
        assert ui.states[-1] == "SLEEPING"
        assert ui.followup_events[-1][0] is False
    finally:
        engine.cancel_followup_window()


def test_hud_canvas_stop_visemes_and_followup_indicator():
    from PyQt6.QtWidgets import QApplication
    from ui_components.canvas import HudCanvas

    app = QApplication.instance() or QApplication([])
    canvas = HudCanvas("OCTAVIA")
    try:
        canvas.push_visemes([(0.8, 0.7, 0.2), (0.6, 0.5, 0.1)], hop=0.02, at=time.time())
        canvas.speaking = True
        assert canvas._visemes is not None

        canvas.stop_visemes()
        assert canvas._visemes is None
        assert canvas.speaking is False
        assert canvas._live_amp == 0.0

        canvas.set_followup_active(True, 6.0)
        assert canvas.followup_active is True
        assert canvas.state == "FOLLOWUP"
    finally:
        canvas.close()

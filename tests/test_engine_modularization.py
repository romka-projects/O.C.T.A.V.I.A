"""
tests/test_engine_modularization.py — Test unitari per `SessionState`, `ResponsePipeline`
e verifica dell'interfaccia pubblica / assenza di import circolari in `core/engine.py`.
"""
from __future__ import annotations

import asyncio
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

root_dir = Path(__file__).resolve().parent.parent
if str(root_dir) not in sys.path:
    sys.path.insert(0, str(root_dir))

import pytest

from core.response_pipeline import (
    AUDIO_SLICE_BYTES,
    ResponsePipeline,
    clean_text_for_tts,
    is_tool_error_result,
)
from core.session_state import SessionState


# ── Test SessionState ────────────────────────────────────────────────────────


def test_session_state_wake_sleep_and_mute():
    state = SessionState(assistant_name="Octavia", wake_enabled=True)
    assert state.awake is False

    assert state.mark_awake() is True
    assert state.awake is True
    assert state.mark_awake() is False  # già sveglia

    assert state.mark_asleep(reason="timeout") is True
    assert state.awake is False
    assert state.mark_asleep(reason="timeout") is False  # già in standby

    state.set_muted(True)
    assert state.muted is True
    snap = state.wake_snapshot(wake_ready=True, detector_active=True)
    assert snap == {"enabled": True, "awake": False, "installed": True, "ready": True, "active": True}


def test_session_state_sleep_respects_wake_disabled():
    state = SessionState(wake_enabled=False, awake=True)
    assert state.mark_asleep(reason="timeout", force=False) is False
    assert state.awake is True
    assert state.mark_asleep(reason="timeout", force=True) is True
    assert state.awake is False


def test_session_state_context_single_turn_and_study_mode():
    state = SessionState(assistant_name="Octavia", single_turn_context=True)
    state.set_study_mode(True, action="quiz", topic="mitosi")
    assert state.study_mode is True
    assert state.study_action == "quiz"
    assert state.study_topic == "mitosi"

    state.record_user_message("Domanda 1")
    state.record_assistant_message("Risposta 1")
    state.record_user_message("Domanda 2")
    state.record_assistant_message("Risposta 2")

    # Con single_turn_context=True il log è limitato agli ultimi 2 messaggi
    assert state.get_session_log_snapshot() == ["User: Domanda 2", "Octavia: Risposta 2"]

    payload = state.build_user_payload("Ciao", pending_context=" [CTX]")
    assert "[COMANDO ATTUALE" in payload
    assert "Ciao [CTX]" in payload

    # Handle di ripristino disabilitato in single_turn_context
    state.update_resume_handle("handle-123")
    assert state.resume_handle is None

    state.reset_context()
    assert state.get_session_log_snapshot() == []
    assert state.study_mode is False
    assert state.study_topic == ""


def test_session_state_thread_safety_and_claims():
    state = SessionState(single_turn_context=False)
    assert state.claim_startup_greeting() is True
    assert state.claim_startup_greeting() is False
    assert state.claim_briefing() is True
    assert state.claim_briefing() is False

    errors: list[Exception] = []

    def worker(idx: int):
        try:
            for j in range(25):
                state.record_user_message(f"t{idx}-m{j}")
                state.touch_user_speech()
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    assert len(state.get_session_log_snapshot()) == 100


# ── Test ResponsePipeline ────────────────────────────────────────────────────


def test_clean_text_for_tts_and_tool_error_classifier():
    raw = "Ciao <ctrl42> **Romano**! Ecco `codice`:\n```python\nprint(1)\n```  Pronto."
    cleaned = clean_text_for_tts(raw)
    assert "<ctrl42>" not in cleaned
    assert "**" not in cleaned
    assert "print(1)" not in cleaned
    assert cleaned == "Ciao Romano! Ecco codice: Pronto."

    assert is_tool_error_result("Tool 'web_search' failed: timeout") is True
    assert is_tool_error_result("Errore di connessione") is True
    assert is_tool_error_result("error: bad input") is True
    assert is_tool_error_result("Unknown tool: foo") is True
    assert is_tool_error_result("Operazione completata con successo") is False


class _DummyVisemes:
    def __init__(self):
        self.fed: list[str] = []
        self.reset_count = 0

    def feed_text(self, txt: str):
        self.fed.append(txt)

    def reset(self):
        self.reset_count += 1


class _DummyUI:
    def __init__(self):
        self.logs: list[str] = []
        self.camera_stopped = False

    def write_log(self, msg: str):
        self.logs.append(msg)

    def stop_camera_stream(self):
        self.camera_stopped = True


class _DummyDispatcher:
    def __init__(self, tool_handler):
        self._tool_handler = tool_handler
        self.vision_close_pending = False
        self.vision_busy = False
        self.flushed = 0

    async def execute_tool(self, fc):
        return await self._tool_handler(fc)

    async def flush_pending_vision(self, session):
        self.flushed += 1


class _DummySession:
    def __init__(self, responses):
        self._responses = responses
        self.sent_tool_responses = []

    async def receive(self):
        for r in self._responses:
            yield r

    async def send_tool_response(self, function_responses):
        self.sent_tool_responses.append(function_responses)


def test_response_pipeline_audio_transcript_visemes_and_tools():
    async def _run():
        state = SessionState(assistant_name="Octavia", single_turn_context=False)
        state.init_turn_done_event()
        audio_queue: asyncio.Queue = asyncio.Queue()
        visemes = _DummyVisemes()
        audio = SimpleNamespace(
            interrupted=False,
            audio_in_queue=audio_queue,
            visemes=visemes,
            last_out_logged="",
        )
        ui = _DummyUI()
        user_inputs: list[str] = []
        reconnects: list[tuple[bool, str]] = []

        async def _exec_tool(fc):
            if fc.name == "boom":
                raise RuntimeError("esplosione simulata")
            return SimpleNamespace(response={"result": "OK"})

        dispatcher = _DummyDispatcher(_exec_tool)

        pipeline = ResponsePipeline(
            state=state,
            audio=audio,
            dispatcher=dispatcher,
            ui=ui,
            live_network_errors=(ConnectionError,),
            request_reconnect_cb=lambda keep_context=True, reason="": reconnects.append((keep_context, reason)),
            on_user_transcript_cb=user_inputs.append,
        )

        # Frame 1: audio + output/input transcription + tool call (uno ok, uno in eccezione)
        pcm_payload = b"\x01\x02" * (AUDIO_SLICE_BYTES + 10)
        fc_ok = SimpleNamespace(id="1", name="demo_tool", args={})
        fc_boom = SimpleNamespace(id="2", name="boom", args={})

        resp1 = SimpleNamespace(
            session_resumption_update=SimpleNamespace(resumable=True, new_handle="hdl-xyz"),
            data=pcm_payload,
            server_content=SimpleNamespace(
                output_transcription=SimpleNamespace(text="Ciao <ctrl1>Romano"),
                input_transcription=SimpleNamespace(text="Ehi Octavia"),
                turn_complete=True,
            ),
            tool_call=SimpleNamespace(function_calls=[fc_ok, fc_boom]),
        )

        session = _DummySession([resp1])
        await pipeline.consume_session(session)

        # Verifica slicing audio
        chunks = []
        while not audio_queue.empty():
            chunks.append(audio_queue.get_nowait())
        assert len(chunks) == 3
        assert len(chunks[0]) == AUDIO_SLICE_BYTES
        assert b"".join(chunks) == pcm_payload

        # Verifica ripristino handle, visemi, log UI e callback utente
        assert state.resume_handle == "hdl-xyz"
        assert visemes.fed == ["Ciao Romano"]
        assert user_inputs == ["Ehi Octavia"]
        assert "Tu: Ehi Octavia" in ui.logs
        assert "Octavia: Ciao Romano" in ui.logs

        # Verifica tool calls e fallback FunctionResponse su eccezione
        assert len(session.sent_tool_responses) == 1
        sent = session.sent_tool_responses[0]
        assert len(sent) == 2
        assert sent[1].name == "boom"
        assert "failed: esplosione simulata" in sent[1].response["result"]
        assert dispatcher.flushed == 1

        # A fine stream del server richiede riconnessione
        assert reconnects == [(True, "fine flusso live da server")]

    asyncio.run(_run())


def test_engine_public_interface_and_no_circular_imports():
    import core.engine as engine_mod

    assert hasattr(engine_mod, "OctaviaEngine")
    assert engine_mod.OctaviaLive is engine_mod.OctaviaEngine
    assert engine_mod.JarvisLive is engine_mod.OctaviaEngine
    assert callable(engine_mod.main)

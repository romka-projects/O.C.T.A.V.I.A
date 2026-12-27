"""
tests/test_trace_recorder.py — Suite di test per `core/trace_recorder.py`,
integrazione in `ResponsePipeline`, `core/gemini.py` ed endpoint `GET /api/traces`.
"""
from __future__ import annotations

import asyncio
import json
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

root_dir = Path(__file__).resolve().parent.parent
if str(root_dir) not in sys.path:
    sys.path.insert(0, str(root_dir))

from fastapi.testclient import TestClient

from core.response_pipeline import ResponsePipeline
from core.session_state import SessionState
from core.trace_recorder import (
    TraceEvent,
    TraceRecorder,
    build_trace_summary,
    estimate_cost_usd,
    extract_usage_tokens,
)
from dashboard.server import DashboardServer


def test_trace_recorder_lifecycle_jsonl_and_preload(tmp_path):
    log_file = tmp_path / "traces.jsonl"
    rec = TraceRecorder(log_path=log_file, max_in_memory=3)

    ctx = rec.start_trace("Dimmi che tempo fa a Napoli oggi" * 10, model="gemini-2.5-flash")
    rec.record_tool(ctx, "weather_report")
    rec.record_tool(ctx, "weather_report")  # deduplicato
    rec.record_tool(ctx, "save_memory")

    ev = rec.finish_trace(
        ctx,
        stt_ms=42.14,
        llm_ms=310.56,
        tokens_in=1000,
        tokens_out=500,
        status="ok",
    )
    assert isinstance(ev, TraceEvent)
    assert len(ev.prompt_preview) <= 120
    assert ev.tools_called == ["weather_report", "save_memory"]
    assert ev.stt_ms == 42.1
    assert ev.llm_ms == 310.6
    assert ev.total_ms >= 0.0
    assert ev.tokens_in == 1000
    assert ev.tokens_out == 500
    assert ev.estimated_cost_usd == estimate_cost_usd("gemini-2.5-flash", 1000, 500)
    assert ev.estimated_cost_usd > 0.0

    # Verifica file JSONL
    lines = log_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    parsed = json.loads(lines[0])
    assert parsed["trace_id"] == ev.trace_id
    assert parsed["tools_called"] == ["weather_report", "save_memory"]

    # Verifica cap max_in_memory=3 e ordine piu recente prima
    for i in range(4):
        c = rec.start_trace(f"req-{i}", model="gemini-2.5-flash-lite")
        rec.finish_trace(c, status="error" if i == 3 else "ok", error="boom" if i == 3 else None)

    recent = rec.get_recent(limit=10)
    assert len(recent) == 3
    assert recent[0]["prompt_preview"] == "req-3"
    assert recent[0]["status"] == "error"
    assert recent[0]["error"] == "boom"
    assert rec.get_recent(limit=0) == []

    # Verifica preload da disco su nuova istanza
    rec2 = TraceRecorder(log_path=log_file, max_in_memory=3)
    assert len(rec2.get_recent(limit=10)) == 3
    assert rec2.get_recent(limit=1)[0]["prompt_preview"] == "req-3"


def test_pricing_and_usage_extraction():
    assert estimate_cost_usd("gemini-2.5-flash-lite", 1_000_000, 1_000_000) == 0.375
    assert estimate_cost_usd("gemini-2.5-flash", 1_000_000, 1_000_000) == 0.75
    assert estimate_cost_usd("models/gemini-3.1-flash-live-preview", 1_000_000, 0) == 0.5
    assert estimate_cost_usd("gemini-2.5-flash", 0, 0) == 0.0

    fake_resp = SimpleNamespace(
        usage_metadata=SimpleNamespace(prompt_token_count=120, candidates_token_count=45)
    )
    assert extract_usage_tokens(fake_resp) == (120, 45)
    assert extract_usage_tokens(None) == (0, 0)


def test_trace_recorder_thread_safety(tmp_path):
    log_file = tmp_path / "concurrent_traces.jsonl"
    rec = TraceRecorder(log_path=log_file, max_in_memory=200)
    errors: list[Exception] = []

    def worker(tid: int):
        try:
            for i in range(20):
                ctx = rec.start_trace(f"t{tid}-req{i}", model="gemini-2.5-flash")
                rec.record_tool(ctx, f"tool_{i % 3}")
                rec.finish_trace(ctx, tokens_in=10, tokens_out=5)
                _ = rec.get_recent(limit=5)
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    assert len(rec.get_recent(limit=200)) == 100
    lines = log_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 100
    for ln in lines:
        assert "trace_id" in json.loads(ln)


def test_response_pipeline_records_live_turn_and_tools(tmp_path):
    rec = TraceRecorder(log_path=tmp_path / "live_traces.jsonl")

    class _DummyUI:
        def write_log(self, msg):
            pass

        def stop_camera_stream(self):
            pass

    class _DummyDispatcher:
        vision_close_pending = False
        vision_busy = False

        async def execute_tool(self, fc):
            return SimpleNamespace(response={"result": "OK"})

        async def flush_pending_vision(self, session):
            return False

    class _DummySession:
        def __init__(self, responses):
            self._responses = responses

        async def receive(self):
            for r in self._responses:
                yield r

        async def send_tool_response(self, function_responses):
            pass

    async def _run():
        state = SessionState(assistant_name="Octavia", single_turn_context=False)
        state.init_turn_done_event()
        audio = SimpleNamespace(
            interrupted=False,
            audio_in_queue=asyncio.Queue(),
            visemes=None,
            last_out_logged="",
        )
        pipeline = ResponsePipeline(
            state=state,
            audio=audio,
            dispatcher=_DummyDispatcher(),
            ui=_DummyUI(),
            live_network_errors=(ConnectionError,),
            request_reconnect_cb=lambda **kw: None,
            trace_recorder=rec,
        )
        pipeline.set_active_model("models/gemini-3.1-flash-live-preview")
        pipeline.start_request_trace("Apri Spotify")

        # Simula tool call prima del turn_complete (ordine reale Gemini Live)
        resp_tool = SimpleNamespace(
            tool_call=SimpleNamespace(function_calls=[SimpleNamespace(id="1", name="open_app", args={})]),
        )
        resp_done = SimpleNamespace(
            data=b"\x00\x01" * 16,
            usage_metadata=SimpleNamespace(prompt_token_count=200, candidates_token_count=80),
            server_content=SimpleNamespace(
                input_transcription=SimpleNamespace(text="Apri Spotify"),
                output_transcription=SimpleNamespace(text="Apro subito Spotify."),
                turn_complete=True,
            ),
        )
        await pipeline.consume_session(_DummySession([resp_tool, resp_done]))

    asyncio.run(_run())

    items = rec.get_recent(limit=10)
    assert len(items) == 1
    tr = items[0]
    assert tr["prompt_preview"] == "Apri Spotify"
    assert tr["model"] == "models/gemini-3.1-flash-live-preview"
    assert tr["tools_called"] == ["open_app"]
    assert tr["tokens_in"] == 200
    assert tr["tokens_out"] == 80
    assert tr["estimated_cost_usd"] > 0.0
    assert tr["status"] == "ok"


def test_gemini_call_records_trace_ok_and_error(tmp_path, monkeypatch):
    import core.gemini as gemini_mod
    import core.model_router as mr_mod
    import core.trace_recorder as tr_mod

    monkeypatch.delenv("OCTAVIA_OFFLINE", raising=False)
    monkeypatch.setattr(mr_mod.model_router, "offline_mode", False)
    isolated = TraceRecorder(log_path=tmp_path / "gemini_traces.jsonl")
    fake_resp = SimpleNamespace(
        text="42",
        usage_metadata=SimpleNamespace(prompt_token_count=50, candidates_token_count=10),
    )

    class _FakeModels:
        def generate_content(self, **kwargs):
            return fake_resp

    fake_client = SimpleNamespace(models=_FakeModels())

    with (
        patch.object(tr_mod, "trace_recorder", isolated),
        patch.object(gemini_mod, "client", return_value=fake_client),
        patch.object(gemini_mod, "_LADDERS", {gemini_mod.FAST: ("gemini-2.5-flash",)}),
        patch.object(gemini_mod, "_cooling", return_value=False),
    ):
        resp = gemini_mod.call("Quanto fa 6 per 7?", tier=gemini_mod.FAST, key="fake-key")
        assert resp is fake_resp

    items = isolated.get_recent(limit=5)
    assert len(items) == 1
    assert items[0]["model"] == "gemini-2.5-flash"
    assert items[0]["tokens_in"] == 50
    assert items[0]["tokens_out"] == 10
    assert items[0]["status"] == "ok"


def test_dashboard_traces_endpoint_auth_and_filters(tmp_path):
    rec = TraceRecorder(log_path=tmp_path / "dash_traces.jsonl")
    c1 = rec.start_trace("Prima richiesta", model="gemini-2.5-flash")
    rec.record_tool(c1, "web_search")
    rec.finish_trace(c1, llm_ms=120.0, tokens_in=300, tokens_out=100, status="ok")

    c2 = rec.start_trace("Richiesta fallita", model="gemini-2.5-flash-lite")
    rec.finish_trace(c2, llm_ms=45.0, status="error", error="timeout")

    srv = DashboardServer()
    srv.set_trace_recorder(rec)
    client = TestClient(srv.app)

    # Richiede autenticazione
    assert client.get("/api/traces").status_code == 401

    pin = srv.new_key(expiry_secs=120)
    token = client.post("/login", json={"pin": pin}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    res = client.get("/api/traces?limit=10", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["count"] == 2
    assert body["summary"]["error_count"] == 1
    assert body["traces"][0]["prompt_preview"] == "Richiesta fallita"
    assert body["traces"][1]["tools_called"] == ["web_search"]

    # Filtro status=error
    err_res = client.get("/api/traces?status=error", headers=headers)
    assert err_res.status_code == 200
    assert err_res.json()["count"] == 1
    assert err_res.json()["traces"][0]["status"] == "error"

    # Filtro model=flash-lite
    mod_res = client.get("/api/traces?model=flash-lite", headers=headers)
    assert mod_res.status_code == 200
    assert mod_res.json()["count"] == 1
    assert mod_res.json()["traces"][0]["model"] == "gemini-2.5-flash-lite"

    # Endpoint /api/traces/summary (401 senza auth, 200 con auth + metriche X-Ray)
    assert client.get("/api/traces/summary").status_code == 401
    c3 = rec.start_trace("Locale Ollama", model="ollama:llama3.2")
    rec.record_tool(c3, "web_search")
    rec.finish_trace(c3, llm_ms=80.0, tokens_in=100, tokens_out=50, status="ok")

    sum_res = client.get("/api/traces/summary?limit=100", headers=headers)
    assert sum_res.status_code == 200
    sbody = sum_res.json()
    assert sbody["ok"] is True
    assert sbody["total_requests"] == 3
    assert sbody["error_count"] == 1
    assert sbody["local_count"] == 1
    assert sbody["cloud_count"] == 2
    assert sbody["local_share_pct"] == 33.3
    assert sbody["top_tools"][0] == {"name": "web_search", "count": 2}
    assert build_trace_summary([])["total_requests"] == 0

    # Verifica presenza tab X-Ray / Traces in dashboard/static/app.html
    html = client.get("/").text
    assert 'id="traces-panel"' in html
    assert '/api/traces/summary' in html
    assert 'refreshTraces' in html

    srv._pomodoro.reset()

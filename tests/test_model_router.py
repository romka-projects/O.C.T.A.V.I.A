"""
tests/test_model_router.py — Test unitari e di integrazione per `core/model_router.py`,
fallback automatico Gemini -> Ollama, registrazione su `trace_recorder`, `GET /api/traces`
e persistenza configurazione in `memory/config_manager.py`.
"""
from __future__ import annotations

import io
import json
import sys
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

root_dir = Path(__file__).resolve().parent.parent
if str(root_dir) not in sys.path:
    sys.path.insert(0, str(root_dir))

import pytest
from fastapi.testclient import TestClient

from core.model_router import ModelRouter
from core.trace_recorder import TraceRecorder
from dashboard.server import DashboardServer


class _FakeHTTPResponse:
    def __init__(self, payload: dict, status: int = 200):
        self._raw = json.dumps(payload).encode("utf-8")
        self.status = status

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def test_model_router_primary_gemini_skips_ollama(monkeypatch):
    monkeypatch.delenv("OCTAVIA_OFFLINE", raising=False)
    router = ModelRouter(ollama_model="llama3.2", offline_mode=False)

    with patch("urllib.request.urlopen") as mock_open:
        text, used_model = router.generate(
            prompt="Ciao",
            gemini_fn=lambda: "Risposta da Gemini",
        )

    assert text == "Risposta da Gemini"
    assert used_model == "gemini"
    mock_open.assert_not_called()


def test_model_router_fallback_on_error_and_offline_mode():
    router = ModelRouter(
        ollama_url="http://localhost:11434/api/generate",
        ollama_model="qwen2.5:3b",
        offline_mode=False,
    )
    fake_resp = _FakeHTTPResponse(
        {"response": "Risposta locale Ollama", "prompt_eval_count": 32, "eval_count": 18}
    )

    def _failing_gemini():
        raise TimeoutError("429 RESOURCE_EXHAUSTED")

    with patch("urllib.request.urlopen", return_value=fake_resp) as mock_open:
        text, used_model = router.generate(
            prompt="Spiega la fotosintesi",
            gemini_fn=_failing_gemini,
            system_prompt="Rispondi in italiano",
        )

    assert text == "Risposta locale Ollama"
    assert used_model == "ollama:qwen2.5:3b"
    assert mock_open.call_count == 1

    # force_offline salta del tutto gemini_fn
    called = {"gemini": False}

    def _should_not_run():
        called["gemini"] = True
        return "nope"

    with patch("urllib.request.urlopen", return_value=_FakeHTTPResponse({"response": "Solo locale"})):
        text2, used_model2 = router.generate(
            prompt="Test offline",
            gemini_fn=_should_not_run,
            force_offline=True,
        )

    assert called["gemini"] is False
    assert text2 == "Solo locale"
    assert used_model2 == "ollama:qwen2.5:3b"


def test_model_router_ollama_unreachable_raises_runtime_error_and_availability_check():
    router = ModelRouter(ollama_url="http://localhost:11434/api/generate", ollama_model="llama3.2")

    with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("connection refused")):
        assert router.is_ollama_available() is False
        with pytest.raises(RuntimeError, match="Ollama non raggiungibile"):
            router.generate(
                prompt="Ciao",
                gemini_fn=lambda: (_ for _ in ()).throw(ConnectionError("offline")),
            )

    with patch("urllib.request.urlopen", return_value=_FakeHTTPResponse({"models": []}, status=200)):
        assert router.is_ollama_available() is True


def test_gemini_call_uses_primary_and_falls_back_to_ollama_with_trace(tmp_path):
    import core.gemini as gemini_mod
    import core.model_router as router_mod
    import core.trace_recorder as tr_mod
    import memory.config_manager as cfg_mod

    isolated_trace = TraceRecorder(log_path=tmp_path / "router_traces.jsonl")
    isolated_router = ModelRouter(ollama_model="llama3.2", offline_mode=False)

    # 1. Gemini primario fallisce con 429 -> fallback automatico su Ollama -> traccia registrata a costo $0
    class _FailingModels:
        def generate_content(self, **kwargs):
            raise RuntimeError("429 RESOURCE_EXHAUSTED")

    fake_client = SimpleNamespace(models=_FailingModels())
    fake_ollama = _FakeHTTPResponse(
        {"response": "Fallback locale ok", "prompt_eval_count": 40, "eval_count": 20}
    )

    with (
        patch.object(tr_mod, "trace_recorder", isolated_trace),
        patch.object(router_mod, "model_router", isolated_router),
        patch.object(cfg_mod, "get_offline_mode", return_value=False),
        patch.object(cfg_mod, "get_ollama_model", return_value="llama3.2"),
        patch.object(cfg_mod, "get_ollama_url", return_value="http://localhost:11434/api/generate"),
        patch.object(gemini_mod, "client", return_value=fake_client),
        patch.object(gemini_mod, "_LADDERS", {gemini_mod.FAST: ("gemini-2.5-flash",)}),
        patch.object(gemini_mod, "_cooling", return_value=False),
        patch("urllib.request.urlopen", return_value=fake_ollama),
    ):
        reply = gemini_mod.call("Ciao Octavia", tier=gemini_mod.FAST, key="fake-key")
        assert reply is not None
        assert reply.text == "Fallback locale ok"

    traces = isolated_trace.get_recent(limit=5)
    assert len(traces) == 1
    assert traces[0]["model"] == "ollama:llama3.2"
    assert traces[0]["tokens_in"] == 40
    assert traces[0]["tokens_out"] == 20
    assert traces[0]["estimated_cost_usd"] == 0.0
    assert traces[0]["status"] == "ok"

    # Verifica visibilita su GET /api/traces?model=ollama
    srv = DashboardServer()
    srv.set_trace_recorder(isolated_trace)
    client = TestClient(srv.app)
    pin = srv.new_key(expiry_secs=120)
    token = client.post("/login", json={"pin": pin}).json()["token"]
    res = client.get("/api/traces?model=ollama", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    assert res.json()["count"] == 1
    assert res.json()["traces"][0]["model"] == "ollama:llama3.2"
    srv._pomodoro.reset()

    # 2. Modalita offline attiva -> non tocca Gemini client, usa direttamente Ollama
    with (
        patch.object(tr_mod, "trace_recorder", isolated_trace),
        patch.object(router_mod, "model_router", isolated_router),
        patch.object(cfg_mod, "get_offline_mode", return_value=True),
        patch.object(cfg_mod, "get_ollama_model", return_value="llama3.2"),
        patch.object(cfg_mod, "get_ollama_url", return_value="http://localhost:11434/api/generate"),
        patch.object(gemini_mod, "client", side_effect=AssertionError("Gemini non deve essere chiamato in offline_mode")),
        patch("urllib.request.urlopen", return_value=_FakeHTTPResponse({"response": "Modalita offline OK"})),
    ):
        txt = gemini_mod.text("Che ore sono?", tier=gemini_mod.FAST, key="fake-key")
        assert txt == "Modalita offline OK"

    # 3. call_stream fallback su Ollama in modalita offline
    with (
        patch.object(tr_mod, "trace_recorder", isolated_trace),
        patch.object(router_mod, "model_router", isolated_router),
        patch.object(cfg_mod, "get_offline_mode", return_value=True),
        patch.object(cfg_mod, "get_ollama_model", return_value="llama3.2"),
        patch.object(cfg_mod, "get_ollama_url", return_value="http://localhost:11434/api/generate"),
        patch("urllib.request.urlopen", return_value=_FakeHTTPResponse({"response": "Stream offline OK"})),
    ):
        chunks = list(gemini_mod.call_stream("Ciao stream", tier=gemini_mod.FAST, key="fake-key"))
        assert chunks == ["Stream offline OK"]


def test_offline_and_ollama_config_persisted_in_preferences_only(tmp_path, monkeypatch):
    import memory.config_manager as cfg_mod

    monkeypatch.delenv("OCTAVIA_OFFLINE", raising=False)
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)
    monkeypatch.delenv("OLLAMA_URL", raising=False)
    monkeypatch.setattr(cfg_mod, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(cfg_mod, "CONFIG_FILE", tmp_path / "api_keys.json")
    monkeypatch.setattr(cfg_mod, "_cached_config", None)
    monkeypatch.setattr(cfg_mod, "_cached_config_sig", None)

    assert cfg_mod.get_offline_mode() is False
    assert cfg_mod.get_ollama_model() == "llama3.2"
    assert cfg_mod.get_ollama_url() == "http://localhost:11434/api/generate"

    cfg_mod.save_offline_mode(True)
    cfg_mod.save_ollama_model("gemma2:2b")
    cfg_mod.save_ollama_url("http://127.0.0.1:11434/api/generate")

    assert cfg_mod.get_offline_mode() is True
    assert cfg_mod.get_ollama_model() == "gemma2:2b"
    assert cfg_mod.get_ollama_url() == "http://127.0.0.1:11434/api/generate"

    # Le preferenze Ollama NON devono finire in secrets.json
    assert not (tmp_path / "secrets.json").exists()
    prefs = json.loads((tmp_path / "preferences.json").read_text(encoding="utf-8"))
    assert prefs["offline_mode"] is True
    assert prefs["ollama_model"] == "gemma2:2b"
    assert prefs["ollama_url"] == "http://127.0.0.1:11434/api/generate"

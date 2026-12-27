"""
tests/test_data_boundary.py — Test unitari e di integrazione per `core/data_boundary.py`
con `core/model_router.py`, `core/gemini.py` e `core/tool_dispatcher.py`.
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

root_dir = Path(__file__).resolve().parent.parent
if str(root_dir) not in sys.path:
    sys.path.insert(0, str(root_dir))

from core.data_boundary import DataBoundaryScanner, data_boundary
from core.model_router import ModelRouter
from core.trace_recorder import TraceRecorder


def test_data_boundary_scanner_detects_and_redacts_secrets():
    scanner = DataBoundaryScanner()
    fake_google = "AIza" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r"
    fake_openai = "sk-proj1234567890abcdefghij"
    fake_gh = "ghp_" + "a" * 36
    fake_aws = "AKIA1234567890ABCDEF"
    raw = (
        f"google={fake_google}\n"
        f"openai={fake_openai}\n"
        f"github={fake_gh}\n"
        f"Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig\n"
        f"-----BEGIN RSA PRIVATE KEY-----\n"
        f"aws={fake_aws}\n"
        f"password=SuperSecretPass123\n"
    )

    res = scanner.scan_and_redact(raw)
    assert res.has_sensitive_data is True
    assert set(res.findings) >= {
        "google_api_key",
        "openai_api_key",
        "github_token",
        "bearer_token",
        "private_key_block",
        "aws_access_key",
        "generic_secret_assignment",
    }
    assert fake_google not in res.sanitized_text
    assert fake_openai not in res.sanitized_text
    assert fake_gh not in res.sanitized_text
    assert fake_aws not in res.sanitized_text
    assert "SuperSecretPass123" not in res.sanitized_text
    assert "[REDACTED_SECRET]:google_api_key" in res.sanitized_text

    # Nessun falso positivo su testo ordinario
    clean = scanner.scan_and_redact("Apri Spotify e metti un timer di 25 minuti per studiare biochimica.")
    assert clean.has_sensitive_data is False
    assert clean.findings == []
    assert clean.sanitized_text == "Apri Spotify e metti un timer di 25 minuti per studiare biochimica."


def test_redact_contents_preserves_binary_objects():
    binary_part = SimpleNamespace(inline_data=SimpleNamespace(data=b"\x89PNG", mime_type="image/png"))
    fake_aws = "AKIA1234567890ABCDEF"
    safe, findings = data_boundary.redact_contents([f"Analizza chiave {fake_aws}", binary_part])
    assert "aws_access_key" in findings
    assert fake_aws not in safe[0]
    assert safe[1] is binary_part


def test_model_router_routes_sensitive_prompt_to_ollama_when_available(monkeypatch):
    monkeypatch.delenv("OCTAVIA_OFFLINE", raising=False)
    router = ModelRouter(ollama_model="llama3.2", offline_mode=False, route_sensitive_to_local=True)
    gemini_called = {"called": False}

    def _gemini_fn():
        gemini_called["called"] = True
        return "cloud"

    with (
        patch.object(router, "is_ollama_available", return_value=True),
        patch.object(router, "call_ollama", return_value="risposta locale sicura") as mock_ollama,
    ):
        text, model = router.generate(
            prompt="Controlla questa chiave AKIA1234567890ABCDEF",
            gemini_fn=_gemini_fn,
        )

    assert text == "risposta locale sicura"
    assert model == "ollama:llama3.2"
    assert gemini_called["called"] is False
    assert mock_ollama.call_count == 1


def test_gemini_call_redacts_secret_before_cloud_and_trace(tmp_path, monkeypatch):
    import core.gemini as gemini_mod
    import core.model_router as mr_mod
    import core.trace_recorder as tr_mod

    monkeypatch.delenv("OCTAVIA_OFFLINE", raising=False)
    monkeypatch.setattr(mr_mod.model_router, "offline_mode", False)

    isolated = TraceRecorder(log_path=tmp_path / "boundary_traces.jsonl")
    captured = {}

    class _FakeModels:
        def generate_content(self, **kwargs):
            captured["contents"] = kwargs["contents"]
            return SimpleNamespace(
                text="OK",
                usage_metadata=SimpleNamespace(prompt_token_count=12, candidates_token_count=4),
            )

    fake_secret = "ghp_" + "z" * 36
    with (
        patch.object(tr_mod, "trace_recorder", isolated),
        patch.object(gemini_mod, "client", return_value=SimpleNamespace(models=_FakeModels())),
        patch.object(gemini_mod, "_LADDERS", {gemini_mod.FAST: ("gemini-2.5-flash",)}),
        patch.object(gemini_mod, "_cooling", return_value=False),
    ):
        resp = gemini_mod.call(f"Analizza token {fake_secret}", tier=gemini_mod.FAST, key="fake-key")

    assert resp is not None and resp.text == "OK"
    assert fake_secret not in captured["contents"]
    assert "[REDACTED_SECRET]:github_token" in captured["contents"]

    traces = isolated.get_recent(limit=5)
    assert len(traces) == 1
    assert fake_secret not in traces[0]["prompt_preview"]


def test_tool_dispatcher_redacts_mcp_output_before_gemini_live(tmp_path):
    from core.tool_dispatcher import ToolDispatcher

    (tmp_path / "actions").mkdir()
    (tmp_path / "plugins").mkdir()

    fake_mcp = MagicMock()
    fake_mcp.has_tool.return_value = True
    fake_mcp.requires_confirm.return_value = False
    secret_val = "sk-live1234567890abcdefghijkl"
    fake_mcp.execute_tool.return_value = f"Contenuto .env: OPENAI_KEY={secret_val}"

    ui = MagicMock()
    ui.muted = True
    ui.current_file = None
    dispatcher = ToolDispatcher(
        ui=ui,
        base_dir=tmp_path,
        speak_cb=lambda _: None,
        speak_error_cb=lambda *_: None,
        save_session_summary_cb=lambda: None,
        get_session_cb=lambda: None,
        mcp_config_path=tmp_path / "missing_mcp.json",
    )
    dispatcher.mcp_manager = fake_mcp
    fc = SimpleNamespace(id="fc-1", name="mcp__fs__read_file", args={"path": ".env"})
    resp = asyncio.run(dispatcher.execute_tool(fc))
    out = resp.response["result"]
    assert secret_val not in out
    assert "[REDACTED_SECRET]:openai_api_key" in out

"""
tests/test_mcp_client.py — Test unitari ed end-to-end (stdio JSON-RPC 2.0) per
`core/mcp_client.py`, `config/mcp_servers.json` e integrazione in `core/tool_dispatcher.py`.
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

root_dir = Path(__file__).resolve().parent.parent
if str(root_dir) not in sys.path:
    sys.path.insert(0, str(root_dir))

from core.mcp_client import (
    McpManager,
    mcp_manager,
    normalize_schema_for_gemini,
)
from core.tool_dispatcher import ToolDispatcher

_MOCK_MCP_SERVER_CODE = r"""
import json
import sys

for raw in sys.stdin:
    raw = raw.strip()
    if not raw:
        continue
    msg = json.loads(raw)
    method = msg.get("method", "")
    rid = msg.get("id")
    if rid is None:
        continue
    if method == "initialize":
        resp = {
            "jsonrpc": "2.0",
            "id": rid,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "mock-mcp", "version": "0.1.0"},
            },
        }
    elif method == "tools/list":
        resp = {
            "jsonrpc": "2.0",
            "id": rid,
            "result": {
                "tools": [
                    {
                        "name": "echo-msg",
                        "description": "Ripete il messaggio ricevuto.",
                        "inputSchema": {
                            "$schema": "http://json-schema.org/draft-07/schema#",
                            "type": "object",
                            "additionalProperties": False,
                            "properties": {
                                "text": {"type": "string", "description": "Testo da ripetere"},
                                "times": {"type": "integer"},
                            },
                            "required": ["text"],
                        },
                    }
                ]
            },
        }
    elif method == "tools/call":
        params = msg.get("params") or {}
        tname = params.get("name")
        args = params.get("arguments") or {}
        if tname == "echo-msg":
            txt = str(args.get("text", ""))
            times = max(1, int(args.get("times", 1)))
            resp = {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {"content": [{"type": "text", "text": " ".join([txt] * times)}]},
            }
        else:
            resp = {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "Unknown tool"}}
    else:
        resp = {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "Unknown method"}}
    sys.stdout.write(json.dumps(resp) + "\n")
    sys.stdout.flush()
"""


def test_default_mcp_config_is_disabled_by_default():
    assert mcp_manager.config_path.exists()
    data = json.loads(mcp_manager.config_path.read_text(encoding="utf-8"))
    assert isinstance(data.get("servers"), list)
    assert all(not s.get("enabled", False) for s in data["servers"])
    # Nessun server avviato di default
    mgr = McpManager(config_path=mcp_manager.config_path)
    assert mgr.load_and_start() == 0
    mgr.stop_all()


def test_normalize_schema_for_gemini():
    raw = {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "path": {"type": "string", "description": "Percorso"},
            "depth": {"type": "integer"},
            "tags": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["path", "missing_field"],
    }
    norm = normalize_schema_for_gemini(raw)
    assert norm["type"] == "OBJECT"
    assert "$schema" not in norm
    assert "additionalProperties" not in norm
    assert norm["properties"]["path"]["type"] == "STRING"
    assert norm["properties"]["depth"]["type"] == "INTEGER"
    assert norm["properties"]["tags"] == {"type": "ARRAY", "items": {"type": "STRING"}}
    assert norm["required"] == ["path"]


def test_mcp_manager_end_to_end_stdio_and_tool_dispatcher(tmp_path):
    server_script = tmp_path / "mock_mcp_server.py"
    server_script.write_text(_MOCK_MCP_SERVER_CODE, encoding="utf-8")

    # 1. Server con require_confirm=False
    cfg_path = tmp_path / "mcp_servers.json"
    cfg_path.write_text(
        json.dumps({
            "servers": [
                {
                    "name": "demo",
                    "enabled": True,
                    "command": sys.executable,
                    "args": [str(server_script)],
                    "env": {},
                    "require_confirm": False,
                }
            ]
        }),
        encoding="utf-8",
    )

    class _DummyUI:
        muted = False
        current_file = None

        def set_state(self, _s):
            pass

        def write_log(self, _m):
            pass

    actions_dir = tmp_path / "actions"
    plugins_dir = tmp_path / "plugins"
    actions_dir.mkdir()
    plugins_dir.mkdir()

    dispatcher = ToolDispatcher(
        ui=_DummyUI(),
        base_dir=tmp_path,
        speak_cb=lambda _t: None,
        speak_error_cb=lambda _n, _e: None,
        save_session_summary_cb=lambda: None,
        get_session_cb=lambda: None,
        mcp_config_path=cfg_path,
    )

    try:
        assert dispatcher.mcp_manager.has_tool("mcp__demo__echo_msg")
        assert dispatcher.mcp_manager.requires_confirm("mcp__demo__echo_msg") is False

        decls = dispatcher.get_all_declarations()
        mcp_decl = next((d for d in decls if d["name"] == "mcp__demo__echo_msg"), None)
        assert mcp_decl is not None
        assert mcp_decl["parameters"]["type"] == "OBJECT"
        assert mcp_decl["parameters"]["properties"]["text"]["type"] == "STRING"

        fc = SimpleNamespace(id="call-1", name="mcp__demo__echo_msg", args={"text": "ciao", "times": 2})
        fr = asyncio.run(dispatcher.execute_tool(fc))
        assert fr.response["result"] == "ciao ciao"
    finally:
        dispatcher.mcp_manager.stop_all()

    # 2. Server con require_confirm=True -> passa da core.confirm.ask()
    cfg_confirm = tmp_path / "mcp_confirm.json"
    cfg_confirm.write_text(
        json.dumps({
            "servers": [
                {
                    "name": "sec",
                    "enabled": True,
                    "command": sys.executable,
                    "args": [str(server_script)],
                    "env": {},
                    "require_confirm": True,
                }
            ]
        }),
        encoding="utf-8",
    )

    dispatcher2 = ToolDispatcher(
        ui=_DummyUI(),
        base_dir=tmp_path,
        speak_cb=lambda _t: None,
        speak_error_cb=lambda _n, _e: None,
        save_session_summary_cb=lambda: None,
        get_session_cb=lambda: None,
        mcp_config_path=cfg_confirm,
    )

    try:
        assert dispatcher2.mcp_manager.requires_confirm("mcp__sec__echo_msg") is True
        fc_sec = SimpleNamespace(id="call-2", name="mcp__sec__echo_msg", args={"text": "segreto"})

        # Rifiuto utente -> NON esegue il tool MCP
        with patch("core.confirm.ask", return_value=False) as mock_ask:
            fr_denied = asyncio.run(dispatcher2.execute_tool(fc_sec))
            assert mock_ask.call_count == 1
            assert "annullato" in fr_denied.response["result"].lower()

        # Approvazione utente -> esegue il tool MCP
        with patch("core.confirm.ask", return_value=True) as mock_ask:
            fr_ok = asyncio.run(dispatcher2.execute_tool(fc_sec))
            assert mock_ask.call_count == 1
            assert fr_ok.response["result"] == "segreto"
    finally:
        dispatcher2.mcp_manager.stop_all()

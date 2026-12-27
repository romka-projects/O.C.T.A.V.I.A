"""
tests/test_android_pilot.py — Test del ponte WebSocket PC -> Android Pilot Mode
(`dashboard/server.py` `send_pilot_action` / `POST /api/pilot/action`) e del tool
`android_pilot` in `core/tool_dispatcher.py`.
"""
from __future__ import annotations

import asyncio
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

root_dir = Path(__file__).resolve().parent.parent
if str(root_dir) not in sys.path:
    sys.path.insert(0, str(root_dir))

from fastapi.testclient import TestClient

from core.tool_dispatcher import ToolDispatcher
from dashboard.server import DashboardServer


def test_dashboard_pilot_endpoint_auth_validation_and_websocket_roundtrip():
    srv = DashboardServer()
    with TestClient(srv.app) as client:
        # Richiede autenticazione
        assert client.post("/api/pilot/action", json={"action": "read_screen"}).status_code == 401

        pin = srv.new_key(expiry_secs=120)
        token = client.post("/login", json={"pin": pin}).json()["token"]
        headers = {"Authorization": f"Bearer {token}"}

        # Azione non valida -> 400
        bad = client.post("/api/pilot/action", json={"action": "format_phone"}, headers=headers)
        assert bad.status_code == 400

        # Nessuno smartphone connesso -> 503
        no_phone = client.post("/api/pilot/action", json={"action": "read_screen"}, headers=headers)
        assert no_phone.status_code == 503
        assert no_phone.json()["ok"] is False

        # Round-trip completo con finto client Android su WebSocket /ws (stesso event loop del TestClient)
        with client.websocket_connect(f"/ws?token={token}") as ws:
            resp_box: dict = {}

            def _trigger_rest():
                resp_box["res"] = client.post(
                    "/api/pilot/action",
                    json={"action": "click_text", "target": "Conferma", "timeout_sec": 3.0},
                    headers=headers,
                )

            t = threading.Thread(target=_trigger_rest)
            t.start()

            # Lo smartphone riceve `pilot_action` e risponde con `pilot_result`
            received = None
            for _ in range(10):
                msg = ws.receive_json()
                if msg.get("type") == "pilot_action":
                    received = msg
                    break

            assert received is not None
            assert received["action"] == "click_text"
            assert received["target"] == "Conferma"
            ws.send_json({
                "type": "pilot_result",
                "action_id": received["action_id"],
                "action": "click_text",
                "ok": True,
                "output": "Click su 'Conferma' eseguito.",
            })

            t.join(timeout=5.0)
            res = resp_box["res"]
            assert res.status_code == 200
            body = res.json()
            assert body["ok"] is True
            assert "Conferma" in body["output"]

    srv._pomodoro.reset()


def test_tool_dispatcher_android_pilot_read_and_confirm_gate(tmp_path):
    (tmp_path / "actions").mkdir()
    (tmp_path / "plugins").mkdir()
    mcp_cfg = tmp_path / "mcp_servers.json"
    mcp_cfg.write_text('{"servers": []}', encoding="utf-8")

    class _DummyUI:
        muted = False
        current_file = None

        def set_state(self, _s):
            pass

        def write_log(self, _m):
            pass

    calls: list[tuple[str, str]] = []

    class _FakeDashboard:
        async def send_pilot_action(self, action: str, target: str = "", timeout_sec: float = 12.0):
            calls.append((action, target))
            if action == "read_screen":
                return {"ok": True, "output": "WhatsApp\nCiao Romano"}
            return {"ok": True, "output": f"Eseguito {action} ({target})"}

    fake_dash = _FakeDashboard()
    dispatcher = ToolDispatcher(
        ui=_DummyUI(),
        base_dir=tmp_path,
        speak_cb=lambda _t: None,
        speak_error_cb=lambda _n, _e: None,
        save_session_summary_cb=lambda: None,
        get_session_cb=lambda: None,
        get_dashboard_cb=lambda: fake_dash,
        mcp_config_path=mcp_cfg,
    )

    # Dichiarazione presente tra i tool Gemini
    decls = dispatcher.get_all_declarations()
    assert any(d["name"] == "android_pilot" for d in decls)

    # 1. read_screen -> nessuna conferma richiesta
    with patch("core.confirm.ask") as mock_ask:
        fr_read = asyncio.run(
            dispatcher.execute_tool(SimpleNamespace(id="p1", name="android_pilot", args={"action": "read_screen"}))
        )
        mock_ask.assert_not_called()
        assert "WhatsApp" in fr_read.response["result"]

    # 2. click_text con rifiuto -> non invia al telefono
    with patch("core.confirm.ask", return_value=False) as mock_ask:
        fr_deny = asyncio.run(
            dispatcher.execute_tool(
                SimpleNamespace(id="p2", name="android_pilot", args={"action": "click_text", "target": "Invia"})
            )
        )
        assert mock_ask.call_count == 1
        assert "annullata" in fr_deny.response["result"].lower()
        assert ("click_text", "Invia") not in calls

    # 3. click_text con approvazione -> invia al telefono
    with patch("core.confirm.ask", return_value=True) as mock_ask:
        fr_ok = asyncio.run(
            dispatcher.execute_tool(
                SimpleNamespace(id="p3", name="android_pilot", args={"action": "click_text", "target": "Invia"})
            )
        )
        assert mock_ask.call_count == 1
        assert "Eseguito click_text" in fr_ok.response["result"]
        assert ("click_text", "Invia") in calls

"""
tests/test_dashboard_remote.py — Test degli endpoint REST/PWA di `dashboard/server.py`
(telemetria, media, timer Z.O.N.E., comando remoto/appunti/open_url e sicurezza auth).
"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

root_dir = Path(__file__).resolve().parent.parent
if str(root_dir) not in sys.path:
    sys.path.insert(0, str(root_dir))

import pytest
from fastapi.testclient import TestClient

from dashboard.server import DashboardServer


@pytest.fixture
def auth_client():
    srv = DashboardServer()
    pin = srv.new_key(expiry_secs=120)
    client = TestClient(srv.app)

    login_res = client.post("/login", json={"pin": pin})
    assert login_res.status_code == 200
    token = login_res.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    yield srv, client, headers
    srv._pomodoro.reset()


def test_dashboard_requires_auth_on_all_remote_endpoints():
    srv = DashboardServer()
    client = TestClient(srv.app)

    assert client.get("/api/telemetry").status_code == 401
    assert client.get("/api/media/state").status_code == 401
    assert client.post("/api/media/control", json={"action": "play_pause"}).status_code == 401
    assert client.post("/api/zone/control", json={"action": "start"}).status_code == 401
    assert client.post("/api/remote/command", json={"text": "ciao"}).status_code == 401


def test_telemetry_endpoint(auth_client):
    _srv, client, headers = auth_client
    res = client.get("/api/telemetry", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is True
    assert "cpu_percent" in data
    assert "ram_percent" in data
    assert "modules" in data
    assert "zone_timer" in data["modules"]
    assert "music" in data["modules"]


def test_media_state_and_control_endpoints(auth_client):
    _srv, client, headers = auth_client
    res = client.get("/api/media/state", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert "state" in body
    assert "volume" in body

    vol_res = client.post("/api/media/control", json={"action": "volume", "volume": 65}, headers=headers)
    assert vol_res.status_code == 200
    assert vol_res.json()["ok"] is True
    assert vol_res.json()["volume"] == 65

    bad_res = client.post("/api/media/control", json={"action": "unknown_xyz"}, headers=headers)
    assert bad_res.status_code == 400


def test_zone_timer_control_endpoints(auth_client):
    _srv, client, headers = auth_client

    start_res = client.post(
        "/api/zone/control",
        json={"action": "start", "duration_minutes": 15, "mode": "light"},
        headers=headers,
    )
    assert start_res.status_code == 200
    d_start = start_res.json()
    assert d_start["ok"] is True
    assert d_start["state"] == "FOCUS"
    assert d_start["running"] is True
    assert 14 * 60 <= d_start["time_left"] <= 15 * 60

    pause_res = client.post("/api/zone/control", json={"action": "pause"}, headers=headers)
    assert pause_res.status_code == 200
    assert pause_res.json()["running"] is False

    reset_res = client.post("/api/zone/control", json={"action": "reset"}, headers=headers)
    assert reset_res.status_code == 200
    assert reset_res.json()["state"] == "IDLE"
    assert reset_res.json()["time_left"] == 0


def test_remote_command_clipboard_and_safe_open_url(auth_client):
    srv, client, headers = auth_client

    # 1. Comando diretto a Octavia
    cmd_res = client.post(
        "/api/remote/command",
        json={"mode": "command", "text": "Che ore sono?"},
        headers=headers,
    )
    assert cmd_res.status_code == 200
    assert cmd_res.json()["queued"] is True
    assert srv._command_queue.get_nowait() == "Che ore sono?"

    # 2. Incolla negli appunti PC (mock pyperclip per non alterare gli appunti utente durante i test)
    with patch("pyperclip.copy") as mock_copy:
        clip_res = client.post(
            "/api/remote/command",
            json={"mode": "clipboard", "text": "Nota dallo smartphone"},
            headers=headers,
        )
        assert clip_res.status_code == 200
        assert clip_res.json()["ok"] is True
        mock_copy.assert_called_once_with("Nota dallo smartphone")

    # 3. Apri URL: accetta https://, rifiuta schemi pericolosi (file://)
    with patch("dashboard.server.webbrowser.open", return_value=True) as mock_open:
        ok_url = client.post(
            "/api/remote/command",
            json={"mode": "open_url", "text": "https://example.com/study"},
            headers=headers,
        )
        assert ok_url.status_code == 200
        assert ok_url.json()["ok"] is True
        mock_open.assert_called_once_with("https://example.com/study")

    bad_url = client.post(
        "/api/remote/command",
        json={"mode": "open_url", "text": "file:///C:/Windows/System32/cmd.exe"},
        headers=headers,
    )
    assert bad_url.status_code == 400


def test_pwa_html_renders_remote_hud_sections(auth_client):
    _srv, client, _headers = auth_client
    res = client.get("/")
    assert res.status_code == 200
    html = res.text
    assert 'id="remote-panel"' in html
    assert '/api/telemetry' in html
    assert '/api/media/control' in html
    assert '/api/zone/control' in html
    assert '/api/remote/command' in html


def test_health_auth_pair_and_tailscale_cors():
    srv = DashboardServer()
    client = TestClient(srv.app)

    # 1. Health-check pubblico + CORS per IP Tailscale (100.x.y.z) e MagicDNS (*.ts.net)
    h_ip = client.get("/api/health", headers={"Origin": "https://100.84.12.5:8000"})
    assert h_ip.status_code == 200
    assert h_ip.json()["ok"] is True
    assert h_ip.headers.get("access-control-allow-origin") == "https://100.84.12.5:8000"

    h_dns = client.get("/api/health", headers={"Origin": "https://desktop-octavia.tail1234.ts.net:8000"})
    assert h_dns.status_code == 200
    assert h_dns.headers.get("access-control-allow-origin") == "https://desktop-octavia.tail1234.ts.net:8000"

    # 2. Pairing nativo Android su /api/auth/pair
    pin = srv.new_key(expiry_secs=120)
    pair_res = client.post("/api/auth/pair", json={"pin": pin, "device_name": "Pixel 9"})
    assert pair_res.status_code == 200
    body = pair_res.json()
    assert body["ok"] is True
    assert body["device_token"]
    assert client.get("/api/telemetry", headers={"Authorization": f"Bearer {body['device_token']}"}).status_code == 200


def test_persistent_dashboard_pin_and_tailscale_remote_info(tmp_path: Path, monkeypatch):
    import json
    import socket
    from types import SimpleNamespace
    import memory.config_manager as cfg_mod

    fake_cfg = tmp_path / "api_keys.json"
    fake_cfg.write_text(json.dumps({"assistant_name": "Octavia"}), encoding="utf-8")
    monkeypatch.setattr(cfg_mod, "CONFIG_FILE", fake_cfg)
    monkeypatch.setattr(cfg_mod, "_cached_config", {})

    # 1. Generazione automatica persistente a 6 cifre
    pin1 = cfg_mod.get_dashboard_pin(auto_create=True)
    assert len(pin1) == 6 and pin1.isdigit()
    assert cfg_mod.get_dashboard_pin() == pin1

    srv = DashboardServer()
    client = TestClient(srv.app)

    # Valida il PIN persistente sia su /api/auth/pair sia su /login (riutilizzabile)
    r1 = client.post("/api/auth/pair", json={"pin": pin1, "device_name": "Android"})
    assert r1.status_code == 200 and r1.json()["device_token"]
    r2 = client.post("/login", json={"pin": pin1})
    assert r2.status_code == 200 and r2.json()["token"]

    # Modifica / rigenerazione PIN invalida il vecchio
    new_pin = srv.set_dashboard_pin("994411")
    assert new_pin == "994411"
    assert client.post("/api/auth/pair", json={"pin": "994411"}).status_code == 200

    # 2. get_remote_connection_info con Tailscale attivo (100.84.12.5) e inattivo
    fake_ifaces = {
        "Wi-Fi": [SimpleNamespace(family=socket.AF_INET, address="192.168.1.42")],
        "Tailscale": [SimpleNamespace(family=socket.AF_INET, address="100.84.12.5")],
    }
    with patch("psutil.net_if_addrs", return_value=fake_ifaces):
        info = srv.get_remote_connection_info()
    assert info["pin"] == "994411"
    assert info["tailscale_url"] is not None and "100.84.12.5" in info["tailscale_url"]
    qr_data = json.loads(info["qr_payload"])
    assert qr_data["pin"] == "994411"
    assert qr_data["local_url"] == info["local_url"]
    assert qr_data["tailscale_url"] == info["tailscale_url"]

    with patch("psutil.net_if_addrs", return_value={"Wi-Fi": [SimpleNamespace(family=socket.AF_INET, address="192.168.1.42")]}):
        info_no_ts = srv.get_remote_connection_info()
    assert info_no_ts["tailscale_url"] is None


def test_remote_key_overlay_ui_pin_controls_and_smart_qr(tmp_path: Path, monkeypatch):
    import json
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    import memory.config_manager as cfg_mod
    from PyQt6.QtWidgets import QApplication, QLineEdit
    from ui_components.overlays import RemoteKeyOverlay

    fake_cfg = tmp_path / "api_keys.json"
    fake_cfg.write_text(json.dumps({"dashboard_pin": "123456"}), encoding="utf-8")
    monkeypatch.setattr(cfg_mod, "CONFIG_FILE", fake_cfg)
    monkeypatch.setattr(cfg_mod, "_cached_config", {})

    app = QApplication.instance() or QApplication([])
    ov = RemoteKeyOverlay(
        url="https://192.168.1.42:8000",
        key="123456",
        tailscale_url="https://100.84.12.5:8000",
    )
    try:
        # PIN nascosto di default -> mostra con pulsante occhio
        assert ov._pin_input.echoMode() == QLineEdit.EchoMode.Password
        ov._btn_toggle_pin.click()
        assert ov._pin_input.echoMode() == QLineEdit.EchoMode.Normal

        # Tailscale rilevato e pulsante copia abilitato
        assert "100.84.12.5:8000" in ov._tailscale_lbl.text()
        assert ov._btn_copy_tailscale.isEnabled() is True

        # Smart QR contiene JSON valido con local_url, tailscale_url e pin
        qr_obj = json.loads(ov.build_smart_qr_payload())
        assert qr_obj == {
            "local_url": "https://192.168.1.42:8000",
            "tailscale_url": "https://100.84.12.5:8000",
            "pin": "123456",
        }

        # Rigenera PIN aggiorna subito config e Smart QR
        ov._btn_regen_pin.click()
        assert len(ov._pin) == 6
        assert json.loads(ov.build_smart_qr_payload())["pin"] == ov._pin
        assert json.loads(fake_cfg.read_text(encoding="utf-8"))["dashboard_pin"] == ov._pin

        # Stato "Tailscale non rilevato"
        ov._apply_remote_info({"tailscale_url": None})
        assert "Tailscale non rilevato" in ov._tailscale_lbl.text()
        assert ov._btn_copy_tailscale.isEnabled() is False
    finally:
        ov.close()


def test_system_pulse_endpoint_auth_and_payload(tmp_path):
    from core.remote_approval import RemoteApprovalBridge
    from core.trace_recorder import TraceRecorder

    bridge = RemoteApprovalBridge(default_timeout_sec=15.0)
    req_id = bridge.register_pending("restart", "Test pulse")
    rec = TraceRecorder(log_path=tmp_path / "pulse_traces.jsonl")
    ctx = rec.start_trace("Test pulse", model="gemini-2.5-flash")
    rec.finish_trace(ctx, llm_ms=120.0, status="ok")

    from fastapi.testclient import TestClient
    from dashboard.server import DashboardServer

    srv = DashboardServer()
    srv._tokens.add("pulse-tok")
    headers = {"Authorization": "Bearer pulse-tok"}
    client = TestClient(srv.app)
    srv.set_approval_bridge(bridge)
    srv.set_trace_recorder(rec)

    try:
        # Senza auth -> 401
        assert client.get("/api/system/pulse").status_code == 401

        # Con auth -> 200 con tutti i blocchi popolati
        r = client.get("/api/system/pulse?check_ollama=false", headers=headers)
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is True
        assert body["status"] == "ok"
        assert isinstance(body["timestamp"], int)
        assert isinstance(body["offline_mode"], bool)
        assert body["active_persona"]
        assert body["pending_approvals"] == 1
        assert "active_servers" in body["mcp"]
        assert body["traces"]["recent_count"] == 1
        assert body["traces"]["recent_errors"] == 0
        assert body["traces"]["last_model"] == "gemini-2.5-flash"

        # Un errore recente fa passare status a degraded
        err_ctx = rec.start_trace("Errore simulato", model="gemini-2.5-flash")
        rec.finish_trace(err_ctx, status="error", error="boom")
        r2 = client.get("/api/system/pulse?check_ollama=false", headers=headers)
        assert r2.status_code == 200
        assert r2.json()["status"] == "degraded"
        assert r2.json()["traces"]["recent_errors"] == 1
    finally:
        bridge.resolve(req_id, approved=False, resolved_by="test")




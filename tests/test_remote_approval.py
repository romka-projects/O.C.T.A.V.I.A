"""
tests/test_remote_approval.py — Test unitari e di integrazione per `core/remote_approval.py`,
ponte con `core/confirm.py` e gli endpoint REST `/api/approvals/pending` e
`/api/approvals/{request_id}/resolve` di `dashboard/server.py`.
"""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch

root_dir = Path(__file__).resolve().parent.parent
if str(root_dir) not in sys.path:
    sys.path.insert(0, str(root_dir))

from fastapi.testclient import TestClient

from core import confirm as confirm_mod
from core.remote_approval import RemoteApprovalBridge
from dashboard.server import DashboardServer


def test_remote_approval_bridge_blocking_approve_reject_and_timeout():
    bridge = RemoteApprovalBridge(default_timeout_sec=2.0)

    # 1. Approvazione esplicita da altro thread
    result_box: dict[str, bool] = {}

    def _wait_approve():
        result_box["approved"] = bridge.request_approval("shutdown", "Spegni PC", timeout_sec=2.0)

    t1 = threading.Thread(target=_wait_approve)
    t1.start()

    deadline = time.monotonic() + 1.0
    pending = []
    while not pending and time.monotonic() < deadline:
        pending = bridge.get_pending()
        time.sleep(0.01)

    assert len(pending) == 1
    req_id = pending[0]["request_id"]
    assert pending[0]["action"] == "shutdown"
    assert bridge.resolve(req_id, approved=True, resolved_by="android") is True
    # Risoluzione duplicata deve fallire
    assert bridge.resolve(req_id, approved=False, resolved_by="local") is False

    t1.join(timeout=2.0)
    assert result_box["approved"] is True
    assert bridge.get_pending() == []

    # 2. Timeout -> fail-closed (False)
    assert bridge.request_approval("delete_all", "Test timeout", timeout_sec=0.05) is False
    assert bridge.get_pending() == []


def test_confirm_and_remote_approval_sync_and_no_double_execution():
    bridge = RemoteApprovalBridge(default_timeout_sec=5.0)
    shown: list[tuple[str, str]] = []
    hidden_count = {"n": 0}
    executed = {"n": 0}
    done_ev = threading.Event()

    def _run_action() -> str:
        executed["n"] += 1
        done_ev.set()
        return "executed"

    with patch("core.remote_approval.remote_approval", bridge):
        confirm_mod.bind(
            show=lambda title, detail: shown.append((title, detail)),
            hide=lambda: hidden_count.__setitem__("n", hidden_count["n"] + 1),
            log=lambda _m: None,
        )

        # Approvazione remota tramite bridge -> esegue run() e chiude banner PC
        msg = confirm_mod.request("shutdown", "Spegni PC", "Conferma spegnimento", _run_action)
        assert "[CONFIRMATION_PENDING]" in msg
        assert len(shown) == 1

        pending = bridge.get_pending()
        assert len(pending) == 1
        req_id = pending[0]["request_id"]

        assert bridge.resolve(req_id, approved=True, resolved_by="android_remote") is True
        assert done_ev.wait(timeout=2.0) is True
        assert executed["n"] == 1
        assert hidden_count["n"] >= 1
        assert bridge.get_pending() == []

        # Eventuale click tardivo sul PC non esegue una seconda volta
        confirm_mod.resolve(True)
        time.sleep(0.05)
        assert executed["n"] == 1

        # Rifiuto locale sul PC -> pulisce la coda remota e NON esegue run()
        executed["n"] = 0
        confirm_mod.request("wifi_off", "Disattiva WiFi", "Disconnette la rete", _run_action)
        assert len(bridge.get_pending()) == 1
        confirm_mod.resolve(False)
        time.sleep(0.05)
        assert executed["n"] == 0
        assert bridge.get_pending() == []

        # confirm.ask() sincrono con approvazione remota
        ask_res = {"ok": False}

        def _ask_worker():
            ask_res["ok"] = confirm_mod.ask("Conferma plugin", "Parametri test", timeout=2.0)

        t = threading.Thread(target=_ask_worker)
        t.start()
        deadline = time.monotonic() + 1.0
        p2 = []
        while not p2 and time.monotonic() < deadline:
            p2 = bridge.get_pending()
            time.sleep(0.01)
        assert len(p2) == 1
        assert bridge.resolve(p2[0]["request_id"], approved=True, resolved_by="android_remote") is True
        t.join(timeout=2.0)
        assert ask_res["ok"] is True

        # confirm.ask() timeout -> fail-closed False
        assert confirm_mod.ask("Conferma scaduta", "Nessuna risposta", timeout=0.12) is False


def test_dashboard_approval_endpoints_auth_and_resolution():
    bridge = RemoteApprovalBridge(default_timeout_sec=10.0)
    srv = DashboardServer()
    srv.set_approval_bridge(bridge)
    client = TestClient(srv.app)

    # Richiedono autenticazione
    assert client.get("/api/approvals/pending").status_code == 401
    assert client.post("/api/approvals/abc123/resolve", json={"approved": True}).status_code == 401

    pin = srv.new_key(expiry_secs=120)
    token = client.post("/login", json={"pin": pin}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Registra richiesta pendente
    callback_calls: list[tuple[bool, str]] = []
    req_id = bridge.register_pending(
        action="Riavvia PC",
        details="Riavvio immediato richiesto da voce",
        timeout_sec=30.0,
        on_resolve=lambda ok, src: callback_calls.append((ok, src)),
    )

    list_res = client.get("/api/approvals/pending", headers=headers)
    assert list_res.status_code == 200
    body = list_res.json()
    assert body["ok"] is True
    assert body["count"] == 1
    assert body["approvals"][0]["request_id"] == req_id
    assert body["approvals"][0]["action"] == "Riavvia PC"

    # Payload mancante -> 400
    bad_res = client.post(f"/api/approvals/{req_id}/resolve", json={}, headers=headers)
    assert bad_res.status_code == 400

    # Risoluzione valida -> 200
    res = client.post(
        f"/api/approvals/{req_id}/resolve",
        json={"approved": True, "resolved_by": "android_remote"},
        headers=headers,
    )
    assert res.status_code == 200
    rbody = res.json()
    assert rbody["ok"] is True
    assert rbody["status"] == "approved"
    assert callback_calls == [(True, "android_remote")]

    # Seconda risoluzione sullo stesso ID -> 404
    dup_res = client.post(
        f"/api/approvals/{req_id}/resolve",
        json={"approved": False},
        headers=headers,
    )
    assert dup_res.status_code == 404

    # Lista ora vuota
    assert client.get("/api/approvals/pending", headers=headers).json()["count"] == 0
    srv._pomodoro.reset()

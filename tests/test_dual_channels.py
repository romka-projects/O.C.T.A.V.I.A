"""
Test unitari per il layout verticale impilato a due canali di O.C.T.A.V.I.A.:
  1) Blocco superiore Notifiche (`channel="notification"`, `NotificationFeedWidget`)
  2) Blocco inferiore Chat Dialogo (`channel="chat"`, `ChatDialogWidget` con toggle visibilità)

Copre:
  - core/message_channels.py (classificazione e payload strutturati)
  - dashboard/server.py (REST `/api/notifications`, `/api/notifications/clear`, `/api/chat/history`,
    cap a 50 notifiche, autenticazione Bearer, smistamento in `broadcast()`)
  - ui_components/widgets.py (`NotificationFeedWidget`, `ChatDialogWidget`, `DualChannelPanel` PyQt6 offscreen)
  - ui_components/window.py (`MainWindow` offscreen: verifica assenza di sovrapposizioni geometriche
    quando la chat viene nascosta o riaperta, più persistenza preferenza `chat_visible`)
  - core/tool_dispatcher.py (`toggle_chat_visibility` tool declaration & dispatch).
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


# ── 1. Classificatore `core/message_channels.py` ─────────────────────────────

def test_classify_message_chat_vs_notification():
    from core.message_channels import (
        CAT_PROACTIVE,
        CAT_REMINDER,
        CAT_SYSTEM,
        CAT_ZONE,
        CHANNEL_CHAT,
        CHANNEL_NOTIFICATION,
        classify_message,
        make_chat_record,
        make_notification_record,
    )

    assert classify_message("Tu: Ciao Octavia, come stai?") == (CHANNEL_CHAT, "CHAT")
    assert classify_message("Octavia: Tutto operativo, Romano.") == (CHANNEL_CHAT, "CHAT")
    assert classify_message("[Telefono]: Apri la musica") == (CHANNEL_CHAT, "CHAT")

    assert classify_message("SYS: Sessione Z.O.N.E. terminata.") == (CHANNEL_NOTIFICATION, CAT_ZONE)
    assert classify_message("SYS: Timer di studio terminato!") == (CHANNEL_NOTIFICATION, CAT_ZONE)
    assert classify_message("SYS: [NOTA PROATTIVA IN CODA] Hai un briefing") == (
        CHANNEL_NOTIFICATION,
        CAT_PROACTIVE,
    )
    assert classify_message("[Reminder] Prendi gli appunti alle 15:00") == (
        CHANNEL_NOTIFICATION,
        CAT_REMINDER,
    )
    assert classify_message("SYS: Microfono riattivato.") == (CHANNEL_NOTIFICATION, CAT_SYSTEM)

    notif = make_notification_record("SYS: Fase Z.O.N.E. completata!", category="Z.O.N.E.")
    assert notif["channel"] == CHANNEL_NOTIFICATION
    assert notif["category"] == CAT_ZONE
    assert notif["text"] == "Fase Z.O.N.E. completata!"
    assert len(notif["time"]) == 5 and ":" in notif["time"]

    chat = make_chat_record("octavia", "Ciao Romano!")
    assert chat["channel"] == CHANNEL_CHAT
    assert chat["speaker"] == "octavia"
    assert chat["text"] == "Ciao Romano!"


# ── 2. Backend Dashboard REST & WebSocket channel separation ─────────────────

def _make_isolated_dashboard(monkeypatch, tmp_path):
    """Crea un DashboardServer isolato dal file reale config/api_keys.json."""
    from dashboard import server as srv_mod
    from memory import config_manager as cfg_mod

    fake_cfg = tmp_path / "api_keys.json"
    fake_cfg.write_text('{"dashboard_pin": "654321"}', encoding="utf-8")
    monkeypatch.setattr(cfg_mod, "CONFIG_FILE", fake_cfg)
    monkeypatch.setattr(cfg_mod, "_cached_config", {})
    return srv_mod.DashboardServer()


def test_dashboard_notifications_and_chat_endpoints(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from core.message_channels import (
        CHANNEL_CHAT,
        CHANNEL_NOTIFICATION,
        make_chat_record,
        make_notification_record,
    )

    server = _make_isolated_dashboard(monkeypatch, tmp_path)
    client = TestClient(server.app)

    # 1) Senza Bearer token -> 401
    assert client.get("/api/notifications").status_code == 401
    assert client.post("/api/notifications/clear").status_code == 401
    assert client.get("/api/chat/history").status_code == 401

    # 2) Pairing con PIN isolato
    pair = client.post("/api/auth/pair", json={"pin": "654321"})
    assert pair.status_code == 200
    token = pair.json()["device_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # 3) Broadcast separato su chat e notification
    asyncio.run(server.broadcast(make_chat_record("user", "Qual è il meteo?")))
    asyncio.run(server.broadcast(make_chat_record("octavia", "Sereno con 22 gradi.")))
    asyncio.run(
        server.broadcast(
            make_notification_record("Fase Z.O.N.E. completata!", category="Z.O.N.E.")
        )
    )
    asyncio.run(
        server.broadcast(
            make_notification_record("Promemoria riunione alle 18:00", category="REMINDER")
        )
    )

    chat_res = client.get("/api/chat/history", headers=headers)
    assert chat_res.status_code == 200
    chat_body = chat_res.json()
    assert chat_body["channel"] == CHANNEL_CHAT
    assert chat_body["count"] == 2
    assert [m["speaker"] for m in chat_body["messages"]] == ["user", "octavia"]
    assert all("Z.O.N.E." not in m["text"] for m in chat_body["messages"])

    notif_res = client.get("/api/notifications", headers=headers)
    assert notif_res.status_code == 200
    notif_body = notif_res.json()
    assert notif_body["channel"] == CHANNEL_NOTIFICATION
    categories = [n["category"] for n in notif_body["notifications"]]
    assert "Z.O.N.E." in categories
    assert "REMINDER" in categories
    assert all("Qual è il meteo?" not in n["text"] for n in notif_body["notifications"])

    # 4) Cap massimo a 50 notifiche
    for idx in range(60):
        server.add_notification(f"Avviso sistema #{idx}", category="SYSTEM")
    capped = client.get("/api/notifications", headers=headers).json()
    assert capped["count"] == 50
    assert capped["notifications"][-1]["text"] == "Avviso sistema #59"

    # 5) Svuotamento notifiche tramite POST /api/notifications/clear
    cleared = client.post("/api/notifications/clear", headers=headers)
    assert cleared.status_code == 200
    assert cleared.json()["cleared"] is True
    after_clear = client.get("/api/notifications", headers=headers).json()
    assert after_clear["count"] == 0
    assert after_clear["notifications"] == []


# ── 3. Desktop HUD layout verticale impilato (`NotificationFeedWidget` + `ChatDialogWidget`) ─

def test_desktop_stacked_notification_feed_and_chat_dialog():
    from PyQt6.QtWidgets import QApplication

    from ui_components.widgets import ChatDialogWidget, DualChannelPanel, NotificationFeedWidget

    app = QApplication.instance() or QApplication([])

    panel = DualChannelPanel(assistant_name="Octavia", chat_visible=True)
    panel.resize(320, 560)
    panel.show()
    app.processEvents()

    assert isinstance(panel.notification_feed, NotificationFeedWidget)
    assert isinstance(panel.chat_dialog, ChatDialogWidget)
    assert panel.is_chat_visible is True

    # Verifica ordine verticale: NotificationFeedWidget sta sopra ChatDialogWidget senza sovrapposizioni
    notif_geo = panel.notification_feed.geometry()
    chat_geo = panel.chat_dialog.geometry()
    assert notif_geo.bottom() <= chat_geo.top()

    # Messaggi di dialogo puro -> vanno solo nella chat
    panel.append_log("Tu: Ciao Octavia")
    panel.append_log("Octavia: Buongiorno Romano!")
    for _ in range(40):
        if panel.chat_log._tmr.isActive():
            panel.chat_log._step()
        app.processEvents()
    assert "Ciao Octavia" in panel.toPlainText()
    assert "Buongiorno Romano!" in panel.toPlainText()
    assert len(panel.notifications) == 0

    # Notifiche -> vanno nel pannello superiore senza sporcare il dialogo
    panel.append_log("SYS: Fase Z.O.N.E. 'Focus' completata!")
    panel.append_log("SYS: [NOTA PROATTIVA IN CODA] Controlla la temperatura CPU")
    panel.push_notification("Promemoria scaduto: chiamata ore 16:00", category="REMINDER")
    app.processEvents()

    assert len(panel.notifications) == 3
    assert [n["category"] for n in panel.notifications] == ["Z.O.N.E.", "PROACTIVE", "REMINDER"]
    assert panel.notification_feed.lbl_badge.text() == "3"
    assert "Promemoria scaduto" not in panel.toPlainText()

    # Collasso del pannello notifiche -> nuove notifiche incrementano unread_count; riapertura lo azzera
    panel.notification_feed.set_collapsed(True, animate=False)
    app.processEvents()
    assert panel.notification_feed.is_collapsed is True
    assert panel.notification_feed.btn_collapse.text() == "▼"
    panel.push_notification("Nuovo avviso di sistema", category="SYSTEM")
    app.processEvents()
    assert panel.unread_count == 1
    panel.notification_feed.set_collapsed(False, animate=False)
    app.processEvents()
    assert panel.unread_count == 0
    assert panel.notification_feed.btn_collapse.text() == "▲"

    # Toggle nascondi/mostra Chat Dialogo senza sovrapposizioni
    panel.set_chat_visible(False, animate=False)
    app.processEvents()
    assert panel.is_chat_visible is False
    assert "Mostra Chat" in panel.btn_toggle_chat.text()
    assert panel.chat_dialog._history_container.isVisible() is False
    assert panel.notification_feed.geometry().bottom() <= panel.chat_dialog.geometry().top()

    panel.set_chat_visible(True, animate=False)
    app.processEvents()
    assert panel.is_chat_visible is True
    assert "Nascondi Chat" in panel.btn_toggle_chat.text()
    assert panel.chat_dialog._history_container.isVisible() is True
    assert panel.notification_feed.geometry().bottom() <= panel.chat_dialog.geometry().top()

    # Pulsante "Svuota" -> rimuove tutte le card
    panel.btn_clear_notifications.click()
    app.processEvents()
    assert len(panel.notifications) == 0
    assert panel.notification_feed.lbl_badge.text() == "0"
    panel.close()


# ── 4. Verifica assenza sovrapposizioni su `MainWindow` + persistenza `chat_visible` ─

def test_main_window_chat_visibility_persistence_and_no_overlap(monkeypatch, tmp_path):
    from PyQt6.QtWidgets import QApplication

    from memory import config_manager as cfg_mod
    from ui_components.window import MainWindow

    fake_cfg = tmp_path / "api_keys.json"
    fake_cfg.write_text('{"chat_visible": true}', encoding="utf-8")
    monkeypatch.setattr(cfg_mod, "CONFIG_FILE", fake_cfg)
    monkeypatch.setattr(cfg_mod, "_cached_config", {})

    app = QApplication.instance() or QApplication([])
    win = MainWindow()
    win.resize(1280, 820)
    win.show()
    app.processEvents()

    try:
        assert win.chat_dialog.is_chat_visible is True
        assert win.notification_feed.geometry().bottom() <= win.chat_dialog.geometry().top()
        assert win._channel_panel.geometry().bottom() <= win._drop_zone.geometry().top()

        # Nascondi chat -> persiste chat_visible=False e mantiene layout senza sovrapposizioni
        res_hide = win.toggle_chat_visibility(visible=False, animate=False)
        app.processEvents()
        assert res_hide is False
        assert win.chat_dialog.is_chat_visible is False
        assert cfg_mod.get_chat_visible() is False
        assert win.notification_feed.geometry().bottom() <= win.chat_dialog.geometry().top()
        assert win._channel_panel.geometry().bottom() <= win._drop_zone.geometry().top()
        # La barra rapida di inserimento rimane accessibile
        assert win._input.isVisible() is True

        # Mostra chat -> persiste chat_visible=True e nessuna sovrapposizione
        res_show = win.toggle_chat_visibility(visible=True, animate=False)
        app.processEvents()
        assert res_show is True
        assert win.chat_dialog.is_chat_visible is True
        assert cfg_mod.get_chat_visible() is True
        assert win.notification_feed.geometry().bottom() <= win.chat_dialog.geometry().top()
        assert win._channel_panel.geometry().bottom() <= win._drop_zone.geometry().top()
    finally:
        win.close()


# ── 5. Tool vocale/LLM `toggle_chat_visibility` + isolamento `SessionState` ──

def test_tool_dispatcher_toggle_chat_visibility_and_session_isolation():
    from core.session_state import SessionState
    from core.tool_dispatcher import TOOL_DECLARATIONS, ToolDispatcher

    names = [d["name"] for d in TOOL_DECLARATIONS]
    assert "toggle_chat_visibility" in names

    calls = []

    class DummyUI:
        muted = False
        current_file = None

        def set_state(self, _s):
            pass

        def write_log(self, _t):
            pass

        def toggle_chat_visibility(self, visible=None, animate=True):
            calls.append(visible)
            return False if visible is False else True

    disp = ToolDispatcher(
        base_dir=ROOT,
        ui=DummyUI(),
        speak_cb=lambda _s: None,
        speak_error_cb=lambda _s: None,
        save_session_summary_cb=lambda: None,
        get_session_cb=lambda: None,
    )
    resp_hide = asyncio.run(
        disp.execute_tool(SimpleNamespace(id="1", name="toggle_chat_visibility", args={"action": "hide"}))
    )
    assert calls[-1] is False
    assert "nascosta" in resp_hide.response["result"].lower()

    resp_show = asyncio.run(
        disp.execute_tool(SimpleNamespace(id="2", name="toggle_chat_visibility", args={"action": "show"}))
    )
    assert calls[-1] is True
    assert "mostrata" in resp_show.response["result"].lower()

    # SessionState non viene sporcato dalle notifiche
    state = SessionState(assistant_name="Octavia")
    state.record_user_message("Come funziona il ciclo di Krebs?")
    state.record_assistant_message("Il ciclo di Krebs avviene nei mitocondri.")
    snap = state.get_session_log_snapshot()
    assert len(snap) == 2
    assert all("SYS:" not in line and "Z.O.N.E." not in line for line in snap)

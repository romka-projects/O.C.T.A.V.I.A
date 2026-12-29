"""
tests/test_protocollo_cenerentola.py — Test unitari e di integrazione per
`config/cenerentola.json`, `actions/protocollo_cenerentola.py` e
`BackgroundServices.run_cenerentola_watch`.
"""
from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

root_dir = Path(__file__).resolve().parent.parent
if str(root_dir) not in sys.path:
    sys.path.insert(0, str(root_dir))

import actions.protocollo_cenerentola as pc
from core.action_loader import discover_actions
from core.background_services import BackgroundServices


def test_default_cenerentola_config_is_valid():
    assert pc.CONFIG_PATH.exists()
    data = json.loads(pc.CONFIG_PATH.read_text(encoding="utf-8"))
    assert data["enabled"] is True
    assert data["target_date"] == "12-31"
    assert data["target_time"] == "23:59:58"
    assert isinstance(data["messages"], dict)
    assert "Francesco" in data["messages"]
    assert "Raffaella" in data["messages"]
    assert "Giovanna" in data["messages"]


def test_dry_run_skips_empty_and_preserves_enabled(tmp_path, monkeypatch):
    cfg = tmp_path / "cenerentola.json"
    cfg.write_text(
        json.dumps(
            {
                "enabled": True,
                "target_date": "12-31",
                "target_time": "23:59:58",
                "messages": {
                    "Francesco": "Buon anno!",
                    "Raffaella": "",
                    "   ": "Messaggio senza nome",
                    "Giovanna": "Auguri 2027!",
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    called = []
    monkeypatch.setattr(pc, "send_message", lambda **kw: called.append(kw))

    output = pc.run_protocollo_cenerentola(dry_run=True, config_path=cfg)
    assert called == []
    assert "[DRY RUN] A 'Francesco': Buon anno!" in output
    assert "Saltato 'Raffaella' (nome o messaggio vuoto)." in output
    assert "Saltato '' (nome o messaggio vuoto)." in output
    assert "[DRY RUN] A 'Giovanna': Auguri 2027!" in output

    # dry_run non deve disabilitare il protocollo
    after = json.loads(cfg.read_text(encoding="utf-8"))
    assert after["enabled"] is True
    assert "last_run" not in after


def test_real_run_sends_messages_handles_failures_and_disables(tmp_path, monkeypatch):
    cfg = tmp_path / "cenerentola.json"
    cfg.write_text(
        json.dumps(
            {
                "enabled": True,
                "target_date": "12-31",
                "target_time": "23:59:58",
                "messages": {
                    "Francesco": "Buon anno fratello!",
                    "Vuoto": "   ",
                    "Raffaella": "Buon 2027!",
                    "Giovanna": "Tantissimi auguri!",
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    sent_calls: list[dict] = []
    sleeps: list[float] = []

    def fake_send_message(parameters, response=None, player=None, session_memory=None):
        sent_calls.append(dict(parameters))
        if parameters["receiver"] == "Raffaella":
            return "The message to Raffaella was NOT sent on WhatsApp: chat not found."
        if parameters["receiver"] == "Giovanna":
            raise RuntimeError("WhatsApp chiuso")
        return f"Message sent to {parameters['receiver']} via WhatsApp."

    monkeypatch.setattr(pc, "send_message", fake_send_message)
    monkeypatch.setattr(pc.time, "sleep", lambda s: sleeps.append(s))

    output = pc.run_protocollo_cenerentola(dry_run=False, config_path=cfg, delay_seconds=3.0)

    assert sent_calls == [
        {"receiver": "Francesco", "message_text": "Buon anno fratello!", "platform": "whatsapp"},
        {"receiver": "Raffaella", "message_text": "Buon 2027!", "platform": "whatsapp"},
        {"receiver": "Giovanna", "message_text": "Tantissimi auguri!", "platform": "whatsapp"},
    ]
    assert sleeps == [3.0, 3.0]
    assert "Saltato 'Vuoto' (nome o messaggio vuoto)." in output
    assert "Inviato a Francesco" in output
    assert "Non inviato a Raffaella:" in output
    assert "Errore con Giovanna: WhatsApp chiuso" in output

    after = json.loads(cfg.read_text(encoding="utf-8"))
    assert after["enabled"] is False
    assert "last_run" in after

    # Una seconda esecuzione reale deve fermarsi subito
    second = pc.run_protocollo_cenerentola(dry_run=False, config_path=cfg)
    assert "già eseguito o disabilitato" in second


def test_check_cenerentola_due_timing(tmp_path):
    cfg = tmp_path / "cenerentola.json"
    cfg.write_text(
        json.dumps(
            {
                "enabled": True,
                "target_date": "12-31",
                "target_time": "23:59:58",
                "messages": {"Francesco": "Buon anno!"},
            }
        ),
        encoding="utf-8",
    )

    due, delta = pc.check_cenerentola_due(datetime(2026, 12, 31, 23, 59, 50), config_path=cfg)
    assert due is False
    assert delta == 8.0

    due, delta = pc.check_cenerentola_due(datetime(2026, 12, 31, 23, 59, 58), config_path=cfg)
    assert due is True
    assert delta == 0.0

    due, delta = pc.check_cenerentola_due(datetime(2026, 12, 31, 23, 59, 59), config_path=cfg)
    assert due is True

    # Disabilitato -> mai due
    cfg.write_text(
        json.dumps(
            {
                "enabled": False,
                "target_date": "12-31",
                "target_time": "23:59:58",
                "messages": {"Francesco": "Buon anno!"},
            }
        ),
        encoding="utf-8",
    )
    due, _ = pc.check_cenerentola_due(datetime(2026, 12, 31, 23, 59, 58), config_path=cfg)
    assert due is False


def test_action_loader_discovers_protocollo_cenerentola():
    registry = discover_actions(actions_dir=root_dir / "actions", logger=lambda _: None)
    assert registry.has("protocollo_cenerentola")


def test_background_service_cenerentola_watch_triggers_when_due(tmp_path, monkeypatch):
    now = datetime.now() - timedelta(seconds=1)
    cfg = tmp_path / "cenerentola.json"
    cfg.write_text(
        json.dumps(
            {
                "enabled": True,
                "target_date": now.strftime("%m-%d"),
                "target_time": now.strftime("%H:%M:%S"),
                "messages": {"Francesco": "Auguri automatici!"},
            }
        ),
        encoding="utf-8",
    )

    sent: list[dict] = []

    def fake_send_message(parameters, response=None, player=None, session_memory=None):
        sent.append(dict(parameters))
        return f"Message sent to {parameters['receiver']} via WhatsApp."

    monkeypatch.setattr(pc, "send_message", fake_send_message)
    monkeypatch.setattr(pc.time, "sleep", lambda _: None)

    logs: list[str] = []
    services = BackgroundServices()

    async def _run():
        task = asyncio.create_task(
            services.run_cenerentola_watch(ui_log_cb=logs.append, config_path=cfg)
        )
        await asyncio.sleep(0.25)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(_run())
    assert sent == [{"receiver": "Francesco", "message_text": "Auguri automatici!", "platform": "whatsapp"}]
    assert any("Cenerentola" in entry for entry in logs)
    assert json.loads(cfg.read_text(encoding="utf-8"))["enabled"] is False


def test_cenerentola_widget_load_edit_save_and_dry_run(tmp_path):
    import os

    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PyQt6.QtWidgets import QApplication
    from ui_components.cenerentola_widget import CenerentolaWidget

    app = QApplication.instance() or QApplication([])
    cfg = tmp_path / "cenerentola.json"
    cfg.write_text(
        json.dumps(
            {
                "enabled": True,
                "target_date": "12-31",
                "target_time": "23:59:58",
                "messages": {
                    "Francesco": "Buon 2027!",
                    "Raffaella": "",
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    logs: list[str] = []
    widget = CenerentolaWidget(config_path=cfg, on_log=logs.append)
    assert widget.enabled_chk.isChecked() is True
    assert widget.status_badge.text() == "ARMATO"
    assert widget.countdown_label.text().startswith("T- ")
    assert len(widget._rows) == 2

    # Aggiunge un nuovo contatto, disarma e salva
    widget._add_row("Giovanna", "Tantissimi auguri!")
    widget.enabled_chk.setChecked(False)
    assert widget.status_badge.text() == "STANDBY"

    saved = widget._save_config()
    assert widget.status_badge.text() == "SALVATO"
    assert saved["enabled"] is False
    assert saved["messages"]["Giovanna"] == "Tantissimi auguri!"
    assert saved["messages"]["Raffaella"] == ""

    # Dry-run dal widget mostra l'anteprima e aggiorna badge
    dry_out = widget._run_dry_test()
    assert widget.status_badge.text() == "TEST OK"
    assert "[DRY RUN] A 'Francesco': Buon 2027!" in dry_out
    assert "Saltato 'Raffaella'" in dry_out
    assert widget.feedback_label.text() == dry_out

    widget.close()
    app.processEvents()


def test_main_window_has_cenerentola_button_and_open_ui_tool():
    import os

    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PyQt6.QtWidgets import QApplication
    from ui_components.window import MainWindow

    app = QApplication.instance() or QApplication([])
    win = MainWindow()
    assert hasattr(win, "_cenerentola_btn")

    res = pc.protocollo_cenerentola({"open_ui": True}, player=win)
    assert "aperto" in res.lower()
    assert getattr(win, "_cenerentola_window", None) is not None
    assert win._cenerentola_window.isVisible()

    win.hide_cenerentola_widget()
    win.close()
    app.processEvents()


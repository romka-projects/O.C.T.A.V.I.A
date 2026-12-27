"""
tests/test_hot_reload_and_diagnostics.py — Test suite per Hot-Reload di plugin/azioni
e sistema di Auto-Diagnosi integrato (core/diagnostics.py, core/logger.py e HUD overlay).
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.action_loader import discover_actions
from core.diagnostics import (
    diagnose_last_error,
    format_diagnosis_report,
    format_health_report,
    get_system_health,
    read_recent_errors,
)
from core.logger import (
    get_logger,
    register_error_callback,
    setup_logging,
    shutdown_logging,
    unregister_error_callback,
)
from core.plugin_loader import discover_plugins
from core.session_state import SessionState
from core.tool_dispatcher import TOOL_DECLARATIONS, ToolDispatcher


class _DummyUI:
    def __init__(self) -> None:
        self.muted = False
        self.states: list[str] = []
        self.logs: list[str] = []
        self.shown_content: list[tuple[str, str]] = []

    def set_state(self, st: str) -> None:
        self.states.append(st)

    def write_log(self, msg: str) -> None:
        self.logs.append(msg)

    def show_content(self, title: str, body: str) -> None:
        self.shown_content.append((title, body))


def test_plugin_and_action_hot_reload_via_importlib(tmp_path: Path):
    plugins_dir = tmp_path / "plugins"
    actions_dir = tmp_path / "actions"
    plugins_dir.mkdir()
    actions_dir.mkdir()

    plugin_file = plugins_dir / "dummy_hot_plugin.py"
    plugin_file.write_text(
        'PLUGIN = {"name": "dummy_hot_plugin", "description": "Versione 1", "parameters": {"type": "OBJECT", "properties": {}}}\n'
        'def run(parameters):\n'
        '    return "plugin-v1"\n',
        encoding="utf-8",
    )

    action_file = actions_dir / "dummy_hot_action.py"
    action_file.write_text(
        'def _handler(parameters):\n'
        '    return "action-v1"\n'
        'TOOL = {"name": "dummy_hot_action", "description": "Azione v1", "parameters": {"type": "OBJECT", "properties": {}}, "handler": _handler}\n',
        encoding="utf-8",
    )

    try:
        with patch("core.plugin_loader.get_plugin_enabled", return_value=True):
            preg = discover_plugins(plugins_dir, core_tool_names=set(), logger=lambda _: None)
            areg = discover_actions(actions_dir, reserved_names=set(), logger=lambda _: None)

            assert preg.run("dummy_hot_plugin", {}) == "plugin-v1"
            assert areg.run("dummy_hot_action", {}) == "action-v1"

            # Modifica a caldo plugin + aggiunta nuovo plugin + modifica azione
            plugin_file.write_text(
                'PLUGIN = {"name": "dummy_hot_plugin", "description": "Versione 2 aggiornata", "parameters": {"type": "OBJECT", "properties": {}}}\n'
                'def run(parameters):\n'
                '    return "plugin-v2"\n',
                encoding="utf-8",
            )
            (plugins_dir / "extra_hot_plugin.py").write_text(
                'PLUGIN = {"name": "extra_hot_plugin", "description": "Nuovo plugin a caldo", "parameters": {"type": "OBJECT", "properties": {}}}\n'
                'def run(parameters):\n'
                '    return "extra-ok"\n',
                encoding="utf-8",
            )
            action_file.write_text(
                'def _handler(parameters):\n'
                '    return "action-v2"\n'
                'TOOL = {"name": "dummy_hot_action", "description": "Azione v2", "parameters": {"type": "OBJECT", "properties": {}}, "handler": _handler}\n',
                encoding="utf-8",
            )

            p_rep = preg.reload_all()
            a_rep = areg.reload_all()

            assert "dummy_hot_plugin" in p_rep["reloaded"]
            assert "extra_hot_plugin" in p_rep["added"]
            assert preg.run("dummy_hot_plugin", {}) == "plugin-v2"
            assert preg.run("extra_hot_plugin", {}) == "extra-ok"
            decls = {d["name"]: d["description"] for d in preg.get_tool_declarations()}
            assert decls["dummy_hot_plugin"] == "Versione 2 aggiornata"
            assert "extra_hot_plugin" in decls

            assert "dummy_hot_action" in a_rep["reloaded"]
            assert areg.run("dummy_hot_action", {}) == "action-v2"
    finally:
        for mod_name in ("plugins.dummy_hot_plugin", "plugins.extra_hot_plugin", "actions.dummy_hot_action"):
            sys.modules.pop(mod_name, None)


def test_diagnostics_reads_errors_log_health_and_llm_fix(tmp_path: Path):
    errors_log = tmp_path / "errors.log"
    errors_log.write_text(
        "[2026-12-04 20:00:01] [ERROR   ] [octavia.plugins] [Worker-1] Timeout API meteo\n"
        "[2026-12-04 20:10:05] [ERROR   ] [octavia.voice] [VoiceThread] Dispositivo audio scollegato\n"
        "[2026-12-04 20:15:42] [ERROR   ] [octavia.core] [MainThread] Eccezione durante dispatch:\n"
        "Traceback (most recent call last):\n"
        '  File "plugins/demo.py", line 14, in run\n'
        "    return 1 / 0\n"
        "ZeroDivisionError: division by zero\n",
        encoding="utf-8",
    )

    recent = read_recent_errors(errors_log, limit=3)
    assert len(recent) == 3
    assert recent[-1]["logger"] == "octavia.core"
    assert "ZeroDivisionError: division by zero" in recent[-1]["raw"]

    health = get_system_health(log_path=errors_log)
    assert health["status"] == "degraded"
    assert health["process_memory_mb"] > 0
    assert len(health["recent_errors"]) == 3
    health_txt = format_health_report(health)
    assert "STATO SISTEMA" in health_txt
    assert "Memoria processo" in health_txt

    captured_prompts: list[str] = []

    def _fake_llm(prompt: str) -> str:
        captured_prompts.append(prompt)
        return "Causa Radice: divisione per zero in plugins/demo.py riga 14. Fix: controlla il divisore."

    diag = diagnose_last_error(log_path=errors_log, model_call_fn=_fake_llm)
    assert diag["ok"] is True
    assert diag["has_error"] is True
    assert "ZeroDivisionError" in captured_prompts[0]
    assert "divisione per zero" in diag["diagnosis"]
    assert "AUTO-DIAGNOSI" in format_diagnosis_report(diag)

    # Verifica fallback deterministico se offline/LLM vuoto
    diag_offline = diagnose_last_error(log_path=errors_log, model_call_fn=lambda _: "")
    assert diag_offline["has_error"] is True
    assert "ZeroDivisionError" in diag_offline["diagnosis"]


def test_tool_dispatcher_reload_and_diagnose_preserve_session_state(tmp_path: Path):
    tool_names = {t["name"] for t in TOOL_DECLARATIONS}
    assert "reload_modules" in tool_names
    assert "diagnose_last_error" in tool_names

    (tmp_path / "actions").mkdir()
    (tmp_path / "plugins").mkdir()
    (tmp_path / "plugins" / "temp_echo.py").write_text(
        'PLUGIN = {"name": "temp_echo", "description": "Echo v1", "parameters": {"type": "OBJECT", "properties": {}}}\n'
        'def run(parameters): return "echo-1"\n',
        encoding="utf-8",
    )

    err_log = tmp_path / "errors.log"
    err_log.write_text(
        "[2026-12-04 21:00:00] [ERROR   ] [octavia.core] [MainThread] KeyError: 'missing_key'\n",
        encoding="utf-8",
    )

    ui = _DummyUI()
    state = SessionState(focus_mode=True, active_protocol="studio")
    state.record_user_message("Ricorda questa sessione")

    try:
        with patch("core.plugin_loader.get_plugin_enabled", return_value=True):
            dispatcher = ToolDispatcher(
                ui=ui,
                base_dir=tmp_path,
                speak_cb=lambda _: None,
                speak_error_cb=lambda n, e: None,
                save_session_summary_cb=lambda: None,
                get_session_cb=lambda: None,
                session_state=state,
                protocols_path=tmp_path / "protocols.json",
                errors_log_path=err_log,
            )

            # Aggiorna il plugin su disco e invoca reload_modules via execute_tool
            (tmp_path / "plugins" / "temp_echo.py").write_text(
                'PLUGIN = {"name": "temp_echo", "description": "Echo v2", "parameters": {"type": "OBJECT", "properties": {}}}\n'
                'def run(parameters): return "echo-2"\n',
                encoding="utf-8",
            )
            fc_reload = SimpleNamespace(id="fc-rel", name="reload_modules", args={})
            resp_rel = asyncio.run(dispatcher.execute_tool(fc_reload))
            assert "Hot-Reload completato" in resp_rel.response["result"]
            assert dispatcher.plugin_registry.run("temp_echo", {}) == "echo-2"

            # SessionState e cronologia NON devono essere persi
            assert state.focus_mode is True
            assert state.active_protocol == "studio"
            assert any("Ricorda questa sessione" in line for line in state.get_session_log_snapshot())

            # Invoca diagnose_last_error in modalità health e diagnose
            fc_health = SimpleNamespace(id="fc-h", name="diagnose_last_error", args={"action": "health"})
            resp_h = asyncio.run(dispatcher.execute_tool(fc_health))
            assert "STATO SISTEMA" in resp_h.response["result"]

            with patch("core.gemini.text", return_value="Fix: usa dict.get('missing_key')."):
                fc_diag = SimpleNamespace(id="fc-d", name="diagnose_last_error", args={"action": "diagnose"})
                resp_d = asyncio.run(dispatcher.execute_tool(fc_diag))
            assert "missing_key" in resp_d.response["result"]
            assert len(ui.shown_content) >= 2
    finally:
        sys.modules.pop("plugins.temp_echo", None)


def test_error_callback_triggers_hud_diagnostic_badge(tmp_path: Path):
    from PyQt6.QtWidgets import QApplication
    from ui_components.overlays import DiagnosticBadgeOverlay

    app = QApplication.instance() or QApplication([])
    badge = DiagnosticBadgeOverlay()
    received: list[tuple[str, str, str]] = []
    diag_clicked: list[bool] = []
    badge.request_diagnose.connect(lambda: diag_clicked.append(True))

    def _cb(src: str, lvl: str, msg: str) -> None:
        received.append((src, lvl, msg))
        badge.record_error(src, lvl, msg)

    setup_logging(log_dir=tmp_path, console=False, force=True)
    register_error_callback(_cb)
    try:
        log = get_logger("core")
        log.error("Errore simulato nel modulo di test")

        assert len(received) == 1
        assert received[0][1] == "ERROR"
        assert "ERROR (1)" in badge.lbl_indicator.text()
        assert badge.isHidden() is False

        badge.btn_diagnose.click()
        assert diag_clicked == [True]

        badge.clear_alert()
        assert badge.isHidden() is True
    finally:
        unregister_error_callback(_cb)
        badge.close()
        shutdown_logging()

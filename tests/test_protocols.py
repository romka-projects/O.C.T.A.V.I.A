"""
tests/test_protocols.py — Test unitari per il sistema dichiarativo di Protocolli
(config/protocols.json, core/protocol_runner.py e integrazione in ToolDispatcher).
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.protocol_runner import DEFAULT_PROTOCOLS_PATH, ProtocolRunner
from core.session_state import SessionState
from core.tool_dispatcher import TOOL_DECLARATIONS, ToolDispatcher


class DummyUI:
    """UI mock leggera compatibile con ProtocolRunner e ToolDispatcher."""

    def __init__(self) -> None:
        self.muted = False
        self.states: list[str] = []
        self.logs: list[str] = []
        self.pomodoro_calls: list[tuple] = []
        self.hud_mode: str = "normal"
        self.pomodoro_engine = MagicMock()
        self.pomodoro_engine.get_state.return_value = {"state": "FOCUS", "running": True}

    def set_state(self, st: str) -> None:
        self.states.append(st)

    def write_log(self, msg: str) -> None:
        self.logs.append(msg)

    def show_pomodoro(self, mode: str = "light", duration_minutes: int | None = None) -> None:
        self.pomodoro_calls.append(("show", mode, duration_minutes))

    def hide_pomodoro(self) -> None:
        self.pomodoro_calls.append(("hide",))

    def switch_to_mini(self) -> None:
        self.hud_mode = "compact"

    def restore_from_mini(self) -> None:
        self.hud_mode = "normal"


def test_default_protocols_json_loads_and_resolves_aliases():
    assert DEFAULT_PROTOCOLS_PATH.exists()
    runner = ProtocolRunner(config_path=DEFAULT_PROTOCOLS_PATH)
    protocols = runner.load_protocols()

    assert {"studio", "dev", "standby"}.issubset(protocols.keys())

    key, cfg = runner.resolve_protocol("Attiva Protocollo Studio")
    assert key == "studio"
    assert cfg is not None and len(cfg["steps"]) >= 5

    key_dev, _ = runner.resolve_protocol("coding")
    assert key_dev == "dev"

    key_sb, _ = runner.resolve_protocol("protocollo standby")
    assert key_sb == "standby"


def test_run_studio_protocol_with_mocked_actions():
    ui = DummyUI()
    state = SessionState()
    runner = ProtocolRunner(
        config_path=DEFAULT_PROTOCOLS_PATH,
        ui=ui,
        session_state=state,
    )

    # Processi finti: Discord deve essere chiuso, python.exe (protetto) NO
    proc_discord = MagicMock()
    proc_discord.info = {"name": "Discord.exe"}
    proc_python = MagicMock()
    proc_python.info = {"name": "python.exe"}

    with (
        patch("actions.music_player.async_play_music", new=AsyncMock(return_value="Avviata lo-fi.")) as mock_music,
        patch("psutil.process_iter", return_value=[proc_discord, proc_python]),
    ):
        report = asyncio.run(runner.run_protocol("Attiva Protocollo Studio"))

    assert report.ok is True
    assert report.protocol_name == "studio"
    assert report.failed == 0
    assert state.focus_mode is True
    assert state.study_mode is True
    assert state.active_protocol == "studio"
    assert ("show", "intense", 50) in ui.pomodoro_calls
    assert ui.hud_mode == "compact"
    mock_music.assert_awaited_once()
    proc_discord.terminate.assert_called_once()
    proc_python.terminate.assert_not_called()


def test_run_dev_and_standby_protocols_with_mocks(tmp_path: Path):
    ui = DummyUI()
    state = SessionState()
    spoken: list[str] = []
    fake_dashboard = SimpleNamespace(url="http://127.0.0.1:8000")

    runner = ProtocolRunner(
        config_path=DEFAULT_PROTOCOLS_PATH,
        ui=ui,
        session_state=state,
        speak_cb=spoken.append,
        get_dashboard_cb=lambda: fake_dashboard,
        workspace_dir=tmp_path,
    )

    with (
        patch("core.protocol_runner.shutil.which", return_value="C:/bin/code.cmd"),
        patch("core.protocol_runner.subprocess.Popen") as mock_popen,
    ):
        dev_report = asyncio.run(runner.run_protocol("dev"))

    assert dev_report.ok is True
    assert dev_report.protocol_name == "dev"
    assert ui.hud_mode == "compact"
    mock_popen.assert_called_once()
    launched_cmd = mock_popen.call_args[0][0]
    assert str(tmp_path) in launched_cmd
    assert any("dashboard attivo" in s.message.lower() for s in dev_report.steps)

    # Ora esegui standby: mette in pausa musica + timer, ripristina HUD normale e conferma vocalmente
    with patch("actions.music_player.control_music", return_value="Musica in pausa.") as mock_ctrl:
        sb_report = asyncio.run(runner.run_protocol("standby"))

    assert sb_report.ok is True
    assert sb_report.protocol_name == "standby"
    mock_ctrl.assert_called_once_with({"action": "pause"}, player=ui)
    ui.pomodoro_engine.pause.assert_called_once()
    assert state.focus_mode is False
    assert ui.hud_mode == "normal"
    assert len(spoken) == 1
    assert "Standby" in spoken[0]


def test_step_error_does_not_block_remaining_steps(tmp_path: Path):
    cfg_file = tmp_path / "protocols.json"
    calls: list[str] = []

    def _ok_first(step):
        calls.append("first")
        return "primo ok"

    def _boom(step):
        calls.append("boom")
        raise RuntimeError("servizio non raggiungibile")

    async def _ok_last(step):
        calls.append("last")
        return "terzo ok"

    runner = ProtocolRunner(
        config_path=cfg_file,
        action_handlers={"step_a": _ok_first, "step_fail": _boom, "step_c": _ok_last},
    )
    runner.save_protocol(
        "resilienza",
        steps=[{"type": "step_a"}, {"type": "step_fail"}, {"type": "step_c"}],
    )

    report = asyncio.run(runner.run_protocol("resilienza"))

    assert calls == ["first", "boom", "last"]
    assert report.ok is False
    assert report.total == 3
    assert report.succeeded == 2
    assert report.failed == 1
    summary = report.to_summary()
    assert "2/3" in summary
    assert "servizio non raggiungibile" in summary


def test_runtime_crud_save_update_delete_protocols(tmp_path: Path):
    cfg_file = tmp_path / "protocols.json"
    runner = ProtocolRunner(config_path=cfg_file)

    created = runner.save_protocol(
        "Protocollo Lettura",
        steps=[{"type": "hud", "mode": "compact"}, {"type": "speak", "text": "Buona lettura."}],
        description="Modalità lettura paper",
        aliases=["lettura paper"],
    )
    assert created["name"] == "lettura"
    assert cfg_file.exists()

    updated = runner.update_protocol(
        "lettura",
        steps=[{"type": "hud", "mode": "normal"}],
        description="Modalità lettura aggiornata",
    )
    assert len(updated["steps"]) == 1
    assert updated["description"] == "Modalità lettura aggiornata"

    # Rilegge da disco per confermare la persistenza
    reloaded = json.loads(cfg_file.read_text(encoding="utf-8"))
    assert "lettura" in reloaded["protocols"]
    assert reloaded["protocols"]["lettura"]["description"] == "Modalità lettura aggiornata"

    assert runner.delete_protocol("lettura") is True
    assert runner.get_protocol("lettura") is None
    assert runner.delete_protocol("inesistente") is False


def test_tool_dispatcher_registration_execution_and_prompt(tmp_path: Path):
    tool_names = {t["name"] for t in TOOL_DECLARATIONS}
    assert "run_protocol" in tool_names
    assert "save_protocol" in tool_names

    ui = DummyUI()
    state = SessionState()
    proto_file = tmp_path / "protocols.json"
    dispatcher = ToolDispatcher(
        ui=ui,
        base_dir=ROOT,
        speak_cb=lambda txt: None,
        speak_error_cb=lambda n, e: None,
        save_session_summary_cb=lambda: None,
        get_session_cb=lambda: None,
        session_state=state,
        protocols_path=proto_file,
    )

    fc_save = SimpleNamespace(
        id="fc-1",
        name="save_protocol",
        args={
            "name": "notte",
            "description": "Protocollo notturno",
            "steps": [
                {"type": "session_mode", "focus_mode": True, "protocol": "notte"},
                {"type": "hud", "mode": "compact"},
            ],
        },
    )
    resp_save = asyncio.run(dispatcher.execute_tool(fc_save))
    assert "salvato correttamente" in resp_save.response["result"]

    fc_run = SimpleNamespace(id="fc-2", name="run_protocol", args={"name": "notte"})
    resp_run = asyncio.run(dispatcher.execute_tool(fc_run))
    assert "2/2" in resp_run.response["result"]
    assert state.focus_mode is True
    assert ui.hud_mode == "compact"

    prompt_text = (ROOT / "core" / "prompt.txt").read_text(encoding="utf-8")
    assert "run_protocol" in prompt_text
    assert "save_protocol" in prompt_text
    assert "Attiva Protocollo Studio" in prompt_text

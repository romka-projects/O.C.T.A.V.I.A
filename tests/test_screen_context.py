"""
tests/test_screen_context.py — Test unitari per Active Vision & Screen Context
(capture_active_window, detect_window_context, analyze_screen_context, GlobalActionHotkey e ToolDispatcher).
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from actions.screen_processor import (
    analyze_screen_context,
    capture_active_window,
    detect_window_context,
    format_screen_context_result,
)
from core.hotkey import GlobalActionHotkey, VISION_DEFAULT_CHORD, chord_label, parse_chord, qt_sequence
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


@pytest.mark.parametrize(
    ("title", "process_name", "mode", "expected"),
    [
        ("engine.py - O.C.T.A.V.I.A - Visual Studio Code", "Code.exe", "auto", "code"),
        ("Windows PowerShell", "WindowsTerminal.exe", "auto", "code"),
        ("Prompt dei comandi", "cmd.exe", "auto", "code"),
        ("Dispensa_Biochimica_Enzimi.pdf - Adobe Acrobat", "Acrobat.exe", "auto", "study"),
        ("arXiv:2405.00123 - Molecular Pathways - Google Chrome", "chrome.exe", "auto", "study"),
        ("Appunti Lezione Biologia - Microsoft Edge", "msedge.exe", "auto", "study"),
        ("Spotify Premium", "Spotify.exe", "auto", "general"),
        ("Esplora file", "explorer.exe", "auto", "general"),
        ("Spotify Premium", "Spotify.exe", "code", "code"),
        ("Prompt dei comandi", "cmd.exe", "study", "study"),
    ],
)
def test_detect_window_context_by_title_and_process(title, process_name, mode, expected):
    assert detect_window_context(title=title, process_name=process_name, mode=mode) == expected


def test_capture_active_window_crops_foreground_and_falls_back_when_minimized():
    fake_win = SimpleNamespace(
        title="main.py - Visual Studio Code",
        left=100,
        top=50,
        width=900,
        height=600,
        isMinimized=False,
        _hWnd=12345,
    )

    captured_regions: list[dict] = []

    class _FakeShot:
        rgb = b"\x00\x00\x00" * 4
        size = (2, 2)

    class _FakeSct:
        monitors = [{"left": 0, "top": 0, "width": 1920, "height": 1080}]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def grab(self, region):
            captured_regions.append(dict(region))
            return _FakeShot()

    fake_mss_mod = SimpleNamespace(mss=lambda: _FakeSct())

    with (
        patch.dict(sys.modules, {"pygetwindow": SimpleNamespace(getActiveWindow=lambda: fake_win)}),
        patch("actions.screen_processor._get_process_name_for_window", return_value=("Code.exe", 4242)),
        patch("actions.screen_processor._get_mss", return_value=fake_mss_mod),
        patch("mss.tools.to_png", return_value=b"PNGDATA"),
        patch("actions.screen_processor._compress", return_value=(b"JPGDATA", "image/jpeg")),
    ):
        img_bytes, mime, meta = capture_active_window()

    assert img_bytes == b"JPGDATA"
    assert mime == "image/jpeg"
    assert meta["title"] == "main.py - Visual Studio Code"
    assert meta["process_name"] == "Code.exe"
    assert meta["fallback_fullscreen"] is False
    assert captured_regions == [{"left": 100, "top": 50, "width": 900, "height": 600}]

    # Finestra minimizzata -> fallback automatico allo schermo intero
    min_win = SimpleNamespace(title="Code", left=-32000, top=-32000, width=160, height=28, isMinimized=True)
    with (
        patch.dict(sys.modules, {"pygetwindow": SimpleNamespace(getActiveWindow=lambda: min_win)}),
        patch("actions.screen_processor._get_process_name_for_window", return_value=("Code.exe", 4242)),
        patch("actions.screen_processor._capture_screen", return_value=(b"FULLJPG", "image/jpeg")) as mock_full,
    ):
        img_bytes2, mime2, meta2 = capture_active_window()

    assert img_bytes2 == b"FULLJPG"
    assert mime2 == "image/jpeg"
    assert meta2["fallback_fullscreen"] is True
    mock_full.assert_called_once()


def test_analyze_screen_context_invokes_multimodal_pipeline_for_code_and_study():
    received_calls: list[list] = []

    def _fake_model_code(contents):
        received_calls.append(contents)
        return (
            "Causa radice: manca la chiave 'id' nel dizionario.\n"
            "```python\nvalue = payload.get('id', 0)\n```"
        )

    copied_clips: list[str] = []
    with patch("actions.screen_processor._copy_to_clipboard_best_effort", side_effect=lambda s: copied_clips.append(s) or True):
        res_code = analyze_screen_context(
            mode="auto",
            custom_question="Controlla questo errore",
            capture_fn=lambda: (
                b"\xff\xd8\xffFAKEJPG",
                "image/jpeg",
                {"title": "server.py - Visual Studio Code", "process_name": "Code.exe"},
            ),
            model_call_fn=_fake_model_code,
        )

    assert res_code["ok"] is True
    assert res_code["context"] == "code"
    assert res_code["copied_fix"] == "value = payload.get('id', 0)"
    assert copied_clips == ["value = payload.get('id', 0)"]
    assert len(received_calls) == 1
    assert len(received_calls[0]) == 2  # [image_part, prompt_text]
    prompt_code = received_calls[0][1]
    assert "traceback" in prompt_code.lower()
    assert "Controlla questo errore" in prompt_code

    # Caso PDF / studio -> prompt compatibile con Prism Study
    study_prompts: list[str] = []

    def _fake_model_study(contents):
        study_prompts.append(contents[1])
        return "Concetti chiave: fosforilazione ossidativa e gradiente protonico."

    res_study = analyze_screen_context(
        mode="auto",
        custom_question="Riassumi questa pagina",
        capture_fn=lambda: (
            b"\xff\xd8\xffPDFJPG",
            "image/jpeg",
            {"title": "Biochimica_Metabolismo.pdf - SumatraPDF", "process_name": "SumatraPDF.exe"},
        ),
        model_call_fn=_fake_model_study,
    )

    assert res_study["ok"] is True
    assert res_study["context"] == "study"
    assert "Prism Study" in study_prompts[0]
    assert "Riassumi questa pagina" in study_prompts[0]
    formatted = format_screen_context_result(res_study)
    assert "ACTIVE VISION · STUDY" in formatted


def test_global_vision_hotkey_and_tool_dispatcher(tmp_path: Path):
    assert parse_chord("Ctrl+Alt+V") == VISION_DEFAULT_CHORD
    assert chord_label(VISION_DEFAULT_CHORD) == "Ctrl+Alt+V"
    assert qt_sequence(VISION_DEFAULT_CHORD) == "Ctrl+Alt+V"

    hits: list[int] = []
    hk = GlobalActionHotkey(on_trigger=lambda: hits.append(1), chord="Ctrl+Alt+V", cooldown_s=2.0)
    assert hk.label == "Ctrl+Alt+V"
    assert hk.trigger() is True
    assert hk.trigger() is False  # cooldown protegge da doppio scatto immediato
    assert hits == [1]

    tool_names = {t["name"] for t in TOOL_DECLARATIONS}
    assert "analyze_screen_context" in tool_names

    ui = _DummyUI()
    dispatcher = ToolDispatcher(
        ui=ui,
        base_dir=ROOT,
        speak_cb=lambda txt: None,
        speak_error_cb=lambda n, e: None,
        save_session_summary_cb=lambda: None,
        get_session_cb=lambda: None,
        protocols_path=tmp_path / "protocols.json",
    )

    fake_res = {
        "ok": True,
        "context": "code",
        "window": {"title": "app.py - Visual Studio Code", "process_name": "Code.exe"},
        "analysis": "Fix: usa int(x) prima della somma.",
        "copied_fix": "total = int(x) + 1",
    }
    fc = SimpleNamespace(
        id="fc-vision-1",
        name="analyze_screen_context",
        args={"mode": "auto", "custom_question": "Controlla questo errore"},
    )
    with patch("core.tool_dispatcher.analyze_screen_context", return_value=fake_res) as mock_analyze:
        resp = asyncio.run(dispatcher.execute_tool(fc))

    mock_analyze.assert_called_once_with(mode="auto", custom_question="Controlla questo errore")
    assert "ACTIVE VISION · CODE" in resp.response["result"]
    assert "Fix copiata negli appunti" in resp.response["result"]
    assert len(ui.shown_content) == 1
    assert "VISION (CODE)" in ui.shown_content[0][0]

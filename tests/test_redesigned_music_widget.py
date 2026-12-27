"""
tests/test_redesigned_music_widget.py — Test pytest per il mini-modulo HUD musicale
ridisegnato (MusicHUDWidget, MarqueeTitleLabel, HUDWaveformWidget) e la sua
coesistenza con S.T.R.A.T.O.S.
"""
import os
import sys

root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication

import memory.config_manager as config_manager
from actions.music_player import control_music
from ui_components.music_widget import HUDWaveformWidget, MarqueeTitleLabel, MusicHUDWidget
from ui_components.window import MainWindow


@pytest.fixture(scope="module")
def qt_app():
    return QApplication.instance() or QApplication(sys.argv)


def test_music_widget_design_and_window_flags(qt_app):
    widget = MusicHUDWidget()
    try:
        widget.show()
        flags = widget.windowFlags()
        assert flags & Qt.WindowType.Tool, "Widget must have Qt.Tool flag"
        assert flags & Qt.WindowType.FramelessWindowHint, "Widget must have FramelessWindowHint"
        assert flags & Qt.WindowType.WindowStaysOnTopHint, "Widget must have WindowStaysOnTopHint"
        assert widget.testAttribute(
            Qt.WidgetAttribute.WA_TranslucentBackground
        ), "Widget must have WA_TranslucentBackground"
        assert widget.width() <= 320 and widget.height() <= 90, "Widget must be a compact HUD mini-module"
    finally:
        widget.close()


def test_marquee_scrolling_for_long_titles(qt_app):
    marquee = MarqueeTitleLabel()
    try:
        marquee.resize(250, 22)

        # Case A: Short title
        marquee.set_track("Short Title", "Artist")
        assert not marquee._needs_scroll, "Short title should not scroll"

        # Case B: Very long title
        long_title = "Symphony No. 9 in D Minor, Op. 125 'Choral': IV. Presto - Allegro assai vivace"
        marquee.set_track(long_title, "Ludwig van Beethoven & London Symphony Orchestra")
        assert marquee._needs_scroll, "Long title exceeding width must enable marquee scrolling"

        # Simulate initial pause ticks and scrolling ticks
        for _ in range(50):
            marquee._on_tick()

        assert marquee._scroll_offset > 0, "Marquee offset must increment smoothly"
    finally:
        marquee._timer.stop()
        marquee.close()


def test_hud_waveform_realtime_audio_pulse(qt_app):
    wave = HUDWaveformWidget()
    widget = MusicHUDWidget()
    try:
        assert not wave._is_playing, "Waveform starts not playing"
        assert wave._timer.isActive(), "Waveform timer active at 40 FPS"

        wave.set_playing(True)
        assert wave._is_playing, "Waveform set to playing"
        tick0 = wave._tick
        wave._on_tick()
        assert wave._tick > tick0, "Waveform tick advances smoothly on animation ticks"

        # Test amplitude update (attack & decay)
        wave.set_audio_level(0.85)
        assert wave._live_amp >= 0.80, f"Expected fast attack >= 0.80, got {wave._live_amp}"
        wave._on_tick()
        assert wave._amp_disp > 0.0, "Smoothed amplitude must increase on tick"

        # Test pause smooth decay
        wave.set_playing(False)
        assert not wave._is_playing, "Waveform stopped"
        for _ in range(30):
            wave._on_tick()
        assert wave._amp_disp < 0.05, f"Smoothed amplitude should decay to ~0 on pause, got {wave._amp_disp}"

        # Test through MusicHUDWidget.set_audio_amplitude
        widget.set_playback_state("PLAYING")
        widget.set_audio_amplitude(0.9)
        assert widget.waveform._live_amp >= 0.80, "set_audio_amplitude must update widget.waveform._live_amp"
    finally:
        wave._timer.stop()
        wave.close()
        widget.close()


def test_free_dragging_and_position_persistence(qt_app, tmp_path, monkeypatch):
    # Isolate config persistence in tmp_path so config/api_keys.json is never modified
    monkeypatch.setattr(config_manager, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(config_manager, "CONFIG_FILE", tmp_path / "api_keys.json")
    monkeypatch.setattr(config_manager, "_cached_config", {})

    config_manager.save_music_widget_pos(450, 220)
    assert config_manager.get_music_widget_pos() == (450, 220)

    w_drag = MusicHUDWidget()
    try:
        w_drag.move(100, 100)
        w_drag.show()

        press_ev = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            QPointF(10.0, 10.0),
            QPointF(110.0, 110.0),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        w_drag.mousePressEvent(press_ev)
        assert w_drag._dragging, "Widget should be in dragging state"

        move_ev = QMouseEvent(
            QMouseEvent.Type.MouseMove,
            QPointF(60.0, 60.0),
            QPointF(260.0, 260.0),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        w_drag.mouseMoveEvent(move_ev)

        rel_ev = QMouseEvent(
            QMouseEvent.Type.MouseButtonRelease,
            QPointF(60.0, 60.0),
            QPointF(260.0, 260.0),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        w_drag.mouseReleaseEvent(rel_ev)
        assert not w_drag._dragging, "Widget should exit dragging state"

        persisted = config_manager.get_music_widget_pos()
        assert persisted == (w_drag.x(), w_drag.y()), (
            f"Persisted pos should match widget pos: {persisted} vs ({w_drag.x()}, {w_drag.y()})"
        )
    finally:
        w_drag.close()


def test_show_hide_voice_actions_and_stratos_coexistence(qt_app):
    win = MainWindow()
    try:
        win.show()

        # 1. Voice actions: show & hide without stopping audio
        control_music({"action": "show"}, player=win)
        assert win.music_widget.isVisible(), "Music widget must be visible after show action"

        control_music({"action": "hide"}, player=win)
        assert not win.music_widget.isVisible(), "Music widget must be hidden after hide action"

        # 2. Sequence: Mostra -> Nascondi -> Attiva Stratos -> Mostra musica durante Stratos -> Nascondi musica
        win.show_music_hud({"title": "Cyber Anthem", "artist": "Octavia Core"})
        assert win.music_widget.isVisible(), "Music widget must be visible"

        win.hide_music_hud()
        assert not win.music_widget.isVisible(), "Music widget must be hidden"

        win.toggle_chess()
        assert win.is_stratos_active(), "Stratos must be active"
        assert win.stratos_hud_widget.isVisible(), "Stratos HUD widget must be visible"
        assert win.stratos_side_widget.isVisible(), "Stratos side widget must be visible"
        assert win.stratos_hud_widget.board_widget.interactive, "Board widget must be interactive"

        win.show_music_hud({"title": "Grandmaster Focus", "artist": "Neural Beats"})
        assert win.music_widget.isVisible(), "Music widget visible alongside Stratos"
        assert win.is_stratos_active(), "Stratos must remain active and visible in central HUD"
        assert win.stratos_hud_widget.isVisible(), "Stratos HUD widget remains visible"

        win.hide_music_hud()
        assert not win.music_widget.isVisible(), "Music widget hidden"
        assert win.is_stratos_active(), "Stratos remains completely active without disruption"

        # 3. Toggle Stratos off restores default HUD
        win.toggle_chess()
        assert not win.is_stratos_active(), "Stratos should be deactivated after toggle off"
        assert not win.stratos_side_widget.isVisible(), "Stratos side widget should be hidden"
        assert win._hud_cam_stack.currentWidget() == win.hud, "Default HUD should be restored"
    finally:
        win.close()

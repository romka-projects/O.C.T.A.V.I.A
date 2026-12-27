"""
tests/test_multimonitor_resize.py — Verifica che il cambio monitor/DPI non allarghi
eccessivamente la finestra MainWindow e che la geometria venga clampata al nuovo QScreen.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

root_dir = Path(__file__).resolve().parent.parent
if str(root_dir) not in sys.path:
    sys.path.insert(0, str(root_dir))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QRect, QSize
from PyQt6.QtWidgets import QApplication


def test_mainwindow_clamps_inflated_size_on_screen_change():
    app = QApplication.instance() or QApplication(sys.argv)
    from ui_components.main_window.window import MainWindow

    win = MainWindow()
    try:
        win._preferred_size = QSize(980, 700)
        # Simula allargamento anomalo causato da WM_DPICHANGED su monitor diverso
        win._in_screen_transition = True
        win.resize(1680, 1020)

        # 1. Monitor secondario standard (1920x1040): deve tornare a 980x700 (non restare 1680x1020!)
        big_screen = SimpleNamespace(
            name=lambda: "DP-2",
            availableGeometry=lambda: QRect(1920, 0, 1920, 1040),
        )
        win._clamp_to_screen(big_screen)
        assert win.width() == 980
        assert win.height() == 700
        assert 1920 <= win.x() <= 1920 + 1920 - 980

        # 2. Monitor secondario compatto / alto DPI (900x600 logici): clampa entro i bordi disponibili
        small_screen = SimpleNamespace(
            name=lambda: "eDP-1",
            availableGeometry=lambda: QRect(0, 0, 900, 600),
        )
        win._clamp_to_screen(small_screen)
        assert win.width() <= 900 - 16
        assert win.height() <= 600 - 16
        assert win.minimumWidth() <= 900 - 16
    finally:
        win.close()
        app.processEvents()


def test_command_input_card_centered_under_voice_hud():
    app = QApplication.instance() or QApplication(sys.argv)
    from ui_components.main_window.window import MainWindow

    win = MainWindow()
    try:
        win.resize(1280, 820)
        win.show()
        app.processEvents()

        cmd_geo = win._command_card.geometry()
        hud_geo = win._center_split.geometry()
        left_geo = win._left_panel.geometry()
        right_geo = win._right_panel.geometry()

        assert win._command_card.isVisible() is True
        assert win._input.isVisible() is True
        # Sotto la colonna HUD/linea della voce, senza sovrapposizioni con i pannelli laterali
        assert cmd_geo.top() >= hud_geo.bottom()
        assert cmd_geo.left() >= left_geo.right()
        assert cmd_geo.right() <= right_geo.left()
        # Centrato orizzontalmente rispetto al nucleo/linea vocale centrale
        assert abs(cmd_geo.center().x() - hud_geo.center().x()) <= 2
    finally:
        win.close()
        app.processEvents()

"""
ui_components/window.py — Facciata di retrocompatibilità verso `ui_components.main_window`.
"""
from ui_components.main_window import *  # noqa: F401, F403
from ui_components.main_window import (
    HudSyncMixin,
    MainWindow,
    WindowEventsMixin,
    _apply_advanced_glassmorphism,
)

__all__ = [
    "MainWindow",
    "WindowEventsMixin",
    "HudSyncMixin",
    "_apply_advanced_glassmorphism",
]

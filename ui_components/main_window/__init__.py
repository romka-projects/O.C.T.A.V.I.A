"""
ui_components/main_window — Pacchetto modulare per MainWindow di O.C.T.A.V.I.A.
"""
from ui_components.main_window.camera_controller import CameraControllerMixin
from ui_components.main_window.events import WindowEventsMixin
from ui_components.main_window.hud_sync import HudSyncMixin
from ui_components.main_window.overlay_manager import OverlayManagerMixin
from ui_components.main_window.vault_controller import VaultCommandControllerMixin
from ui_components.main_window.video_controller import VideoControllerMixin
from ui_components.main_window.window import MainWindow, _apply_advanced_glassmorphism

__all__ = [
    "MainWindow",
    "WindowEventsMixin",
    "HudSyncMixin",
    "CameraControllerMixin",
    "VideoControllerMixin",
    "OverlayManagerMixin",
    "VaultCommandControllerMixin",
    "_apply_advanced_glassmorphism",
]

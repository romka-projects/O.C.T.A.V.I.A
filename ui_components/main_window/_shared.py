"""
ui_components/main_window/_shared.py — Import condivisi dai moduli di MainWindow
(`window.py`, `events.py`, `hud_sync.py`) per evitare la tripla duplicazione di 95 righe.
"""
from __future__ import annotations

import json
import math
import os
import platform
import random
import subprocess
import sys
import threading
import time
from pathlib import Path

from PyQt6.QtCore import (
    QEasingCurve,
    QEvent,
    QLineF,
    QMimeData,
    QObject,
    QParallelAnimationGroup,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    QSizeF,
    Qt,
    QTimer,
    QUrl,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QConicalGradient,
    QFont,
    QFontDatabase,
    QIcon,
    QKeySequence,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
    QShortcut,
)

try:
    from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
    from PyQt6.QtMultimediaWidgets import QGraphicsVideoItem
except Exception:
    QAudioOutput = QMediaPlayer = QGraphicsVideoItem = None

from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizeGrip,
    QSizePolicy,
    QSlider,
    QSplitter,
    QStackedWidget,
    QSystemTrayIcon,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.logger import get_logger
from core.pomodoro import PomodoroEngine
from music_engine.player import player_instance
from ui_components.canvas import HudCanvas
from ui_components.compact_hud import MODE_BAR, MODE_CORE, CompactHudWidget
from ui_components.hud_frames import (
    ChamferedButton,
    ChamferedPanel,
    HeaderIconButton,
    HudBackgroundWidget,
    HudFooterBar,
    HudHeaderBar,
    chamfered_path,
    chamfered_polygon,
    hud_btn_qss,
    hud_input_qss,
    paint_chamfered_frame,
)
from ui_components.music_widget import MusicHUDWidget
from ui_components.overlays import *  # noqa: F401, F403
from ui_components.pomodoro_sidebar import PomodoroSidebar
from ui_components.pomodoro_widget import OctagonPomodoroWidget, PomodoroWidget
from ui_components.stratos import StratosChessWidget, StratosHudWidget, StratosSidebarWidget
from ui_components.stratos_status_panel import StratosStatusPanel
from ui_components.theme import *  # noqa: F401, F403
from ui_components.timer_widget import OctaviaTimerWidget
from ui_components.widgets import *  # noqa: F401, F403

logger = get_logger("ui")

# Re-esporta anche i simboli con underscore singolo (es. _CameraPreview, _RIGHT_W, _WIN_HIDE)
# esattamente come facevano gli `import *` originali in window.py / events.py / hud_sync.py.
__all__ = [name for name in list(globals()) if not name.startswith("__")]


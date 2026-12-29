"""
Pacchetto UI Components per Octavia AI.
Fornisce widget UI modulari, canvas, overlay, tema e finestra principale.
"""
from ui_components.canvas import HudCanvas
from ui_components.quantum_core import (
    OctaviaD8CoreWidget, OctaviaCoreWidget, Octavia3DCoreWidget, render_quantum_core
)
from ui_components.compact_hud import CompactHudWidget
from ui_components.window import MainWindow
from ui_components.stratos_chess import (
    StratosHudWidget,
    StratosSidebarWidget,
    StratosChessWidget,
    StratosChessBoard,
    StratosCornerCore,
    ZoneChessWidget,
    ZoneChessBoard,
)
from ui_components.stratos_status_panel import StratosStatusPanel
from ui_components.contact_hud_widget import ContactHUDWidget
from ui_components.cenerentola_widget import CenerentolaWidget
from ui_components.hud_frames import (
    ChamferedButton,
    ChamferedPanel,
    HeaderIconButton,
    HudFooterBar,
    HudHeaderBar,
)
from ui_components.octagon_gauge import OctagonGauge

__all__ = [
    "HudCanvas",
    "OctaviaD8CoreWidget",
    "OctaviaCoreWidget",
    "Octavia3DCoreWidget",
    "render_quantum_core",
    "CompactHudWidget",
    "MainWindow",
    "StratosHudWidget",
    "StratosSidebarWidget",
    "StratosChessWidget",
    "StratosChessBoard",
    "StratosCornerCore",
    "ZoneChessWidget",
    "ZoneChessBoard",
    "StratosStatusPanel",
    "ContactHUDWidget",
    "CenerentolaWidget",
    "ChamferedPanel",
    "ChamferedButton",
    "HeaderIconButton",
    "HudHeaderBar",
    "HudFooterBar",
    "OctagonGauge",
]

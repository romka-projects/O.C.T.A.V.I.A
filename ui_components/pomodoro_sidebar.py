"""
Riquadro di controllo Pomodoro (Z.O.N.E.) per il pannello di sinistra.
Cornice con angoli smussati a 45° e pulsanti dual-accent (Ciano struttura + Ambra hover/attivo).
"""
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QFrame, QLabel, QVBoxLayout
from ui_components.hud_frames import ChamferedButton, ChamferedPanel
from ui_components.theme import C


class PomodoroSidebar(ChamferedPanel):
    request_start = pyqtSignal(str)  # "light" o "intense"
    request_pause = pyqtSignal()
    request_stop = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent, chamfer=9.0, active=False, bg_alpha=205, border_alpha=68)
        self.init_ui()

    def init_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 7, 8, 7)
        lay.setSpacing(4)

        # Intestazione del riquadro con accento ambra sul simbolo
        title = QLabel(
            f"<span style='color:{C.AMBER_CORE};'>◈</span> "
            f"<span style='color:{C.CYAN_STRUCT};'>Z.O.N.E.</span>"
        )
        title.setToolTip("Z.O.N.E. — Zero-distraction Optimization Network Engine")
        title.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        title.setStyleSheet("background: transparent; border: none;")
        lay.addWidget(title)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"background: {C.CYAN_BORDER}; max-height: 1px; border: none;")
        lay.addWidget(sep)

        # Informazioni di stato e cicli in tonalità grigio-ciano / ambra tenue
        self.status_lbl = QLabel("Stato: IDLE")
        self.status_lbl.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        self.status_lbl.setStyleSheet(f"color: {C.CYAN_MUTED}; background: transparent; border: none;")
        lay.addWidget(self.status_lbl)

        self.cycles_lbl = QLabel("Cicli: 0 / 4")
        self.cycles_lbl.setFont(QFont("Courier New", 7))
        self.cycles_lbl.setStyleSheet(f"color: {C.AMBER_SOFT}; background: transparent; border: none;")
        lay.addWidget(self.cycles_lbl)

        lay.addSpacing(2)

        btn_font = QFont("Courier New", 7, QFont.Weight.Bold)

        self.btn_light = ChamferedButton("LEGGERO (25/5)", self, chamfer=5.0, accent="amber")
        self.btn_light.setFont(btn_font)
        self.btn_light.setFixedHeight(21)
        self.btn_light.clicked.connect(lambda: self.request_start.emit("light"))
        lay.addWidget(self.btn_light)

        self.btn_intense = ChamferedButton("INTENSO (45/10)", self, chamfer=5.0, accent="amber")
        self.btn_intense.setFont(btn_font)
        self.btn_intense.setFixedHeight(21)
        self.btn_intense.clicked.connect(lambda: self.request_start.emit("intense"))
        lay.addWidget(self.btn_intense)

        self.btn_pause = ChamferedButton("PAUSA / RIPRENDI", self, chamfer=5.0, accent="cyan")
        self.btn_pause.setFont(btn_font)
        self.btn_pause.setFixedHeight(21)
        self.btn_pause.clicked.connect(self.request_pause.emit)
        lay.addWidget(self.btn_pause)

        self.btn_stop = ChamferedButton("INTERROMPI", self, chamfer=5.0, accent="danger")
        self.btn_stop.setFont(btn_font)
        self.btn_stop.setFixedHeight(21)
        self.btn_stop.clicked.connect(self.request_stop.emit)
        lay.addWidget(self.btn_stop)

    def update_info(self, state: str, mode: str, cycles: int):
        is_running = str(state).upper() not in ("IDLE", "STOPPED", "")
        self.set_active(is_running)
        st_col = C.AMBER_BRIGHT if is_running else C.CYAN_MUTED
        self.status_lbl.setStyleSheet(f"color: {st_col}; background: transparent; border: none;")
        self.status_lbl.setText(f"Stato: {state}")
        self.cycles_lbl.setText(f"Cicli: {cycles}/4 [{mode.upper()}]")

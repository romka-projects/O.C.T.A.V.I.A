"""
Octavia AI -- HUD Timer / Stopwatch Widget (Mark LV)
Modulo geometrico per countdown di studio e cronometro in stile O.C.T.A.V.I.A. HUD,
allineato alla grafica vettoriale degli ottagoni delle prestazioni (`OctagonGauge`).
"""
from __future__ import annotations

import math
from typing import Optional

try:
    from PyQt6.QtCore import (
        Qt, QTimer, QTime, QPointF, QRectF, pyqtSignal as Signal, pyqtSignal,
    )
    from PyQt6.QtGui import (
        QPainter, QColor, QPen, QBrush, QFont, QPolygonF, QRadialGradient,
    )
    from PyQt6.QtWidgets import (
        QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
        QGraphicsDropShadowEffect, QSizePolicy,
    )
except ImportError:
    from PySide6.QtCore import (
        Qt, QTimer, QTime, QPointF, QRectF, Signal,
    )
    from PySide6.QtGui import (
        QPainter, QColor, QPen, QBrush, QFont, QPolygonF, QRadialGradient,
    )
    from PySide6.QtWidgets import (
        QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
        QGraphicsDropShadowEffect, QSizePolicy,
    )
    pyqtSignal = Signal

from ui_components.hud_frames import ChamferedButton
from ui_components.octagon_gauge import render_octagon_timer
from ui_components.theme import C


class CyberOctagonTimerCanvas(QWidget):
    """
    Canvas geometrico personalizzato con rendering vettoriale HUD ad alte prestazioni.
    Condivide esattamente la grafica degli ottagoni delle prestazioni (doppio bordo,
    tacche radiali, gradiente perimetrale giallo-arancio -> rosso acceso con glow).
    """

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(240, 240)

        self.time_str: str = "00:00"
        self.full_time_str: str = "00:00:00"
        self.progress: float = 1.0
        self.mode_str: str = "STANDBY"
        self.is_warning: bool = False
        self.is_expired: bool = False
        self.anim_phase: float = 0.0

        # Timer per l'animazione grafica a 30 FPS
        self.anim_timer = QTimer(self)
        self.anim_timer.timeout.connect(self._on_anim_tick)

    def start_animation(self) -> None:
        if not self.anim_timer.isActive():
            self.anim_timer.start(33)

    def stop_animation(self) -> None:
        if self.anim_timer.isActive():
            self.anim_timer.stop()
        self.update()

    def _on_anim_tick(self) -> None:
        self.anim_phase += 0.04
        if self.anim_phase > 2.0 * math.pi * 100.0:
            self.anim_phase = 0.0
        self.update()

    def set_time_data(
        self,
        time_str: str,
        progress: float,
        is_warning: bool = False,
        is_expired: bool = False,
        mode: str = "COUNTDOWN",
        full_time_str: str = "",
    ) -> None:
        """Aggiorna i parametri di telemetria e scatena il ridisegno vettoriale."""
        self.time_str = time_str
        self.progress = max(0.0, min(1.0, progress))
        self.is_warning = is_warning
        self.is_expired = is_expired
        self.mode_str = mode
        if full_time_str:
            self.full_time_str = full_time_str
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        if not p.isActive():
            return

        w = float(self.width())
        h = float(self.height())
        cx = w * 0.5
        cy = h * 0.5
        side = min(w, h) * 0.94

        if self.mode_str == "COUNTDOWN":
            hdr_r = "AVVISO" if self.is_warning else "COUNTDOWN"
            unit_txt = "MIN:SEC" if len(self.time_str) <= 5 else "HH:MM:SS"
            bot_txt = f"{self.progress * 100.0:.0f}%"
            badge = "Z.O.N.E."
        elif self.mode_str == "STOPWATCH":
            hdr_r = "CRONO"
            unit_txt = "MIN:SEC" if len(self.time_str) <= 5 else "HH:MM:SS"
            bot_txt = f"{int(self.progress * 60)}s / 60s"
            badge = "TIMER"
        elif self.mode_str == "EXPIRED":
            hdr_r = "SCADUTO"
            unit_txt = "00:00"
            bot_txt = "COMPLETATO"
            badge = "Z.O.N.E."
        else:
            hdr_r = "STANDBY"
            unit_txt = "MIN:SEC"
            bot_txt = "PRONTO"
            badge = "Z.O.N.E."

        render_octagon_timer(
            p,
            cx,
            cy,
            side,
            time_text=self.time_str,
            progress=self.progress,
            header_left="Z.O.N.E.",
            header_right=hdr_r,
            unit_text=unit_txt,
            bottom_text=bot_txt,
            badge_label=badge,
            accent_expired=self.is_expired,
        )
        p.end()


class OctaviaTimerWidget(QWidget):
    """
    Widget completo HUD per la gestione del Timer di studio e Cronometro di Octavia.
    Integra il canvas ottagonale personalizzato, intestazione telemetrica, pulsantiere
    di controllo smussate e sintesi vocale Edge TTS alla scadenza del conteggio.
    """

    timer_expired = pyqtSignal()
    request_close = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self.voice_enabled: bool = True
        self.is_running: bool = False
        self.is_countdown: bool = False
        self.total_seconds: int = 0
        self.current_seconds: int = 0
        self.time_left: QTime = QTime(0, 0, 0)

        self.init_ui()

        # Timer periodico da 1 secondo per il tick temporale
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_display)

    def init_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        main_layout.setContentsMargins(16, 12, 16, 12)
        main_layout.setSpacing(10)

        # ── 1. Telemetria Superiore / Intestazione HUD ──
        header_box = QVBoxLayout()
        header_box.setSpacing(2)

        self.status_label = QLabel("OCTAVIA_CORE // STANDBY", self)
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_label.setFont(QFont("Consolas", 12, QFont.Weight.Bold))
        self.status_label.setStyleSheet(f"color: {C.CYAN_STRUCT}; letter-spacing: 2px;")

        glow_status = QGraphicsDropShadowEffect(self)
        glow_status.setBlurRadius(10)
        glow_status.setColor(QColor(0, 229, 255, 145))
        glow_status.setOffset(0, 0)
        self.status_label.setGraphicsEffect(glow_status)

        self.telemetry_label = QLabel("BUFFER: STABLE // QUANTUM_CLOCK", self)
        self.telemetry_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.telemetry_label.setFont(QFont("Consolas", 8))
        self.telemetry_label.setStyleSheet(f"color: {C.CYAN_MUTED}; letter-spacing: 1px;")

        header_box.addWidget(self.status_label)
        header_box.addWidget(self.telemetry_label)
        main_layout.addLayout(header_box)

        # ── 2. Canvas Ottagonale Geometrico Centrale ──
        self.canvas = CyberOctagonTimerCanvas(self)
        main_layout.addWidget(self.canvas, stretch=1)

        # Label tempo legacy mantenuta per compatibilità retroattiva completa
        self.time_label = QLabel("00:00:00", self)
        self.time_label.setVisible(False)
        main_layout.addWidget(self.time_label)

        # ── 3. Pulsantiera di Controllo HUD Inferiore (smussata a 45°) ──
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(8)
        btn_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        btn_font = QFont("Consolas", 8, QFont.Weight.Bold)

        self.btn_toggle = ChamferedButton("▶ AVVIA", self, chamfer=5.0, accent="amber")
        self.btn_toggle.setFont(btn_font)
        self.btn_toggle.setFixedHeight(28)
        self.btn_toggle.setMinimumWidth(92)
        self.btn_toggle.clicked.connect(self._on_toggle_clicked)

        self.btn_add5 = ChamferedButton("+5 MIN", self, chamfer=5.0, accent="amber")
        self.btn_add5.setFont(btn_font)
        self.btn_add5.setFixedHeight(28)
        self.btn_add5.setMinimumWidth(74)
        self.btn_add5.clicked.connect(self._on_add5_clicked)

        self.btn_reset = ChamferedButton("↺ RESET", self, chamfer=5.0, accent="cyan")
        self.btn_reset.setFont(btn_font)
        self.btn_reset.setFixedHeight(28)
        self.btn_reset.setMinimumWidth(78)
        self.btn_reset.clicked.connect(self._on_reset_clicked)

        self.btn_close = ChamferedButton("⛶ RITORNA AL CORE", self, chamfer=5.0, accent="cyan")
        self.btn_close.setFont(btn_font)
        self.btn_close.setFixedHeight(28)
        self.btn_close.setMinimumWidth(134)
        self.btn_close.clicked.connect(self._on_close_clicked)

        btn_layout.addWidget(self.btn_toggle)
        btn_layout.addWidget(self.btn_add5)
        btn_layout.addWidget(self.btn_reset)
        btn_layout.addWidget(self.btn_close)
        main_layout.addLayout(btn_layout)

    # ── Metodi di Controllo e API Retrocompatibili ─────────────────────────

    def start_countdown(self, hours: int = 0, minutes: int = 0, seconds: int = 0) -> None:
        """Avvia una sessione di studio con conto alla rovescia."""
        total = hours * 3600 + minutes * 60 + seconds
        if total <= 0:
            minutes = 25
            total = 25 * 60

        self.total_seconds = total
        self.current_seconds = total
        h_n, rem = divmod(total, 3600)
        m_n, s_n = divmod(rem, 60)
        self.time_left = QTime(h_n % 24, m_n, s_n)
        self.is_countdown = True
        self.is_running = True

        self.status_label.setText("OCTAVIA_CORE // STUDY_MODE_ACTIVE")
        self.telemetry_label.setText("BUFFER: ACTIVE // SEC_ALLOC: 100%")
        self.btn_toggle.setText("⏸ PAUSA")

        self.canvas.start_animation()
        self.timer.start(1000)
        self._sync_canvas_display()

    def start_stopwatch(self) -> None:
        """Avvia il cronometro progressivo HUD."""
        self.total_seconds = 0
        self.current_seconds = 0
        self.time_left = QTime(0, 0, 0)
        self.is_countdown = False
        self.is_running = True

        self.status_label.setText("OCTAVIA_CORE // STOPWATCH_ACTIVE")
        self.telemetry_label.setText("BUFFER: CHRONO // REALTIME")
        self.btn_toggle.setText("⏸ PAUSA")

        self.canvas.start_animation()
        self.timer.start(1000)
        self._sync_canvas_display()

    def stop_timer(self) -> None:
        """Mette in pausa il conteggio corrente."""
        self.timer.stop()
        self.is_running = False
        self.btn_toggle.setText("▶ RIPRENDI")
        self.status_label.setText("OCTAVIA_CORE // TIMER_PAUSED")
        self.telemetry_label.setText("BUFFER: HOLD // FROZEN")
        self.canvas.stop_animation()

    def resume_timer(self) -> None:
        """Riprende il conteggio dopo una pausa."""
        if not self.is_running and (self.current_seconds > 0 or not self.is_countdown):
            self.is_running = True
            self.timer.start(1000)
            self.canvas.start_animation()
            self.btn_toggle.setText("⏸ PAUSA")
            if self.is_countdown:
                self.status_label.setText("OCTAVIA_CORE // STUDY_MODE_ACTIVE")
                self.telemetry_label.setText("BUFFER: ACTIVE // COUNTDOWN")
            else:
                self.status_label.setText("OCTAVIA_CORE // STOPWATCH_ACTIVE")
                self.telemetry_label.setText("BUFFER: CHRONO // REALTIME")

    def reset_timer(self) -> None:
        """Ripristina il timer allo stato iniziale di standby."""
        self.timer.stop()
        self.is_running = False
        self.is_countdown = False
        self.total_seconds = 0
        self.current_seconds = 0
        self.time_left = QTime(0, 0, 0)

        self.status_label.setText("OCTAVIA_CORE // STANDBY")
        self.telemetry_label.setText("BUFFER: STABLE // QUANTUM_CLOCK")
        self.btn_toggle.setText("▶ AVVIA")
        self.time_label.setText("00:00:00")

        self.canvas.stop_animation()
        self.canvas.set_time_data("00:00", 1.0, is_warning=False, is_expired=False, mode="STANDBY")
        self.update()

    def add_time(self, seconds: int = 300) -> None:
        """Aggiunge tempo alla sessione attiva o avvia un conto alla rovescia di 5 minuti."""
        if self.is_countdown:
            self.current_seconds += seconds
            self.total_seconds = max(self.total_seconds, self.current_seconds)
            h_n, rem = divmod(max(0, self.current_seconds), 3600)
            m_n, s_n = divmod(rem, 60)
            self.time_left = QTime(h_n % 24, m_n, s_n)
            if not self.is_running:
                self.resume_timer()
            self._sync_canvas_display()
        else:
            self.start_countdown(minutes=max(1, seconds // 60), seconds=seconds % 60)

    def update_display(self) -> None:
        """Aggiorna il conteggio ogni secondo e gestisce la scadenza."""
        if self.is_countdown:
            if self.current_seconds <= 0:
                self._handle_expiration()
                return

            self.current_seconds -= 1
            h_n, rem = divmod(max(0, self.current_seconds), 3600)
            m_n, s_n = divmod(rem, 60)
            self.time_left = QTime(h_n % 24, m_n, s_n)

            if self.current_seconds <= 0:
                self._handle_expiration()
                return

            self._sync_canvas_display()
        else:
            self.current_seconds += 1
            h_n, rem = divmod(max(0, self.current_seconds), 3600)
            m_n, s_n = divmod(rem, 60)
            self.time_left = QTime(h_n % 24, m_n, s_n)
            self._sync_canvas_display()

    def _sync_canvas_display(self) -> None:
        """Sincronizza il display digitale e la barra poligonale."""
        secs = max(0, int(self.current_seconds))
        h_n, rem = divmod(secs, 3600)
        m_n, s_n = divmod(rem, 60)
        full_str = f"{h_n:02d}:{m_n:02d}:{s_n:02d}"
        self.time_label.setText(full_str)

        if h_n == 0:
            disp_str = f"{m_n:02d}:{s_n:02d}"
        else:
            disp_str = full_str

        if self.is_countdown:
            tot = max(1, self.total_seconds)
            progress = max(0.0, min(1.0, self.current_seconds / float(tot)))
            is_warning = (self.current_seconds <= 180 or progress <= 0.20) and self.current_seconds > 0
            self.canvas.set_time_data(
                disp_str,
                progress,
                is_warning=is_warning,
                is_expired=False,
                mode="COUNTDOWN",
                full_time_str=full_str,
            )
        else:
            progress = (self.current_seconds % 60) / 60.0
            self.canvas.set_time_data(
                disp_str,
                progress,
                is_warning=False,
                is_expired=False,
                mode="STOPWATCH",
                full_time_str=full_str,
            )

    def _handle_expiration(self) -> None:
        """Gestisce il completamento della sessione con allarme visivo e notifica vocale."""
        self.timer.stop()
        self.is_running = False
        self.current_seconds = 0
        self.time_left = QTime(0, 0, 0)
        self.time_label.setText("00:00:00")

        self.status_label.setText("OCTAVIA_CORE // TIME_EXPIRED")
        self.telemetry_label.setText("BUFFER: COMPLETE // ZERO_STATE")
        self.btn_toggle.setText("↺ RIAVVIA")

        self.canvas.stop_animation()
        self.canvas.set_time_data("00:00", 0.0, is_warning=False, is_expired=True, mode="EXPIRED")

        if self.voice_enabled:
            try:
                from edge_voice_manager import OctaviaVoice
                OctaviaVoice.speak("Sessione di studio completata, Romano. Ottimo lavoro.")
            except Exception:
                pass

        self.timer_expired.emit()

    # ── Gestione Eventi Click Controlli ───────────────────────────────────

    def _on_toggle_clicked(self) -> None:
        if self.is_running:
            self.stop_timer()
        else:
            if self.is_countdown and self.current_seconds > 0:
                self.resume_timer()
            elif not self.is_countdown and self.current_seconds > 0:
                self.resume_timer()
            else:
                self.start_countdown(minutes=25)

    def _on_add5_clicked(self) -> None:
        self.add_time(300)

    def _on_reset_clicked(self) -> None:
        self.reset_timer()

    def _on_close_clicked(self) -> None:
        self.stop_timer()
        self.request_close.emit()
        parent = self.parent()
        if parent and hasattr(parent, "hide_timer_widget") and callable(parent.hide_timer_widget):
            parent.hide_timer_widget()

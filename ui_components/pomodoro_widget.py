"""
Widget grafico Pomodoro Ottagonale in perfetto stile HUD / Octavia Mark LV.
"""
import math
from enum import Enum
from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal as Signal
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QBrush, QPolygonF
from PyQt6.QtWidgets import QWidget
from ui_components.octagon_gauge import render_octagon_timer
from ui_components.theme import C, qcol


class PomodoroPhase(Enum):
    FOCUS = "Focus"
    SHORT_BREAK = "Short Break"
    LONG_BREAK = "Long Break"


class OctagonPomodoroWidget(QWidget):
    phase_started = Signal(str, int)  # (nome_fase, durata_secondi)
    phase_completed = Signal(str)     # (nome_fase)
    tick = Signal(int, int)           # (secondi_rimasti, secondi_totali)

    # Segnali di compatibilità per il dispatcher Octavia
    request_start = Signal(str)
    request_stop = Signal()

    def __init__(self, bars_per_side=6, parent=None):
        if isinstance(bars_per_side, QWidget):
            parent = bars_per_side
            bars_per_side = 6
        super().__init__(parent)
        self.bars_per_side = bars_per_side

        # Configurazioni in secondi (Studio intenso 45m, Pausa breve 10m, Pausa lunga 15m)
        self.durations = {
            PomodoroPhase.FOCUS: 45 * 60,
            PomodoroPhase.SHORT_BREAK: 10 * 60,
            PomodoroPhase.LONG_BREAK: 15 * 60,
        }

        self.current_phase = PomodoroPhase.FOCUS
        self.total_seconds = self.durations[self.current_phase]
        self.remaining_seconds = float(self.total_seconds)
        self.is_running = False
        self.cycle_count = 0

        self.setMinimumSize(280, 280)

        self.clock_timer = QTimer(self)
        self.clock_timer.setInterval(100)
        self.clock_timer.timeout.connect(self._handle_tick)

    def start_session(self, phase=PomodoroPhase.FOCUS, custom_minutes: int | None = None):
        self.current_phase = phase
        if custom_minutes:
            self.total_seconds = custom_minutes * 60
        else:
            self.total_seconds = self.durations[phase]

        self.remaining_seconds = float(self.total_seconds)
        self.is_running = True
        self.clock_timer.start()
        self.phase_started.emit(self.current_phase.value, self.total_seconds)
        self.update()

    def toggle_pause(self):
        if self.is_running:
            self.is_running = False
            self.clock_timer.stop()
        else:
            if self.remaining_seconds > 0:
                self.is_running = True
                self.clock_timer.start()
        self.update()

    def reset_current(self):
        self.clock_timer.stop()
        self.is_running = False
        self.remaining_seconds = float(self.total_seconds)
        self.update()

    def update_data(self, state: str, mode: str, time_left: int, total: int, cycles: int = 0):
        """Aggiorna i parametri dal controller centrale senza interferire col clock interno."""
        if state == "FOCUS":
            self.current_phase = PomodoroPhase.FOCUS
        elif "LONG" in state:
            self.current_phase = PomodoroPhase.LONG_BREAK
        elif "BREAK" in state or "SHORT" in state:
            self.current_phase = PomodoroPhase.SHORT_BREAK
        self.remaining_seconds = float(time_left)
        self.total_seconds = max(1, total)
        self.cycle_count = cycles
        self.update()

    def _handle_tick(self):
        self.remaining_seconds -= 0.1
        if self.remaining_seconds <= 0:
            self.remaining_seconds = 0
            self.clock_timer.stop()
            self.is_running = False
            self.phase_completed.emit(self.current_phase.value)
            self._advance_phase()

        self.tick.emit(int(self.remaining_seconds), self.total_seconds)
        self.update()

    def _advance_phase(self):
        if self.current_phase == PomodoroPhase.FOCUS:
            self.cycle_count += 1
            if self.cycle_count % 4 == 0:
                self.start_session(PomodoroPhase.LONG_BREAK)
            else:
                self.start_session(PomodoroPhase.SHORT_BREAK)
        else:
            self.start_session(PomodoroPhase.FOCUS)

    def _get_octagon_points(self, cx, cy, radius):
        pts = []
        for i in range(8):
            angle = -math.pi / 2 - math.pi / 8 + i * (math.pi / 4)
            pts.append(
                QPointF(cx + radius * math.cos(angle), cy + radius * math.sin(angle))
            )
        return pts

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            cx = self.width() / 2.0
            cy = self.height() / 2.0
            side = min(self.width(), self.height()) * 0.92

            total_sec = float(self.total_seconds) if self.total_seconds > 0 else 1.0
            progress = max(0.0, min(1.0, self.remaining_seconds / total_sec))

            mins, secs = divmod(int(max(0, self.remaining_seconds)), 60)
            time_str = f"{mins:02d}:{secs:02d}"

            if not self.is_running and self.remaining_seconds < self.total_seconds:
                phase_txt = "PAUSA"
            elif self.current_phase == PomodoroPhase.FOCUS:
                phase_txt = "FOCUS"
            elif self.current_phase == PomodoroPhase.LONG_BREAK:
                phase_txt = "PAUSA LUNGA"
            else:
                phase_txt = "PAUSA"

            render_octagon_timer(
                painter,
                cx,
                cy,
                side,
                time_text=time_str,
                progress=progress,
                header_left="Z.O.N.E.",
                header_right=phase_txt,
                unit_text="MIN:SEC",
                bottom_text=f"{progress * 100.0:.0f}%",
                badge_label="Z.O.N.E.",
            )
        except Exception as e:
            print(f"[OctagonPomodoroWidget] Errore di rendering HUD: {e}")
        finally:
            painter.end()


# Alias di compatibilità
PomodoroWidget = OctagonPomodoroWidget

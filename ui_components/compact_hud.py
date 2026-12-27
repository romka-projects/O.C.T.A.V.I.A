"""
CompactHudWidget: HUD cyber fluttuante minimale (Barra Vocale o Mini Nucleo).
Consente di eseguire Octavia in un widget desktop compatto sempre in primo piano,
che reagisce ai livelli audio in tempo reale, mostra lo stato dell'assistente e supporta
il ripristino istantaneo con un clic alla dashboard completa.
"""
from __future__ import annotations

import json
import logging
import math
import random
import threading
import time

from PyQt6.QtCore import QLineF, QPoint, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QCursor,
    QFont,
    QKeySequence,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
    QShortcut,
)
from PyQt6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from ui_components.quantum_core import render_quantum_core
from ui_components.theme import (
    API_FILE,
    APP_VERSION,
    C,
    _read_full_config,
    qcol,
    save_json_atomic,
)

logger = logging.getLogger("octavia.compact_hud")

MODE_BAR  = "bar"
MODE_CORE = "core"

BG_OPAQUE      = "opaque"
BG_TRANSLUCENT = "translucent"
BG_TRANSPARENT = "transparent"

_BAR_W,  _BAR_H  = 210, 46
_CORE_W, _CORE_H = 168, 184


class CompactHudWidget(QWidget):
    """
    Widget HUD compatto fluttuante, trascinabile e sempre in primo piano per Octavia.
    Supporta due modalità visive:
      - 'bar': Un'elegante barra vocale orizzontale con pulsante del microfono e forma d'onda vocale in tempo reale.
      - 'core': Una sfera compatta fluttuante del nucleo reattore cinetico 3D con stato e forma d'onda.
    Supporta 3 stili di sfondo:
      - 'opaque': Sfondo solido a scheda in ossidiana profonda
      - 'translucent': Pannello semi-trasparente in cyber-glass satinato (~35-45% di opacità)
      - 'transparent': Nucleo olografico fluttuante al 100% trasparente
    """
    request_expand      = pyqtSignal()
    request_mute_toggle = pyqtSignal()
    request_tray_hide   = pyqtSignal()
    request_interrupt   = pyqtSignal()
    mode_changed        = pyqtSignal(str)
    bg_style_changed    = pyqtSignal(str)

    def __init__(self, assistant_name: str = "Octavia", parent: QWidget | None = None):
        super().__init__(parent)
        self._assistant_name = assistant_name
        self.mode = MODE_CORE

        # Flag della finestra: Senza cornice + Sempre in primo piano + Tool (non intasa la barra delle applicazioni se la tray esiste)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

        self.muted    = False
        self.speaking = False
        self.state    = "LISTENING"

        # Reattività audio in tempo reale e fase di animazione
        self._live_amp    = 0.0
        self._amp_disp    = 0.0
        self._core_phase  = 0.0
        self._step_t      = time.time()
        self._tick        = 0
        self._blink       = True
        self._blink_tick  = 0
        self._drag_pos    = None
        self._always_on_top = True

        # Legge la modalità compatta salvata e lo stile dello sfondo tramite il config_manager centralizzato
        from memory.config_manager import (
            get_compact_hud_mode,
            get_bg_style,
            save_compact_hud_mode,
            save_bg_style,
        )
        saved_mode = get_compact_hud_mode()
        self.mode = saved_mode if saved_mode in (MODE_BAR, MODE_CORE) else MODE_CORE

        saved_bg = get_bg_style()
        self.bg_style = saved_bg if saved_bg in (BG_OPAQUE, BG_TRANSLUCENT, BG_TRANSPARENT) else BG_TRANSLUCENT

        self._build_buttons()
        self._apply_geometry_for_mode()

        # Scorciatoie da tastiera quando il widget ha il focus
        sc_f2 = QShortcut(QKeySequence("F2"), self)
        sc_f2.activated.connect(self._on_f2_pressed)
        sc_f3 = QShortcut(QKeySequence("F3"), self)
        sc_f3.activated.connect(self.cycle_bg_style)
        sc_ctrl_b = QShortcut(QKeySequence("Ctrl+B"), self)
        sc_ctrl_b.activated.connect(self.cycle_bg_style)
        sc_f4 = QShortcut(QKeySequence("F4"), self)
        sc_f4.activated.connect(self.request_mute_toggle.emit)
        sc_ctrl_m = QShortcut(QKeySequence("Ctrl+M"), self)
        sc_ctrl_m.activated.connect(self.request_mute_toggle.emit)
        sc_esc = QShortcut(QKeySequence("Escape"), self)
        sc_esc.activated.connect(self._on_escape_pressed)

        # Timer di animazione a 60 FPS
        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._step)
        self._tmr.start(16)

    def _build_buttons(self):
        """Costruisce i pulsanti interattivi sovrapposti allo sfondo personalizzato disegnato."""
        def _btn(text: str, tip: str, w: int = 22, h: int = 22) -> QPushButton:
            b = QPushButton(text, self)
            b.setFixedSize(w, h)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(tip)
            b.setStyleSheet(f"""
                QPushButton {{
                    background: transparent;
                    color: {C.TEXT_DIM};
                    border: 1px solid {C.BORDER};
                    border-radius: 4px;
                    font-family: 'Courier New', monospace;
                    font-size: 11px;
                    padding: 0px;
                }}
                QPushButton:hover {{
                    background: {C.PRI_GHO};
                    color: {C.PRI};
                    border-color: {C.PRI_DIM};
                }}
            """)
            return b

        self._btn_mute = _btn("🎙", "Muta / Riattiva  [F4]")
        self._btn_mute.clicked.connect(self.request_mute_toggle.emit)

        self._btn_mode = _btn("⬡", "Passa a Mini Nucleo / Barra Vocale")
        self._btn_mode.clicked.connect(self.toggle_mode)

        self._btn_bg = _btn("◽", "Stile Sfondo: Traslucido  [Clicca per alternare / F3]")
        self._btn_bg.clicked.connect(self.cycle_bg_style)

        self._btn_expand = _btn("⤢", "Ripristina finestra completa  [F2 / Doppio Click]")
        self._btn_expand.clicked.connect(self.request_expand.emit)

        self._btn_hide = _btn("✕", "Riduci nella barra delle applicazioni (Tray)")
        self._btn_hide.clicked.connect(self.request_tray_hide.emit)

        self._update_bg_btn_icon()
        self._update_btn_positions()

    def _apply_geometry_for_mode(self):
        """Adatta le dimensioni del widget in base alla modalità attiva."""
        if self.mode == MODE_BAR:
            self.setFixedSize(_BAR_W, _BAR_H)
            self._btn_mode.setText("⬡")
            self._btn_mode.setToolTip("Passa a vista Mini Nucleo 3D")
        else:
            self.setFixedSize(_CORE_W, _CORE_H)
            self._btn_mode.setText("━")
            self._btn_mode.setToolTip("Passa a vista Barra Vocale orizzontale")
        self._update_btn_positions()
        self.update()

    def _update_btn_positions(self):
        """Posiziona i pulsanti di azione in base alla modalità corrente."""
        if not hasattr(self, "_btn_mute"):
            return

        if self.mode == MODE_BAR:
            # Solo il tasto del microfono visibile a sinistra nella striscia
            btn_sz = 24
            self._btn_mute.setFixedSize(btn_sz, btn_sz)
            self._btn_mute.move(12, (_BAR_H - btn_sz) // 2)
            self._btn_mute.show()
            for b in (self._btn_mode, self._btn_bg, self._btn_expand, self._btn_hide):
                b.hide()
        else:
            # Modalità Mini Nucleo: controlli nell'intestazione in alto a destra + pulsante muto in basso
            self._btn_hide.setFixedSize(18, 18)
            self._btn_hide.move(_CORE_W - 22, 7)
            self._btn_expand.setFixedSize(18, 18)
            self._btn_expand.move(_CORE_W - 42, 7)
            self._btn_bg.setFixedSize(18, 18)
            self._btn_bg.move(_CORE_W - 62, 7)
            self._btn_mode.setFixedSize(18, 18)
            self._btn_mode.move(_CORE_W - 82, 7)

            # Pulsante muto centrato in basso
            self._btn_mute.setFixedSize(22, 22)
            self._btn_mute.move((_CORE_W - 22) // 2, _CORE_H - 26)
            for b in (self._btn_mute, self._btn_mode, self._btn_bg, self._btn_expand, self._btn_hide):
                b.show()

    def _update_bg_btn_icon(self):
        if not hasattr(self, "_btn_bg"):
            return
        if self.bg_style == BG_OPAQUE:
            self._btn_bg.setText("⬛")
            self._btn_bg.setToolTip("Sfondo: Opaco  [Clicca per Traslucido / F3]")
        elif self.bg_style == BG_TRANSLUCENT:
            self._btn_bg.setText("◽")
            self._btn_bg.setToolTip("Sfondo: Traslucido  [Clicca per Trasparente / F3]")
        else:
            self._btn_bg.setText("◌")
            self._btn_bg.setToolTip("Sfondo: Trasparente  [Clicca per Opaco / F3]")

    def cycle_bg_style(self):
        """Alterna ciclicamente tra Opaco -> Traslucido -> Trasparente -> Opaco."""
        if self.bg_style == BG_OPAQUE:
            nxt = BG_TRANSLUCENT
        elif self.bg_style == BG_TRANSLUCENT:
            nxt = BG_TRANSPARENT
        else:
            nxt = BG_OPAQUE
        self.set_bg_style(nxt)

    def set_bg_style(self, style: str):
        if style not in (BG_OPAQUE, BG_TRANSLUCENT, BG_TRANSPARENT):
            style = BG_TRANSLUCENT
        if getattr(self, "bg_style", None) != style:
            self.bg_style = style
            self._update_bg_btn_icon()
            self._save_bg_style(style)
            self.update()
            self.bg_style_changed.emit(style)

    def _save_bg_style(self, style: str):
        from memory.config_manager import save_bg_style
        threading.Thread(target=lambda: save_bg_style(style), daemon=True).start()

    def set_mode(self, mode: str):
        """Imposta la modalità dell'HUD compatto ('bar' o 'core')."""
        if mode not in (MODE_BAR, MODE_CORE):
            return
        if getattr(self, "mode", None) != mode:
            self.mode = mode
            self._apply_geometry_for_mode()
            self._save_compact_mode(self.mode)
            self.mode_changed.emit(self.mode)

    def toggle_mode(self):
        """Alterna tra le modalità Barra Vocale e Mini Nucleo."""
        self.set_mode(MODE_CORE if self.mode == MODE_BAR else MODE_BAR)

    def _on_f2_pressed(self):
        """
        Comportamento ciclico del tasto F2 nell'HUD compatto:
        Se in Barra Vocale (MODE_BAR) -> passa a Mini Nucleo (MODE_CORE).
        Se in Mini Nucleo (MODE_CORE) -> ripristina la finestra completa della dashboard.
        """
        if self.mode == MODE_BAR:
            self.set_mode(MODE_CORE)
        else:
            self.request_expand.emit()

    def _save_compact_mode(self, mode: str):
        """Persiste la modalità compatta selezionata nella configurazione."""
        from memory.config_manager import save_compact_hud_mode
        threading.Thread(target=lambda: save_compact_hud_mode(mode), daemon=True).start()

    def _on_escape_pressed(self):
        """Tasto Escape: se l'assistente sta parlando -> interrompe, altrimenti ripristina la finestra completa."""
        if getattr(self, "speaking", False):
            self.request_interrupt.emit()
        else:
            self.request_expand.emit()

    def show_at_default_pos(self):
        """Visualizza il widget compatto vicino all'angolo in basso a destra se non ancora posizionato."""
        if not self.isVisible():
            screen = QApplication.primaryScreen().availableGeometry()
            margin = 32
            x = screen.right() - self.width() - margin
            y = screen.bottom() - self.height() - margin - 40  # Sopra la barra delle applicazioni
            self.move(max(margin, x), max(margin, y))
            self.show()
            self.raise_()
            self.activateWindow()

    # ── Sincronizzazione Stato e Audio ───────────────────────────────────────

    def set_audio_level(self, level: float) -> None:
        """Invia il livello audio PCM 0.0-1.0 in tempo reale dal microfono o dal parlato dell'assistente."""
        try:
            lv = float(level)
        except (TypeError, ValueError):
            return
        lv = max(0.0, min(1.0, lv))
        if lv > self._live_amp:
            self._live_amp = lv

    def set_state(self, state: str) -> None:
        """Aggiorna lo stato di esecuzione dell'assistente (LISTENING, SPEAKING, THINKING, ecc.)."""
        self.state = state
        self.speaking = (state == "SPEAKING")
        self.update()

    def set_muted(self, muted: bool) -> None:
        """Aggiorna lo stato di silenziamento e aggiorna lo stile del pulsante."""
        self.muted = bool(muted)
        if self.muted:
            self._btn_mute.setText("🔇")
            self._btn_mute.setToolTip("Octavia è MUTATA — Clicca per riattivare  [F4]")
            self._btn_mute.setStyleSheet(f"""
                QPushButton {{
                    background: #280010;
                    color: {C.MUTED_C};
                    border: 1px solid {C.MUTED_C};
                    border-radius: 4px;
                    font-size: 11px;
                }}
                QPushButton:hover {{
                    background: #400018;
                    border-color: #ff6688;
                }}
            """)
        else:
            self._btn_mute.setText("🎙")
            self._btn_mute.setToolTip("Octavia è ATTIVA — Clicca per mutare  [F4]")
            self._btn_mute.setStyleSheet(f"""
                QPushButton {{
                    background: #00180c;
                    color: {C.GREEN};
                    border: 1px solid {C.GREEN};
                    border-radius: 4px;
                    font-size: 11px;
                }}
                QPushButton:hover {{
                    background: #002e18;
                    border-color: #00ff88;
                }}
            """)
        self.update()

    # ── Passo di Animazione ──────────────────────────────────────────────────

    def _step(self):
        if not self.isVisible():
            return
        self._tick += 1
        now = time.time()
        dt = min(0.1, max(0.0, now - self._step_t))
        self._step_t = now
        self._core_phase += dt

        # Decadimento fluido dell'ampiezza audio
        self._live_amp *= 0.86
        self._amp_disp += (self._live_amp - self._amp_disp) * 0.45

        # Ticker del cursore lampeggiante
        self._blink_tick = (self._blink_tick + 1) % 40
        if self._blink_tick == 0:
            self._blink = not self._blink

        self.update()

    # ── Colori e Funzioni di Supporto al Rendering ───────────────────────────

    def _core_colours(self):
        if self.muted:
            return qcol(C.MUTED_C), qcol(C.MUTED_C)
        if self.speaking:
            return qcol(C.PRI), qcol(C.ACC)
        if self.state in ("THINKING", "PROCESSING"):
            return qcol(C.PRI), qcol(C.ACC2)
        if self.state == "LISTENING":
            return qcol(C.PRI), qcol(C.GREEN)
        return qcol(C.PRI), qcol(C.PRI_DIM)

    def _status_text(self) -> str:
        if self.muted:
            return "SILENZIATA"
        if self.speaking:
            return "IN PARLATO"
        if self.state == "THINKING":
            return "ELABORAZIONE"
        if self.state == "PROCESSING":
            return "IN CORSO"
        if self.state == "LISTENING":
            return "IN ASCOLTO"
        return "IN STANDBY"

    # ── Evento di Rendering (paintEvent) ─────────────────────────────────────

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        W = float(self.width())
        H = float(self.height())

        from ui_components.hud_frames import chamfered_path, paint_chamfered_frame

        rect = QRectF(0.75, 0.75, max(1.0, W - 1.5), max(1.0, H - 1.5))
        path = chamfered_path(rect, 10.0)

        main_c, acc_c = self._core_colours()
        amp = self._amp_disp
        live = (self.speaking or amp > 0.04) and not self.muted

        if self.bg_style == BG_OPAQUE:
            paint_chamfered_frame(
                p, rect, chamfer=10.0, active=live, bg_alpha=240, border_alpha=92,
                tick_color=qcol(C.MUTED_C) if self.muted else None,
            )

        elif self.bg_style == BG_TRANSLUCENT:
            paint_chamfered_frame(
                p, rect, chamfer=10.0, active=live, bg_alpha=125, border_alpha=82,
                tick_color=qcol(C.MUTED_C) if self.muted else None,
            )

        else:
            # 100% Trasparente: puro nucleo olografico fluttuante sul desktop!
            # Riempimento invisibile per l'hit test (alpha=1) affinché trascinamento finestra e clic funzionino ovunque
            p.fillPath(path, QBrush(QColor(0, 0, 0, 1)))

            if live:
                border_col = QColor(255, 140, 0, 95)
                p.setPen(QPen(border_col, 1.0, Qt.PenStyle.DotLine))
                p.drawPath(path)

        if self.mode == MODE_BAR:
            self._paint_bar_content(p, W, H)
        else:
            self._paint_core_content(p, W, H)

        p.end()

    # ── Rendering del Contenuto della Barra ──────────────────────────────────

    def _paint_bar_content(self, p: QPainter, W: float, H: float):
        main_c, acc_c = self._core_colours()
        amp = self._amp_disp

        # Visualizzatore Forma d'Onda Audio (visualizzato esclusivamente a fianco del pulsante microfono)
        wave_x0 = 46.0
        N = 25
        bw = 4.0
        gap = 2.0
        mid_i = (N - 1) / 2.0
        wy_center = H / 2.0

        for i in range(N):
            if self.muted:
                hgt = 2.0
                cl = qcol(C.MUTED_C, 180)
            else:
                env = (1.0 - abs(i - mid_i) / mid_i) ** 0.65
                shimmer = 0.55 + 0.45 * math.sin(self._tick * 0.20 + i * 0.75)
                idle = 2.5 + 2.0 * math.sin(self._tick * 0.10 + i * 0.60)
                hgt = max(2.0, min(18.0, idle + amp * 20.0 * env * shimmer))
                if amp > 0.05 or self.speaking:
                    cl = acc_c if hgt > 9.0 else qcol(C.PRI)
                else:
                    cl = qcol(C.BORDER_B, 180)
            bx = wave_x0 + i * (bw + gap)
            p.fillRect(QRectF(bx, wy_center - hgt / 2.0, bw, hgt), cl)

    # ── Rendering del Contenuto del Nucleo ───────────────────────────────────

    def _paint_core_content(self, p: QPainter, W: float, H: float):
        main_c, acc_c = self._core_colours()
        amp = self._amp_disp
        t = self._core_phase

        # Titolo di intestazione
        p.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        p.setPen(QPen(qcol(C.PRI), 1))
        p.drawText(QRectF(10, 8, 70, 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._assistant_name.upper())

        # 1. Quantum Core Olografico Centrale 3D
        cx = W / 2.0
        cy = 76.0
        render_quantum_core(
            p, cx, cy,
            r_base=36.0,
            t=t,
            amp=amp,
            c_pri=main_c,
            c_acc=acc_c,
            state="MUTED" if self.muted else ("SPEAKING" if self.speaking else self.state),
            show_label=False
        )

        # 2. Etichetta di Stato
        status_str = self._status_text()
        p.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        status_color = acc_c if (self.speaking or self.state == "LISTENING") else qcol(C.TEXT_DIM)
        p.setPen(QPen(status_color, 1))
        dot = "● " if self._blink else "○ "
        p.drawText(QRectF(0, 122, W, 16), Qt.AlignmentFlag.AlignCenter, f"{dot}{status_str}")

        # 3. Forma d'onda sottostante
        wy = 142.0
        N = 18
        bw = 3.5
        gap = 1.5
        total_w = N * bw + (N - 1) * gap
        wx0 = (W - total_w) / 2.0
        mid_i = (N - 1) / 2.0

        for i in range(N):
            if self.muted:
                hgt = 2.0
                cl = qcol(C.MUTED_C, 180)
            else:
                env = (1.0 - abs(i - mid_i) / mid_i) ** 0.65
                shimmer = 0.55 + 0.45 * math.sin(self._tick * 0.20 + i * 0.75)
                idle = 2.0 + 1.5 * math.sin(self._tick * 0.10 + i * 0.60)
                hgt = max(2.0, min(14.0, idle + amp * 16.0 * env * shimmer))
                if amp > 0.05 or self.speaking:
                    cl = acc_c if hgt > 7.0 else qcol(C.PRI)
                else:
                    cl = qcol(C.BORDER_B, 180)
            bx = wx0 + i * (bw + gap)
            p.fillRect(QRectF(bx, wy + 6.0 - hgt, bw, hgt), cl)


    # ── Interazione Mouse e Finestra Trascinabile ─────────────────────────────

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_press_global = event.globalPosition().toPoint()
            self._drag_pos = self._drag_press_global - self.frameGeometry().topLeft()
            event.accept()
        elif event.button() == Qt.MouseButton.RightButton:
            self._show_context_menu(event.globalPosition().toPoint())
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() == Qt.MouseButton.LeftButton and self._drag_pos is not None:
            cur_global = event.globalPosition().toPoint()
            press_pt = getattr(self, "_drag_press_global", None)
            if press_pt is not None and (cur_global - press_pt).manhattanLength() >= QApplication.startDragDistance():
                wh = self.windowHandle()
                if wh is not None and wh.startSystemMove():
                    self._drag_pos = None
                    self._drag_press_global = None
                    event.accept()
                    return
            self.move(cur_global - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_pos = None
        self._drag_press_global = None
        event.accept()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.request_expand.emit()
            event.accept()

    def _show_context_menu(self, pos: QPoint):
        """Menu contestuale (tasto destro) per i controlli compatti."""
        menu = QMenu(self)
        menu.setStyleSheet(f"""
            QMenu {{
                background-color: {C.PANEL};
                color: {C.TEXT};
                border: 1px solid {C.BORDER};
                font-family: 'Courier New', monospace;
                font-size: 11px;
                padding: 4px;
            }}
            QMenu::item {{
                padding: 6px 16px;
                background-color: transparent;
            }}
            QMenu::item:selected {{
                background-color: {C.PRI_GHO};
                color: {C.PRI};
            }}
            QMenu::separator {{
                height: 1px;
                background-color: {C.BORDER};
                margin: 4px 0;
            }}
        """)

        act_expand = QAction("⤢  Ripristina Finestra Completa  [F2]", self)
        act_expand.triggered.connect(self.request_expand.emit)
        menu.addAction(act_expand)

        mode_name = "Mini Nucleo 3D" if self.mode == MODE_BAR else "Barra Vocale"
        act_mode = QAction(f"⇄  Passa a: {mode_name}", self)
        act_mode.triggered.connect(self.toggle_mode)
        menu.addAction(act_mode)

        act_mute = QAction("🔇  Muta Octavia" if not self.muted else "🎙  Riattiva Octavia", self)
        act_mute.triggered.connect(self.request_mute_toggle.emit)
        menu.addAction(act_mute)

        menu.addSeparator()

        # Sfondo: Opaco / Traslucido / Trasparente
        bg_menu = menu.addMenu("🖼  Stile Sfondo  [F3]")
        act_op = QAction("⬛  Opaco (Solido)", self)
        act_op.setCheckable(True)
        act_op.setChecked(self.bg_style == BG_OPAQUE)
        act_op.triggered.connect(lambda: self.set_bg_style(BG_OPAQUE))
        bg_menu.addAction(act_op)

        act_tr_l = QAction("◽  Traslucido (Vetro Cyber)", self)
        act_tr_l.setCheckable(True)
        act_tr_l.setChecked(self.bg_style == BG_TRANSLUCENT)
        act_tr_l.triggered.connect(lambda: self.set_bg_style(BG_TRANSLUCENT))
        bg_menu.addAction(act_tr_l)

        act_tr_p = QAction("◌  Trasparente (Olografico)", self)
        act_tr_p.setCheckable(True)
        act_tr_p.setChecked(self.bg_style == BG_TRANSPARENT)
        act_tr_p.triggered.connect(lambda: self.set_bg_style(BG_TRANSPARENT))
        bg_menu.addAction(act_tr_p)

        menu.addSeparator()

        act_ontop = QAction("📌  Sempre in Primo Piano", self)
        act_ontop.setCheckable(True)
        act_ontop.setChecked(self._always_on_top)
        act_ontop.triggered.connect(self._toggle_always_on_top)
        menu.addAction(act_ontop)

        act_hide = QAction("✕  Riduci nella Tray", self)
        act_hide.triggered.connect(self.request_tray_hide.emit)
        menu.addAction(act_hide)

        menu.exec(pos)

    def _toggle_always_on_top(self):
        self._always_on_top = not self._always_on_top
        pos = self.pos()
        if self._always_on_top:
            self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
        else:
            self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowStaysOnTopHint)
        self.show()
        self.move(pos)

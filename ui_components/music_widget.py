"""
ui_components/music_widget.py - Mini-Modulo HUD Cyberpunk per YouTube Music Engine di Octavia AI.

Caratteristiche:
- Modulo compatto, frameless e trasparente (Qt.WindowType.Tool | FramelessWindowHint | WindowStaysOnTopHint).
- Overlay indipendente che non interferisce con il layout principale, setMask() o altri moduli (es. S.T.R.A.T.O.S.).
- Disegno tramite QPainter di un contorno poligonale cyberpunk con tagli diagonali in alto a sinistra e in basso a destra.
- In alto a sinistra: Pulsante Play / Pausa reattivo.
- In alto a destra: Equalizzatore / waveform dinamica a barre verticali animate a 40-60 FPS.
- In basso a tutta larghezza: Marquee loop orizzontale fluido con pausa iniziale per il titolo del brano.
- Drag & drop libero su tutto lo schermo con salvataggio persistente delle coordinate (x, y) su config_manager.
"""
from __future__ import annotations

import math
from typing import Any, Optional

try:
    from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal as Signal
    from PyQt6.QtGui import (
        QBrush,
        QColor,
        QFont,
        QFontMetrics,
        QGuiApplication,
        QLinearGradient,
        QPainter,
        QPainterPath,
        QPen,
    )
    from PyQt6.QtWidgets import (
        QApplication,
        QFrame,
        QHBoxLayout,
        QLabel,
        QPushButton,
        QSizePolicy,
        QSlider,
        QVBoxLayout,
        QWidget,
    )
except ImportError:
    from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
    from PySide6.QtGui import (
        QBrush,
        QColor,
        QFont,
        QFontMetrics,
        QGuiApplication,
        QLinearGradient,
        QPainter,
        QPainterPath,
        QPen,
    )
    from PySide6.QtWidgets import (
        QApplication,
        QFrame,
        QHBoxLayout,
        QLabel,
        QPushButton,
        QSizePolicy,
        QSlider,
        QVBoxLayout,
        QWidget,
    )

from ui_components.theme import C, qcol


class MarqueeTitleLabel(QWidget):
    """
    Etichetta di testo con scorrimento orizzontale continuo (marquee loop).
    Se il testo eccede lo spazio disponibile, si avvia uno scorrimento fluido
    a 30 FPS con una pausa iniziale di ~1.5 secondi e ripetizione ciclica continua.
    """

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFixedHeight(22)
        self.setMinimumWidth(200)
        self.resize(260, 22)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self._title = "Nessun brano in riproduzione"
        self._artist = ""
        self._full_text = self._title

        self._font = QFont("Courier New", 9, QFont.Weight.Bold)
        self._scroll_offset = 0.0
        self._pause_ticks = 45  # ~1.5 secondi a 30 FPS
        self._needs_scroll = False

        self._timer = QTimer(self)
        self._timer.setInterval(33)  # ~30 FPS
        self._timer.timeout.connect(self._on_tick)
        self._timer.start()

    def set_track(self, title: str, artist: str = ""):
        self._title = (title or "").strip() or "Nessun brano in riproduzione"
        self._artist = (artist or "").strip()
        if self._artist and self._artist != "Artista sconosciuto" and self._title != "Nessun brano in riproduzione":
            self._full_text = f"{self._title} · {self._artist}"
        else:
            self._full_text = self._title

        self._scroll_offset = 0.0
        self._pause_ticks = 45
        self._recalc_scroll()
        self.update()

    def text(self) -> str:
        """Restituisce il titolo del brano per retrocompatibilità con i test."""
        return self._title

    def full_text(self) -> str:
        return self._full_text

    def setText(self, text: str):
        self.set_track(text, "")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._recalc_scroll()

    def _recalc_scroll(self):
        fm = QFontMetrics(self._font)
        text_w = fm.horizontalAdvance(self._full_text)
        w = self.width()
        p = self.parentWidget()
        avail_w = w if w > 50 else (p.width() - 28 if p and p.width() > 50 else 260)
        self._needs_scroll = text_w > avail_w
        if not self._needs_scroll:
            self._scroll_offset = 0.0

    def _on_tick(self):
        if not self._needs_scroll:
            return

        fm = QFontMetrics(self._font)
        text_w = fm.horizontalAdvance(self._full_text)
        gap = 48.0
        total_span = text_w + gap

        if self._pause_ticks > 0:
            self._pause_ticks -= 1
        else:
            self._scroll_offset += 1.0
            if self._scroll_offset >= total_span:
                self._scroll_offset = 0.0
                self._pause_ticks = 45

            self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setFont(self._font)
        p.setPen(qcol(C.TEXT))

        rect = self.rect()
        fm = QFontMetrics(self._font)
        y = int((rect.height() + fm.ascent() - fm.descent()) / 2)

        if not self._needs_scroll:
            # Testo statico allineato a sinistra con leggera indentatura
            p.drawText(4, y, self._full_text)
            return

        # Scorrimento circolare con ritaglio sui bordi del widget
        p.setClipRect(rect)
        text_w = fm.horizontalAdvance(self._full_text)
        gap = 48.0
        x1 = int(4 - self._scroll_offset)
        x2 = int(x1 + text_w + gap)

        p.drawText(x1, y, self._full_text)
        p.drawText(x2, y, self._full_text)


class HUDWaveformWidget(QWidget):
    """
    Forma d'onda audio cyberpunk identica a quella dell'HUD principale sotto 'In ascolto'.
    Sincronizzata in tempo reale a 30-60 Hz con l'energia RMS / beat della musica:
    - 25 barre verticali centrate con inviluppo parabolico (env) concentrato al centro.
    - Shimmer sinusoidale d'onda armonica.
    - Sincronizzazione in tempo reale con l'ampiezza dell'audio (attack rapido sul beat, decay morbido).
    - Palette HUD: colore base C.PRI (ciano neon), sfumatura C.PRI_DIM e picchi vibranti in C.ACC (arancio acceso).
    - In pausa / stop: appiattimento graduale a riposo coerente con la visualizzazione dell'HUD principale.
    """

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFixedHeight(26)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self._is_playing = False
        self._live_amp = 0.0
        self._amp_disp = 0.0
        self._tick = 0

        self._timer = QTimer(self)
        self._timer.setInterval(25)  # 40 FPS (sospeso automaticamente su hideEvent)
        self._timer.timeout.connect(self._on_tick)
        self._timer.start()

        # Connessione automatica al segnale di ampiezza del player musicale se disponibile
        try:
            from music_engine.player import player_instance
            if hasattr(player_instance, "amplitude_updated") and hasattr(player_instance.amplitude_updated, "connect"):
                player_instance.amplitude_updated.connect(self.set_audio_level)
        except Exception:
            pass

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        if self._timer.isActive():
            self._timer.stop()

    def set_playing(self, playing: bool):
        self._is_playing = bool(playing)
        if self._is_playing:
            if self.isVisible() and not self._timer.isActive():
                self._timer.start()
        else:
            self._live_amp = 0.0
        if self.isVisible():
            self.update()

    def set_audio_level(self, level: float) -> None:
        """Aggiorna il livello istantaneo audio ricevuto dal motore di riproduzione (repaint cadenzato dal timer)."""
        try:
            lv = max(0.0, min(1.0, float(level)))
        except (TypeError, ValueError):
            lv = 0.0

        if lv > self._live_amp:
            self._live_amp = lv  # Fast attack sul beat
        else:
            self._live_amp = max(lv, self._live_amp * 0.85)  # Smooth release

    def _on_tick(self):
        prev_disp = self._amp_disp
        self._tick += 1
        # Smoothing esponenziale coerente con canvas.py e compact_hud.py
        self._amp_disp += (self._live_amp - self._amp_disp) * 0.45
        self._live_amp *= 0.88
        if self._amp_disp < 0.002:
            self._amp_disp = 0.0
        # Evita repaint Qt a vuoto quando il widget è nascosto o fermo a 0
        if self.isVisible() and (self._is_playing or self._amp_disp > 0.0 or prev_disp > 0.0):
            self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        W = float(self.width())
        H = float(self.height())
        if W <= 10 or H <= 4:
            return

        N = 25
        bw = 4.0
        gap = max(2.0, (W - (N * bw)) / max(1, N - 1))
        mid_i = (N - 1) / 2.0
        wy_center = H / 2.0
        amp = self._amp_disp

        for i in range(N):
            env = (1.0 - abs(i - mid_i) / mid_i) ** 0.68
            shimmer = 0.55 + 0.45 * math.sin(self._tick * 0.20 + i * 0.75)

            if self._is_playing:
                idle = 2.5 + 2.0 * math.sin(self._tick * 0.10 + i * 0.60)
                hgt = max(2.5, min(H - 4.0, idle + amp * (H - 5.0) * env * shimmer))
                if amp > 0.05:
                    cl = qcol(C.ACC) if hgt > (H * 0.55) else qcol(C.PRI)
                else:
                    cl = qcol(C.PRI_DIM)
            else:
                # Appiattimento a riposo su una sottile linea tenue
                idle = 2.0 + (0.5 * math.sin(self._tick * 0.05 + i * 0.4) if amp > 0.01 else 0.0)
                hgt = max(2.0, min(H - 4.0, idle + amp * (H - 5.0) * env))
                cl = qcol(C.BORDER_B, 180)

            bx = i * (bw + gap)
            p.fillRect(QRectF(bx, wy_center - hgt / 2.0, bw, hgt), cl)


# Alias per retrocompatibilità completa
MusicEqualizerBar = HUDWaveformWidget


class MusicHUDWidget(QWidget):
    """
    Mini-modulo HUD Cyberpunk per il controllo musicale di Octavia AI.
    - Frameless, semitrasparente e flottante con stile top-level (Qt.WindowType.Tool).
    - Nessun conflitto con setMask(), layout centrale o altre finestre come S.T.R.A.T.O.S.
    - Contorno poligonale futuristico con tagli diagonali su top-left e bottom-right.
    - Drag & drop mouse fluido su qualsiasi area dello schermo.
    - Persistenza automatica della posizione (x, y).
    """

    request_pause = Signal()
    request_resume = Signal()
    request_stop = Signal()
    request_volume = Signal(int)
    request_close = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(
            parent,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setObjectName("MusicHUDWidget")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self.setFixedSize(290, 78)

        self._is_playing = False
        self._duration_sec = 0.0
        self._position_sec = 0.0

        # Drag state
        self._dragging = False
        self._drag_start = QPoint()

        self._init_ui()
        self._restore_position()

    def _init_ui(self):
        # Layout principale a 2 righe: Top (Play/Pausa + Equalizzatore + Close) e Bottom (Marquee Title)
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(14, 10, 14, 10)
        root_layout.setSpacing(6)

        # ── Riga 1 Superiore: Pulsante Play/Pausa + Equalizzatore + Tasto Chiudi ──
        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(10)

        # Pulsante Play/Pausa compatto smussato a 45° dual-accent
        from ui_components.hud_frames import ChamferedButton
        self.btn_play_pause = ChamferedButton("▶", self, chamfer=4.0, accent="amber")
        self.btn_play_pause.setFixedSize(26, 26)
        self.btn_play_pause.setFont(QFont("Courier New", 10, QFont.Weight.Bold))
        self.btn_play_pause.clicked.connect(self._on_play_pause_clicked)
        top_row.addWidget(self.btn_play_pause, alignment=Qt.AlignmentFlag.AlignVCenter)

        # Equalizzatore / Waveform HUD a barre animate
        self.equalizer = MusicEqualizerBar(self)
        self.waveform = self.equalizer
        top_row.addWidget(self.equalizer, stretch=1, alignment=Qt.AlignmentFlag.AlignVCenter)

        # Tasto chiusura compatto ✕
        btn_close = QPushButton("✕")
        btn_close.setFixedSize(18, 18)
        btn_close.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.setStyleSheet(f"""
            QPushButton {{
                background: transparent;
                color: {C.TEXT_DIM};
                border: none;
            }}
            QPushButton:hover {{
                color: {C.MUTED_C};
            }}
        """)
        btn_close.clicked.connect(self.request_close.emit)
        top_row.addWidget(btn_close, alignment=Qt.AlignmentFlag.AlignVCenter)

        root_layout.addLayout(top_row)

        # ── Riga 2 Inferiore: Titolo brano con Marquee Loop orizzontale ──
        self.lbl_title = MarqueeTitleLabel(self)
        root_layout.addWidget(self.lbl_title)

        # ── Elementi ausiliari mantenuti per retrocompatibilità completa con API e test ──
        self.lbl_state_badge = QLabel("IDLE", self)
        self.lbl_state_badge.setVisible(False)
        self.btn_stop = QPushButton("⏹", self)
        self.btn_stop.setVisible(False)
        self.btn_stop.clicked.connect(self._on_stop_clicked)
        self.lbl_artist = QLabel("", self)
        self.lbl_artist.setVisible(False)
        self.lbl_dur = QLabel("0:00", self)
        self.lbl_dur.setVisible(False)
        self.lbl_pos = QLabel("0:00", self)
        self.lbl_pos.setVisible(False)
        self.timeline_slider = QSlider(Qt.Orientation.Horizontal, self)
        self.timeline_slider.setVisible(False)

    def paintEvent(self, event):
        """Disegna la cornice HUD ufficiale O.C.T.A.V.I.A. smussata a 45° con accenti ambra."""
        from ui_components.hud_frames import paint_chamfered_frame
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.75, 0.75, max(1.0, self.width() - 1.5), max(1.0, self.height() - 1.5))
        paint_chamfered_frame(
            p, rect, chamfer=10.0, active=self._is_playing, bg_alpha=232, border_alpha=88
        )
        p.end()

    # ── Gestione Movimento Libero (Drag & Drop) e Persistenza Coordinate ─────

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self._dragging = True
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._dragging and (event.buttons() & Qt.MouseButton.LeftButton):
            new_pos = event.globalPosition().toPoint() - self._drag_start
            self.move(new_pos)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._dragging:
            self._dragging = False
            self._save_position()
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def _save_position(self):
        try:
            from memory.config_manager import save_music_widget_pos
            save_music_widget_pos(self.x(), self.y())
        except Exception:
            pass

    def _restore_position(self):
        try:
            from memory.config_manager import get_music_widget_pos
            pos = get_music_widget_pos()
            if pos and len(pos) == 2:
                x, y = int(pos[0]), int(pos[1])
                for screen in QGuiApplication.screens():
                    if screen.geometry().intersects(QRect(x, y, self.width(), self.height())):
                        self.move(x, y)
                        return
        except Exception:
            pass

        # Posizione predefinita elegante: in alto a destra dello schermo principale
        try:
            primary = QGuiApplication.primaryScreen()
            if primary:
                avail = primary.availableGeometry()
                self.move(avail.right() - self.width() - 35, avail.top() + 60)
        except Exception:
            pass

    # ── Metodi di Controllo e Aggiornamento Stato ───────────────────────────

    def _on_play_pause_clicked(self):
        if self._is_playing:
            self.request_pause.emit()
        else:
            self.request_resume.emit()

    def update_track(self, track: Optional[dict[str, Any]]):
        """Aggiorna i metadati del brano corrente in modo thread-safe."""
        if not track:
            self.lbl_title.set_track("Nessun brano in riproduzione", "")
            self.lbl_artist.setText("")
            self.lbl_dur.setText("0:00")
            self.lbl_pos.setText("0:00")
            self._duration_sec = 0.0
            self._position_sec = 0.0
            self.set_playback_state("STOPPED")
            return

        title = track.get("title") or "Brano sconosciuto"
        artist = track.get("artist") or ""
        dur_str = track.get("duration_str") or "0:00"
        dur_sec = track.get("duration") or 0

        self.lbl_title.set_track(str(title), str(artist))
        self.lbl_artist.setText(str(artist))
        self.lbl_dur.setText(str(dur_str))
        self._duration_sec = float(dur_sec) if dur_sec else 0.0

        state = track.get("playback_state", "PLAYING")
        self.set_playback_state(state)

    def _on_stop_clicked(self):
        try:
            self.set_playback_state("STOPPED")
            self.request_stop.emit()
        except Exception:
            pass

    def set_playback_state(self, state: str):
        """Aggiorna lo stato visivo (PLAYING, PAUSED, STOPPED, DUCKED)."""
        st = (state or "").upper()
        if st == "PLAYING":
            self._is_playing = True
            self.btn_play_pause.setText("⏸")
            self.lbl_state_badge.setText("IN RIPRODUZIONE")
            self.equalizer.set_playing(True)
        elif st == "PAUSED":
            self._is_playing = False
            self.btn_play_pause.setText("▶")
            self.lbl_state_badge.setText("IN PAUSA")
            self.equalizer.set_playing(False)
        else:
            self._is_playing = False
            self.btn_play_pause.setText("▶")
            self.lbl_state_badge.setText("STOPPATO")
            self.equalizer.set_playing(False)

    def update_position(self, current_sec: float, total_sec: float = 0):
        """Aggiorna la posizione di riproduzione in modo numericamente sicuro."""
        try:
            cur = float(current_sec)
            if math.isnan(cur) or math.isinf(cur) or cur < 0:
                cur = 0.0
            self._position_sec = cur

            tot = float(total_sec or self._duration_sec or 1.0)
            if math.isnan(tot) or math.isinf(tot) or tot <= 0:
                tot = 1.0

            c_min = int(cur) // 60
            c_sec = int(cur) % 60
            self.lbl_pos.setText(f"{c_min}:{c_sec:02d}")
        except Exception:
            pass

    def set_audio_amplitude(self, amp: float) -> None:
        """Riceve l'ampiezza audio normalizzata (0.0 - 1.0) e aggiorna la waveform in tempo reale."""
        if hasattr(self, "waveform") and self.waveform:
            self.waveform.set_audio_level(amp)
        elif hasattr(self, "equalizer") and self.equalizer:
            self.equalizer.set_audio_level(amp)

    def reset_view(self):
        self.update_track(None)

"""
ui_components/octagon_gauge.py — Indicatore (gauge) ottagonale vettoriale personalizzato
in stile HUD cyberpunk/futuristico per O.C.T.A.V.I.A.

Caratteristiche principali:
- Geometria ottagonale regolare con sfondo completamente trasparente.
- Doppio bordo ottagonale esterno con bracket decorativi e tacche perimetrali/radiali.
- Interno scuro con sfumatura radiale/lineare calda verso il rosso-arancio sul bordo.
- Barra di progresso dinamica che segue esattamente il perimetro dell'ottagono
  a partire dal basso (ore 6) in senso orario, con gradiente giallo-arancio (#FFA500/#FF8C00)
  -> rosso acceso (#FF1E00) e glow vettoriale multi-livello.
- Supporta sia la variante standard ("GPU", "CPU", "Sistema") sia la variante ampia
  e configurabile per "Frequenza" (es. "GPU | CPU", valore in MHz e percentuale in basso).
"""
from __future__ import annotations

import math
import sys

# Compatibilità trasparente tra PyQt6 (binding attivo di MainWindow) e PySide6 (uso standalone)
if "PySide6.QtWidgets" in sys.modules:
    from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
    from PySide6.QtGui import (
        QBrush,
        QColor,
        QConicalGradient,
        QFont,
        QLinearGradient,
        QPainter,
        QPainterPath,
        QPen,
        QPolygonF,
        QRadialGradient,
    )
    from PySide6.QtWidgets import QSizePolicy, QWidget
elif "PyQt6.QtWidgets" in sys.modules or "PyQt6" in sys.modules:
    from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal as Signal
    from PyQt6.QtGui import (
        QBrush,
        QColor,
        QConicalGradient,
        QFont,
        QLinearGradient,
        QPainter,
        QPainterPath,
        QPen,
        QPolygonF,
        QRadialGradient,
    )
    from PyQt6.QtWidgets import QSizePolicy, QWidget
else:
    try:
        from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal as Signal
        from PyQt6.QtGui import (
            QBrush,
            QColor,
            QConicalGradient,
            QFont,
            QLinearGradient,
            QPainter,
            QPainterPath,
            QPen,
            QPolygonF,
            QRadialGradient,
        )
        from PyQt6.QtWidgets import QSizePolicy, QWidget
    except ImportError:
        from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
        from PySide6.QtGui import (
            QBrush,
            QColor,
            QConicalGradient,
            QFont,
            QLinearGradient,
            QPainter,
            QPainterPath,
            QPen,
            QPolygonF,
            QRadialGradient,
        )
        from PySide6.QtWidgets import QSizePolicy, QWidget


class OctagonGauge(QWidget):
    """
    Indicatore ottagonale vettoriale con barra di progresso perimetrale e glow caldo.

    Parametri principali:
        label: Etichetta nell'angolo inferiore destro (es. "GPU", "CPU", "Sistema", "Frequenza").
        unit: Unità di misura sotto il valore numerico (es. "°C", "%", "MHz").
        min_value: Valore minimo della scala per il calcolo del progresso perimetrale.
        max_value: Valore massimo della scala per il calcolo del progresso perimetrale.
        wide_mode: Se True abilita la variante ampia (es. gauge "Frequenza" con header
                   "GPU | CPU", valore in MHz e percentuale di carico in basso).
        header: Testo superiore opzionale in wide_mode (es. "GPU | CPU").
        active_source: Sorgente evidenziata nell'header multiplo ("GPU" o "CPU").
        clickable: Se True consente il click sul widget per alternare la sorgente in wide_mode.
    """

    source_toggled = Signal(str)

    _FONT_FAMILIES = ("Bahnschrift", "Segoe UI", "Orbitron", "Consolas", "Courier New")

    def __init__(
        self,
        label: str = "CPU",
        unit: str = "°C",
        min_value: float = 0.0,
        max_value: float = 100.0,
        *,
        wide_mode: bool = False,
        header: str = "",
        active_source: str = "CPU",
        clickable: bool = False,
        size: int | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._label = label
        self._unit = unit
        self._min_val = float(min_value)
        self._max_val = float(max_value)
        self._wide_mode = bool(wide_mode)
        self._header = header
        self._active_source = active_source.upper() if active_source else ""
        self._clickable = bool(clickable)

        self._value: float | None = None
        self._value_text: str = "--"
        self._secondary_text: str = ""
        self._target_progress: float = 0.0
        self._display_progress: float = 0.0

        # Sfondo completamente trasparente per integrazione nativa sull'HUD
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self.setStyleSheet("background: transparent; border: none;")
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

        if self._clickable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)

        default_dim = 122 if self._wide_mode else 88
        dim = int(size) if size is not None else default_dim
        self.setFixedSize(dim, dim)

        # Animazione leggera del progresso perimetrale (si ferma automaticamente a convergenza)
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(25)
        self._anim_timer.timeout.connect(self._step_animation)

    # ── API Pubblica ──────────────────────────────────────────────────────────

    @property
    def active_source(self) -> str:
        return self._active_source

    def set_active_source(self, source: str) -> None:
        src = (source or "").strip().upper()
        if src != self._active_source:
            self._active_source = src
            self.update()

    def set_range(self, min_value: float, max_value: float) -> None:
        self._min_val = float(min_value)
        self._max_val = float(max_value) if max_value > min_value else float(min_value) + 1.0

    def set_value(
        self,
        value: float | None,
        *,
        unit: str | None = None,
        text: str | None = None,
        secondary_text: str | None = None,
        progress: float | None = None,
        animate: bool = True,
    ) -> None:
        """
        Aggiorna il valore visualizzato e la barra perimetrale.
        - `value=None` mostra "--" e azzera la barra.
        - `progress` (0.0..1.0) consente un override esplicito dell'avanzamento perimetrale
          (utile es. per Frequenza in MHz pilotata dal carico percentuale).
        """
        if unit is not None:
            self._unit = unit
        if secondary_text is not None:
            self._secondary_text = secondary_text

        self._value = value
        if text is not None:
            new_text = text
        elif value is None:
            new_text = "--"
        else:
            new_text = f"{round(value):.0f}"

        if progress is not None:
            ratio = max(0.0, min(1.0, float(progress)))
        elif value is None:
            ratio = 0.0
        else:
            span = max(1e-6, self._max_val - self._min_val)
            ratio = max(0.0, min(1.0, (float(value) - self._min_val) / span))

        changed = (new_text != self._value_text) or (abs(ratio - self._target_progress) > 0.002)
        self._value_text = new_text
        self._target_progress = ratio

        if not animate or not self.isVisible():
            self._display_progress = ratio
            if self._anim_timer.isActive():
                self._anim_timer.stop()
            if changed:
                self.update()
            return

        if abs(self._display_progress - self._target_progress) > 0.003:
            if not self._anim_timer.isActive():
                self._anim_timer.start()
        else:
            self._display_progress = self._target_progress
            if self._anim_timer.isActive():
                self._anim_timer.stop()

        if changed:
            self.update()

    def sizeHint(self) -> QSize:
        dim = 122 if self._wide_mode else 88
        return QSize(dim, dim)

    # ── Eventi ────────────────────────────────────────────────────────────────

    def mousePressEvent(self, event) -> None:
        if self._clickable and event.button() == Qt.MouseButton.LeftButton:
            if "GPU" in self._header.upper() and "CPU" in self._header.upper():
                nxt = "GPU" if self._active_source == "CPU" else "CPU"
                self._active_source = nxt
                self.source_toggled.emit(nxt)
                self.update()
                event.accept()
                return
        super().mousePressEvent(event)

    def _step_animation(self) -> None:
        diff = self._target_progress - self._display_progress
        if abs(diff) <= 0.004:
            self._display_progress = self._target_progress
            self._anim_timer.stop()
        else:
            self._display_progress += diff * 0.28
        self.update()

    # ── Geometria Ottagonale ──────────────────────────────────────────────────

    @staticmethod
    def _octagon_vertices(cx: float, cy: float, radius: float) -> list[QPointF]:
        """
        Restituisce gli 8 vertici di un ottagono regolare con base e cima orizzontali.
        In coordinate schermo Qt (Y crescente verso il basso):
          v[1] = 67.5° (basso-destra), v[2] = 112.5° (basso-sinistra) -> base piatta in basso.
          L'ordine degli indici crescente procede in senso orario.
        """
        pts: list[QPointF] = []
        for i in range(8):
            angle = math.radians(22.5 + i * 45.0)
            pts.append(QPointF(cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
        return pts

    @staticmethod
    def _clockwise_perimeter_nodes(verts: list[QPointF]) -> list[QPointF]:
        """
        Costruisce la sequenza chiusa di punti che parte dal centro del lato inferiore (ore 6)
        e percorre l'intero perimetro dell'ottagono in senso orario.
        """
        bottom_mid = QPointF(
            (verts[1].x() + verts[2].x()) * 0.5,
            (verts[1].y() + verts[2].y()) * 0.5,
        )
        return [
            bottom_mid,
            verts[2],
            verts[3],
            verts[4],
            verts[5],
            verts[6],
            verts[7],
            verts[0],
            verts[1],
            bottom_mid,
        ]

    @classmethod
    def _build_perimeter_path(
        cls,
        verts: list[QPointF],
        progress: float,
    ) -> tuple[QPainterPath, QPointF]:
        """
        Costruisce un QPainterPath che segue esattamente i lati dell'ottagono
        partendo dal basso (ore 6) in senso orario fino alla frazione `progress` [0..1].
        Restituisce anche il punto finale (testa luminosa della barra).
        """
        nodes = cls._clockwise_perimeter_nodes(verts)
        path = QPainterPath(nodes[0])
        if progress <= 0.0:
            return path, nodes[0]

        seg_lengths: list[float] = []
        total_len = 0.0
        for i in range(len(nodes) - 1):
            dx = nodes[i + 1].x() - nodes[i].x()
            dy = nodes[i + 1].y() - nodes[i].y()
            length = math.hypot(dx, dy)
            seg_lengths.append(length)
            total_len += length

        target = min(1.0, max(0.0, progress)) * total_len
        acc = 0.0
        tip = nodes[0]

        for i, seg_len in enumerate(seg_lengths):
            p0 = nodes[i]
            p1 = nodes[i + 1]
            if acc + seg_len <= target + 1e-6:
                path.lineTo(p1)
                acc += seg_len
                tip = p1
                if abs(acc - target) <= 1e-6:
                    break
            else:
                remain = max(0.0, target - acc)
                t = remain / seg_len if seg_len > 1e-6 else 0.0
                tip = QPointF(
                    p0.x() + (p1.x() - p0.x()) * t,
                    p0.y() + (p1.y() - p0.y()) * t,
                )
                path.lineTo(tip)
                break

        return path, tip

    @staticmethod
    def _make_font(pixel_size: float, bold: bool = False) -> QFont:
        f = QFont("Bahnschrift")
        f.setStyleHint(QFont.StyleHint.SansSerif)
        f.setPixelSize(max(7, int(round(pixel_size))))
        f.setWeight(QFont.Weight.Bold if bold else QFont.Weight.DemiBold)
        return f

    # ── Rendering Vettoriale ──────────────────────────────────────────────────

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        w = float(self.width())
        h = float(self.height())
        side = min(w, h)
        cx = w * 0.5
        # Sposta leggermente il centro in alto così il badge inferiore si integra
        # pulitamente sotto il bordo senza sovrapporsi alla barra perimetrale
        cy = h * 0.455

        r_outer = side * 0.425
        r_mid_border = r_outer * 0.925
        r_track = r_outer * 0.855
        r_inner = r_outer * 0.775

        v_outer = self._octagon_vertices(cx, cy, r_outer)
        v_mid = self._octagon_vertices(cx, cy, r_mid_border)
        v_track = self._octagon_vertices(cx, cy, r_track)
        v_inner = self._octagon_vertices(cx, cy, r_inner)

        poly_outer = QPolygonF(v_outer)
        poly_mid = QPolygonF(v_mid)
        poly_inner = QPolygonF(v_inner)

        # ── 1. Sfondo interno scuro con sfumatura calda verso il bordo ───────
        p.save()
        clip_path = QPainterPath()
        clip_path.addPolygon(poly_mid)
        clip_path.closeSubpath()
        p.setClipPath(clip_path)

        # Base scura traslucida ad alto contrasto
        bg_rad = QRadialGradient(cx, cy, r_mid_border)
        bg_rad.setColorAt(0.0, QColor(9, 10, 14, 222))
        bg_rad.setColorAt(0.58, QColor(16, 11, 13, 226))
        bg_rad.setColorAt(0.84, QColor(72, 22, 10, 210))
        bg_rad.setColorAt(1.0, QColor(185, 52, 12, 165))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(bg_rad))
        p.drawPolygon(poly_mid)

        # Leggera sfumatura lineare dall'alto verso il basso per effetto vetro incassato
        sheen = QLinearGradient(cx, cy - r_mid_border, cx, cy + r_mid_border)
        sheen.setColorAt(0.0, QColor(255, 190, 140, 20))
        sheen.setColorAt(0.45, QColor(255, 120, 40, 0))
        sheen.setColorAt(1.0, QColor(255, 45, 0, 38))
        p.setBrush(QBrush(sheen))
        p.drawPolygon(poly_mid)
        p.restore()

        # ── 2. Doppio bordo / cornice ottagonale esterna e segmenti HUD ──────
        # Bordo esterno primario sottile
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(165, 140, 128, 105), max(1.0, side * 0.011)))
        p.drawPolygon(poly_outer)

        # Secondo bordo ottagonale interno (doppio profilo)
        p.setPen(QPen(QColor(210, 115, 65, 85), max(0.85, side * 0.009)))
        p.drawPolygon(poly_mid)

        # Sottile cornice interna attorno al nucleo testuale
        p.setPen(QPen(QColor(255, 95, 35, 55), max(0.75, side * 0.008)))
        p.drawPolygon(poly_inner)

        # Segmenti angolari decorativi cyberpunk sui lati esterni (4 bracket simmetrici)
        bracket_pen = QPen(
            QColor(255, 148, 52, 185),
            max(1.4, side * 0.018),
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.FlatCap,
            Qt.PenJoinStyle.MiterJoin,
        )
        p.setPen(bracket_pen)
        r_accent = r_outer * 1.028
        v_acc = self._octagon_vertices(cx, cy, r_accent)
        for edge_idx in (0, 2, 4, 6):
            p0 = v_acc[edge_idx]
            p1 = v_acc[(edge_idx + 1) % 8]
            # Disegna un segmento centrale/angolare elegante lungo il lato
            q0 = QPointF(p0.x() + (p1.x() - p0.x()) * 0.16, p0.y() + (p1.y() - p0.y()) * 0.16)
            q1 = QPointF(p0.x() + (p1.x() - p0.x()) * 0.84, p0.y() + (p1.y() - p0.y()) * 0.84)
            p.drawLine(q0, q1)

        # ── 3. Tacche (tick marks) perimetrali/radiali lungo gli 8 lati ──────
        ticks_per_side = 5
        total_ticks = 8 * ticks_per_side
        # Disegna tacche radiali discrete lungo ciascuno degli 8 lati
        tick_idx = 0
        for s_idx in range(8):
            a0 = v_mid[(s_idx + 2) % 8]
            a1 = v_mid[(s_idx + 3) % 8]
            b0 = v_inner[(s_idx + 2) % 8]
            b1 = v_inner[(s_idx + 3) % 8]
            for k in range(ticks_per_side):
                t = k / float(ticks_per_side)
                px_out = a0.x() + (a1.x() - a0.x()) * t
                py_out = a0.y() + (a1.y() - a0.y()) * t
                px_in = b0.x() + (b1.x() - b0.x()) * t
                py_in = b0.y() + (b1.y() - b0.y()) * t

                is_major = (k == 0)
                frac_len = 0.55 if is_major else 0.34
                tx = px_out + (px_in - px_out) * frac_len
                ty = py_out + (py_in - py_out) * frac_len

                # Offset approssimativo rispetto all'avvio a ore 6 (metà lato inferiore)
                tick_frac = ((tick_idx + 2.5) % total_ticks) / float(total_ticks)
                is_lit = (self._display_progress > 0.01) and (tick_frac <= self._display_progress)
                if is_lit:
                    t_col = QColor(255, 165, 55, 190) if is_major else QColor(255, 115, 35, 130)
                else:
                    t_col = QColor(175, 155, 145, 95) if is_major else QColor(135, 120, 115, 55)
                p.setPen(QPen(t_col, max(0.8, side * (0.011 if is_major else 0.008))))
                p.drawLine(QPointF(px_out, py_out), QPointF(tx, ty))
                tick_idx += 1

        # ── 4. Traccia perimetrale inattiva + barra attiva con glow ──────────
        track_width = max(2.8, side * 0.044)
        full_track_path, _ = self._build_perimeter_path(v_track, 1.0)
        p.setPen(
            QPen(
                QColor(52, 34, 30, 155),
                track_width,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.FlatCap,
                Qt.PenJoinStyle.MiterJoin,
            )
        )
        p.drawPath(full_track_path)

        prog = max(0.0, min(1.0, self._display_progress))
        if prog > 0.002:
            active_path, tip_pt = self._build_perimeter_path(v_track, prog)

            # Gradiente conico spostato di 6° oltre ore 6 (276°) per evitare
            # qualsiasi cucitura rosso/arancio sulla testa iniziale del tratto.
            grad = QConicalGradient(cx, cy, 276.0)
            grad.setColorAt(1.00, QColor("#FFA500"))  # avvio in basso: giallo-arancio
            grad.setColorAt(0.95, QColor("#FFA500"))
            grad.setColorAt(0.72, QColor("#FF8C00"))  # lato sinistro: arancio intenso
            grad.setColorAt(0.40, QColor("#FF4B00"))  # cima / alto-destra: arancio-rosso
            grad.setColorAt(0.04, QColor("#FF1E00"))  # pieno carico: rosso acceso
            grad.setColorAt(0.00, QColor("#FF1E00"))

            # Glow pass 1 (alone ampio morbido)
            glow_outer = QConicalGradient(cx, cy, 276.0)
            glow_outer.setColorAt(1.00, QColor(255, 165, 0, 38))
            glow_outer.setColorAt(0.95, QColor(255, 165, 0, 38))
            glow_outer.setColorAt(0.55, QColor(255, 110, 0, 42))
            glow_outer.setColorAt(0.00, QColor(255, 30, 0, 48))
            p.setPen(
                QPen(
                    QBrush(glow_outer),
                    track_width * 2.6,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.FlatCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
            )
            p.drawPath(active_path)

            # Glow pass 2 (alone medio brillante)
            glow_mid = QConicalGradient(cx, cy, 276.0)
            glow_mid.setColorAt(1.00, QColor(255, 165, 0, 82))
            glow_mid.setColorAt(0.95, QColor(255, 165, 0, 82))
            glow_mid.setColorAt(0.55, QColor(255, 110, 0, 90))
            glow_mid.setColorAt(0.00, QColor(255, 30, 0, 98))
            p.setPen(
                QPen(
                    QBrush(glow_mid),
                    track_width * 1.65,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.FlatCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
            )
            p.drawPath(active_path)

            # Barra attiva principale (nitida)
            p.setPen(
                QPen(
                    QBrush(grad),
                    track_width,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.FlatCap,
                    Qt.PenJoinStyle.MiterJoin,
                )
            )
            p.drawPath(active_path)

            # Sottile riflesso speculare caldo lungo il centro della barra
            p.setPen(
                QPen(
                    QColor(255, 232, 175, 130),
                    max(0.9, track_width * 0.28),
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.FlatCap,
                    Qt.PenJoinStyle.MiterJoin,
                )
            )
            p.drawPath(active_path)

            # Nodo luminoso sulla punta attiva
            tip_glow = QRadialGradient(tip_pt, track_width * 1.55)
            tip_glow.setColorAt(0.0, QColor(255, 245, 210, 230))
            tip_glow.setColorAt(0.4, QColor(255, 120, 20, 150))
            tip_glow.setColorAt(1.0, QColor(255, 30, 0, 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(tip_glow))
            p.drawEllipse(tip_pt, track_width * 1.55, track_width * 1.55)

        # ── 5. Contenuto testuale centrale ───────────────────────────────────
        if self._wide_mode:
            self._paint_wide_texts(p, cx, cy, side, r_inner)
        else:
            self._paint_standard_texts(p, cx, cy, side, r_inner)

        # ── 6. Etichetta della statistica nell'angolo inferiore destro ───────
        self._paint_corner_label(p, w, h, side)

        p.end()

    def _paint_standard_texts(
        self,
        p: QPainter,
        cx: float,
        cy: float,
        side: float,
        r_inner: float,
    ) -> None:
        val_chars = len(self._value_text)
        val_px = side * (0.275 if val_chars <= 2 else (0.23 if val_chars == 3 else 0.185))
        unit_px = side * 0.125

        # Valore principale in bianco brillante
        p.setFont(self._make_font(val_px, bold=True))
        p.setPen(QColor("#FFFFFF"))
        val_rect = QRectF(cx - r_inner * 0.88, cy - val_px * 0.82, r_inner * 1.76, val_px * 1.15)
        p.drawText(val_rect, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom, self._value_text)

        # Unità di misura subito sotto in grigio chiaro
        if self._unit:
            p.setFont(self._make_font(unit_px, bold=False))
            p.setPen(QColor("#BFC9D1"))
            unit_rect = QRectF(cx - r_inner * 0.85, cy + val_px * 0.24, r_inner * 1.70, unit_px * 1.35)
            p.drawText(unit_rect, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, self._unit)

    def _paint_wide_texts(
        self,
        p: QPainter,
        cx: float,
        cy: float,
        side: float,
        r_inner: float,
    ) -> None:
        # Intestazione superiore (es. "GPU | CPU" con evidenziazione della sorgente attiva)
        hdr_px = side * 0.076
        hdr_y = cy - r_inner * 0.56
        hdr_h = hdr_px * 1.45
        if self._header:
            if "|" in self._header:
                left_tok, right_tok = [t.strip() for t in self._header.split("|", 1)]
                p.setFont(self._make_font(hdr_px, bold=True))
                fm = p.fontMetrics()
                sep = " | "
                w_l = fm.horizontalAdvance(left_tok)
                w_s = fm.horizontalAdvance(sep)
                w_r = fm.horizontalAdvance(right_tok)
                start_x = cx - (w_l + w_s + w_r) * 0.5

                col_active = QColor("#FFA500")
                col_dim = QColor("#8A96A0")

                p.setPen(col_active if self._active_source == left_tok.upper() else col_dim)
                p.drawText(
                    QRectF(start_x, hdr_y, w_l + 2, hdr_h),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    left_tok,
                )
                p.setPen(QColor(150, 140, 135, 160))
                p.drawText(
                    QRectF(start_x + w_l, hdr_y, w_s + 2, hdr_h),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    sep,
                )
                p.setPen(col_active if self._active_source == right_tok.upper() else col_dim)
                p.drawText(
                    QRectF(start_x + w_l + w_s, hdr_y, w_r + 2, hdr_h),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    right_tok,
                )
            else:
                p.setFont(self._make_font(hdr_px, bold=True))
                p.setPen(QColor("#D0D8DF"))
                p.drawText(
                    QRectF(cx - r_inner * 0.85, hdr_y, r_inner * 1.70, hdr_h),
                    Qt.AlignmentFlag.AlignCenter,
                    self._header,
                )

        # Valore principale in MHz al centro (bianco brillante)
        val_chars = len(self._value_text)
        val_px = side * (0.21 if val_chars <= 3 else (0.172 if val_chars == 4 else 0.145))
        p.setFont(self._make_font(val_px, bold=True))
        p.setPen(QColor("#FFFFFF"))
        val_rect = QRectF(cx - r_inner * 0.88, cy - val_px * 0.68, r_inner * 1.76, val_px * 1.10)
        p.drawText(val_rect, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom, self._value_text)

        # Unità ("MHz") subito sotto il valore
        unit_px = side * 0.090
        if self._unit:
            p.setFont(self._make_font(unit_px, bold=False))
            p.setPen(QColor("#BFC9D1"))
            unit_rect = QRectF(cx - r_inner * 0.80, cy + val_px * 0.30, r_inner * 1.60, unit_px * 1.25)
            p.drawText(unit_rect, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, self._unit)

        # Percentuale di carico nella parte inferiore interna dell'ottagono
        if self._secondary_text:
            sec_px = side * 0.096
            p.setFont(self._make_font(sec_px, bold=True))
            p.setPen(QColor("#FFB04A"))
            sec_rect = QRectF(
                cx - r_inner * 0.72,
                cy + r_inner * 0.44,
                r_inner * 1.44,
                sec_px * 1.35,
            )
            p.drawText(sec_rect, Qt.AlignmentFlag.AlignCenter, self._secondary_text)

    def _paint_corner_label(self, p: QPainter, w: float, h: float, side: float) -> None:
        if not self._label:
            return

        is_long = len(self._label) > 4
        scale = (0.088 if is_long else 0.098) if self._wide_mode else (0.098 if is_long else 0.112)
        lbl_px = max(8.0, side * scale)
        font = self._make_font(lbl_px, bold=True)
        p.setFont(font)
        fm = p.fontMetrics()
        tw = float(fm.horizontalAdvance(self._label))
        th = float(fm.height())

        pad_x = 5.5
        pad_y = 1.2
        pill_w = min(w - 4.0, tw + pad_x * 2.0)
        pill_h = th + pad_y * 2.0

        # Badge integrato pulitamente lungo il bordo inferiore:
        # etichette corte ("GPU", "CPU") ancorate in basso a destra lungo lo smusso;
        # etichette più lunghe ("Sistema", "Frequenza") centrate sul lato inferiore.
        if is_long:
            rx = (w - pill_w) * 0.5
        else:
            rx = min(w - pill_w - 2.0, w * 0.50 + side * 0.02)
        ry = h - pill_h - 0.5

        tag_rect = QRectF(rx, ry, pill_w, pill_h)
        cut = min(4.0, pill_h * 0.36)
        l, t, r, b = tag_rect.left(), tag_rect.top(), tag_rect.right(), tag_rect.bottom()

        # Badge ottagonale/smussato pulito (tutti e 4 gli angoli tagliati a 45°)
        tag_path = QPainterPath()
        tag_path.moveTo(l + cut, t)
        tag_path.lineTo(r - cut, t)
        tag_path.lineTo(r, t + cut)
        tag_path.lineTo(r, b - cut)
        tag_path.lineTo(r - cut, b)
        tag_path.lineTo(l + cut, b)
        tag_path.lineTo(l, b - cut)
        tag_path.lineTo(l, t + cut)
        tag_path.closeSubpath()

        p.setBrush(QBrush(QColor(6, 12, 19, 225)))
        p.setPen(QPen(QColor(0, 229, 255, 72), 0.9))
        p.drawPath(tag_path)

        # Micro-accento ambra integrato sulla base del badge
        p.setPen(QPen(QColor(255, 140, 0, 195), 1.3))
        p.drawLine(QPointF(l + cut + 1.0, b), QPointF(r - cut - 1.0, b))

        p.setPen(QColor("#EAF3F8"))
        p.drawText(tag_rect, Qt.AlignmentFlag.AlignCenter, self._label)


def render_octagon_timer(
    p: QPainter,
    cx: float,
    cy: float,
    size: float,
    *,
    time_text: str,
    progress: float,
    header_left: str = "Z.O.N.E.",
    header_right: str = "FOCUS",
    unit_text: str = "MIN:SEC",
    bottom_text: str = "",
    badge_label: str = "Z.O.N.E.",
    accent_expired: bool = False,
) -> None:
    """
    Disegna un timer ottagonale con la stessa grafica vettoriale degli `OctagonGauge`
    delle prestazioni:
      - Doppio bordo ottagonale regolare + 4 bracket angolari ambra + 40 tacche radiali
      - Interno scuro con sfumatura calda verso il rosso-arancio sul bordo
      - Barra perimetrale dinamica da ore 6 in senso orario con gradiente
        giallo-arancio (#FFA500/#FF8C00) -> rosso acceso (#FF1E00), glow multi-pass e punta luminosa
      - Intestazione superiore dual-token (es. "Z.O.N.E. | FOCUS"), tempo centrale bianco bold,
        sottotitolo/percentuale e badge inferiore smussato a 45° integrato.
    """
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

    side = float(max(110.0, size))
    prog = max(0.0, min(1.0, float(progress)))

    # Centro spostato leggermente in alto per ospitare il badge inferiore smussato
    oct_cy = cy - side * 0.045
    r_outer = side * 0.425
    r_mid_border = r_outer * 0.925
    r_track = r_outer * 0.855
    r_inner = r_outer * 0.775

    v_outer = OctagonGauge._octagon_vertices(cx, oct_cy, r_outer)
    v_mid = OctagonGauge._octagon_vertices(cx, oct_cy, r_mid_border)
    v_track = OctagonGauge._octagon_vertices(cx, oct_cy, r_track)
    v_inner = OctagonGauge._octagon_vertices(cx, oct_cy, r_inner)

    poly_outer = QPolygonF(v_outer)
    poly_mid = QPolygonF(v_mid)
    poly_inner = QPolygonF(v_inner)

    # ── 1. Sfondo interno scuro con sfumatura calda verso il bordo ───────────
    p.save()
    clip_path = QPainterPath()
    clip_path.addPolygon(poly_mid)
    clip_path.closeSubpath()
    p.setClipPath(clip_path)

    bg_rad = QRadialGradient(cx, oct_cy, r_mid_border)
    bg_rad.setColorAt(0.0, QColor(9, 10, 14, 226))
    bg_rad.setColorAt(0.58, QColor(16, 11, 13, 230))
    if accent_expired:
        bg_rad.setColorAt(0.84, QColor(115, 18, 20, 220))
        bg_rad.setColorAt(1.0, QColor(235, 30, 20, 185))
    else:
        bg_rad.setColorAt(0.84, QColor(72, 22, 10, 212))
        bg_rad.setColorAt(1.0, QColor(185, 52, 12, 168))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(bg_rad))
    p.drawPolygon(poly_mid)

    sheen = QLinearGradient(cx, oct_cy - r_mid_border, cx, oct_cy + r_mid_border)
    sheen.setColorAt(0.0, QColor(255, 190, 140, 22))
    sheen.setColorAt(0.45, QColor(255, 120, 40, 0))
    sheen.setColorAt(1.0, QColor(255, 45, 0, 40))
    p.setBrush(QBrush(sheen))
    p.drawPolygon(poly_mid)
    p.restore()

    # ── 2. Doppio bordo ottagonale e 4 bracket decorativi esterni ────────────
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(165, 140, 128, 110), max(1.1, side * 0.0085)))
    p.drawPolygon(poly_outer)

    p.setPen(QPen(QColor(210, 115, 65, 92), max(0.95, side * 0.007)))
    p.drawPolygon(poly_mid)

    p.setPen(QPen(QColor(255, 95, 35, 60), max(0.85, side * 0.006)))
    p.drawPolygon(poly_inner)

    bracket_pen = QPen(
        QColor(255, 65, 45, 210) if accent_expired else QColor(255, 148, 52, 190),
        max(1.8, side * 0.015),
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.FlatCap,
        Qt.PenJoinStyle.MiterJoin,
    )
    p.setPen(bracket_pen)
    v_acc = OctagonGauge._octagon_vertices(cx, oct_cy, r_outer * 1.028)
    for edge_idx in (0, 2, 4, 6):
        p0 = v_acc[edge_idx]
        p1 = v_acc[(edge_idx + 1) % 8]
        q0 = QPointF(p0.x() + (p1.x() - p0.x()) * 0.16, p0.y() + (p1.y() - p0.y()) * 0.16)
        q1 = QPointF(p0.x() + (p1.x() - p0.x()) * 0.84, p0.y() + (p1.y() - p0.y()) * 0.84)
        p.drawLine(q0, q1)

    # ── 3. Tacche perimetrali/radiali (40 tacche lungo gli 8 lati) ───────────
    ticks_per_side = 5
    total_ticks = 8 * ticks_per_side
    tick_idx = 0
    for s_idx in range(8):
        a0 = v_mid[(s_idx + 2) % 8]
        a1 = v_mid[(s_idx + 3) % 8]
        b0 = v_inner[(s_idx + 2) % 8]
        b1 = v_inner[(s_idx + 3) % 8]
        for k in range(ticks_per_side):
            tf = k / float(ticks_per_side)
            px_out = a0.x() + (a1.x() - a0.x()) * tf
            py_out = a0.y() + (a1.y() - a0.y()) * tf
            px_in = b0.x() + (b1.x() - b0.x()) * tf
            py_in = b0.y() + (b1.y() - b0.y()) * tf

            is_major = (k == 0)
            frac_len = 0.55 if is_major else 0.34
            tx = px_out + (px_in - px_out) * frac_len
            ty = py_out + (py_in - py_out) * frac_len

            tick_frac = ((tick_idx + 2.5) % total_ticks) / float(total_ticks)
            is_lit = (prog > 0.01) and (tick_frac <= prog)
            if is_lit:
                t_col = QColor(255, 165, 55, 195) if is_major else QColor(255, 115, 35, 135)
            else:
                t_col = QColor(175, 155, 145, 95) if is_major else QColor(135, 120, 115, 55)
            p.setPen(QPen(t_col, max(0.9, side * (0.009 if is_major else 0.0065))))
            p.drawLine(QPointF(px_out, py_out), QPointF(tx, ty))
            tick_idx += 1

    # ── 4. Traccia perimetrale inattiva + barra dinamica giallo-arancio→rosso ─
    track_width = max(3.2, side * 0.036)
    full_track_path, _ = OctagonGauge._build_perimeter_path(v_track, 1.0)
    p.setPen(
        QPen(
            QColor(52, 34, 30, 160),
            track_width,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.FlatCap,
            Qt.PenJoinStyle.MiterJoin,
        )
    )
    p.drawPath(full_track_path)

    if prog > 0.002:
        active_path, tip_pt = OctagonGauge._build_perimeter_path(v_track, prog)

        grad = QConicalGradient(cx, oct_cy, 276.0)
        grad.setColorAt(1.00, QColor("#FFA500"))
        grad.setColorAt(0.95, QColor("#FFA500"))
        grad.setColorAt(0.72, QColor("#FF8C00"))
        grad.setColorAt(0.40, QColor("#FF4B00"))
        grad.setColorAt(0.04, QColor("#FF1E00"))
        grad.setColorAt(0.00, QColor("#FF1E00"))

        glow_outer = QConicalGradient(cx, oct_cy, 276.0)
        glow_outer.setColorAt(1.00, QColor(255, 165, 0, 38))
        glow_outer.setColorAt(0.95, QColor(255, 165, 0, 38))
        glow_outer.setColorAt(0.55, QColor(255, 110, 0, 44))
        glow_outer.setColorAt(0.00, QColor(255, 30, 0, 50))
        p.setPen(
            QPen(
                QBrush(glow_outer),
                track_width * 2.5,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.FlatCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )
        p.drawPath(active_path)

        glow_mid = QConicalGradient(cx, oct_cy, 276.0)
        glow_mid.setColorAt(1.00, QColor(255, 165, 0, 84))
        glow_mid.setColorAt(0.95, QColor(255, 165, 0, 84))
        glow_mid.setColorAt(0.55, QColor(255, 110, 0, 92))
        glow_mid.setColorAt(0.00, QColor(255, 30, 0, 102))
        p.setPen(
            QPen(
                QBrush(glow_mid),
                track_width * 1.6,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.FlatCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )
        p.drawPath(active_path)

        p.setPen(
            QPen(
                QBrush(grad),
                track_width,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.FlatCap,
                Qt.PenJoinStyle.MiterJoin,
            )
        )
        p.drawPath(active_path)

        p.setPen(
            QPen(
                QColor(255, 232, 175, 135),
                max(1.0, track_width * 0.28),
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.FlatCap,
                Qt.PenJoinStyle.MiterJoin,
            )
        )
        p.drawPath(active_path)

        tip_glow = QRadialGradient(tip_pt, track_width * 1.55)
        tip_glow.setColorAt(0.0, QColor(255, 245, 210, 235))
        tip_glow.setColorAt(0.4, QColor(255, 120, 20, 155))
        tip_glow.setColorAt(1.0, QColor(255, 30, 0, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(tip_glow))
        p.drawEllipse(tip_pt, track_width * 1.55, track_width * 1.55)

    # ── 5. Intestazione dual-token superiore (es. "Z.O.N.E. | FOCUS") ────────
    sep = " | "
    hdr_max_w = r_inner * 1.38
    hdr_px = max(8.5, side * 0.048)
    while hdr_px > 7.5:
        p.setFont(OctagonGauge._make_font(hdr_px, bold=True))
        fm_h = p.fontMetrics()
        total_hw = fm_h.horizontalAdvance(header_left + sep + header_right)
        if total_hw <= hdr_max_w:
            break
        hdr_px -= 0.8
    p.setFont(OctagonGauge._make_font(hdr_px, bold=True))
    fm_h = p.fontMetrics()
    hdr_y = oct_cy - r_inner * 0.56
    hdr_h = hdr_px * 1.5
    w_l = fm_h.horizontalAdvance(header_left)
    w_s = fm_h.horizontalAdvance(sep)
    w_r = fm_h.horizontalAdvance(header_right)
    start_x = cx - (w_l + w_s + w_r) * 0.5

    p.setPen(QColor("#9FB6C3"))
    p.drawText(QRectF(start_x, hdr_y, w_l + 2, hdr_h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, header_left)
    p.setPen(QColor(150, 140, 135, 155))
    p.drawText(QRectF(start_x + w_l, hdr_y, w_s + 2, hdr_h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, sep)
    p.setPen(QColor("#FF3B30") if accent_expired else QColor("#FFA500"))
    p.drawText(QRectF(start_x + w_l + w_s, hdr_y, w_r + 2, hdr_h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, header_right)

    # ── 6. Tempo centrale bianco bold, unità e percentuale inferiore ─────────
    chars = len(time_text)
    val_max_w = r_inner * 1.52
    val_px = max(14.0, side * (0.175 if chars <= 5 else 0.135))
    while val_px > 12.0:
        val_font = OctagonGauge._make_font(val_px, bold=True)
        val_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.2)
        p.setFont(val_font)
        if p.fontMetrics().horizontalAdvance(time_text) <= val_max_w:
            break
        val_px -= 1.0
    p.setPen(QColor("#FFFFFF"))
    val_rect = QRectF(cx - r_inner * 0.88, oct_cy - val_px * 0.66, r_inner * 1.76, val_px * 1.12)
    p.drawText(val_rect, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom, time_text)

    if unit_text:
        unit_px = max(8.0, side * 0.056)
        p.setFont(OctagonGauge._make_font(unit_px, bold=False))
        p.setPen(QColor("#BFC9D1"))
        unit_rect = QRectF(cx - r_inner * 0.80, oct_cy + val_px * 0.30, r_inner * 1.60, unit_px * 1.35)
        p.drawText(unit_rect, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, unit_text)

    if bottom_text:
        bot_px = max(8.5, side * 0.068)
        p.setFont(OctagonGauge._make_font(bot_px, bold=True))
        p.setPen(QColor("#FF5544") if accent_expired else QColor("#FFB04A"))
        bot_rect = QRectF(cx - r_inner * 0.78, oct_cy + r_inner * 0.44, r_inner * 1.56, bot_px * 1.35)
        p.drawText(bot_rect, Qt.AlignmentFlag.AlignCenter, bottom_text)

    # ── 7. Badge inferiore smussato a 45° integrato sotto il bordo ───────────
    if badge_label:
        lbl_px = max(9.0, side * 0.068)
        p.setFont(OctagonGauge._make_font(lbl_px, bold=True))
        fm_b = p.fontMetrics()
        tw = float(fm_b.horizontalAdvance(badge_label))
        th = float(fm_b.height())
        pad_x = max(8.0, side * 0.04)
        pad_y = max(2.0, side * 0.01)
        pill_w = min(side * 0.82, tw + pad_x * 2.0)
        pill_h = th + pad_y * 2.0
        rx = cx - pill_w * 0.5
        ry = oct_cy + r_outer + max(4.0, side * 0.018)

        tag_rect = QRectF(rx, ry, pill_w, pill_h)
        cut = min(5.0, pill_h * 0.36)
        l, t_y, r, b_y = tag_rect.left(), tag_rect.top(), tag_rect.right(), tag_rect.bottom()

        tag_path = QPainterPath()
        tag_path.moveTo(l + cut, t_y)
        tag_path.lineTo(r - cut, t_y)
        tag_path.lineTo(r, t_y + cut)
        tag_path.lineTo(r, b_y - cut)
        tag_path.lineTo(r - cut, b_y)
        tag_path.lineTo(l + cut, b_y)
        tag_path.lineTo(l, b_y - cut)
        tag_path.lineTo(l, t_y + cut)
        tag_path.closeSubpath()

        p.setBrush(QBrush(QColor(6, 12, 19, 225)))
        p.setPen(QPen(QColor(0, 229, 255, 76), 1.0))
        p.drawPath(tag_path)

        p.setPen(QPen(QColor(255, 140, 0, 200), 1.4))
        p.drawLine(QPointF(l + cut + 1.5, b_y), QPointF(r - cut - 1.5, b_y))

        p.setPen(QColor("#EAF3F8"))
        p.drawText(tag_rect, Qt.AlignmentFlag.AlignCenter, badge_label)

    p.restore()


__all__ = ["OctagonGauge", "render_octagon_timer"]

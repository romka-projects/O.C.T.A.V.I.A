"""
ui_components/hud_frames.py — Componenti vettoriali con cornici a 45° (chamfered corners)
per il linguaggio visivo ottagonale di O.C.T.A.V.I.A.

Fornisce:
- `chamfered_polygon(rect, chamfer)`: costruisce un poligono ad angoli smussati a 45°.
- `ChamferedPanel(QWidget)`: contenitore trasparente con cornice 1px ciano semi-trasparente
  (`#00E5FF`) e corner ticks/accenti in ambra (`#FF8C00`), senza bordi rettangolari QSS.
- `ChamferedButton(QPushButton)`: pulsante pulito con angoli smussati a 45° e hover
  dual-accent ciano/ambra (o rosso-brace per azioni di stop).
"""
from __future__ import annotations

import sys

if "PySide6.QtWidgets" in sys.modules:
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import (
        QBrush,
        QColor,
        QLinearGradient,
        QPainter,
        QPainterPath,
        QPen,
        QPixmap,
        QPolygonF,
        QRadialGradient,
    )
    from PySide6.QtWidgets import QPushButton, QWidget
elif "PyQt6.QtWidgets" in sys.modules or "PyQt6" in sys.modules:
    from PyQt6.QtCore import QPointF, QRectF, Qt
    from PyQt6.QtGui import (
        QBrush,
        QColor,
        QLinearGradient,
        QPainter,
        QPainterPath,
        QPen,
        QPixmap,
        QPolygonF,
        QRadialGradient,
    )
    from PyQt6.QtWidgets import QPushButton, QWidget
else:
    try:
        from PyQt6.QtCore import QPointF, QRectF, Qt
        from PyQt6.QtGui import (
            QBrush,
            QColor,
            QLinearGradient,
            QPainter,
            QPainterPath,
            QPen,
            QPixmap,
            QPolygonF,
            QRadialGradient,
        )
        from PyQt6.QtWidgets import QPushButton, QWidget
    except ImportError:
        from PySide6.QtCore import QPointF, QRectF, Qt
        from PySide6.QtGui import (
            QBrush,
            QColor,
            QLinearGradient,
            QPainter,
            QPainterPath,
            QPen,
            QPixmap,
            QPolygonF,
            QRadialGradient,
        )
        from PySide6.QtWidgets import QPushButton, QWidget


def chamfered_polygon(rect: QRectF, chamfer: float = 8.0) -> QPolygonF:
    """Restituisce un poligono a 8 vertici con tutti e 4 gli angoli tagliati a 45°."""
    c = max(0.0, min(float(chamfer), rect.width() * 0.35, rect.height() * 0.35))
    l, t, r, b = rect.left(), rect.top(), rect.right(), rect.bottom()
    return QPolygonF([
        QPointF(l + c, t),
        QPointF(r - c, t),
        QPointF(r, t + c),
        QPointF(r, b - c),
        QPointF(r - c, b),
        QPointF(l + c, b),
        QPointF(l, b - c),
        QPointF(l, t + c),
    ])


def chamfered_path(rect: QRectF, chamfer: float = 8.0) -> QPainterPath:
    """Restituisce il QPainterPath chiuso di una cornice ad angoli smussati a 45°."""
    path = QPainterPath()
    path.addPolygon(chamfered_polygon(rect, chamfer))
    path.closeSubpath()
    return path


def paint_chamfered_frame(
    p: QPainter,
    rect: QRectF,
    *,
    chamfer: float = 9.0,
    active: bool = False,
    bg_alpha: int = 215,
    border_alpha: int = 76,
    amber_ticks: bool = True,
    border_color: QColor | None = None,
    tick_color: QColor | None = None,
) -> None:
    """
    Disegna la cornice HUD ufficiale O.C.T.A.V.I.A. con angoli smussati a 45°,
    sfondo scuro traslucido, bordo 1px ciano (#00E5FF) e corner ticks in ambra (#FF8C00).
    Riutilizzabile da ChamferedPanel, overlay, dialoghi e widget personalizzati.
    """
    c = max(2.0, min(float(chamfer), rect.width() * 0.25, rect.height() * 0.25))
    poly = chamfered_polygon(rect, c)

    # Sfondo scuro cyberpunk semi-trasparente con leggera profondità verticale
    bg = QLinearGradient(rect.left(), rect.top(), rect.left(), rect.bottom())
    bg.setColorAt(0.0, QColor(8, 17, 27, int(bg_alpha)))
    bg.setColorAt(1.0, QColor(4, 10, 17, min(246, int(bg_alpha) + 15)))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(bg))
    p.drawPolygon(poly)

    # Bordo strutturale 1px ciano semi-trasparente (#00E5FF)
    b_alpha = min(175, int(border_alpha) + 34) if active else int(border_alpha)
    b_col = QColor(border_color) if border_color is not None else QColor(0, 229, 255, b_alpha)
    if border_color is not None:
        b_col.setAlpha(b_alpha)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(b_col, 1.0))
    p.drawPolygon(poly)

    # Accenti / corner ticks in ambra (#FF8C00) sugli smussi a 45°
    if amber_ticks:
        t_alpha = 220 if active else 145
        t_col = QColor(tick_color) if tick_color is not None else QColor(255, 140, 0, t_alpha)
        if tick_color is not None:
            t_col.setAlpha(t_alpha)
        tick_pen = QPen(
            t_col,
            1.5 if active else 1.2,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.FlatCap,
            Qt.PenJoinStyle.MiterJoin,
        )
        p.setPen(tick_pen)
        l, t, r, b = rect.left(), rect.top(), rect.right(), rect.bottom()
        arm = min(10.0, c * 1.15)

        # Angolo in alto a sinistra
        tl = QPainterPath(QPointF(l, t + c + arm * 0.55))
        tl.lineTo(QPointF(l, t + c))
        tl.lineTo(QPointF(l + c, t))
        tl.lineTo(QPointF(l + c + arm, t))
        p.drawPath(tl)

        # Angolo in basso a destra
        br = QPainterPath(QPointF(r - c - arm, b))
        br.lineTo(QPointF(r - c, b))
        br.lineTo(QPointF(r, b - c))
        br.lineTo(QPointF(r, b - c - arm * 0.55))
        p.drawPath(br)

        if active:
            soft_col = QColor(t_col)
            soft_col.setAlpha(110)
            p.setPen(QPen(soft_col, 1.0))
            p.drawLine(QPointF(r - c, t), QPointF(r, t + c))
            p.drawLine(QPointF(l, b - c), QPointF(l + c, b))


def hud_input_qss() -> str:
    """Stile QSS unificato dual-accent (Ciano + focus Ambra) per QLineEdit, QTextEdit e QComboBox."""
    return (
        "QLineEdit, QTextEdit, QPlainTextEdit, QComboBox {"
        "  background: rgba(4, 11, 18, 228); color: #f2f7fa;"
        "  border: 1px solid rgba(0, 229, 255, 78); border-radius: 0px;"
        "  padding: 4px 8px; selection-background-color: rgba(255, 140, 0, 90);"
        "}"
        "QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus {"
        "  border: 1px solid #ff8c00; background: rgba(10, 20, 30, 240);"
        "}"
        "QComboBox::drop-down { border: none; width: 18px; }"
        "QComboBox QAbstractItemView {"
        "  background: #060f19; color: #f2f7fa;"
        "  border: 1px solid rgba(0, 229, 255, 120);"
        "  selection-background-color: rgba(255, 140, 0, 75); selection-color: #ffffff;"
        "}"
    )


def hud_btn_qss(accent: str = "cyan", align_left: bool = False) -> str:
    """Stile QSS unificato dual-accent per pulsanti QPushButton (menu/drawer/overlay)."""
    align_css = "text-align: left; padding: 0 9px;" if align_left else "padding: 2px 10px;"
    if accent == "amber":
        return (
            f"QPushButton {{ background: rgba(48, 25, 8, 215); color: #fff4e0;"
            f"  border: 1px solid rgba(255, 140, 0, 185); border-left: 2px solid #ff8c00;"
            f"  border-radius: 0px; {align_css} }}"
            f"QPushButton:hover {{ background: rgba(76, 38, 10, 235); border-color: #ffa500; color: #ffffff; }}"
            f"QPushButton:disabled {{ color: #5c8498; border-color: rgba(0, 229, 255, 45); background: rgba(6, 14, 22, 160); }}"
        )
    if accent == "danger":
        return (
            f"QPushButton {{ background: rgba(46, 12, 18, 210); color: #ffb3be;"
            f"  border: 1px solid rgba(255, 55, 85, 155); border-left: 2px solid #ff3355;"
            f"  border-radius: 0px; {align_css} }}"
            f"QPushButton:hover {{ background: rgba(96, 18, 28, 235); border-color: #ff5570; color: #ffffff; }}"
            f"QPushButton:disabled {{ color: #5c8498; border-color: rgba(255, 55, 85, 45); }}"
        )
    if accent == "green":
        return (
            f"QPushButton {{ background: rgba(6, 34, 24, 210); color: #00ff88;"
            f"  border: 1px solid rgba(0, 255, 136, 135); border-left: 2px solid #00ff88;"
            f"  border-radius: 0px; {align_css} }}"
            f"QPushButton:hover {{ background: rgba(10, 56, 38, 230); border-color: #00ff88; color: #ffffff; }}"
        )
    return (
        f"QPushButton {{ background: rgba(7, 16, 25, 210); color: #cde6f2;"
        f"  border: 1px solid rgba(0, 229, 255, 78); border-radius: 0px; {align_css} }}"
        f"QPushButton:hover {{ background: rgba(42, 24, 12, 215); border-color: #ff8c00; color: #fff4e0; }}"
        f"QPushButton:disabled {{ color: #5c8498; border-color: rgba(0, 229, 255, 40); }}"
    )


class ChamferedPanel(QWidget):
    """
    Pannello contenitore con angoli smussati a 45°, sfondo scuro traslucido,
    bordo sottile 1px in ciano semi-trasparente (#00E5FF) e accenti/corner ticks
    in ambra (#FF8C00). Non usa bordi QSS così da evitare doppi bordi o sfondi opachi.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        chamfer: float = 8.0,
        active: bool = False,
        bg_alpha: int = 205,
        border_alpha: int = 68,
        amber_ticks: bool = True,
    ):
        super().__init__(parent)
        self._chamfer = float(chamfer)
        self._active = bool(active)
        self._bg_alpha = int(bg_alpha)
        self._border_alpha = int(border_alpha)
        self._amber_ticks = bool(amber_ticks)

        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self.setStyleSheet("background: transparent; border: none;")

    def set_active(self, active: bool) -> None:
        val = bool(active)
        if val != self._active:
            self._active = val
            self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(0.75, 0.75, max(1.0, self.width() - 1.5), max(1.0, self.height() - 1.5))
        paint_chamfered_frame(
            p,
            rect,
            chamfer=self._chamfer,
            active=self._active,
            bg_alpha=self._bg_alpha,
            border_alpha=self._border_alpha,
            amber_ticks=self._amber_ticks,
        )
        p.end()


class ChamferedButton(QPushButton):
    """
    Pulsante HUD con angoli smussati a 45° disegnato con QPainter.
    - `accent="amber"` (default): struttura ciano + hover/active in ambra (#FF8C00).
    - `accent="cyan"`: struttura ciano + hover brillante ciano/ambra.
    - `accent="danger"`: azione stop/svuota con accento rosso-ambra (#FF3B30 / #FF5533).
    """

    def __init__(
        self,
        text: str = "",
        parent: QWidget | None = None,
        *,
        chamfer: float = 5.0,
        accent: str = "amber",
    ):
        super().__init__(text, parent)
        self._chamfer = float(chamfer)
        self._accent = accent
        self._hovered = False

        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self.setStyleSheet("background: transparent; border: none;")

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        rect = QRectF(0.75, 0.75, max(1.0, self.width() - 1.5), max(1.0, self.height() - 1.5))
        c = max(2.0, min(self._chamfer, rect.width() * 0.25, rect.height() * 0.35))
        poly = chamfered_polygon(rect, c)

        pressed = self.isDown()
        checked = self.isChecked()
        hovered = self._hovered

        if self._accent == "danger":
            if pressed:
                bg = QColor(95, 22, 16, 210)
                border = QColor(255, 65, 35, 230)
                fg = QColor("#FFFFFF")
            elif hovered:
                bg = QColor(68, 18, 14, 195)
                border = QColor(255, 115, 45, 215)
                fg = QColor("#FFE8DC")
            else:
                bg = QColor(28, 11, 14, 185)
                border = QColor(255, 72, 52, 115)
                fg = QColor("#FF8A75")
            tick_col = QColor(255, 95, 40, 210 if hovered else 120)
        elif self._accent == "cyan":
            if pressed or checked:
                bg = QColor(0, 56, 78, 210)
                border = QColor(255, 140, 0, 215)
                fg = QColor("#FFFFFF")
            elif hovered:
                bg = QColor(14, 34, 48, 210)
                border = QColor(0, 229, 255, 195)
                fg = QColor("#F2FAFF")
            else:
                bg = QColor(7, 17, 26, 195)
                border = QColor(0, 229, 255, 82)
                fg = QColor("#B9D6E4")
            tick_col = QColor(255, 140, 0, 220 if (hovered or checked) else 95)
        else:  # "amber" dual-accent default
            if pressed or checked:
                bg = QColor(74, 36, 8, 215)
                border = QColor(255, 165, 0, 235)
                fg = QColor("#FFFFFF")
            elif hovered:
                bg = QColor(42, 24, 12, 205)
                border = QColor(255, 140, 0, 215)
                fg = QColor("#FFF3E0")
            else:
                bg = QColor(7, 16, 25, 195)
                border = QColor(0, 229, 255, 78)
                fg = QColor("#D2E6F0")
            tick_col = QColor(255, 140, 0, 225 if (hovered or checked) else 105)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(bg))
        p.drawPolygon(poly)

        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(border, 1.15 if (hovered or checked) else 1.0))
        p.drawPolygon(poly)

        # Piccolo accento sullo smusso in alto a sinistra
        l, t, r, b = rect.left(), rect.top(), rect.right(), rect.bottom()
        p.setPen(QPen(tick_col, 1.35))
        p.drawLine(QPointF(l, t + c), QPointF(l + c, t))
        if hovered or checked:
            p.drawLine(QPointF(r - c, b), QPointF(r, b - c))

        p.setFont(self.font())
        p.setPen(fg)
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.text())
        p.end()


class HeaderIconButton(QPushButton):
    """
    Pulsante icona compatto (26x26) per la barra superiore con angoli smussati a 45°,
    sfondo scuro e bordo + glow dual-accent:
      - `accent="cyan"`: bordo ciano (#00E5FF) di riposo/hover; quando selezionato (`checked` o `active=True`)
        si illumina con bordo e glow ambra/arancione (#FF8C00).
      - `accent="amber"`: stato attivo persistente in ambra/arancione (#FF8C00) con glow.
      - `accent="danger"`: rosso/ambra tenue per azioni di arresto/chiusura.
    """

    def __init__(
        self,
        text: str = "",
        parent: QWidget | None = None,
        *,
        accent: str = "cyan",
        active: bool = False,
        chamfer: float = 4.5,
    ):
        super().__init__(text, parent)
        self._accent = accent
        self._active = bool(active)
        self._chamfer = float(chamfer)
        self._hovered = False

        self.setFixedSize(26, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self.setStyleSheet("background: transparent; border: none;")

    def set_accent(self, accent: str, active: bool | None = None) -> None:
        self._accent = accent
        if active is not None:
            self._active = bool(active)
        self.update()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        rect = QRectF(1.5, 1.5, max(1.0, self.width() - 3.0), max(1.0, self.height() - 3.0))
        c = min(self._chamfer, rect.width() * 0.28)
        poly = chamfered_polygon(rect, c)

        pressed = self.isDown()
        is_amber_active = self.isChecked() or self._active or self._accent == "amber"
        hovered = self._hovered

        if self._accent == "danger":
            glow_col = QColor(255, 55, 70, 85 if (hovered or pressed) else 0)
            bg = QColor(42, 10, 16, 225) if (hovered or pressed) else QColor(12, 15, 22, 215)
            border = QColor(255, 75, 95, 235 if (hovered or pressed) else 125)
            fg = QColor("#FF8899" if hovered else "#D96678")
        elif is_amber_active:
            glow_col = QColor(255, 140, 0, 115 if (hovered or pressed) else 65)
            bg = QColor(44, 22, 8, 225) if (hovered or pressed) else QColor(26, 15, 9, 220)
            border = QColor(255, 165, 0, 245) if hovered else QColor(255, 140, 0, 225)
            fg = QColor("#FFF4E0" if hovered else "#FFA500")
        else:  # cyan
            glow_col = QColor(0, 229, 255, 85 if (hovered or pressed) else 0)
            bg = QColor(8, 26, 38, 225) if (hovered or pressed) else QColor(7, 15, 24, 215)
            border = QColor(0, 229, 255, 225 if hovered else 95)
            fg = QColor("#E8FAFF" if hovered else "#9FB6C3")

        # Leggero glow perimetrale quando attivo o in hover
        if glow_col.alpha() > 0:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(glow_col, 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.MiterJoin))
            p.drawPolygon(poly)

        # Corpo scuro smussato
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(bg))
        p.drawPolygon(poly)

        # Bordo nitido 1px
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(border, 1.15 if (is_amber_active or hovered) else 1.0))
        p.drawPolygon(poly)

        # Micro-tacca d'angolo in alto a sinistra
        l, t = rect.left(), rect.top()
        tick_c = QColor(255, 165, 0, 230) if is_amber_active else QColor(0, 229, 255, 185 if hovered else 80)
        p.setPen(QPen(tick_c, 1.25))
        p.drawLine(QPointF(l, t + c), QPointF(l + c, t))

        p.setFont(self.font())
        p.setPen(fg)
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.text())
        p.end()


class HudHeaderBar(QWidget):
    """
    Barra superiore HUD con sfondo scuro semi-trasparente, linea inferiore ciano tenue,
    pannello centrale trapezoidale leggermente rialzato con angoli inferiori smussati a 45°,
    linee orizzontali ciano simmetriche e trattini obliqui (/// e \\\\\\) in ambra (#FF8C00).
    """

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedHeight(60)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self.setStyleSheet("background: transparent; border: none;")

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w = float(self.width())
        h = float(self.height())
        cx = w * 0.5
        base_y = h - 7.5
        bot_y = h - 1.5
        chamfer = bot_y - base_y  # angolo esatto 45° (dx == dy)
        trap_half = max(135.0, min(230.0, w * 0.22))

        x_l_out = cx - trap_half - chamfer
        x_l_in = cx - trap_half
        x_r_in = cx + trap_half
        x_r_out = cx + trap_half + chamfer

        # 1. Sfondo scuro semi-trasparente continuo dell'intera barra (evita fessure trasparenti sui pannelli laterali)
        full_bg = QLinearGradient(0.0, 0.0, 0.0, h)
        full_bg.setColorAt(0.0, QColor(4, 10, 17, 232))
        full_bg.setColorAt(0.82, QColor(6, 14, 23, 218))
        full_bg.setColorAt(1.0, QColor(3, 8, 14, 205))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(full_bg))
        p.drawRect(QRectF(0.0, 0.0, w, h))

        # 2. Pannello centrale trapezoidale leggermente rialzato sotto il titolo
        trap_poly = QPolygonF([
            QPointF(x_l_out - 4.0, 2.0),
            QPointF(x_r_out + 4.0, 2.0),
            QPointF(x_r_out, base_y),
            QPointF(x_r_in, bot_y),
            QPointF(x_l_in, bot_y),
            QPointF(x_l_out, base_y),
        ])
        trap_grad = QLinearGradient(0.0, 2.0, 0.0, bot_y)
        trap_grad.setColorAt(0.0, QColor(10, 22, 34, 215))
        trap_grad.setColorAt(0.85, QColor(7, 16, 26, 230))
        trap_grad.setColorAt(1.0, QColor(14, 28, 42, 235))
        p.setBrush(QBrush(trap_grad))
        p.drawPolygon(trap_poly)

        # Sottile riflesso superiore del pannello centrale
        p.setPen(QPen(QColor(0, 229, 255, 45), 1.0))
        p.drawLine(QPointF(x_l_out, 2.5), QPointF(x_r_out, 2.5))

        # 3. Linea di contorno inferiore continua in ciano tenue (#00E5FF bassa opacità)
        contour = QPainterPath(QPointF(0.0, base_y))
        contour.lineTo(QPointF(x_l_out, base_y))
        contour.lineTo(QPointF(x_l_in, bot_y))
        contour.lineTo(QPointF(x_r_in, bot_y))
        contour.lineTo(QPointF(x_r_out, base_y))
        contour.lineTo(QPointF(w, base_y))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(0, 229, 255, 78), 1.0))
        p.drawPath(contour)

        # Profilo centrale leggermente più luminoso sul trapezio inferiore
        center_edge = QPainterPath(QPointF(x_l_out, base_y))
        center_edge.lineTo(QPointF(x_l_in, bot_y))
        center_edge.lineTo(QPointF(x_r_in, bot_y))
        center_edge.lineTo(QPointF(x_r_out, base_y))
        p.setPen(QPen(QColor(0, 229, 255, 130), 1.15))
        p.drawPath(center_edge)

        # Sottile accento ambra centrato sulla base inferiore del trapezio
        accent_w = min(64.0, trap_half * 0.42)
        p.setPen(QPen(QColor(255, 140, 0, 175), 1.5))
        p.drawLine(QPointF(cx - accent_w * 0.5, bot_y), QPointF(cx + accent_w * 0.5, bot_y))

        # 4. Decorazioni simmetriche ai lati del trapezio:
        #    trattini obliqui ambra (/// a sinistra, \\\ a destra) + linee orizzontali ciano
        slash_h = 5.5
        slash_dx = 3.5
        slash_step = 5.5
        slash_y_top = base_y - slash_h + 0.5
        slash_y_bot = base_y + 0.5

        left_anchor = x_l_out - 10.0
        right_anchor = x_r_out + 10.0

        # Glow morbido dietro i trattini obliqui ambra
        for glow_w, glow_a in ((3.2, 55), (1.45, 220)):
            p.setPen(QPen(QColor(255, 140, 0, glow_a), glow_w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
            for i in range(3):
                # Sinistra: ///
                lx = left_anchor - i * slash_step
                p.drawLine(QPointF(lx + slash_dx, slash_y_top), QPointF(lx, slash_y_bot))
                # Destra: \\\
                rx = right_anchor + i * slash_step
                p.drawLine(QPointF(rx - slash_dx, slash_y_top), QPointF(rx, slash_y_bot))

        # Linee orizzontali sottili simmetriche in ciano tenue che proseguono verso i lati
        line_len = min(78.0, max(24.0, (x_l_out - 42.0) * 0.45))
        p.setPen(QPen(QColor(0, 229, 255, 95), 1.0))
        l_start = left_anchor - 2 * slash_step - 8.0
        r_start = right_anchor + 2 * slash_step + 8.0
        p.drawLine(QPointF(l_start, base_y - 2.5), QPointF(max(12.0, l_start - line_len), base_y - 2.5))
        p.drawLine(QPointF(r_start, base_y - 2.5), QPointF(min(w - 12.0, r_start + line_len), base_y - 2.5))

        p.end()


class HudFooterBar(QWidget):
    """
    Barra inferiore (Footer / Status Bar) sottile e pulita con sfondo scuro semi-trasparente
    e bordo superiore 1px in ciano semi-trasparente (#00E5FF).
    """

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedHeight(24)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self.setStyleSheet("background: transparent; border: none;")

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w = float(self.width())
        h = float(self.height())

        # Sfondo scuro semi-trasparente
        bg = QLinearGradient(0.0, 0.0, 0.0, h)
        bg.setColorAt(0.0, QColor(6, 13, 21, 220))
        bg.setColorAt(1.0, QColor(4, 9, 15, 232))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(bg))
        p.drawRect(QRectF(0.0, 0.0, w, h))

        # Bordo superiore 1px in ciano semi-trasparente (#00E5FF)
        p.setPen(QPen(QColor(0, 229, 255, 76), 1.0))
        p.drawLine(QPointF(0.0, 0.5), QPointF(w, 0.5))

        # Discreti accenti laterali in ambra sul bordo superiore
        p.setPen(QPen(QColor(255, 140, 0, 145), 1.25))
        p.drawLine(QPointF(10.0, 0.5), QPointF(30.0, 0.5))
        p.drawLine(QPointF(w - 42.0, 0.5), QPointF(w - 22.0, 0.5))

        p.end()


class HudBackgroundWidget(QWidget):
    """
    Contenitore centrale a schermo intero che estende i 3 stili di sfondo HUD
    (`opaque`, `translucent`, `transparent`) su tutta la schermata di O.C.T.A.V.I.A.,
    con griglia tecnica pre-renderizzata in cache, bagliori ambientali dual-accent
    e cornice perimetrale ciano/ambra.
    """

    def __init__(self, bg_style: str = "translucent", parent: QWidget | None = None):
        super().__init__(parent)
        self._bg_style = bg_style
        self._grid_cache: QPixmap | None = None
        self._grid_key: tuple[int, int, str] | None = None

        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self.setStyleSheet("background: transparent;")

    @property
    def bg_style(self) -> str:
        return self._bg_style

    def set_bg_style(self, style: str) -> None:
        if style not in ("opaque", "translucent", "transparent"):
            style = "transparent"
        self._bg_style = style
        self.update()

    def _get_grid(self, w: int, h: int, style: str) -> QPixmap:
        key = (w, h, style)
        if self._grid_cache is not None and self._grid_key == key:
            return self._grid_cache
        pm = QPixmap(max(1, w), max(1, h))
        pm.fill(Qt.GlobalColor.transparent)
        gp = QPainter(pm)
        dot_alpha = 52 if style == "opaque" else 42
        gp.setPen(QPen(QColor(0, 229, 255, dot_alpha), 1.0))
        step = 42
        for x in range(21, w, step):
            for y in range(21, h, step):
                gp.drawPoint(x, y)
        gp.end()
        self._grid_cache = pm
        self._grid_key = key
        return pm

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        if not p.isActive():
            return

        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            p.end()
            return

        style = self._bg_style
        if style == "transparent":
            # 100% trasparente sull'intera finestra (nessun residuo/ghosting)
            p.eraseRect(self.rect())
            p.end()
            return

        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.0, 0.0, float(w), float(h))

        # 1. Base cromatica estesa su tutta la schermata (Opaco o Traslucido)
        base_grad = QLinearGradient(0.0, 0.0, 0.0, float(h))
        if style == "opaque":
            base_grad.setColorAt(0.0, QColor(0, 6, 10, 255))
            base_grad.setColorAt(0.55, QColor(2, 10, 17, 255))
            base_grad.setColorAt(1.0, QColor(0, 6, 11, 255))
            cyan_a, amber_a, border_a = 20, 14, 72
        else:  # translucent
            base_grad.setColorAt(0.0, QColor(2, 10, 18, 138))
            base_grad.setColorAt(0.55, QColor(3, 12, 21, 148))
            base_grad.setColorAt(1.0, QColor(1, 8, 15, 160))
            cyan_a, amber_a, border_a = 18, 12, 92

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(base_grad))
        p.drawRect(rect)

        # 2. Leggeri bagliori ambientali dual-accent (ciano in alto, ambra in basso a destra)
        rad_top = QRadialGradient(w * 0.5, 0.0, max(w, h) * 0.65)
        rad_top.setColorAt(0.0, QColor(0, 229, 255, cyan_a))
        rad_top.setColorAt(1.0, QColor(0, 229, 255, 0))
        p.setBrush(QBrush(rad_top))
        p.drawRect(rect)

        rad_bot = QRadialGradient(w * 0.85, float(h), max(w, h) * 0.55)
        rad_bot.setColorAt(0.0, QColor(255, 140, 0, amber_a))
        rad_bot.setColorAt(1.0, QColor(255, 140, 0, 0))
        p.setBrush(QBrush(rad_bot))
        p.drawRect(rect)

        # 3. Griglia tecnica a punti estesa su tutta la finestra (cached QPixmap)
        p.drawPixmap(0, 0, self._get_grid(w, h, style))

        # 4. Cornice perimetrale 1px ciano + micro accenti angolari ambra
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(0, 229, 255, border_a), 1.0))
        p.drawRect(QRectF(0.5, 0.5, float(w) - 1.0, float(h) - 1.0))

        arm = 16.0
        p.setPen(QPen(QColor(255, 140, 0, 165), 1.5))
        p.drawLine(QPointF(0.5, 0.5), QPointF(arm, 0.5))
        p.drawLine(QPointF(0.5, 0.5), QPointF(0.5, arm))
        p.drawLine(QPointF(w - arm, h - 0.5), QPointF(w - 0.5, h - 0.5))
        p.drawLine(QPointF(w - 0.5, h - arm), QPointF(w - 0.5, h - 0.5))
        p.end()


__all__ = [
    "chamfered_polygon",
    "chamfered_path",
    "paint_chamfered_frame",
    "hud_input_qss",
    "hud_btn_qss",
    "ChamferedPanel",
    "ChamferedButton",
    "HeaderIconButton",
    "HudHeaderBar",
    "HudFooterBar",
    "HudBackgroundWidget",
]

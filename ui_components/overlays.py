"""
Overlay modali e finestre di dialogo interattive per l'interfaccia utente di Octavia.
"""
from __future__ import annotations
import json
import math
import threading
import time
from pathlib import Path
from PyQt6.QtCore import (QEasingCurve, QLineF, QObject, QPointF, QPoint, QPropertyAnimation, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal)
from PyQt6.QtGui import (QBrush, QColor, QConicalGradient, QFont, QFontDatabase, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient, QPixmap, QImage, QIcon)
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QFrame, QScrollArea, QSizePolicy, QProgressBar, QComboBox, QTreeWidget, QTreeWidgetItem, QTextEdit, QInputDialog, QMessageBox, QSplitter, QListWidget, QListWidgetItem, QStackedWidget)
from core.audio_devices import DEFAULT_LABEL, list_devices
from memory.config_manager import (
    get_input_device, get_output_device,
    save_input_device, save_output_device,
)
from ui_components.theme import (
    C, qcol, apply_ui_accent, current_palette, retheme_all_widgets,
    API_FILE, CONFIG_DIR, BASE_DIR, _read_full_config, DEFAULT_UI_COLOR, _OS,
    save_json_atomic,
)
from ui_components.hud_frames import (
    ChamferedPanel, ChamferedButton, paint_chamfered_frame, hud_input_qss, hud_btn_qss,
)

class _CameraPreview(ChamferedPanel):
    """Overlay fluttuante che mostra brevemente quanto acquisito dalla fotocamera."""

    _W, _H = 244, 188

    def __init__(self, parent=None):
        super().__init__(parent, chamfer=9.0, active=True, bg_alpha=236, border_alpha=95)
        self.setFixedWidth(self._W)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 7, 8, 8)
        lay.setSpacing(4)

        hdr = QHBoxLayout()
        title = QLabel(f"<span style='color:{C.AMBER_CORE};'>◈</span> <span style='color:{C.CYAN_STRUCT};'>INPUT VISIVO</span>")
        title.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        title.setStyleSheet("background: transparent; border: none;")
        hdr.addWidget(title)
        hdr.addStretch()
        close_btn = QPushButton("✕")
        close_btn.setFixedSize(16, 16)
        close_btn.setFont(QFont("Courier New", 8))
        close_btn.setStyleSheet(
            f"color: {C.TEXT_DIM}; background: transparent; border: none;"
        )
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.hide)
        hdr.addWidget(close_btn)
        lay.addLayout(hdr)

        self._img_lbl = QLabel()
        self._img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._img_lbl.setStyleSheet("background: transparent;")
        lay.addWidget(self._img_lbl)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

        self.hide()

    def show_frame(self, img_bytes: bytes) -> None:
        px = QPixmap()
        px.loadFromData(img_bytes)
        if not px.isNull():
            max_w = self._W - 12
            scaled = px.scaled(
                max_w, 160,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self._img_lbl.setPixmap(scaled)
            self._img_lbl.setFixedSize(scaled.width(), scaled.height())
            self.adjustSize()
        self.show()
        self.raise_()
        self._timer.start(6_000)   # chiusura automatica dopo 6 s


class SetupOverlay(ChamferedPanel):
    done = pyqtSignal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent, chamfer=11.0, active=True, bg_alpha=240, border_alpha=96)

        detected = {"darwin": "mac", "windows": "windows"}.get(
            _OS.lower(), "linux"
        )
        self._sel_os = detected

        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 22, 30, 22)
        layout.setSpacing(8)

        def _lbl(txt, font_size=9, bold=False, color=C.CYAN_STRUCT,
                 align=Qt.AlignmentFlag.AlignCenter):
            w = QLabel(txt)
            w.setAlignment(align)
            w.setFont(QFont("Courier New", font_size,
                            QFont.Weight.Bold if bold else QFont.Weight.Normal))
            w.setStyleSheet(f"color: {color}; background: transparent; border: none;")
            return w

        layout.addWidget(_lbl(f"<span style='color:{C.AMBER_CORE};'>◈</span> INIZIALIZZAZIONE RICHIESTA", 13, True))
        layout.addWidget(_lbl("Configura Octavia prima del primo avvio.", 9, color=C.CYAN_MUTED))
        layout.addSpacing(6)

        sep = QFrame(); sep.setFixedHeight(1)
        sep.setStyleSheet(f"background: {C.CYAN_BORDER}; border: none;"); layout.addWidget(sep)
        layout.addSpacing(4)

        layout.addWidget(_lbl("CHIAVE API GEMINI", 8, color=C.CYAN_MUTED,
                               align=Qt.AlignmentFlag.AlignLeft))
        self._key_input = QLineEdit()
        self._key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self._key_input.setPlaceholderText("AIza…")
        self._key_input.setFont(QFont("Courier New", 10))
        self._key_input.setFixedHeight(32)
        self._key_input.setStyleSheet(hud_input_qss())
        layout.addWidget(self._key_input)
        layout.addSpacing(12)

        sep2 = QFrame(); sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet(f"color: {C.BORDER};"); layout.addWidget(sep2)
        layout.addSpacing(4)

        layout.addWidget(_lbl("SISTEMA OPERATIVO", 8, color=C.TEXT_DIM,
                               align=Qt.AlignmentFlag.AlignLeft))
        det_name = {"windows": "Windows", "mac": "macOS", "linux": "Linux"}[detected]
        layout.addWidget(_lbl(f"Rilevato automaticamente: {det_name}", 8, color=C.ACC2,
                               align=Qt.AlignmentFlag.AlignLeft))

        os_row = QHBoxLayout(); os_row.setSpacing(6)
        self._os_btns: dict[str, QPushButton] = {}
        for key, label in [("windows","⊞  Windows"),("mac","  macOS"),("linux","🐧  Linux")]:
            btn = QPushButton(label)
            btn.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
            btn.setFixedHeight(32)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _, k=key: self._sel(k))
            os_row.addWidget(btn)
            self._os_btns[key] = btn
        layout.addLayout(os_row)
        self._sel(detected)
        layout.addSpacing(12)

        init_btn = QPushButton("▸  INIZIALIZZA SISTEMI")
        init_btn.setFont(QFont("Courier New", 10, QFont.Weight.Bold))
        init_btn.setFixedHeight(36)
        init_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        init_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.PRI};
                border: 1px solid {C.PRI_DIM}; border-radius: 3px;
            }}
            QPushButton:hover {{
                background: {C.PRI_GHO}; border: 1px solid {C.PRI};
            }}
        """)
        init_btn.clicked.connect(self._submit)
        layout.addWidget(init_btn)

    def _sel(self, key: str):
        self._sel_os = key
        pal = {"windows":(C.PRI,"#001a22"),"mac":(C.ACC2,"#1a1400"),"linux":(C.GREEN,"#001a0d")}
        for k, btn in self._os_btns.items():
            if k == key:
                fg, bg = pal[k]
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background: {fg}; color: {bg};
                        border: none; border-radius: 3px; font-weight: bold;
                    }}
                """)
            else:
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background: #000d12; color: {C.TEXT_DIM};
                        border: 1px solid {C.BORDER}; border-radius: 3px;
                    }}
                    QPushButton:hover {{ color: {C.TEXT}; border: 1px solid {C.BORDER_B}; }}
                """)

    def _submit(self):
        key = self._key_input.text().strip()
        if not key:
            self._key_input.setStyleSheet(
                self._key_input.styleSheet() +
                f" QLineEdit {{ border: 1px solid {C.RED}; }}"
            )
            return
        self.done.emit(key, self._sel_os)


class HueWheel(QWidget):
    """
    Selettore circolare di tonalità. L'utente trascina il cursore (piccolo cerchio bianco)
    lungo la ruota per scegliere tra TUTTE le tonalità. Il cerchio pieno al centro
    mostra un'anteprima in tempo reale del colore selezionato.
    """

    hue_picked    = pyqtSignal(str)   # durante il trascinamento (in tempo reale)
    hue_committed = pyqtSignal(str)   # al rilascio del cursore

    _RING = 16   # spessore dell'anello (px)

    def __init__(self, initial_hex: str = DEFAULT_UI_COLOR, size: int = 136, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hue  = 0.53
        self._drag = False
        self.set_color(initial_hex)

    # ── API ──────────────────────────────────────────────────────────────────
    def color(self) -> str:
        return QColor.fromHsvF(self._hue, 1.0, 1.0).name()

    def set_color(self, hex_str: str):
        c = QColor((hex_str or "").strip())
        if c.isValid() and c.hsvHueF() >= 0:
            self._hue = c.hsvHueF()
            self.update()

    # ── Funzioni di supporto geometrico ──────────────────────────────────────
    def _ring_rect(self) -> QRectF:
        m = self._RING / 2 + 3
        return QRectF(self.rect()).adjusted(m, m, -m, -m)

    def _hue_from_pos(self, pos: QPointF) -> float:
        c  = QRectF(self.rect()).center()
        dx = pos.x() - c.x()
        dy = c.y() - pos.y()          # l'asse y dello schermo scende — inverte rispetto all'asse matematico
        ang = math.atan2(dy, dx)      # [-π, π], in senso antiorario
        return (ang / (2 * math.pi)) % 1.0

    # ── Disegno ──────────────────────────────────────────────────────────────
    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect   = self._ring_rect()
        center = rect.center()

        grad = QConicalGradient(center, 0)
        for i in range(0, 361, 20):
            grad.setColorAt(i / 360.0, QColor.fromHsvF((i % 360) / 360.0, 1.0, 1.0))
        p.setPen(QPen(QBrush(grad), self._RING))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(rect)

        # cerchio centrale di anteprima
        preview = QColor.fromHsvF(self._hue, 1.0, 1.0)
        inner   = rect.adjusted(30, 30, -30, -30)
        p.setPen(QPen(qcol(C.BORDER_B), 1))
        p.setBrush(QBrush(preview))
        p.drawEllipse(inner)

        # cursore trascinabile
        r   = rect.width() / 2
        ang = self._hue * 2 * math.pi
        hx  = center.x() + r * math.cos(ang)
        hy  = center.y() - r * math.sin(ang)
        p.setPen(QPen(QColor("#00060a"), 2))
        p.setBrush(QBrush(QColor("#ffffff")))
        p.drawEllipse(QPointF(hx, hy), 7.5, 7.5)
        p.end()

    # ── Eventi mouse ─────────────────────────────────────────────────────────
    def mousePressEvent(self, e):
        self._drag = True
        self._hue  = self._hue_from_pos(e.position())
        self.update()
        self.hue_picked.emit(self.color())

    def mouseMoveEvent(self, e):
        if self._drag:
            self._hue = self._hue_from_pos(e.position())
            self.update()
            self.hue_picked.emit(self.color())

    def mouseReleaseEvent(self, e):
        if self._drag:
            self._drag = False
            self.hue_committed.emit(self.color())


class CustomizeOverlay(ChamferedPanel):
    """Overlay fluttuante — modifica nome dell'assistente, nome utente, colore dell'interfaccia e stile dello sfondo."""

    saved = pyqtSignal(str, str, str, str)   # nome_assistente, nome_utente, colore_ui, stile_sfondo
    _OW, _OH = 420, 620

    def __init__(self, assistant_name="Octavia", user_name="",
                 ui_color=DEFAULT_UI_COLOR, bg_style="", parent=None):
        super().__init__(parent, chamfer=11.0, active=True, bg_alpha=240, border_alpha=96)
        from memory.config_manager import (
            get_bg_style, BG_STYLE_TRANSLUCENT, BG_STYLE_OPAQUE, BG_STYLE_TRANSPARENT
        )
        self._sel_bg_style = bg_style or get_bg_style()
        main_lay = QVBoxLayout(self)
        main_lay.setContentsMargins(18, 14, 18, 14)
        main_lay.setSpacing(6)

        def _lbl(txt, fs=9, bold=False, color=C.CYAN_STRUCT, align=Qt.AlignmentFlag.AlignCenter):
            w = QLabel(txt); w.setAlignment(align)
            w.setFont(QFont("Courier New", fs,
                            QFont.Weight.Bold if bold else QFont.Weight.Normal))
            w.setStyleSheet(f"color: {color}; background: transparent; border: none;")
            return w

        _fs = hud_input_qss()

        main_lay.addWidget(_lbl(f"<span style='color:{C.AMBER_CORE};'>◈</span> PERSONALIZZA ASSISTENTE", 12, True))
        sep = QFrame(); sep.setFixedHeight(1)
        sep.setStyleSheet(f"background: {C.CYAN_BORDER}; border: none; margin: 2px 0;")
        main_lay.addWidget(sep)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet(f"""
            QScrollArea {{ background: transparent; border: none; }}
            QScrollBar:vertical {{
                background: transparent; width: 6px; border: none;
            }}
            QScrollBar::handle:vertical {{
                background: {C.BORDER}; border-radius: 3px; min-height: 20px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: {C.PRI_DIM};
            }}
        """)
        body_widget = QWidget()
        body_widget.setStyleSheet("background: transparent;")
        lay = QVBoxLayout(body_widget)
        lay.setContentsMargins(4, 2, 8, 2)
        lay.setSpacing(6)
        scroll.setWidget(body_widget)
        main_lay.addWidget(scroll, 1)

        lay.addWidget(_lbl("NOME ASSISTENTE", 8, color=C.TEXT_DIM,
                            align=Qt.AlignmentFlag.AlignLeft))
        self._name_input = QLineEdit(assistant_name)
        self._name_input.setFont(QFont("Courier New", 10))
        self._name_input.setFixedHeight(30)
        self._name_input.setStyleSheet(_fs)
        lay.addWidget(self._name_input)

        lay.addSpacing(2)
        lay.addWidget(_lbl("IL TUO NOME (lascia vuoto per rilevamento automatico)", 8,
                            color=C.TEXT_DIM, align=Qt.AlignmentFlag.AlignLeft))
        self._user_input = QLineEdit(user_name)
        self._user_input.setPlaceholderText("es. Alessandro (lascia vuoto per auto)")
        self._user_input.setFont(QFont("Courier New", 10))
        self._user_input.setFixedHeight(30)
        self._user_input.setStyleSheet(_fs)
        lay.addWidget(self._user_input)

        # ── Colore interfaccia — ruota dei colori ──────────────────────────────
        lay.addSpacing(2)
        clr_hdr = QHBoxLayout()
        clr_hdr.addWidget(_lbl("COLORE INTERFACCIA — trascina il cursore", 8,
                               color=C.TEXT_DIM, align=Qt.AlignmentFlag.AlignLeft))
        clr_hdr.addStretch()
        df_btn = QPushButton("DEFAULT")
        df_btn.setFixedSize(64, 20)
        df_btn.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        df_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        df_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 3px;
            }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        df_btn.clicked.connect(lambda: self._set_color(DEFAULT_UI_COLOR))
        clr_hdr.addWidget(df_btn)
        lay.addLayout(clr_hdr)

        self._initial_color = (ui_color or DEFAULT_UI_COLOR).strip().lower()
        self._sel_color     = self._initial_color
        self.on_preview     = None   # callable(hex) — anteprima in tempo reale; collegata da MainWindow

        self._wheel = HueWheel(self._sel_color, size=136)
        wheel_row = QHBoxLayout()
        wheel_row.addStretch(); wheel_row.addWidget(self._wheel); wheel_row.addStretch()
        lay.addLayout(wheel_row)
        self._wheel.hue_picked.connect(self._on_wheel_pick)
        self._wheel.hue_committed.connect(self._on_wheel_commit)

        self._hex_input = QLineEdit(self._sel_color)
        self._hex_input.setPlaceholderText("#00d4ff (colore esadecimale personalizzato)")
        self._hex_input.setFont(QFont("Courier New", 10))
        self._hex_input.setFixedHeight(28)
        self._hex_input.setStyleSheet(_fs)
        self._hex_input.textEdited.connect(self._on_hex_edited)
        lay.addWidget(self._hex_input)

        # ── Stile dello sfondo / trasparenza ────────────────────────────────────
        lay.addSpacing(3)
        lay.addWidget(_lbl("STILE SFONDO E TRASPARENZA", 8, color=C.TEXT_DIM,
                            align=Qt.AlignmentFlag.AlignLeft))
        bg_row = QHBoxLayout(); bg_row.setSpacing(6)
        self._bg_style_btns: dict[str, QPushButton] = {}
        for st_key, st_label, st_tip in [
            (BG_STYLE_OPAQUE, "⬛ OPACO", "Sfondo scuro solido (100% opacità)"),
            (BG_STYLE_TRANSLUCENT, "◽ TRASLUCIDO", "Sfondo in vetro cyber semi-trasparente"),
            (BG_STYLE_TRANSPARENT, "◌ TRASPARENTE", "Sfondo trasparente con nucleo olografico fluttuante"),
        ]:
            b = QPushButton(st_label)
            b.setCheckable(True)
            b.setFixedHeight(26)
            b.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(st_tip)
            b.clicked.connect(lambda _=False, s=st_key: self._on_bg_style_pick(s))
            self._bg_style_btns[st_key] = b
            bg_row.addWidget(b)
        lay.addLayout(bg_row)
        self._refresh_bg_style_btns()

        # ── Stile Timer Z.O.N.E. ─────────────────────────────────────────────
        from memory.config_manager import (
            ZONE_STYLE_CYBER, ZONE_STYLE_CLASSIC, get_zone_style
        )
        self._sel_zone_style = get_zone_style()
        lay.addSpacing(3)
        lay.addWidget(_lbl("STILE TIMER Z.O.N.E. (STUDIO)", 8, color=C.TEXT_DIM,
                            align=Qt.AlignmentFlag.AlignLeft))
        zone_row = QHBoxLayout(); zone_row.setSpacing(6)
        self._zone_style_btns: dict[str, QPushButton] = {}
        for z_key, z_label, z_tip in [
            (ZONE_STYLE_CYBER, "⚡ CYBER TASSELLI", "48 tasselli rettangolari con caricamento continuo orario da ore 12"),
            (ZONE_STYLE_CLASSIC, "🛡️ CLASSICO HUD", "Ottagono classico con sfondo HUD, linee continue e label protocollo"),
        ]:
            b = QPushButton(z_label)
            b.setCheckable(True)
            b.setFixedHeight(26)
            b.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(z_tip)
            b.clicked.connect(lambda _=False, s=z_key: self._on_zone_style_pick(s))
            self._zone_style_btns[z_key] = b
            zone_row.addWidget(b)
        lay.addLayout(zone_row)
        self._refresh_zone_style_btns()

        # ── Effetti grafici & visual ──────────────────────────────────────────
        lay.addSpacing(3)
        lay.addWidget(_lbl("EFFETTI GRAFICI & VISUAL", 8, color=C.TEXT_DIM, align=Qt.AlignmentFlag.AlignLeft))

        self._fx_toggles = {}
        fx_options = [
            ("fx_crt_scanlines", "Scanlines CRT sul Core"),
            ("fx_floating_particles", "Particelle di Dati Fluttuanti"),
            ("theme_time_mode", "Modalità Oraria Automatica (Stile JARVIS)"),
            ("theme_sys_alerts", "Allarmi di Sistema (CPU/RAM critica)"),
            ("fx_glass_shadows", "Ombre Glassmorphism Avanzate"),
            ("fx_circular_waveform", "Spettro Audio Circolare Radiale")
        ]

        # Carica lo stato attuale dalle impostazioni
        from memory.config_manager import (
            DEFAULT_VISUAL_SETTINGS, get_visual_settings, load_api_keys
        )
        try:
            cfg = get_visual_settings()
        except Exception:
            cfg = load_api_keys().get("visual_fx", DEFAULT_VISUAL_SETTINGS)

        for key, label in fx_options:
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setChecked(bool(cfg.get(key, True)))
            btn.setFixedHeight(26)
            btn.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _, b=btn, k=key: self._toggle_fx(b, k))
            self._fx_toggles[key] = btn
            lay.addWidget(btn)
            self._style_fx_btn(btn, btn.isChecked())

        lay.addStretch(1)

        sep_bot = QFrame(); sep_bot.setFrameShape(QFrame.Shape.HLine)
        sep_bot.setStyleSheet(f"color: {C.BORDER}; margin: 2px 0;")
        main_lay.addWidget(sep_bot)

        btn_row = QHBoxLayout(); btn_row.setSpacing(8)

        save_btn = ChamferedButton("▸ APPLICA MODIFICHE", self, chamfer=5.0, accent="amber")
        save_btn.setFixedHeight(32)
        save_btn.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        save_btn.clicked.connect(self._save)
        btn_row.addWidget(save_btn)

        cancel_btn = ChamferedButton("ANNULLA", self, chamfer=5.0, accent="cyan")
        cancel_btn.setFixedHeight(32)
        cancel_btn.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        cancel_btn.clicked.connect(self._cancel)
        btn_row.addWidget(cancel_btn)
        main_lay.addLayout(btn_row)

    # ── Flusso di gestione del colore ────────────────────────────────────────
    def _set_color(self, hx: str, update_wheel: bool = True, preview: bool = True):
        """Aggiorna il colore selezionato; casella esadecimale + ruota rimangono sincronizzate, il tema viene mostrato in anteprima dal vivo."""
        self._sel_color = hx.strip().lower()
        self._hex_input.blockSignals(True)
        self._hex_input.setText(self._sel_color)
        self._hex_input.blockSignals(False)
        if update_wheel:
            self._wheel.set_color(self._sel_color)
        if preview and self.on_preview:
            self.on_preview(self._sel_color)

    def _on_wheel_pick(self, hx: str):
        # Durante il trascinamento: aggiorna il campo hex, non applicare ancora il tema
        self._sel_color = hx
        self._hex_input.blockSignals(True)
        self._hex_input.setText(hx)
        self._hex_input.blockSignals(False)

    def _on_wheel_commit(self, hx: str):
        # Rilascio del cursore → anteprima dal vivo dell'intera interfaccia
        self._set_color(hx, update_wheel=False)

    def _on_hex_edited(self, text: str):
        t = text.strip().lower()
        if t.startswith("#") and len(t) == 7:
            try:
                int(t[1:], 16)
            except ValueError:
                return
            self._set_color(t, update_wheel=True, preview=True)

    def _cancel(self):
        # Se è stata applicata un'anteprima, ripristina il colore iniziale all'avvio
        if self.on_preview and self._sel_color != self._initial_color:
            self.on_preview(self._initial_color)
        self.hide()

    def _on_zone_style_pick(self, style: str):
        self._sel_zone_style = style
        self._refresh_zone_style_btns()

    def _refresh_zone_style_btns(self):
        for z_key, btn in getattr(self, "_zone_style_btns", {}).items():
            on = (z_key == getattr(self, "_sel_zone_style", "cyber_blocks"))
            btn.setChecked(on)
            btn.setStyleSheet(hud_btn_qss("amber" if on else "cyan"))

    def _on_bg_style_pick(self, style: str):
        self._sel_bg_style = style
        self._refresh_bg_style_btns()

    def _refresh_bg_style_btns(self):
        for s_key, btn in getattr(self, "_bg_style_btns", {}).items():
            on = (s_key == self._sel_bg_style)
            btn.setChecked(on)
            btn.setStyleSheet(hud_btn_qss("amber" if on else "cyan"))

    def _toggle_fx(self, btn: QPushButton, key: str):
        st = btn.isChecked()
        self._style_fx_btn(btn, st)

    def _style_fx_btn(self, btn: QPushButton, on: bool):
        btn.setStyleSheet(hud_btn_qss("amber" if on else "cyan", align_left=True))

    def _save(self):
        name = self._name_input.text().strip() or "Octavia"
        user = self._user_input.text().strip()
        if hasattr(self, "_fx_toggles"):
            visual_prefs = {k: b.isChecked() for k, b in self._fx_toggles.items()}
            # Salva visual_prefs nel file di configurazione
            try:
                from memory.config_manager import save_visual_settings, load_api_keys, _write_config_atomic
                save_visual_settings(visual_prefs)
                full_cfg = load_api_keys()
                full_cfg.pop("fx_dynamic_glow", None)
                full_cfg["visual_fx"] = visual_prefs
                _write_config_atomic(full_cfg)
            except Exception as e:
                print(f"[CustomizeOverlay] Errore salvataggio visual_fx: {e}")

        if hasattr(self, "_sel_zone_style"):
            try:
                from memory.config_manager import save_zone_style
                save_zone_style(self._sel_zone_style)
            except Exception as e:
                print(f"[SettingsOverlay] Errore salvataggio zone_style: {e}")

        self.saved.emit(name, user, self._sel_color or DEFAULT_UI_COLOR, self._sel_bg_style)
        self.hide()


class PluginManagerOverlay(ChamferedPanel):
    """Overlay fluttuante — elenca i plugin individuati con badge permessi, toggle ON/OFF e Hot-Reload."""

    _OW = 460
    reload_requested = pyqtSignal()
    plugin_toggled = pyqtSignal(str, bool)

    _PERM_COLORS: dict[str, str] = {
        "fs_read": "#00e5ff",
        "fs_write": "#ff8c00",
        "network": "#ffa500",
        "shell": "#ff3355",
        "ui": "#00ff88",
    }

    def __init__(self, plugins: list[dict], parent=None):
        super().__init__(parent, chamfer=11.0, active=True, bg_alpha=240, border_alpha=96)
        self.setFixedWidth(self._OW)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(6)

        hdr = QLabel(f"<span style='color:{C.AMBER_CORE};'>◈</span> <span style='color:{C.CYAN_STRUCT};'>GESTIONE PLUGIN &amp; PERMESSI</span>")
        hdr.setFont(QFont("Courier New", 11, QFont.Weight.Bold))
        hdr.setStyleSheet("background: transparent; border: none;")
        lay.addWidget(hdr)
        sep = QFrame(); sep.setFixedHeight(1)
        sep.setStyleSheet(f"background: {C.CYAN_BORDER}; border: none; margin: 2px 0;")
        lay.addWidget(sep)

        if not plugins:
            empty = QLabel("Nessun plugin trovato in /plugins.")
            empty.setFont(QFont("Courier New", 8))
            empty.setStyleSheet(f"color: {C.CYAN_MUTED}; background: transparent; border: none;")
            lay.addWidget(empty)

        for p in plugins:
            lay.addLayout(self._build_row(p))

        lay.addSpacing(6)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        reload_btn = ChamferedButton("♻ HOT-RELOAD", self, chamfer=5.0, accent="amber")
        reload_btn.setFixedHeight(30)
        reload_btn.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        reload_btn.clicked.connect(self.reload_requested.emit)
        btn_row.addWidget(reload_btn, stretch=1)

        close_btn = ChamferedButton("CHIUDI", self, chamfer=5.0, accent="cyan")
        close_btn.setFixedHeight(30)
        close_btn.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        close_btn.clicked.connect(self.hide)
        btn_row.addWidget(close_btn, stretch=1)
        lay.addLayout(btn_row)
        self.adjustSize()

    def _build_row(self, p: dict) -> QHBoxLayout:
        row = QHBoxLayout(); row.setSpacing(6)

        info_col = QVBoxLayout()
        info_col.setContentsMargins(0, 0, 0, 0)
        info_col.setSpacing(2)

        label_text = p["name"] if p["valid"] else f"{p['name']}  (⚠ {p['file']})"
        lbl = QLabel(label_text)
        lbl.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        lbl.setStyleSheet(f"color: {C.TEXT if p['valid'] else C.TEXT_DIM}; background: transparent;")
        lbl.setToolTip(p["description"] if p["valid"] else p["error"])
        lbl.setWordWrap(False)
        info_col.addWidget(lbl)

        perms = list(p.get("permissions") or [])
        if p.get("requires_confirm"):
            perms.append("confirm")
        if perms:
            badges_row = QHBoxLayout()
            badges_row.setContentsMargins(0, 0, 0, 0)
            badges_row.setSpacing(4)
            for perm in perms:
                col = self._PERM_COLORS.get(perm, "#ffaa00")
                tag_txt = "🔒 CONFIRM" if perm == "confirm" else perm.upper()
                badge = QLabel(tag_txt)
                badge.setFont(QFont("Courier New", 6, QFont.Weight.Bold))
                badge.setStyleSheet(
                    f"color: {col}; border: 1px solid {col}; border-radius: 3px; "
                    f"padding: 1px 4px; background: transparent;"
                )
                badges_row.addWidget(badge)
            badges_row.addStretch()
            info_col.addLayout(badges_row)

        row.addLayout(info_col, stretch=1)

        btn = QPushButton()
        btn.setFixedSize(72, 24)
        btn.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        if not p["valid"]:
            btn.setText("ERRORE")
            btn.setEnabled(False)
            btn.setStyleSheet(f"""
                QPushButton {{
                    background: transparent; color: {C.TEXT_DIM};
                    border: 1px solid {C.BORDER}; border-radius: 3px;
                }}
            """)
        else:
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._style_toggle(btn, p["enabled"])
            btn.clicked.connect(lambda _, name=p["name"], b=btn: self._toggle(name, b))
        row.addWidget(btn)
        return row

    def _style_toggle(self, btn: QPushButton, enabled: bool):
        if enabled:
            btn.setText("ON")
            btn.setStyleSheet(f"""
                QPushButton {{
                    background: #001a08; color: {C.GREEN};
                    border: 1px solid {C.GREEN_D}; border-radius: 3px;
                }}
                QPushButton:hover {{ background: #002010; }}
            """)
        else:
            btn.setText("OFF")
            btn.setStyleSheet(f"""
                QPushButton {{
                    background: transparent; color: {C.TEXT_DIM};
                    border: 1px solid {C.BORDER}; border-radius: 3px;
                }}
                QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
            """)

    def _toggle(self, name: str, btn: QPushButton):
        from memory.config_manager import get_plugin_enabled, save_plugin_enabled
        new_val = not get_plugin_enabled(name)
        save_plugin_enabled(name, new_val)
        self._style_toggle(btn, new_val)
        self.plugin_toggled.emit(name, new_val)


class _HudOverlay(ChamferedPanel):
    """Classe base per i pannelli fluttuanti posizionati manualmente sopra l'HUD con cornice smussata a 45°."""

    def __init__(self, parent=None, *, chamfer: float = 11.0, active: bool = True, bg_alpha: int = 240, border_alpha: int = 96):
        super().__init__(parent, chamfer=chamfer, active=active, bg_alpha=bg_alpha, border_alpha=border_alpha)

    def hideEvent(self, e):
        p = self.parentWidget()
        if p is not None:
            p.update(self.geometry())
        super().hideEvent(e)

    def closeEvent(self, e):
        p = self.parentWidget()
        if p is not None:
            p.update(self.geometry())
        super().closeEvent(e)


class ConfirmBanner(_HudOverlay):
    """Il controllo di sicurezza a protezione di un'azione irreversibile."""

    answered = pyqtSignal(bool)
    _OW = 430

    def __init__(self, title: str, detail: str, parent=None):
        super().__init__(parent, chamfer=10.0, active=True, bg_alpha=244, border_alpha=125)
        self.setFixedWidth(self._OW)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(8)

        hdr = QLabel(f"<span style='color:{C.EMBER_RED};'>⚠</span> <span style='color:{C.AMBER_BRIGHT};'>CONFERMA OPERAZIONE</span>")
        hdr.setFont(QFont("Courier New", 11, QFont.Weight.Bold))
        hdr.setStyleSheet("background: transparent; border: none;")
        lay.addWidget(hdr)

        ttl = QLabel(title)
        ttl.setWordWrap(True)
        ttl.setFont(QFont("Courier New", 10, QFont.Weight.Bold))
        ttl.setStyleSheet("color: #f2f7fa; background: transparent; border: none;")
        lay.addWidget(ttl)

        if detail:
            dtl = QLabel(detail)
            dtl.setWordWrap(True)
            dtl.setFont(QFont("Courier New", 8))
            dtl.setStyleSheet(f"color: {C.CYAN_MUTED}; background: transparent; border: none;")
            lay.addWidget(dtl)

        row = QHBoxLayout(); row.setSpacing(8)

        yes = ChamferedButton("▸ CONFERMA", self, chamfer=5.0, accent="danger")
        yes.setFixedHeight(32)
        yes.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        yes.clicked.connect(lambda: self.answered.emit(True))
        row.addWidget(yes)

        no = ChamferedButton("ANNULLA", self, chamfer=5.0, accent="cyan")
        no.setFixedHeight(32)
        no.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        no.clicked.connect(lambda: self.answered.emit(False))
        row.addWidget(no)
        lay.addLayout(row)

        no.setDefault(True)
        no.setFocus()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.75, 0.75, max(1.0, self.width() - 1.5), max(1.0, self.height() - 1.5))
        paint_chamfered_frame(
            p, rect, chamfer=10.0, active=True, bg_alpha=244, border_alpha=155,
            border_color=QColor(255, 140, 0), tick_color=QColor(255, 51, 85),
        )
        p.end()


class AudioDeviceOverlay(_HudOverlay):
    """Consente di scegliere quale microfono Octavia ascolta e quali altoparlanti utilizza."""

    picked = pyqtSignal()
    _OW = 460

    def __init__(self, parent=None):
        super().__init__(parent, chamfer=11.0, active=True, bg_alpha=240, border_alpha=96)
        from core.audio_devices import list_devices, DEFAULT_LABEL
        from memory.config_manager import get_input_device, get_output_device

        self.setFixedWidth(self._OW)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(6)

        hdr = QLabel(f"<span style='color:{C.AMBER_CORE};'>◈</span> <span style='color:{C.CYAN_STRUCT};'>DISPOSITIVI AUDIO</span>")
        hdr.setFont(QFont("Courier New", 12, QFont.Weight.Bold))
        hdr.setStyleSheet("background: transparent; border: none;")
        lay.addWidget(hdr)

        sep = QFrame(); sep.setFixedHeight(1)
        sep.setStyleSheet(f"background: {C.CYAN_BORDER}; border: none; margin: 2px 0;")
        lay.addWidget(sep)

        _combo_css = hud_input_qss()

        def _row(label: str, kind: str, current: str) -> QComboBox:
            cap = QLabel(label)
            cap.setFont(QFont("Courier New", 8))
            cap.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
            lay.addWidget(cap)

            box = QComboBox()
            box.setFont(QFont("Courier New", 9))
            box.setFixedHeight(30)
            box.setStyleSheet(_combo_css)
            # L'elenco proviene da una cache riscaldata su un thread in background
            # all'avvio, quindi l'apertura di questo pannello non blocca mai il thread Qt sulle
            # API audio dell'host.
            box.addItem(DEFAULT_LABEL, "")
            for name in list_devices(kind):
                box.addItem(name, name)
            idx = box.findData(current) if current else 0
            box.setCurrentIndex(idx if idx >= 0 else 0)
            if current and idx < 0:
                # Il dispositivo salvato non è attualmente collegato. Viene mostrato comunque anziché
                # reimpostare silenziosamente la scelta dell'utente su quella predefinita.
                box.addItem(f"{current}  (non connesso)", current)
                box.setCurrentIndex(box.count() - 1)
            lay.addWidget(box)
            return box

        self._in_box  = _row("MICROFONO — con cui Octavia ti ascolta",
                             "input", get_input_device())
        lay.addSpacing(4)
        self._out_box = _row("ALTOPARLANTI — con cui Octavia parla",
                             "output", get_output_device())

        note = QLabel("L'applicazione riavvia la sessione. La conversazione viene mantenuta.")
        note.setWordWrap(True)
        note.setFont(QFont("Courier New", 7))
        note.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        lay.addSpacing(6)
        lay.addWidget(note)

        row = QHBoxLayout(); row.setSpacing(8)
        ok = QPushButton("▸  APPLICA")
        ok.setFixedHeight(32)
        ok.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        ok.setCursor(Qt.CursorShape.PointingHandCursor)
        ok.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {C.PRI};
                border: 1px solid {C.PRI_DIM}; border-radius: 3px; }}
            QPushButton:hover {{ background: {C.PRI_GHO}; border-color: {C.PRI}; }}
        """)
        ok.clicked.connect(self._apply)
        row.addWidget(ok)

        cancel = QPushButton("CHIUDI")
        cancel.setFixedHeight(32)
        cancel.setFont(QFont("Courier New", 9))
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 3px; }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        cancel.clicked.connect(self.hide)
        row.addWidget(cancel)
        lay.addLayout(row)

    def _apply(self):
        from memory.config_manager import (
            get_input_device, get_output_device,
            save_input_device, save_output_device,
        )
        new_in  = self._in_box.currentData()  or ""
        new_out = self._out_box.currentData() or ""
        changed = (new_in != get_input_device()) or (new_out != get_output_device())
        save_input_device(new_in)
        save_output_device(new_out)
        self.hide()
        # Ricostruisce la sessione solo se qualcosa è effettivamente cambiato — un Applica senza modifiche
        # non deve comportare una riconnessione.
        if changed:
            self.picked.emit()


class VaultMemoryPanel(QWidget):
    """
    Pannello Vault in stile Desktop Olografico / Cyber-Grid:
    - Icone vettoriali trasparenti e futuristiche generate in tempo reale.
    - Testo pulito sotto l'icona, senza riquadri rigidi attorno agli elementi.
    - Editor integrato coerente con la palette di Octavia.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        from memory.config_manager import get_base_dir
        self.vault_path = (get_base_dir() / "memory" / "vault").resolve()
        self.current_dir = self.vault_path
        self.current_file_path: Path | None = None
        self.init_ui()

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # Barra di navigazione superiore in stile terminale
        nav_layout = QHBoxLayout()
        nav_layout.setSpacing(6)

        self.back_btn = QPushButton("◀ INDIETRO")
        self.back_btn.setFont(QFont(C.FONT_FAMILY, 7, QFont.Weight.Bold))
        self.back_btn.setFixedHeight(26)
        self.back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_btn.setStyleSheet(self._button_style())
        self.back_btn.clicked.connect(self.go_back)
        nav_layout.addWidget(self.back_btn)

        self.path_lbl = QLabel("VAULT:\\")
        self.path_lbl.setFont(QFont(C.FONT_FAMILY, 8, QFont.Weight.Bold))
        self.path_lbl.setStyleSheet(f"color: {C.PRIMARY}; background: transparent;")
        nav_layout.addWidget(self.path_lbl, stretch=1)

        self.links_btn = QPushButton("🔗 LINK")
        self.links_btn.setFont(QFont(C.FONT_FAMILY, 7, QFont.Weight.Bold))
        self.links_btn.setFixedHeight(26)
        self.links_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.links_btn.setStyleSheet(self._button_style())
        self.links_btn.clicked.connect(self.toggle_links_view)
        nav_layout.addWidget(self.links_btn)

        open_pc_btn = QPushButton("📂 APRI NEL PC")
        open_pc_btn.setFont(QFont(C.FONT_FAMILY, 7, QFont.Weight.Bold))
        open_pc_btn.setFixedHeight(26)
        open_pc_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_pc_btn.setStyleSheet(self._button_style())
        open_pc_btn.clicked.connect(self._open_in_explorer)
        nav_layout.addWidget(open_pc_btn)
        
        layout.addLayout(nav_layout)

        # StackedWidget per alternare la griglia desktop e l'editor di testo
        self.stack = QStackedWidget()
        self.stack.setStyleSheet("background: transparent;")

        # --- VISTA 1: Griglia Olografica Senza Riquadri ---
        self.grid_widget = QListWidget()
        self.grid_widget.setViewMode(QListWidget.ViewMode.IconMode)
        self.grid_widget.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.grid_widget.setIconSize(QSize(48, 48))
        self.grid_widget.setGridSize(QSize(110, 110))
        self.grid_widget.setSpacing(8)
        self.grid_widget.setUniformItemSizes(True)
        self.grid_widget.setFixedHeight(270)
        # Rimuoviamo completamente i bordi e i riquadri degli elementi, lasciando solo l'effetto olografico
        self.grid_widget.setStyleSheet(f"""
            QListWidget {{
                background-color: {C.DARK};
                border: 1px solid {C.BORDER};
                border-radius: 6px;
                padding: 12px;
            }}
            QListWidget::item {{
                background-color: transparent;
                border: none;
                border-radius: 4px;
                padding: 4px;
                color: {C.TEXT};
                font-family: "{C.FONT_FAMILY}";
                font-size: 8pt;
                font-weight: bold;
                text-align: center;
            }}
            QListWidget::item:selected {{
                background-color: {C.PRI_GHO};
                color: {C.PRIMARY};
                border: 1px solid {C.PRIMARY_DIM if hasattr(C, 'PRIMARY_DIM') else C.BORDER_B};
            }}
            QListWidget::item:hover {{
                background-color: {C.HOVER};
            }}
            QScrollBar:vertical {{
                background: {C.BG};
                width: 6px;
                border: none;
            }}
            QScrollBar::handle:vertical {{
                background: {C.BORDER_B};
                border-radius: 3px;
                min-height: 20px;
            }}
        """)
        self.grid_widget.itemDoubleClicked.connect(self.on_item_double_clicked)
        self.stack.addWidget(self.grid_widget)

        # --- VISTA 2: Editor di Testo Integrato ---
        editor_container = QWidget()
        editor_container.setStyleSheet("background: transparent;")
        editor_layout = QVBoxLayout(editor_container)
        editor_layout.setContentsMargins(0, 0, 0, 0)
        editor_layout.setSpacing(6)

        self.text_editor = QTextEdit()
        self.text_editor.setFixedHeight(230)
        self.text_editor.setFont(QFont(C.FONT_FAMILY, 9))
        self.text_editor.setStyleSheet(f"""
            QTextEdit {{
                background-color: {C.DARK};
                color: {C.TEXT};
                border: 1px solid {C.BORDER};
                border-radius: 6px;
                padding: 10px;
                selection-background-color: {C.HOVER};
            }}
            QTextEdit:focus {{
                border-color: {C.PRIMARY};
            }}
            QScrollBar:vertical {{
                background: {C.BG};
                width: 6px;
                border: none;
            }}
            QScrollBar::handle:vertical {{
                background: {C.BORDER_B};
                border-radius: 3px;
                min-height: 20px;
            }}
        """)
        editor_layout.addWidget(self.text_editor)

        editor_btn_row = QHBoxLayout()
        editor_btn_row.setSpacing(6)
        
        close_file_btn = QPushButton("✖ CHIUDI FILE")
        close_file_btn.setFont(QFont(C.FONT_FAMILY, 8, QFont.Weight.Bold))
        close_file_btn.setFixedHeight(28)
        close_file_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_file_btn.setStyleSheet(self._button_style())
        close_file_btn.clicked.connect(lambda: self.stack.setCurrentIndex(0))
        editor_btn_row.addWidget(close_file_btn)

        editor_btn_row.addStretch()

        self.save_file_btn = QPushButton("💾 SALVA MODIFICHE")
        self.save_file_btn.setFont(QFont(C.FONT_FAMILY, 8, QFont.Weight.Bold))
        self.save_file_btn.setFixedHeight(28)
        self.save_file_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_file_btn.setStyleSheet(self._button_style())
        self.save_file_btn.clicked.connect(self.save_current_file)
        editor_btn_row.addWidget(self.save_file_btn)

        editor_layout.addLayout(editor_btn_row)
        self.stack.addWidget(editor_container)

        # --- VISTA 3: Second Brain — Link Archiviati (WhatsApp + Android Share) ---
        links_container = QWidget()
        links_container.setStyleSheet("background: transparent;")
        links_layout = QVBoxLayout(links_container)
        links_layout.setContentsMargins(0, 0, 0, 0)
        links_layout.setSpacing(6)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)
        self.links_cat_combo = QComboBox()
        self.links_cat_combo.setFixedHeight(26)
        self.links_cat_combo.setFont(QFont(C.FONT_FAMILY, 8))
        self.links_cat_combo.addItem("Tutte le categorie")
        self.links_cat_combo.currentTextChanged.connect(self._render_links_list)
        filter_row.addWidget(self.links_cat_combo, stretch=1)

        self.links_search = QLineEdit()
        self.links_search.setPlaceholderText("Filtra URL o contesto...")
        self.links_search.setFixedHeight(26)
        self.links_search.setFont(QFont(C.FONT_FAMILY, 8))
        self.links_search.textChanged.connect(self._render_links_list)
        filter_row.addWidget(self.links_search, stretch=2)

        refresh_links_btn = QPushButton("🔄")
        refresh_links_btn.setFixedSize(28, 26)
        refresh_links_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh_links_btn.setStyleSheet(self._button_style())
        refresh_links_btn.clicked.connect(self.load_archived_links)
        filter_row.addWidget(refresh_links_btn)
        links_layout.addLayout(filter_row)

        self.links_list = QListWidget()
        self.links_list.setFixedHeight(205)
        self.links_list.setStyleSheet(f"""
            QListWidget {{
                background-color: {C.DARK};
                color: {C.TEXT};
                border: 1px solid {C.BORDER};
                border-radius: 6px;
                padding: 4px;
                font-family: "{C.FONT_FAMILY}";
                font-size: 8pt;
            }}
            QListWidget::item {{ padding: 4px 6px; border-radius: 4px; }}
            QListWidget::item:selected {{ background-color: {C.PRI_GHO}; color: {C.PRIMARY}; }}
            QListWidget::item:hover {{ background-color: {C.HOVER}; }}
        """)
        self.links_list.itemDoubleClicked.connect(self._open_selected_link)
        links_layout.addWidget(self.links_list)

        links_btn_row = QHBoxLayout()
        back_vault_btn = QPushButton("◀ TORNA AL VAULT")
        back_vault_btn.setFont(QFont(C.FONT_FAMILY, 7, QFont.Weight.Bold))
        back_vault_btn.setFixedHeight(26)
        back_vault_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        back_vault_btn.setStyleSheet(self._button_style())
        back_vault_btn.clicked.connect(lambda: self.stack.setCurrentIndex(0))
        links_btn_row.addWidget(back_vault_btn)

        links_btn_row.addStretch()

        open_link_btn = QPushButton("🌐 APRI NEL BROWSER")
        open_link_btn.setFont(QFont(C.FONT_FAMILY, 7, QFont.Weight.Bold))
        open_link_btn.setFixedHeight(26)
        open_link_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_link_btn.setStyleSheet(self._button_style())
        open_link_btn.clicked.connect(self._open_selected_link)
        links_btn_row.addWidget(open_link_btn)
        links_layout.addLayout(links_btn_row)

        self._links_archive_data: dict[str, list[dict]] = {}
        self.stack.addWidget(links_container)

        layout.addWidget(self.stack)
        self.load_folder(self.vault_path)

    def toggle_links_view(self) -> None:
        if self.stack.currentIndex() == 2:
            self.stack.setCurrentIndex(0)
        else:
            self.load_archived_links()
            self.stack.setCurrentIndex(2)

    def load_archived_links(self) -> None:
        archive_file = self.vault_path / "links" / "archivio_link.json"
        data: dict[str, list[dict]] = {}
        if archive_file.exists():
            try:
                loaded = json.loads(archive_file.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    data = loaded
            except Exception:
                data = {}
        self._links_archive_data = data
        prev_cat = self.links_cat_combo.currentText()
        self.links_cat_combo.blockSignals(True)
        self.links_cat_combo.clear()
        self.links_cat_combo.addItem("Tutte le categorie")
        for cat in sorted(data.keys()):
            self.links_cat_combo.addItem(cat)
        idx = self.links_cat_combo.findText(prev_cat)
        self.links_cat_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.links_cat_combo.blockSignals(False)
        self._render_links_list()

    def _render_links_list(self) -> None:
        self.links_list.clear()
        sel_cat = self.links_cat_combo.currentText()
        query = (self.links_search.text() or "").strip().lower()
        for cat, entries in sorted(self._links_archive_data.items()):
            if sel_cat and sel_cat != "Tutte le categorie" and cat != sel_cat:
                continue
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                url = str(entry.get("url") or "").strip()
                dom = str(entry.get("dominio") or "").strip()
                ctx = str(entry.get("contesto") or "").strip()
                if query and query not in f"{cat} {url} {dom} {ctx}".lower():
                    continue
                label = f"[{cat}] {dom or url} — {url}"
                it = QListWidgetItem(label)
                it.setData(Qt.ItemDataRole.UserRole, url)
                if ctx:
                    it.setToolTip(ctx)
                self.links_list.addItem(it)

    def _open_selected_link(self, item=None) -> None:
        cur = item if isinstance(item, QListWidgetItem) else self.links_list.currentItem()
        if cur is None:
            return
        url = str(cur.data(Qt.ItemDataRole.UserRole) or "").strip()
        if url.startswith(("http://", "https://")):
            import webbrowser
            webbrowser.open(url)

    def _button_style(self):
        return f"""
            QPushButton {{
                background-color: {C.CARD_ALT};
                color: {C.TEXT_ON_DARK};
                border: 1px solid {C.BORDER};
                border-radius: 4px;
                padding: 4px 12px;
                font-family: "{C.FONT_FAMILY}";
            }}
            QPushButton:hover {{
                background-color: {C.HOVER};
                border-color: {C.PRIMARY};
                color: {C.PRIMARY};
            }}
        """

    def _generate_cyber_icon(self, is_folder: bool) -> QPixmap:
        """Genera al volo un'icona vettoriale trasparente in stile huds/cyberpunk."""
        pixmap = QPixmap(48, 48)
        pixmap.fill(Qt.GlobalColor.transparent)
        p = QPainter(pixmap)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        pri_color = QColor(C.PRIMARY)
        acc_color = QColor(C.ACC) if hasattr(C, 'ACC') else QColor("#ff6b00")

        if is_folder:
            # Disegna una cartella olografica geometrica futuristica
            p.setPen(QPen(pri_color, 1.5))
            p.setBrush(QBrush(QColor(pri_color.red(), pri_color.green(), pri_color.blue(), 30)))
            # Corpo cartella
            p.drawRoundedRect(QRectF(4, 14, 40, 28), 3, 3)
            # Linguetta superiore cartella
            p.drawRect(QRectF(8, 8, 16, 8))
            # Dettaglio luminoso centrale
            p.setPen(QPen(acc_color, 1))
            p.drawLine(14, 26, 34, 26)
        else:
            # Disegna un documento / file Markdown olografico
            p.setPen(QPen(pri_color, 1.5))
            p.setBrush(QBrush(QColor(pri_color.red(), pri_color.green(), pri_color.blue(), 20)))
            # Contorno foglio
            p.drawRoundedRect(QRectF(10, 4, 28, 40), 3, 3)
            # Linee di testo simulate all'interno del file
            p.setPen(QPen(acc_color, 1.5))
            p.drawLine(16, 14, 32, 14)
            p.drawLine(16, 22, 32, 22)
            p.drawLine(16, 30, 26, 30)

        p.end()
        return pixmap

    def load_folder(self, folder_path: Path):
        """Carica il contenuto della cartella nella griglia con schede e pulsante X di eliminazione."""
        self.current_dir = folder_path
        self.grid_widget.clear()
        
        try:
            rel_path = folder_path.relative_to(self.vault_path.parent) if folder_path != self.vault_path.parent else Path("vault")
            self.path_lbl.setText(f"VAULT:\\{rel_path}")
        except Exception:
            self.path_lbl.setText(f"VAULT:\\{folder_path.name}")
        self.back_btn.setEnabled(folder_path != self.vault_path)

        if not folder_path.exists():
            folder_path.mkdir(parents=True, exist_ok=True)

        try:
            for item in sorted(folder_path.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
                if item.name.startswith("."):
                    continue
                
                list_item = QListWidgetItem()
                if item.is_dir():
                    icon = self._generate_cyber_icon(is_folder=True)
                    list_item.setIcon(QIcon(icon))
                    list_item.setText(f"{item.name.upper()}\n[ CARTELLA ]")
                    list_item.setData(Qt.ItemDataRole.UserRole, str(item))
                    self.grid_widget.addItem(list_item)
                elif item.suffix.lower() == ".md":
                    # Per ogni file .md, creiamo un widget personalizzato con il nome e la "X" di chiusura
                    card = QFrame()
                    card.setCursor(Qt.CursorShape.PointingHandCursor)
                    card.setStyleSheet(f"""
                        QFrame {{
                            background-color: {C.CARD};
                            border: 1px solid {C.BORDER};
                            border-radius: 6px;
                            padding: 4px;
                        }}
                        QFrame:hover {{
                            border-color: {C.PRIMARY};
                            background-color: {C.HOVER};
                        }}
                    """)
                    card_lay = QHBoxLayout(card)
                    card_lay.setContentsMargins(6, 4, 6, 4)
                    card_lay.setSpacing(6)
                    
                    # Etichetta nome file
                    lbl = QLabel(f"📄 {item.stem.upper()}")
                    lbl.setFont(QFont(C.FONT_FAMILY, 8, QFont.Weight.Bold))
                    lbl.setStyleSheet(f"color: {C.TEXT}; background: transparent; border: none;")
                    card_lay.addWidget(lbl, stretch=1)
                    
                    # Pulsante X per eliminare rapidamente il ricordo/file
                    del_btn = QPushButton("✕")
                    del_btn.setFixedSize(20, 20)
                    del_btn.setFont(QFont(C.FONT_FAMILY, 8, QFont.Weight.Bold))
                    del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                    del_btn.setToolTip("Elimina questo ricordo")
                    del_btn.setStyleSheet(f"""
                        QPushButton {{
                            background: transparent;
                            color: {C.TEXT_DIM};
                            border: 1px solid {C.BORDER};
                            border-radius: 3px;
                        }}
                        QPushButton:hover {{
                            background: {C.RED if hasattr(C, 'RED') else '#ff3355'};
                            color: #ffffff;
                            border-color: {C.RED if hasattr(C, 'RED') else '#ff3355'};
                        }}
                    """)
                    del_btn.clicked.connect(lambda _, p=item: self.delete_memory_file(p))
                    card_lay.addWidget(del_btn)
                    
                    # Doppio clic sulla card per aprire il file nell'editor
                    card.mouseDoubleClickEvent = lambda _, p=item: self._open_file_by_path(p)

                    list_item.setSizeHint(card.sizeHint())
                    list_item.setData(Qt.ItemDataRole.UserRole, str(item))
                    self.grid_widget.addItem(list_item)
                    self.grid_widget.setItemWidget(list_item, card)

        except Exception as e:
            print(f"Errore caricamento cartella Vault: {e}")

    def delete_memory_file(self, file_path: Path):
        """Elimina il file di memoria selezionato previa conferma esplicita."""
        try:
            if file_path.exists() and file_path.suffix.lower() == ".md":
                from PyQt6.QtWidgets import QMessageBox
                reply = QMessageBox.question(
                    self,
                    "Conferma eliminazione",
                    f"Eliminare definitivamente il file '{file_path.name}' dal Vault?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if reply != QMessageBox.StandardButton.Yes:
                    return
                file_path.unlink()  # Cancella il file dal disco
                self.load_folder(self.current_dir)  # Aggiorna la vista
        except Exception as e:
            print(f"Errore durante l'eliminazione del file: {e}")

    def _open_file_by_path(self, path: Path):
        """Apre il file Markdown nell'editor di testo integrato."""
        self.current_file_path = path
        try:
            content = path.read_text(encoding="utf-8")
            self.text_editor.setPlainText(content)
            self.stack.setCurrentIndex(1)
            try:
                rel = path.relative_to(self.vault_path.parent)
                self.path_lbl.setText(f"MODIFICA: {rel}")
            except Exception:
                self.path_lbl.setText(f"MODIFICA: {path.name}")
        except Exception as e:
            print(f"Errore apertura file: {e}")

    def on_item_double_clicked(self, item: QListWidgetItem):
        """Apre la cartella o l'editor di testo per il file selezionato."""
        path_str = item.data(Qt.ItemDataRole.UserRole)
        if not path_str:
            return
        
        path = Path(path_str)
        if path.is_dir():
            self.load_folder(path)
        elif path.is_file() and path.suffix.lower() == ".md":
            self._open_file_by_path(path)

    def go_back(self):
        """Torna alla cartella superiore."""
        if self.current_dir != self.vault_path:
            self.load_folder(self.current_dir.parent)

    def save_current_file(self):
        """Salva le modifiche manuali sul file .md corrente."""
        if hasattr(self, "current_file_path") and self.current_file_path:
            try:
                new_content = self.text_editor.toPlainText()
                self.current_file_path.write_text(new_content, encoding="utf-8")
                self.path_lbl.setText(f"✔ SALVATO: {self.current_file_path.name}")
            except Exception as e:
                print(f"Errore salvataggio file: {e}")

    def _open_in_explorer(self):
        """Apre la cartella corrente in Esplora Risorse del sistema operativo."""
        target = self.current_dir if (self.current_dir and self.current_dir.exists()) else self.vault_path
        try:
            import os, subprocess
            if os.name == "nt":
                os.startfile(str(target))
            else:
                subprocess.Popen(["xdg-open", str(target)])
        except Exception as e:
            print(f"Errore apertura cartella: {e}")



class MemoryOverlay(_HudOverlay):
    """Tutto ciò che Octavia ha memorizzato su di te e quando lo ha appreso.

    La memoria era in precedenza un archivio di 2200 caratteri che eliminava le voci più vecchie
    quando si riempiva, notificandolo solo su stdout. Il limite è stato rimosso; questo pannello è
    la seconda metà di quel cambiamento — una memoria che non puoi ispezionare è una memoria di cui non
    puoi fidarti, ed 'elimina' deve essere un'operazione che l'utente può compiere."""

    _OW = 600

    def __init__(self, parent=None):
        super().__init__(parent, chamfer=11.0, active=True, bg_alpha=242, border_alpha=96)
        self.setFixedWidth(self._OW)
        self._current_tab = "long_term"

        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(20, 16, 20, 16)
        self._lay.setSpacing(5)
        self._rebuild()

    def _set_tab(self, tab: str):
        self._current_tab = tab
        self._rebuild()

    def _clear_layout(self):
        """Rimuove ogni elemento dal layout e lo stacca dall'albero dei widget
        in questa chiamata.

        deleteLater() da solo non basta: accoda la distruzione al passaggio
        successivo dell'event-loop, e fino ad allora le vecchie righe restano figlie di
        questo widget e vengono ancora disegnate — causando la sovrapposizione del vecchio
        pannello sul nuovo. setParent(None) le rimuove dall'albero immediatamente;
        deleteLater() provvede poi a liberarle in sicurezza."""
        while self._lay.count():
            item = self._lay.takeAt(0)
            w = item.widget()
            if w is not None:
                # hide() ne interrompe il disegno in questo frame; deleteLater() lo libera
                # in sicurezza subito dopo. Anche setParent(None) ne fermerebbe il disegno,
                # ma trasformerebbe momentaneamente il widget in una finestra di primo livello
                # nell'intervallo tra le due chiamate, cosa da evitare
                # all'interno di un gestore di clic.
                w.hide()
                w.deleteLater()
                continue
            sub = item.layout()
            if sub is not None:
                while sub.count():
                    si = sub.takeAt(0)
                    sw = si.widget()
                    if sw is not None:
                        sw.hide()
                        sw.deleteLater()
                sub.deleteLater()

    def _settle(self, before):
        """Ridimensiona il pannello in base al suo contenuto, lo ricentra e ridisegna l'area
        coperta dalla dimensione precedente.

        Il ridimensionamento deve avvenire qui anziché alla fine di _rebuild
        poiché a quel punto Qt non ha ancora rifinito i componenti figli appena creati,
        per cui il suggerimento di dimensione risulterebbe quello del layout vuoto. Misurato: una
        prima chiamata adjustSize() restituiva 32 px per un pannello il cui contenuto ne richiedeva 155,
        mentre una seconda chiamata — dopo che gli stessi widget erano passati per l'event
        loop — restituiva 155. Viene quindi eseguito due volte: una subito, e una al turno
        successivo, da _rebuild.

        Il ricentramento e il ridisegno sono necessari perché l'overlay viene posizionato
        manualmente e non appartiene ad alcun layout: rimpicciolirlo lo lascerebbe fuori centro
        e lascerebbe i suoi vecchi pixel a schermo, poiché nulla notifica al genitore che
        quell'area è cambiata. Il ridisegno deve coprire l'unione del vecchio e del nuovo
        rettangolo."""
        self._lay.invalidate()
        self._lay.activate()
        self.updateGeometry()
        self.adjustSize()

        p = self.parentWidget()
        if p is None:
            self.update()
            return
        self.move(max(0, (p.width()  - self.width())  // 2),
                  max(0, (p.height() - self.height()) // 2))
        p.update(before.united(self.geometry()))
        self.update()

    def _rebuild(self):
        before = self.geometry()
        self._clear_layout()

        hdr = QLabel(f"<span style='color:{C.AMBER_CORE};'>◈</span> <span style='color:{C.CYAN_STRUCT};'>MEMORIA DI OCTAVIA</span>")
        hdr.setFont(QFont("Courier New", 12, QFont.Weight.Bold))
        hdr.setStyleSheet("background: transparent; border: none;")
        self._lay.addWidget(hdr)

        sep = QFrame(); sep.setFixedHeight(1)
        sep.setStyleSheet(f"background: {C.CYAN_BORDER}; border: none; margin: 2px 0;")
        self._lay.addWidget(sep)

        # Selettore Tab (Long-Term vs Vault)
        tabs_lay = QHBoxLayout(); tabs_lay.setSpacing(6)
        
        tab_lt = QPushButton("🧠  LONG-TERM (JSON)")
        tab_lt.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        tab_lt.setFixedHeight(26)
        tab_lt.setCursor(Qt.CursorShape.PointingHandCursor)
        tab_lt.setStyleSheet(hud_btn_qss("amber" if self._current_tab == "long_term" else "cyan"))
        tab_lt.clicked.connect(lambda: self._set_tab("long_term"))
        tabs_lay.addWidget(tab_lt)

        tab_v = QPushButton("📁  VAULT GERARCHICO")
        tab_v.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        tab_v.setFixedHeight(26)
        tab_v.setCursor(Qt.CursorShape.PointingHandCursor)
        tab_v.setStyleSheet(hud_btn_qss("amber" if self._current_tab == "vault" else "cyan"))
        tab_v.clicked.connect(lambda: self._set_tab("vault"))
        tabs_lay.addWidget(tab_v)
        
        self._lay.addLayout(tabs_lay)

        if self._current_tab == "vault":
            vault_panel = VaultMemoryPanel(self)
            self._lay.addWidget(vault_panel)
            close = QPushButton("CHIUDI")
            close.setFixedHeight(30)
            close.setFont(QFont("Courier New", 9))
            close.setCursor(Qt.CursorShape.PointingHandCursor)
            close.setStyleSheet(f"""
                QPushButton {{ background: transparent; color: {C.TEXT_MED};
                    border: 1px solid {C.BORDER}; border-radius: 3px; }}
                QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
            """)
            close.clicked.connect(self.hide)
            self._lay.addWidget(close)
            self._settle(before)
            QTimer.singleShot(0, lambda g=before: self._settle(g))
            return

        from memory.memory_manager import all_entries_for_ui

        rows = all_entries_for_ui()

        cap = QLabel(f"{len(rows)} informazioni salvate — più recenti in alto. "
                     f"Nessun dato viene inviato all'esterno; risiedono in "
                     f"memory/long_term.json su questo computer.")
        cap.setWordWrap(True)
        cap.setFont(QFont("Courier New", 7))
        cap.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        self._lay.addWidget(cap)

        if not rows:
            empty = QLabel("Nessun elemento memorizzato.")
            empty.setFont(QFont("Courier New", 9))
            empty.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
            self._lay.addWidget(empty)
        else:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFixedHeight(min(420, 34 * len(rows) + 10))
            scroll.setStyleSheet(
                f"QScrollArea {{ border: 1px solid {C.BORDER}; border-radius: 3px; "
                f"background: transparent; }}"
            )
            inner = QWidget()
            ilay  = QVBoxLayout(inner)
            ilay.setContentsMargins(6, 6, 6, 6)
            ilay.setSpacing(3)

            for r in rows:
                line = QHBoxLayout(); line.setSpacing(6)
                txt = QLabel(f"<b>{r['key'].replace('_', ' ')}</b> "
                             f"<span style='color:{C.TEXT_MED}'>— {r['value']}</span>")
                txt.setWordWrap(True)
                txt.setFont(QFont("Courier New", 8))
                txt.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
                line.addWidget(txt, 1)

                meta = QLabel(f"{r['category'][:4]} · {r['updated'] or '—'}")
                meta.setFont(QFont("Courier New", 7))
                meta.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
                line.addWidget(meta)

                rm = QPushButton("✕")
                rm.setFixedSize(20, 20)
                rm.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
                rm.setCursor(Qt.CursorShape.PointingHandCursor)
                rm.setToolTip("Dimentica questo")
                rm.setStyleSheet(f"""
                    QPushButton {{ background: transparent; color: {C.TEXT_DIM};
                        border: 1px solid {C.BORDER}; border-radius: 3px; }}
                    QPushButton:hover {{ color: {C.RED}; border-color: {C.RED}; }}
                """)
                rm.clicked.connect(
                    lambda _=False, c=r["category"], k=r["key"]: self._forget(c, k))
                line.addWidget(rm)

                holder = QWidget()
                holder.setLayout(line)
                ilay.addWidget(holder)

            ilay.addStretch()
            scroll.setWidget(inner)
            self._lay.addWidget(scroll)

        close = QPushButton("CHIUDI")
        close.setFixedHeight(30)
        close.setFont(QFont("Courier New", 9))
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 3px; }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        close.clicked.connect(self.hide)
        self._lay.addWidget(close)

        self._settle(before)
        # …e di nuovo una volta che Qt ha rifinito i nuovi elementi figli, poiché il suggerimento
        # di dimensione non è definitivo fino a quel momento. Innocuo se il primo passaggio
        # era già corretto: _settle è idempotente.
        QTimer.singleShot(0, lambda g=before: self._settle(g))

    def _forget(self, category: str, key: str):
        from memory.memory_manager import forget
        forget(key, category)
        # Ricostruisce al turno SUCCESSIVO dell'event-loop, non all'interno di questo gestore di clic.
        # La ricostruzione distrugge lo stesso pulsante ✕ che ha emesso questo segnale, e
        # Qt può dover accedere all'oggetto mittente dopo il ritorno di uno slot; distruggerlo
        # durante l'emissione può lasciare un widget parzialmente attivo a schermo.
        QTimer.singleShot(0, self._rebuild)


class ClipboardPanel(ChamferedPanel):
    """Pannello fluttuante mostrato quando viene copiato del testo — offre azioni rapide di Octavia."""

    action_requested = pyqtSignal(str)
    _W, _H = 326, 112

    def __init__(self, parent=None):
        super().__init__(parent, chamfer=9.0, active=True, bg_alpha=240, border_alpha=95)
        self.setFixedWidth(self._W)
        self._clip_text = ""

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 9)
        lay.setSpacing(5)

        hdr = QHBoxLayout(); hdr.setSpacing(4)
        icon_lbl = QLabel(f"<span style='color:{C.AMBER_CORE};'>◈</span> <span style='color:{C.CYAN_STRUCT};'>TESTO COPIATO RILEVATO</span>")
        icon_lbl.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        icon_lbl.setStyleSheet("background: transparent; border: none;")
        hdr.addWidget(icon_lbl); hdr.addStretch()
        x_btn = QPushButton("✕")
        x_btn.setFixedSize(16, 16)
        x_btn.setFont(QFont("Courier New", 8))
        x_btn.setStyleSheet(f"color: {C.CYAN_MUTED}; background: transparent; border: none;")
        x_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        x_btn.clicked.connect(self.hide)
        hdr.addWidget(x_btn)
        lay.addLayout(hdr)

        self._preview = QLabel()
        self._preview.setFont(QFont("Courier New", 8))
        self._preview.setStyleSheet(f"""
            color: #f2f7fa; background: rgba(4, 11, 18, 225);
            border: 1px solid {C.CYAN_BORDER}; border-left: 2px solid {C.AMBER_CORE};
            border-radius: 0px; padding: 4px 6px;
        """)
        self._preview.setWordWrap(False)
        self._preview.setFixedHeight(28)
        lay.addWidget(self._preview)

        btn_row = QHBoxLayout(); btn_row.setSpacing(4)
        _bs = hud_btn_qss("cyan")
        for label, cmd_fmt in [
            ("TRADUCI",  "Traduci questo testo in italiano: {text}"),
            ("RIASSUMI", "Riassumi questo testo in italiano: {text}"),
            ("SPIEGA",   "Spiega questo concetto in italiano: {text}"),
            ("CORREGGI", "Correggi la grammatica e l'ortografia in italiano: {text}"),
        ]:
            b = QPushButton(label)
            b.setFixedHeight(22)
            b.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(_bs)
            b.clicked.connect(lambda _, c=cmd_fmt: self._trigger(c))
            btn_row.addWidget(b)
        lay.addLayout(btn_row)

        self._dismiss_timer = QTimer(self)
        self._dismiss_timer.setSingleShot(True)
        self._dismiss_timer.timeout.connect(self.hide)
        self.hide()

    def _trigger(self, cmd_fmt: str):
        if self._clip_text:
            self.action_requested.emit(cmd_fmt.format(text=self._clip_text[:800]))
        self.hide()

    def show_clipboard(self, text: str):
        self._clip_text = text
        preview = text[:58].replace('\n', ' ')
        if len(text) > 58:
            preview += "…"
        self._preview.setText(f'"{preview}"')
        self.show(); self.raise_()
        self._dismiss_timer.start(8000)


class PluginSettingsOverlay(ChamferedPanel):
    """Overlay fluttuante — visualizza i moduli di configurazione per ogni plugin."""

    _test_done = pyqtSignal(str, bool, str)   # namespace, ok, messaggio
    _OW = 460

    def __init__(self, sections: list[dict], parent=None):
        super().__init__(parent, chamfer=11.0, active=True, bg_alpha=240, border_alpha=96)
        self._sections = sections or []
        self._widgets: dict[tuple, object] = {}    # (namespace, chiave) -> widget di input
        self._types:   dict[tuple, str]    = {}     # (namespace, chiave) -> tipo di campo
        self._status_labels: dict[str, QLabel] = {} # namespace -> QLabel di stato
        self._test_done.connect(self._on_test_done)

        self._fs = hud_input_qss()

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 16, 22, 16)
        root.setSpacing(8)

        root.addWidget(self._lbl(f"<span style='color:{C.AMBER_CORE};'>◈</span> <span style='color:{C.CYAN_STRUCT};'>IMPOSTAZIONI PLUGIN</span>", 12, True))
        sep = QFrame(); sep.setFixedHeight(1)
        sep.setStyleSheet(f"background: {C.CYAN_BORDER}; border: none; margin: 2px 0;")
        root.addWidget(sep)

        if not self._sections:
            root.addWidget(self._lbl(
                "Nessun plugin configurabile installato.\nI plugin con opzioni personalizzate appariranno qui.", 9, color=C.TEXT_DIM))
        else:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setStyleSheet("QScrollArea { background: transparent; }")
            inner = QWidget()
            inner.setStyleSheet("background: transparent;")
            form = QVBoxLayout(inner)
            form.setContentsMargins(0, 0, 6, 0)
            form.setSpacing(6)
            for sec in self._sections:
                self._build_section(form, sec)
            form.addStretch(1)
            scroll.setWidget(inner)
            root.addWidget(scroll, 1)

        # ── Pulsanti inferiori ───────────────────────────────────────────────
        btn_row = QHBoxLayout(); btn_row.setSpacing(8)
        if self._sections:
            save_btn = QPushButton("▸  SALVA")
            save_btn.setFixedHeight(34)
            save_btn.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
            save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            save_btn.setStyleSheet(f"""
                QPushButton {{ background: transparent; color: {C.PRI};
                    border: 1px solid {C.PRI_DIM}; border-radius: 3px; }}
                QPushButton:hover {{ background: {C.PRI_GHO}; border: 1px solid {C.PRI}; }}
            """)
            save_btn.clicked.connect(self._save_all)
            btn_row.addWidget(save_btn)

        close_btn = QPushButton("CHIUDI")
        close_btn.setFixedHeight(34)
        close_btn.setFont(QFont("Courier New", 9))
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 3px; }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        close_btn.clicked.connect(self.hide)
        btn_row.addWidget(close_btn)
        root.addLayout(btn_row)

    # ── Funzioni di supporto ─────────────────────────────────────────────────
    def _lbl(self, txt, fs=9, bold=False, color=C.PRI,
             align=Qt.AlignmentFlag.AlignLeft):
        w = QLabel(txt); w.setAlignment(align); w.setWordWrap(True)
        w.setFont(QFont("Courier New", fs,
                        QFont.Weight.Bold if bold else QFont.Weight.Normal))
        w.setStyleSheet(f"color: {color}; background: transparent;")
        return w

    def _build_section(self, form: QVBoxLayout, sec: dict):
        ns     = sec.get("namespace") or sec.get("plugin") or "plugin"
        title  = sec.get("title") or ns
        fields = sec.get("fields") or []
        values = sec.get("values") or {}

        form.addSpacing(4)
        form.addWidget(self._lbl(title, 10, True, C.PRI))

        for field in fields:
            if not isinstance(field, dict) or not field.get("key"):
                continue
            key   = field["key"]
            ftype = (field.get("type") or "text").lower()
            label = field.get("label") or key
            default = field.get("default")
            stored  = values.get(key, default)

            form.addWidget(self._lbl(label.upper(), 8, color=C.TEXT_DIM))

            if ftype == "choice":
                w = QComboBox()
                w.addItems([str(o) for o in field.get("options", [])])
                w.setFont(QFont("Courier New", 9))
                w.setFixedHeight(30)
                w.setStyleSheet(
                    f"QComboBox {{ background: #000d12; color: {C.TEXT}; "
                    f"border: 1px solid {C.BORDER}; border-radius: 3px; padding: 2px 8px; }}"
                    f"QComboBox QAbstractItemView {{ background: #000d12; color: {C.TEXT}; "
                    f"selection-background-color: {C.PRI_GHO}; }}")
                if stored is not None:
                    w.setCurrentText(str(stored))
            elif ftype == "toggle":
                w = QPushButton()
                w.setCheckable(True)
                w.setChecked(bool(stored))
                w.setFixedHeight(28)
                w.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
                w.setCursor(Qt.CursorShape.PointingHandCursor)
                self._style_toggle(w)
                w.toggled.connect(lambda _=False, b=w: self._style_toggle(b))
            else:  # testo / password
                w = QLineEdit("" if stored is None else str(stored))
                w.setFont(QFont("Courier New", 10))
                w.setFixedHeight(30)
                w.setStyleSheet(self._fs)
                if field.get("placeholder"):
                    w.setPlaceholderText(str(field["placeholder"]))
                if ftype == "password":
                    w.setEchoMode(QLineEdit.EchoMode.Password)

            self._widgets[(ns, key)] = w
            self._types[(ns, key)]   = ftype
            form.addWidget(w)

        # pulsante di azione opzionale test/connessione + riga di stato
        action = sec.get("action")
        if isinstance(action, dict) and callable(action.get("run")):
            form.addSpacing(2)
            ab = QPushButton(str(action.get("label") or "TEST"))
            ab.setFixedHeight(30)
            ab.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
            ab.setCursor(Qt.CursorShape.PointingHandCursor)
            ab.setStyleSheet(f"""
                QPushButton {{ background: #00091a; color: {C.PRI};
                    border: 1px solid {C.PRI_DIM}; border-radius: 3px; }}
                QPushButton:hover {{ background: {C.PRI_GHO}; border-color: {C.PRI}; }}
            """)
            ab.clicked.connect(lambda _=False, n=ns: self._run_action(n))
            form.addWidget(ab)

        status = self._lbl("", 8, color=C.TEXT_DIM)
        self._status_labels[ns] = status
        form.addWidget(status)

        line = QFrame(); line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet(f"color: {C.BORDER}; margin: 4px 0;")
        form.addWidget(line)

    def _style_toggle(self, btn: QPushButton):
        on = btn.isChecked()
        btn.setText("ON" if on else "OFF")
        if on:
            btn.setStyleSheet(f"QPushButton {{ background: {C.PRI_GHO}; color: {C.PRI}; "
                              f"border: 1px solid {C.PRI}; border-radius: 3px; }}")
        else:
            btn.setStyleSheet(f"QPushButton {{ background: transparent; color: {C.TEXT_MED}; "
                              f"border: 1px solid {C.BORDER}; border-radius: 3px; }}")

    # ── Dati ─────────────────────────────────────────────────────────────────
    def _gather(self, ns: str) -> dict:
        out = {}
        for (n, key), w in self._widgets.items():
            if n != ns:
                continue
            t = self._types.get((n, key), "text")
            if t == "choice":
                out[key] = w.currentText()
            elif t == "toggle":
                out[key] = w.isChecked()
            else:
                out[key] = w.text().strip()
        return out

    def _save_ns(self, ns: str):
        from memory.config_manager import save_plugin_config
        save_plugin_config(ns, self._gather(ns))

    def _save_all(self):
        for sec in self._sections:
            ns = sec.get("namespace") or sec.get("plugin")
            if ns:
                self._save_ns(ns)
                lbl = self._status_labels.get(ns)
                if lbl:
                    lbl.setText("Saved ✓")
                    lbl.setStyleSheet(f"color: {C.PRI}; background: transparent;")

    def _run_action(self, ns: str):
        sec = next((s for s in self._sections
                    if (s.get("namespace") or s.get("plugin")) == ns), None)
        if not sec:
            return
        run_fn = (sec.get("action") or {}).get("run")
        if not callable(run_fn):
            return
        self._save_ns(ns)                 # memorizza quanto digitato dall'utente prima del test
        values = self._gather(ns)
        lbl = self._status_labels.get(ns)
        if lbl:
            lbl.setText("Testing…")
            lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")

        def worker():
            try:
                res = run_fn(values)
                if isinstance(res, tuple) and len(res) == 2:
                    ok, msg = bool(res[0]), str(res[1])
                else:
                    ok, msg = bool(res), str(res)
            except Exception as e:
                ok, msg = False, str(e)
            self._test_done.emit(ns, ok, msg)

        threading.Thread(target=worker, daemon=True).start()

    def _on_test_done(self, ns: str, ok: bool, msg: str):
        lbl = self._status_labels.get(ns)
        if not lbl:
            return
        lbl.setText(msg)
        color = C.PRI if ok else "#ff6b6b"
        lbl.setStyleSheet(f"color: {color}; background: transparent;")


class RemoteKeyOverlay(ChamferedPanel):
    """
    Overlay HUD 'Configurazione Remota & App Mobile':
    - QR Code Smart (JSON con local_url, tailscale_url e pin persistente)
    - PIN di Pairing persistente (mostra/nascondi occhio, Copia PIN, Modifica, Rigenera PIN)
    - Indirizzo LAN + Copia
    - Indirizzo Remoto Tailscale rilevato in background senza bloccare il thread UI + Copia
    """

    closed = pyqtSignal()
    _net_info_ready = pyqtSignal(dict)

    _OW, _OH = 460, 560

    def __init__(
        self,
        url: str,
        key: str,
        auto_login_url: str = "",
        manual_url: str = "",
        expiry_secs: int = 600,
        parent=None,
        *,
        tailscale_url: str | None = None,
        remote_info_provider=None,
        on_pin_changed=None,
    ):
        super().__init__(parent, chamfer=12.0, active=True, bg_alpha=242, border_alpha=98)
        self._expiry = time.time() + expiry_secs
        self._on_new_key = None
        self._on_pin_changed = on_pin_changed
        self._remote_info_provider = remote_info_provider
        self._auto_login_url = auto_login_url
        self._local_url = url or manual_url or ""
        self._manual_url = manual_url or url or ""
        self._tailscale_url: str | None = tailscale_url
        self._pin = str(key or "").strip().upper()
        self._pin_visible = False

        self._net_info_ready.connect(self._apply_remote_info)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 15, 20, 15)
        lay.setSpacing(8)

        def _lbl(txt, fs=9, bold=False, color=C.CYAN_STRUCT, align=Qt.AlignmentFlag.AlignCenter):
            w = QLabel(txt)
            w.setAlignment(align)
            w.setFont(QFont("Courier New", fs, QFont.Weight.Bold if bold else QFont.Weight.Normal))
            w.setStyleSheet(f"color: {color}; background: transparent; border: none;")
            w.setWordWrap(True)
            return w

        def _mini_btn(txt: str, accent: str = "cyan") -> QPushButton:
            b = QPushButton(txt)
            b.setFixedHeight(26)
            b.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            mode = "amber" if accent in ("amber", C.ACC, C.ACC2, C.AMBER_CORE) else ("green" if accent in ("green", C.GREEN) else "cyan")
            b.setStyleSheet(hud_btn_qss(mode))
            return b

        lay.addWidget(_lbl(f"<span style='color:{C.AMBER_CORE};'>◈</span> <span style='color:{C.CYAN_STRUCT};'>CONTROLLO REMOTO &amp; APP MOBILE</span>", 11, True))
        sep = QFrame()
        sep.setFixedHeight(1)
        sep.setStyleSheet(f"background: {C.CYAN_BORDER}; border: none; margin: 1px 0;")
        lay.addWidget(sep)

        # ── QR Code Smart (JSON: local_url, tailscale_url, pin) ──────────────
        self._qr_label = QLabel()
        self._qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._qr_label.setFixedSize(164, 164)
        self._qr_label.setStyleSheet(f"background: white; border: 2px solid {C.AMBER_CORE}; border-radius: 0px; padding: 4px;")
        qr_row = QHBoxLayout()
        qr_row.addStretch()
        qr_row.addWidget(self._qr_label)
        qr_row.addStretch()
        lay.addLayout(qr_row)

        lay.addWidget(
            _lbl(
                "QR Code Smart (LAN + Tailscale + PIN) per Octavia Remote Android",
                7,
                color=C.CYAN_MUTED,
            )
        )

        # ── Box PIN di Pairing Persistente ───────────────────────────────────
        pin_box = ChamferedPanel(self, chamfer=7.0, active=False, bg_alpha=195, border_alpha=72)
        pin_lay = QVBoxLayout(pin_box)
        pin_lay.setContentsMargins(10, 8, 10, 8)
        pin_lay.setSpacing(6)
        pin_lay.addWidget(_lbl("PIN DI PAIRING (PERSISTENTE)", 7, True, C.AMBER_BRIGHT, Qt.AlignmentFlag.AlignLeft))

        pin_row = QHBoxLayout()
        pin_row.setSpacing(6)
        self._pin_input = QLineEdit(self._pin)
        self._pin_input.setReadOnly(True)
        self._pin_input.setEchoMode(QLineEdit.EchoMode.Password)
        self._pin_input.setFont(QFont("Courier New", 12, QFont.Weight.Bold))
        self._pin_input.setStyleSheet(
            f"QLineEdit {{ background: rgba(4, 11, 18, 230); color: {C.AMBER_BRIGHT}; "
            f"border: 1px solid {C.CYAN_BORDER}; border-radius: 0px; padding: 3px 8px; letter-spacing: 3px; }}"
        )
        pin_row.addWidget(self._pin_input, stretch=1)

        self._btn_toggle_pin = _mini_btn("👁")
        self._btn_toggle_pin.setToolTip("Mostra / Nascondi PIN")
        self._btn_toggle_pin.clicked.connect(self._toggle_pin_visibility)
        pin_row.addWidget(self._btn_toggle_pin)

        self._btn_copy_pin = _mini_btn("Copia PIN", "green")
        self._btn_copy_pin.clicked.connect(lambda: self._copy_text(self._pin, "PIN copiato negli appunti"))
        pin_row.addWidget(self._btn_copy_pin)
        pin_lay.addLayout(pin_row)

        pin_actions = QHBoxLayout()
        pin_actions.setSpacing(6)
        self._btn_edit_pin = _mini_btn("✎ Modifica PIN", "cyan")
        self._btn_edit_pin.clicked.connect(self._edit_pin_dialog)
        pin_actions.addWidget(self._btn_edit_pin)

        self._btn_regen_pin = _mini_btn("↻ Rigenera PIN", "amber")
        self._btn_regen_pin.clicked.connect(self._regenerate_pin)
        pin_actions.addWidget(self._btn_regen_pin)
        pin_lay.addLayout(pin_actions)

        # Alias retrocompatibile per eventuali test/caller
        self._key_lbl = self._pin_input
        lay.addWidget(pin_box)

        # ── Box Indirizzi di Rete (LAN + Tailscale) ──────────────────────────
        net_box = ChamferedPanel(self, chamfer=7.0, active=False, bg_alpha=195, border_alpha=72)
        net_lay = QVBoxLayout(net_box)
        net_lay.setContentsMargins(10, 8, 10, 8)
        net_lay.setSpacing(6)

        # Indirizzo LAN
        lan_row = QHBoxLayout()
        lan_row.setSpacing(6)
        lan_col = QVBoxLayout()
        lan_col.setSpacing(1)
        lan_col.addWidget(_lbl("INDIRIZZO LAN", 7, True, C.CYAN_STRUCT, Qt.AlignmentFlag.AlignLeft))
        self._url_lbl = _lbl(self._local_url or "Rilevamento...", 8, False, "#f2f7fa", Qt.AlignmentFlag.AlignLeft)
        self._url_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lan_col.addWidget(self._url_lbl)
        lan_row.addLayout(lan_col, stretch=1)
        self._btn_copy_lan = _mini_btn("Copia", "cyan")
        self._btn_copy_lan.clicked.connect(lambda: self._copy_text(self._local_url, "Indirizzo LAN copiato"))
        lan_row.addWidget(self._btn_copy_lan)
        net_lay.addLayout(lan_row)

        # Indirizzo Remoto (Tailscale)
        ts_row = QHBoxLayout()
        ts_row.setSpacing(6)
        ts_col = QVBoxLayout()
        ts_col.setSpacing(1)
        ts_col.addWidget(_lbl("INDIRIZZO REMOTO (TAILSCALE)", 7, True, C.AMBER_BRIGHT, Qt.AlignmentFlag.AlignLeft))
        self._tailscale_lbl = _lbl("Rilevamento interfacce di rete...", 8, False, C.CYAN_MUTED, Qt.AlignmentFlag.AlignLeft)
        self._tailscale_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ts_col.addWidget(self._tailscale_lbl)
        ts_row.addLayout(ts_col, stretch=1)
        self._btn_copy_tailscale = _mini_btn("Copia", "amber")
        self._btn_copy_tailscale.setEnabled(False)
        self._btn_copy_tailscale.clicked.connect(
            lambda: self._copy_text(self._tailscale_url or "", "Indirizzo Tailscale copiato")
        )
        ts_row.addWidget(self._btn_copy_tailscale)
        net_lay.addLayout(ts_row)

        lay.addWidget(net_box)

        # Feedback stato / connessione
        self._timer_lbl = _lbl("PIN attivo • pronto per il pairing", 7, False, C.CYAN_MUTED)
        lay.addWidget(self._timer_lbl)

        # Pulsanti inferiori
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        refresh_net_btn = ChamferedButton("⟳ AGGIORNA RETE", self, chamfer=5.0, accent="amber")
        refresh_net_btn.setFixedHeight(30)
        refresh_net_btn.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        refresh_net_btn.clicked.connect(self._refresh_network_async)
        btn_row.addWidget(refresh_net_btn)

        close_btn = ChamferedButton("CHIUDI", self, chamfer=5.0, accent="cyan")
        close_btn.setFixedHeight(30)
        close_btn.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        close_btn.clicked.connect(self._do_close)
        btn_row.addWidget(close_btn)
        lay.addLayout(btn_row)

        self._refresh_tailscale_label()
        self._update_smart_qr()

        # Rilevamento asincrono interfacce di rete (zero blocchi sul thread grafico Qt)
        if tailscale_url is None or remote_info_provider is not None:
            self._refresh_network_async()

    def set_new_key_callback(self, fn) -> None:
        self._on_new_key = fn

    def build_smart_qr_payload(self) -> str:
        """Costruisce il payload JSON Smart QR contenente local_url, tailscale_url e pin."""
        return json.dumps(
            {
                "local_url": self._local_url or self._manual_url,
                "tailscale_url": self._tailscale_url,
                "pin": self._pin,
            },
            separators=(",", ":"),
        )

    def _update_smart_qr(self) -> None:
        self._update_qr(self.build_smart_qr_payload())

    def _refresh_tailscale_label(self) -> None:
        if self._tailscale_url:
            self._tailscale_lbl.setText(self._tailscale_url)
            self._tailscale_lbl.setStyleSheet("color: #d8b4fe; background: transparent;")
            self._btn_copy_tailscale.setEnabled(True)
        else:
            self._tailscale_lbl.setText("Tailscale non rilevato")
            self._tailscale_lbl.setStyleSheet("color: #ffaa00; background: transparent;")
            self._btn_copy_tailscale.setEnabled(False)

    def _refresh_network_async(self) -> None:
        """Rileva LAN URL, IP Tailscale e PIN in un thread background senza bloccare la GUI."""
        self._tailscale_lbl.setText("Rilevamento interfacce di rete...")

        def _worker() -> None:
            info: dict = {}
            try:
                if callable(self._remote_info_provider):
                    info = dict(self._remote_info_provider() or {})
                else:
                    from dashboard.server import PORT, detect_tailscale_ip

                    ts_ip = detect_tailscale_ip()
                    proto = "https" if (self._local_url or "").startswith("https://") else "http"
                    info = {
                        "local_url": self._local_url,
                        "tailscale_url": f"{proto}://{ts_ip}:{PORT}" if ts_ip else None,
                        "pin": self._pin,
                    }
            except Exception:
                info = {"local_url": self._local_url, "tailscale_url": None, "pin": self._pin}
            try:
                self._net_info_ready.emit(info)
            except RuntimeError:
                pass

        threading.Thread(target=_worker, daemon=True, name="remote-net-detect").start()

    def _apply_remote_info(self, info: dict) -> None:
        local_url = info.get("local_url")
        if local_url:
            self._local_url = str(local_url)
            self._url_lbl.setText(self._local_url)
        if "tailscale_url" in info:
            ts = info.get("tailscale_url")
            self._tailscale_url = str(ts) if ts else None
        pin = info.get("pin")
        if pin:
            self._pin = str(pin).strip().upper()
            self._pin_input.setText(self._pin)
        self._refresh_tailscale_label()
        self._update_smart_qr()

    def _toggle_pin_visibility(self) -> None:
        self._pin_visible = not self._pin_visible
        self._pin_input.setEchoMode(
            QLineEdit.EchoMode.Normal if self._pin_visible else QLineEdit.EchoMode.Password
        )
        self._btn_toggle_pin.setText("🙈" if self._pin_visible else "👁")

    def _copy_text(self, value: str, feedback: str) -> None:
        if not value:
            return
        try:
            from PyQt6.QtWidgets import QApplication

            cb = QApplication.clipboard()
            if cb is not None:
                cb.setText(value)
        except Exception:
            pass
        self._timer_lbl.setText(f"✓ {feedback}")
        self._timer_lbl.setStyleSheet(f"color: {C.GREEN}; background: transparent;")

    def _edit_pin_dialog(self) -> None:
        new_pin, ok = QInputDialog.getText(
            self,
            "Modifica PIN Remoto",
            "Inserisci il nuovo PIN (4-16 caratteri alfanumerici):",
            QLineEdit.EchoMode.Normal,
            self._pin,
        )
        if not ok or not new_pin.strip():
            return
        try:
            from memory.config_manager import save_dashboard_pin

            saved = save_dashboard_pin(new_pin)
            self._apply_new_pin(saved, "PIN salvato e aggiornato")
        except Exception as exc:
            self._timer_lbl.setText(f"✗ {exc}")
            self._timer_lbl.setStyleSheet("color: #ff4466; background: transparent;")

    def _regenerate_pin(self) -> None:
        try:
            from memory.config_manager import regenerate_dashboard_pin

            saved = regenerate_dashboard_pin(6)
            self._apply_new_pin(saved, "Nuovo PIN generato e salvato")
        except Exception as exc:
            self._timer_lbl.setText(f"✗ {exc}")
            self._timer_lbl.setStyleSheet("color: #ff4466; background: transparent;")

    def _apply_new_pin(self, new_pin: str, feedback: str) -> None:
        self._pin = str(new_pin).strip().upper()
        self._pin_input.setText(self._pin)
        if callable(self._on_pin_changed):
            try:
                self._on_pin_changed(self._pin)
            except Exception:
                pass
        self._update_smart_qr()
        self._timer_lbl.setText(f"✓ {feedback}")
        self._timer_lbl.setStyleSheet(f"color: {C.GREEN}; background: transparent;")

    def _update_qr(self, payload: str) -> None:
        if not payload:
            self._qr_label.setText("—")
            return
        try:
            import qrcode as _qrmod
            from io import BytesIO

            qr = _qrmod.QRCode(
                box_size=4,
                border=2,
                error_correction=_qrmod.constants.ERROR_CORRECT_M,
            )
            qr.add_data(payload)
            qr.make(fit=True)
            img = qr.make_image(fill_color="black", back_color="white")
            buf = BytesIO()
            img.save(buf, format="PNG")
            px = QPixmap()
            px.loadFromData(buf.getvalue())
            self._qr_label.setPixmap(
                px.scaled(
                    156,
                    156,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        except ImportError:
            self._qr_label.setText("pip install\nqrcode[pil]")
            self._qr_label.setFont(QFont("Courier New", 8))
            self._qr_label.setStyleSheet(
                "color: #888; background: white; border-radius: 10px; padding: 4px;"
            )
        except Exception:
            self._qr_label.setText(payload[:28])
            self._qr_label.setFont(QFont("Courier New", 7))
            self._qr_label.setStyleSheet(
                f"color: {C.PRI}; background: white; border-radius: 10px; padding: 4px;"
            )

    def mark_connected(self) -> None:
        """Da chiamare quando uno smartphone si connette con successo."""
        self._timer_lbl.setText("✓ Smartphone connesso — Octavia pronta")
        self._timer_lbl.setStyleSheet(f"color: {C.GREEN}; background: transparent;")

    def _refresh_key(self):
        self._regenerate_pin()

    def _do_close(self):
        self.hide()
        self.closed.emit()


class DiagnosticBadgeOverlay(ChamferedPanel):
    """
    Indicatore di stato discreto nell'HUD che appare quando `core/logger.py` intercetta un ERROR,
    con menu rapido per avviare `diagnose_last_error()`, visualizzare `get_system_health()`
    o ricaricare i moduli a caldo.
    """

    request_diagnose = pyqtSignal()
    request_health = pyqtSignal()
    request_reload = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent, chamfer=7.0, active=True, bg_alpha=236, border_alpha=145)
        self._error_count = 0
        self._last_source = ""
        self._last_message = ""

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 5, 8, 5)
        lay.setSpacing(6)

        self.lbl_indicator = QLabel("● ERRORE RILEVATO")
        self.lbl_indicator.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        self.lbl_indicator.setStyleSheet("color: #ff6688; background: transparent; border: none;")
        lay.addWidget(self.lbl_indicator)

        btn_css = hud_btn_qss("danger")

        self.btn_diagnose = QPushButton("🔍 Diagnostica")
        self.btn_diagnose.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_diagnose.setStyleSheet(btn_css)
        self.btn_diagnose.clicked.connect(self.request_diagnose.emit)
        lay.addWidget(self.btn_diagnose)

        self.btn_menu = QPushButton("☰")
        self.btn_menu.setFixedWidth(24)
        self.btn_menu.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_menu.setStyleSheet(btn_css)
        self.btn_menu.setToolTip("Menu rapido Auto-Diagnosi")
        self.btn_menu.clicked.connect(self._open_quick_menu)
        lay.addWidget(self.btn_menu)

        self.btn_dismiss = QPushButton("✕")
        self.btn_dismiss.setFixedSize(18, 18)
        self.btn_dismiss.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_dismiss.setStyleSheet("color: #cc8899; background: transparent; border: none;")
        self.btn_dismiss.clicked.connect(self.clear_alert)
        lay.addWidget(self.btn_dismiss)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.75, 0.75, max(1.0, self.width() - 1.5), max(1.0, self.height() - 1.5))
        paint_chamfered_frame(
            p, rect, chamfer=7.0, active=True, bg_alpha=236, border_alpha=170,
            border_color=QColor(255, 51, 85), tick_color=QColor(255, 140, 0),
        )
        p.end()

        self.hide()

    def _open_quick_menu(self) -> None:
        from PyQt6.QtWidgets import QMenu

        menu = QMenu(self)
        act_diag = menu.addAction("🔍 Diagnostica ultimo errore")
        act_health = menu.addAction("📊 Stato sistema (Health)")
        act_reload = menu.addAction("♻ Ricarica moduli (Hot-Reload)")
        menu.addSeparator()
        act_clear = menu.addAction("✕ Nascondi indicatore")

        chosen = menu.exec(self.btn_menu.mapToGlobal(self.btn_menu.rect().bottomLeft()))
        if chosen == act_diag:
            self.request_diagnose.emit()
        elif chosen == act_health:
            self.request_health.emit()
        elif chosen == act_reload:
            self.request_reload.emit()
        elif chosen == act_clear:
            self.clear_alert()

    def record_error(self, source: str, level: str, message: str) -> None:
        """Aggiorna e mostra discretamente il badge di errore nell'HUD."""
        self._error_count += 1
        self._last_source = str(source or "octavia")
        self._last_message = str(message or "").splitlines()[0][:120]
        self.lbl_indicator.setText(f"● {level} ({self._error_count})")
        self.setToolTip(f"[{self._last_source}] {self._last_message}")
        self.adjustSize()
        if self.parentWidget() is not None:
            pw = self.parentWidget().width()
            self.move(max(12, pw - self.width() - 16), 12)
        self.show()
        self.raise_()

    def clear_alert(self) -> None:
        self._error_count = 0
        self.hide()


__all__ = [
    "_CameraPreview", "SetupOverlay", "HueWheel", "CustomizeOverlay",
    "PluginManagerOverlay", "_HudOverlay", "ConfirmBanner", "AudioDeviceOverlay",
    "MemoryOverlay", "VaultMemoryPanel", "ClipboardPanel", "PluginSettingsOverlay",
    "RemoteKeyOverlay", "DiagnosticBadgeOverlay",
]
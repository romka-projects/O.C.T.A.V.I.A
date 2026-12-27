from __future__ import annotations

import html
import sys
import os
from pathlib import Path

# Importazioni con fallback intelligente PyQt6 / PySide6 per prevenire qualsiasi crash grafico

if "PyQt6" in sys.modules or "PyQt6.QtCore" in sys.modules:
    from PyQt6.QtCore import Qt, QRectF, QPointF, QPoint
    from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QBrush, QPixmap, QCursor
    from PyQt6.QtWidgets import (
        QApplication, QHBoxLayout, QLabel, QVBoxLayout, QWidget,
        QPushButton, QDialog, QLineEdit, QTextEdit, QScrollArea, QFrame,
        QComboBox, QInputDialog, QFileDialog
    )
else:
    try:
        from PyQt6.QtCore import Qt, QRectF, QPointF, QPoint
        from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QBrush, QPixmap, QCursor
        from PyQt6.QtWidgets import (
            QApplication, QHBoxLayout, QLabel, QVBoxLayout, QWidget,
            QPushButton, QDialog, QLineEdit, QTextEdit, QScrollArea, QFrame,
            QComboBox, QInputDialog, QFileDialog
        )
    except ImportError:
        from PySide6.QtCore import Qt, QRectF, QPointF, QPoint
        from PySide6.QtGui import QColor, QFont, QPainter, QPen, QBrush, QPixmap, QCursor
        from PySide6.QtWidgets import (
            QApplication, QHBoxLayout, QLabel, QVBoxLayout, QWidget,
            QPushButton, QDialog, QLineEdit, QTextEdit, QScrollArea, QFrame,
            QComboBox, QInputDialog, QFileDialog
        )


from ui_components.hud_frames import paint_chamfered_frame


class ContactEditorDialog(QDialog):
    """
    Finestra di dialogo olografica per modificare i dettagli della scheda contatto e salvarli nel Vault.
    Supporta indirizzi multipli e molteplici località.
    """
    def __init__(self, parent_hud: "ContactHUDWidget"):
        super().__init__(parent_hud)
        self.hud = parent_hud
        self.setWindowTitle(f"MODIFICA SCHEDA // {self.hud.contact_name.upper()}")
        self.setFixedSize(580, 540)

        frameless = getattr(Qt.WindowType, "FramelessWindowHint", Qt.FramelessWindowHint)
        dialog_flag = getattr(Qt.WindowType, "Dialog", Qt.Dialog)
        self.setWindowFlags(frameless | dialog_flag)
        translucent = getattr(Qt.WidgetAttribute, "WA_TranslucentBackground", Qt.WA_TranslucentBackground)
        self.setAttribute(translucent, True)
        self._drag_pos = None

        self.init_ui()

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(10)

        # Header dialog
        hdr = QHBoxLayout()
        title = QLabel(f"EDIT VAULT PROFILE // {self.hud.contact_name.upper()}")
        title.setFont(QFont("Segoe UI", 10, getattr(QFont.Weight, "Bold", QFont.Bold)))
        title.setStyleSheet("color: #00f0ff; letter-spacing: 1.2px;")
        hdr.addWidget(title)
        hdr.addStretch()

        btn_close = QPushButton("✕")
        btn_close.setFixedSize(22, 22)
        btn_close.setStyleSheet("""
            QPushButton { color: #00f0ff; border: 1px solid #00f0ff; background: rgba(13,17,23,200); font-weight: bold; border-radius: 3px; }
            QPushButton:hover { background: #00f0ff; color: #0d1117; }
        """)
        btn_close.clicked.connect(self.reject)
        hdr.addWidget(btn_close)
        layout.addLayout(hdr)

        # Campi input stilizzati
        self.edit_role = self._create_input("RUOLO / RELAZIONE", self.hud.contact_role, layout)
        
        # Stato sentimentale / partner
        cur_rel_status = self.hud.details.get("RELATIONSHIP") or self.hud.details.get("STATO SENTIMENTALE") or self.hud.details.get("PARTNER") or ""
        self.edit_rel_status = self._create_input("STATO SENTIMENTALE / PARTNER (es: Fidanzato con Giulia, Single, Sposato con...)", cur_rel_status, layout)

        # Tratti caratteriali / personalità
        cur_traits = self.hud.details.get("CARATTERE") or self.hud.details.get("TRATTI CARATTERIALI") or self.hud.details.get("PERSONALITÀ") or self.hud.details.get("TRATTI") or ""
        self.edit_traits = self._create_input("TRATTI CARATTERIALI / PERSONALITÀ (es: Determinato, empatico, brillante, riflessivo...)", cur_traits, layout)

        # Gestione formattata per più località
        loc_val = " // ".join(self.hud.contact_location) if isinstance(self.hud.contact_location, (list, tuple)) else str(self.hud.contact_location or "")
        self.edit_loc = self._create_input("LOCALITÀ MULTIPLE (es: Napoli (Casa) // Roma (Ufficio))", loc_val, layout)
        
        # Avatar con selettore foto nativo
        lbl_av = QLabel("AVATAR / IMMAGINE PROFILO:")
        lbl_av.setFont(QFont("Consolas", 8, getattr(QFont.Weight, "Bold", QFont.Bold)))
        lbl_av.setStyleSheet("color: #38bdf8; margin-top: 2px;")
        layout.addWidget(lbl_av)

        av_box = QHBoxLayout()
        av_box.setSpacing(6)
        self.edit_avatar = QLineEdit(self.hud.avatar_path or "")
        self.edit_avatar.setFont(QFont("Consolas", 9))
        self.edit_avatar.setPlaceholderText("Percorso file immagine (opzionale)")
        self.edit_avatar.setStyleSheet("""
            QLineEdit {
                background-color: #0d1117;
                color: #f0f6fc;
                border: 1px solid #1f6feb;
                border-radius: 4px;
                padding: 4px 8px;
            }
            QLineEdit:focus {
                border: 1px solid #00f0ff;
            }
        """)
        av_box.addWidget(self.edit_avatar)

        btn_browse_photo = QPushButton("🖼 SFOGLIA FOTO...")
        btn_browse_photo.setCursor(QCursor(getattr(Qt.CursorShape, "PointingHandCursor", Qt.PointingHandCursor)))
        btn_browse_photo.setStyleSheet("""
            QPushButton {
                color: #00f0ff;
                border: 1px solid #00f0ff;
                background-color: rgba(13, 17, 23, 220);
                font-family: 'Segoe UI', sans-serif;
                font-size: 10px;
                font-weight: bold;
                padding: 4px 10px;
                border-radius: 4px;
            }
            QPushButton:hover {
                background-color: #00f0ff;
                color: #0d1117;
            }
        """)
        btn_browse_photo.clicked.connect(self._browse_avatar_image)
        av_box.addWidget(btn_browse_photo)
        layout.addLayout(av_box)

        # Dettagli Chiave-Valore (Telefono, Instagram, Indirizzi multipli, ecc.)
        lbl_dt = QLabel("DATI & CONTATTI (Puoi inserire più ADDRESS es: ADDRESS (CASA), ADDRESS (LAVORO)):")
        lbl_dt.setFont(QFont("Consolas", 8, getattr(QFont.Weight, "Bold", QFont.Bold)))
        lbl_dt.setStyleSheet("color: #38bdf8; margin-top: 2px;")
        layout.addWidget(lbl_dt)

        self.edit_details = QTextEdit()
        self.edit_details.setMaximumHeight(110)
        self.edit_details.setFont(QFont("Consolas", 9))
        self.edit_details.setStyleSheet("""
            QTextEdit {
                background-color: #0d1117;
                color: #f0f6fc;
                border: 1px solid #1f6feb;
                border-radius: 4px;
                padding: 6px;
            }
            QTextEdit:focus {
                border: 1px solid #00f0ff;
            }
        """)
        lines = []
        for k, v in self.hud.details.items():
            if str(k).upper() == "STACK":
                continue
            if isinstance(v, (list, tuple)):
                v_str = " // ".join(str(item) for item in v)
                lines.append(f"{k}: {v_str}")
            else:
                lines.append(f"{k}: {v}")
        self.edit_details.setPlainText("\n".join(lines))
        layout.addWidget(self.edit_details)

        # Commenti e note personali
        lbl_comm = QLabel("COMMENTI / NOTE PERSONALI:")
        lbl_comm.setFont(QFont("Consolas", 8, getattr(QFont.Weight, "Bold", QFont.Bold)))
        lbl_comm.setStyleSheet("color: #38bdf8; margin-top: 2px;")
        layout.addWidget(lbl_comm)

        self.edit_comments = QTextEdit()
        self.edit_comments.setMaximumHeight(70)
        self.edit_comments.setFont(QFont("Consolas", 9))
        self.edit_comments.setStyleSheet("""
            QTextEdit {
                background-color: #0d1117;
                color: #c9d1d9;
                border: 1px dashed #1f6feb;
                border-radius: 4px;
                padding: 6px;
            }
            QTextEdit:focus {
                border: 1px dashed #00f0ff;
            }
        """)
        self.edit_comments.setPlainText(self.hud.comments or "")
        layout.addWidget(self.edit_comments)

        # Pulsanti d'azione
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)

        btn_open_file = QPushButton("📂 APRI FILE MD")
        btn_open_file.setCursor(QCursor(getattr(Qt.CursorShape, "PointingHandCursor", Qt.PointingHandCursor)))
        btn_open_file.setStyleSheet("""
            QPushButton {
                color: #8b949e;
                border: 1px solid #30363d;
                background-color: #161b22;
                padding: 6px 12px;
                font-family: 'Segoe UI';
                font-size: 10px;
                font-weight: bold;
                border-radius: 4px;
            }
            QPushButton:hover {
                border-color: #38bdf8;
                color: #38bdf8;
            }
        """)
        btn_open_file.clicked.connect(self.hud.open_markdown_file)
        btn_layout.addWidget(btn_open_file)

        btn_layout.addStretch()

        btn_cancel = QPushButton("ANNULLA")
        btn_cancel.setStyleSheet("""
            QPushButton { color: #8b949e; border: 1px solid #30363d; background: transparent; padding: 6px 14px; font-size: 10px; border-radius: 4px; }
            QPushButton:hover { color: #f0f6fc; border-color: #8b949e; }
        """)
        btn_cancel.clicked.connect(self.reject)
        btn_layout.addWidget(btn_cancel)

        btn_save = QPushButton("💾 SALVA NEL VAULT")
        btn_save.setCursor(QCursor(getattr(Qt.CursorShape, "PointingHandCursor", Qt.PointingHandCursor)))
        btn_save.setStyleSheet("""
            QPushButton {
                color: #0d1117;
                background-color: #00f0ff;
                border: 1px solid #00f0ff;
                padding: 6px 16px;
                font-family: 'Segoe UI';
                font-size: 10px;
                font-weight: bold;
                border-radius: 4px;
            }
            QPushButton:hover {
                background-color: #38bdf8;
                border-color: #38bdf8;
            }
        """)
        btn_save.clicked.connect(self.save_and_apply)
        btn_layout.addWidget(btn_save)

        layout.addLayout(btn_layout)

    def _browse_avatar_image(self):
        """Apre un dialogo file nativo per scegliere un'immagine e salvarla nella cartella avatar del Vault."""
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Seleziona Foto per la Scheda",
            "",
            "Immagini (*.png *.jpg *.jpeg *.webp *.bmp *.gif)"
        )
        if file_path:
            try:
                import shutil
                from core.contact_manager import ContactManager
                cm = ContactManager()
                avatar_dir = cm.vault_dir / "avatar"
                avatar_dir.mkdir(parents=True, exist_ok=True)
                
                src = Path(file_path)
                clean_name = self.hud.contact_name.lower().strip().replace(" ", "_").replace("(", "").replace(")", "")
                dest = avatar_dir / f"{clean_name}{src.suffix.lower()}"
                shutil.copy2(src, dest)
                self.edit_avatar.setText(str(dest.resolve()))
            except Exception as e:
                print(f"[Avatar Import Error] {e}")
                self.edit_avatar.setText(file_path)

    def _create_input(self, label_text: str, default_val: str, layout: QVBoxLayout) -> QLineEdit:
        lbl = QLabel(label_text)
        lbl.setFont(QFont("Consolas", 8, getattr(QFont.Weight, "Bold", QFont.Bold)))
        lbl.setStyleSheet("color: #38bdf8;")
        layout.addWidget(lbl)

        line = QLineEdit(default_val)
        line.setFont(QFont("Consolas", 9))
        line.setStyleSheet("""
            QLineEdit {
                background-color: #0d1117;
                color: #f0f6fc;
                border: 1px solid #1f6feb;
                border-radius: 4px;
                padding: 4px 8px;
            }
            QLineEdit:focus {
                border: 1px solid #00f0ff;
            }
        """)
        layout.addWidget(line)
        return line

    def save_and_apply(self):
        new_role = self.edit_role.text().strip()
        new_rel_status = self.edit_rel_status.text().strip()
        new_traits = self.edit_traits.text().strip()
        raw_loc = self.edit_loc.text().strip()
        # Se sono presenti separatori, salviamo la lista o la stringa unificata
        if "//" in raw_loc:
            new_loc = [l.strip() for l in raw_loc.split("//") if l.strip()]
        else:
            new_loc = raw_loc

        new_avatar = self.edit_avatar.text().strip() or None
        new_comments = self.edit_comments.toPlainText().strip()

        # Parsing dettagli con supporto a indirizzi multipli e rimozione definitiva di STACK
        new_details = {}
        for row in self.edit_details.toPlainText().splitlines():
            clean = row.strip()
            if ":" in clean:
                k, v = clean.split(":", 1)
                k_clean = k.strip().upper()
                v_clean = v.strip()
                if k_clean == "STACK":
                    continue
                if "//" in v_clean:
                    v_val = [item.strip() for item in v_clean.split("//") if item.strip()]
                else:
                    v_val = v_clean
                if k_clean:
                    new_details[k_clean] = v_val

        new_details.pop("STACK", None)
        new_details.pop("stack", None)

        if new_rel_status:
            new_details["RELATIONSHIP"] = new_rel_status
            new_details["STATO SENTIMENTALE"] = new_rel_status
        if new_traits:
            new_details["CARATTERE"] = new_traits
            new_details["TRATTI CARATTERIALI"] = new_traits

        # Salva nel Vault tramite ContactManager
        try:
            from core.contact_manager import ContactManager
            cm = ContactManager()
            cm.save_contact_data(
                name=self.hud.contact_name,
                role=new_role,
                location=new_loc,
                details=new_details,
                comments=new_comments,
                avatar_path=new_avatar
            )
        except Exception as e:
            print(f"[Vault Save Error] {e}")

        # Aggiorna istantaneamente la scheda HUD ricaricando dal Vault
        self.hud.load_contact(self.hud.contact_name)
        self.accept()

    def mousePressEvent(self, event):
        left_button = getattr(Qt.MouseButton, "LeftButton", Qt.LeftButton)
        if event.button() == left_button:
            if hasattr(event, "globalPosition"):
                self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            else:
                self._drag_pos = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        left_button = getattr(Qt.MouseButton, "LeftButton", Qt.LeftButton)
        if (event.buttons() & left_button) and self._drag_pos is not None:
            if hasattr(event, "globalPosition"):
                curr = event.globalPosition().toPoint()
            else:
                curr = event.globalPos()
            self.move(curr - self._drag_pos)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_pos = None
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        render_hint = getattr(QPainter.RenderHint, "Antialiasing", QPainter.Antialiasing)
        painter.setRenderHint(render_hint)
        rect = QRectF(self.rect().adjusted(1, 1, -1, -1))
        paint_chamfered_frame(painter, rect, chamfer=11.0, active=True, bg_alpha=240, border_alpha=96)
        painter.end()


class ContactHUDWidget(QWidget):
    """
    Widget grafico futuristico in stile HUD / Olografico per la scheda profilo dei contatti di Octavia.
    Supporta molteplici indirizzi e molteplici località.
    """
    def __init__(self, name: str, role: str, location: str | list[str], details: dict, comments: str = "", avatar_path: str = None, parent=None):
        super().__init__(parent)
        self.contact_name = name or "Sconosciuto"
        self.contact_role = role or "Nessun ruolo assegnato"
        self.contact_location = location or "Non specificata"
        self.details = details or {}
        self.comments = comments or "Nessuna nota personale presente nel registro."
        self.avatar_path = avatar_path
        self._drag_pos = None

        # Finestra olografica fluttuante con sfondo trasparente
        if parent is None:
            frameless = getattr(Qt.WindowType, "FramelessWindowHint", Qt.FramelessWindowHint)
            stays_on_top = getattr(Qt.WindowType, "WindowStaysOnTopHint", Qt.WindowStaysOnTopHint)
            tool = getattr(Qt.WindowType, "Tool", Qt.Tool)
            self.setWindowFlags(frameless | stays_on_top | tool)
            
            translucent = getattr(Qt.WidgetAttribute, "WA_TranslucentBackground", Qt.WA_TranslucentBackground)
            self.setAttribute(translucent, True)

        self.init_ui()

    def get_locations_display(self) -> str:
        """Formatta l'elenco delle località con separatore tech olografico."""
        if isinstance(self.contact_location, (list, tuple)):
            return " // ".join(str(loc) for loc in self.contact_location if loc)
        return str(self.contact_location or "Non specificata")

    def init_ui(self):
        self.setFixedSize(750, 460)
        self.setStyleSheet("background-color: transparent;")

        if self.layout() is not None:
            QWidget().setLayout(self.layout())

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(16, 16, 16, 16)
        main_layout.setSpacing(8)

        # 1. Intestazione HUD
        header_layout = QHBoxLayout()
        self.title_lbl = QLabel(f"CONTACT PROFILE // {self.contact_name.upper()}")
        bold_weight = getattr(QFont.Weight, "Bold", QFont.Bold)
        self.title_lbl.setFont(QFont("Segoe UI", 11, bold_weight))
        self.title_lbl.setStyleSheet("color: #00f0ff; letter-spacing: 1.5px; background: transparent;")
        header_layout.addWidget(self.title_lbl)
        
        header_layout.addStretch()

        # Pulsante ✎ MODIFICA
        btn_edit = QPushButton("✎ MODIFICA")
        btn_edit.setCursor(QCursor(getattr(Qt.CursorShape, "PointingHandCursor", Qt.PointingHandCursor)))
        btn_edit.setStyleSheet("""
            QPushButton {
                color: #00f0ff;
                border: 1px solid #00f0ff;
                background-color: rgba(13, 17, 23, 180);
                font-family: 'Segoe UI', sans-serif;
                font-size: 10px;
                font-weight: bold;
                padding: 3px 8px;
                border-radius: 3px;
            }
            QPushButton:hover {
                background-color: #00f0ff;
                color: #0d1117;
            }
        """)
        btn_edit.clicked.connect(self.open_editor)
        header_layout.addWidget(btn_edit)

        # Pulsante 📂 FILE MD
        btn_file = QPushButton("📂")
        btn_file.setToolTip("Apri file Markdown del Vault")
        btn_file.setCursor(QCursor(getattr(Qt.CursorShape, "PointingHandCursor", Qt.PointingHandCursor)))
        btn_file.setStyleSheet("""
            QPushButton {
                color: #38bdf8;
                border: 1px solid #1f6feb;
                background-color: rgba(13, 17, 23, 180);
                font-size: 11px;
                padding: 2px 6px;
                border-radius: 3px;
            }
            QPushButton:hover {
                border-color: #00f0ff;
                color: #00f0ff;
            }
        """)
        btn_file.clicked.connect(self.open_markdown_file)
        header_layout.addWidget(btn_file)
        
        self.status_lbl = QLabel("[ ONLINE / AUTHORIZED ]")
        self.status_lbl.setFont(QFont("Segoe UI", 9))
        self.status_lbl.setStyleSheet("color: #38bdf8; background: transparent; margin-left: 6px; margin-right: 6px;")
        header_layout.addWidget(self.status_lbl)

        btn_close = QPushButton("✕")
        btn_close.setFixedSize(20, 20)
        btn_close.setCursor(QCursor(getattr(Qt.CursorShape, "PointingHandCursor", Qt.PointingHandCursor)))
        btn_close.setStyleSheet("""
            QPushButton {
                color: #8b949e;
                border: 1px solid #30363d;
                background-color: rgba(13, 17, 23, 160);
                font-size: 10px;
                font-weight: bold;
                border-radius: 3px;
            }
            QPushButton:hover {
                color: #ff5555;
                border-color: #ff5555;
            }
        """)
        btn_close.clicked.connect(self.close)
        header_layout.addWidget(btn_close)
        
        main_layout.addLayout(header_layout)

        # 2. Barra di Navigazione Rapida tra TUTTE le Schede del Vault
        nav_layout = QHBoxLayout()
        nav_layout.setContentsMargins(0, 0, 0, 2)
        nav_layout.setSpacing(6)

        contact_list = ["Romano (Romka)"]
        try:
            from core.contact_manager import ContactManager
            cm = ContactManager()
            for c_name in cm.list_contacts():
                if c_name not in contact_list and c_name.lower() not in ("romano", "romka"):
                    contact_list.append(c_name)
        except Exception:
            pass

        cur_idx = 0
        for i, c_name in enumerate(contact_list):
            if c_name.lower() in self.contact_name.lower() or self.contact_name.lower() in c_name.lower():
                cur_idx = i
                break

        nav_lbl = QLabel("ARCHIVIO SCHEDE:")
        nav_lbl.setFont(QFont("Consolas", 8, bold_weight))
        nav_lbl.setStyleSheet("color: #38bdf8; background: transparent;")
        nav_layout.addWidget(nav_lbl)

        btn_prev = QPushButton("◀")
        btn_prev.setFixedSize(24, 22)
        btn_prev.setCursor(QCursor(getattr(Qt.CursorShape, "PointingHandCursor", Qt.PointingHandCursor)))
        btn_prev.setToolTip("Scheda Precedente")
        btn_prev.setStyleSheet("""
            QPushButton { color: #00f0ff; border: 1px solid #1f6feb; background: rgba(13,17,23,200); font-size: 10px; font-weight: bold; border-radius: 3px; }
            QPushButton:hover { background: #00f0ff; color: #0d1117; }
        """)
        nav_layout.addWidget(btn_prev)

        self.combo_contacts = QComboBox()
        self.combo_contacts.setMinimumWidth(220)
        self.combo_contacts.setStyleSheet("""
            QComboBox {
                background-color: #0d1117;
                color: #00f0ff;
                border: 1px solid #1f6feb;
                border-radius: 3px;
                padding: 2px 8px;
                font-family: 'Segoe UI', Consolas, sans-serif;
                font-size: 10px;
                font-weight: bold;
            }
            QComboBox:hover { border-color: #00f0ff; }
            QComboBox QAbstractItemView {
                background-color: #0a0e14;
                color: #f0f6fc;
                selection-background-color: #00f0ff;
                selection-color: #0a0e14;
                border: 1px solid #00f0ff;
                padding: 4px;
            }
        """)
        for c in contact_list:
            self.combo_contacts.addItem(f"👤 {c}", c)
        self.combo_contacts.setCurrentIndex(cur_idx)
        nav_layout.addWidget(self.combo_contacts)

        btn_next = QPushButton("▶")
        btn_next.setFixedSize(24, 22)
        btn_next.setCursor(QCursor(getattr(Qt.CursorShape, "PointingHandCursor", Qt.PointingHandCursor)))
        btn_next.setToolTip("Scheda Successiva")
        btn_next.setStyleSheet("""
            QPushButton { color: #00f0ff; border: 1px solid #1f6feb; background: rgba(13,17,23,200); font-size: 10px; font-weight: bold; border-radius: 3px; }
            QPushButton:hover { background: #00f0ff; color: #0d1117; }
        """)
        nav_layout.addWidget(btn_next)

        lbl_count = QLabel(f"[{cur_idx + 1}/{len(contact_list)}]")
        lbl_count.setFont(QFont("Consolas", 8))
        lbl_count.setStyleSheet("color: #38bdf8; background: transparent; padding-left: 2px;")
        nav_layout.addWidget(lbl_count)

        btn_new_contact = QPushButton("➕ NUOVA")
        btn_new_contact.setCursor(QCursor(getattr(Qt.CursorShape, "PointingHandCursor", Qt.PointingHandCursor)))
        btn_new_contact.setToolTip("Crea una nuova scheda nel Vault")
        btn_new_contact.setStyleSheet("""
            QPushButton {
                color: #50fa7b;
                border: 1px solid #50fa7b;
                background-color: rgba(13, 17, 23, 180);
                font-family: 'Segoe UI', sans-serif;
                font-size: 9px;
                font-weight: bold;
                padding: 2px 8px;
                border-radius: 3px;
                margin-left: 6px;
            }
            QPushButton:hover {
                background-color: #50fa7b;
                color: #0d1117;
            }
        """)
        btn_new_contact.clicked.connect(self.prompt_new_contact)
        nav_layout.addWidget(btn_new_contact)

        nav_layout.addStretch()

        def _on_nav_change(idx):
            if 0 <= idx < len(contact_list):
                target = self.combo_contacts.itemData(idx)
                if target and target.lower() != self.contact_name.lower():
                    self.load_contact(target)

        self.combo_contacts.currentIndexChanged.connect(_on_nav_change)

        def _go_prev():
            new_i = (cur_idx - 1) % len(contact_list)
            self.load_contact(contact_list[new_i])

        def _go_next():
            new_i = (cur_idx + 1) % len(contact_list)
            self.load_contact(contact_list[new_i])

        btn_prev.clicked.connect(_go_prev)
        btn_next.clicked.connect(_go_next)

        main_layout.addLayout(nav_layout)

        # 2. Corpo Centrale (Avatar + Dati)
        body_layout = QHBoxLayout()
        body_layout.setSpacing(20)

        # Sezione Avatar con mirino olografico
        avatar_container = QWidget()
        avatar_container.setFixedSize(160, 210)
        avatar_layout = QVBoxLayout(avatar_container)
        center_align = getattr(Qt.AlignmentFlag, "AlignCenter", Qt.AlignCenter)
        avatar_layout.setAlignment(center_align)

        self.avatar_lbl = QLabel()
        self.avatar_lbl.setFixedSize(140, 140)
        self.avatar_lbl.setStyleSheet("""
            border: 1px solid #00f0ff;
            background-color: #0d1117;
            border-radius: 4px;
        """)
        self.avatar_lbl.setAlignment(center_align)
        
        if self.avatar_path and Path(self.avatar_path).exists():
            pix = QPixmap(str(self.avatar_path))
            if not pix.isNull():
                keep_aspect = getattr(Qt.AspectRatioMode, "KeepAspectRatio", Qt.KeepAspectRatio)
                smooth_trans = getattr(Qt.TransformationMode, "SmoothTransformation", Qt.SmoothTransformation)
                self.avatar_lbl.setPixmap(pix.scaled(140, 140, keep_aspect, smooth_trans))
            else:
                self.avatar_lbl.setText("VAULT")
                self.avatar_lbl.setStyleSheet("color: #00f0ff; font-size: 12px; font-weight: bold; border: 1px solid #00f0ff;")
        else:
            self.avatar_lbl.setText("VAULT")
            self.avatar_lbl.setStyleSheet("color: #00f0ff; font-size: 12px; font-weight: bold; border: 1px solid #00f0ff;")
            
        avatar_layout.addWidget(self.avatar_lbl)

        sync_lbl = QLabel("SYNC LEVEL: 99%     CORE: OK")
        sync_lbl.setFont(QFont("Consolas", 8))
        sync_lbl.setStyleSheet("color: #38bdf8; background: transparent;")
        avatar_layout.addWidget(sync_lbl)
        
        body_layout.addWidget(avatar_container)

        # Sezione Informazioni / Campi Testuali con ScrollArea (Filtro dinamico dei vuoti)
        info_scroll = QScrollArea()
        info_scroll.setWidgetResizable(True)
        info_scroll.setStyleSheet("background: transparent; border: none;")
        info_widget = QWidget()
        info_widget.setStyleSheet("background: transparent;")
        info_layout = QVBoxLayout(info_widget)
        info_layout.setContentsMargins(0, 0, 0, 0)
        info_layout.setSpacing(4)

        # Rendering con filtro dinamico: aggiunge solo i campi che contengono informazioni valide e non vuote
        for key, value in self.details.items():
            if not value:
                continue

            # Se lista/tupla, filtra gli elementi vuoti
            if isinstance(value, (list, tuple)):
                clean_items = [str(it).strip() for it in value if str(it).strip() and str(it).strip().lower() not in ("da aggiungere", "da aggiungere |", "none", "null", "")]
                if not clean_items:
                    continue
                value = clean_items
            else:
                val_str = str(value).strip()
                if not val_str or val_str.lower() in ("da aggiungere", "da aggiungere |", "none", "null", "non specificato", ""):
                    continue
                value = val_str

            key_upper = str(key).upper()
            if key_upper in ("STACK", "LOCATION"):
                continue

            safe_key = html.escape(key_upper)
            if isinstance(value, (list, tuple)):
                safe_items = [html.escape(str(item)) for item in value]
                safe_val = ", ".join(safe_items)
            else:
                safe_items = []
                safe_val = html.escape(str(value))

            if key_upper in ("RELATIONSHIP", "STATO SENTIMENTALE", "PARTNER", "RELAZIONE"):
                prefix = "<span style='color: #ff79c6;'>💖 RELAZIONE:</span>"
                row_lbl = QLabel(f"{prefix} <span style='color: #ffffff; font-weight: bold;'>{safe_val}</span>")
            elif key_upper in ("CARATTERE", "TRATTI", "TRATTI CARATTERIALI", "PERSONALITÀ", "PERSONALITA", "TRAITS"):
                prefix = "<span style='color: #bd93f9;'>🧠 CARATTERE:</span>"
                row_lbl = QLabel(f"{prefix} <span style='color: #50fa7b; font-weight: bold;'>{safe_val}</span>")
            elif "ADDRESS" in key_upper or "INDIRIZZO" in key_upper:
                prefix = f"<span style='color: #38bdf8;'>📍 {safe_key}:</span>"
                if isinstance(value, (list, tuple)):
                    items_html = "<br>".join([f"&nbsp;&nbsp;• <span style='color: #f0f6fc;'>{item}</span>" for item in safe_items])
                    row_lbl = QLabel(f"{prefix}<br>{items_html}")
                else:
                    row_lbl = QLabel(f"{prefix} <span style='color: #f0f6fc;'>{safe_val}</span>")
            elif isinstance(value, (list, tuple)):
                items_html = "<br>".join([f"&nbsp;&nbsp;• <span style='color: #f0f6fc;'>{item}</span>" for item in safe_items])
                row_lbl = QLabel(f"<span style='color: #38bdf8;'>{safe_key}:</span><br>{items_html}")
            else:
                row_lbl = QLabel(f"<span style='color: #38bdf8;'>{safe_key}:</span> <span style='color: #f0f6fc;'>{safe_val}</span>")
            
            row_lbl.setFont(QFont("Consolas", 9))
            row_lbl.setStyleSheet("background: transparent;")
            row_lbl.setWordWrap(True)
            info_layout.addWidget(row_lbl)

        # Mostra il riquadro dei commenti solo se sono presenti note effettive e non vuote
        has_comments = bool(self.comments and self.comments.strip() and self.comments.strip().lower() not in (
            "nessuna nota personale presente nel registro.", "da aggiungere", "null", "none", ""
        ))
        if has_comments:
            safe_comments = html.escape(self.comments).replace("\n", "<br>")
            self.comm_box = QLabel(f"<b>[COMMENTI / NOTE PERSONALI]:</b><br>{safe_comments}")
            self.comm_box.setFont(QFont("Consolas", 8))
            self.comm_box.setWordWrap(True)
            self.comm_box.setStyleSheet("""
                color: #c9d1d9;
                border: 1px dashed #1f6feb;
                background-color: rgba(13, 17, 23, 180);
                padding: 8px;
                margin-top: 6px;
            """)
            info_layout.addWidget(self.comm_box)

        info_layout.addStretch()
        info_scroll.setWidget(info_widget)
        body_layout.addWidget(info_scroll)
        main_layout.addLayout(body_layout)

    def load_contact(self, name: str):
        """Carica istantaneamente i dati completi di una scheda dal Vault e aggiorna l'HUD."""
        clean_name = (name or "").strip()
        if not clean_name:
            return

        try:
            from core.contact_manager import ContactManager
            cm = ContactManager()
            data = cm.get_contact_data(clean_name)
            if data:
                self.contact_name = data.get("nome") or data.get("name") or clean_name.title()
                self.contact_role = data.get("relazione") or "Contatto archiviato nel Vault"
                self.contact_location = data.get("città") or data.get("details", {}).get("Città / Luogo") or "Settore non specificato"
                self.details = data.get("details") or {}
                self.details.pop("STACK", None)
                self.details.pop("stack", None)
                self.comments = data.get("comments") or "Nessuna nota personale presente nel registro."
                self.avatar_path = data.get("avatar_path")
            elif clean_name.lower() in ("romano", "romka", "romano (romka)", "me"):
                self.contact_name = "Romano"
                self.contact_role = "Utente Principale"
                self.contact_location = ["Base Locale"]
                self.details = {
                    "ROLE": "Utente Principale O.C.T.A.V.I.A.",
                }
                self.comments = "Compila i campi tramite l'editor della scheda per salvarli nel Vault."
                self.avatar_path = None
        except Exception as e:
            print(f"[HUD Load Contact Error] {e}")

        self.init_ui()
        self.update()

    def prompt_new_contact(self):
        """Richiede il nome per una nuova scheda e apre direttamente l'editor."""
        name, ok = QInputDialog.getText(self, "Nuova Scheda Vault", "Inserisci il nome del contatto:")
        if ok and name.strip():
            clean = name.strip()
            try:
                from core.contact_manager import ContactManager
                cm = ContactManager()
                cm.create_or_get_contact(clean)
                self.load_contact(clean)
                self.open_editor()
            except Exception as e:
                print(f"[New Contact Error] {e}")

    def open_editor(self):
        """Apre il pannello olografico di modifica."""
        dlg = ContactEditorDialog(self)
        dlg.exec()

    def open_markdown_file(self):
        """Apre il file Markdown corrispondente con l'editor predefinito di Windows."""
        try:
            from core.contact_manager import ContactManager
            cm = ContactManager()
            p = cm.get_contact_filepath(self.contact_name)
            if p and p.exists():
                os.startfile(str(p.resolve()))
            else:
                p = cm.create_or_get_contact(self.contact_name)
                cm.save_contact_data(self.contact_name, role=self.contact_role, location=self.contact_location, details=self.details, comments=self.comments)
                os.startfile(str(p.resolve()))
        except Exception as e:
            print(f"[Open File Error] {e}")

    def update_contact_view(self, role: str = None, location: str | list[str] = None, details: dict = None, comments: str = None, avatar_path: str = None):
        """Aggiorna istantaneamente i campi visivi della scheda HUD dopo una modifica."""
        if role is not None:
            self.contact_role = role
        if location is not None:
            self.contact_location = location
        if details is not None:
            self.details = details
        if comments is not None:
            self.comments = comments
        if avatar_path is not None:
            self.avatar_path = avatar_path

        self.init_ui()
        self.update()

    def mousePressEvent(self, event):
        left_button = getattr(Qt.MouseButton, "LeftButton", Qt.LeftButton)
        if event.button() == left_button:
            if hasattr(event, "globalPosition"):
                self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            else:
                self._drag_pos = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        left_button = getattr(Qt.MouseButton, "LeftButton", Qt.LeftButton)
        if (event.buttons() & left_button) and self._drag_pos is not None:
            if hasattr(event, "globalPosition"):
                curr = event.globalPosition().toPoint()
            else:
                curr = event.globalPos()
            self.move(curr - self._drag_pos)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_pos = None
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        escape_key = getattr(Qt.Key, "Key_Escape", Qt.Key_Escape)
        if event.key() == escape_key:
            self.close()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        """Disegna la cornice HUD ufficiale O.C.T.A.V.I.A. smussata a 45° con accenti ambra."""
        painter = QPainter(self)
        render_hint = getattr(QPainter.RenderHint, "Antialiasing", QPainter.Antialiasing)
        painter.setRenderHint(render_hint)
        rect = QRectF(self.rect().adjusted(1, 1, -1, -1))
        paint_chamfered_frame(painter, rect, chamfer=12.0, active=True, bg_alpha=236, border_alpha=96)
        painter.end()


# Test diretto del componente
if __name__ == "__main__":
    app = QApplication.instance() or QApplication(sys.argv)
    
    # Esempio in cui alcuni campi sono compilati e altri vuoti (verranno nascosti in automatico)
    sample_details = {
        "TELEFONO": "+39 333 1234567",
        "INSTAGRAM": "@romka_dev",
        "EMAIL": "",  # Vuoto: non verrà mostrato
        "INDIRIZZO": "Via Toledo 123, Napoli",
        "CITTA": "Napoli"
    }
    
    sample_comments = "Sviluppatore principale di Octavia. Controllo nativo avanzato."
    
    widget = ContactHUDWidget(
        name="Romano (Romka)",
        role="Architetto di sistema",
        location="Naples, Italy",
        details=sample_details,
        comments=sample_comments
    )
    widget.show()
    sys.exit(app.exec())

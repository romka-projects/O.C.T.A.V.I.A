"""
ui_components/cenerentola_widget.py — Pannello HUD fluttuante per configurare,
simulare (dry-run) e armare il Protocollo Cenerentola di O.C.T.A.V.I.A.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

# Importazione compatibile PyQt6 / PySide6 (coerente con hud_frames.py e contact_hud_widget.py)
if "PySide6.QtWidgets" in sys.modules:
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import (
        QApplication,
        QCheckBox,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QPushButton,
        QScrollArea,
        QVBoxLayout,
        QWidget,
    )
elif "PyQt6.QtWidgets" in sys.modules or "PyQt6" in sys.modules:
    from PyQt6.QtCore import Qt, QTimer
    from PyQt6.QtWidgets import (
        QApplication,
        QCheckBox,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QPushButton,
        QScrollArea,
        QVBoxLayout,
        QWidget,
    )
else:
    try:
        from PyQt6.QtCore import Qt, QTimer
        from PyQt6.QtWidgets import (
            QApplication,
            QCheckBox,
            QHBoxLayout,
            QLabel,
            QLineEdit,
            QPushButton,
            QScrollArea,
            QVBoxLayout,
            QWidget,
        )
    except ImportError:
        from PySide6.QtCore import Qt, QTimer
        from PySide6.QtWidgets import (
            QApplication,
            QCheckBox,
            QHBoxLayout,
            QLabel,
            QLineEdit,
            QPushButton,
            QScrollArea,
            QVBoxLayout,
            QWidget,
        )


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


if str(_base_dir()) not in sys.path:
    sys.path.insert(0, str(_base_dir()))

from ui_components.hud_frames import ChamferedPanel

CONFIG_PATH = _base_dir() / "config" / "cenerentola.json"


class CenerentolaWidget(QWidget):
    """Pannello HUD olografico per la gestione del Protocollo Cenerentola."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        config_path: Path | str | None = None,
        on_log: Callable[[str], None] | None = None,
    ):
        super().__init__(parent)
        self.config_path = Path(config_path) if config_path is not None else CONFIG_PATH
        self._on_log = on_log
        self._target_date = "12-31"
        self._target_time = "23:59:58"
        self._last_run: str | None = None
        self._drag_pos = None
        self._rows: list[tuple[QWidget, QLineEdit, QLineEdit]] = []

        self.setWindowTitle("O.C.T.A.V.I.A. - Protocollo Cenerentola")
        frameless = getattr(Qt.WindowType, "FramelessWindowHint", getattr(Qt, "FramelessWindowHint", 0))
        stays_on_top = getattr(Qt.WindowType, "WindowStaysOnTopHint", getattr(Qt, "WindowStaysOnTopHint", 0))
        tool_flag = getattr(Qt.WindowType, "Tool", getattr(Qt, "Tool", 0))
        self.setWindowFlags(frameless | stays_on_top | tool_flag)

        translucent = getattr(Qt.WidgetAttribute, "WA_TranslucentBackground", getattr(Qt, "WA_TranslucentBackground", 0))
        self.setAttribute(translucent, True)
        self.resize(540, 500)

        self._build_ui()
        self._apply_hud_style()
        self._load_config()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._update_countdown)
        self._timer.start(1000)
        self._update_countdown()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        # Cornice ufficiale O.C.T.A.V.I.A. ad angoli smussati a 45° (ciano + corner ticks ambra)
        self.frame = ChamferedPanel(
            self,
            chamfer=11.0,
            active=False,
            bg_alpha=225,
            border_alpha=96,
            amber_ticks=True,
        )
        self.frame.setObjectName("HudFrame")
        root.addWidget(self.frame)

        layout = QVBoxLayout(self.frame)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)

        # Header
        header = QHBoxLayout()
        title = QLabel("PROTOCOLLO CENERENTOLA")
        title.setObjectName("HudTitle")

        self.status_badge = QLabel("STANDBY")
        self.status_badge.setObjectName("HudStatus")

        self.close_btn = QPushButton("✕")
        self.close_btn.setObjectName("HudIconBtn")
        self.close_btn.setFixedSize(26, 26)
        self.close_btn.setCursor(getattr(Qt.CursorShape, "PointingHandCursor", getattr(Qt, "PointingHandCursor", 0)))
        self.close_btn.clicked.connect(self.close)

        header.addWidget(title)
        header.addStretch()
        header.addWidget(self.status_badge)
        header.addWidget(self.close_btn)
        layout.addLayout(header)

        # Countdown + Toggle
        bar = QHBoxLayout()
        self.countdown_label = QLabel("T- --:--:--")
        self.countdown_label.setObjectName("HudCountdown")

        self.enabled_chk = QCheckBox("ARMATO PER 31/12 23:59:58")
        self.enabled_chk.setObjectName("HudCheck")
        self.enabled_chk.toggled.connect(self._sync_status_badge)

        bar.addWidget(self.countdown_label)
        bar.addStretch()
        bar.addWidget(self.enabled_chk)
        layout.addLayout(bar)

        # Intestazione colonne
        cols = QHBoxLayout()
        cols.setContentsMargins(2, 0, 32, 0)
        col_name = QLabel("CONTATTO WHATSAPP")
        col_name.setObjectName("HudSubLabel")
        col_name.setFixedWidth(145)
        col_msg = QLabel("MESSAGGIO DI MEZZANOTTE (vuoto = saltato)")
        col_msg.setObjectName("HudSubLabel")
        cols.addWidget(col_name)
        cols.addWidget(col_msg, 1)
        layout.addLayout(cols)

        # Area scrollabile per i contatti
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setObjectName("HudScroll")
        self.list_container = QWidget()
        self.list_container.setObjectName("HudScrollContent")
        self.list_layout = QVBoxLayout(self.list_container)
        self.list_layout.setContentsMargins(0, 0, 4, 0)
        self.list_layout.setSpacing(8)
        self.list_layout.addStretch()
        scroll.setWidget(self.list_container)
        layout.addWidget(scroll, 1)

        # Anteprima esito dry-run / salvataggio (nascosta finché non serve)
        self.feedback_label = QLabel("")
        self.feedback_label.setObjectName("HudFeedback")
        self.feedback_label.setWordWrap(True)
        self.feedback_label.setVisible(False)
        layout.addWidget(self.feedback_label)

        # Pulsanti azione
        actions = QHBoxLayout()
        pointer = getattr(Qt.CursorShape, "PointingHandCursor", getattr(Qt, "PointingHandCursor", 0))

        self.add_btn = QPushButton("+ CONTATTO")
        self.add_btn.setObjectName("HudBtn")
        self.add_btn.setCursor(pointer)
        self.add_btn.clicked.connect(lambda: self._add_row("", ""))

        self.test_btn = QPushButton("DRY RUN")
        self.test_btn.setObjectName("HudBtn")
        self.test_btn.setCursor(pointer)
        self.test_btn.clicked.connect(self._run_dry_test)

        self.save_btn = QPushButton("SALVA")
        self.save_btn.setObjectName("HudBtnPrimary")
        self.save_btn.setCursor(pointer)
        self.save_btn.clicked.connect(self._save_config)

        actions.addWidget(self.add_btn)
        actions.addStretch()
        actions.addWidget(self.test_btn)
        actions.addWidget(self.save_btn)
        layout.addLayout(actions)

    def _apply_hud_style(self) -> None:
        self.setStyleSheet("""
            #HudTitle {
                color: #00E5FF;
                font-family: "Consolas", "Courier New", "Segoe UI";
                font-size: 13px;
                font-weight: bold;
                letter-spacing: 2px;
                background: transparent;
            }
            #HudSubLabel {
                color: #6EA8BA;
                font-family: "Consolas", monospace;
                font-size: 9px;
                letter-spacing: 1px;
                background: transparent;
            }
            #HudStatus {
                color: #9EEAF9;
                font-family: "Consolas", monospace;
                font-size: 10px;
                font-weight: bold;
                padding: 2px 8px;
                border: 1px solid rgba(0, 229, 255, 110);
                border-radius: 4px;
                background: rgba(6, 18, 28, 175);
            }
            #HudCountdown {
                color: #E0F7FA;
                font-family: "Consolas", monospace;
                font-size: 15px;
                font-weight: bold;
                background: transparent;
            }
            #HudCheck {
                color: #B2EBF2;
                font-family: "Consolas", monospace;
                font-size: 11px;
                spacing: 6px;
                background: transparent;
            }
            #HudCheck::indicator {
                width: 14px;
                height: 14px;
                border: 1px solid rgba(0, 229, 255, 140);
                background: rgba(10, 20, 32, 200);
                border-radius: 2px;
            }
            #HudCheck::indicator:checked {
                border: 1px solid #FF8C00;
                background: rgba(255, 140, 0, 190);
            }
            #HudScroll, #HudScrollContent {
                background: transparent;
                border: none;
            }
            #HudFeedback {
                color: #C8F4FF;
                background-color: rgba(6, 16, 26, 200);
                border: 1px solid rgba(0, 229, 255, 85);
                border-left: 2px solid #FF8C00;
                padding: 6px 8px;
                font-family: "Consolas", monospace;
                font-size: 10px;
            }
            QLineEdit {
                background-color: rgba(14, 24, 38, 205);
                color: #E8FAFF;
                border: 1px solid rgba(0, 229, 255, 80);
                border-radius: 4px;
                padding: 6px 8px;
                font-family: "Segoe UI", sans-serif;
                font-size: 12px;
            }
            QLineEdit:focus {
                border: 1px solid #FF8C00;
                background-color: rgba(18, 30, 46, 230);
            }
            #HudBtn, #HudBtnPrimary, #HudIconBtn {
                background-color: rgba(0, 229, 255, 22);
                color: #00E5FF;
                border: 1px solid rgba(0, 229, 255, 115);
                border-radius: 4px;
                padding: 6px 12px;
                font-family: "Consolas", monospace;
                font-size: 11px;
                font-weight: bold;
            }
            #HudBtn:hover, #HudBtnPrimary:hover, #HudIconBtn:hover {
                background-color: rgba(255, 140, 0, 48);
                border: 1px solid #FF8C00;
                color: #FFF4E0;
            }
            #HudBtnPrimary {
                background-color: rgba(0, 229, 255, 45);
                border: 1px solid rgba(0, 229, 255, 205);
            }
            #HudIconBtn {
                padding: 0px;
            }
        """)

    def _clear_rows(self) -> None:
        while self._rows:
            w, _, _ = self._rows.pop()
            w.setParent(None)
            w.deleteLater()

    def _add_row(self, name: str, message: str) -> None:
        row_widget = QWidget()
        row_widget.setStyleSheet("background: transparent;")
        row_layout = QHBoxLayout(row_widget)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(6)

        name_edit = QLineEdit(name)
        name_edit.setPlaceholderText("Nome WhatsApp")
        name_edit.setFixedWidth(145)

        msg_edit = QLineEdit(message)
        msg_edit.setPlaceholderText("Messaggio per la mezzanotte...")

        del_btn = QPushButton("×")
        del_btn.setObjectName("HudIconBtn")
        del_btn.setFixedSize(26, 26)
        del_btn.setCursor(getattr(Qt.CursorShape, "PointingHandCursor", getattr(Qt, "PointingHandCursor", 0)))
        del_btn.clicked.connect(lambda _checked=False, rw=row_widget: self._remove_row(rw))

        row_layout.addWidget(name_edit)
        row_layout.addWidget(msg_edit, 1)
        row_layout.addWidget(del_btn)

        idx = self.list_layout.count() - 1
        self.list_layout.insertWidget(idx, row_widget)
        self._rows.append((row_widget, name_edit, msg_edit))

    def _remove_row(self, widget: QWidget) -> None:
        for i, (w, _, _) in enumerate(self._rows):
            if w is widget:
                self._rows.pop(i)
                w.setParent(None)
                w.deleteLater()
                break

    def _set_badge(self, text: str, accent: str = "cyan") -> None:
        self.status_badge.setText(text)
        if accent == "amber":
            self.status_badge.setStyleSheet(
                "color: #FFA500; border: 1px solid #FF8C00; "
                "background: rgba(54, 28, 9, 210); padding: 2px 8px; border-radius: 4px; "
                "font-family: Consolas, monospace; font-size: 10px; font-weight: bold;"
            )
        elif accent == "green":
            self.status_badge.setStyleSheet(
                "color: #00FF88; border: 1px solid #00FF88; "
                "background: rgba(6, 36, 24, 210); padding: 2px 8px; border-radius: 4px; "
                "font-family: Consolas, monospace; font-size: 10px; font-weight: bold;"
            )
        else:
            self.status_badge.setStyleSheet(
                "color: #9EEAF9; border: 1px solid rgba(0, 229, 255, 110); "
                "background: rgba(6, 18, 28, 175); padding: 2px 8px; border-radius: 4px; "
                "font-family: Consolas, monospace; font-size: 10px; font-weight: bold;"
            )

    def _sync_status_badge(self, checked: bool) -> None:
        self.frame.set_active(checked)
        if checked:
            self._set_badge("ARMATO", accent="amber")
        else:
            self._set_badge("STANDBY", accent="cyan")

    def _compute_target_datetime(self, now: datetime) -> datetime:
        for time_fmt in ("%H:%M:%S", "%H:%M"):
            try:
                target = datetime.strptime(
                    f"{now.year}-{self._target_date} {self._target_time}",
                    f"%Y-%m-%d {time_fmt}",
                )
                if now > target:
                    target = target.replace(year=now.year + 1)
                return target
            except ValueError:
                continue
        target = datetime(now.year, 12, 31, 23, 59, 58)
        if now > target:
            target = target.replace(year=now.year + 1)
        return target

    def _update_countdown(self) -> None:
        now = datetime.now()
        target = self._compute_target_datetime(now)
        diff = max(0, int((target - now).total_seconds()))
        days, rem = divmod(diff, 86400)
        hours, rem = divmod(rem, 3600)
        mins, secs = divmod(rem, 60)
        self.countdown_label.setText(f"T- {days}g {hours:02d}:{mins:02d}:{secs:02d}")

    def _refresh_toggle_label(self) -> None:
        try:
            parts = self._target_date.split("-")
            date_disp = f"{parts[1]}/{parts[0]}" if len(parts) == 2 else self._target_date
        except Exception:
            date_disp = self._target_date
        self.enabled_chk.setText(f"ARMATO PER {date_disp} {self._target_time}")

    def reload_config(self) -> None:
        """Ricarica `config/cenerentola.json` aggiornando righe, stato e countdown."""
        self._clear_rows()
        self._load_config()
        self._update_countdown()

    def _load_config(self) -> None:
        if not self.config_path.exists():
            self._refresh_toggle_label()
            self._sync_status_badge(False)
            self._add_row("", "")
            return

        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as exc:
            self.feedback_label.setText(f"Errore lettura config: {exc}")
            self.feedback_label.setVisible(True)
            self._add_row("", "")
            return

        self._target_date = str(data.get("target_date") or "12-31").strip()
        self._target_time = str(data.get("target_time") or "23:59:58").strip()
        self._last_run = data.get("last_run")
        self._refresh_toggle_label()

        enabled = bool(data.get("enabled", False))
        self.enabled_chk.setChecked(enabled)
        self._sync_status_badge(enabled)

        messages = data.get("messages", {})
        if not isinstance(messages, dict) or not messages:
            self._add_row("", "")
            return

        for name, msg in messages.items():
            self._add_row(str(name), str(msg))

    def _save_config(self) -> dict[str, Any]:
        messages: dict[str, str] = {}
        for _, name_edit, msg_edit in self._rows:
            name = name_edit.text().strip()
            msg = msg_edit.text().strip()
            if name:
                messages[name] = msg

        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        payload: dict[str, Any] = {
            "enabled": self.enabled_chk.isChecked(),
            "target_date": self._target_date or "12-31",
            "target_time": self._target_time or "23:59:58",
            "messages": messages,
        }
        if self._last_run:
            payload["last_run"] = self._last_run

        with open(self.config_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)

        self._set_badge("SALVATO", accent="green")
        if self._on_log:
            try:
                self._on_log(
                    f"SYS: [Cenerentola] Configurazione salvata ({len(messages)} contatti, "
                    f"{'ARMATO' if payload['enabled'] else 'STANDBY'})."
                )
            except Exception:
                pass
        return payload

    def _run_dry_test(self) -> str:
        self._save_config()
        from actions.protocollo_cenerentola import run_protocollo_cenerentola

        result = run_protocollo_cenerentola(dry_run=True, config_path=self.config_path)
        print(result)
        self.feedback_label.setText(result or "Nessun messaggio da simulare.")
        self.feedback_label.setVisible(True)
        self._set_badge("TEST OK", accent="green")
        if self._on_log:
            try:
                self._on_log(f"SYS: [Cenerentola DRY-RUN]\n{result}")
            except Exception:
                pass
        return result

    # ── Trascinamento finestra frameless ──────────────────────────────────────
    def mousePressEvent(self, event) -> None:
        left_button = getattr(Qt.MouseButton, "LeftButton", getattr(Qt, "LeftButton", 1))
        if event.button() == left_button:
            if hasattr(event, "globalPosition"):
                self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            else:
                self._drag_pos = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        left_button = getattr(Qt.MouseButton, "LeftButton", getattr(Qt, "LeftButton", 1))
        if (event.buttons() & left_button) and self._drag_pos is not None:
            curr = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else event.globalPos()
            self.move(curr - self._drag_pos)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_pos = None
        super().mouseReleaseEvent(event)


__all__ = ["CenerentolaWidget", "CONFIG_PATH"]


if __name__ == "__main__":
    app = QApplication.instance() or QApplication(sys.argv)
    w = CenerentolaWidget()
    w.show()
    sys.exit(app.exec())

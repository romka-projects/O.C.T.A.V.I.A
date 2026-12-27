"""Visualizzatore grafico e tabella interattiva di P.R.I.S.M. per Octavia.
Consente di visualizzare la grafica degli esami e dei CFU con confronto previsioni,
nonché di consultare e interagire direttamente con la tabella completa degli esami
(modifica date appelli, attivazione/disattivazione previsioni, registrazione esami superati).
"""

from __future__ import annotations

import sqlite3
import sys
from datetime import date, datetime
from pathlib import Path

from PyQt6.QtCore import QDate, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDateEdit,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

# Percorso database SQLite di P.R.I.S.M.
DB_PATH = Path.home() / "Desktop" / "P.R.I.S.M.Personal Recorder & Information Study Manager" / "esami.db"

# Palette colori scura moderna (allineata a P.R.I.S.M. e tema Octavia)
COLOR_BG = "#0d1117"
COLOR_CARD = "#161b22"
COLOR_CARD_BORDER = "#30363d"
COLOR_TRACK = "#21262d"
COLOR_TEXT = "#f0f6fc"
COLOR_TEXT_MUTED = "#8b949e"
COLOR_ACCENT = "#6366f1"

COLOR_SUCCESS = "#3fb950"   # Verde esami superati / attuale
COLOR_PLANNED = "#e3b341"   # Ambra previsioni / appelli pianificati
COLOR_REMAINING = "#484f58" # Grigio rimanenti al piano completo

COLOR_YEAR_1 = "#388bfd"    # Blu 1° anno
COLOR_YEAR_2 = "#a371f7"    # Viola 2° anno
COLOR_YEAR_3 = "#2ea043"    # Verde 3° anno
COLOR_EXTRA = "#db61a2"     # Rosa Tesi/Tirocinio


def _days_until(dt_str: str) -> tuple[int | None, str]:
    """Calcola i giorni rimanenti fino alla data GG-MM-AAAA."""
    if not dt_str:
        return None, "--"
    try:
        d = datetime.strptime(dt_str.strip(), "%d-%m-%Y").date()
        delta = (d - date.today()).days
        if delta == 0:
            return 0, "Oggi!"
        elif delta > 0:
            return delta, f"tra {delta} gg"
        else:
            return delta, f"{abs(delta)} gg fa"
    except Exception:
        return None, dt_str


# =========================================================================
# OPERAZIONI DATABASE SQLITE (INTERAZIONE DIRETTA)
# =========================================================================

def db_toggle_exam_completed(subject_name: str) -> bool:
    """Commuta lo stato dell'esame tra superato (fatto=1) e da sostenere (fatto=0)."""
    conn = sqlite3.connect(str(DB_PATH), timeout=5.0)
    cur = conn.cursor()
    cur.execute("SELECT fatto FROM esami WHERE LOWER(nome) = LOWER(?) LIMIT 1", (subject_name,))
    row = cur.fetchone()
    if row:
        new_val = 0 if row[0] == 1 else 1
        cur.execute("UPDATE esami SET fatto = ? WHERE LOWER(nome) = LOWER(?)", (new_val, subject_name))
        if new_val == 1:
            cur.execute("DELETE FROM esami_previsione WHERE LOWER(nome) = LOWER(?)", (subject_name,))
    else:
        today_txt = date.today().strftime("%d-%m-%Y")
        cur.execute("INSERT INTO esami (nome, data, fatto) VALUES (?, ?, 1)", (subject_name, today_txt))
        cur.execute("DELETE FROM esami_previsione WHERE LOWER(nome) = LOWER(?)", (subject_name,))
        new_val = 1
    conn.commit()
    conn.close()
    return bool(new_val)


def db_toggle_forecast(subject_name: str) -> bool:
    """Aggiunge o rimuove un esame dalla tabella delle previsioni."""
    conn = sqlite3.connect(str(DB_PATH), timeout=5.0)
    cur = conn.cursor()
    cur.execute("SELECT 1 FROM esami_previsione WHERE LOWER(nome) = LOWER(?)", (subject_name,))
    exists = cur.fetchone() is not None
    if exists:
        cur.execute("DELETE FROM esami_previsione WHERE LOWER(nome) = LOWER(?)", (subject_name,))
        in_forecast = False
    else:
        cur.execute("INSERT OR IGNORE INTO esami_previsione (nome) VALUES (?)", (subject_name,))
        in_forecast = True
    conn.commit()
    conn.close()
    return in_forecast


def db_add_exam_date(subject_name: str, date_str: str):
    """Aggiunge una nuova data di appello per un esame."""
    conn = sqlite3.connect(str(DB_PATH), timeout=5.0)
    cur = conn.cursor()
    # Se esiste un record vuoto senza data per questa materia, aggiornalo
    cur.execute("SELECT id FROM esami WHERE LOWER(nome) = LOWER(?) AND data = '' AND fatto = 0", (subject_name,))
    undated = cur.fetchone()
    if undated:
        cur.execute("UPDATE esami SET data = ? WHERE id = ?", (date_str, undated[0]))
    else:
        cur.execute("INSERT INTO esami (nome, data, fatto) VALUES (?, ?, 0)", (subject_name, date_str))
    cur.execute("INSERT OR IGNORE INTO esami_previsione (nome) VALUES (?)", (subject_name,))
    conn.commit()
    conn.close()


def db_delete_exam_date(exam_id: int):
    """Rimuove un appello tramite il suo ID numerico."""
    conn = sqlite3.connect(str(DB_PATH), timeout=5.0)
    cur = conn.cursor()
    cur.execute("DELETE FROM esami WHERE id = ?", (exam_id,))
    conn.commit()
    conn.close()


def fetch_all_exams_table_data() -> list[dict]:
    """Estrae la lista completa delle materie del piano con appelli e stato."""
    if not DB_PATH.exists():
        return []

    conn = sqlite3.connect(str(DB_PATH), timeout=5.0)
    cur = conn.cursor()

    cur.execute("SELECT materia, anno, cfu FROM piani_studi ORDER BY anno, materia")
    plan_rows = cur.fetchall()

    cur.execute("SELECT nome FROM esami_previsione")
    forecast_set = {r[0].lower() for r in cur.fetchall()}

    cur.execute("SELECT id, nome, data, fatto FROM esami")
    exam_records = cur.fetchall()
    conn.close()

    # Raggruppa i record di esame per materia
    exams_by_subject = {}
    for eid, name, dt, done in exam_records:
        k = name.strip().lower()
        if k not in exams_by_subject:
            exams_by_subject[k] = []
        exams_by_subject[k].append({"id": eid, "date": (dt or "").strip(), "done": bool(done)})

    results = []
    for subject, year, cfu in plan_rows:
        k = subject.strip().lower()
        records = exams_by_subject.get(k, [])
        is_done = any(r["done"] for r in records)
        in_forecast = (k in forecast_set) and not is_done
        dates = [r["date"] for r in records if r["date"]]

        # Trova la prossima data futura o più recente
        next_date = ""
        min_positive_delta = 99999
        for r in records:
            d_str = r["date"]
            delta, _ = _days_until(d_str)
            if delta is not None and delta >= 0 and delta < min_positive_delta:
                min_positive_delta = delta
                next_date = d_str
        if not next_date and dates:
            next_date = dates[0]

        results.append({
            "subject": subject,
            "year": year,
            "cfu": cfu,
            "is_done": is_done,
            "in_forecast": in_forecast,
            "next_date": next_date,
            "all_dates": dates,
            "records": records,
        })

    return results


def _fetch_study_data() -> dict:
    """Legge ed estrae i dati completi con previsioni e differenze da esami.db."""
    if not DB_PATH.exists():
        return {}

    conn = sqlite3.connect(str(DB_PATH), timeout=5.0)
    cur = conn.cursor()

    # 1. ESAMI
    cur.execute("SELECT COUNT(DISTINCT nome) FROM esami WHERE fatto = 1")
    completed_exams = cur.fetchone()[0]

    cur.execute("SELECT nome_piano, SUM(cfu), COUNT(DISTINCT materia) FROM piani_studi GROUP BY nome_piano LIMIT 1")
    p_row = cur.fetchone()
    plan_name = p_row[0] if p_row else "Triennale"
    total_exams = p_row[2] if p_row else 25

    cur.execute("""
        SELECT COUNT(*) FROM esami_previsione
        WHERE nome COLLATE NOCASE NOT IN (SELECT DISTINCT nome COLLATE NOCASE FROM esami WHERE fatto = 1)
    """)
    forecast_exams = cur.fetchone()[0]
    planned_exams = min(completed_exams + forecast_exams, total_exams)
    remaining_exams = max(0, total_exams - planned_exams)

    # 2. CFU
    cur.execute("""
        SELECT COALESCE(SUM(cfu), 0) FROM piani_studi
        WHERE nome_piano = ? AND materia COLLATE NOCASE IN (SELECT DISTINCT nome COLLATE NOCASE FROM esami WHERE fatto = 1)
    """, (plan_name,))
    completed_subject_cfu = cur.fetchone()[0]

    cur.execute("""
        SELECT COALESCE(SUM(cfu), 0) FROM attivita_extra
        WHERE nome_piano = ? AND nome COLLATE NOCASE IN (SELECT DISTINCT nome COLLATE NOCASE FROM esami WHERE fatto = 1)
    """, (plan_name,))
    completed_extra_cfu = cur.fetchone()[0]
    completed_cfu = completed_subject_cfu + completed_extra_cfu

    cur.execute("SELECT COALESCE(SUM(cfu), 0) FROM piani_studi WHERE nome_piano = ?", (plan_name,))
    subject_total_cfu = cur.fetchone()[0]
    cur.execute("SELECT COALESCE(SUM(cfu), 0) FROM attivita_extra WHERE nome_piano = ?", (plan_name,))
    extra_total_cfu = cur.fetchone()[0]
    total_cfu = subject_total_cfu + extra_total_cfu

    # Calcolo CFU delle Previsioni
    forecast_subjects = """
        SELECT nome FROM esami_previsione
        WHERE nome COLLATE NOCASE NOT IN (SELECT DISTINCT nome COLLATE NOCASE FROM esami WHERE fatto = 1)
    """
    cur.execute(f"""
        SELECT COALESCE(SUM(cfu), 0) FROM piani_studi
        WHERE nome_piano = ? AND materia COLLATE NOCASE IN ({forecast_subjects})
    """, (plan_name,))
    subject_forecast_cfu = cur.fetchone()[0]

    cur.execute(f"""
        SELECT COALESCE(SUM(cfu), 0) FROM attivita_extra
        WHERE nome_piano = ? AND nome COLLATE NOCASE IN ({forecast_subjects})
    """, (plan_name,))
    extra_forecast_cfu = cur.fetchone()[0]
    forecast_cfu = subject_forecast_cfu + extra_forecast_cfu

    planned_cfu = min(completed_cfu + forecast_cfu, total_cfu)
    remaining_cfu = max(0, total_cfu - planned_cfu)

    cur.execute("""
        SELECT anno, COALESCE(SUM(cfu), 0) FROM piani_studi
        WHERE nome_piano = ? AND materia COLLATE NOCASE IN (SELECT DISTINCT nome COLLATE NOCASE FROM esami WHERE fatto = 1)
        GROUP BY anno ORDER BY anno
    """, (plan_name,))
    cfu_by_year = {row[0]: row[1] for row in cur.fetchall()}

    conn.close()

    return {
        "completed_exams": completed_exams,
        "forecast_exams": forecast_exams,
        "planned_exams": planned_exams,
        "total_exams": total_exams,
        "remaining_exams": remaining_exams,
        "completed_cfu": completed_cfu,
        "forecast_cfu": forecast_cfu,
        "planned_cfu": planned_cfu,
        "total_cfu": total_cfu,
        "remaining_cfu": remaining_cfu,
        "cfu_by_year": cfu_by_year,
        "completed_extra_cfu": completed_extra_cfu,
    }


# =========================================================================
# WIDGET GRAFICI (CIAMBELLE, BARRE COMPARATIVE E METRICHE)
# =========================================================================

class DonutSlice:
    def __init__(self, label: str, value: float, color: str, detail: str = ""):
        self.label = label
        self.value = value
        self.color = color
        self.detail = detail


class DonutChartWidget(QWidget):
    """Widget grafico a ciambella fluido e anti-aliasato."""

    def __init__(
        self,
        slices: list[DonutSlice],
        total: float,
        center_title: str,
        center_subtitle: str,
        size: int = 170,
        stroke_width: int = 18,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.slices = slices
        self.total = max(1.0, float(total))
        self.center_title = center_title
        self.center_subtitle = center_subtitle
        self.size_val = size
        self.stroke_width = stroke_width
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def set_data(self, slices: list[DonutSlice], total: float, center_title: str, center_subtitle: str):
        self.slices = slices
        self.total = max(1.0, float(total))
        self.center_title = center_title
        self.center_subtitle = center_subtitle
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        w = float(self.width())
        h = float(self.height())
        pad = float(self.stroke_width) / 2.0 + 4.0
        ring_rect = QRectF(pad, pad, w - 2.0 * pad, h - 2.0 * pad)

        # 1. Anello di fondo (track ring scuro - target 100% piano di studi)
        bg_pen = QPen(QColor(COLOR_TRACK), self.stroke_width)
        bg_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        painter.setPen(bg_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawArc(ring_rect, 0, 360 * 16)

        # 2. Archi colorati delle fette
        start_angle = 90 * 16
        used = 0.0

        for s in self.slices:
            if s.value <= 0:
                continue
            draw_val = min(s.value, max(0.0, self.total - used))
            if draw_val <= 0:
                continue
            span_angle = int(-360.0 * 16.0 * (draw_val / self.total))

            slice_pen = QPen(QColor(s.color), self.stroke_width)
            slice_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            painter.setPen(slice_pen)
            painter.drawArc(ring_rect, start_angle, span_angle)

            start_angle += span_angle
            used += draw_val

        # 3. Testo centrale (Percentuale e Dettaglio/Delta)
        font_title = QFont("Segoe UI", 15, QFont.Weight.Bold)
        painter.setFont(font_title)
        painter.setPen(QColor(COLOR_TEXT))
        text_w = w - 2.0 * (pad + self.stroke_width)
        center_rect = QRectF((w - text_w) / 2.0, h * 0.32, text_w, 28)
        painter.drawText(center_rect, Qt.AlignmentFlag.AlignCenter, self.center_title)

        font_sub = QFont("Segoe UI", 8, QFont.Weight.Normal)
        painter.setFont(font_sub)
        painter.setPen(QColor(COLOR_TEXT_MUTED))
        sub_rect = QRectF((w - text_w) / 2.0, center_rect.bottom(), text_w, 20)
        painter.drawText(sub_rect, Qt.AlignmentFlag.AlignCenter, self.center_subtitle)

        painter.end()


class ComparisonBarWidget(QWidget):
    """Barra di avanzamento visuale orizzontale che evidenzia lo scarto tra attuale, previsioni e piano completo."""

    def __init__(self, completed: float = 0, forecast: float = 0, total: float = 1, parent=None):
        super().__init__(parent)
        self.completed = completed
        self.forecast = forecast
        self.total = max(1.0, float(total))
        self.setFixedHeight(20)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def set_values(self, completed: float, forecast: float, total: float):
        self.completed = completed
        self.forecast = forecast
        self.total = max(1.0, float(total))
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = float(self.width())
        h = 12.0
        y = 4.0
        r = 4.0

        # Fondo: Piano Completo (100%)
        bg_rect = QRectF(0, y, w, h)
        bg_path = QPainterPath()
        bg_path.addRoundedRect(bg_rect, r, r)
        painter.fillPath(bg_path, QColor(COLOR_TRACK))

        # Quota con Previsioni (Completati + Previsioni)
        planned_total = min(self.total, self.completed + self.forecast)
        w_planned = (planned_total / self.total) * w
        if w_planned > 0:
            plan_rect = QRectF(0, y, w_planned, h)
            plan_path = QPainterPath()
            plan_path.addRoundedRect(plan_rect, r, r)
            painter.fillPath(plan_path, QColor(COLOR_PLANNED))

        # Quota Attuale (Superati)
        w_comp = (min(self.total, self.completed) / self.total) * w
        if w_comp > 0:
            comp_rect = QRectF(0, y, w_comp, h)
            comp_path = QPainterPath()
            comp_path.addRoundedRect(comp_rect, r, r)
            painter.fillPath(comp_path, QColor(COLOR_SUCCESS))

        # Bordo
        pen = QPen(QColor(COLOR_CARD_BORDER), 1)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(bg_rect, r, r)

        painter.end()


class ComparisonStatsWidget(QWidget):
    """Pannello comparativo a 3 metriche: Stato Attuale, Delta Previsioni, Scarto al 100%."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 2)
        layout.setSpacing(6)

        self.col_actual = self._create_col("Attuale", COLOR_SUCCESS)
        layout.addWidget(self.col_actual["frame"])

        self.col_delta = self._create_col("Delta Previsioni", COLOR_PLANNED)
        layout.addWidget(self.col_delta["frame"])

        self.col_target = self._create_col("Mancanti (100%)", COLOR_TEXT_MUTED)
        layout.addWidget(self.col_target["frame"])

    def _create_col(self, title: str, accent_color: str):
        f = QFrame()
        f.setStyleSheet(f"""
            QFrame {{
                background-color: {COLOR_BG};
                border: 1px solid {COLOR_CARD_BORDER};
                border-radius: 6px;
            }}
        """)
        l = QVBoxLayout(f)
        l.setContentsMargins(6, 4, 6, 4)
        l.setSpacing(1)

        t_lbl = QLabel(title)
        t_lbl.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
        t_lbl.setStyleSheet(f"color: {COLOR_TEXT_MUTED}; border: none; background: transparent;")
        t_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l.addWidget(t_lbl)

        v_lbl = QLabel("-")
        v_lbl.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
        v_lbl.setStyleSheet(f"color: {accent_color}; border: none; background: transparent;")
        v_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l.addWidget(v_lbl)

        return {"frame": f, "val": v_lbl}

    def set_data(self, actual_text: str, delta_text: str, target_text: str):
        self.col_actual["val"].setText(actual_text)
        self.col_delta["val"].setText(delta_text)
        self.col_target["val"].setText(target_text)


class LegendItemWidget(QWidget):
    """Badge pillola colorata con etichetta e valore numerico per la legenda."""

    def __init__(self, label: str, value_text: str, color: str, parent: QWidget | None = None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(6)

        dot = QFrame()
        dot.setFixedSize(10, 10)
        dot.setStyleSheet(f"background-color: {color}; border-radius: 5px;")
        layout.addWidget(dot)

        lbl = QLabel(label)
        lbl.setFont(QFont("Segoe UI", 9))
        lbl.setStyleSheet(f"color: {COLOR_TEXT_MUTED}; border: none; background: transparent;")
        layout.addWidget(lbl)

        val = QLabel(value_text)
        val.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        val.setStyleSheet(f"color: {COLOR_TEXT}; border: none; background: transparent;")
        layout.addWidget(val)

        layout.addStretch()


# =========================================================================
# MODALE DI GESTIONE DATE APPELLI
# =========================================================================

class ExamDateDialog(QDialog):
    """Finestra di dialogo modale per visualizzare, aggiungere e rimuovere appelli per una materia."""

    def __init__(self, subject_name: str, on_changed_callback=None, parent=None):
        super().__init__(parent)
        self.subject_name = subject_name
        self.on_changed_callback = on_changed_callback

        self.setWindowTitle(f"Appelli • {subject_name}")
        self.setMinimumSize(420, 340)
        self.setStyleSheet(f"""
            QDialog {{
                background-color: {COLOR_BG};
                color: {COLOR_TEXT};
                font-family: 'Segoe UI';
            }}
        """)

        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(20, 20, 20, 20)
        self.layout.setSpacing(14)

        # Header
        t_lbl = QLabel(f"Gestione Appelli: {subject_name}")
        t_lbl.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        t_lbl.setStyleSheet(f"color: {COLOR_TEXT};")
        self.layout.addWidget(t_lbl)

        # Elenco date esistenti
        self.dates_frame = QFrame()
        self.dates_frame.setStyleSheet(f"""
            QFrame {{
                background-color: {COLOR_CARD};
                border: 1px solid {COLOR_CARD_BORDER};
                border-radius: 8px;
            }}
        """)
        self.dates_layout = QVBoxLayout(self.dates_frame)
        self.dates_layout.setContentsMargins(12, 10, 12, 10)
        self.dates_layout.setSpacing(6)
        self.layout.addWidget(self.dates_frame)

        # Form aggiunta nuova data
        add_box = QFrame()
        add_box.setStyleSheet(f"""
            QFrame {{
                background-color: {COLOR_CARD};
                border: 1px solid {COLOR_CARD_BORDER};
                border-radius: 8px;
            }}
        """)
        ab_layout = QHBoxLayout(add_box)
        ab_layout.setContentsMargins(12, 8, 12, 8)
        ab_layout.setSpacing(10)

        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDate(QDate.currentDate())
        self.date_edit.setDisplayFormat("dd-MM-yyyy")
        self.date_edit.setStyleSheet(f"""
            QDateEdit {{
                background-color: {COLOR_BG};
                color: {COLOR_TEXT};
                border: 1px solid {COLOR_CARD_BORDER};
                border-radius: 5px;
                padding: 4px 8px;
            }}
        """)
        ab_layout.addWidget(self.date_edit)

        add_btn = QPushButton("+ Aggiungi Appello")
        add_btn.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        add_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLOR_ACCENT};
                color: #ffffff;
                border: none;
                border-radius: 5px;
                padding: 6px 14px;
            }}
            QPushButton:hover {{
                background-color: #4f46e5;
            }}
        """)
        add_btn.clicked.connect(self._add_date)
        ab_layout.addWidget(add_btn)

        self.layout.addWidget(add_box)

        # Footer Chiudi
        f_layout = QHBoxLayout()
        f_layout.addStretch()
        close_btn = QPushButton("Chiudi")
        close_btn.setFont(QFont("Segoe UI", 9))
        close_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLOR_CARD};
                color: {COLOR_TEXT};
                border: 1px solid {COLOR_CARD_BORDER};
                border-radius: 6px;
                padding: 6px 18px;
            }}
            QPushButton:hover {{
                background-color: #21262d;
            }}
        """)
        close_btn.clicked.connect(self.accept)
        f_layout.addWidget(close_btn)
        self.layout.addLayout(f_layout)

        self._refresh_dates_list()

    def _clear_layout(self, layout):
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

    def _refresh_dates_list(self):
        self._clear_layout(self.dates_layout)

        conn = sqlite3.connect(str(DB_PATH), timeout=5.0)
        cur = conn.cursor()
        cur.execute("SELECT id, data, fatto FROM esami WHERE LOWER(nome) = LOWER(?) ORDER BY data ASC", (self.subject_name,))
        rows = cur.fetchall()
        conn.close()

        if not rows or all(not r[1] for r in rows):
            no_lbl = QLabel("Nessun appello pianificato per questa materia.")
            no_lbl.setStyleSheet(f"color: {COLOR_TEXT_MUTED}; font-style: italic;")
            self.dates_layout.addWidget(no_lbl)
            return

        for eid, dt_str, fatto in rows:
            if not dt_str:
                continue
            delta, badge_txt = _days_until(dt_str)
            row_widget = QWidget()
            rw_layout = QHBoxLayout(row_widget)
            rw_layout.setContentsMargins(0, 2, 0, 2)

            d_lbl = QLabel(f"📅 {dt_str}  ({badge_txt})")
            d_lbl.setFont(QFont("Segoe UI", 9))
            d_lbl.setStyleSheet(f"color: {COLOR_TEXT};")
            rw_layout.addWidget(d_lbl)

            rw_layout.addStretch()

            del_btn = QPushButton("Elimina")
            del_btn.setFont(QFont("Segoe UI", 8))
            del_btn.setStyleSheet("""
                QPushButton {
                    background-color: #b91c1c;
                    color: #ffffff;
                    border: none;
                    border-radius: 4px;
                    padding: 3px 8px;
                }
                QPushButton:hover {
                    background-color: #dc2626;
                }
            """)
            del_btn.clicked.connect(lambda _, x=eid: self._delete_date(x))
            rw_layout.addWidget(del_btn)

            self.dates_layout.addWidget(row_widget)

    def _add_date(self):
        dt_str = self.date_edit.date().toString("dd-MM-yyyy")
        db_add_exam_date(self.subject_name, dt_str)
        self._refresh_dates_list()
        if self.on_changed_callback:
            self.on_changed_callback()

    def _delete_date(self, exam_id: int):
        db_delete_exam_date(exam_id)
        self._refresh_dates_list()
        if self.on_changed_callback:
            self.on_changed_callback()


# =========================================================================
# SEZIONE TABELLA ESAMI INTERATTIVA
# =========================================================================

class ExamTableSection(QWidget):
    """Widget con la tabella completa di tutte le materie ed esami con azioni interattive."""

    def __init__(self, on_change_callback=None, parent=None):
        super().__init__(parent)
        self.on_change_callback = on_change_callback
        self.all_data = []
        self.current_filter = "all"
        self.search_text = ""

        self._build_ui()
        self.refresh()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        # Toolbar superiore con ricerca e filtri
        top_bar = QFrame()
        top_bar.setStyleSheet(f"""
            QFrame {{
                background-color: {COLOR_CARD};
                border: 1px solid {COLOR_CARD_BORDER};
                border-radius: 8px;
            }}
        """)
        tb_layout = QHBoxLayout(top_bar)
        tb_layout.setContentsMargins(12, 8, 12, 8)
        tb_layout.setSpacing(10)

        # Campo di ricerca dinamico
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("🔍 Cerca materia (es. Genetica, Biochimica, Igiene)...")
        self.search_input.setStyleSheet(f"""
            QLineEdit {{
                background-color: {COLOR_BG};
                color: {COLOR_TEXT};
                border: 1px solid {COLOR_CARD_BORDER};
                border-radius: 6px;
                padding: 6px 12px;
                min-width: 260px;
            }}
            QLineEdit:focus {{
                border-color: {COLOR_ACCENT};
            }}
        """)
        self.search_input.textChanged.connect(self._on_search_changed)
        tb_layout.addWidget(self.search_input)

        tb_layout.addSpacing(8)

        # Filtri di stato
        self.btn_f_all = QPushButton("Tutti")
        self.btn_f_all.clicked.connect(lambda: self._set_filter("all"))
        tb_layout.addWidget(self.btn_f_all)

        self.btn_f_todo = QPushButton("Da sostenere")
        self.btn_f_todo.clicked.connect(lambda: self._set_filter("todo"))
        tb_layout.addWidget(self.btn_f_todo)

        self.btn_f_prev = QPushButton("In Previsione")
        self.btn_f_prev.clicked.connect(lambda: self._set_filter("prev"))
        tb_layout.addWidget(self.btn_f_prev)

        self.btn_f_done = QPushButton("Superati")
        self.btn_f_done.clicked.connect(lambda: self._set_filter("done"))
        tb_layout.addWidget(self.btn_f_done)

        tb_layout.addStretch()

        self.summary_badge = QLabel("Caricamento...")
        self.summary_badge.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        self.summary_badge.setStyleSheet(f"color: {COLOR_TEXT_MUTED}; border: none;")
        tb_layout.addWidget(self.summary_badge)

        layout.addWidget(top_bar)

        # Tabella QTableWidget moderna
        self.table = QTableWidget()
        self.table.setColumnCount(8)
        self.table.setHorizontalHeaderLabels([
            "Materia", "Anno", "CFU", "Stato Esame", "Data Appello", "Previsione", "Verbalizza", "Appelli"
        ])
        self.table.setStyleSheet(f"""
            QTableWidget {{
                background-color: {COLOR_CARD};
                color: {COLOR_TEXT};
                gridline-color: {COLOR_CARD_BORDER};
                border: 1px solid {COLOR_CARD_BORDER};
                border-radius: 8px;
                selection-background-color: #1e1b4b;
            }}
            QHeaderView::section {{
                background-color: #1a202c;
                color: #f0f6fc;
                font-weight: bold;
                font-size: 11px;
                padding: 6px 8px;
                border: 1px solid {COLOR_CARD_BORDER};
            }}
            QScrollBar:vertical {{
                background: {COLOR_CARD};
                width: 10px;
            }}
            QScrollBar::handle:vertical {{
                background: {COLOR_CARD_BORDER};
                border-radius: 5px;
            }}
        """)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(True)

        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)  # Materia
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents) # Anno
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents) # CFU
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents) # Stato
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents) # Data
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents) # Previsione
        header.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents) # Verbalizza
        header.setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents) # Appelli

        layout.addWidget(self.table)
        self._update_filter_button_styles()

    def _set_filter(self, filter_name: str):
        self.current_filter = filter_name
        self._update_filter_button_styles()
        self._populate_rows()

    def _on_search_changed(self, text: str):
        self.search_text = text.strip().lower()
        self._populate_rows()

    def _update_filter_button_styles(self):
        active_style = f"""
            QPushButton {{
                background-color: {COLOR_ACCENT};
                color: #ffffff;
                font-weight: bold;
                border: none;
                border-radius: 5px;
                padding: 5px 12px;
            }}
        """
        inactive_style = f"""
            QPushButton {{
                background-color: {COLOR_BG};
                color: {COLOR_TEXT_MUTED};
                border: 1px solid {COLOR_CARD_BORDER};
                border-radius: 5px;
                padding: 5px 12px;
            }}
            QPushButton:hover {{
                background-color: #21262d;
                color: {COLOR_TEXT};
            }}
        """
        self.btn_f_all.setStyleSheet(active_style if self.current_filter == "all" else inactive_style)
        self.btn_f_todo.setStyleSheet(active_style if self.current_filter == "todo" else inactive_style)
        self.btn_f_prev.setStyleSheet(active_style if self.current_filter == "prev" else inactive_style)
        self.btn_f_done.setStyleSheet(active_style if self.current_filter == "done" else inactive_style)

    def refresh(self):
        """Ricarica tutti i record delle materie e aggiorna la tabella."""
        self.all_data = fetch_all_exams_table_data()

        done_cnt = sum(1 for d in self.all_data if d["is_done"])
        prev_cnt = sum(1 for d in self.all_data if d["in_forecast"])
        todo_cnt = len(self.all_data) - done_cnt

        self.btn_f_all.setText(f"Tutti ({len(self.all_data)})")
        self.btn_f_todo.setText(f"Da sostenere ({todo_cnt})")
        self.btn_f_prev.setText(f"In Previsione ({prev_cnt})")
        self.btn_f_done.setText(f"Superati ({done_cnt})")

        self.summary_badge.setText(
            f"Totale: {len(self.all_data)} esami  |  ✓ Superati: {done_cnt}  |  ★ Previsioni: {prev_cnt}  |  Mancanti: {todo_cnt - prev_cnt}"
        )

        self._populate_rows()

    def _populate_rows(self):
        self.table.setRowCount(0)

        filtered = []
        for d in self.all_data:
            # Filtro ricerca testuale
            if self.search_text and self.search_text not in d["subject"].lower():
                continue

            # Filtro stato
            if self.current_filter == "done" and not d["is_done"]:
                continue
            elif self.current_filter == "todo" and d["is_done"]:
                continue
            elif self.current_filter == "prev" and not d["in_forecast"]:
                continue

            filtered.append(d)

        self.table.setRowCount(len(filtered))

        for row, item in enumerate(filtered):
            subject = item["subject"]
            is_done = item["is_done"]
            in_forecast = item["in_forecast"]

            # 0. Materia
            sub_cell = QTableWidgetItem(subject)
            sub_cell.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold if is_done else QFont.Weight.Normal))
            sub_cell.setForeground(QColor(COLOR_TEXT if not is_done else "#9ca3af"))
            self.table.setItem(row, 0, sub_cell)

            # 1. Anno
            yr_cell = QTableWidgetItem(f"{item['year']}° Anno")
            yr_cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            yr_cell.setForeground(QColor(COLOR_TEXT_MUTED))
            self.table.setItem(row, 1, yr_cell)

            # 2. CFU
            cfu_cell = QTableWidgetItem(f"{item['cfu']} CFU")
            cfu_cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            cfu_cell.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
            cfu_cell.setForeground(QColor(COLOR_TEXT))
            self.table.setItem(row, 2, cfu_cell)

            # 3. Badge Stato
            status_widget = QWidget()
            sw_layout = QHBoxLayout(status_widget)
            sw_layout.setContentsMargins(4, 2, 4, 2)
            sw_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge = QLabel()
            badge.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
            if is_done:
                badge.setText("SUPERATO")
                badge.setStyleSheet("background-color: #064e3b; color: #34d399; border-radius: 4px; padding: 3px 8px;")
            elif in_forecast:
                badge.setText("IN PREVISIONE")
                badge.setStyleSheet("background-color: #78350f; color: #fcd34d; border-radius: 4px; padding: 3px 8px;")
            else:
                badge.setText("DA SOSTENERE")
                badge.setStyleSheet("background-color: #1e293b; color: #94a3b8; border-radius: 4px; padding: 3px 8px;")
            sw_layout.addWidget(badge)
            self.table.setCellWidget(row, 3, status_widget)

            # 4. Prossima Data Appello & Countdown
            dt_txt = item["next_date"] or "--"
            delta, ctd_txt = _days_until(item["next_date"])
            date_cell = QTableWidgetItem(f"{dt_txt} ({ctd_txt})" if item["next_date"] else "--")
            date_cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if delta is not None and delta <= 7 and delta >= 0 and not is_done:
                date_cell.setForeground(QColor("#fbbf24"))
                date_cell.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            else:
                date_cell.setForeground(QColor(COLOR_TEXT_MUTED if not is_done else "#6b7280"))
            self.table.setItem(row, 4, date_cell)

            # 5. Bottone Previsione (★ / ☆)
            prev_btn = QPushButton("★ Attiva" if in_forecast else "☆ Includi")
            prev_btn.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
            if is_done:
                prev_btn.setEnabled(False)
                prev_btn.setStyleSheet("background: transparent; color: #4b5563; border: none;")
            elif in_forecast:
                prev_btn.setStyleSheet("""
                    QPushButton {
                        background-color: #d97706;
                        color: #ffffff;
                        border: none;
                        border-radius: 4px;
                        padding: 3px 8px;
                    }
                    QPushButton:hover {
                        background-color: #b45309;
                    }
                """)
            else:
                prev_btn.setStyleSheet(f"""
                    QPushButton {{
                        background-color: {COLOR_BG};
                        color: #fcd34d;
                        border: 1px solid #78350f;
                        border-radius: 4px;
                        padding: 3px 8px;
                    }}
                    QPushButton:hover {{
                        background-color: #21262d;
                    }}
                """)
            prev_btn.clicked.connect(lambda _, s=subject: self._toggle_forecast(s))
            self.table.setCellWidget(row, 5, prev_btn)

            # 6. Bottone Superato (✓ / ↩)
            done_btn = QPushButton("↩ Annulla" if is_done else "✓ Superato")
            done_btn.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
            if is_done:
                done_btn.setStyleSheet("""
                    QPushButton {
                        background-color: #1f2937;
                        color: #9ca3af;
                        border: 1px solid #374151;
                        border-radius: 4px;
                        padding: 3px 8px;
                    }
                    QPushButton:hover {
                        background-color: #374151;
                        color: #f3f4f6;
                    }
                """)
            else:
                done_btn.setStyleSheet("""
                    QPushButton {
                        background-color: #15803d;
                        color: #ffffff;
                        border: none;
                        border-radius: 4px;
                        padding: 3px 8px;
                    }
                    QPushButton:hover {
                        background-color: #16a34a;
                    }
                """)
            done_btn.clicked.connect(lambda _, s=subject: self._toggle_completed(s))
            self.table.setCellWidget(row, 6, done_btn)

            # 7. Bottone Gestione Date Appelli
            dates_btn = QPushButton("📅 Appelli")
            dates_btn.setFont(QFont("Segoe UI", 8))
            dates_btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {COLOR_BG};
                    color: {COLOR_TEXT};
                    border: 1px solid {COLOR_CARD_BORDER};
                    border-radius: 4px;
                    padding: 3px 8px;
                }}
                QPushButton:hover {{
                    background-color: #21262d;
                    border-color: #6366f1;
                }}
            """)
            dates_btn.clicked.connect(lambda _, s=subject: self._open_date_dialog(s))
            self.table.setCellWidget(row, 7, dates_btn)

            self.table.setRowHeight(row, 38)

    def _toggle_completed(self, subject: str):
        db_toggle_exam_completed(subject)
        self.refresh()
        if self.on_change_callback:
            self.on_change_callback()

    def _toggle_forecast(self, subject: str):
        db_toggle_forecast(subject)
        self.refresh()
        if self.on_change_callback:
            self.on_change_callback()

    def _open_date_dialog(self, subject: str):
        dlg = ExamDateDialog(subject, on_changed_callback=self._on_dates_changed, parent=self)
        dlg.exec()

    def _on_dates_changed(self):
        self.refresh()
        if self.on_change_callback:
            self.on_change_callback()


# =========================================================================
# FINESTRA PRINCIPALE (GRAFICA & TABELLA INTERATTIVA CON STACKED WIDGET)
# =========================================================================

class PrismDonutViewerWindow(QWidget):
    """Finestra con navigazione tra Grafica di studio e Tabella Esami interattiva."""

    def __init__(self, target_filter: str = "all", view_mode: str = "comparison"):
        super().__init__()
        self.target_filter = target_filter.lower()
        self.view_mode = view_mode.lower()
        self.cached_data = {}

        self.setWindowTitle("P.R.I.S.M. - Personal Recorder & Information Study Manager")
        self.setMinimumSize(980, 660)
        self.setStyleSheet(f"background-color: {COLOR_BG}; font-family: 'Segoe UI';")

        self.exam_donut = None
        self.cfu_donut = None
        self.exam_bar = None
        self.cfu_bar = None
        self.exam_stats = None
        self.cfu_stats = None
        self.exam_legend_layout = None
        self.cfu_legend_layout = None

        self._build_ui()

        # Determina la pagina iniziale in base agli argomenti CLI
        if self.target_filter in ("table", "tabella"):
            self._switch_nav_page(1)
            self.set_view_filter("all")
        else:
            self._switch_nav_page(0)
            self.set_view_filter(self.target_filter)

        self.set_comparison_mode(self.view_mode)
        self._last_db_mtime = DB_PATH.stat().st_mtime if DB_PATH.exists() else 0
        self.refresh_data()

        # Timer sincronizzazione automatica in tempo reale con esami.db
        self._sync_timer = QTimer(self)
        self._sync_timer.setInterval(1000)
        self._sync_timer.timeout.connect(self._check_db_updates)
        self._sync_timer.start()

    def _check_db_updates(self):
        if not DB_PATH.exists():
            return
        try:
            mtime = DB_PATH.stat().st_mtime
            if mtime != self._last_db_mtime:
                self._last_db_mtime = mtime
                self.refresh_data()
        except Exception:
            pass

    def _build_ui(self):
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(24, 18, 24, 18)
        root_layout.setSpacing(12)

        # Header principale con Navigazione a Schede
        header_widget = QWidget()
        h_layout = QHBoxLayout(header_widget)
        h_layout.setContentsMargins(0, 0, 0, 0)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)

        title_lbl = QLabel("P.R.I.S.M.")
        title_lbl.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        title_lbl.setStyleSheet(f"color: {COLOR_TEXT};")
        title_box.addWidget(title_lbl)

        sub_lbl = QLabel("Personal Recorder & Information Study Manager")
        sub_lbl.setFont(QFont("Segoe UI", 9))
        sub_lbl.setStyleSheet(f"color: {COLOR_TEXT_MUTED};")
        title_box.addWidget(sub_lbl)

        h_layout.addLayout(title_box)
        h_layout.addStretch()

        # Selettore Sezione: [📊 Grafica & Confronto] vs [📋 Tabella Esami]
        nav_frame = QFrame()
        nav_frame.setStyleSheet(f"""
            QFrame {{
                background-color: {COLOR_CARD};
                border: 1px solid {COLOR_CARD_BORDER};
                border-radius: 8px;
            }}
        """)
        nf_layout = QHBoxLayout(nav_frame)
        nf_layout.setContentsMargins(6, 4, 6, 4)
        nf_layout.setSpacing(6)

        self.btn_nav_charts = QPushButton("📊 Grafica & Differenze")
        self.btn_nav_charts.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        self.btn_nav_charts.clicked.connect(lambda: self._switch_nav_page(0))
        nf_layout.addWidget(self.btn_nav_charts)

        self.btn_nav_table = QPushButton("📋 Tabella Esami Interattiva")
        self.btn_nav_table.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        self.btn_nav_table.clicked.connect(lambda: self._switch_nav_page(1))
        nf_layout.addWidget(self.btn_nav_table)

        h_layout.addWidget(nav_frame)
        h_layout.addSpacing(10)

        badge = QLabel("OCTAVIA STUDY PLUGIN")
        badge.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        badge.setStyleSheet(
            f"color: {COLOR_ACCENT}; background-color: #1e1b4b; border: 1px solid #4338ca; "
            f"border-radius: 6px; padding: 5px 10px;"
        )
        h_layout.addWidget(badge)
        root_layout.addWidget(header_widget)

        # STACKED WIDGET CON LE DUE PAGINE:
        # Pagina 0: Grafica & Differenze
        # Pagina 1: Tabella Esami Interattiva
        self.stacked_widget = QStackedWidget()

        # -------------------------------------------------------------
        # PAGINA 0: GRAFICA & DIFFERENZE
        # -------------------------------------------------------------
        charts_page = QWidget()
        cp_layout = QVBoxLayout(charts_page)
        cp_layout.setContentsMargins(0, 0, 0, 0)
        cp_layout.setSpacing(12)

        # Barra Controlli per la grafica
        control_bar = QFrame()
        control_bar.setStyleSheet(f"""
            QFrame {{
                background-color: {COLOR_CARD};
                border: 1px solid {COLOR_CARD_BORDER};
                border-radius: 8px;
            }}
        """)
        c_layout = QHBoxLayout(control_bar)
        c_layout.setContentsMargins(10, 6, 10, 6)
        c_layout.setSpacing(8)

        lbl_target = QLabel("Sezione:")
        lbl_target.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        lbl_target.setStyleSheet(f"color: {COLOR_TEXT_MUTED}; border: none;")
        c_layout.addWidget(lbl_target)

        self.btn_filter_all = QPushButton("Tutta la grafica")
        self.btn_filter_all.clicked.connect(lambda: self.set_view_filter("all"))
        c_layout.addWidget(self.btn_filter_all)

        self.btn_filter_exams = QPushButton("Grafica Esami")
        self.btn_filter_exams.clicked.connect(lambda: self.set_view_filter("exams"))
        c_layout.addWidget(self.btn_filter_exams)

        self.btn_filter_cfu = QPushButton("Grafica CFU")
        self.btn_filter_cfu.clicked.connect(lambda: self.set_view_filter("cfu"))
        c_layout.addWidget(self.btn_filter_cfu)

        c_layout.addSpacing(12)
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setStyleSheet(f"color: {COLOR_CARD_BORDER};")
        c_layout.addWidget(sep)
        c_layout.addSpacing(12)

        lbl_mode = QLabel("Confronto:")
        lbl_mode.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        lbl_mode.setStyleSheet(f"color: {COLOR_TEXT_MUTED}; border: none;")
        c_layout.addWidget(lbl_mode)

        self.btn_mode_actual = QPushButton("Reale (Attuale)")
        self.btn_mode_actual.clicked.connect(lambda: self.set_comparison_mode("actual"))
        c_layout.addWidget(self.btn_mode_actual)

        self.btn_mode_forecast = QPushButton("Con Previsioni")
        self.btn_mode_forecast.clicked.connect(lambda: self.set_comparison_mode("forecast"))
        c_layout.addWidget(self.btn_mode_forecast)

        self.btn_mode_compare = QPushButton("Confronto Differenze")
        self.btn_mode_compare.clicked.connect(lambda: self.set_comparison_mode("comparison"))
        c_layout.addWidget(self.btn_mode_compare)

        c_layout.addStretch()
        cp_layout.addWidget(control_bar)

        # Griglia con le 2 Card Ciambella
        cards_layout = QHBoxLayout()
        cards_layout.setSpacing(16)

        # CARD 1: PERCORSO ESAMI
        self.exam_card = QFrame()
        self.exam_card.setStyleSheet(f"""
            QFrame#ExamCard {{
                background-color: {COLOR_CARD};
                border: 1px solid {COLOR_CARD_BORDER};
                border-radius: 12px;
            }}
        """)
        self.exam_card.setObjectName("ExamCard")
        exam_card_layout = QVBoxLayout(self.exam_card)
        exam_card_layout.setContentsMargins(16, 12, 16, 14)
        exam_card_layout.setSpacing(8)

        exam_title = QLabel("Percorso Esami")
        exam_title.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        exam_title.setStyleSheet(f"color: {COLOR_TEXT}; border: none; background: transparent;")
        exam_card_layout.addWidget(exam_title, alignment=Qt.AlignmentFlag.AlignCenter)

        self.exam_donut = DonutChartWidget([], 25, "0%", "Esami", size=165, stroke_width=18)
        exam_card_layout.addWidget(self.exam_donut, alignment=Qt.AlignmentFlag.AlignCenter)

        self.exam_legend_frame = QWidget()
        self.exam_legend_frame.setStyleSheet("border: none; background: transparent;")
        self.exam_legend_layout = QVBoxLayout(self.exam_legend_frame)
        self.exam_legend_layout.setContentsMargins(0, 2, 0, 2)
        self.exam_legend_layout.setSpacing(2)
        exam_card_layout.addWidget(self.exam_legend_frame)

        self.exam_bar = ComparisonBarWidget(0, 0, 25)
        exam_card_layout.addWidget(self.exam_bar)

        self.exam_stats = ComparisonStatsWidget()
        exam_card_layout.addWidget(self.exam_stats)

        cards_layout.addWidget(self.exam_card)

        # CARD 2: PROGRESSO CFU
        self.cfu_card = QFrame()
        self.cfu_card.setStyleSheet(f"""
            QFrame#CfuCard {{
                background-color: {COLOR_CARD};
                border: 1px solid {COLOR_CARD_BORDER};
                border-radius: 12px;
            }}
        """)
        self.cfu_card.setObjectName("CfuCard")
        cfu_card_layout = QVBoxLayout(self.cfu_card)
        cfu_card_layout.setContentsMargins(16, 12, 16, 14)
        cfu_card_layout.setSpacing(8)

        cfu_title = QLabel("Progresso Crediti (CFU)")
        cfu_title.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        cfu_title.setStyleSheet(f"color: {COLOR_TEXT}; border: none; background: transparent;")
        cfu_card_layout.addWidget(cfu_title, alignment=Qt.AlignmentFlag.AlignCenter)

        self.cfu_donut = DonutChartWidget([], 179, "0%", "CFU", size=165, stroke_width=18)
        cfu_card_layout.addWidget(self.cfu_donut, alignment=Qt.AlignmentFlag.AlignCenter)

        self.cfu_legend_frame = QWidget()
        self.cfu_legend_frame.setStyleSheet("border: none; background: transparent;")
        self.cfu_legend_layout = QVBoxLayout(self.cfu_legend_frame)
        self.cfu_legend_layout.setContentsMargins(0, 2, 0, 2)
        self.cfu_legend_layout.setSpacing(2)
        cfu_card_layout.addWidget(self.cfu_legend_frame)

        self.cfu_bar = ComparisonBarWidget(0, 0, 179)
        cfu_card_layout.addWidget(self.cfu_bar)

        self.cfu_stats = ComparisonStatsWidget()
        cfu_card_layout.addWidget(self.cfu_stats)

        cards_layout.addWidget(self.cfu_card)

        cp_layout.addLayout(cards_layout)
        self.stacked_widget.addWidget(charts_page)

        # -------------------------------------------------------------
        # PAGINA 1: TABELLA ESAMI INTERATTIVA
        # -------------------------------------------------------------
        self.table_section = ExamTableSection(on_change_callback=self._on_table_data_changed)
        self.stacked_widget.addWidget(self.table_section)

        root_layout.addWidget(self.stacked_widget)

        # Barra inferiore: stato sincronizzazione e pulsanti
        footer_layout = QHBoxLayout()
        footer_layout.setContentsMargins(4, 2, 4, 0)

        self.status_lbl = QLabel(f"Database: {DB_PATH.name} • Sincronizzazione automatica attiva")
        self.status_lbl.setFont(QFont("Segoe UI", 9))
        self.status_lbl.setStyleSheet(f"color: {COLOR_TEXT_MUTED};")
        footer_layout.addWidget(self.status_lbl)

        footer_layout.addStretch()

        refresh_btn = QPushButton("Aggiorna")
        refresh_btn.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        refresh_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLOR_CARD};
                color: {COLOR_TEXT};
                border: 1px solid {COLOR_CARD_BORDER};
                border-radius: 6px;
                padding: 6px 16px;
            }}
            QPushButton:hover {{
                background-color: #21262d;
                border-color: #8b949e;
            }}
        """)
        refresh_btn.clicked.connect(self.refresh_data)
        footer_layout.addWidget(refresh_btn)

        close_btn = QPushButton("Chiudi")
        close_btn.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        close_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: #238636;
                color: #ffffff;
                border: none;
                border-radius: 6px;
                padding: 6px 18px;
            }}
            QPushButton:hover {{
                background-color: #2ea043;
            }}
        """)
        close_btn.clicked.connect(self.close)
        footer_layout.addWidget(close_btn)

        root_layout.addLayout(footer_layout)

    def _switch_nav_page(self, index: int):
        self.stacked_widget.setCurrentIndex(index)
        active_style = f"""
            QPushButton {{
                background-color: {COLOR_ACCENT};
                color: #ffffff;
                font-weight: bold;
                border: none;
                border-radius: 5px;
                padding: 6px 14px;
            }}
        """
        inactive_style = f"""
            QPushButton {{
                background-color: transparent;
                color: {COLOR_TEXT_MUTED};
                border: none;
                border-radius: 5px;
                padding: 6px 14px;
            }}
            QPushButton:hover {{
                background-color: #21262d;
                color: {COLOR_TEXT};
            }}
        """
        self.btn_nav_charts.setStyleSheet(active_style if index == 0 else inactive_style)
        self.btn_nav_table.setStyleSheet(active_style if index == 1 else inactive_style)

    def _on_table_data_changed(self):
        """Chiamato quando l'utente modifica esami/previsioni nella tabella."""
        self.refresh_data()

    def set_view_filter(self, target: str):
        """Filtra la sezione grafica tra tutta la grafica, solo esami o solo CFU."""
        self.target_filter = (target or "all").strip().lower()
        active_style = f"""
            QPushButton {{
                background-color: {COLOR_ACCENT};
                color: #ffffff;
                font-weight: bold;
                border: 1px solid #4f46e5;
                border-radius: 5px;
                padding: 4px 10px;
            }}
        """
        inactive_style = f"""
            QPushButton {{
                background-color: {COLOR_BG};
                color: {COLOR_TEXT_MUTED};
                border: 1px solid {COLOR_CARD_BORDER};
                border-radius: 5px;
                padding: 4px 10px;
            }}
            QPushButton:hover {{
                background-color: #21262d;
                color: {COLOR_TEXT};
            }}
        """
        self.btn_filter_all.setStyleSheet(inactive_style)
        self.btn_filter_exams.setStyleSheet(inactive_style)
        self.btn_filter_cfu.setStyleSheet(inactive_style)

        if self.target_filter in ("exams", "esami", "esame"):
            self.exam_card.setVisible(True)
            self.cfu_card.setVisible(False)
            self.btn_filter_exams.setStyleSheet(active_style)
            self.resize(560, 660)
        elif self.target_filter in ("cfu", "crediti"):
            self.exam_card.setVisible(False)
            self.cfu_card.setVisible(True)
            self.btn_filter_cfu.setStyleSheet(active_style)
            self.resize(560, 660)
        else:
            self.exam_card.setVisible(True)
            self.cfu_card.setVisible(True)
            self.btn_filter_all.setStyleSheet(active_style)
            self.resize(980, 660)

    def set_comparison_mode(self, mode: str):
        """Imposta la modalità di confronto: 'actual', 'forecast', o 'comparison'."""
        self.view_mode = (mode or "comparison").strip().lower()

        active_style = f"""
            QPushButton {{
                background-color: {COLOR_PLANNED if self.view_mode == 'forecast' else (COLOR_ACCENT if self.view_mode == 'comparison' else COLOR_SUCCESS)};
                color: #ffffff;
                font-weight: bold;
                border: 1px solid #ffffff40;
                border-radius: 5px;
                padding: 4px 10px;
            }}
        """
        inactive_style = f"""
            QPushButton {{
                background-color: {COLOR_BG};
                color: {COLOR_TEXT_MUTED};
                border: 1px solid {COLOR_CARD_BORDER};
                border-radius: 5px;
                padding: 4px 10px;
            }}
            QPushButton:hover {{
                background-color: #21262d;
                color: {COLOR_TEXT};
            }}
        """
        self.btn_mode_actual.setStyleSheet(inactive_style)
        self.btn_mode_forecast.setStyleSheet(inactive_style)
        self.btn_mode_compare.setStyleSheet(inactive_style)

        if self.view_mode in ("actual", "reale", "attuale"):
            self.btn_mode_actual.setStyleSheet(active_style)
        elif self.view_mode in ("forecast", "previsioni", "previsione"):
            self.btn_mode_forecast.setStyleSheet(active_style)
        else:
            self.view_mode = "comparison"
            self.btn_mode_compare.setStyleSheet(active_style)

        self._render_charts()

    def _clear_layout(self, layout):
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

    def refresh_data(self):
        """Ricarica le statistiche dal database sia per i grafici che per la tabella."""
        if DB_PATH.exists():
            try:
                self._last_db_mtime = DB_PATH.stat().st_mtime
            except Exception:
                pass
        self.cached_data = _fetch_study_data()
        if not self.cached_data:
            self.status_lbl.setText("Attenzione: Impossibile leggere esami.db")
            return

        self._render_charts()
        self.table_section.refresh()

    def _render_charts(self):
        """Renderizza grafici, barre e delta in base alla modalità attiva."""
        data = self.cached_data
        if not data:
            return

        c_ex = data["completed_exams"]
        p_ex = data["forecast_exams"]
        t_ex = data["total_exams"]
        planned_total_ex = data["planned_exams"]
        rem_ex = data["remaining_exams"]

        c_cfu = data["completed_cfu"]
        p_cfu = data["forecast_cfu"]
        t_cfu = data["total_cfu"]
        planned_total_cfu = data["planned_cfu"]
        rem_cfu = data["remaining_cfu"]

        pct_ex_act = (c_ex / t_ex * 100.0) if t_ex > 0 else 0.0
        pct_ex_plan = (planned_total_ex / t_ex * 100.0) if t_ex > 0 else 0.0
        pct_ex_delta = ((planned_total_ex - c_ex) / t_ex * 100.0) if t_ex > 0 else 0.0

        pct_cfu_act = (c_cfu / t_cfu * 100.0) if t_cfu > 0 else 0.0
        pct_cfu_plan = (planned_total_cfu / t_cfu * 100.0) if t_cfu > 0 else 0.0
        pct_cfu_delta = ((planned_total_cfu - c_cfu) / t_cfu * 100.0) if t_cfu > 0 else 0.0

        # Aggiornamento Barre e Pannelli Delta
        self.exam_bar.set_values(c_ex, p_ex, t_ex)
        self.exam_stats.set_data(
            f"{c_ex}/{t_ex} ({pct_ex_act:.1f}%)",
            f"+{p_ex} ({pct_ex_delta:.1f}%)",
            f"{rem_ex} esami",
        )

        self.cfu_bar.set_values(c_cfu, p_cfu, t_cfu)
        self.cfu_stats.set_data(
            f"{c_cfu}/{t_cfu} ({pct_cfu_act:.1f}%)",
            f"+{p_cfu} ({pct_cfu_delta:.1f}%)",
            f"{rem_cfu} CFU",
        )

        # -----------------------------------------------------------------
        # MODALITÀ 1: ATTUALE (Solo dati reali certificati)
        # -----------------------------------------------------------------
        if self.view_mode == "actual":
            self.exam_donut.set_data(
                [DonutSlice("Superati", c_ex, COLOR_SUCCESS)],
                t_ex,
                f"{pct_ex_act:.1f}%",
                f"Superati {c_ex}/{t_ex}",
            )
            self._clear_layout(self.exam_legend_layout)
            self.exam_legend_layout.addWidget(LegendItemWidget("Superati:", f"{c_ex} esami ({pct_ex_act:.1f}%)", COLOR_SUCCESS))
            self.exam_legend_layout.addWidget(LegendItemWidget("Mancanti (Piano):", f"{t_ex - c_ex} esami", COLOR_TRACK))

            by_yr = data["cfu_by_year"]
            slices_cfu_act = [
                DonutSlice("1° Anno", by_yr.get(1, 0), COLOR_YEAR_1),
                DonutSlice("2° Anno", by_yr.get(2, 0), COLOR_YEAR_2),
                DonutSlice("3° Anno", by_yr.get(3, 0), COLOR_YEAR_3),
            ]
            self.cfu_donut.set_data(
                slices_cfu_act,
                t_cfu,
                f"{pct_cfu_act:.1f}%",
                f"{c_cfu}/{t_cfu} CFU Reali",
            )
            self._clear_layout(self.cfu_legend_layout)
            self.cfu_legend_layout.addWidget(LegendItemWidget("1° Anno:", f"{by_yr.get(1, 0)} CFU", COLOR_YEAR_1))
            self.cfu_legend_layout.addWidget(LegendItemWidget("2° Anno:", f"{by_yr.get(2, 0)} CFU", COLOR_YEAR_2))
            self.cfu_legend_layout.addWidget(LegendItemWidget("3° Anno:", f"{by_yr.get(3, 0)} CFU", COLOR_YEAR_3))
            self.cfu_legend_layout.addWidget(LegendItemWidget("Mancanti (Piano):", f"{t_cfu - c_cfu} CFU", COLOR_TRACK))

            self.status_lbl.setText(f"Vista: Solo Stato Reale Certificato • {c_ex}/{t_ex} Esami • {c_cfu}/{t_cfu} CFU")

        # -----------------------------------------------------------------
        # MODALITÀ 2: CON PREVISIONI (Proiezione comprensiva degli appelli)
        # -----------------------------------------------------------------
        elif self.view_mode == "forecast":
            self.exam_donut.set_data(
                [
                    DonutSlice("Superati", c_ex, COLOR_SUCCESS),
                    DonutSlice("Previsioni", p_ex, COLOR_PLANNED),
                ],
                t_ex,
                f"{pct_ex_plan:.1f}%",
                f"Proiezione {planned_total_ex}/{t_ex}",
            )
            self._clear_layout(self.exam_legend_layout)
            self.exam_legend_layout.addWidget(LegendItemWidget("Già Superati:", f"{c_ex} esami ({pct_ex_act:.1f}%)", COLOR_SUCCESS))
            self.exam_legend_layout.addWidget(LegendItemWidget("In Previsione:", f"+{p_ex} esami (+{pct_ex_delta:.1f}%)", COLOR_PLANNED))
            self.exam_legend_layout.addWidget(LegendItemWidget("Mancanti al Piano:", f"{rem_ex} esami", COLOR_TRACK))

            by_yr = data["cfu_by_year"]
            slices_cfu_plan = [
                DonutSlice("1° Anno", by_yr.get(1, 0), COLOR_YEAR_1),
                DonutSlice("2° Anno", by_yr.get(2, 0), COLOR_YEAR_2),
                DonutSlice("3° Anno", by_yr.get(3, 0), COLOR_YEAR_3),
                DonutSlice("Previsioni", p_cfu, COLOR_PLANNED),
            ]
            self.cfu_donut.set_data(
                slices_cfu_plan,
                t_cfu,
                f"{pct_cfu_plan:.1f}%",
                f"Proiezione {planned_total_cfu}/{t_cfu} CFU",
            )
            self._clear_layout(self.cfu_legend_layout)
            self.cfu_legend_layout.addWidget(LegendItemWidget("Acquisiti Reali:", f"{c_cfu} CFU ({pct_cfu_act:.1f}%)", COLOR_SUCCESS))
            self.cfu_legend_layout.addWidget(LegendItemWidget("Previsioni Appelli:", f"+{p_cfu} CFU (+{pct_cfu_delta:.1f}%)", COLOR_PLANNED))
            self.cfu_legend_layout.addWidget(LegendItemWidget("Mancanti al Piano:", f"{rem_cfu} CFU", COLOR_TRACK))

            self.status_lbl.setText(f"Vista: Proiezione con Previsioni • {planned_total_ex}/{t_ex} Esami • {planned_total_cfu}/{t_cfu} CFU")

        # -----------------------------------------------------------------
        # MODALITÀ 3: CONFRONTO DIFFERENZE (Evidenziazione dello scarto delta)
        # -----------------------------------------------------------------
        else:
            self.exam_donut.set_data(
                [
                    DonutSlice("Superati", c_ex, COLOR_SUCCESS),
                    DonutSlice("Previsioni", p_ex, COLOR_PLANNED),
                ],
                t_ex,
                f"{pct_ex_act:.0f}% ➔ {pct_ex_plan:.0f}%",
                f"Delta: +{p_ex} Esami (+{pct_ex_delta:.1f}%)",
            )
            self._clear_layout(self.exam_legend_layout)
            self.exam_legend_layout.addWidget(LegendItemWidget("1. Reale:", f"{c_ex}/{t_ex} ({pct_ex_act:.1f}%)", COLOR_SUCCESS))
            self.exam_legend_layout.addWidget(LegendItemWidget("2. Con Previsioni:", f"{planned_total_ex}/{t_ex} (+{p_ex} esami)", COLOR_PLANNED))
            self.exam_legend_layout.addWidget(LegendItemWidget("3. Piano Completo:", f"Mancano {rem_ex} esami (100%)", COLOR_TRACK))

            by_yr = data["cfu_by_year"]
            slices_cfu_comp = [
                DonutSlice("1° Anno", by_yr.get(1, 0), COLOR_YEAR_1),
                DonutSlice("2° Anno", by_yr.get(2, 0), COLOR_YEAR_2),
                DonutSlice("3° Anno", by_yr.get(3, 0), COLOR_YEAR_3),
                DonutSlice("Previsioni", p_cfu, COLOR_PLANNED),
            ]
            self.cfu_donut.set_data(
                slices_cfu_comp,
                t_cfu,
                f"{pct_cfu_act:.0f}% ➔ {pct_cfu_plan:.0f}%",
                f"Delta: +{p_cfu} CFU (+{pct_cfu_delta:.1f}%)",
            )
            self._clear_layout(self.cfu_legend_layout)
            self.cfu_legend_layout.addWidget(LegendItemWidget("1. Reale:", f"{c_cfu}/{t_cfu} ({pct_cfu_act:.1f}%)", COLOR_SUCCESS))
            self.cfu_legend_layout.addWidget(LegendItemWidget("2. Con Previsioni:", f"{planned_total_cfu}/{t_cfu} (+{p_cfu} CFU)", COLOR_PLANNED))
            self.cfu_legend_layout.addWidget(LegendItemWidget("3. Piano Completo:", f"Mancano {rem_cfu} CFU (100%)", COLOR_TRACK))

            self.status_lbl.setText(
                f"Differenze: Esami +{p_ex} (+{pct_ex_delta:.1f}%) • CFU +{p_cfu} (+{pct_cfu_delta:.1f}%) • Mancano {rem_ex} esami e {rem_cfu} CFU al 100%"
            )


def main():
    target = "all"
    mode = "comparison"
    if len(sys.argv) > 1:
        target = sys.argv[1].strip().lower()
    if len(sys.argv) > 2:
        mode = sys.argv[2].strip().lower()

    app = QApplication.instance() or QApplication(sys.argv)
    window = PrismDonutViewerWindow(target_filter=target, view_mode=mode)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

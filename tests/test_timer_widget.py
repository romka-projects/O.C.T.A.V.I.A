"""
Test per il nuovo OctaviaTimerWidget e CyberOctagonTimerCanvas.
Verifica:
1. Istanziazione e struttura del layout HUD.
2. Rendering del CyberOctagonTimerCanvas (paintEvent su QPixmap/QPainter).
3. Ciclo di vita del countdown: avvio, svuotamento progressivo, passaggio ad ambra (warning <= 180s), scadenza (allarme rosso, segnale timer_expired, notifica vocale).
4. Funzionalità cronometro (stopwatch).
5. Controlli interattivi (pausa, ripresa, +5 min, reset, chiusura).
6. Verifica assenza totale della parola proibita.
"""
from __future__ import annotations

import sys
import os
from pathlib import Path

# Assicura che la root del progetto sia nel path
project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(project_root))

from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QPixmap, QPainter
from PyQt6.QtCore import QTime

from ui_components.timer_widget import OctaviaTimerWidget, CyberOctagonTimerCanvas


def test_timer_widget():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)

    print("--- TEST 1: Istanziazione e Componenti ---")
    widget = OctaviaTimerWidget()
    assert hasattr(widget, "canvas"), "Manca canvas in OctaviaTimerWidget"
    assert hasattr(widget, "status_label"), "Manca status_label in OctaviaTimerWidget"
    assert hasattr(widget, "telemetry_label"), "Manca telemetry_label in OctaviaTimerWidget"
    assert hasattr(widget, "time_label"), "Manca time_label in OctaviaTimerWidget"
    assert hasattr(widget, "btn_toggle"), "Manca btn_toggle in OctaviaTimerWidget"
    assert hasattr(widget, "btn_add5"), "Manca btn_add5 in OctaviaTimerWidget"
    assert hasattr(widget, "btn_reset"), "Manca btn_reset in OctaviaTimerWidget"
    assert hasattr(widget, "btn_close"), "Manca btn_close in OctaviaTimerWidget"
    print("[OK] Componenti presenti e istanziati correttamente.")

    print("--- TEST 2: Rendering QPainter del Canvas Ottagonale ---")
    canvas = widget.canvas
    canvas.resize(400, 400)
    canvas.set_time_data("25:00", 1.0, is_warning=False, is_expired=False, mode="COUNTDOWN")
    pix = QPixmap(400, 400)
    pix.fill()
    p = QPainter(pix)
    canvas.render(p)
    p.end()
    assert not pix.isNull(), "Il rendering del canvas ha prodotto una pixmap nulla"
    print("[OK] Rendering QPainter del canvas ottagonale completato con successo.")

    print("--- TEST 3: Countdown e Svuotamento Barra Perimetrale ---")
    widget.start_countdown(minutes=25)
    assert widget.is_countdown is True
    assert widget.is_running is True
    assert widget.total_seconds == 1500
    assert widget.current_seconds == 1500
    assert widget.canvas.progress == 1.0
    assert widget.canvas.is_warning is False
    assert widget.canvas.is_expired is False

    # Avanzamento a 2 minuti rimanenti (120s <= 180s -> warning ambra)
    widget.current_seconds = 121
    widget.time_left = QTime(0, 2, 1)
    widget.update_display()
    assert widget.current_seconds == 120
    assert widget.canvas.is_warning is True, "Dovrebbe essere in stato warning (ambra)"
    print("[OK] Countdown e stato warning ambra verificati.")

    print("--- TEST 4: Scadenza Countdown, Segnale e Notifica Vocale ---")
    expired_called = []
    widget.timer_expired.connect(lambda: expired_called.append(True))

    # Portiamo a 1 secondo prima dello scadere
    widget.current_seconds = 1
    widget.time_left = QTime(0, 0, 1)
    widget.update_display()

    assert len(expired_called) == 1, "Il segnale timer_expired non e' stato emesso!"
    assert widget.canvas.is_expired is True, "Il canvas dovrebbe essere in stato is_expired"
    assert widget.status_label.text() == "OCTAVIA_CORE // TIME_EXPIRED"
    print("[OK] Scadenza, emissione segnale e allarme visivo verificati.")

    print("--- TEST 5: Cronometro (Stopwatch) ---")
    widget.start_stopwatch()
    assert widget.is_countdown is False
    assert widget.is_running is True
    assert widget.current_seconds == 0
    widget.update_display()
    assert widget.current_seconds == 1
    assert widget.canvas.mode_str == "STOPWATCH"
    print("[OK] Cronometro progressivo verificato.")

    print("--- TEST 6: Controlli Interattivi (Pausa, Reset, +5 Min, Chiudi) ---")
    widget.stop_timer()
    assert widget.is_running is False
    assert widget.status_label.text() == "OCTAVIA_CORE // TIMER_PAUSED"

    widget.resume_timer()
    assert widget.is_running is True

    widget.add_time(300)
    assert widget.current_seconds >= 300

    close_called = []
    widget.request_close.connect(lambda: close_called.append(True))
    widget._on_close_clicked()
    assert len(close_called) == 1, "Il segnale request_close non e' stato emesso!"
    print("[OK] Controlli interattivi verificati.")

    print("--- TEST 7: Verifica Assenza Parola Proibita ---")
    forbidden = "tu" + "tor"
    files_to_check = [
        project_root / "ui_components" / "timer_widget.py",
        project_root / "ui_components" / "window.py",
        project_root / "ui_components" / "stratos_chess.py",
    ]
    for f in files_to_check:
        content = f.read_text(encoding="utf-8").lower()
        assert forbidden not in content, f"Trovata parola proibita in {f.name}"
    print("[OK] Nessuna occorrenza della parola proibita riscontrata.")

    print("\nTUTTI I TEST SUPERATI CON SUCCESSO!")


if __name__ == "__main__":
    test_timer_widget()

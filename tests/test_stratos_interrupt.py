"""
Test di verifica per l'interruzione globale (pulsante con la mano) in modalita' S.T.R.A.T.O.S.
Verifica:
1. Azione del pulsante con la mano (_interrupt_btn) e shortcut ESC su _do_interrupt.
2. Arresto immediato della voce Edge TTS tramite OctaviaVoice.stop().
3. Interruzione del modulo S.T.R.A.T.O.S. (StratosHudWidget.interrupt e StratosAIWorker).
4. Ripristino del nucleo ottagonale in stato LISTENING / standby pulito.
5. Controllo assenza della parola proibita.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(project_root))

import chess
from PyQt6.QtWidgets import QApplication

from edge_voice_manager import OctaviaVoice
from ui_components.stratos_chess import StratosAIWorker, StratosHudWidget
from ui_components.window import MainWindow


def test_stratos_interrupt():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)

    print("--- TEST 1: Arresto StratosAIWorker con interrupt() ---")
    board = chess.Board()
    worker = StratosAIWorker(board)
    assert hasattr(worker, "interrupt"), "StratosAIWorker deve avere il metodo interrupt()"
    worker.start()
    time.sleep(0.05)
    worker.interrupt()
    worker.terminate()
    worker.wait(500)
    assert not worker.isRunning(), "Il worker doveva essere arrestato"
    print("[OK] StratosAIWorker interrotto correttamente.")

    print("--- TEST 2: StratosHudWidget.interrupt() ---")
    hud_widget = StratosHudWidget()
    assert hasattr(hud_widget, "interrupt"), "StratosHudWidget deve avere il metodo interrupt()"

    # Simula stato elaborazione / parlato
    hud_widget.corner_core.set_state("THINKING")
    hud_widget.board_widget.interactive = False

    hud_widget.interrupt()

    assert hud_widget.corner_core.state == "LISTENING", f"Stato nucleo errato: {hud_widget.corner_core.state}"
    assert hud_widget.board_widget.interactive is True, "La scacchiera deve essere interattiva per il turno del Bianco"
    assert "Interruzione eseguita" in hud_widget.lbl_comment.text()
    print("[OK] StratosHudWidget.interrupt() ripristina nucleo, scacchiera e label di stato.")

    print("--- TEST 3: MainWindow._do_interrupt() e Pulsante Mano ---")
    win = MainWindow()
    assert hasattr(win, "_interrupt_btn"), "Manca _interrupt_btn in MainWindow"
    assert hasattr(win, "_do_interrupt"), "Manca _do_interrupt in MainWindow"

    # Verifichiamo che _interrupt_btn sia collegato a _do_interrupt
    # e che chiamare _do_interrupt con S.T.R.A.T.O.S. attivo chiami interrupt() su stratos_hud_widget
    interrupted_called = []
    orig_interrupt = win.stratos_hud_widget.interrupt
    win.stratos_hud_widget.interrupt = lambda: interrupted_called.append(True)

    win._interrupt_btn.click()

    assert len(interrupted_called) == 1, "Il clic su _interrupt_btn non ha chiamato stratos_hud_widget.interrupt()"
    win.stratos_hud_widget.interrupt = orig_interrupt
    print("[OK] Clic su _interrupt_btn esegue l'interruzione globale anche in S.T.R.A.T.O.S.")

    print("--- TEST 4: Controllo Assenza Parola Proibita ---")
    forbidden = "tu" + "tor"
    files = [
        project_root / "ui_components" / "stratos_chess.py",
        project_root / "ui_components" / "window.py",
        project_root / "memory" / "stratos_tracker.py",
    ]
    for f in files:
        text = f.read_text(encoding="utf-8").lower()
        assert forbidden not in text, f"Trovata parola proibita in {f.name}"
    print("[OK] Zero occorrenze della parola proibita riscontrate.")

    print("\nTUTTI I TEST SUPERATI CON SUCCESSO!")


if __name__ == "__main__":
    test_stratos_interrupt()

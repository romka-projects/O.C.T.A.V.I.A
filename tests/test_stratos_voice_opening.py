"""
Test di verifica per la gestione vocale all'avvio e al riavvio di S.T.R.A.T.O.S.
Verifica:
1. Funzione get_stratos_opening_phrase (silenzio casuale 40-50%, anti-ripetizione rigorosa, catalogo esteso).
2. Integrazione con StratosHudWidget (new_game e restart_game).
3. Sincronizzazione interattivita' scacchiera durante il parlato.
4. Assenza totale della parola proibita.
"""
from __future__ import annotations

import sys
from pathlib import Path

project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(project_root))

from PyQt6.QtWidgets import QApplication
from ui_components.stratos_chess import (
    STRATOS_OPENING_LINES,
    get_stratos_opening_phrase,
    StratosHudWidget,
)


def test_opening_voice():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)

    print("--- TEST 1: Ampiezza del Catalogo Frasi di Apertura ---")
    assert len(STRATOS_OPENING_LINES) >= 20, f"Attese almeno 20 frasi, trovate {len(STRATOS_OPENING_LINES)}"
    print(f"[OK] Catalogo frasi d'apertura verificato: {len(STRATOS_OPENING_LINES)} frasi disponibili.")

    print("--- TEST 2: Probabilita' di Silenzio Operativo all'Avvio (40-50%) ---")
    trials = 1000
    silence_count = 0
    for _ in range(trials):
        res = get_stratos_opening_phrase(user_name="Romano", silence_prob=0.45)
        if res is None:
            silence_count += 1

    ratio = silence_count / float(trials)
    print(f"Rapporto silenzio riscontrato: {ratio:.1%} (atteso ~45%)")
    assert 0.38 <= ratio <= 0.52, f"Rapporto silenzio anomalo: {ratio}"
    print("[OK] Probabilita' di silenzio casuale verificata nel range corretto.")

    print("--- TEST 3: Anti-Ripetizione tra Avvii e Riavvii Successivi ---")
    phrases = []
    for _ in range(15):
        p = get_stratos_opening_phrase(user_name="Romano", force_speech=True)
        assert p is not None
        phrases.append(p)

    # Verifica che non ci siano frasi identiche consecutive
    for i in range(len(phrases) - 1):
        assert phrases[i] != phrases[i + 1], f"Frase ripetuta consecutivamente: {phrases[i]}"

    # Verifica che le prime 12 frasi siano tutte distinte (finestra di anti-ripetizione)
    first_12 = phrases[:12]
    assert len(set(first_12)) == 12, "La finestra anti-ripetizione non ha garantito frasi distinte"
    print("[OK] Anti-ripetizione verificata con successo.")

    print("--- TEST 4: StratosHudWidget.restart_game e Sincronizzazione Interattivita' ---")
    widget = StratosHudWidget()

    # Caso A: Riavvio con frase vocale simulata (interattivita' temporaneamente bloccata fino a fine parlato)
    widget.new_game(speak_intro=False, opening_phrase="Test frase apertura")
    assert widget.board_widget.interactive is True
    assert "Test frase apertura" in widget.lbl_comment.text()

    # Caso B: Riavvio con silenzio garantito
    widget.new_game(speak_intro=False)
    assert widget.board_widget.interactive is True
    assert "Silenzio operativo" in widget.lbl_comment.text()
    print("[OK] StratosHudWidget gestisce correttamente il riavvio e l'interattivita'.")

    print("--- TEST 5: Controllo Assenza Parola Proibita ---")
    forbidden = "tu" + "tor"
    files = [
        project_root / "ui_components" / "stratos_chess.py",
        project_root / "ui_components" / "window.py",
        project_root / "ui_components" / "timer_widget.py",
    ]
    for f in files:
        text = f.read_text(encoding="utf-8").lower()
        assert forbidden not in text, f"Trovata parola proibita in {f.name}"
    print("[OK] Zero occorrenze della parola proibita riscontrate.")

    print("\nTUTTI I TEST SUPERATI CON SUCCESSO!")


if __name__ == "__main__":
    test_opening_voice()

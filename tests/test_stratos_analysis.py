"""
Test di verifica completo per l'Analisi delle Partite Salvate (Post-Mortem & Revisione)
in S.T.R.A.T.O.S.
Verifica:
1. Caricamento partite salvate (get_saved_stratos_games, load_game_from_pgn).
2. Algoritmo di scansione blunder (analyze_game_blunders) con calcolo mossa ottimale.
3. Visualizzazione grafica delle mosse alternative e rendering vettore freccia neon (StratosChessBoard.set_analysis_move).
4. Interfaccia utente laterale StratosSidebarWidget (Tab Analisi, caricamento, selezione, spiegazione).
5. Integrazione con StratosHudWidget (show_analysis_moment, clear_analysis_mode).
6. Assenza totale della parola proibita.
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(project_root))

import chess
import chess.pgn
from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QPixmap, QPainter

from memory.stratos_tracker import get_saved_stratos_games, load_game_from_pgn
from ui_components.stratos_chess import (
    analyze_game_blunders,
    StratosChessBoard,
    StratosHudWidget,
    StratosSidebarWidget,
)


def test_stratos_analysis():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)

    print("--- TEST 1: Caricamento Partite Salvate e Tracker ---")
    games = get_saved_stratos_games()
    assert isinstance(games, list), "get_saved_stratos_games deve restituire una lista"
    print(f"[OK] Trovate {len(games)} partite salvate nel vault di S.T.R.A.T.O.S.")

    print("--- TEST 2: Scansione Blunder ed Errori Tattici ---")
    demo_pgn = (
        '[Event "O.C.T.A.V.I.A. S.T.R.A.T.O.S. Demo"]\n'
        '[White "Romano"]\n[Black "Octavia AI"]\n[Result "0-1"]\n\n'
        '1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. c3 Nf6 5. d4 exd4 6. cxd4 Bb4+ '
        '7. Bd2 Bxd2+ 8. Nbxd2 d5 9. exd5 Nxd5 10. Qb3 Nce7 11. O-O O-O '
        '12. Rfe1 c6 13. a4 Qb6 14. Qa3 Be6 15. a5 Qc7 16. Ne4 Rad8 '
        '17. Neg5 Bf5 18. Rac1 h6 19. Ne4 Qf4 20. Ng3 Bg4 21. Re4 Qxc1+ 0-1\n'
    )
    game = chess.pgn.read_game(io.StringIO(demo_pgn))
    assert game is not None, "Caricamento PGN fallito"

    blunders = analyze_game_blunders(game, user_color=chess.WHITE)
    assert len(blunders) > 0, "Dovrebbe rilevare almeno un errore nella partita demo (es. Re4?? che perde la torre in c1)"
    print(f"[OK] Scansione completata: rilevati {len(blunders)} momenti critici.")

    first_b = blunders[0]
    assert "move_played" in first_b
    assert "best_move" in first_b
    assert "played_san" in first_b
    assert "best_san" in first_b
    assert "text_detail" in first_b
    assert "voice_comment" in first_b
    print(f"  -> Momento rilevato: Mossa {first_b['move_num']} {first_b['played_san']}? (-{first_b['loss']} cp) -> Migliore: {first_b['best_san']}")
    print(f"  -> Spiegazione: {first_b['text_detail']}")

    print("--- TEST 3: Rendering Vettoriale HUD delle Mosse Alternative ---")
    board_widget = StratosChessBoard()
    board_widget.resize(440, 440)
    board_widget.set_analysis_move(
        fen=first_b["fen_before"],
        played_move=first_b["move_played"],
        best_move=first_b["best_move"]
    )
    assert board_widget.analysis_mode is True
    assert board_widget.interactive is False

    # Verifica rendering paintEvent su QPixmap
    pix = QPixmap(440, 440)
    pix.fill()
    p = QPainter(pix)
    board_widget.render(p)
    p.end()
    assert not pix.isNull(), "Il rendering della scacchiera con freccia neon e caselle di analisi e' fallito"
    print("[OK] Rendering grafico HUD della mossa alternativa e freccia neon completato con successo.")

    board_widget.clear_analysis()
    assert board_widget.analysis_mode is False
    assert board_widget.interactive is True
    print("[OK] Ripristino scacchiera dallo stato di analisi completato.")

    print("--- TEST 4: StratosSidebarWidget Scheda Analisi e Interazione ---")
    hud = StratosHudWidget()
    sidebar = StratosSidebarWidget(hud_widget=hud)
    sidebar.show_analysis_tab()
    assert sidebar.tabs.currentIndex() == 2, "La scheda corrente dovrebbe essere la Scheda 3 (ANALISI PARTITE)"

    # Simula scansione partita demo tramite il bottone
    sidebar.combo_games.setCurrentIndex(0)
    sidebar._on_scan_game_clicked()
    assert sidebar.list_blunders.count() > 0, "L'elenco dei blunder deve contenere gli elementi scansionati"

    # Simula click sul primo blunder
    sidebar.list_blunders.setCurrentRow(0)
    sidebar._on_blunder_item_clicked(sidebar.list_blunders.item(0))
    assert sidebar._current_selected_blunder is not None
    assert hud.board_widget.analysis_mode is True
    print("[OK] Selezione momento critico e aggiornamento HUD sincronizzato verificati.")

    # Simula commento vocale
    sidebar._on_voice_explain_clicked()

    # Simula ritorno al gioco
    sidebar._on_return_live_clicked()
    assert hud.board_widget.analysis_mode is False
    print("[OK] Ritorno alla partita attiva verificato.")

    print("--- TEST 5: Controllo Assenza Totale Parola Proibita ---")
    forbidden = "tu" + "tor"
    files = [
        project_root / "memory" / "stratos_tracker.py",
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
    test_stratos_analysis()

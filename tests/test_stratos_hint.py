# -*- coding: utf-8 -*-
"""
Test di verifica per la funzionalita' attiva dei Suggerimenti Tattici in S.T.R.A.T.O.S.
Verifica:
1. Calcolo mossa ottimale (calculate_tactical_hint)
2. Evidenziazione visiva e traiettoria sulla scacchiera (StratosChessBoard)
3. Aggiornamento HUD centrale e riquadro laterale (StratosHudWidget & StratosSidebarWidget)
4. Interazione vocale controllata e sincronizzazione con nucleo
5. Azzeramento del suggerimento dopo la mossa o l'interruzione
"""

import os
import sys
from unittest.mock import MagicMock, patch

import chess
try:
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QApplication
except ImportError:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
app = QApplication.instance() or QApplication(sys.argv)

from ui_components.stratos_chess import (
    StratosChessBoard,
    StratosHudWidget,
    StratosSidebarWidget,
    calculate_tactical_hint,
)


def test_calculate_tactical_hint():
    print("[TEST] Calcolo suggerimento tattico...")
    board = chess.Board()

    hint = calculate_tactical_hint(board, user_name="Romano")
    assert hint is not None, "Hint non deve essere None per una scacchiera iniziale"
    assert "best_move" in hint
    assert "san" in hint
    assert "from_sq" in hint
    assert "to_sq" in hint
    assert "text" in hint
    assert "voice" in hint
    assert "Romano" in hint["voice"]

    # Verifica che su scacchiera terminata restituisca None
    mate_board = chess.Board("rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3")
    assert mate_board.is_checkmate()
    assert calculate_tactical_hint(mate_board) is None

    # Verifica cattura
    cap_board = chess.Board("rnbqkbnr/ppp1pppp/8/3p4/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2")
    cap_hint = calculate_tactical_hint(cap_board, user_name="Romano")
    assert cap_hint is not None
    assert isinstance(cap_hint["best_move"], chess.Move)
    print("  -> Calcolo suggerimento completato con successo [OK]")


def test_board_hint_visuals():
    print("[TEST] Visualizzazione visiva neon sulla scacchiera...")
    board_widget = StratosChessBoard()
    board_widget.resize(400, 400)

    assert board_widget.hint_move is None
    assert board_widget.hint_from_sq is None
    assert board_widget.hint_to_sq is None

    test_move = chess.Move.from_uci("e2e4")
    board_widget.show_hint(test_move)

    assert board_widget.hint_move == test_move
    assert board_widget.hint_from_sq == chess.E2
    assert board_widget.hint_to_sq == chess.E4

    # Verifica rendering paintEvent con hint attivo (non deve sollevare eccezioni)
    board_widget.repaint()

    # Verifica cancellazione
    board_widget.clear_hint()
    assert board_widget.hint_move is None
    assert board_widget.hint_from_sq is None
    assert board_widget.hint_to_sq is None

    # Verifica che reset_board cancelli il suggerimento
    board_widget.show_hint(test_move)
    board_widget.reset_board()
    assert board_widget.hint_move is None

    print("  -> Visualizzazione e cancellazione scacchiera completata con successo [OK]")


def test_hud_request_tactical_hint():
    print("[TEST] Richiesta suggerimento da HUD centrale...")
    hud = StratosHudWidget()
    hud.resize(600, 600)

    # Verifica presenza del pulsante suggerimento
    assert hasattr(hud, "btn_hint")
    assert "SUGGERIMENTO" in hud.btn_hint.text()

    # Se la partita non e' attiva
    hud._game_active = False
    with patch("edge_voice_manager.OctaviaVoice.speak") as mock_speak:
        hud.request_tactical_hint()
        mock_speak.assert_called_once()
        assert "attiva" in mock_speak.call_args[0][0]

    # Partita attiva, turno Bianco
    hud.new_game(speak_intro=False)
    assert hud._game_active is True
    assert hud.board_widget.board.turn == chess.WHITE

    with patch("edge_voice_manager.OctaviaVoice.speak") as mock_speak:
        hud.request_tactical_hint()
        mock_speak.assert_called_once()
        spoken_text = mock_speak.call_args[0][0]
        assert "Romano" in spoken_text
        assert hud.board_widget.hint_move is not None
        assert "SUGGERIMENTO" in hud.lbl_status.text()
        assert spoken_text in hud.lbl_comment.text()

    # Esecuzione mossa cancella il suggerimento
    legal_moves = list(hud.board_widget.board.legal_moves)
    if legal_moves:
        hud._on_user_move(legal_moves[0])
        assert hud.board_widget.hint_move is None

    print("  -> Richiesta suggerimento HUD completata con successo [OK]")


def test_sidebar_tactical_advice():
    print("[TEST] Richiesta consiglio da pannello laterale...")
    hud = StratosHudWidget()
    hud.new_game(speak_intro=False)

    sidebar = StratosSidebarWidget(hud_widget=hud)
    sidebar.resize(300, 400)

    assert hasattr(sidebar, "btn_advice")

    with patch("edge_voice_manager.OctaviaVoice.speak") as mock_speak:
        sidebar._ask_tactical_advice()
        mock_speak.assert_called_once()
        assert hud.board_widget.hint_move is not None
        assert sidebar.tabs.currentWidget() == sidebar.tab_suggerimenti
        assert "SUGGERIMENTO TATTICO" in sidebar.lbl_suggerimento_text.text()

    print("  -> Richiesta consiglio pannello laterale completata con successo [OK]")


def test_interrupt_stops_hint_voice():
    print("[TEST] Interruzione stop cancella voce del suggerimento...")
    hud = StratosHudWidget()
    hud.new_game(speak_intro=False)

    with patch("edge_voice_manager.OctaviaVoice.stop") as mock_stop:
        hud.interrupt()
        mock_stop.assert_called()

    print("  -> Interruzione stop verificata con successo [OK]")


if __name__ == "__main__":
    test_calculate_tactical_hint()
    test_board_hint_visuals()
    test_hud_request_tactical_hint()
    test_sidebar_tactical_advice()
    test_interrupt_stops_hint_voice()
    print("\nTUTTI I TEST DEI SUGGERIMENTI TATTICI COMPLETATI CON SUCCESSO! [OK]")
    sys.stdout.flush()
    os._exit(0)

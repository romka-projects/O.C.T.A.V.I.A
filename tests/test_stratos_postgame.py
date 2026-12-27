"""
tests/test_stratos_postgame.py — Test suite per analisi post-partita PGN,
archiviazione errori critici (stratos_blunders.json) e modalità 'Puzzle dai tuoi errori'.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

import chess
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PyQt6.QtWidgets import QApplication

from core.tool_dispatcher import TOOL_DECLARATIONS
from memory.stratos_tracker import (
    get_random_blunder_puzzle,
    load_stratos_blunders,
    mark_blunder_puzzle_solved,
    save_stratos_blunders,
)
from ui_components.stratos.engine_bridge import analyze_pgn_game
from ui_components.stratos_chess import StratosHudWidget
from ui_components.stratos_status_panel import StratosStatusPanel

# Partita PGN con blunders evidenti del Bianco (regala Donna e Torre senza compenso)
SAMPLE_BLUNDER_PGN = """[Event "S.T.R.A.T.O.S. Test Match"]
[Site "O.C.T.A.V.I.A."]
[Date "2026.12.04"]
[Round "1"]
[White "Romano"]
[Black "Octavia AI"]
[Result "0-1"]

1. e4 e5 2. Qh5 Nc6 3. Qg4 Nf6 4. Qxg7 Bxg7 5. Nf3 d5 6. Bb5 dxe4 7. Nxe5 Qd5 8. Bxc6+ bxc6 9. Nxc6 Qxc6 10. O-O Qxc2 11. Nc3 O-O 12. Re1 Re8 13. Re4 Nxe4 0-1
"""


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_analyze_pgn_game_extracts_top_blunders_and_deduplicates(tmp_path: Path):
    pgn_file = tmp_path / "sample_blunders.pgn"
    pgn_file.write_text(SAMPLE_BLUNDER_PGN, encoding="utf-8")
    blunders_file = tmp_path / "stratos_blunders.json"

    moments = analyze_pgn_game(pgn_file, top_n=3, save_to_archive=True, blunders_file=blunders_file)

    assert 1 <= len(moments) <= 3
    # Ordinati per eval_drop decrescente
    drops = [m["eval_drop"] for m in moments]
    assert drops == sorted(drops, reverse=True)
    assert drops[0] >= 120

    for m in moments:
        assert m["fen"]
        assert chess.Board(m["fen"]).turn == chess.WHITE
        assert m["played_move"]
        assert m["best_move"]
        assert m["played_move"] != m["best_move"]
        assert m["tag"] in ("BLUNDER", "MISTAKE")
        assert m["explanation"]
        assert m["voice_comment"]

    # Verifica salvataggio JSON e assenza duplicati su seconda esecuzione
    assert blunders_file.exists()
    stored_first = load_stratos_blunders(blunders_file)
    assert len(stored_first) == len(moments)

    analyze_pgn_game(pgn_file, top_n=3, save_to_archive=True, blunders_file=blunders_file)
    stored_second = load_stratos_blunders(blunders_file)
    assert len(stored_second) == len(stored_first)


def test_blunder_puzzle_selection_prefers_unsolved_and_marks_solved(tmp_path: Path):
    blunders_file = tmp_path / "stratos_blunders.json"
    puzzles = [
        {
            "fen": "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3",
            "played_move": "f3g1",
            "best_move": "f1b5",
            "played_san": "Ng1",
            "best_san": "Bb5",
            "eval_drop": 180,
            "move_num": 3,
            "tag": "MISTAKE",
        },
        {
            "fen": "r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4",
            "played_move": "c4f1",
            "best_move": "f3g5",
            "played_san": "Bf1",
            "best_san": "Ng5",
            "eval_drop": 260,
            "move_num": 4,
            "tag": "BLUNDER",
        },
    ]
    added = save_stratos_blunders(puzzles, blunders_file=blunders_file)
    assert added == 2

    # Marca il primo come risolto: la selezione casuale deve preferire il secondo (non ancora risolto)
    assert mark_blunder_puzzle_solved(puzzles[0]["fen"], puzzles[0]["played_move"], blunders_file=blunders_file)
    picked = get_random_blunder_puzzle(blunders_file=blunders_file)
    assert picked is not None
    assert picked["played_move"] == "c4f1"
    assert picked["solved_count"] == 0

    data = json.loads(blunders_file.read_text(encoding="utf-8"))
    assert data["blunders"][0]["solved_count"] == 1


def test_hud_postgame_review_and_puzzle_mode(qapp, tmp_path: Path):
    pgn_file = tmp_path / "postgame.pgn"
    pgn_file.write_text(SAMPLE_BLUNDER_PGN, encoding="utf-8")
    blunders_file = tmp_path / "stratos_blunders.json"

    widget = StratosHudWidget()
    try:
        # 1. Analisi ultima partita evidenzia il primo errore sulla scacchiera
        with patch("edge_voice_manager.OctaviaVoice.speak") as mock_speak:
            moments = widget.analyze_last_game(pgn_file, speak=False, blunders_file=blunders_file)
            assert len(moments) >= 1
            assert widget.board_widget.analysis_mode is True
            assert "POST-PARTITA" in widget.lbl_status.text()
            if len(moments) > 1:
                assert widget.show_next_postgame_moment(speak=False) is True
                assert "[2/" in widget.lbl_status.text()
            mock_speak.assert_not_called()

        # 2. Avvio 'Puzzle dai tuoi errori' e tentativo errato
        with patch("edge_voice_manager.OctaviaVoice.speak") as mock_speak:
            puzzle = widget.start_blunder_puzzle(blunders_file=blunders_file, speak=False)
            assert puzzle is not None
            assert widget._puzzle_mode is True
            assert widget.board_widget.interactive is True
            assert "PUZZLE DAI TUOI ERRORI" in widget.lbl_status.text()

            board_before = chess.Board(puzzle["fen"])
            best_mv = chess.Move.from_uci(puzzle["best_move"])
            wrong_mv = next(m for m in board_before.legal_moves if m != best_mv)

            widget._on_user_move(wrong_mv)
            assert widget._puzzle_mode is False
            assert widget.board_widget.analysis_mode is True
            assert "NON OTTIMALE" in widget.lbl_status.text()
            mock_speak.assert_called()

        # 3. Nuovo tentativo sullo stesso puzzle con la mossa migliore -> riscatto completato
        with patch("edge_voice_manager.OctaviaVoice.speak") as mock_speak:
            puzzle2 = widget.start_blunder_puzzle(puzzle=puzzle, blunders_file=blunders_file, speak=False)
            assert puzzle2 is not None
            widget._on_user_move(best_mv)
            assert widget._puzzle_mode is False
            assert "PUZZLE RISOLTO" in widget.lbl_status.text()
            mock_speak.assert_called()

        stored = load_stratos_blunders(blunders_file)
        matching = [
            e for e in stored
            if e["fen"] == puzzle["fen"] and e["played_move"] == puzzle["played_move"]
        ]
        assert matching and matching[0]["solved_count"] >= 1
    finally:
        widget.close()


def test_status_panel_buttons_and_tool_declarations(qapp):
    panel = StratosStatusPanel()
    try:
        analyze_hits = []
        puzzle_hits = []
        panel.request_analyze_last_game.connect(lambda: analyze_hits.append(True))
        panel.request_blunder_puzzle.connect(lambda: puzzle_hits.append(True))

        panel.btn_analyze_last.click()
        panel.btn_blunder_puzzle.click()

        assert analyze_hits == [True]
        assert puzzle_hits == [True]

        panel.show_postgame_summary(3)
        assert "3" in panel.user_state_lbl.text()
        assert "ANALISI" in panel.badge_live.text()

        panel.show_puzzle_status(True, move_num=12)
        assert "PUZZLE" in panel.badge_live.text()
        assert "12" in panel.user_state_lbl.text()
    finally:
        panel.close()

    tool_names = {t["name"] for t in TOOL_DECLARATIONS}
    assert "analyze_last_stratos_game" in tool_names
    assert "start_stratos_blunder_puzzle" in tool_names

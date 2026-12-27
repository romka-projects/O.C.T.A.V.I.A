"""
ui_components/stratos — Pacchetto modulare del sottosistema scacchistico S.T.R.A.T.O.S.
"""
from ui_components.stratos.board_widget import (
    UNICODE_PIECES,
    StratosChessBoard,
    StratosChessWidget,
    StratosCornerCore,
    StratosHudWidget,
    StratosSidebarWidget,
    ZoneChessBoard,
    ZoneChessWidget,
)
from ui_components.stratos.engine_bridge import (
    KNIGHT_TABLE,
    PAWN_TABLE,
    PIECE_VALUES,
    StratosAIWorker,
    analyze_game_blunders,
    analyze_pgn_game,
    calculate_tactical_hint,
    evaluate_board,
    get_latest_pgn_path,
    get_random_blunder_puzzle,
    load_stratos_blunders,
    mark_blunder_puzzle_solved,
    minimax,
    save_stratos_blunders,
)
from ui_components.stratos.voice_commentary import (
    STRATOS_OPENING_LINES,
    STRATOS_VOICE_LINES,
    StratosVoiceCommentaryMixin,
    get_stratos_opening_phrase,
)

__all__ = [
    "PIECE_VALUES",
    "PAWN_TABLE",
    "KNIGHT_TABLE",
    "evaluate_board",
    "minimax",
    "analyze_game_blunders",
    "analyze_pgn_game",
    "load_stratos_blunders",
    "save_stratos_blunders",
    "get_random_blunder_puzzle",
    "mark_blunder_puzzle_solved",
    "get_latest_pgn_path",
    "calculate_tactical_hint",
    "StratosAIWorker",
    "STRATOS_VOICE_LINES",
    "STRATOS_OPENING_LINES",
    "get_stratos_opening_phrase",
    "StratosVoiceCommentaryMixin",
    "StratosCornerCore",
    "UNICODE_PIECES",
    "StratosChessBoard",
    "StratosHudWidget",
    "StratosSidebarWidget",
    "StratosChessWidget",
    "ZoneChessWidget",
    "ZoneChessBoard",
]

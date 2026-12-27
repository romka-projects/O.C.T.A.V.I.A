"""
ui_components/zone_chess.py - Re-export di S.T.R.A.T.O.S. per retrocompatibilità.
"""

from ui_components.stratos_chess import (
    StratosAIWorker,
    StratosChessBoard,
    StratosChessWidget,
    StratosCornerCore,
    ZoneChessBoard,
    ZoneChessWidget,
)

__all__ = [
    "StratosAIWorker",
    "StratosChessBoard",
    "StratosChessWidget",
    "StratosCornerCore",
    "ZoneChessBoard",
    "ZoneChessWidget",
]

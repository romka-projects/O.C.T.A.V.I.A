"""
ui_components/stratos/engine_bridge.py — Motore scacchistico, valutazione posizioni,
calcolo hint tattici, analisi PGN/blunder, worker asincrono e bridge con `memory/stratos_tracker.py`.
"""
from __future__ import annotations

import random
import time
from pathlib import Path
from typing import Optional

try:
    import chess
    import chess.pgn
except ImportError:
    chess = None  # type: ignore

try:
    from PyQt6.QtCore import QThread, pyqtSignal
except ImportError:
    from PySide6.QtCore import QThread, Signal as pyqtSignal

from memory.stratos_tracker import (
    STRATOS_BLUNDERS_FILE,
    STRATOS_LESSONS,
    STRATOS_RULES,
    analyze_stratos_progress,
    get_latest_pgn_path,
    get_random_blunder_puzzle,
    get_saved_stratos_games,
    get_stratos_tactical_advice,
    load_game_from_pgn,
    load_stratos_blunders,
    mark_blunder_puzzle_solved,
    save_stratos_blunders,
    save_stratos_record,
)


PIECE_VALUES = (
    {
        chess.PAWN: 100,
        chess.KNIGHT: 320,
        chess.BISHOP: 330,
        chess.ROOK: 500,
        chess.QUEEN: 900,
        chess.KING: 20000,
    }
    if chess is not None
    else {}
)


PAWN_TABLE = [
     0,  0,  0,  0,  0,  0,  0,  0,
    50, 50, 50, 50, 50, 50, 50, 50,
    10, 10, 20, 30, 30, 20, 10, 10,
     5,  5, 10, 25, 25, 10,  5,  5,
     0,  0,  0, 20, 20,  0,  0,  0,
     5, -5,-10,  0,  0,-10, -5,  5,
     5, 10, 10,-20,-20, 10, 10,  5,
     0,  0,  0,  0,  0,  0,  0,  0,
]


KNIGHT_TABLE = [
    -50,-40,-30,-30,-30,-30,-40,-50,
    -40,-20,  0,  0,  0,  0,-20,-40,
    -30,  0, 10, 15, 15, 10,  0,-30,
    -30,  5, 15, 20, 20, 15,  5,-30,
    -30,  0, 15, 20, 20, 15,  0,-30,
    -30,  5, 10, 15, 15, 10,  5,-30,
    -40,-20,  0,  5,  5,  0,-20,-40,
    -50,-40,-30,-30,-30,-30,-40,-50,
]


def evaluate_board(board: chess.Board) -> int:
    """Valuta la posizione dalla prospettiva di Octavia (Nero)."""
    if board.is_checkmate():
        return -99999 if board.turn == chess.BLACK else 99999
    if board.is_stalemate() or board.is_insufficient_material():
        return 0

    score = 0
    for sq in chess.SQUARES:
        piece = board.piece_at(sq)
        if not piece:
            continue
        val = PIECE_VALUES.get(piece.piece_type, 0)
        pst = 0
        if piece.piece_type == chess.PAWN:
            pst = PAWN_TABLE[sq if piece.color == chess.WHITE else chess.square_mirror(sq)]
        elif piece.piece_type == chess.KNIGHT:
            pst = KNIGHT_TABLE[sq if piece.color == chess.WHITE else chess.square_mirror(sq)]

        total_piece_score = val + pst
        if piece.color == chess.BLACK:
            score += total_piece_score
        else:
            score -= total_piece_score

    legal_count = board.legal_moves.count()
    if board.turn == chess.BLACK:
        score += legal_count * 3
    else:
        score -= legal_count * 3

    return score


def minimax(board: chess.Board, depth: int, alpha: int, beta: int, is_maximizing: bool) -> tuple[int, Optional[chess.Move]]:
    """Algoritmo Minimax con potatura Alpha-Beta per il motore S.T.R.A.T.O.S."""
    if depth == 0 or board.is_game_over():
        return evaluate_board(board), None

    best_move = None
    moves = list(board.legal_moves)
    moves.sort(key=lambda m: board.is_capture(m), reverse=True)

    if is_maximizing:  # Nero (Octavia)
        max_eval = -999999
        for move in moves:
            board.push(move)
            val, _ = minimax(board, depth - 1, alpha, beta, False)
            board.pop()
            if val > max_eval:
                max_eval = val
                best_move = move
            alpha = max(alpha, val)
            if beta <= alpha:
                break
        return max_eval, best_move
    else:  # Bianco (Utente)
        min_eval = 999999
        for move in moves:
            board.push(move)
            val, _ = minimax(board, depth - 1, alpha, beta, True)
            board.pop()
            if val < min_eval:
                min_eval = val
                best_move = move
            beta = min(beta, val)
            if beta <= alpha:
                break
        return min_eval, best_move


def _generate_blunder_explanation(
    board: chess.Board,
    move_played: chess.Move,
    best_move: chess.Move,
    played_san: str,
    best_san: str,
    loss: int,
    is_severe: bool,
) -> dict:
    """Genera una diagnosi tattica sintetica e mirata per l'HUD e la voce di Octavia."""
    piece_played = board.piece_at(move_played.from_square)
    piece_name = chess.piece_name(piece_played.piece_type) if piece_played else "pezzo"
    p_name_it = {
        "pawn": "il pedone",
        "knight": "il cavallo",
        "bishop": "l'alfiere",
        "rook": "la torre",
        "queen": "la donna",
        "king": "il re",
    }.get(piece_name, "il pezzo")

    if board.is_capture(best_move):
        victim = board.piece_at(best_move.to_square)
        v_name = chess.piece_name(victim.piece_type) if victim else "un pezzo"
        v_it = {
            "pawn": "un pedone",
            "knight": "un cavallo",
            "bishop": "un alfiere",
            "rook": "una torre",
            "queen": "la donna",
            "king": "il re",
        }.get(v_name, "un pezzo")
        text = f"Occasione tattica mancata: con {best_san} potevi catturare favorevolmente {v_it} avversario."
        voice = f"Con {best_san} avresti guadagnato materiale catturando {v_it} avversario."
    elif board.is_castling(best_move):
        text = f"Ritardo di sicurezza: con {best_san} avresti messo al sicuro il sovrano e attivato la torre."
        voice = "L'arrocco avrebbe messo al sicuro il tuo re prima di aprire il gioco."
    elif board.is_attacked_by(not board.turn, move_played.to_square):
        text = f"Casella vulnerabile: muovendo {p_name_it} in {chess.square_name(move_played.to_square)} hai esposto il pezzo a una cattura diretta o scambio sfavorevole."
        voice = f"Muovendo {p_name_it} in {chess.square_name(move_played.to_square)}, lo hai esposto all'attacco avversario."
    else:
        text = f"Cessione di vantaggio posizionale (-{loss} centipedoni). La linea {best_san} garantiva solido controllo dello spazio centrale."
        voice = f"La mossa {played_san} ha ceduto iniziativa. Giocando {best_san} avresti mantenuto la coordinazione centrale."

    return {
        "text_detail": text,
        "voice_detail": voice,
    }


def analyze_game_blunders(game: chess.pgn.Game, user_color: chess.Color = chess.WHITE) -> list[dict]:
    """
    Scansiona le mosse della partita individuando momenti critici, errori e blunder.
    Calcola le mosse migliori alternative, la perdita posizionale e genera le spiegazioni.
    """
    board = game.board()
    blunders: list[dict] = []
    moves = list(game.mainline_moves())

    for ply_idx, move in enumerate(moves):
        is_user = (board.turn == user_color)
        move_num = (ply_idx // 2) + 1

        if is_user:
            fen_before = board.fen()
            played_san = board.san(move)

            is_max = (user_color == chess.BLACK)
            best_eval, best_move = minimax(board, depth=2, alpha=-999999, beta=999999, is_maximizing=is_max)

            if best_move and best_move != move:
                board.push(move)
                actual_eval, _ = minimax(board, depth=1, alpha=-999999, beta=999999, is_maximizing=(not is_max))
                board.pop()

                if user_color == chess.WHITE:
                    loss = actual_eval - best_eval
                else:
                    loss = best_eval - actual_eval

                # Soglia di rilevamento errore significativo (>= 100 centipedoni)
                if loss >= 100:
                    best_san = board.san(best_move)
                    is_severe = (loss >= 220)
                    tag = "BLUNDER" if is_severe else "ERRORE"
                    badge = "🔴" if is_severe else "🟡"

                    diag = _generate_blunder_explanation(
                        board=board,
                        move_played=move,
                        best_move=best_move,
                        played_san=played_san,
                        best_san=best_san,
                        loss=int(loss),
                        is_severe=is_severe,
                    )

                    voice_comment = (
                        f"Alla mossa {move_num}, la scelta {played_san} è stata un {tag.lower()}. "
                        f"La variante ottimale era {best_san}. {diag['voice_detail']}"
                    )

                    blunders.append({
                        "ply": ply_idx,
                        "move_num": move_num,
                        "color": user_color,
                        "fen_before": fen_before,
                        "move_played": move,
                        "best_move": best_move,
                        "played_san": played_san,
                        "best_san": best_san,
                        "loss": int(loss),
                        "tag": tag,
                        "badge": badge,
                        "text_detail": diag["text_detail"],
                        "voice_comment": voice_comment,
                    })

        board.push(move)

    return blunders


def analyze_pgn_game(
    pgn_path: str | Path,
    *,
    user_color: chess.Color = chess.WHITE,
    top_n: int = 3,
    save_to_archive: bool = True,
    blunders_file: Optional[Path | str] = None,
) -> list[dict]:
    """
    Analizza un file `.pgn` salvato, calcola lo scarto centipawn tra mossa giocata
    e mossa ottimale del motore, estrae i `top_n` (default 3) momenti più critici
    (BLUNDER o MISTAKE) con `fen`, `played_move`, `best_move`, `eval_drop` e li
    salva senza duplicati in `memory/vault/progetti/stratos_blunders.json`.
    """
    path = Path(pgn_path)
    game = load_game_from_pgn(path)
    if game is None:
        return []

    raw_blunders = analyze_game_blunders(game, user_color=user_color)
    if not raw_blunders:
        return []

    # Ordina per scarto di valutazione decrescente e seleziona i 3 momenti più critici
    raw_blunders.sort(key=lambda item: (-int(item.get("loss", 0)), int(item.get("move_num", 0))))
    top_moments = raw_blunders[: max(1, int(top_n))]

    critical_positions: list[dict] = []
    for item in top_moments:
        loss = int(item.get("loss", 0))
        played_mv = item.get("move_played")
        best_mv = item.get("best_move")
        played_uci = played_mv.uci() if isinstance(played_mv, chess.Move) else str(played_mv)
        best_uci = best_mv.uci() if isinstance(best_mv, chess.Move) else str(best_mv)
        tag = "BLUNDER" if loss >= 220 else "MISTAKE"

        critical_positions.append(
            {
                "fen": str(item.get("fen_before", "")),
                "played_move": played_uci,
                "best_move": best_uci,
                "eval_drop": loss,
                "played_san": str(item.get("played_san", played_uci)),
                "best_san": str(item.get("best_san", best_uci)),
                "move_num": int(item.get("move_num", 0)),
                "tag": tag,
                "explanation": str(item.get("text_detail", "")),
                "voice_comment": str(item.get("voice_comment", "")),
                "source_pgn": path.name,
            }
        )

    if save_to_archive and critical_positions:
        save_stratos_blunders(critical_positions, blunders_file=blunders_file)

    return critical_positions


def calculate_tactical_hint(board: chess.Board, user_name: str = "Romano") -> Optional[dict]:
    """
    Calcola la migliore mossa tattica per la posizione corrente dell'utente tramite Minimax.
    Genera le coordinate della mossa, la diagnosi posizionale e il commento vocale esplicativo.
    """
    if not board or board.is_game_over() or not list(board.legal_moves):
        return None

    # Calcola la mossa migliore per il turno corrente (is_maximizing=False per il Bianco)
    is_max = (board.turn == chess.BLACK)
    _, best_move = minimax(board, depth=2, alpha=-999999, beta=999999, is_maximizing=is_max)

    if not best_move:
        best_move = next(iter(board.legal_moves), None)
    if not best_move:
        return None

    san = board.san(best_move)
    from_sq = best_move.from_square
    to_sq = best_move.to_square
    from_name = chess.square_name(from_sq)
    to_name = chess.square_name(to_sq)
    piece = board.piece_at(from_sq)
    piece_type = piece.piece_type if piece else chess.PAWN

    piece_names = {
        chess.PAWN: "il pedone",
        chess.KNIGHT: "il cavallo",
        chess.BISHOP: "l'alfiere",
        chess.ROOK: "la torre",
        chess.QUEEN: "la regina",
        chess.KING: "il re",
    }
    target_names = {
        chess.PAWN: "il pedone avversario",
        chess.KNIGHT: "il cavallo avversario",
        chess.BISHOP: "l'alfiere avversario",
        chess.ROOK: "la torre avversaria",
        chess.QUEEN: "la donna avversaria",
        chess.KING: "il sovrano",
    }

    p_name = piece_names.get(piece_type, "il pezzo")

    board.push(best_move)
    is_mate = board.is_checkmate()
    is_check = board.is_check()
    board.pop()

    captured_piece = board.piece_at(to_sq)
    is_en_passant = board.is_en_passant(best_move)
    if is_en_passant:
        captured_piece = chess.Piece(chess.PAWN, chess.BLACK if board.turn == chess.WHITE else chess.WHITE)

    is_castling = board.is_castling(best_move)

    if is_mate:
        text = f"Sposta {p_name} da {from_name.upper()} a {to_name.upper()} ({san}): infligge scacco matto e conclude vittoriosamente la partita!"
        voice = f"{user_name}, sposta {p_name} in {to_name}. È scacco matto immediato e chiude la partita!"
        headline = f"Scacco Matto: {p_name.capitalize()} in {to_name.upper()} ({san})"
    elif is_check:
        text = f"Sposta {p_name} da {from_name.upper()} a {to_name.upper()} ({san}) per mettere sotto scacco il re avversario e prendere l'iniziativa tattica."
        voice = f"{user_name}, ti suggerisco di muovere {p_name} in {to_name}. Infligge uno scacco al re nemico e ti conferisce l'iniziativa."
        headline = f"Scacco: {p_name.capitalize()} in {to_name.upper()} ({san})"
    elif captured_piece:
        c_name = target_names.get(captured_piece.piece_type, "il pezzo nemico")
        text = f"Sposta {p_name} in {to_name.upper()} ({san}) per catturare {c_name}, aumentando il tuo vantaggio di materiale."
        voice = f"{user_name}, ti consiglio di muovere {p_name} in {to_name} per catturare {c_name} e acquisire materiale."
        headline = f"Cattura: {p_name.capitalize()} in {to_name.upper()} ({san})"
    elif is_castling:
        text = f"Esegui l'arrocco ({san}) per mettere al sicuro il re all'ala e attivare la torre verso il centro."
        voice = f"{user_name}, ti suggerisco di eseguire l'arrocco per mettere al sicuro il tuo sovrano e attivare la torre."
        headline = f"Arrocco ({san})"
    elif to_sq in (chess.E4, chess.D4, chess.E5, chess.D5, chess.C4, chess.C5, chess.F4, chess.F5):
        text = f"Avanza con {p_name} in {to_name.upper()} ({san}) per rafforzare il controllo e il presidio delle caselle centrali."
        voice = f"{user_name}, ti consiglio di avanzare {p_name} in {to_name} per presidiare e dominare il centro della scacchiera."
        headline = f"Controllo Centro: {p_name.capitalize()} in {to_name.upper()} ({san})"
    elif piece_type in (chess.KNIGHT, chess.BISHOP) and chess.square_rank(from_sq) in (0, 7):
        text = f"Sviluppa {p_name} in {to_name.upper()} ({san}) per ampliare il raggio d'azione del pezzo e coordinare lo schieramento."
        voice = f"{user_name}, sviluppa {p_name} in {to_name} per armonizzare i tuoi pezzi e ampliare il loro raggio d'azione."
        headline = f"Sviluppo: {p_name.capitalize()} in {to_name.upper()} ({san})"
    else:
        text = f"Sposta {p_name} da {from_name.upper()} in {to_name.upper()} ({san}) per migliorare la coordinazione e consolidare la posizione."
        voice = f"{user_name}, ti suggerisco di muovere {p_name} da {from_name} a {to_name} per consolidare la tua struttura posizionale."
        headline = f"Manovra Tattica: {p_name.capitalize()} in {to_name.upper()} ({san})"

    return {
        "best_move": best_move,
        "san": san,
        "from_sq": from_sq,
        "to_sq": to_sq,
        "from_name": from_name,
        "to_name": to_name,
        "piece_name": p_name,
        "headline": headline,
        "text": text,
        "voice": voice,
    }


class StratosAIWorker(QThread):
    """Worker asincrono per il calcolo delle mosse di Octavia nel protocollo S.T.R.A.T.O.S."""
    move_ready = pyqtSignal(object, str)

    def __init__(self, board: chess.Board, parent=None):
        super().__init__(parent)
        self.board = board.copy()
        self._is_interrupted = False

    def interrupt(self) -> None:
        """Segnala l'interruzione immediata del calcolo."""
        self._is_interrupted = True

    def run(self):
        time.sleep(0.30)
        if self._is_interrupted:
            return
        _, move = minimax(self.board, depth=3, alpha=-999999, beta=999999, is_maximizing=True)
        if self._is_interrupted:
            return
        if not move:
            moves = list(self.board.legal_moves)
            if moves:
                move = random.choice(moves)

        category = "normal"
        if move:
            is_capture = self.board.is_capture(move)
            self.board.push(move)
            if self.board.is_checkmate():
                category = "checkmate"
            elif self.board.is_check():
                category = "check"
            elif is_capture:
                category = "capture"
            self.board.pop()

        if not self._is_interrupted:
            self.move_ready.emit(move, category)

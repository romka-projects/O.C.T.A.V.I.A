"""
ui_components/stratos/board_widget.py — Rendering Qt della scacchiera S.T.R.A.T.O.S.,
nucleo ottagonale d'angolo, widget HUD centrale e pannello laterale di analisi/lezioni.
"""
from __future__ import annotations

import math
import random
import time
from pathlib import Path
from typing import Optional

try:
    import chess
except ImportError:
    chess = None  # type: ignore

try:
    from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, QThread, QTimer, pyqtSignal
    from PyQt6.QtGui import (
        QBrush,
        QColor,
        QFont,
        QPainter,
        QPen,
        QPolygonF,
        QRadialGradient,
    )
    from PyQt6.QtWidgets import (
        QComboBox,
        QFileDialog,
        QFrame,
        QHBoxLayout,
        QLabel,
        QListWidget,
        QListWidgetItem,
        QPushButton,
        QSizePolicy,
        QTabWidget,
        QVBoxLayout,
        QWidget,
    )
except ImportError:
    from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QThread, QTimer, Signal as pyqtSignal
    from PySide6.QtGui import (
        QBrush,
        QColor,
        QFont,
        QPainter,
        QPen,
        QPolygonF,
        QRadialGradient,
    )
    from PySide6.QtWidgets import (
        QComboBox,
        QFileDialog,
        QFrame,
        QHBoxLayout,
        QLabel,
        QListWidget,
        QListWidgetItem,
        QPushButton,
        QSizePolicy,
        QTabWidget,
        QVBoxLayout,
        QWidget,
    )

from edge_voice_manager import OctaviaVoice
from memory.config_manager import get_user_name
from ui_components.quantum_core import render_quantum_core
from ui_components.theme import C
from memory.stratos_tracker import STRATOS_PGN_DIR
from ui_components.stratos.engine_bridge import (
    STRATOS_LESSONS,
    STRATOS_RULES,
    StratosAIWorker,
    analyze_game_blunders,
    analyze_pgn_game,
    analyze_stratos_progress,
    calculate_tactical_hint,
    get_latest_pgn_path,
    get_random_blunder_puzzle,
    get_saved_stratos_games,
    get_stratos_tactical_advice,
    load_game_from_pgn,
    mark_blunder_puzzle_solved,
    save_stratos_record,
)
from ui_components.stratos.voice_commentary import (
    STRATOS_OPENING_LINES,
    STRATOS_VOICE_LINES,
    StratosVoiceCommentaryMixin,
    get_stratos_opening_phrase,
)

UNICODE_PIECES = (
    {
        (chess.WHITE, chess.KING): "♔",
        (chess.WHITE, chess.QUEEN): "♕",
        (chess.WHITE, chess.ROOK): "♖",
        (chess.WHITE, chess.BISHOP): "♗",
        (chess.WHITE, chess.KNIGHT): "♘",
        (chess.WHITE, chess.PAWN): "♙",
        (chess.BLACK, chess.KING): "♚",
        (chess.BLACK, chess.QUEEN): "♛",
        (chess.BLACK, chess.ROOK): "♜",
        (chess.BLACK, chess.BISHOP): "♝",
        (chess.BLACK, chess.KNIGHT): "♞",
        (chess.BLACK, chess.PAWN): "♟",
    }
    if chess
    else {}
)


class StratosCornerCore(QWidget):
    """
    Nucleo quantistico 3D ad alta fedeltà identico al core principale di Octavia.
    Scalato e posizionato in alto a destra: ottagono regolare, d8 rotante,
    onde d'urto ottagonali e sincronizzazione reattiva in tempo reale con la voce neurale
    (OctaviaVoiceManager / OctaviaVoiceWorker) e il controller grafico del nucleo centrale.
    Completamente pulito, privo di scritte o etichette superflue.
    """

    def __init__(self, parent=None, size: int = 135, main_hud=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setStyleSheet("background: transparent;")
        self.setFixedSize(size, size)

        self._main_hud = main_hud
        self.t = 0.0
        self.amp_disp = 0.0
        self.target_amp = 0.0
        self.state = "LISTENING"  # LISTENING, SPEAKING, THINKING, MUTED

        # Dinamica di rotazione e orientamento 3D identica al core principale
        self.rot_y = 0.0
        self.rot_x = 0.36
        self.rot_z = 0.0

        # Onde d'urto ottagonali reattive sui picchi della voce
        self.shock_octagons: list[dict] = []

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._step)

        # Sincronizzazione totale con i segnali di OctaviaVoiceManager / OctaviaVoiceWorker
        self._connect_voice_signals()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._timer.isActive():
            self._timer.start(16)

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        if self._timer.isActive():
            self._timer.stop()

    def set_main_hud(self, hud) -> None:
        """Collega il widget principale dell'HUD per sincronizzazione totale delle animazioni."""
        self._main_hud = hud
        if hud:
            self.state = str(getattr(hud, "state", self.state)).upper()
            self.update()

    def _find_main_hud(self):
        """Ricerca automatica del nucleo principale nella gerarchia della finestra."""
        if self._main_hud is not None:
            return self._main_hud
        try:
            win = self.window()
            if hasattr(win, "hud") and win.hud is not None:
                self._main_hud = win.hud
                return self._main_hud
        except Exception:
            pass
        return None

    def _connect_voice_signals(self) -> None:
        """Collega direttamente i segnali di stato del worker vocale neurale."""
        try:
            from edge_voice_manager import OctaviaVoice
            vm = OctaviaVoice.get_instance()
            worker = vm.worker
            worker.status_changed.connect(self._on_voice_status_changed)
            worker.started_speaking.connect(lambda _: self.set_state("SPEAKING"))
            worker.finished_speaking.connect(lambda _: self._on_finished_speaking())
            worker.error_occurred.connect(lambda _: self._on_finished_speaking())
        except Exception:
            pass

    def _on_voice_status_changed(self, status: str) -> None:
        st = str(status).lower()
        if st == "synthesizing":
            self.set_state("THINKING")
        elif st == "speaking":
            self.set_state("SPEAKING")
        elif st in ("idle", "ready"):
            self._on_finished_speaking()

    def _on_finished_speaking(self) -> None:
        if self.state == "MUTED":
            return
        self.set_state("LISTENING")

    def set_state(self, state: str) -> None:
        self.state = str(state).upper()
        hud = self._main_hud or self._find_main_hud()
        if hud is not None:
            if hasattr(hud, "set_state"):
                hud.set_state(self.state)
            else:
                hud.state = self.state
                hud.speaking = (self.state == "SPEAKING")
                hud.muted = (self.state == "MUTED")
        self.update()

    def set_audio_level(self, level: float) -> None:
        self.target_amp = max(0.0, min(1.0, float(level)))
        hud = self._main_hud or self._find_main_hud()
        if hud is not None and hasattr(hud, "set_audio_level"):
            hud.set_audio_level(level)

    def _step(self) -> None:
        # 1. Se il nucleo centrale è agganciato, condividi e riusa lo stato esatto del controller grafico
        hud = self._main_hud or self._find_main_hud()
        if hud is not None:
            self.state = str(getattr(hud, "state", self.state)).upper()
            self.t = getattr(hud, "_core_phase", self.t)
            self.amp_disp = getattr(hud, "_amp_disp", self.amp_disp)
            self.rot_x = getattr(hud, "_q_rot_x", self.rot_x)
            self.rot_y = getattr(hud, "_q_rot_y", self.rot_y)
            self.rot_z = getattr(hud, "_q_rot_z", self.rot_z)
            self.shock_octagons = getattr(hud, "_shock_octagons", self.shock_octagons)
            self.update()
            return

        # 2. Modalità autonoma di fallback (se eseguito isolato)
        self.t += 0.024
        if self.state == "SPEAKING":
            pulse = math.sin(self.t * 4.2) * math.cos(self.t * 2.1)
            self.target_amp = max(0.08, abs(pulse) * 0.92 + random.uniform(0.04, 0.14))
        elif self.state == "THINKING":
            self.target_amp = 0.18 + math.sin(self.t * 7.5) * 0.10
        elif self.state == "LISTENING":
            self.target_amp = 0.04 + (random.uniform(0.0, 0.12) if random.random() > 0.75 else 0.0)
        else:
            self.target_amp = 0.0

        self.amp_disp += (self.target_amp - self.amp_disp) * 0.32
        amp = self.amp_disp

        speed = 1.0 + amp * 3.2
        self.rot_y += 0.016 * speed
        self.rot_x = 0.36 + math.sin(self.t * 0.7) * 0.12
        self.rot_z = math.cos(self.t * 0.5) * 0.07

        if amp > 0.55 and random.random() > 0.65:
            self.shock_octagons.append({'scale': 1.0, 'alpha': 255})

        for so in self.shock_octagons[:]:
            so['scale'] += 0.040 + amp * 0.03
            so['alpha'] -= 7
            if so['alpha'] <= 0 or so['scale'] > 2.3:
                self.shock_octagons.remove(so)

        self.update()

    def _get_colors(self):
        if self.state == "MUTED":
            return QColor("#ff3366"), QColor("#80112a")
        if self.state == "SPEAKING":
            return QColor("#00e5ff"), QColor("#ff7700")
        if self.state == "THINKING":
            return QColor("#00d4ff"), QColor("#ffcc00")
        # LISTENING / STANDBY
        return QColor("#00d4ff"), QColor("#00ff88")

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        r_base = min(self.width(), self.height()) * 0.42

        pri, acc = self._get_colors()

        render_quantum_core(
            p=p,
            cx=cx,
            cy=cy,
            r_base=r_base,
            t=self.t,
            amp=self.amp_disp,
            c_pri=pri,
            c_acc=acc,
            state=self.state,
            show_label=False,
            rot_x=self.rot_x,
            rot_y=self.rot_y,
            rot_z=self.rot_z,
            shock_octagons=self.shock_octagons,
        )
        p.end()


class StratosChessBoard(QWidget):
    """
    Scacchiera 8x8 centrale con design HUD cyber scalabile.
    Evidenzia esclusivamente la casella di partenza selezionata e le caselle di arrivo legali.
    """
    move_made = pyqtSignal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(260, 260)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)

        self.board = chess.Board() if chess else None
        self.selected_sq: Optional[int] = None
        self.legal_destinations: list[int] = []
        self.last_move: Optional[chess.Move] = None
        self.hover_sq: Optional[int] = None
        self.interactive = True

        # Parametri per l'analisi post-mortem e visualizzazione linee alternative
        self.analysis_mode: bool = False
        self.analysis_fen_before: Optional[str] = None
        self.analysis_played_move: Optional[chess.Move] = None
        self.analysis_best_move: Optional[chess.Move] = None

        # Parametri per il suggerimento tattico in tempo reale (neon ambra/oro)
        self.hint_move: Optional[chess.Move] = None
        self.hint_from_sq: Optional[int] = None
        self.hint_to_sq: Optional[int] = None

    def sizeHint(self) -> QSize:
        return QSize(440, 440)

    def _extract_pos(self, event) -> tuple[float, float]:
        if hasattr(event, "position"):
            p = event.position()
            return float(p.x()), float(p.y())
        p = event.pos()
        return float(p.x()), float(p.y())

    def reset_board(self):
        if chess:
            self.board = chess.Board()
        self.selected_sq = None
        self.legal_destinations = []
        self.last_move = None
        self.hover_sq = None
        self.interactive = True
        self.analysis_mode = False
        self.analysis_fen_before = None
        self.analysis_played_move = None
        self.analysis_best_move = None
        self.clear_hint()
        self.update()

    def show_hint(self, move: chess.Move) -> None:
        """Evidenzia la mossa di suggerimento calcolata con traiettoria neon ambra/oro."""
        if not move:
            return
        self.hint_move = move
        self.hint_from_sq = move.from_square
        self.hint_to_sq = move.to_square
        self.update()

    def clear_hint(self) -> None:
        """Rimuove l'evidenziazione del suggerimento dalla scacchiera."""
        if self.hint_move is not None or self.hint_from_sq is not None or self.hint_to_sq is not None:
            self.hint_move = None
            self.hint_from_sq = None
            self.hint_to_sq = None
            self.update()

    def set_analysis_move(self, fen: str, played_move: Optional[chess.Move], best_move: Optional[chess.Move]) -> None:
        """Visualizza l'errore commesso assieme alla migliore mossa alternativa sulla scacchiera."""
        if not chess:
            return
        self.clear_hint()
        self.analysis_mode = True
        self.board = chess.Board(fen)
        self.analysis_fen_before = fen
        self.analysis_played_move = played_move
        self.analysis_best_move = best_move
        self.selected_sq = None
        self.legal_destinations = []
        self.last_move = played_move
        self.interactive = False
        self.update()

    def clear_analysis(self) -> None:
        """Ripristina la scacchiera dallo stato di analisi allo stato di gioco interattivo."""
        self.analysis_mode = False
        self.analysis_fen_before = None
        self.analysis_played_move = None
        self.analysis_best_move = None
        self.interactive = True
        self.update()

    def get_board_geometry(self) -> tuple[float, float, float]:
        w = self.width()
        h = self.height()
        margin = 24.0
        avail = min(w, h) - margin * 2
        sq_size = max(24.0, avail / 8.0)
        board_pixel_size = sq_size * 8.0
        ox = (w - board_pixel_size) / 2.0
        oy = (h - board_pixel_size) / 2.0
        return ox, oy, sq_size

    def square_at(self, px: float, py: float) -> Optional[int]:
        if not chess:
            return None
        ox, oy, sq = self.get_board_geometry()
        x, y = px - ox, py - oy
        if 0 <= x < sq * 8 and 0 <= y < sq * 8:
            file_idx = int(x // sq)
            rank_idx = 7 - int(y // sq)
            if 0 <= file_idx < 8 and 0 <= rank_idx < 8:
                return chess.square(file_idx, rank_idx)
        return None

    def mouseMoveEvent(self, event):
        px, py = self._extract_pos(event)
        sq = self.square_at(px, py)
        if sq != self.hover_sq:
            self.hover_sq = sq
            self.update()

    def mousePressEvent(self, event):
        if self.analysis_mode or not self.interactive or not self.board or self.board.is_game_over():
            return
        if self.board.turn != chess.WHITE:
            return

        # Clic destro: deseleziona immediatamente
        if event.button() == Qt.MouseButton.RightButton:
            self.selected_sq = None
            self.legal_destinations = []
            self.clear_hint()
            self.update()
            return

        px, py = self._extract_pos(event)
        sq = self.square_at(px, py)
        if sq is None:
            self.selected_sq = None
            self.legal_destinations = []
            self.update()
            return

        # 1. Se una casella di partenza era già selezionata e l'utente clicca una destinazione valida
        if self.selected_sq is not None and sq in self.legal_destinations:
            move = chess.Move(self.selected_sq, sq)
            piece = self.board.piece_at(self.selected_sq)
            if piece and piece.piece_type == chess.PAWN and chess.square_rank(sq) in (0, 7):
                move = chess.Move(self.selected_sq, sq, promotion=chess.QUEEN)

            if move in self.board.legal_moves:
                captured = self.board.piece_at(sq)
                if not captured and self.board.is_en_passant(move):
                    captured = chess.Piece(chess.PAWN, chess.BLACK)
                self.last_captured = captured

                self.clear_hint()
                self.selected_sq = None
                self.legal_destinations = []
                self.last_move = move
                self.board.push(move)
                self.update()
                self.move_made.emit(move)
                return

        # 2. Selezione mirata del pezzo (solo pedine e pezzi propri del Bianco)
        piece = self.board.piece_at(sq)
        if piece and piece.color == chess.WHITE:
            self.selected_sq = sq
            # Ricava l'elenco esatto delle sole caselle di arrivo legalmente consentite per questo pezzo
            self.legal_destinations = sorted(list({
                m.to_square for m in self.board.legal_moves if m.from_square == sq
            }))
        else:
            self.selected_sq = None
            self.legal_destinations = []

        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        ox, oy, sq = self.get_board_geometry()
        bw = sq * 8.0

        # Cornice Glassmorphism esterna
        p.setPen(QPen(QColor(0, 229, 255, 60), 1.0))
        p.setBrush(QBrush(QColor(6, 12, 22, 225)))
        p.drawRoundedRect(QRectF(ox - 10, oy - 10, bw + 20, bw + 20), 6, 6)

        c_len = 9.0
        p.setPen(QPen(QColor("#00e5ff"), 1.8))
        p.setBrush(Qt.BrushStyle.NoBrush)
        for (bx, by, dx, dy) in [
            (ox - 8, oy - 8, 1, 1),
            (ox + bw + 8, oy - 8, -1, 1),
            (ox - 8, oy + bw + 8, 1, -1),
            (ox + bw + 8, oy + bw + 8, -1, -1),
        ]:
            p.drawLine(QPointF(bx, by), QPointF(bx + dx * c_len, by))
            p.drawLine(QPointF(bx, by), QPointF(bx, by + dy * c_len))

        col_dark  = QColor("#091424")
        col_light = QColor("#14233c")

        # ── Rendering Caselle 8x8 ─────────────────────────────────────────────
        # Precalcola lo stato di scacco/matto una sola volta per frame (invece che 64 volte nel loop caselle)
        in_check = bool(self.board and self.board.is_check())
        checked_king_sq = self.board.king(self.board.turn) if in_check else None
        is_mate = self.board.is_checkmate() if in_check else False

        for f in range(8):
            for r in range(8):
                sq_idx = chess.square(f, r)
                px = ox + f * sq
                py = oy + (7 - r) * sq
                cell_rect = QRectF(px, py, sq, sq)

                # 1. Base casella scura/chiara
                is_dark = ((f + r) % 2 == 0)
                p.fillRect(cell_rect, col_dark if is_dark else col_light)

                # Griglia sottile (resetta sempre il brush a NoBrush per evitare riempimenti fantasma!)
                p.setPen(QPen(QColor(0, 229, 255, 18), 0.5))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(cell_rect)

                # 2. Evidenziazione Ultima Mossa (oro tenue)
                if self.last_move and sq_idx in (self.last_move.from_square, self.last_move.to_square):
                    p.fillRect(cell_rect, QColor(255, 170, 0, 40))

                # 2b. Evidenziazione Analisi Blunder (mossa giocata errata in rosso/allarme tratteggiato)
                if self.analysis_mode and self.analysis_played_move:
                    if sq_idx in (self.analysis_played_move.from_square, self.analysis_played_move.to_square):
                        p.fillRect(cell_rect, QColor(255, 51, 85, 45))
                        p.setPen(QPen(QColor(255, 51, 85, 200), 1.6, Qt.PenStyle.DashLine))
                        p.setBrush(Qt.BrushStyle.NoBrush)
                        p.drawRect(cell_rect.adjusted(2, 2, -2, -2))

                # 2c. Evidenziazione Analisi Linea Ottimale (verde smeraldo neon ad alta visibilità)
                if self.analysis_mode and self.analysis_best_move:
                    if sq_idx in (self.analysis_best_move.from_square, self.analysis_best_move.to_square):
                        p.fillRect(cell_rect, QColor(0, 255, 136, 45))
                        p.setPen(QPen(QColor(0, 255, 136, 230), 2.0))
                        p.setBrush(Qt.BrushStyle.NoBrush)
                        p.drawRect(cell_rect.adjusted(1, 1, -1, -1))
                        if sq_idx == self.analysis_best_move.to_square:
                            dot_r = sq * 0.16
                            cx_sq, cy_sq = px + sq / 2.0, py + sq / 2.0
                            dot_pts = [
                                QPointF(cx_sq + dot_r * math.cos(i * math.pi / 4.0),
                                        cy_sq + dot_r * math.sin(i * math.pi / 4.0))
                                for i in range(8)
                            ]
                            p.setPen(QPen(QColor(255, 255, 255, 240), 1.0))
                            p.setBrush(QBrush(QColor(0, 255, 136, 220)))
                            p.drawPolygon(QPolygonF(dot_pts))
                            p.setBrush(Qt.BrushStyle.NoBrush)

                # 2d. Evidenziazione Suggerimento Tattico Attivo (ambra / oro neon)
                if not self.analysis_mode and self.hint_from_sq is not None:
                    if sq_idx == self.hint_from_sq:
                        p.fillRect(cell_rect, QColor(255, 170, 0, 45))
                        p.setPen(QPen(QColor(255, 187, 0, 220), 2.0, Qt.PenStyle.DashLine))
                        p.setBrush(Qt.BrushStyle.NoBrush)
                        p.drawRect(cell_rect.adjusted(2, 2, -2, -2))
                    elif sq_idx == self.hint_to_sq:
                        p.fillRect(cell_rect, QColor(255, 204, 0, 50))
                        p.setPen(QPen(QColor(255, 204, 0, 240), 2.0))
                        p.setBrush(Qt.BrushStyle.NoBrush)
                        p.drawRect(cell_rect.adjusted(1, 1, -1, -1))
                        dot_r = sq * 0.16
                        cx_sq, cy_sq = px + sq / 2.0, py + sq / 2.0
                        dot_pts = [
                            QPointF(cx_sq + dot_r * math.cos(i * math.pi / 4.0),
                                    cy_sq + dot_r * math.sin(i * math.pi / 4.0))
                            for i in range(8)
                        ]
                        p.setPen(QPen(QColor(255, 255, 255, 240), 1.0))
                        p.setBrush(QBrush(QColor(255, 204, 0, 230)))
                        p.drawPolygon(QPolygonF(dot_pts))
                        p.setBrush(Qt.BrushStyle.NoBrush)

                # 3. Indicatore Scacco / Scacco Matto (rosso neon sul Re sotto attacco)
                if checked_king_sq is not None and checked_king_sq == sq_idx:
                    grad = QRadialGradient(px + sq / 2.0, py + sq / 2.0, sq * 0.75)
                    if is_mate:
                        grad.setColorAt(0.0, QColor(255, 0, 50, 230))
                        grad.setColorAt(0.5, QColor(255, 0, 50, 130))
                        grad.setColorAt(1.0, QColor(255, 0, 50, 0))
                        p.fillRect(cell_rect, QBrush(grad))
                        p.setPen(QPen(QColor("#ff0033"), 2.0))
                        p.setBrush(Qt.BrushStyle.NoBrush)
                        p.drawRect(cell_rect)
                    else:
                        grad.setColorAt(0.0, QColor(255, 30, 80, 180))
                        grad.setColorAt(1.0, QColor(255, 30, 80, 0))
                        p.fillRect(cell_rect, QBrush(grad))

                # 4. Hover leggero solo su caselle non selezionate e non legali
                if sq_idx == self.hover_sq and self.interactive:
                    if sq_idx != self.selected_sq and sq_idx not in self.legal_destinations:
                        p.fillRect(cell_rect, QColor(0, 229, 255, 20))

                # 5. EVIDENZIAZIONE MIRATA: Casella di Partenza Selezionata
                if sq_idx == self.selected_sq:
                    p.fillRect(cell_rect, QColor(0, 229, 255, 60))
                    p.setPen(QPen(QColor("#00e5ff"), 2.0))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawRect(cell_rect.adjusted(1, 1, -1, -1))

                # 6. EVIDENZIAZIONE MIRATA: Solo le Caselle di Arrivo Consentite (legal_destinations)
                if sq_idx in self.legal_destinations:
                    target_piece = self.board.piece_at(sq_idx) if self.board else None
                    if target_piece:
                        # Casella con pezzo avversario da catturare: riquadro neon rosso
                        p.fillRect(cell_rect, QColor(255, 51, 102, 35))
                        p.setPen(QPen(QColor("#ff3366"), 1.8))
                        p.setBrush(Qt.BrushStyle.NoBrush)
                        p.drawRect(cell_rect.adjusted(2, 2, -2, -2))
                    else:
                        # Casella libera: ottagono centrale compatto neon cian
                        dot_r = sq * 0.14
                        cx_sq, cy_sq = px + sq / 2.0, py + sq / 2.0
                        dot_pts = [
                            QPointF(cx_sq + dot_r * math.cos(i * math.pi / 4.0),
                                    cy_sq + dot_r * math.sin(i * math.pi / 4.0))
                            for i in range(8)
                        ]
                        p.setPen(Qt.PenStyle.NoPen)
                        p.setBrush(QBrush(QColor(0, 229, 255, 175)))
                        p.drawPolygon(QPolygonF(dot_pts))
                        # IMPORTANTE: Resetta il brush a NoBrush per evitare leak di riempimento su altre caselle!
                        p.setBrush(Qt.BrushStyle.NoBrush)

        # ── Rendering Pezzi Scacchistici ──────────────────────────────────────
        font_piece = QFont("Segoe UI Symbol", int(sq * 0.65), QFont.Weight.Bold)
        p.setFont(font_piece)

        if self.board:
            for sq_idx in chess.SQUARES:
                piece = self.board.piece_at(sq_idx)
                if not piece:
                    continue

                f = chess.square_file(sq_idx)
                r = chess.square_rank(sq_idx)
                px = ox + f * sq
                py = oy + (7 - r) * sq
                txt = UNICODE_PIECES.get((piece.color, piece.piece_type), "?")

                if piece.color == chess.WHITE:
                    p.setPen(QColor(0, 229, 255, 130))
                    p.drawText(QRectF(px + 1, py + 1, sq, sq), Qt.AlignmentFlag.AlignCenter, txt)
                    p.setPen(QColor("#ffffff"))
                    p.drawText(QRectF(px, py, sq, sq), Qt.AlignmentFlag.AlignCenter, txt)
                else:
                    p.setPen(QColor(189, 0, 255, 140))
                    p.drawText(QRectF(px + 1, py + 1, sq, sq), Qt.AlignmentFlag.AlignCenter, txt)
                    p.setPen(QColor("#ffb700"))
                    p.drawText(QRectF(px, py, sq, sq), Qt.AlignmentFlag.AlignCenter, txt)

        # ── Vettore Traiettoria Neon Mossa Alternativa ────────────────────────
        if self.analysis_mode and self.analysis_best_move:
            f1 = chess.square_file(self.analysis_best_move.from_square)
            r1 = chess.square_rank(self.analysis_best_move.from_square)
            f2 = chess.square_file(self.analysis_best_move.to_square)
            r2 = chess.square_rank(self.analysis_best_move.to_square)
            x1 = ox + f1 * sq + sq / 2.0
            y1 = oy + (7 - r1) * sq + sq / 2.0
            x2 = ox + f2 * sq + sq / 2.0
            y2 = oy + (7 - r2) * sq + sq / 2.0
            dx = x2 - x1
            dy = y2 - y1
            dist = math.hypot(dx, dy)
            if dist > 8.0:
                ux, uy = dx / dist, dy / dist
                start_x, start_y = x1 + ux * (sq * 0.20), y1 + uy * (sq * 0.20)
                end_x, end_y = x2 - ux * (sq * 0.20), y2 - uy * (sq * 0.20)

                # Alone sfumato
                p.setPen(QPen(QColor(0, 255, 136, 85), 6.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(QPointF(start_x, start_y), QPointF(end_x, end_y))

                # Traccia principale neon smeraldo
                p.setPen(QPen(QColor(0, 255, 136, 240), 2.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(QPointF(start_x, start_y), QPointF(end_x, end_y))

                # Punta della freccia direzionale
                angle = math.atan2(dy, dx)
                arrow_size = min(sq * 0.32, 17.0)
                tip = QPointF(end_x, end_y)
                p_left = QPointF(end_x - arrow_size * math.cos(angle - math.pi / 6.0),
                                 end_y - arrow_size * math.sin(angle - math.pi / 6.0))
                p_right = QPointF(end_x - arrow_size * math.cos(angle + math.pi / 6.0),
                                  end_y - arrow_size * math.sin(angle + math.pi / 6.0))
                p.setPen(QPen(QColor(255, 255, 255, 240), 1.0))
                p.setBrush(QBrush(QColor(0, 255, 136, 240)))
                p.drawPolygon(QPolygonF([tip, p_left, p_right]))
                p.setBrush(Qt.BrushStyle.NoBrush)

        # ── Vettore Traiettoria Neon Suggerimento Tattico (Ambra/Oro) ─────────
        if self.hint_move and not self.analysis_mode:
            f1 = chess.square_file(self.hint_move.from_square)
            r1 = chess.square_rank(self.hint_move.from_square)
            f2 = chess.square_file(self.hint_move.to_square)
            r2 = chess.square_rank(self.hint_move.to_square)
            x1 = ox + f1 * sq + sq / 2.0
            y1 = oy + (7 - r1) * sq + sq / 2.0
            x2 = ox + f2 * sq + sq / 2.0
            y2 = oy + (7 - r2) * sq + sq / 2.0
            dx = x2 - x1
            dy = y2 - y1
            dist = math.hypot(dx, dy)
            if dist > 8.0:
                ux, uy = dx / dist, dy / dist
                start_x, start_y = x1 + ux * (sq * 0.20), y1 + uy * (sq * 0.20)
                end_x, end_y = x2 - ux * (sq * 0.20), y2 - uy * (sq * 0.20)

                # Alone sfumato ambra
                p.setPen(QPen(QColor(255, 170, 0, 85), 6.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(QPointF(start_x, start_y), QPointF(end_x, end_y))

                # Traccia principale neon oro
                p.setPen(QPen(QColor(255, 204, 0, 240), 2.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(QPointF(start_x, start_y), QPointF(end_x, end_y))

                # Punta della freccia direzionale
                angle = math.atan2(dy, dx)
                arrow_size = min(sq * 0.32, 17.0)
                tip = QPointF(end_x, end_y)
                p_left = QPointF(end_x - arrow_size * math.cos(angle - math.pi / 6.0),
                                 end_y - arrow_size * math.sin(angle - math.pi / 6.0))
                p_right = QPointF(end_x - arrow_size * math.cos(angle + math.pi / 6.0),
                                  end_y - arrow_size * math.sin(angle + math.pi / 6.0))
                p.setPen(QPen(QColor(255, 255, 255, 240), 1.0))
                p.setBrush(QBrush(QColor(255, 204, 0, 240)))
                p.drawPolygon(QPolygonF([tip, p_left, p_right]))
                p.setBrush(Qt.BrushStyle.NoBrush)

        # ── Coordinate HUD ────────────────────────────────────────────────────
        p.setFont(QFont("Courier New", 6, QFont.Weight.Bold))
        p.setPen(QColor(C.PRI_DIM))

        files_label = ["A", "B", "C", "D", "E", "F", "G", "H"]
        for i, lab in enumerate(files_label):
            tx = ox + i * sq
            p.drawText(QRectF(tx, oy + bw + 1, sq, 10), Qt.AlignmentFlag.AlignCenter, lab)
            p.drawText(QRectF(tx, oy - 11, sq, 10), Qt.AlignmentFlag.AlignCenter, lab)

        for i in range(8):
            ty = oy + (7 - i) * sq
            p.drawText(QRectF(ox - 10, ty, 8, sq), Qt.AlignmentFlag.AlignCenter, str(i + 1))
            p.drawText(QRectF(ox + bw + 2, ty, 8, sq), Qt.AlignmentFlag.AlignCenter, str(i + 1))

        p.end()


class StratosHudWidget(StratosVoiceCommentaryMixin, QWidget):
    """
    Widget scacchistico centrale integrato direttamente nello stack dell'HUD principale.
    Contiene la scacchiera 8x8 al centro e il nucleo ottagonale compatto nell'angolo in alto a destra.
    """
    request_close = pyqtSignal()
    game_state_changed = pyqtSignal(object, bool, bool, bool, bool, str)

    def __init__(self, parent=None, main_hud=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet("background: transparent;")

        self._main_hud = main_hud
        self._user_name = get_user_name() or "Romano"
        self._last_speech_time = 0.0
        self._moves_since_speech = 0
        self._recent_utterances: list[str] = []
        self._game_active = False
        self._puzzle_mode = False
        self._active_puzzle: Optional[dict] = None
        self._active_puzzle_file: Optional[Path] = None
        self._last_postgame_moments: list[dict] = []
        self._postgame_moments: list[dict] = []
        self._postgame_idx: int = 0
        self._postgame_timer: Optional[QTimer] = None
        self.side_widget: Optional[QWidget] = None

        self._build_ui()
        self._init_events()

    def set_main_hud(self, hud) -> None:
        """Collega il widget HUD centrale al nucleo d'angolo per la sincronizzazione grafica."""
        self._main_hud = hud
        if hasattr(self, "corner_core") and self.corner_core:
            self.corner_core.set_main_hud(hud)

    @property
    def is_game_active(self) -> bool:
        """Indica se una partita a scacchi S.T.R.A.T.O.S. è in corso."""
        return bool(self._game_active)

    def is_active(self) -> bool:
        """Alias booleano per verificare se la partita è attiva."""
        return bool(self._game_active)

    def _build_ui(self):
        main_lay = QVBoxLayout(self)
        main_lay.setContentsMargins(10, 8, 10, 8)
        main_lay.setSpacing(6)

        # ── Header HUD Superiore: Titolo + Corner Core Ottagonale ─────────────
        hdr = QHBoxLayout()
        hdr.setSpacing(10)

        v_title = QVBoxLayout()
        v_title.setSpacing(2)

        lbl_proto = QLabel("O.C.T.A.V.I.A. // S.T.R.A.T.O.S.")
        lbl_proto.setFont(QFont("Courier New", 10, QFont.Weight.Bold))
        lbl_proto.setStyleSheet("color: #00e5ff; background: transparent; letter-spacing: 1px;")

        self.lbl_status = QLabel(f"TURNO: {self._user_name.upper()} (BIANCHI)")
        self.lbl_status.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        self.lbl_status.setStyleSheet("color: #00ff88; background: transparent;")

        self.lbl_sub = QLabel("SCACCHIERA HUD ATTIVA · SOTTOSISTEMA STRATEGICO")
        self.lbl_sub.setFont(QFont("Courier New", 6))
        self.lbl_sub.setStyleSheet("color: #8bb0cf; background: transparent;")

        v_title.addWidget(lbl_proto)
        v_title.addWidget(self.lbl_status)
        v_title.addWidget(self.lbl_sub)
        hdr.addLayout(v_title, stretch=1)

        # Corner Core 3D Ottagonale compatto nell'angolo superiore
        self.corner_core = StratosCornerCore(self, size=135, main_hud=self._main_hud)
        hdr.addWidget(self.corner_core, alignment=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        main_lay.addLayout(hdr)

        # ── Scacchiera 8x8 Centrale ───────────────────────────────────────────
        self.board_widget = StratosChessBoard(self)
        main_lay.addWidget(self.board_widget, stretch=1)

        # ── Feedback Vocale e Commento Reattivo di Octavia ────────────────────
        self.lbl_comment = QLabel("« In attesa della tua mossa, Romano. »")
        self.lbl_comment.setFont(QFont("Courier New", 8))
        self.lbl_comment.setStyleSheet("color: #ffcc00; background: transparent; padding: 2px;")
        self.lbl_comment.setAlignment(Qt.AlignmentFlag.AlignCenter)
        main_lay.addWidget(self.lbl_comment)

        # ── Barra Inferiore Controlli ─────────────────────────────────────────
        bot_bar = QHBoxLayout()
        bot_bar.setSpacing(8)

        btn_style = """
            QPushButton {
                background: rgba(10, 20, 35, 210);
                color: #00e5ff;
                border: 1px solid #00e5ff;
                border-radius: 4px;
                padding: 4px 12px;
                font-family: 'Courier New';
                font-size: 8pt;
                font-weight: bold;
            }
            QPushButton:hover {
                background: rgba(0, 229, 255, 40);
                border-color: #ffffff;
                color: #ffffff;
            }
        """

        self.btn_restart = QPushButton("↺ NUOVA PARTITA")
        self.btn_restart.setStyleSheet(btn_style)
        self.btn_restart.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_restart.clicked.connect(self.restart_game)
        bot_bar.addWidget(self.btn_restart)

        self.btn_hint = QPushButton("💡 SUGGERIMENTO")
        self.btn_hint.setStyleSheet(btn_style.replace("#00e5ff", "#ffaa00"))
        self.btn_hint.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_hint.clicked.connect(self.request_tactical_hint)
        bot_bar.addWidget(self.btn_hint)

        self.btn_review = QPushButton("🔬 ANALISI PARTITE")
        self.btn_review.setStyleSheet(btn_style.replace("#00e5ff", "#00ff88"))
        self.btn_review.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_review.clicked.connect(self._open_analysis_tab)
        bot_bar.addWidget(self.btn_review)

        bot_bar.addStretch()

        self.btn_close = QPushButton("✕ CHIUDI HUD")
        self.btn_close.setStyleSheet(btn_style.replace("#00e5ff", "#ff3366"))
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.clicked.connect(self._on_close_clicked)
        bot_bar.addWidget(self.btn_close)

        main_lay.addLayout(bot_bar)

    def request_tactical_hint(self) -> None:
        """
        Calcola la mossa ottimale per l'utente, evidenzia caselle e traiettoria neon
        sulla scacchiera centrale, aggiorna lo stato, i riquadri e pronuncia a voce alta il consiglio.
        """
        if not self._game_active or not self.board_widget.board or self.board_widget.board.is_game_over():
            msg = "La partita non è attiva. Avvia una nuova partita per richiedere un suggerimento tattico."
            self.lbl_comment.setText(f"« {msg} »")
            OctaviaVoice.speak(msg)
            return

        if self.board_widget.board.turn != chess.WHITE:
            msg = f"{self._user_name}, attendi il completamento del mio turno prima di richiedere un consiglio tattico."
            self.lbl_comment.setText(f"« {msg} »")
            OctaviaVoice.speak(msg)
            return

        hint = calculate_tactical_hint(self.board_widget.board, self._user_name)
        if not hint:
            msg = f"{self._user_name}, nessuna mossa tattica ottimale individuabile nella posizione corrente."
            self.lbl_comment.setText(f"« {msg} »")
            OctaviaVoice.speak(msg)
            return

        # 1. Evidenziazione visiva neon sulla scacchiera centrale HUD
        self.board_widget.show_hint(hint["best_move"])

        # 2. Aggiornamento etichette di stato e commento nell'HUD
        self.lbl_status.setText(f"SUGGERIMENTO: {hint['piece_name'].upper()} IN {hint['to_name'].upper()} ({hint['san']})")
        self.lbl_status.setStyleSheet("color: #ffaa00; background: transparent;")
        self.lbl_comment.setText(f"« {hint['voice']} »")

        # 3. Aggiornamento riquadro laterale
        main_win = self.window()
        side = getattr(self, "side_widget", None) or getattr(main_win, "stratos_side_widget", None)
        if side and hasattr(side, "display_tactical_hint"):
            side.display_tactical_hint(hint)

        # 4. Spiegazione vocale esplicita di Octavia tramite Edge TTS
        OctaviaVoice.speak(hint["voice"])

    def _open_analysis_tab(self) -> None:
        """Apre la scheda di analisi post-mortem nel pannello laterale destro."""
        main_win = self.window()
        if hasattr(main_win, "stratos_side_widget"):
            main_win.stratos_side_widget.show_analysis_tab()

    def show_analysis_moment(self, moment: dict) -> None:
        """Mostra sulla scacchiera il momento di errore selezionato con le linee alternative."""
        self.board_widget.set_analysis_move(
            moment["fen_before"],
            moment["move_played"],
            moment["best_move"],
        )
        self.lbl_status.setText(
            f"ANALISI MOSSA {moment['move_num']}: {moment['played_san']} ({moment['tag']}) ➔ MIGLIORE: {moment['best_san']}"
        )
        self.lbl_status.setStyleSheet("color: #00ff88; background: transparent;")
        self.lbl_sub.setText(f"DIAGNOSI S.T.R.A.T.O.S. // PERDITA POSIZIONALE: -{moment['loss']} CP")
        self.lbl_comment.setText(f"« {moment['voice_comment']} »")

    def clear_analysis_mode(self) -> None:
        """Esce dalla modalità analisi e ripristina la scacchiera interattiva."""
        self.board_widget.clear_analysis()
        self.lbl_status.setText(f"TURNO: {self._user_name.upper()} (BIANCHI)")
        self.lbl_status.setStyleSheet("color: #00ff88; background: transparent;")
        self.lbl_sub.setText("SCACCHIERA HUD ATTIVA · SOTTOSISTEMA STRATEGICO")

    def analyze_last_game(
        self,
        pgn_path: Optional[str | Path] = None,
        *,
        speak: bool = True,
        blunders_file: Optional[str | Path] = None,
        auto_step_ms: int = 0,
    ) -> list[dict]:
        """
        Analizza l'ultima partita salvata in PGN (o il percorso indicato),
        archivia i momenti critici in `stratos_blunders.json` ed evidenzia
        sulla scacchiera i punti chiave con spiegazione vocale.
        """
        self._puzzle_mode = False
        self._active_puzzle = None
        target = Path(pgn_path) if pgn_path else get_latest_pgn_path()
        if not target or not target.exists():
            msg = f"Nessuna partita PGN salvata trovata da analizzare, {self._user_name}."
            if speak:
                self._speak(msg, force=True)
            else:
                self.lbl_comment.setText(f"« {msg} »")
            return []

        moments = analyze_pgn_game(
            target,
            save_to_archive=True,
            blunders_file=blunders_file,
        )
        self._last_postgame_moments = list(moments)

        main_win = self.window()
        panel = getattr(main_win, "stratos_status_panel", None)
        if panel and hasattr(panel, "show_postgame_summary"):
            panel.show_postgame_summary(len(moments))

        if moments:
            self.lbl_sub.setText(
                f"ANALISI POST-PARTITA // {len(moments)} MOMENTI CRITICI ARCHIVIATI"
            )
        else:
            self.lbl_sub.setText("ANALISI POST-PARTITA // NESSUN ERRORE CRITICO RILEVATO")

        self.narrate_postgame_blunders(moments, speak=speak, auto_step_ms=auto_step_ms)
        return moments

    def start_blunder_puzzle(
        self,
        puzzle: Optional[dict] = None,
        *,
        blunders_file: Optional[str | Path] = None,
        speak: bool = True,
    ) -> Optional[dict]:
        """
        Avvia la modalità 'Puzzle dai tuoi errori' caricando sulla scacchiera una
        posizione critica tratta da `stratos_blunders.json` affinché l'utente trovi
        la mossa migliore e si riscatti.
        """
        chosen = dict(puzzle) if puzzle else get_random_blunder_puzzle(blunders_file=blunders_file)
        if not chosen or not chosen.get("fen"):
            msg = (
                f"Nessun errore archiviato disponibile per il puzzle, {self._user_name}. "
                "Completa o analizza prima una partita!"
            )
            if speak:
                self._speak(msg, force=True)
            else:
                self.lbl_comment.setText(f"« {msg} »")
            return None

        if self._postgame_timer:
            try:
                self._postgame_timer.stop()
            except Exception:
                pass
            self._postgame_timer = None

        self._puzzle_mode = True
        self._active_puzzle = chosen
        self._active_puzzle_file = Path(blunders_file) if blunders_file else None
        self._game_active = False

        if chess is not None:
            self.board_widget.clear_analysis()
            self.board_widget.clear_hint()
            self.board_widget.board = chess.Board(chosen["fen"])
            self.board_widget.selected_sq = None
            self.board_widget.legal_destinations = []
            self.board_widget.last_move = None
            self.board_widget.interactive = True
            self.board_widget.update()

        move_num = int(chosen.get("move_num") or 0)
        self.lbl_status.setText("🧩 PUZZLE DAI TUOI ERRORI — TROVA LA MOSSA MIGLIORE")
        self.lbl_status.setStyleSheet("color: #ffaa00; background: transparent;")
        self.lbl_sub.setText(
            f"RISCATTO TATTICO // MOSSA {move_num or '?'} · ERRORE PRECEDENTE: -{chosen.get('eval_drop', 0)} CP"
        )

        main_win = self.window()
        panel = getattr(main_win, "stratos_status_panel", None)
        if panel and hasattr(panel, "show_puzzle_status"):
            panel.show_puzzle_status(True, move_num=move_num)

        self.narrate_puzzle_prompt(chosen, speak=speak)
        return chosen

    def _init_events(self):
        self.board_widget.move_made.connect(self._on_user_move)
        try:
            worker = OctaviaVoice.get_instance().worker
            worker.started_speaking.connect(lambda _: self.corner_core.set_state("SPEAKING"))
            worker.finished_speaking.connect(lambda _: self.corner_core.set_state("LISTENING"))
        except Exception:
            pass

    def showEvent(self, event):
        super().showEvent(event)
        if not self._game_active:
            self.new_game(speak_intro=False)

    def restart_game(self) -> None:
        """Riavvia la partita applicando la logica di apertura variata e silenzio casuale."""
        self.new_game(speak_intro=True)

    def new_game(self, speak_intro: bool = False, opening_phrase: Optional[str] = None):
        """Inizia o riavvia una sessione scacchistica con reset della scacchiera e sincronizzazione vocale."""
        self._puzzle_mode = False
        self._active_puzzle = None
        self._active_puzzle_file = None
        if self._postgame_timer:
            try:
                self._postgame_timer.stop()
            except Exception:
                pass
            self._postgame_timer = None
        self.board_widget.reset_board()
        self.corner_core.set_state("LISTENING")
        self.lbl_status.setText(f"TURNO: {self._user_name.upper()} (BIANCHI)")
        self.lbl_status.setStyleSheet("color: #00ff88; background: transparent;")
        self.lbl_sub.setText("SCACCHIERA HUD ATTIVA · SOTTOSISTEMA STRATEGICO")
        self._game_active = True

        self.game_state_changed.emit(self.board_widget.board, True, True, False, False, "")

        if opening_phrase:
            self.lbl_comment.setText(f"« {opening_phrase} »")
            self.board_widget.interactive = True
        elif speak_intro:
            phrase = get_stratos_opening_phrase(self._user_name, silence_prob=0.45)
            if phrase:
                self.lbl_comment.setText(f"« {phrase} »")
                # Blocca l'interattività fino al termine del messaggio vocale
                self.board_widget.interactive = False
                self._speak_opening_and_enable(phrase)
            else:
                self.lbl_comment.setText("« Silenzio operativo. Concentrazione assoluta. »")
                self.board_widget.interactive = True
        else:
            self.lbl_comment.setText("« Silenzio operativo. Concentrazione assoluta. »")
            self.board_widget.interactive = True

        # Aggiorna anche le schede laterali nel pannello destro
        main_win = self.window()
        if hasattr(main_win, "stratos_side_widget"):
            main_win.stratos_side_widget.refresh_stats()

    def _on_user_move(self, move: chess.Move):
        """Gestisce la mossa dell'utente verificando puzzle attivo, scacco matto o stallo."""
        self.board_widget.clear_hint()
        board = self.board_widget.board
        if not board:
            return

        # 0. Gestione modalità 'Puzzle dai tuoi errori'
        if self._puzzle_mode and self._active_puzzle:
            puzzle = self._active_puzzle
            fen = str(puzzle.get("fen", ""))
            best_uci = str(puzzle.get("best_move", "")).strip()
            played_uci = move.uci()
            played_san = played_uci
            if chess is not None and fen:
                try:
                    pre_board = chess.Board(fen)
                    if move in pre_board.legal_moves:
                        played_san = pre_board.san(move)
                except Exception:
                    pass

            solved = bool(best_uci) and (played_uci == best_uci)
            self._puzzle_mode = False
            self.board_widget.interactive = False

            main_win = self.window()
            panel = getattr(main_win, "stratos_status_panel", None)
            if panel and hasattr(panel, "show_puzzle_status"):
                panel.show_puzzle_status(False)

            if solved:
                mark_blunder_puzzle_solved(
                    fen,
                    str(puzzle.get("played_move", "")),
                    blunders_file=self._active_puzzle_file,
                )
                self.lbl_status.setText(
                    f"✓ PUZZLE RISOLTO! MOSSA OTTIMALE: {puzzle.get('best_san', best_uci)}"
                )
                self.lbl_status.setStyleSheet("color: #00ff88; background: transparent;")
                self.lbl_sub.setText("RISCATTO COMPLETATO · PREMI 'PUZZLE' PER UN'ALTRA SFIDA")
                self.narrate_puzzle_outcome(True, puzzle, played_san=played_san, speak=True)
            else:
                best_mv = None
                if chess is not None and best_uci:
                    try:
                        best_mv = chess.Move.from_uci(best_uci)
                    except Exception:
                        best_mv = None
                if fen:
                    self.board_widget.set_analysis_move(fen=fen, played_move=move, best_move=best_mv)
                self.lbl_status.setText(
                    f"✗ NON OTTIMALE ({played_san}) · MIGLIORE: {puzzle.get('best_san', best_uci)}"
                )
                self.lbl_status.setStyleSheet("color: #ff3366; background: transparent;")
                self.lbl_sub.setText("LINEA CORRETTA EVIDENZIATA IN VERDE SULLA SCACCHIERA")
                self.narrate_puzzle_outcome(False, puzzle, played_san=played_san, speak=True)
            return

        # 1. Rilevamento immediato Scacco Matto o Stallo post-mossa utente
        if board.is_checkmate():
            self._handle_game_end("win", self._user_name)
            return
        elif board.is_stalemate() or board.is_insufficient_material() or board.can_claim_draw():
            self._handle_game_end("draw", "Patta")
            return

        now = time.time()
        captured = getattr(self.board_widget, "last_captured", None)
        self.board_widget.last_captured = None

        # 2. Reazione vocale selettiva e non invasiva (silenzio operativo di default)
        spoken = False
        if board.is_check():
            # Scacco al re: momento chiave
            if (now - self._last_speech_time >= 8.0):
                line = self._get_varied_line("USER_CHECK")
                if line:
                    self._speak(line)
                    spoken = True
        elif captured and captured.piece_type in (chess.QUEEN, chess.ROOK):
            # Cattura pezzo pesante: momento chiave
            if (now - self._last_speech_time >= 6.0):
                line = self._get_varied_line("MAJOR_CAPTURE_USER")
                if line:
                    self._speak(line)
                    spoken = True
        elif captured and captured.piece_type in (chess.BISHOP, chess.KNIGHT):
            # Cattura pezzo leggero: bassa frequenza e solo se passate alcune mosse
            if (now - self._last_speech_time >= 15.0) and (self._moves_since_speech >= 3) and (random.random() < 0.25):
                line = self._get_varied_line("MINOR_CAPTURE")
                if line:
                    self._speak(line)
                    spoken = True
        elif (now - self._last_speech_time >= 35.0) and (self._moves_since_speech >= 6) and (random.random() < 0.15):
            # Complimento posizionale raro su mossa di sviluppo pulita
            line = self._get_varied_line("GOOD_MOVE_USER")
            if line:
                self._speak(line)
                spoken = True

        if not spoken:
            self._moves_since_speech += 1

        # 3. Avvio elaborazione asincrona di Octavia
        self.lbl_status.setText("OCTAVIA ELABORA LA MOSSA...")
        self.lbl_status.setStyleSheet("color: #ffcc00; background: transparent;")
        self.corner_core.set_state("THINKING")
        self.board_widget.interactive = False

        self.game_state_changed.emit(board, True, False, True, board.is_check(), "")

        self._worker = StratosAIWorker(board, self)
        self._worker.move_ready.connect(self._on_octavia_move_computed)
        self._worker.finished.connect(self._worker.deleteLater)
        self._worker.start()

    def _on_octavia_move_computed(self, move: Optional[chess.Move], category: str):
        """Applica la mossa scelta da Octavia e verifica subito lo scacco matto."""
        self.board_widget.clear_hint()
        board = self.board_widget.board
        if not board or not move:
            if board and board.is_checkmate():
                self._handle_game_end("win", self._user_name)
            elif board and (board.is_stalemate() or board.is_insufficient_material()):
                self._handle_game_end("draw", "Patta")
            else:
                self.board_widget.interactive = True
            return

        # Rileva pezzo catturato da Octavia prima del push
        captured = board.piece_at(move.to_square)
        if not captured and board.is_en_passant(move):
            captured = chess.Piece(chess.PAWN, chess.WHITE)

        self.board_widget.last_move = move
        board.push(move)
        self.board_widget.update()
        self.corner_core.set_state("LISTENING")

        # 1. Rilevamento immediato Scacco Matto o Stallo post-mossa Octavia
        if board.is_checkmate():
            self._handle_game_end("loss", "Octavia AI")
            return
        elif board.is_stalemate() or board.is_insufficient_material() or board.can_claim_draw():
            self._handle_game_end("draw", "Patta")
            return

        # 2. Se la partita continua, riabilita l'interattività dell'utente
        self.board_widget.interactive = True
        now = time.time()
        spoken = False

        if board.is_check():
            self.lbl_status.setText(f"SCACCO AL RE! TOCCA A {self._user_name.upper()}")
            self.lbl_status.setStyleSheet("color: #ff3366; background: transparent;")
            self.game_state_changed.emit(board, True, True, False, True, "")
            # Scacco di Octavia: momento chiave se cooldown rispettato
            if (now - self._last_speech_time >= 8.0):
                line = self._get_varied_line("OCTAVIA_CHECK")
                if line:
                    self._speak(line, force=True)
                    spoken = True
        else:
            self.lbl_status.setText(f"TURNO: {self._user_name.upper()} (BIANCHI)")
            self.lbl_status.setStyleSheet("color: #00ff88; background: transparent;")
            self.game_state_changed.emit(board, True, True, False, False, "")

            # Controllo catture pesanti o riflessione tattica occasionale
            if captured and captured.piece_type in (chess.QUEEN, chess.ROOK):
                if (now - self._last_speech_time >= 6.0):
                    line = self._get_varied_line("MAJOR_CAPTURE_OCTAVIA")
                    if line:
                        self._speak(line)
                        spoken = True
            elif captured and captured.piece_type in (chess.BISHOP, chess.KNIGHT):
                if (now - self._last_speech_time >= 15.0) and (self._moves_since_speech >= 3) and (random.random() < 0.25):
                    line = self._get_varied_line("MINOR_CAPTURE")
                    if line:
                        self._speak(line)
                        spoken = True
            elif (now - self._last_speech_time >= 35.0) and (self._moves_since_speech >= 6) and (random.random() < 0.15):
                line = self._get_varied_line("TACTICAL_TENSION")
                if line:
                    self._speak(line)
                    spoken = True

        if not spoken:
            self._moves_since_speech += 1

    def _handle_game_end(self, result: str, winner: str):
        """
        Gestisce la fine della partita (Game Over / Scacco Matto):
        - Blocca la scacchiera a entrambi i giocatori
        - Mostra a schermo il risultato in modo prominente
        - Riproduce la sintesi vocale neurale con Edge TTS
        - Salva il record analitico e aggiorna le metriche
        - Mantiene visibile il resoconto nei widget di stato
        """
        if not self._game_active:
            return
        self._game_active = False

        # 1. Blocco rigido della scacchiera
        self.board_widget.interactive = False
        self.board_widget.update()
        self.corner_core.set_state("LISTENING")

        # 2. Salvataggio storico nel vault, estrazione errori critici e calcolo progressi
        board = self.board_widget.board
        saved_record = None
        if board:
            saved_record = save_stratos_record(board, result=result, winner_name=winner, user_name=self._user_name)

        if saved_record and saved_record.get("pgn_file"):
            try:
                pgn_path = STRATOS_PGN_DIR / str(saved_record["pgn_file"])
                if pgn_path.exists():
                    self._last_postgame_moments = analyze_pgn_game(pgn_path, save_to_archive=True)
                    main_win_pg = self.window()
                    panel_pg = getattr(main_win_pg, "stratos_status_panel", None)
                    if panel_pg and hasattr(panel_pg, "show_postgame_summary"):
                        panel_pg.show_postgame_summary(len(self._last_postgame_moments))
            except Exception:
                self._last_postgame_moments = []

        stats = analyze_stratos_progress(self._user_name)

        # 3. Aggiornamento stato dei widget e del pannello laterale sinistro
        self.game_state_changed.emit(board, False, False, False, False, result)

        # 4. Aggiornamento UI centrale e dialogo vocale dedicato
        if result == "win":
            self.lbl_status.setText(f"PARTITA TERMINATA · SCACCO MATTO - VITTORIA DI {self._user_name.upper()}!")
            self.lbl_status.setStyleSheet("color: #00ff88; background: transparent;")
            self.lbl_sub.setText("SCACCO MATTO · PREMI 'NUOVA PARTITA' PER UNA NUOVA SFIDA")
            outro_speech = f"Accidenti, mi hai messo in scacco matto, {self._user_name}! Ottima mossa. " + stats.get("voice_outro", "")
        elif result == "loss":
            self.lbl_status.setText("PARTITA TERMINATA · SCACCO MATTO - VITTORIA DI OCTAVIA!")
            self.lbl_status.setStyleSheet("color: #ff3366; background: transparent;")
            self.lbl_sub.setText("SCACCO MATTO · PREMI 'NUOVA PARTITA' PER LA RIVINCITA")
            outro_speech = f"Scacco matto, {self._user_name}. Bella partita, ma ho vinto io. " + stats.get("voice_outro", "")
        else:
            self.lbl_status.setText("PARTITA TERMINATA · PATTA PER STALLO")
            self.lbl_status.setStyleSheet("color: #ffaa00; background: transparent;")
            self.lbl_sub.setText("PARITÀ · PREMI 'NUOVA PARTITA' PER GIOCARE ANCORA")
            outro_speech = f"Partita conclusa in parità, {self._user_name}. Ottima difesa da entrambe le parti. " + stats.get("voice_outro", "")

        self._speak(outro_speech, force=True)

        # 5. Notifica aggiornamento alla scheda Suggerimenti / Progressi
        main_win = self.window()
        if hasattr(main_win, "stratos_side_widget"):
            main_win.stratos_side_widget.refresh_stats()

    def _on_close_clicked(self):
        self._game_active = False
        self.game_state_changed.emit(None, False, False, False, False, "")
        OctaviaVoice.speak("Sessione scacchistica terminata. Ripristino il layout standard.")
        self.request_close.emit()


from ui_components.hud_frames import ChamferedPanel as _StratosChamferedPanel


class StratosSidebarWidget(_StratosChamferedPanel):
    """
    Riquadro posizionato nel pannello laterale destro esattamente sotto al Registro Attività.
    Contiene le sezioni dedicate 'LEZIONI' (teoria e principi) e 'SUGGERIMENTI'
    (consigli in tempo reale e analisi progressi).
    Visibile solo quando la modalità S.T.R.A.T.O.S. è attiva.
    """

    def __init__(self, parent=None, hud_widget: Optional[StratosHudWidget] = None):
        super().__init__(parent, chamfer=9.0, active=True, bg_alpha=208, border_alpha=74)
        self.hud_widget = hud_widget
        if hud_widget:
            hud_widget.side_widget = self
        self._user_name = get_user_name() or "Romano"
        self._current_blunders: list[dict] = []
        self._current_selected_blunder: Optional[dict] = None

        self._build_ui()

    def set_hud_widget(self, hud_widget: StratosHudWidget):
        self.hud_widget = hud_widget
        if hud_widget:
            hud_widget.side_widget = self

    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(9, 8, 9, 8)
        lay.setSpacing(5)

        # Header riquadro
        hdr = QHBoxLayout()
        lbl_head = QLabel("<span style='color:#ff8c00;'>◈</span> <span style='color:#00e5ff;'>S.T.R.A.T.O.S. // STRATEGIA</span>")
        lbl_head.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        lbl_head.setStyleSheet("background: transparent; border: none;")
        hdr.addWidget(lbl_head)
        hdr.addStretch()
        lay.addLayout(hdr)

        # Tab Widget con le due sezioni richieste: LEZIONI e SUGGERIMENTI
        self.tabs = QTabWidget()
        self.tabs.setStyleSheet("""
            QTabWidget::pane {
                border: 1px solid rgba(0, 229, 255, 65);
                background: rgba(4, 11, 18, 220);
                border-radius: 0px;
            }
            QTabBar::tab {
                background: rgba(7, 16, 25, 200);
                color: #9fb6c3;
                border: 1px solid rgba(0, 229, 255, 45);
                border-bottom: none;
                padding: 4px 8px;
                margin-right: 3px;
                border-radius: 0px;
                font-family: 'Courier New';
                font-size: 7pt;
                font-weight: bold;
            }
            QTabBar::tab:selected {
                background: rgba(54, 28, 9, 220);
                color: #ffa500;
                border-color: #ff8c00;
            }
            QTabBar::tab:hover {
                color: #ffffff;
                background: rgba(42, 24, 12, 200);
            }
        """)

        # ── Scheda 1: LEZIONI (Teoria, Regole e Principi Strategici) ──────────
        self.tab_lezioni = QWidget()
        lay_lez = QVBoxLayout(self.tab_lezioni)
        lay_lez.setContentsMargins(6, 6, 6, 6)
        lay_lez.setSpacing(4)

        btn_lez_style = """
            QPushButton {
                background: rgba(0, 229, 255, 18);
                color: #00e5ff;
                border: 1px solid rgba(0, 229, 255, 50);
                border-radius: 2px;
                padding: 3px 4px;
                font-family: 'Courier New';
                font-size: 6pt;
                font-weight: bold;
            }
            QPushButton:hover { background: rgba(0, 229, 255, 45); color: #ffffff; }
        """

        row1 = QHBoxLayout(); row1.setSpacing(3)
        row2 = QHBoxLayout(); row2.setSpacing(3)

        lezioni_row1 = [("arrocco", "🛡️ Arrocco"), ("en_passant", "⚡ En Passant"), ("centro", "👑 Centro")]
        lezioni_row2 = [("sviluppo", "♞ Sviluppo"), ("tattica", "🎯 Tattica"), ("finali", "🏁 Finali")]

        for k, name in lezioni_row1:
            b = QPushButton(name)
            b.setStyleSheet(btn_lez_style)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _, key=k: self._show_lesson(key))
            row1.addWidget(b)

        for k, name in lezioni_row2:
            b = QPushButton(name)
            b.setStyleSheet(btn_lez_style)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _, key=k: self._show_lesson(key))
            row2.addWidget(b)

        lay_lez.addLayout(row1)
        lay_lez.addLayout(row2)

        self.lbl_lezione_text = QLabel("Seleziona un principio strategico per ascoltare e visualizzare l'analisi di Octavia.")
        self.lbl_lezione_text.setFont(QFont("Courier New", 7))
        self.lbl_lezione_text.setStyleSheet("color: #c0d8ef; background: transparent; padding: 2px;")
        self.lbl_lezione_text.setWordWrap(True)
        lay_lez.addWidget(self.lbl_lezione_text, stretch=1)

        self.tabs.addTab(self.tab_lezioni, "📚 REGOLE & PRINCIPI")

        # ── Scheda 2: SUGGERIMENTI (Consigli in tempo reale & Progressi) ──────
        self.tab_suggerimenti = QWidget()
        lay_sug = QVBoxLayout(self.tab_suggerimenti)
        lay_sug.setContentsMargins(6, 6, 6, 6)
        lay_sug.setSpacing(4)

        top_sug_bar = QHBoxLayout()
        top_sug_bar.setSpacing(4)

        lbl_sug_head = QLabel("CONSIGLIO TATTICO & PROGRESSI")
        lbl_sug_head.setFont(QFont("Courier New", 6, QFont.Weight.Bold))
        lbl_sug_head.setStyleSheet("color: #ffaa00; background: transparent;")
        top_sug_bar.addWidget(lbl_sug_head, stretch=1)

        self.btn_advice = QPushButton("💡 CHIEDI CONSIGLIO")
        self.btn_advice.setStyleSheet("""
            QPushButton {
                background: rgba(255, 170, 0, 25);
                color: #ffaa00;
                border: 1px solid #ffaa00;
                border-radius: 2px;
                padding: 2px 6px;
                font-family: 'Courier New';
                font-size: 6pt;
                font-weight: bold;
            }
            QPushButton:hover { background: rgba(255, 170, 0, 50); color: #ffffff; }
        """)
        self.btn_advice.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_advice.clicked.connect(self._ask_tactical_advice)
        top_sug_bar.addWidget(self.btn_advice)

        lay_sug.addLayout(top_sug_bar)

        self.lbl_suggerimento_text = QLabel("« Clicca 'CHIEDI CONSIGLIO' durante il tuo turno per analizzare la posizione. »")
        self.lbl_suggerimento_text.setFont(QFont("Courier New", 7))
        self.lbl_suggerimento_text.setStyleSheet("color: #00ff88; background: transparent; padding: 1px;")
        self.lbl_suggerimento_text.setWordWrap(True)
        lay_sug.addWidget(self.lbl_suggerimento_text)

        self.lbl_progressi_text = QLabel("Monitoraggio: Nessuna partita registrata.")
        self.lbl_progressi_text.setFont(QFont("Courier New", 6))
        self.lbl_progressi_text.setStyleSheet("color: #8bb0cf; background: rgba(0,0,0,45); border-radius: 2px; padding: 3px;")
        self.lbl_progressi_text.setWordWrap(True)
        lay_sug.addWidget(self.lbl_progressi_text, stretch=1)

        self.tabs.addTab(self.tab_suggerimenti, "💡 SUGGERIMENTI")

        # ── Scheda 3: REVISIONE & ANALISI POST-MORTEM ────────────────────────
        self.tab_analisi = QWidget()
        lay_an = QVBoxLayout(self.tab_analisi)
        lay_an.setContentsMargins(6, 6, 6, 6)
        lay_an.setSpacing(4)

        # Barra superiore: selezione partita salvata e sfoglia PGN
        lbl_sel_partita = QLabel("PARTITE SALVATE NEL VAULT:")
        lbl_sel_partita.setFont(QFont("Courier New", 6, QFont.Weight.Bold))
        lbl_sel_partita.setStyleSheet("color: #00e5ff; background: transparent;")
        lay_an.addWidget(lbl_sel_partita)

        row_sel = QHBoxLayout()
        row_sel.setSpacing(3)

        self.combo_games = QComboBox()
        self.combo_games.setStyleSheet("""
            QComboBox {
                background: rgba(8, 20, 34, 230);
                color: #c0e0ff;
                border: 1px solid rgba(0, 229, 255, 60);
                border-radius: 2px;
                padding: 2px 4px;
                font-family: 'Courier New';
                font-size: 6pt;
            }
            QComboBox QAbstractItemView {
                background: #081422;
                color: #c0e0ff;
                selection-background-color: #00e5ff;
                selection-color: #00060a;
            }
        """)
        row_sel.addWidget(self.combo_games, stretch=1)

        btn_load_style = """
            QPushButton {
                background: rgba(0, 229, 255, 20);
                color: #00e5ff;
                border: 1px solid rgba(0, 229, 255, 60);
                border-radius: 2px;
                padding: 2px 5px;
                font-family: 'Courier New';
                font-size: 6pt;
                font-weight: bold;
            }
            QPushButton:hover { background: rgba(0, 229, 255, 50); color: #ffffff; }
        """

        self.btn_browse_pgn = QPushButton("📂 PGN")
        self.btn_browse_pgn.setStyleSheet(btn_load_style)
        self.btn_browse_pgn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_browse_pgn.clicked.connect(self._on_browse_pgn_clicked)
        row_sel.addWidget(self.btn_browse_pgn)

        self.btn_scan_game = QPushButton("⚡ ANALIZZA")
        self.btn_scan_game.setStyleSheet(btn_load_style.replace("#00e5ff", "#00ff88"))
        self.btn_scan_game.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_scan_game.clicked.connect(self._on_scan_game_clicked)
        row_sel.addWidget(self.btn_scan_game)

        lay_an.addLayout(row_sel)

        # Elenco dei blunder e momenti critici rilevati
        lbl_blunder_hdr = QLabel("MOMENTI CRITICI & MOSSE ALTERNATIVE:")
        lbl_blunder_hdr.setFont(QFont("Courier New", 6, QFont.Weight.Bold))
        lbl_blunder_hdr.setStyleSheet("color: #ffaa00; background: transparent;")
        lay_an.addWidget(lbl_blunder_hdr)

        self.list_blunders = QListWidget()
        self.list_blunders.setStyleSheet("""
            QListWidget {
                background: rgba(4, 12, 22, 220);
                color: #8ffcff;
                border: 1px solid rgba(0, 229, 255, 35);
                border-radius: 3px;
                font-family: 'Courier New';
                font-size: 6.5pt;
                padding: 2px;
            }
            QListWidget::item {
                padding: 3px 4px;
                border-bottom: 1px solid rgba(0, 229, 255, 15);
            }
            QListWidget::item:selected {
                background: rgba(0, 255, 136, 40);
                color: #ffffff;
                border: 1px solid #00ff88;
            }
            QListWidget::item:hover {
                background: rgba(0, 229, 255, 25);
            }
        """)
        self.list_blunders.itemClicked.connect(self._on_blunder_item_clicked)
        lay_an.addWidget(self.list_blunders, stretch=1)

        # Spiegazione dettagliata dell'errore
        self.lbl_blunder_explanation = QLabel("Seleziona una partita salvata o carica un file PGN per visualizzare gli errori e le linee ottimali.")
        self.lbl_blunder_explanation.setFont(QFont("Courier New", 7))
        self.lbl_blunder_explanation.setStyleSheet("color: #c0d8ef; background: rgba(0, 10, 20, 160); border: 1px solid rgba(0, 229, 255, 25); border-radius: 2px; padding: 4px;")
        self.lbl_blunder_explanation.setWordWrap(True)
        lay_an.addWidget(self.lbl_blunder_explanation)

        # Azioni inferiori: ascolto commento vocale e ritorno al gioco
        row_act = QHBoxLayout()
        row_act.setSpacing(3)

        self.btn_voice_explain = QPushButton("🔊 ASCOLTA OCTAVIA")
        self.btn_voice_explain.setStyleSheet(btn_load_style)
        self.btn_voice_explain.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_voice_explain.clicked.connect(self._on_voice_explain_clicked)
        row_act.addWidget(self.btn_voice_explain, stretch=1)

        self.btn_return_live = QPushButton("↺ TORNA AL GIOCO")
        self.btn_return_live.setStyleSheet(btn_load_style.replace("#00e5ff", "#ffaa00"))
        self.btn_return_live.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_return_live.clicked.connect(self._on_return_live_clicked)
        row_act.addWidget(self.btn_return_live)

        lay_an.addLayout(row_act)

        self.tabs.addTab(self.tab_analisi, "🔬 REVISIONE & ERRORI")

        lay.addWidget(self.tabs)

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_stats()
        self.populate_saved_games()

    def show_analysis_tab(self):
        """Passa alla scheda di analisi post-mortem e aggiorna l'elenco delle partite salvate."""
        self.tabs.setCurrentWidget(self.tab_analisi)
        self.populate_saved_games()

    def populate_saved_games(self):
        """Aggiorna il combobox con le partite salvate nello storico del vault."""
        self.combo_games.clear()
        games = get_saved_stratos_games()
        if games:
            for g in games:
                self.combo_games.addItem(g["title"], g)
        else:
            self.combo_games.addItem("Partita Dimostrativa S.T.R.A.T.O.S. (Esempio Tattico)", {"demo": True})

    def _on_browse_pgn_clicked(self):
        """Permette di selezionare un file PGN esterno tramite file dialog."""
        from memory.stratos_tracker import STRATOS_PGN_DIR
        start_dir = str(STRATOS_PGN_DIR) if STRATOS_PGN_DIR.exists() else ""
        file_path, _ = QFileDialog.getOpenFileName(self, "Apri Partita PGN", start_dir, "File PGN (*.pgn);;Tutti i file (*.*)")
        if file_path:
            p = Path(file_path)
            title = f"PGN Esterno: {p.name}"
            item_data = {"game_id": p.stem, "title": title, "pgn_path": str(p)}
            self.combo_games.insertItem(0, title, item_data)
            self.combo_games.setCurrentIndex(0)
            self._on_scan_game_clicked()

    def _on_scan_game_clicked(self):
        """Carica la partita selezionata e scansiona tutti i blunder e momenti critici."""
        idx = self.combo_games.currentIndex()
        if idx < 0:
            return
        data = self.combo_games.itemData(idx)
        if not data:
            return

        game = None
        if data.get("demo"):
            import io
            import chess.pgn as _chess_pgn
            demo_pgn = (
                '[Event "O.C.T.A.V.I.A. S.T.R.A.T.O.S. Demo"]\n'
                '[White "Romano"]\n[Black "Octavia AI"]\n[Result "0-1"]\n\n'
                '1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. c3 Nf6 5. d4 exd4 6. cxd4 Bb4+ '
                '7. Bd2 Bxd2+ 8. Nbxd2 d5 9. exd5 Nxd5 10. Qb3 Nce7 11. O-O O-O '
                '12. Rfe1 c6 13. a4 Qb6 14. Qa3 Be6 15. a5 Qc7 16. Ne4 Rad8 '
                '17. Neg5 Bf5 18. Rac1 h6 19. Ne4 Qf4 20. Ng3 Bg4 21. Re4 Qxc1+ 0-1\n'
            )
            game = _chess_pgn.read_game(io.StringIO(demo_pgn))
        elif data.get("pgn_path"):
            game = load_game_from_pgn(data["pgn_path"])

        if not game:
            self.lbl_blunder_explanation.setText("Impossibile caricare la partita selezionata.")
            return

        # Offload analisi Minimax su thread in background per non congelare il main thread Qt
        self.list_blunders.clear()
        self.list_blunders.addItem("⏳ Analisi tattica in corso...")
        self.lbl_blunder_explanation.setText("<b>Analisi in corso...</b> Valutazione delle mosse della partita.")

        def _apply_blunders(blunders_res: list) -> None:
            self.list_blunders.clear()
            self._current_blunders = blunders_res
            if not blunders_res:
                self.list_blunders.addItem("✨ Nessun errore critico riscontrato.")
                self.lbl_blunder_explanation.setText(
                    "<b>Analisi Completata:</b> Ottima precisione! Non sono stati rilevati blunder o perdite significative di materiale in questa partita."
                )
                self._current_selected_blunder = None
                return
            for b in blunders_res:
                item_text = f"{b['badge']} Mossa {b['move_num']}: {b['played_san']}? (-{b['loss']} cp) ➔ Migliore: {b['best_san']}"
                it = QListWidgetItem(item_text)
                it.setData(Qt.ItemDataRole.UserRole, b)
                self.list_blunders.addItem(it)
            self.list_blunders.setCurrentRow(0)
            self._on_blunder_item_clicked(self.list_blunders.item(0))

        import os as _os
        if _os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
            try:
                _apply_blunders(analyze_game_blunders(game, user_color=chess.WHITE))
            except Exception:
                _apply_blunders([])
            return

        def _bg_scan() -> None:
            try:
                res = analyze_game_blunders(game, user_color=chess.WHITE)
            except Exception:
                res = []
            QTimer.singleShot(0, lambda r=res: _apply_blunders(r))

        import threading
        threading.Thread(target=_bg_scan, daemon=True, name="stratos-blunder-scan").start()

    def _on_blunder_item_clicked(self, item: QListWidgetItem):
        """Aggiorna la visualizzazione HUD e la diagnosi quando si seleziona un errore."""
        if not item:
            return
        data = item.data(Qt.ItemDataRole.UserRole)
        if not data or not isinstance(data, dict):
            return

        self._current_selected_blunder = data

        desc = (
            f"<b>{data['badge']} MOSSA {data['move_num']} ({data['tag']}):</b><br>"
            f"Mossa giocata: <span style='color: #ff5577;'><b>{data['played_san']}</b></span> ➔ "
            f"Linea ottimale: <span style='color: #00ff88;'><b>{data['best_san']}</b></span><br>"
            f"<i>{data['text_detail']}</i>"
        )
        self.lbl_blunder_explanation.setText(desc)

        # Mostra la posizione e la freccia neon sulla scacchiera centrale HUD
        if self.hud_widget:
            self.hud_widget.show_analysis_moment(data)

    def _on_voice_explain_clicked(self):
        """Octavia commenta a voce l'errore selezionato e la linea migliore."""
        blunder = getattr(self, "_current_selected_blunder", None)
        if blunder and blunder.get("voice_comment"):
            OctaviaVoice.speak(blunder["voice_comment"])
        else:
            OctaviaVoice.speak("Seleziona un momento critico dall'elenco per ascoltare l'analisi tattica.")

    def _on_return_live_clicked(self):
        """Esce dall'analisi post-mortem e restituisce la scacchiera al gioco attivo."""
        if self.hud_widget:
            self.hud_widget.clear_analysis_mode()
        self.tabs.setCurrentWidget(self.tab_suggerimenti)

    def refresh_stats(self):
        """Aggiorna le statistiche e l'analisi dei progressi tra una partita e l'altra."""
        stats = analyze_stratos_progress(self._user_name)
        tot = stats["total_games"]
        win = stats["wins"]
        wr = stats["win_rate"]
        trend = stats["trend"]

        self.lbl_progressi_text.setText(
            f"<b>PROGRESSI:</b> {tot} partite | {win} vittorie ({wr:.0f}%) | Trend: <b>{trend.upper()}</b><br>"
            f"<i>{stats.get('voice_outro', '')}</i>"
        )

    def _show_lesson(self, lesson_key: str):
        """Mostra e spiega a voce la lezione teorica selezionata."""
        text = STRATOS_LESSONS.get(lesson_key, STRATOS_RULES.get(lesson_key, ""))
        if text:
            self.tabs.setCurrentWidget(self.tab_lezioni)
            self.lbl_lezione_text.setText(f"<b>Principio {lesson_key.upper()}:</b> {text}")
            OctaviaVoice.speak(text)

    def display_tactical_hint(self, hint: dict) -> None:
        """Visualizza il suggerimento tattico calcolato nella scheda dedicata."""
        self.tabs.setCurrentWidget(self.tab_suggerimenti)
        desc = (
            f"<b>💡 SUGGERIMENTO TATTICO: {hint['headline'].upper()}</b><br>"
            f"<i>{hint['text']}</i>"
        )
        self.lbl_suggerimento_text.setText(desc)

    def _ask_tactical_advice(self):
        """Richiede un consiglio tattico calcolato sulla scacchiera attiva dell'HUD."""
        if self.hud_widget:
            self.hud_widget.request_tactical_hint()
            return

        # Fallback se hud_widget non è direttamente agganciato
        board = chess.Board() if chess else None
        if board:
            hint = calculate_tactical_hint(board, self._user_name)
            if hint:
                self.display_tactical_hint(hint)
                OctaviaVoice.speak(hint["voice"])


# ── Alias di compatibilità ────────────────────────────────────────────────────
StratosChessWidget = StratosHudWidget
ZoneChessWidget = StratosHudWidget
ZoneChessBoard = StratosChessBoard

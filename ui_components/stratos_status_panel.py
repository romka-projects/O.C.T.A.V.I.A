"""
ui_components/stratos_status_panel.py - Riquadro di Stato HUD per S.T.R.A.T.O.S.
Posizionato nel pannello di sinistra esattamente sotto al riquadro Z.O.N.E.
Visibile solo ed esclusivamente durante le partite attive.
"""
from __future__ import annotations

from typing import Optional

try:
    import chess
except ImportError:
    chess = None  # type: ignore

try:
    from PyQt6.QtCore import Qt, pyqtSignal
    from PyQt6.QtGui import QFont, QColor
    from PyQt6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame, QPushButton
except ImportError:
    from PySide6.QtCore import Qt, Signal as pyqtSignal
    from PySide6.QtGui import QFont, QColor
    from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame, QPushButton

from memory.config_manager import get_user_name
from ui_components.theme import C
from ui_components.hud_frames import ChamferedPanel, ChamferedButton, hud_btn_qss


class StratosStatusPanel(ChamferedPanel):
    """
    Riquadro di telemetria scacchistica in tempo reale posizionato sotto a Z.O.N.E.
    Mostra a chi tocca, lo stato del turno del giocatore, le pedine mangiate e i controlli
    rapidi per l'analisi post-partita e la modalità Puzzle dai tuoi errori.
    """

    request_analyze_last_game = pyqtSignal()
    request_blunder_puzzle = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent, chamfer=9.0, active=True, bg_alpha=208, border_alpha=74)
        self._user_name = get_user_name() or "Romano"
        self._is_active = False
        self._init_ui()

    def _init_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(9, 8, 9, 8)
        lay.setSpacing(4)

        # 1. Header del Riquadro
        hdr = QHBoxLayout()
        hdr.setSpacing(4)

        title = QLabel(f"<span style='color:{C.AMBER_CORE};'>◈</span> <span style='color:{C.CYAN_STRUCT};'>S.T.R.A.T.O.S.</span>")
        title.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        title.setStyleSheet("background: transparent; border: none;")

        self.badge_live = QLabel("● LIVE")
        self.badge_live.setFont(QFont("Courier New", 6, QFont.Weight.Bold))
        self.badge_live.setStyleSheet(
            "color: #00ff88; background: rgba(0, 255, 136, 25); "
            "border: 1px solid rgba(0, 255, 136, 75); border-radius: 0px; padding: 1px 4px;"
        )

        hdr.addWidget(title)
        hdr.addStretch()
        hdr.addWidget(self.badge_live)
        lay.addLayout(hdr)

        sep = QFrame()
        sep.setFixedHeight(1)
        sep.setStyleSheet(f"background: {C.CYAN_BORDER}; border: none; margin: 1px 0;")
        lay.addWidget(sep)

        # 2. A Chi Tocca (Turno Corrente)
        lbl_turn_hdr = QLabel("▸ A CHI TOCCA:")
        lbl_turn_hdr.setFont(QFont("Courier New", 6, QFont.Weight.Bold))
        lbl_turn_hdr.setStyleSheet(f"color: {C.CYAN_MUTED}; background: transparent; border: none;")
        lay.addWidget(lbl_turn_hdr)

        self.turn_lbl = QLabel(f"{self._user_name.upper()} (BIANCHI)")
        self.turn_lbl.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        self.turn_lbl.setStyleSheet("color: #00ff88; background: transparent; border: none;")
        lay.addWidget(self.turn_lbl)

        # 3. Promemoria Visivo del Tuo Turno / Stato
        self.status_box = QFrame()
        self.status_box.setStyleSheet("""
            QFrame {
                background: rgba(0, 255, 136, 20);
                border: 1px solid rgba(0, 255, 136, 80);
                border-left: 2px solid #00ff88;
                border-radius: 0px;
            }
        """)
        sbox_lay = QVBoxLayout(self.status_box)
        sbox_lay.setContentsMargins(5, 3, 5, 3)
        sbox_lay.setSpacing(1)

        self.user_state_lbl = QLabel("🟢 È IL TUO TURNO")
        self.user_state_lbl.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        self.user_state_lbl.setStyleSheet("color: #00ff88; border: none; background: transparent;")
        sbox_lay.addWidget(self.user_state_lbl)
        lay.addWidget(self.status_box)

        # Separatore intermedio
        sep2 = QFrame()
        sep2.setFixedHeight(1)
        sep2.setStyleSheet(f"background: {C.CYAN_BORDER}; border: none; margin: 2px 0;")
        lay.addWidget(sep2)

        # 4. Pedine Mangiate (Pezzi Catturati da ambo i lati)
        lbl_cap_hdr = QLabel("▸ PEDINE MANGIATE:")
        lbl_cap_hdr.setFont(QFont("Courier New", 6, QFont.Weight.Bold))
        lbl_cap_hdr.setStyleSheet(f"color: {C.CYAN_MUTED}; background: transparent; border: none;")
        lay.addWidget(lbl_cap_hdr)

        # Catturate dall'Utente (Neri persi)
        lbl_u_tag = QLabel(f"{self._user_name}:")
        lbl_u_tag.setFont(QFont("Courier New", 6, QFont.Weight.Bold))
        lbl_u_tag.setStyleSheet("color: #00e5ff; background: transparent; border: none;")
        lay.addWidget(lbl_u_tag)

        self.user_captured_lbl = QLabel("—")
        self.user_captured_lbl.setFont(QFont("Segoe UI Symbol", 8))
        self.user_captured_lbl.setStyleSheet(
            "color: #ffa500; background: rgba(4, 11, 18, 175); border: 1px solid rgba(0, 229, 255, 40); border-radius: 0px; padding: 2px 4px;"
        )
        self.user_captured_lbl.setWordWrap(True)
        lay.addWidget(self.user_captured_lbl)

        # Catturate da Octavia (Bianchi persi)
        lbl_o_tag = QLabel("Octavia:")
        lbl_o_tag.setFont(QFont("Courier New", 6, QFont.Weight.Bold))
        lbl_o_tag.setStyleSheet("color: #ff8c00; background: transparent; border: none;")
        lay.addWidget(lbl_o_tag)

        self.octavia_captured_lbl = QLabel("—")
        self.octavia_captured_lbl.setFont(QFont("Segoe UI Symbol", 8))
        self.octavia_captured_lbl.setStyleSheet(
            "color: #f2f7fa; background: rgba(4, 11, 18, 175); border: 1px solid rgba(255, 140, 0, 55); border-radius: 0px; padding: 2px 4px;"
        )
        self.octavia_captured_lbl.setWordWrap(True)
        lay.addWidget(self.octavia_captured_lbl)

        # Bilancio / Vantaggio materiale
        self.balance_lbl = QLabel("Bilancio: Parità")
        self.balance_lbl.setFont(QFont("Courier New", 6))
        self.balance_lbl.setStyleSheet(f"color: {C.CYAN_MUTED}; background: transparent; border: none;")
        lay.addWidget(self.balance_lbl)

        # 5. Controlli Rapidi Post-Partita & Puzzle Errori
        sep3 = QFrame()
        sep3.setFixedHeight(1)
        sep3.setStyleSheet(f"background: {C.CYAN_BORDER}; border: none; margin: 2px 0;")
        lay.addWidget(sep3)

        self.btn_analyze_last = ChamferedButton("🔍 Analizza partita", self, chamfer=4.0, accent="cyan")
        self.btn_analyze_last.setFixedHeight(24)
        self.btn_analyze_last.setFont(QFont("Courier New", 6, QFont.Weight.Bold))
        self.btn_analyze_last.clicked.connect(self.request_analyze_last_game.emit)
        lay.addWidget(self.btn_analyze_last)

        self.btn_blunder_puzzle = ChamferedButton("🧩 Puzzle errori", self, chamfer=4.0, accent="amber")
        self.btn_blunder_puzzle.setFixedHeight(24)
        self.btn_blunder_puzzle.setFont(QFont("Courier New", 6, QFont.Weight.Bold))
        self.btn_blunder_puzzle.clicked.connect(self.request_blunder_puzzle.emit)
        lay.addWidget(self.btn_blunder_puzzle)

    def show_postgame_summary(self, blunder_count: int) -> None:
        """Aggiorna lo stato del pannello durante la revisione post-partita."""
        self.badge_live.setText("● ANALISI")
        self.badge_live.setStyleSheet(
            "color: #00e5ff; background: rgba(0, 229, 255, 25); "
            "border: 1px solid rgba(0, 229, 255, 70); border-radius: 2px; padding: 1px 3px;"
        )
        if blunder_count > 0:
            self.user_state_lbl.setText(f"🔍 {blunder_count} MOMENTI CRITICI")
            self.user_state_lbl.setStyleSheet("color: #00e5ff; border: none; background: transparent;")
        else:
            self.user_state_lbl.setText("✓ NESSUN ERRORE CRITICO")
            self.user_state_lbl.setStyleSheet("color: #00ff88; border: none; background: transparent;")

    def show_puzzle_status(self, active: bool, move_num: int = 0) -> None:
        """Aggiorna lo stato del pannello per la modalità Puzzle dai tuoi errori."""
        if active:
            self.badge_live.setText("● PUZZLE")
            self.badge_live.setStyleSheet(
                "color: #ffa500; background: rgba(255, 140, 0, 30); "
                "border: 1px solid rgba(255, 140, 0, 140); border-radius: 0px; padding: 1px 4px;"
            )
            self.user_state_lbl.setText(f"🧩 RISCATTO MOSSA {move_num or '?'}")
            self.user_state_lbl.setStyleSheet("color: #ffa500; border: none; background: transparent;")
        else:
            self.badge_live.setText("● LIVE")

    def set_game_active(self, active: bool):
        """Imposta lo stato di attività e aggiorna la visibilità condizionale."""
        self._is_active = active
        self.setVisible(active)

    def update_game_state(
        self,
        board: Optional[chess.Board],
        is_active: bool = True,
        is_user_turn: bool = True,
        is_thinking: bool = False,
        is_check: bool = False,
        result: str = "",
    ):
        """
        Aggiorna la telemetria della partita in tempo reale ad ogni mossa.
        Resta visibile in modalità post-partita quando c'è un risultato (Game Over / Scacco Matto).
        Si nasconde solo se non c'è una partita attiva e nessun risultato (es. chiusura HUD).
        """
        if board is None or (not is_active and not result):
            self.set_game_active(False)
            return

        self.set_game_active(True)

        # 1. Header & Badge Stato Partita
        if result:
            self.badge_live.setText("● TERMINATA")
            self.badge_live.setStyleSheet(
                "color: #ffaa00; background: rgba(255, 170, 0, 25); "
                "border: 1px solid rgba(255, 170, 0, 60); border-radius: 2px; padding: 1px 3px;"
            )
            self.turn_lbl.setText("PARTITA CONCLUSA")
            self.turn_lbl.setStyleSheet("color: #8bb0cf; background: transparent;")
        else:
            self.badge_live.setText("● LIVE")
            self.badge_live.setStyleSheet(
                "color: #00ff88; background: rgba(0, 255, 136, 25); "
                "border: 1px solid rgba(0, 255, 136, 60); border-radius: 2px; padding: 1px 3px;"
            )
            # A chi tocca
            if is_user_turn:
                self.turn_lbl.setText(f"{self._user_name.upper()} (BIANCHI)")
                self.turn_lbl.setStyleSheet("color: #00ff88; background: transparent;")
            else:
                self.turn_lbl.setText("OCTAVIA (NERI)")
                self.turn_lbl.setStyleSheet("color: #ff8c00; background: transparent; border: none;")

        # 2. Promemoria visivo del tuo turno / stato finale
        if result == "win":
            self.user_state_lbl.setText("🏆 VITTORIA - SCACCO MATTO")
            self.user_state_lbl.setStyleSheet("color: #00ff88; border: none; background: transparent;")
            self.status_box.setStyleSheet("background: rgba(0, 255, 136, 30); border: 1px solid #00ff88; border-radius: 4px;")
        elif result == "loss":
            self.user_state_lbl.setText("💀 SCONFITTA - SCACCO MATTO")
            self.user_state_lbl.setStyleSheet("color: #ff3366; border: none; background: transparent;")
            self.status_box.setStyleSheet("background: rgba(255, 51, 102, 30); border: 1px solid #ff3366; border-radius: 4px;")
        elif result == "draw":
            self.user_state_lbl.setText("🤝 PATTA PER STALLO")
            self.user_state_lbl.setStyleSheet("color: #ffcc00; border: none; background: transparent;")
            self.status_box.setStyleSheet("background: rgba(255, 204, 0, 30); border: 1px solid #ffcc00; border-radius: 4px;")
        elif is_check:
            self.user_state_lbl.setText("⚠️ RE SOTTO SCACCO!")
            self.user_state_lbl.setStyleSheet("color: #ff3366; border: none; background: transparent;")
            self.status_box.setStyleSheet("background: rgba(255, 51, 102, 25); border: 1px solid #ff3366; border-radius: 4px;")
        elif is_user_turn:
            self.user_state_lbl.setText("🟢 È IL TUO TURNO")
            self.user_state_lbl.setStyleSheet("color: #00ff88; border: none; background: transparent;")
            self.status_box.setStyleSheet("background: rgba(0, 255, 136, 20); border: 1px solid rgba(0, 255, 136, 80); border-radius: 4px;")
        elif is_thinking:
            self.user_state_lbl.setText("⏳ OCTAVIA ELABORA...")
            self.user_state_lbl.setStyleSheet("color: #ffcc00; border: none; background: transparent;")
            self.status_box.setStyleSheet("background: rgba(255, 204, 0, 20); border: 1px solid rgba(255, 204, 0, 80); border-radius: 4px;")
        else:
            self.user_state_lbl.setText("⏸ ATTESA MOSSA")
            self.user_state_lbl.setStyleSheet("color: #8bb0cf; border: none; background: transparent;")
            self.status_box.setStyleSheet("background: rgba(10, 20, 35, 120); border: 1px solid rgba(0, 229, 255, 40); border-radius: 4px;")

        # 3. Pedine mangiate & Bilancio materiale
        self._update_captured(board)

    def _update_captured(self, board: chess.Board):
        """Calcola e aggiorna i pezzi catturati da ambo i lati e il vantaggio materiale."""
        if not chess or not board:
            return

        initial_white = {chess.PAWN: 8, chess.KNIGHT: 2, chess.BISHOP: 2, chess.ROOK: 2, chess.QUEEN: 1}
        initial_black = {chess.PAWN: 8, chess.KNIGHT: 2, chess.BISHOP: 2, chess.ROOK: 2, chess.QUEEN: 1}
        current_white = {chess.PAWN: 0, chess.KNIGHT: 0, chess.BISHOP: 0, chess.ROOK: 0, chess.QUEEN: 0}
        current_black = {chess.PAWN: 0, chess.KNIGHT: 0, chess.BISHOP: 0, chess.ROOK: 0, chess.QUEEN: 0}

        values = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}
        val_white = 0
        val_black = 0

        for sq in chess.SQUARES:
            p = board.piece_at(sq)
            if p and p.piece_type != chess.KING:
                if p.color == chess.WHITE:
                    current_white[p.piece_type] += 1
                    val_white += values.get(p.piece_type, 0)
                else:
                    current_black[p.piece_type] += 1
                    val_black += values.get(p.piece_type, 0)

        order = [chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT, chess.PAWN]
        sym_black = {chess.QUEEN: "♛", chess.ROOK: "♜", chess.BISHOP: "♝", chess.KNIGHT: "♞", chess.PAWN: "♟"}
        sym_white = {chess.QUEEN: "♕", chess.ROOK: "♖", chess.BISHOP: "♗", chess.KNIGHT: "♘", chess.PAWN: "♙"}

        cap_by_user = []
        for pt in order:
            lost = max(0, initial_black[pt] - current_black[pt])
            for _ in range(lost):
                cap_by_user.append(sym_black[pt])

        cap_by_octavia = []
        for pt in order:
            lost = max(0, initial_white[pt] - current_white[pt])
            for _ in range(lost):
                cap_by_octavia.append(sym_white[pt])

        self.user_captured_lbl.setText(" ".join(cap_by_user) if cap_by_user else "Nessuna presa")
        self.octavia_captured_lbl.setText(" ".join(cap_by_octavia) if cap_by_octavia else "Nessuna presa")

        diff = val_white - val_black
        if diff > 0:
            self.balance_lbl.setText(f"Bilancio: +{diff} ({self._user_name})")
            self.balance_lbl.setStyleSheet("color: #00e5ff; background: transparent;")
        elif diff < 0:
            self.balance_lbl.setText(f"Bilancio: +{abs(diff)} (Octavia)")
            self.balance_lbl.setStyleSheet("color: #ffaa00; background: transparent;")
        else:
            self.balance_lbl.setText("Bilancio: Parità")
            self.balance_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")

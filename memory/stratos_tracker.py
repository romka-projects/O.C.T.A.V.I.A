"""
memory/stratos_tracker.py - S.T.R.A.T.O.S. Core
(Scacchi, Tattica, Record Analitico e Strategia Omni-cognitiva per Sviluppo)

Modulo di intelligenza scacchistica, tracciamento storico e analisi strategica per Octavia AI.

Direttiva Comportamentale Fondamentale:
Octavia NON annuncia MAI autonomamente di avere S.T.R.A.T.O.S. attivo, né ne spiega l'acronimo
o la funzione di propria iniziativa. Ne parla SOLO su richiesta esplicita dell'utente.
Nelle normali partite si limita a giocare, commentare le mosse e fornire analisi strategica.
"""

from __future__ import annotations

import json
import logging
import os
import random
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import chess
import threading
import chess.pgn

from memory.config_manager import get_base_dir, save_json_atomic

logger = logging.getLogger("Octavia.STRATOS")
if not logger.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("[%(asctime)s] [%(levelname)s] [STRATOS] %(message)s", datefmt="%H:%M:%S"))
    logger.addHandler(_h)
    logger.setLevel(logging.INFO)

_stratos_lock = threading.RLock()
STRATOS_VAULT_DIR = get_base_dir() / "memory" / "vault" / "progetti"
STRATOS_HISTORY_FILE = STRATOS_VAULT_DIR / "stratos_history.json"
STRATOS_PGN_DIR = STRATOS_VAULT_DIR / "stratos_games"
STRATOS_BLUNDERS_FILE = STRATOS_VAULT_DIR / "stratos_blunders.json"


# ── Definizione Ufficiale del Protocollo (attivata solo su richiesta) ──────────
STRATOS_ACRONYM = "S.T.R.A.T.O.S."
STRATOS_FULL_NAME = "Scacchi, Tattica, Record Analitico e Strategia Omni-cognitiva per Sviluppo"
STRATOS_OFFICIAL_BRIEFING = (
    "S.T.R.A.T.O.S. è l'acronimo di Scacchi, Tattica, Record Analitico e Strategia Omni-cognitiva per Sviluppo. "
    "È il mio sottosistema cognitivo dedicato all'allenamento scacchistico avanzato: integra un motore di gioco "
    "ad albero decisionale asincrono, analisi strategica in tempo reale per chiarire aperture e regole, e un archivio "
    "storico nel mio vault di memoria per monitorare l'evoluzione del tuo stile di gioco e dei tuoi progressi, Romano."
)
STRATOS_MULTITASKING_DIRECTIVE = (
    "Regola di Multitasking Solo su Richiesta Esplicita: "
    "Durante una partita attiva a S.T.R.A.T.O.S., Octavia si dedica primariamente al gioco degli scacchi, "
    "alla tattica e all'analisi strategica. Può eseguire altri compiti (come ricerche di informazioni, automazioni "
    "o altre funzioni dell'assistente) solo ed esclusivamente se richiesti in modo esplicito dall'utente tramite "
    "chat o comando vocale. Non deve avviare task autonomi o distrazioni di propria iniziativa mentre la scacchiera è attiva."
)


def get_multitasking_directive() -> str:
    """Restituisce la regola comportamentale fondamentale per il multitasking in S.T.R.A.T.O.S."""
    return STRATOS_MULTITASKING_DIRECTIVE


def _ensure_dirs():
    STRATOS_VAULT_DIR.mkdir(parents=True, exist_ok=True)
    STRATOS_PGN_DIR.mkdir(parents=True, exist_ok=True)


def is_asking_about_stratos(query: str) -> bool:
    """Verifica se l'utente sta chiedendo esplicitamente cos'è S.T.R.A.T.O.S."""
    q = query.lower()
    return "stratos" in q and any(w in q for w in ("cos'è", "cosa è", "significa", "acronimo", "spiega", "protocollo", "chi è"))


def get_stratos_explanation() -> str:
    """Restituisce la spiegazione ufficiale solo su richiesta diretta dell'utente."""
    return STRATOS_OFFICIAL_BRIEFING


def load_stratos_history() -> List[Dict[str, Any]]:
    """Carica il registro storico delle partite S.T.R.A.T.O.S."""
    _ensure_dirs()
    if not STRATOS_HISTORY_FILE.exists():
        return []
    try:
        with open(STRATOS_HISTORY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception as e:
        logger.error(f"Errore lettura stratos_history.json: {e}")
        return []


def save_stratos_record(
    board: chess.Board,
    result: str,  # "win", "loss", "draw"
    winner_name: str,
    user_name: str = "Romano",
    user_color: chess.Color = chess.WHITE,
) -> Dict[str, Any]:
    """
    Salva la partita nel vault S.T.R.A.T.O.S., generando file PGN e statistiche di gioco.
    """
    _ensure_dirs()
    now = datetime.now()
    timestamp_str = now.strftime("%Y-%m-%d %H:%M:%S")
    game_id = now.strftime("%Y%m%d_%H%M%S")

    game = chess.pgn.Game.from_board(board)
    game.headers["Event"] = "O.C.T.A.V.I.A. S.T.R.A.T.O.S."
    game.headers["Site"] = "Octavia AI Cyber HUD"
    game.headers["Date"] = now.strftime("%Y.%m.%d")
    game.headers["Round"] = str(len(load_stratos_history()) + 1)
    game.headers["White"] = user_name if user_color == chess.WHITE else "Octavia AI"
    game.headers["Black"] = "Octavia AI" if user_color == chess.WHITE else user_name

    pgn_result = "1-0" if result == "win" else ("0-1" if result == "loss" else "1/2-1/2")
    game.headers["Result"] = pgn_result
    pgn_text = str(game)

    pgn_path = STRATOS_PGN_DIR / f"stratos_{game_id}.pgn"
    try:
        with open(pgn_path, "w", encoding="utf-8") as f:
            f.write(pgn_text)
    except Exception as e:
        logger.warning(f"Errore salvataggio PGN: {e}")

    move_count = len(board.move_stack)
    center_squares = {chess.E4, chess.D4, chess.E5, chess.D5, chess.C4, chess.F4, chess.C5, chess.F5}
    user_center_moves = 0
    total_user_moves = (move_count + 1) // 2

    for i, m in enumerate(board.move_stack):
        if (i % 2 == 0 and user_color == chess.WHITE) or (i % 2 != 0 and user_color == chess.BLACK):
            if m.to_square in center_squares:
                user_center_moves += 1

    center_pct = (user_center_moves / max(1, total_user_moves)) * 100.0

    record = {
        "game_id": game_id,
        "date": timestamp_str,
        "result": result,
        "winner": winner_name,
        "user_name": user_name,
        "turns": move_count,
        "center_control_pct": round(center_pct, 1),
        "pgn_file": str(pgn_path.name),
    }

    with _stratos_lock:
        history = load_stratos_history()
        history.append(record)
        try:
            save_json_atomic(STRATOS_HISTORY_FILE, history, indent=2, backup=False)
            logger.info(f"Partita {game_id} archiviata con successo nel registro analitico S.T.R.A.T.O.S.")
        except Exception as e:
            logger.error(f"Errore salvataggio stratos_history.json: {e}")

    return record


def analyze_stratos_progress(user_name: str = "Romano") -> Dict[str, Any]:
    """
    Analizza i record analitici passati e produce un feedback sobrio e naturale.
    Non pronuncia mai l'acronimo S.T.R.A.T.O.S. autonomamente.
    """
    history = load_stratos_history()
    total_games = len(history)

    if total_games == 0:
        return {
            "total_games": 0,
            "wins": 0,
            "losses": 0,
            "draws": 0,
            "win_rate": 0.0,
            "trend": "Prima Partita",
            "voice_intro": f"Scacchiera pronta, {user_name}. Tocca a te con i bianchi: mostrami la tua apertura.",
            "voice_outro": f"Partita salvata nel vault, {user_name}. Inizio a tracciare il tuo profilo di gioco.",
        }

    wins = sum(1 for g in history if g.get("result") == "win")
    losses = sum(1 for g in history if g.get("result") == "loss")
    draws = sum(1 for g in history if g.get("result") == "draw")
    win_rate = (wins / total_games) * 100.0

    recent_games = history[-3:]
    recent_wins = sum(1 for g in recent_games if g.get("result") == "win")
    avg_center_control = sum(g.get("center_control_pct", 50.0) for g in history) / total_games
    recent_center_control = sum(g.get("center_control_pct", 50.0) for g in recent_games) / len(recent_games)

    trend = "Stabile"
    if recent_wins >= 2 or recent_center_control > (avg_center_control + 5.0):
        trend = "In Forte Crescita"
    elif recent_wins == 0 and len(recent_games) >= 3:
        trend = "In Flessione Tattica"

    if trend == "In Forte Crescita":
        voice_intro = (
            f"Bentornato sulla scacchiera, {user_name}. Nelle ultime partite hai gestito molto meglio il centro, "
            f"con un controllo salito al {recent_center_control:.0f} per cento. Mantieni questa solidità!"
        )
    elif trend == "In Flessione Tattica":
        voice_intro = (
            f"Bentornato, {user_name}. Nelle scorse sessioni abbiamo notato qualche imprecisione con la difesa dei pedoni. "
            f"Oggi mantieni alta la concentrazione."
        )
    else:
        voice_intro = (
            f"Bentornato {user_name}. Sei a {wins} vittorie su {total_games} partite. "
            f"A te la prima mossa."
        )

    if recent_center_control > avg_center_control:
        voice_outro = (
            f"Ho salvato la partita nel vault, {user_name}. Ho notato che hai coordinato i pezzi con molta più precisione: "
            f"stai migliorando costantemente!"
        )
    else:
        voice_outro = (
            f"Partita registrata, {user_name}. Abbiamo dati utili per analizzare dove affinare la tua struttura."
        )

    return {
        "total_games": total_games,
        "wins": wins,
        "losses": losses,
        "draws": draws,
        "win_rate": round(win_rate, 1),
        "recent_wins": recent_wins,
        "center_control_pct": round(recent_center_control, 1),
        "trend": trend,
        "voice_intro": voice_intro,
        "voice_outro": voice_outro,
    }


# ── S.T.R.A.T.O.S. Lezioni Strategiche & Regole ───────────────────────────────
STRATOS_LESSONS = {
    "arrocco": (
        "L'arrocco è l'unica mossa in cui muovi contemporaneamente il Re e la Torre. "
        "Mette al sicuro il sovrano e attiva la torre al centro. Condizioni: Re e Torre non devono essersi mai mossi, "
        "nessun pezzo deve trovarsi tra loro e il Re non può attraversare né fermarsi su caselle sotto scacco."
    ),
    "en_passant": (
        "La presa al varco (en passant) consente a un pedone di catturare un pedone avversario che ha appena mosso "
        "di due caselle, come se ne avesse fatta una sola. Può essere eseguita esclusivamente al turno immediatamente successivo."
    ),
    "centro": (
        "Il controllo delle quattro caselle centrali (e4, d4, e5, d5) è il pilastro della strategia scacchistica. "
        "Garantisce massima mobilità ai tuoi pezzi e restringe lo spazio di manovra dell'avversario."
    ),
    "sviluppo": (
        "In apertura, ogni tempo è prezioso: sviluppa prima i Cavalli verso il centro, poi gli Alfieri lungo diagonali aperte, "
        "e completa l'arrocco prima di lanciare attacchi con la Donna."
    ),
    "tattica": (
        "I tre temi tattici fondamentali sono: la Forchetta (attacco simultaneo a due pezzi indifesi), l'Inchiodatura "
        "(un pezzo non può muoversi perché esporrebbe il Re o la Donna) e l'Infilata. Cerca sempre i pezzi avversari non protetti."
    ),
    "finali": (
        "Nei finali, quando la maggior parte dei pezzi è stata scambiata, il Re diventa un pezzo d'attacco aggressivo. "
        "Attiva il Re verso il centro, supporta l'avanzata dei tuoi pedoni e impedisci all'avversario di promuovere a Donna."
    ),
}
STRATOS_RULES = STRATOS_LESSONS


def get_stratos_tactical_advice(board: chess.Board, user_name: str = "Romano") -> Tuple[str, str]:
    """Analizza la posizione corrente e fornisce un consiglio strategico sobrio e mirato."""
    if board.is_game_over():
        return ("Partita Terminata", "La partita è conclusa. Puoi avviare una nuova sfida per altre analisi.")

    if board.is_check():
        return (
            "⚠️ Re Sotto Scacco",
            f"Attenzione {user_name}, il tuo Re è sotto scacco! Puoi pararlo catturando il pezzo che ti attacca, "
            "interponendo un tuo difensore, oppure spostando il Re su una casella sicura."
        )

    if len(board.move_stack) < 10:
        b_knights = [sq for sq, p in board.piece_map().items() if p.color == chess.WHITE and p.piece_type == chess.KNIGHT]
        if chess.B1 in b_knights or chess.G1 in b_knights:
            return (
                "🎯 Sviluppo Pezzi Leggeri",
                f"Consiglio tattico, {user_name}: sviluppa prima i cavalli verso il centro (c3 o f3) per presidiare le caselle chiave prima di muovere altri pedoni."
            )

        if board.has_kingside_castling_rights(chess.WHITE) or board.has_queenside_castling_rights(chess.WHITE):
            return (
                "🛡️ Sicurezza del Re",
                f"Il centro si sta aprendo, {user_name}. Considera di effettuare l'arrocco per mettere al riparo il Re e collegare le tue torri."
            )

    captures = [m for m in board.legal_moves if board.is_capture(m)]
    if captures:
        best_capture = None
        max_gain = -1
        for cap in captures:
            attacker = board.piece_at(cap.from_square)
            victim = board.piece_at(cap.to_square)
            if attacker and victim:
                gain = victim.piece_type - attacker.piece_type
                if gain > max_gain:
                    max_gain = gain
                    best_capture = cap

        if best_capture:
            v_name = chess.piece_name(board.piece_at(best_capture.to_square).piece_type)
            return (
                "⚔️ Opportunità Tattica",
                f"Nota la casella {chess.square_name(best_capture.to_square)}, {user_name}: puoi catturare un {v_name} favorevole muovendo da {chess.square_name(best_capture.from_square)}."
            )

    return (
        "📈 Controllo Posizionale",
        f"{user_name}, rinforza il controllo sulle colonne centrali e posiziona i pezzi su caselle stabili e protette."
    )


def load_game_from_pgn(file_path: Path | str) -> Optional[chess.pgn.Game]:
    """Carica un oggetto chess.pgn.Game da un file PGN su disco."""
    p = Path(file_path)
    if not p.exists():
        logger.warning(f"File PGN non trovato: {p}")
        return None
    try:
        with open(p, "r", encoding="utf-8", errors="ignore") as f:
            game = chess.pgn.read_game(f)
            return game
    except Exception as e:
        logger.error(f"Errore lettura file PGN {p}: {e}")
        return None


def get_saved_stratos_games() -> List[Dict[str, Any]]:
    """
    Restituisce l'elenco completo delle partite salvate nello storico analitico
    e nella cartella dei PGN del vault S.T.R.A.T.O.S.
    """
    _ensure_dirs()
    history = load_stratos_history()
    games: List[Dict[str, Any]] = []
    seen_files = set()

    # Partite dallo storico JSON
    for record in reversed(history):
        pgn_name = record.get("pgn_file", "")
        pgn_full = STRATOS_PGN_DIR / pgn_name if pgn_name else None
        game_id = record.get("game_id", "sconosciuto")
        date_str = record.get("date", "")
        res = record.get("result", "conclusa")
        turns = record.get("turns", 0)

        title = f"Partita {game_id} · {date_str} [{res.upper()} - {turns} mosse]"
        games.append({
            "game_id": game_id,
            "title": title,
            "date": date_str,
            "result": res,
            "turns": turns,
            "pgn_path": str(pgn_full) if pgn_full and pgn_full.exists() else None,
        })
        if pgn_name:
            seen_files.add(pgn_name)

    # Scansione di eventuali file PGN aggiuntivi presenti nella cartella
    if STRATOS_PGN_DIR.exists():
        for pgn_file in STRATOS_PGN_DIR.glob("*.pgn"):
            if pgn_file.name not in seen_files:
                games.append({
                    "game_id": pgn_file.stem,
                    "title": f"Archivio PGN: {pgn_file.name}",
                    "date": datetime.fromtimestamp(pgn_file.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                    "result": "archivio",
                    "turns": 0,
                    "pgn_path": str(pgn_file),
                })

    return games


# ── Archivio Posizioni Critiche / Blunder (stratos_blunders.json) ────────────


def load_stratos_blunders(blunders_file: Optional[Path | str] = None) -> List[Dict[str, Any]]:
    """Carica le posizioni critiche (blunder/mistake) archiviate in `stratos_blunders.json`."""
    target = Path(blunders_file) if blunders_file is not None else STRATOS_BLUNDERS_FILE
    if not target.exists():
        return []
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            return [x for x in raw if isinstance(x, dict)]
        if isinstance(raw, dict) and isinstance(raw.get("blunders"), list):
            return [x for x in raw["blunders"] if isinstance(x, dict)]
    except Exception as e:
        logger.error(f"Errore lettura {target}: {e}")
    return []


def save_stratos_blunders(
    positions: List[Dict[str, Any]],
    blunders_file: Optional[Path | str] = None,
) -> int:
    """
    Salva nuove posizioni critiche in `stratos_blunders.json` evitando duplicati
    sulla chiave `(fen, played_move)`. Restituisce il numero di voci effettivamente aggiunte.
    """
    target = Path(blunders_file) if blunders_file is not None else STRATOS_BLUNDERS_FILE
    target.parent.mkdir(parents=True, exist_ok=True)

    existing = load_stratos_blunders(target)
    seen_keys = {
        (str(item.get("fen", "")).strip(), str(item.get("played_move", "")).strip())
        for item in existing
    }

    added = 0
    now_iso = datetime.now().isoformat(timespec="seconds")
    for pos in positions or []:
        if not isinstance(pos, dict):
            continue
        fen = str(pos.get("fen") or pos.get("fen_before") or "").strip()
        played = str(pos.get("played_move") or "").strip()
        best = str(pos.get("best_move") or "").strip()
        if not fen or not played or not best:
            continue

        dedup_key = (fen, played)
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        today_iso = date.today().isoformat()
        entry = {
            "fen": fen,
            "played_move": played,
            "best_move": best,
            "eval_drop": int(pos.get("eval_drop", pos.get("loss", 0))),
            "played_san": str(pos.get("played_san", played)),
            "best_san": str(pos.get("best_san", best)),
            "move_num": int(pos.get("move_num", 0)),
            "tag": str(pos.get("tag", "MISTAKE")),
            "explanation": str(pos.get("explanation") or pos.get("text_detail") or ""),
            "voice_comment": str(pos.get("voice_comment") or ""),
            "source_pgn": str(pos.get("source_pgn") or ""),
            "saved_at": str(pos.get("saved_at") or now_iso),
            "solved_count": int(pos.get("solved_count", 0)),
            # Campi SM-2 Spaced Repetition
            "easiness": float(pos.get("easiness", 2.5)),
            "interval": int(pos.get("interval", 0)),
            "repetitions": int(pos.get("repetitions", 0)),
            "next_review": str(pos.get("next_review") or today_iso),
            "attempts": int(pos.get("attempts", 0)),
            "last_quality": pos.get("last_quality"),
        }
        existing.append(entry)
        added += 1

    if added > 0 or not target.exists():
        save_json_atomic(
            target,
            {"version": 1, "updated": now_iso, "blunders": existing},
            indent=2,
            backup=False,
        )
    return added


def get_due_blunders(
    blunders_file: Optional[Path | str] = None,
    *,
    as_of: Optional[date] = None,
    limit: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """
    Restituisce i blunder scacchistici in scadenza SM-2 (next_review <= oggi),
    ordinati per urgenza: data di scadenza più vecchia, meno ripetizioni, maggior `eval_drop`.
    """
    today_iso = (as_of or date.today()).isoformat()
    items = load_stratos_blunders(blunders_file)
    due: List[Dict[str, Any]] = []
    for it in items:
        nr = str(it.get("next_review") or "").strip()
        if not nr or nr <= today_iso:
            due.append(dict(it))
    due.sort(
        key=lambda x: (
            str(x.get("next_review") or "0000-00-00"),
            int(x.get("repetitions", 0)),
            -int(x.get("eval_drop", 0)),
        )
    )
    return due[:limit] if (limit is not None and limit > 0) else due


def get_random_blunder_puzzle(
    blunders_file: Optional[Path | str] = None,
    *,
    as_of: Optional[date] = None,
) -> Optional[Dict[str, Any]]:
    """
    Seleziona una posizione critica da `stratos_blunders.json` privilegiando in ordine:
    1) blunder SM-2 in scadenza oggi (`get_due_blunders`),
    2) posizioni non ancora risolte (`solved_count == 0`),
    3) scelta casuale sull'archivio completo.
    """
    due = get_due_blunders(blunders_file, as_of=as_of)
    if due:
        # Seleziona tra i top-3 più urgenti per variare leggermente restando in ordine SM-2
        return dict(random.choice(due[:3]))

    items = load_stratos_blunders(blunders_file)
    if not items:
        return None
    unsolved = [it for it in items if int(it.get("solved_count", 0)) == 0]
    pool = unsolved if unsolved else items
    return dict(random.choice(pool))


def record_blunder_review(
    fen: str,
    played_move: str,
    quality: int,
    blunders_file: Optional[Path | str] = None,
    *,
    as_of: Optional[date] = None,
) -> Optional[Dict[str, Any]]:
    """
    Registra l'esito di una ripetizione tattica (quality SM-2 0..5) su un blunder,
    aggiornando `easiness`, `interval`, `repetitions`, `next_review`, `attempts` e `solved_count`.
    """
    from core.spaced_repetition import compute_sm2

    target = Path(blunders_file) if blunders_file is not None else STRATOS_BLUNDERS_FILE
    with _stratos_lock:
        items = load_stratos_blunders(target)
        if not items:
            return None

        updated_item: Optional[Dict[str, Any]] = None
        for it in items:
            if it.get("fen") == fen and it.get("played_move") == played_move:
                new_reps, new_ef, new_interval, next_dt = compute_sm2(
                    repetitions=int(it.get("repetitions", 0)),
                    ease_factor=float(it.get("easiness", 2.5)),
                    interval_days=int(it.get("interval", 0)),
                    quality=int(quality),
                    as_of=as_of,
                )
                it["repetitions"] = new_reps
                it["easiness"] = new_ef
                it["interval"] = new_interval
                it["next_review"] = next_dt.isoformat()
                it["last_quality"] = int(quality)
                it["attempts"] = int(it.get("attempts", 0)) + 1
                if int(quality) >= 3:
                    it["solved_count"] = int(it.get("solved_count", 0)) + 1
                updated_item = dict(it)
                break

        if updated_item is not None:
            save_json_atomic(
                target,
                {
                    "version": 1,
                    "updated": datetime.now().isoformat(timespec="seconds"),
                    "blunders": items,
                },
                indent=2,
                backup=False,
            )
        return updated_item


def mark_blunder_puzzle_solved(
    fen: str,
    played_move: str,
    blunders_file: Optional[Path | str] = None,
    *,
    quality: int = 5,
    as_of: Optional[date] = None,
) -> bool:
    """Segna il puzzle come risolto aggiornando anche la schedulazione SM-2 (`quality=5` di default)."""
    return record_blunder_review(
        fen=fen,
        played_move=played_move,
        quality=quality,
        blunders_file=blunders_file,
        as_of=as_of,
    ) is not None


def get_blunder_sm2_stats(
    blunders_file: Optional[Path | str] = None,
    *,
    as_of: Optional[date] = None,
) -> Dict[str, Any]:
    """Restituisce statistiche aggregate di allenamento tattico SM-2 sui blunder archiviati."""
    items = load_stratos_blunders(blunders_file)
    due = get_due_blunders(blunders_file, as_of=as_of)
    total = len(items)
    attempts = sum(int(it.get("attempts", 0)) for it in items)
    solved = sum(int(it.get("solved_count", 0)) for it in items)
    mastered = sum(1 for it in items if int(it.get("repetitions", 0)) >= 3 and int(it.get("interval", 0)) >= 6)
    acc = round((solved / attempts) * 100.0, 1) if attempts > 0 else (100.0 if solved > 0 else 0.0)
    return {
        "total": total,
        "due_today": len(due),
        "mastered": mastered,
        "attempts": attempts,
        "solved": solved,
        "accuracy_pct": min(100.0, acc),
    }


def get_latest_pgn_path(pgn_dir: Optional[Path | str] = None) -> Optional[Path]:
    """Restituisce il percorso del file `.pgn` più recente salvato in `stratos_games/`."""
    directory = Path(pgn_dir) if pgn_dir is not None else STRATOS_PGN_DIR
    if not directory.exists():
        return None
    pgns = sorted(directory.glob("*.pgn"), key=lambda p: p.stat().st_mtime, reverse=True)
    return pgns[0] if pgns else None



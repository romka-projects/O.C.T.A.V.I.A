"""
core/spaced_repetition.py — Motore di Spaced Repetition SM-2 (stile Anki) per O.C.T.A.V.I.A.

Gestisce lo stato di apprendimento (`ease_factor`, `interval_days`, `repetitions`,
`next_review_date`) per ogni argomento/flashcard salvato in `memory/study_cache/`
e persiste i progressi in `memory/vault/universita/srs_state.json`.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import threading
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Optional

from core.logger import get_logger
from memory.config_manager import save_json_atomic

logger = get_logger("core")

DEFAULT_EASE_FACTOR = 2.5
MIN_EASE_FACTOR = 1.3


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def _slugify(text: str, max_len: int = 40) -> str:
    clean = re.sub(r"[^a-zA-Z0-9]+", "_", (text or "").strip().lower()).strip("_")
    return (clean or "topic")[:max_len]


def compute_sm2(
    *,
    repetitions: int,
    ease_factor: float,
    interval_days: int,
    quality: int,
    as_of: Optional[date] = None,
) -> tuple[int, float, int, date]:
    """
    Applica l'algoritmo SuperMemo-2 (SM-2) per una risposta valutata `quality` (0..5).

    Restituisce:
        `(new_repetitions, new_ease_factor, new_interval_days, next_review_date)`
    """
    if not isinstance(quality, int) or isinstance(quality, bool) or not (0 <= quality <= 5):
        raise ValueError(f"La qualità SM-2 deve essere un intero tra 0 e 5 (ricevuto: {quality!r})")

    today = as_of or date.today()
    ef = float(ease_factor) if ease_factor else DEFAULT_EASE_FACTOR
    reps = max(0, int(repetitions))
    prev_interval = max(0, int(interval_days))

    # Formula standard SM-2 per l'aggiornamento dell'Ease Factor (EF >= 1.3)
    delta = 0.1 - (5 - quality) * (0.08 + (5 - quality) * 0.02)
    new_ef = max(MIN_EASE_FACTOR, round(ef + delta, 4))

    if quality < 3:
        # Risposta insufficiente: reset delle ripetizioni consecutive e ripasso ravvicinato (1 giorno)
        new_reps = 0
        new_interval = 1
    else:
        if reps == 0:
            new_interval = 1
        elif reps == 1:
            new_interval = 6
        else:
            new_interval = max(1, round(prev_interval * new_ef))
        new_reps = reps + 1

    next_date = today + timedelta(days=new_interval)
    return new_reps, new_ef, new_interval, next_date


@dataclass
class ReviewItem:
    """Singolo argomento o flashcard tracciato dal sistema SM-2."""

    topic_id: str
    title: str
    question: str
    answer: str
    subject: str = "Universita"
    source_file: str = ""
    repetitions: int = 0
    ease_factor: float = DEFAULT_EASE_FACTOR
    interval_days: int = 0
    next_review_date: str = ""
    last_review_date: Optional[str] = None
    last_quality: Optional[int] = None

    def __post_init__(self) -> None:
        if not self.next_review_date:
            self.next_review_date = date.today().isoformat()

    def is_due(self, as_of: Optional[date] = None) -> bool:
        today = (as_of or date.today()).isoformat()
        return self.next_review_date <= today

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ReviewItem:
        return cls(
            topic_id=str(data.get("topic_id", "")),
            title=str(data.get("title", "")),
            question=str(data.get("question", "")),
            answer=str(data.get("answer", "")),
            subject=str(data.get("subject", "Universita") or "Universita"),
            source_file=str(data.get("source_file", "")),
            repetitions=int(data.get("repetitions", 0)),
            ease_factor=float(data.get("ease_factor", DEFAULT_EASE_FACTOR)),
            interval_days=int(data.get("interval_days", 0)),
            next_review_date=str(data.get("next_review_date") or date.today().isoformat()),
            last_review_date=data.get("last_review_date"),
            last_quality=data.get("last_quality"),
        )


class SpacedRepetitionEngine:
    """
    Motore persistente e thread-safe di ripetizione spaziata SM-2.
    Sincronizza automaticamente le flashcard/domande presenti in `memory/study_cache/`.
    """

    def __init__(
        self,
        state_path: Path | str | None = None,
        study_cache_dir: Path | str | None = None,
    ) -> None:
        base = get_base_dir()
        self.state_path = (
            Path(state_path)
            if state_path is not None
            else (base / "memory" / "vault" / "universita" / "srs_state.json")
        )
        self.study_cache_dir = (
            Path(study_cache_dir)
            if study_cache_dir is not None
            else (base / "memory" / "study_cache")
        )
        self._lock = threading.RLock()
        self._items: dict[str, ReviewItem] = {}
        self._loaded = False

    def _load_locked(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        if not self.state_path.exists():
            return
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
            items_raw = raw.get("items", {}) if isinstance(raw, dict) else {}
            if isinstance(items_raw, dict):
                for tid, payload in items_raw.items():
                    if isinstance(payload, dict):
                        payload.setdefault("topic_id", tid)
                        self._items[tid] = ReviewItem.from_dict(payload)
        except Exception as e:
            logger.warning("SpacedRepetitionEngine: errore lettura %s (%s)", self.state_path, e)

    def _save_locked(self) -> None:
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "version": 1,
                "updated": date.today().isoformat(),
                "items": {tid: item.to_dict() for tid, item in self._items.items()},
            }
            save_json_atomic(self.state_path, payload, indent=2, backup=False)
        except Exception as e:
            logger.error("SpacedRepetitionEngine: errore salvataggio %s: %s", self.state_path, e)

    def upsert_topic(
        self,
        topic_id: str,
        *,
        title: str,
        question: str,
        answer: str,
        subject: str = "Universita",
        source_file: str = "",
        as_of: Optional[date] = None,
    ) -> ReviewItem:
        """Inserisce un nuovo argomento o aggiorna testo/metadati preservando la cronologia SM-2."""
        with self._lock:
            self._load_locked()
            existing = self._items.get(topic_id)
            if existing is not None:
                existing.title = title or existing.title
                existing.question = question or existing.question
                existing.answer = answer or existing.answer
                existing.subject = subject or existing.subject
                existing.source_file = source_file or existing.source_file
                item = existing
            else:
                item = ReviewItem(
                    topic_id=topic_id,
                    title=title,
                    question=question,
                    answer=answer,
                    subject=subject or "Universita",
                    source_file=source_file,
                    next_review_date=(as_of or date.today()).isoformat(),
                )
                self._items[topic_id] = item
            self._save_locked()
            return item

    def sync_from_study_cache(self, *, as_of: Optional[date] = None) -> int:
        """
        Scansiona `memory/study_cache/*.json` e registra nello stato SM-2 tutte le
        flashcard e domande d'esame non ancora tracciate. Restituisce il numero di nuovi elementi aggiunti.
        """
        with self._lock:
            self._load_locked()
            if not self.study_cache_dir.exists() or not self.study_cache_dir.is_dir():
                return 0

            added = 0
            today_iso = (as_of or date.today()).isoformat()

            for pkg_file in sorted(self.study_cache_dir.glob("*.json")):
                try:
                    data = json.loads(pkg_file.read_text(encoding="utf-8"))
                except Exception as e:
                    logger.warning("SpacedRepetitionEngine: pacchetto illeggibile %s: %s", pkg_file.name, e)
                    continue
                if not isinstance(data, dict):
                    continue

                pkg_title = str(data.get("title") or pkg_file.stem).strip()
                subject = str(data.get("subject") or "Universita").strip()
                prefix = _slugify(pkg_title, max_len=28)

                # 1. Flashcards (front / back)
                for idx, fc in enumerate(data.get("flashcards") or [], start=1):
                    if not isinstance(fc, dict):
                        continue
                    q = str(fc.get("front") or "").strip()
                    a = str(fc.get("back") or "").strip()
                    if not q or not a:
                        continue
                    digest = hashlib.sha1(f"{pkg_title}::fc::{q}".encode("utf-8")).hexdigest()[:8]
                    tid = f"{prefix}__fc_{idx}_{digest}"
                    if tid not in self._items:
                        self._items[tid] = ReviewItem(
                            topic_id=tid,
                            title=pkg_title,
                            question=q,
                            answer=a,
                            subject=subject,
                            source_file=str(pkg_file.name),
                            next_review_date=today_iso,
                        )
                        added += 1

                # 2. Exam questions (aperte / chiuse)
                for idx, eq in enumerate(data.get("exam_questions") or [], start=1):
                    if not isinstance(eq, dict):
                        continue
                    q = str(eq.get("question") or "").strip()
                    a = str(eq.get("answer") or "").strip()
                    if not q or not a:
                        continue
                    digest = hashlib.sha1(f"{pkg_title}::eq::{q}".encode("utf-8")).hexdigest()[:8]
                    tid = f"{prefix}__eq_{idx}_{digest}"
                    if tid not in self._items:
                        self._items[tid] = ReviewItem(
                            topic_id=tid,
                            title=pkg_title,
                            question=q,
                            answer=a,
                            subject=subject,
                            source_file=str(pkg_file.name),
                            next_review_date=today_iso,
                        )
                        added += 1

            if added > 0:
                self._save_locked()
            return added

    def get_topic(self, topic_id: str) -> Optional[ReviewItem]:
        with self._lock:
            self._load_locked()
            return self._items.get(topic_id)

    def get_all_topics(self, *, sync_cache: bool = True) -> list[ReviewItem]:
        with self._lock:
            self._load_locked()
            if sync_cache:
                self.sync_from_study_cache()
            return list(self._items.values())

    def get_due_topics(
        self,
        *,
        as_of: Optional[date] = None,
        subject: Optional[str] = None,
        limit: Optional[int] = None,
        sync_cache: bool = True,
    ) -> list[ReviewItem]:
        """
        Restituisce tutti gli argomenti in scadenza alla data `as_of` (oggi di default),
        ordinati per priorità: più scaduti prima, poi ease_factor più basso (più difficili).
        """
        with self._lock:
            self._load_locked()
            if sync_cache:
                self.sync_from_study_cache(as_of=as_of)

            subj_filter = (subject or "").strip().lower()
            due: list[ReviewItem] = []
            for item in self._items.values():
                if not item.is_due(as_of=as_of):
                    continue
                if subj_filter:
                    hay = f"{item.subject} {item.title} {item.question}".lower()
                    if subj_filter not in hay:
                        continue
                due.append(item)

            due.sort(key=lambda x: (x.next_review_date, x.ease_factor, x.topic_id))
            if limit is not None and limit > 0:
                return due[:limit]
            return due

    def record_review(
        self,
        topic_id: str,
        quality: int,
        *,
        as_of: Optional[date] = None,
    ) -> ReviewItem:
        """
        Registra l'esito del ripasso (`quality` da 0 a 5) per `topic_id`, aggiorna
        `ease_factor`, `interval_days`, `repetitions` e `next_review_date` secondo SM-2
        e salva lo stato su disco.
        """
        with self._lock:
            self._load_locked()
            item = self._items.get(topic_id)
            if item is None:
                raise KeyError(f"Argomento SRS non trovato: '{topic_id}'")

            today = as_of or date.today()
            new_reps, new_ef, new_interval, next_date = compute_sm2(
                repetitions=item.repetitions,
                ease_factor=item.ease_factor,
                interval_days=item.interval_days,
                quality=quality,
                as_of=today,
            )

            item.repetitions = new_reps
            item.ease_factor = new_ef
            item.interval_days = new_interval
            item.next_review_date = next_date.isoformat()
            item.last_review_date = today.isoformat()
            item.last_quality = int(quality)

            self._save_locked()
            return item

    def get_stats(self, *, as_of: Optional[date] = None, sync_cache: bool = True) -> dict[str, Any]:
        with self._lock:
            self._load_locked()
            if sync_cache:
                self.sync_from_study_cache(as_of=as_of)
            total = len(self._items)
            due = [i for i in self._items.values() if i.is_due(as_of=as_of)]
            mastered = [i for i in self._items.values() if i.repetitions >= 3 and i.interval_days >= 10]
            next_upcoming = min(
                (i.next_review_date for i in self._items.values() if not i.is_due(as_of=as_of)),
                default=None,
            )
            return {
                "total_topics": total,
                "due_today": len(due),
                "mastered": len(mastered),
                "next_upcoming_date": next_upcoming,
            }


# ── API funzionale globale (singleton) ──────────────────────────────────────

_singleton_lock = threading.Lock()
_singleton_engine: Optional[SpacedRepetitionEngine] = None


def get_srs_engine() -> SpacedRepetitionEngine:
    global _singleton_engine
    with _singleton_lock:
        if _singleton_engine is None:
            _singleton_engine = SpacedRepetitionEngine()
        return _singleton_engine


def reset_srs_engine() -> None:
    global _singleton_engine
    with _singleton_lock:
        _singleton_engine = None


def get_due_topics(
    *,
    as_of: Optional[date] = None,
    subject: Optional[str] = None,
    limit: Optional[int] = None,
    sync_cache: bool = True,
) -> list[ReviewItem]:
    """Restituisce gli argomenti/flashcard in scadenza oggi (o alla data `as_of`)."""
    return get_srs_engine().get_due_topics(
        as_of=as_of,
        subject=subject,
        limit=limit,
        sync_cache=sync_cache,
    )


def record_review(
    topic_id: str,
    quality: int,
    *,
    as_of: Optional[date] = None,
) -> ReviewItem:
    """Registra la valutazione (0..5) per `topic_id` aggiornando gli intervalli SM-2."""
    return get_srs_engine().record_review(topic_id, quality, as_of=as_of)


def sync_study_cache_to_srs() -> int:
    """Sincronizza i pacchetti in `memory/study_cache/` con lo stato SM-2."""
    return get_srs_engine().sync_from_study_cache()

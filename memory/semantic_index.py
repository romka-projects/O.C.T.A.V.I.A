"""
memory/semantic_index.py — Motore di ricerca semantica locale (RAG leggero) per O.C.T.A.V.I.A.

Indicizza incrementalmente i file `.md` e `.json` in `memory/vault/` e `memory/long_term.json`,
suddividendoli in chunk semantici con metadati (`file_path`, `category`, `last_modified`).

Ricerca ibrida:
- Quando un backend di embedding è disponibile (`embed_fn` custom, `sentence-transformers`
  oppure Gemini Embeddings API online), combina similarità coseno vettoriale e BM25.
- Fallback automatico istantaneo 100% locale e offline in puro Python basato su Okapi BM25
  + similarità TF-IDF su n-grammi di caratteri (zero dipendenze esterne obbligatorie).
- Cache persistente su disco in `memory/.vector_cache/index_cache.json` con aggiornamento
  incrementale basato su `(mtime, sha256)` per ri-indicizzare solo i file modificati.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sys
import threading
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from core.logger import get_logger
from memory.config_manager import get_gemini_key, save_json_atomic

logger = get_logger("core")

CACHE_VERSION = 1
DEFAULT_MAX_CHUNK_CHARS = 550
DEFAULT_TOP_K = 5

_TOKEN_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)
_MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")

_STOPWORDS: frozenset[str] = frozenset(
    {
        # Italiano
        "il", "lo", "la", "i", "gli", "le", "un", "uno", "una", "di", "del", "dello",
        "della", "dei", "degli", "delle", "a", "al", "allo", "alla", "ai", "agli",
        "alle", "da", "dal", "dallo", "dalla", "dai", "dagli", "dalle", "in", "nel",
        "nello", "nella", "nei", "negli", "nelle", "con", "su", "sul", "sullo", "sulla",
        "sui", "sugli", "sulle", "per", "tra", "fra", "che", "chi", "cui", "non", "ma",
        "o", "ed", "e", "se", "si", "no", "ci", "vi", "mi", "ti", "ne", "come",
        "cosa", "quando", "dove", "perche", "quale", "quali", "quanto", "quanti", "sono",
        "sei", "siamo", "siete", "ho", "hai", "ha", "abbiamo", "avete", "hanno",
        "mio", "mia", "miei", "mie", "tuo", "tua", "suo", "sua", "questo", "questa",
        "quello", "quella", "anche", "solo", "tutto", "tutti", "molto", "piu", "meno",
        # Inglese
        "the", "a", "an", "of", "to", "in", "on", "at", "by", "for", "with", "about",
        "as", "into", "from", "and", "or", "but", "not", "is", "are", "was", "were",
        "be", "been", "being", "have", "has", "had", "do", "does", "did", "this", "that",
        "my", "your", "his", "her", "its", "our", "their", "what", "which", "who",
    }
)

# Espansione sinonimi leggera bilingue (IT <-> EN) per migliorare il recall semantico offline
_QUERY_SYNONYMS: dict[str, tuple[str, ...]] = {
    "amico": ("friend", "best", "relazioni", "relationships"),
    "amici": ("friend", "amico", "relazioni", "relationships"),
    "amica": ("friend", "relazioni", "relationships"),
    "sorella": ("sister", "famiglia", "relationships"),
    "mamma": ("mother", "madre", "famiglia", "relationships"),
    "madre": ("mother", "mamma", "famiglia", "relationships"),
    "padre": ("father", "papa", "famiglia", "relationships"),
    "musica": ("music", "song", "band", "canzone", "preferenze"),
    "canzone": ("song", "music", "musica", "band"),
    "canzoni": ("song", "music", "musica", "band"),
    "gruppo": ("band", "music", "musica"),
    "band": ("gruppo", "music", "musica", "song"),
    "lavoro": ("job", "work", "professione"),
    "progetto": ("project", "projects", "progetti", "app"),
    "progetti": ("project", "projects", "progetto", "app"),
    "studio": ("study", "universita", "esami", "biologia"),
    "universita": ("university", "studio", "esami", "cfu"),
    "esame": ("esami", "universita", "studio", "cfu"),
    "esami": ("esame", "universita", "studio", "cfu"),
    "cibo": ("food", "mangiare", "preferenze"),
    "mangiare": ("food", "cibo", "preferenze"),
    "compleanno": ("birthday", "nascita", "identity"),
    "citta": ("city", "napoli", "roma", "identity"),
    "scacchi": ("chess", "stratos", "partita"),
    "chess": ("scacchi", "stratos"),
}


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def tokenize(text: str, *, expand_synonyms: bool = False) -> list[str]:
    """Normalizza, rimuove accenti e tokenizza un testo filtrando stopwords corte."""
    if not text:
        return []
    folded = _strip_accents(text.lower())
    raw = _TOKEN_RE.findall(folded)
    tokens = [t for t in raw if len(t) >= 2 and t not in _STOPWORDS]
    if not tokens:
        tokens = [t for t in raw if len(t) >= 2]
    if expand_synonyms and tokens:
        extras: list[str] = []
        for tok in tokens:
            if tok in _QUERY_SYNONYMS:
                extras.extend(_QUERY_SYNONYMS[tok])
        tokens.extend(extras)
    return tokens


def _char_ngrams(text: str, n: int = 3) -> Counter[str]:
    """Estrae n-grammi di caratteri per fallback fuzzy/morfologico offline."""
    folded = " ".join(_TOKEN_RE.findall(_strip_accents((text or "").lower())))
    if len(folded) < n:
        return Counter([folded]) if folded else Counter()
    return Counter(folded[i : i + n] for i in range(len(folded) - n + 1))


def _cosine_dense(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return dot / (math.sqrt(na) * math.sqrt(nb))


def _cosine_sparse(a: Counter[str], b: Counter[str]) -> float:
    if not a or not b:
        return 0.0
    if len(a) > len(b):
        a, b = b, a
    dot = sum(val * b.get(k, 0) for k, val in a.items())
    if dot <= 0:
        return 0.0
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return dot / (na * nb)


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(65536), b""):
            h.update(block)
    return h.hexdigest()


@dataclass
class SemanticChunk:
    """Singolo frammento semantico indicizzato con metadati e opzionale embedding."""

    chunk_id: str
    text: str
    file_path: str
    category: str
    last_modified: float
    heading: str = ""
    tokens: list[str] = field(default_factory=list)
    embedding: Optional[list[float]] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "text": self.text,
            "file_path": self.file_path,
            "category": self.category,
            "last_modified": self.last_modified,
            "heading": self.heading,
            "tokens": self.tokens,
            "embedding": self.embedding,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SemanticChunk:
        text = str(data.get("text", ""))
        tokens = data.get("tokens")
        if not isinstance(tokens, list):
            tokens = tokenize(text)
        emb = data.get("embedding")
        if emb is not None and not isinstance(emb, list):
            emb = None
        return cls(
            chunk_id=str(data.get("chunk_id", "")),
            text=text,
            file_path=str(data.get("file_path", "")),
            category=str(data.get("category", "generale")),
            last_modified=float(data.get("last_modified", 0.0)),
            heading=str(data.get("heading", "")),
            tokens=[str(t) for t in tokens],
            embedding=[float(x) for x in emb] if emb else None,
        )


@dataclass
class SearchResult:
    """Risultato singolo della ricerca ibrida."""

    chunk: SemanticChunk
    score: float
    lexical_score: float = 0.0
    vector_score: float = 0.0


# ── Chunking semantico per Markdown e JSON ──────────────────────────────────


def _split_long_block(header: str, body_lines: list[str], max_chars: int) -> list[str]:
    """Suddivide blocchi lunghi su confini di riga/paragrafo preservando il contesto dell'intestazione."""
    prefix = f"{header}\n" if header else ""
    chunks: list[str] = []
    buf: list[str] = []
    cur_len = len(prefix)

    for line in body_lines:
        clean = line.rstrip()
        if not clean and not buf:
            continue
        add_len = len(clean) + 1
        if buf and cur_len + add_len > max_chars:
            text = (prefix + "\n".join(buf)).strip()
            if text:
                chunks.append(text)
            buf = [clean] if clean else []
            cur_len = len(prefix) + (len(clean) + 1 if clean else 0)
        else:
            buf.append(clean)
            cur_len += add_len

    if buf:
        text = (prefix + "\n".join(buf)).strip()
        if text:
            chunks.append(text)
    elif header and not chunks:
        chunks.append(header.strip())

    return chunks


def chunk_markdown(
    content: str,
    *,
    file_path: str,
    category: str,
    last_modified: float,
    max_chars: int = DEFAULT_MAX_CHUNK_CHARS,
) -> list[SemanticChunk]:
    """Suddivide un file Markdown per intestazioni e blocchi logici coerenti."""
    sections: list[tuple[str, list[str]]] = []
    current_heading = ""
    current_lines: list[str] = []

    for raw_line in (content or "").splitlines():
        m = _MD_HEADING_RE.match(raw_line)
        if m:
            if current_lines or current_heading:
                sections.append((current_heading, current_lines))
            current_heading = m.group(2).strip()
            current_lines = []
        else:
            current_lines.append(raw_line)

    if current_lines or current_heading:
        sections.append((current_heading, current_lines))

    results: list[SemanticChunk] = []
    idx = 0
    for heading, body_lines in sections:
        non_empty = [l for l in body_lines if l.strip()]
        if not non_empty and not heading:
            continue
        # Salta linee puramente di metadati di importazione se sono l'unico contenuto
        if not non_empty:
            continue
        header_label = f"[{category}] {heading}" if heading else f"[{category}]"
        pieces = _split_long_block(header_label, body_lines, max_chars)
        for piece in pieces:
            cid = hashlib.sha1(f"{file_path}::{idx}".encode("utf-8")).hexdigest()[:16]
            results.append(
                SemanticChunk(
                    chunk_id=cid,
                    text=piece,
                    file_path=file_path,
                    category=category,
                    last_modified=last_modified,
                    heading=heading,
                    tokens=tokenize(piece),
                )
            )
            idx += 1

    return results


def _extract_json_value(entry: Any) -> str:
    if isinstance(entry, dict) and "value" in entry:
        val = str(entry.get("value", "") or "").strip()
        upd = str(entry.get("updated", "") or "").strip()
        return f"{val} (aggiornato: {upd})" if (val and upd) else val
    if isinstance(entry, (str, int, float, bool)):
        return str(entry).strip()
    if isinstance(entry, dict):
        return json.dumps(entry, ensure_ascii=False)
    if isinstance(entry, list):
        return ", ".join(str(x) for x in entry if x is not None)
    return ""


def chunk_json(
    content: str,
    *,
    file_path: str,
    default_category: str,
    last_modified: float,
    max_chars: int = DEFAULT_MAX_CHUNK_CHARS,
) -> list[SemanticChunk]:
    """Suddivide un file JSON (es. `long_term.json` o note JSON del vault) in chunk semantici."""
    try:
        data = json.loads(content)
    except Exception as e:
        logger.warning("Impossibile effettuare il parsing JSON di %s: %s", file_path, e)
        return []

    results: list[SemanticChunk] = []
    idx = 0

    def _add(text: str, cat: str, heading: str) -> None:
        nonlocal idx
        clean = text.strip()
        if not clean:
            return
        for piece in _split_long_block("", clean.splitlines(), max_chars):
            cid = hashlib.sha1(f"{file_path}::{idx}".encode("utf-8")).hexdigest()[:16]
            results.append(
                SemanticChunk(
                    chunk_id=cid,
                    text=piece,
                    file_path=file_path,
                    category=cat,
                    last_modified=last_modified,
                    heading=heading,
                    tokens=tokenize(piece),
                )
            )
            idx += 1

    if isinstance(data, dict):
        for top_key, val in data.items():
            cat = str(top_key) if default_category == "long_term" else default_category
            if isinstance(val, dict) and "value" not in val:
                # Ogni voce chiave-valore di long_term.json diventa un chunk atomico ad alta precisione
                for sub_key, sub_val in val.items():
                    pretty_key = str(sub_key).replace("_", " ").strip()
                    rendered = _extract_json_value(sub_val)
                    if rendered:
                        _add(f"[{cat}] {pretty_key}: {rendered}", cat, f"{cat}/{sub_key}")
            elif isinstance(val, list):
                for item_i, item in enumerate(val):
                    if isinstance(item, dict):
                        summary = str(item.get("summary", "") or "").strip()
                        dt = str(item.get("date", "") or "").strip()
                        if summary:
                            line = f"[{cat}] ({dt}) {summary}" if dt else f"[{cat}] {summary}"
                            _add(line, cat, f"{cat}[{item_i}]")
                        else:
                            _add(f"[{cat}] {json.dumps(item, ensure_ascii=False)}", cat, f"{cat}[{item_i}]")
                    else:
                        rendered = _extract_json_value(item)
                        if rendered:
                            _add(f"[{cat}] {rendered}", cat, f"{cat}[{item_i}]")
            else:
                rendered = _extract_json_value(val)
                if rendered:
                    pretty_top = str(top_key).replace("_", " ").strip()
                    _add(f"[{cat}] {pretty_top}: {rendered}", cat, str(top_key))
    elif isinstance(data, list):
        for item_i, item in enumerate(data):
            rendered = _extract_json_value(item)
            if rendered:
                _add(f"[{default_category}] {rendered}", default_category, f"item[{item_i}]")

    return results


# ── Backend Embedding opzionale con fallback istantaneo offline ─────────────


EmbedFn = Callable[[list[str]], list[list[float]]]


class _EmbeddingProvider:
    """
    Fornisce embedding densi opzionali (funzione iniettata, `sentence-transformers` locale
    o Gemini Embeddings API) degradando istantaneamente a None (solo BM25/TF-IDF locale)
    se offline o se la libreria non è disponibile.
    """

    def __init__(
        self,
        backend: str = "auto",
        embed_fn: Optional[EmbedFn] = None,
        enable_remote: bool = False,
    ) -> None:
        self._requested_backend = (backend or "auto").lower().strip()
        self._custom_fn = embed_fn
        self._enable_remote = enable_remote
        self._local_model: Any = None
        self._local_checked = False
        self._active_name = "custom" if embed_fn is not None else "lexical_only"

    @property
    def backend_name(self) -> str:
        return self._active_name

    def _try_load_local_st(self) -> Any:
        if self._local_checked:
            return self._local_model
        self._local_checked = True
        if self._requested_backend not in ("auto", "local"):
            return None
        try:
            import sentence_transformers  # type: ignore

            model_name = os.environ.get(
                "OCTAVIA_EMBED_MODEL",
                "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
            )
            # Carica solo se già in cache locale (local_files_only=True) per non bloccare mai l'avvio
            self._local_model = sentence_transformers.SentenceTransformer(
                model_name, local_files_only=True
            )
            self._active_name = f"st:{model_name}"
            logger.info("SemanticIndex: caricato modello embedding locale '%s'.", model_name)
        except Exception:
            self._local_model = None
        return self._local_model

    def _embed_gemini(self, texts: list[str]) -> Optional[list[list[float]]]:
        api_key = get_gemini_key()
        if not api_key:
            return None
        try:
            from google import genai

            client = genai.Client(api_key=api_key)
            resp = client.models.embed_content(
                model="text-embedding-004",
                contents=texts,
            )
            embeddings = getattr(resp, "embeddings", None)
            if embeddings and len(embeddings) == len(texts):
                vecs = [list(e.values) for e in embeddings if getattr(e, "values", None)]
                if len(vecs) == len(texts):
                    self._active_name = "gemini:text-embedding-004"
                    return vecs
        except Exception as e:
            logger.debug("SemanticIndex: Gemini embedding non disponibile (%s), fallback BM25 locale.", e)
        return None

    def embed_texts(self, texts: list[str]) -> Optional[list[list[float]]]:
        if not texts:
            return []
        if self._requested_backend == "none":
            self._active_name = "lexical_only"
            return None

        if self._custom_fn is not None:
            try:
                vecs = self._custom_fn(texts)
                if vecs and len(vecs) == len(texts):
                    self._active_name = "custom"
                    return vecs
            except Exception as e:
                logger.warning("SemanticIndex: errore embed_fn custom (%s), fallback BM25.", e)
                return None

        # 1. Prova sentence-transformers solo se già in cache locale
        model = self._try_load_local_st()
        if model is not None:
            try:
                encoded = model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
                return [list(map(float, row)) for row in encoded]
            except Exception as e:
                logger.debug("SemanticIndex: errore encode locale (%s), fallback BM25.", e)

        # 2. Prova Gemini Embeddings solo se esplicitamente abilitato o richiesto
        if self._requested_backend == "gemini" or (
            self._requested_backend == "auto" and self._enable_remote
        ):
            vecs = self._embed_gemini(texts)
            if vecs is not None:
                return vecs

        self._active_name = "lexical_only"
        return None


# ── Classe principale SemanticIndex ─────────────────────────────────────────


class SemanticIndex:
    """
    Motore di indicizzazione incrementale e ricerca ibrida locale (RAG leggero)
    per `memory/vault/` e `memory/long_term.json`.
    """

    def __init__(
        self,
        vault_dir: Path | str | None = None,
        long_term_path: Path | str | None = None,
        cache_dir: Path | str | None = None,
        *,
        embedding_backend: str = "auto",
        embed_fn: Optional[EmbedFn] = None,
        enable_remote_embeddings: bool = False,
        max_chunk_chars: int = DEFAULT_MAX_CHUNK_CHARS,
    ) -> None:
        base = get_base_dir()
        self.vault_dir = Path(vault_dir) if vault_dir is not None else (base / "memory" / "vault")
        self.long_term_path = (
            Path(long_term_path) if long_term_path is not None else (base / "memory" / "long_term.json")
        )
        self.cache_dir = (
            Path(cache_dir) if cache_dir is not None else (base / "memory" / ".vector_cache")
        )
        self.cache_file = self.cache_dir / "index_cache.json"
        self.max_chunk_chars = max_chunk_chars

        self._embedder = _EmbeddingProvider(
            backend=embedding_backend,
            embed_fn=embed_fn,
            enable_remote=enable_remote_embeddings,
        )
        self._lock = threading.RLock()

        # Stato in memoria: manifest per file e lista piatta di chunk
        self._manifest: dict[str, dict[str, Any]] = {}
        self._chunks_by_file: dict[str, list[SemanticChunk]] = {}
        self._all_chunks: list[SemanticChunk] = []

        # Statistiche BM25 e n-grammi precalcolate (zero ricalcoli per documento su ogni query)
        self._df: Counter[str] = Counter()
        self._tf_by_id: dict[str, Counter[str]] = {}
        self._ngrams_by_id: dict[str, dict[str, float]] = {}
        self._avgdl: float = 1.0
        self._cache_loaded: bool = False
        self._dirty: bool = True
        self._last_sync_ts: float = 0.0
        self._sync_cooldown_s: float = 15.0

        # Statistiche dell'ultima sync (utili per telemetria e test incrementali)
        self.last_sync_stats: dict[str, int] = {
            "indexed_files": 0,
            "skipped_files": 0,
            "removed_files": 0,
            "total_chunks": 0,
        }

    def mark_dirty(self) -> None:
        """Segnala che un file sorgente è stato aggiornato e va verificato alla prossima query."""
        with self._lock:
            self._dirty = True

    def _discover_source_files(self) -> list[tuple[Path, str, str]]:
        """
        Restituisce lista di tuple `(absolute_path, logical_rel_path, category)`
        per tutti i `.md` e `.json` in `vault_dir` e per `long_term_path`.
        """
        sources: list[tuple[Path, str, str]] = []

        if self.long_term_path.exists() and self.long_term_path.is_file():
            sources.append((self.long_term_path, "memory/long_term.json", "long_term"))

        if self.vault_dir.exists() and self.vault_dir.is_dir():
            for path in sorted(self.vault_dir.rglob("*")):
                if not path.is_file():
                    continue
                if path.suffix.lower() not in (".md", ".json"):
                    continue
                # Esclude file di storico/stato molto rumorosi dal RAG generico
                if path.name.lower() in ("chess_history.json", "stratos_blunders.json", "system_state.json"):
                    continue
                # Salta eventuali file temporanei/cache
                if any(part.startswith(".") for part in path.relative_to(self.vault_dir).parts):
                    continue
                rel = path.relative_to(self.vault_dir)
                category = rel.parts[0] if len(rel.parts) > 1 else "generale"
                logical = f"memory/vault/{rel.as_posix()}"
                sources.append((path, logical, category))

        return sources

    def _load_cache_locked(self) -> None:
        if self._cache_loaded:
            return
        self._cache_loaded = True
        if not self.cache_file.exists():
            return
        try:
            payload = json.loads(self.cache_file.read_text(encoding="utf-8"))
            if not isinstance(payload, dict) or payload.get("version") != CACHE_VERSION:
                return
            manifest = payload.get("manifest", {})
            chunks_raw = payload.get("chunks_by_file", {})
            if isinstance(manifest, dict) and isinstance(chunks_raw, dict):
                self._manifest = manifest
                self._chunks_by_file = {
                    fp: [SemanticChunk.from_dict(c) for c in clist if isinstance(c, dict)]
                    for fp, clist in chunks_raw.items()
                    if isinstance(clist, list)
                }
                self._rebuild_bm25_stats_locked()
        except Exception as e:
            logger.warning("SemanticIndex: cache corrotta o illeggibile (%s), ricostruzione.", e)
            self._manifest = {}
            self._chunks_by_file = {}

    def _save_cache_locked(self) -> None:
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            payload = {
                "version": CACHE_VERSION,
                "backend": self._embedder.backend_name,
                "manifest": self._manifest,
                "chunks_by_file": {
                    fp: [c.to_dict() for c in clist]
                    for fp, clist in self._chunks_by_file.items()
                },
            }
            save_json_atomic(self.cache_file, payload, indent=None, backup=False)
        except Exception as e:
            logger.warning("SemanticIndex: salvataggio cache fallito: %s", e)

    def _rebuild_bm25_stats_locked(self) -> None:
        all_chunks: list[SemanticChunk] = []
        df: Counter[str] = Counter()
        tf_by_id: dict[str, Counter[str]] = {}
        ngrams_by_id: dict[str, dict[str, float]] = {}
        total_len = 0

        for clist in self._chunks_by_file.values():
            for chunk in clist:
                all_chunks.append(chunk)
                total_len += len(chunk.tokens)
                tf_map = Counter(chunk.tokens)
                tf_by_id[chunk.chunk_id] = tf_map
                ngrams_by_id[chunk.chunk_id] = _char_ngrams(chunk.text, n=3)
                for term in tf_map:
                    df[term] += 1

        self._all_chunks = all_chunks
        self._df = df
        self._tf_by_id = tf_by_id
        self._ngrams_by_id = ngrams_by_id
        self._avgdl = (total_len / len(all_chunks)) if all_chunks else 1.0

    def sync(self, *, force_rebuild: bool = False) -> dict[str, int]:
        """
        Sincronizza incrementalmente l'indice con i file su disco.
        Ri-indicizza solo i file nuovi o il cui `(mtime, sha256)` è cambiato.
        """
        with self._lock:
            self._load_cache_locked()

            if force_rebuild:
                self._manifest = {}
                self._chunks_by_file = {}

            sources = self._discover_source_files()
            seen_paths: set[str] = set()
            indexed = 0
            skipped = 0
            changed = force_rebuild

            for abs_path, logical_path, category in sources:
                seen_paths.add(logical_path)
                try:
                    stat = abs_path.stat()
                    mtime = float(stat.st_mtime)
                except OSError:
                    continue

                prev = self._manifest.get(logical_path)
                if prev is not None and not force_rebuild:
                    # Fast path: mtime identico -> nessun I/O sul contenuto
                    if abs(float(prev.get("mtime", -1.0)) - mtime) < 1e-6:
                        skipped += 1
                        continue
                    # Mtime cambiato: controlla sha256 per evitare re-indicizzazioni inutili
                    try:
                        sha = _file_sha256(abs_path)
                    except OSError:
                        continue
                    if prev.get("sha256") == sha:
                        prev["mtime"] = mtime
                        skipped += 1
                        changed = True
                        continue
                else:
                    try:
                        sha = _file_sha256(abs_path)
                    except OSError:
                        continue

                # File nuovo o realmente modificato -> chunking + embedding opzionale
                try:
                    content = abs_path.read_text(encoding="utf-8")
                except Exception as e:
                    logger.warning("SemanticIndex: lettura fallita per %s: %s", logical_path, e)
                    continue

                if abs_path.suffix.lower() == ".md":
                    chunks = chunk_markdown(
                        content,
                        file_path=logical_path,
                        category=category,
                        last_modified=mtime,
                        max_chars=self.max_chunk_chars,
                    )
                else:
                    chunks = chunk_json(
                        content,
                        file_path=logical_path,
                        default_category=category,
                        last_modified=mtime,
                        max_chars=self.max_chunk_chars,
                    )

                if chunks:
                    vecs = self._embedder.embed_texts([c.text for c in chunks])
                    if vecs is not None:
                        for c, vec in zip(chunks, vecs):
                            c.embedding = vec

                self._chunks_by_file[logical_path] = chunks
                self._manifest[logical_path] = {
                    "mtime": mtime,
                    "sha256": sha,
                    "category": category,
                    "chunks": len(chunks),
                }
                indexed += 1
                changed = True

            # Rimuove file eliminati dal disco
            removed_keys = [k for k in list(self._manifest.keys()) if k not in seen_paths]
            for rk in removed_keys:
                self._manifest.pop(rk, None)
                self._chunks_by_file.pop(rk, None)
                changed = True

            if changed or not self._all_chunks:
                self._rebuild_bm25_stats_locked()
            if changed:
                self._save_cache_locked()

            self._dirty = False
            self._last_sync_ts = time.monotonic()
            self.last_sync_stats = {
                "indexed_files": indexed,
                "skipped_files": skipped,
                "removed_files": len(removed_keys),
                "total_chunks": len(self._all_chunks),
            }
            return dict(self.last_sync_stats)

    def _bm25_score(self, query_tokens: list[str], chunk: SemanticChunk) -> float:
        """Calcola punteggio Okapi BM25 per un chunk."""
        if not query_tokens or not chunk.tokens:
            return 0.0
        n_docs = len(self._all_chunks)
        if n_docs == 0:
            return 0.0

        k1 = 1.5
        b = 0.75
        dl = len(chunk.tokens)
        avgdl = self._avgdl or 1.0
        tf_map = self._tf_by_id.get(chunk.chunk_id)
        if tf_map is None:
            tf_map = Counter(chunk.tokens)

        score = 0.0
        for term in set(query_tokens):
            tf = tf_map.get(term, 0)
            if tf == 0:
                continue
            df = self._df.get(term, 0)
            idf = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))
            denom = tf + k1 * (1.0 - b + b * (dl / avgdl))
            score += idf * ((tf * (k1 + 1.0)) / denom)
        return score

    def search(
        self,
        query: str,
        top_k: int = DEFAULT_TOP_K,
        *,
        categories: Optional[set[str]] = None,
        min_score: float = 0.05,
        auto_sync: bool = True,
    ) -> list[SearchResult]:
        """
        Esegue una ricerca ibrida (embedding densi + BM25, con fallback automatico
        BM25 + n-grammi TF-IDF offline) restituendo i `top_k` chunk più pertinenti.
        """
        clean_query = (query or "").strip()
        if not clean_query or top_k <= 0:
            return []

        with self._lock:
            needs_sync = (
                self._dirty
                or not self._cache_loaded
                or (auto_sync and (time.monotonic() - self._last_sync_ts) >= self._sync_cooldown_s)
            )
            if needs_sync:
                self.sync()

            candidates = [
                c
                for c in self._all_chunks
                if (categories is None or c.category in categories)
            ]
            if not candidates:
                return []

            q_tokens = tokenize(clean_query, expand_synonyms=True)
            q_ngrams = _char_ngrams(clean_query, n=3)

            # Tenta embedding della query solo se i candidati possiedono vettori
            has_vectors = any(c.embedding is not None for c in candidates)
            q_vec: Optional[list[float]] = None
            if has_vectors:
                vecs = self._embedder.embed_texts([clean_query])
                if vecs:
                    q_vec = vecs[0]

            bm25_raw: list[float] = [self._bm25_score(q_tokens, c) for c in candidates]
            max_bm25 = max(bm25_raw) if bm25_raw else 0.0

            scored: list[SearchResult] = []
            for chunk, raw_lex in zip(candidates, bm25_raw):
                norm_lex = (raw_lex / max_bm25) if max_bm25 > 0.0 else 0.0

                if q_vec is not None and chunk.embedding is not None:
                    vec_sim = max(0.0, _cosine_dense(q_vec, chunk.embedding))
                    # Fusione ibrida: 65% densità semantica, 35% match lessicale BM25
                    combined = 0.65 * vec_sim + 0.35 * norm_lex
                    # Piccolo boost se il match lessicale è esatto e forte
                    if raw_lex > 0.0 and vec_sim > 0.0:
                        combined = min(1.0, combined + 0.05)
                else:
                    # Fallback 100% offline: BM25 (80%) + n-grammi caratteri precalcolati (20%)
                    chunk_ngrams = self._ngrams_by_id.get(chunk.chunk_id)
                    if chunk_ngrams is None:
                        chunk_ngrams = _char_ngrams(chunk.text, n=3)
                    ngram_sim = _cosine_sparse(q_ngrams, chunk_ngrams)
                    vec_sim = ngram_sim
                    if max_bm25 > 0.0:
                        combined = 0.80 * norm_lex + 0.20 * ngram_sim
                    else:
                        # Nessun match lessicale esatto -> usa similarità morfologica solo se significativa
                        combined = ngram_sim if ngram_sim >= 0.22 else 0.0

                if combined >= min_score:
                    scored.append(
                        SearchResult(
                            chunk=chunk,
                            score=round(combined, 4),
                            lexical_score=round(raw_lex, 4),
                            vector_score=round(vec_sim, 4),
                        )
                    )

            scored.sort(key=lambda r: (-r.score, -r.chunk.last_modified, r.chunk.chunk_id))
            return scored[:top_k]

    def retrieve_relevant_context(
        self,
        query: str,
        top_k: int = DEFAULT_TOP_K,
        *,
        max_chars: int = 1800,
    ) -> str:
        """
        Restituisce un blocco formattato pronto per il prompt contenente solo
        i `top_k` frammenti più pertinenti alla query corrente dell'utente.
        """
        hits = self.search(query, top_k=top_k)
        if not hits:
            return ""

        lines = [
            "[CONTESTO MEMORIA PERTINENTE (RAG LOCALE) — usa questi frammenti in modo naturale solo se utili alla richiesta corrente]:"
        ]
        used = len(lines[0]) + 1

        for hit in hits:
            c = hit.chunk
            entry = f"- ({c.category} | {Path(c.file_path).name}) {c.text}"
            if used + len(entry) + 1 > max_chars and len(lines) > 1:
                break
            lines.append(entry)
            used += len(entry) + 1

        return "\n".join(lines) + "\n"


# ── Istanza Singleton globale ───────────────────────────────────────────────

_singleton_lock = threading.Lock()
_singleton_index: Optional[SemanticIndex] = None


def get_semantic_index() -> SemanticIndex:
    """Restituisce l'istanza singleton di `SemanticIndex` per il workspace attivo."""
    global _singleton_index
    with _singleton_lock:
        if _singleton_index is None:
            _singleton_index = SemanticIndex()
        return _singleton_index


def reset_semantic_index() -> None:
    """Azzera il singleton (utile per test isolati)."""
    global _singleton_index
    with _singleton_lock:
        _singleton_index = None

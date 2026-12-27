"""
core/system_awareness.py — Consapevolezza temporale tra sessioni e rilevamento modifiche al codice sorgente.

Gestisce lo stato persistente in ``memory/system_state.json`` in modo atomico, thread-safe e non bloccante:
- Registra ``last_boot_ts``, ``last_active_ts`` (heartbeat periodico) e ``last_shutdown_ts`` (chiusura pulita / atexit).
- Calcola all'avvio il delta temporale esatto (``downtime_seconds``) trascorso mentre O.C.T.A.V.I.A. era spenta.
- Calcola lo snapshot SHA256 dei file ``.py`` del progetto e rileva file modificati, aggiunti o rimossi offline.
- Genera un blocco di contesto silenzioso per il system prompt LLM (senza mai forzare saluti o annunci automatici).
"""
from __future__ import annotations

import atexit
import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from core.logger import get_logger

logger = get_logger("core")

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_STATE_PATH = BASE_DIR / "memory" / "system_state.json"

_IGNORED_DIRS: frozenset[str] = frozenset({
    "__pycache__",
    ".venv",
    "venv",
    ".git",
    ".idea",
    ".pytest_cache",
    "node_modules",
    "build",
    "dist",
    "logs",
    "mobile_android",
})

_SCHEMA_VERSION = 1
_MAX_LISTED_FILES = 20


@dataclass
class BootAwarenessReport:
    """Risultato strutturato calcolato una sola volta all'avvio della sessione."""

    boot_ts: float
    boot_iso: str
    first_run: bool = False
    previous_ts: float | None = None
    previous_iso: str = ""
    previous_clean_shutdown: bool = True
    downtime_seconds: float | None = None
    downtime_human: str = ""
    total_tracked_files: int = 0
    modified_files: list[str] = field(default_factory=list)
    added_files: list[str] = field(default_factory=list)
    removed_files: list[str] = field(default_factory=list)

    @property
    def has_code_changes(self) -> bool:
        return bool(self.modified_files or self.added_files or self.removed_files)


def _ts_to_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%dT%H:%M:%S")


def _ts_to_human(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%d/%m/%Y alle %H:%M")


def format_duration_it(seconds: float) -> str:
    """Formatta un intervallo in secondi in italiano naturale (es. '3 ore e 15 minuti')."""
    total = max(0, int(round(seconds)))
    if total < 60:
        return f"{total} {'secondo' if total == 1 else 'secondi'}"

    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)

    parts: list[str] = []
    if days:
        parts.append(f"{days} {'giorno' if days == 1 else 'giorni'}")
    if hours:
        parts.append(f"{hours} {'ora' if hours == 1 else 'ore'}")
    if minutes:
        parts.append(f"{minutes} {'minuto' if minutes == 1 else 'minuti'}")
    if not days and not hours and secs and minutes < 5:
        parts.append(f"{secs} {'secondo' if secs == 1 else 'secondi'}")

    if not parts:
        return "meno di un minuto"
    if len(parts) == 1:
        return parts[0]
    return ", ".join(parts[:-1]) + " e " + parts[-1]


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fp:
        for chunk in iter(lambda: fp.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def scan_source_files(
    base_dir: Path | str = BASE_DIR,
    *,
    ignored_dirs: frozenset[str] = _IGNORED_DIRS,
) -> dict[str, dict[str, Any]]:
    """
    Scansiona tutti i file ``.py`` del progetto calcolando SHA256, mtime e dimensione.
    Restituisce una mappa ``{percorso_relativo_posix: {sha256, mtime, size}}``.
    """
    root = Path(base_dir).resolve()
    snapshot: dict[str, dict[str, Any]] = {}
    if not root.exists() or not root.is_dir():
        return snapshot

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            d for d in sorted(dirnames)
            if d not in ignored_dirs and not d.startswith(".")
        ]
        cur_dir = Path(dirpath)
        for fname in sorted(filenames):
            if not fname.endswith(".py"):
                continue
            fpath = cur_dir / fname
            try:
                rel = fpath.relative_to(root).as_posix()
                stat = fpath.stat()
                snapshot[rel] = {
                    "sha256": _sha256_file(fpath),
                    "mtime": round(float(stat.st_mtime), 3),
                    "size": int(stat.st_size),
                }
            except OSError:
                continue

    return snapshot


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    tmp_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    os.replace(tmp_path, path)


def _format_file_list(files: list[str], limit: int = _MAX_LISTED_FILES) -> str:
    if len(files) <= limit:
        return ", ".join(files)
    shown = ", ".join(files[:limit])
    return f"{shown} (+ altri {len(files) - limit})"


def format_awareness_for_prompt(report: BootAwarenessReport | None) -> str:
    """
    Costruisce il blocco di contesto silenzioso da iniettare nel system prompt LLM.
    Non incoraggia mai saluti ripetitivi o annunci spontanei all'avvio.
    """
    if report is None:
        return ""

    lines: list[str] = [
        "[CONSAPEVOLEZZA DI SESSIONE E INTEGRITÀ CODICE (CONTESTO SILENZIOSO)]"
    ]

    if report.first_run or report.downtime_seconds is None:
        lines.append(
            f"- Stato temporale: prima inizializzazione dello stato di sessione "
            f"(avvio attuale: {_ts_to_human(report.boot_ts)})."
        )
    else:
        shutdown_note = (
            "chiusura pulita"
            if report.previous_clean_shutdown
            else "ultimo heartbeat registrato — chiusura precedente non pulita"
        )
        prev_label = _ts_to_human(report.previous_ts) if report.previous_ts else report.previous_iso
        lines.append(
            f"- Tempo trascorso spenta/offline: {report.downtime_human} "
            f"({int(round(report.downtime_seconds))} secondi; "
            f"{shutdown_note} il {prev_label})."
        )

    if report.first_run:
        lines.append(
            f"- Integrità codice sorgente: baseline iniziale creata su {report.total_tracked_files} file .py."
        )
    elif report.has_code_changes:
        if report.modified_files:
            lines.append(
                f"- File sorgente .py modificati mentre eri spenta ({len(report.modified_files)}): "
                f"{_format_file_list(report.modified_files)}."
            )
        if report.added_files:
            lines.append(
                f"- File sorgente .py aggiunti mentre eri spenta ({len(report.added_files)}): "
                f"{_format_file_list(report.added_files)}."
            )
        if report.removed_files:
            lines.append(
                f"- File sorgente .py rimossi mentre eri spenta ({len(report.removed_files)}): "
                f"{_format_file_list(report.removed_files)}."
            )
    else:
        lines.append(
            f"- Integrità codice sorgente: nessuna modifica rilevata nei {report.total_tracked_files} file .py mentre eri spenta."
        )

    lines.append(
        "- USO SILENZIOSO OBBLIGATORIO: NON annunciare, recitare o commentare MAI spontaneamente "
        "questi dati all'avvio né usarli per generare saluti ripetitivi o convenevoli. "
        "Conservali in silenzio e citali SOLO se l'utente te lo chiede (es. da quanto tempo eri spenta, "
        "se hai notato modifiche al codice) oppure se risultano direttamente rilevanti per un'analisi tecnica richiesta."
    )
    return "\n".join(lines) + "\n\n"


class SystemAwarenessTracker:
    """Gestore thread-safe dello stato temporale e dello snapshot sorgente di O.C.T.A.V.I.A."""

    def __init__(
        self,
        base_dir: Path | str = BASE_DIR,
        state_path: Path | str = DEFAULT_STATE_PATH,
    ):
        self.base_dir = Path(base_dir).resolve()
        self.state_path = Path(state_path)
        self._lock = threading.RLock()
        self._boot_report: BootAwarenessReport | None = None
        self._state: dict[str, Any] = {}
        self._shutdown_recorded = False

    def _load_state_from_disk(self) -> dict[str, Any]:
        if not self.state_path.exists():
            return {}
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except Exception as exc:
            logger.warning("Impossibile leggere %s (%s): reset stato.", self.state_path.name, exc)
            return {}

    def on_boot(self, *, now_ts: float | None = None) -> BootAwarenessReport:
        """
        Esegue il confronto all'avvio tra lo stato salvato e lo stato attuale:
        1. Calcola il delta temporale dall'ultima chiusura o ultimo heartbeat.
        2. Confronta gli hash SHA256 dei file .py rispetto allo snapshot salvato.
        3. Persiste atomicamente il nuovo snapshot e i nuovi timestamp di avvio.
        """
        with self._lock:
            now = float(time.time() if now_ts is None else now_ts)
            prev = self._load_state_from_disk()
            current_snapshot = scan_source_files(self.base_dir)

            prev_shutdown_ts = prev.get("last_shutdown_ts")
            prev_active_ts = prev.get("last_active_ts")
            prev_boot_ts = prev.get("last_boot_ts")

            ref_ts: float | None = None
            candidates = [
                float(x) for x in (prev_shutdown_ts, prev_active_ts, prev_boot_ts)
                if isinstance(x, (int, float)) and x > 0
            ]
            if candidates:
                ref_ts = max(candidates)

            prev_snapshot_raw = prev.get("code_snapshot")
            has_prev_snapshot = isinstance(prev_snapshot_raw, dict) and len(prev_snapshot_raw) > 0
            first_run = ref_ts is None and not has_prev_snapshot

            downtime_seconds: float | None = None
            downtime_human = ""
            if ref_ts is not None:
                downtime_seconds = max(0.0, now - ref_ts)
                downtime_human = format_duration_it(downtime_seconds)

            modified: list[str] = []
            added: list[str] = []
            removed: list[str] = []

            if has_prev_snapshot:
                prev_keys = set(prev_snapshot_raw.keys())
                curr_keys = set(current_snapshot.keys())

                added = sorted(curr_keys - prev_keys)
                removed = sorted(prev_keys - curr_keys)

                for rel in sorted(curr_keys & prev_keys):
                    old_entry = prev_snapshot_raw.get(rel)
                    old_sha = old_entry.get("sha256") if isinstance(old_entry, dict) else str(old_entry or "")
                    if old_sha != current_snapshot[rel]["sha256"]:
                        modified.append(rel)

            clean_prev = bool(prev.get("clean_shutdown", False))
            if prev_shutdown_ts is not None and prev_active_ts is not None:
                # Se last_active_ts e sensibilmente piu recente di last_shutdown_ts, la chiusura non fu pulita
                if float(prev_active_ts) > float(prev_shutdown_ts) + 2.0:
                    clean_prev = False

            report = BootAwarenessReport(
                boot_ts=now,
                boot_iso=_ts_to_iso(now),
                first_run=first_run,
                previous_ts=ref_ts,
                previous_iso=_ts_to_iso(ref_ts) if ref_ts is not None else "",
                previous_clean_shutdown=clean_prev,
                downtime_seconds=downtime_seconds,
                downtime_human=downtime_human,
                total_tracked_files=len(current_snapshot),
                modified_files=modified,
                added_files=added,
                removed_files=removed,
            )

            new_state: dict[str, Any] = {
                "schema_version": _SCHEMA_VERSION,
                "last_boot_ts": now,
                "last_boot_iso": _ts_to_iso(now),
                "last_active_ts": now,
                "last_active_iso": _ts_to_iso(now),
                "last_shutdown_ts": prev_shutdown_ts,
                "last_shutdown_iso": prev.get("last_shutdown_iso"),
                "clean_shutdown": False,
                "code_snapshot": current_snapshot,
            }
            try:
                _atomic_write_json(self.state_path, new_state)
            except Exception as exc:
                logger.warning("Impossibile salvare %s all'avvio: %s", self.state_path.name, exc)

            self._state = new_state
            self._boot_report = report
            self._shutdown_recorded = False
            return report

    def ensure_booted(self) -> BootAwarenessReport:
        """Esegue ``on_boot()`` una sola volta per processo e restituisce il report memorizzato."""
        with self._lock:
            if self._boot_report is not None:
                return self._boot_report
            return self.on_boot()

    def get_boot_report(self) -> BootAwarenessReport | None:
        with self._lock:
            return self._boot_report

    def get_prompt_context(self) -> str:
        """Restituisce il blocco di contesto silenzioso pronto per il system prompt."""
        with self._lock:
            if self._boot_report is None:
                return ""
            return format_awareness_for_prompt(self._boot_report)

    def record_heartbeat(self, *, now_ts: float | None = None) -> None:
        """Aggiorna in modo leggero e atomico ``last_active_ts`` senza riscansionare il codice."""
        with self._lock:
            now = float(time.time() if now_ts is None else now_ts)
            if not self._state:
                self._state = self._load_state_from_disk()
            if not self._state:
                self._state = {"schema_version": _SCHEMA_VERSION}
            self._state["last_active_ts"] = now
            self._state["last_active_iso"] = _ts_to_iso(now)
            try:
                _atomic_write_json(self.state_path, self._state)
            except Exception as exc:
                logger.debug("Heartbeat system_state non salvato: %s", exc)

    def record_shutdown(
        self,
        *,
        now_ts: float | None = None,
        refresh_snapshot: bool = True,
    ) -> None:
        """
        Salva ``last_shutdown_ts`` e opzionalmente aggiorna lo snapshot SHA256 alla chiusura pulita.
        Idempotente per evitare scritture duplicate tra ``shutdown()`` e ``atexit``.
        """
        with self._lock:
            if self._shutdown_recorded and now_ts is None:
                return
            now = float(time.time() if now_ts is None else now_ts)
            if not self._state:
                self._state = self._load_state_from_disk()
            if not self._state:
                self._state = {"schema_version": _SCHEMA_VERSION}

            self._state["last_shutdown_ts"] = now
            self._state["last_shutdown_iso"] = _ts_to_iso(now)
            self._state["last_active_ts"] = now
            self._state["last_active_iso"] = _ts_to_iso(now)
            self._state["clean_shutdown"] = True
            if refresh_snapshot:
                try:
                    self._state["code_snapshot"] = scan_source_files(self.base_dir)
                except Exception as exc:
                    logger.debug("Refresh snapshot allo spegnimento saltato: %s", exc)

            try:
                _atomic_write_json(self.state_path, self._state)
                self._shutdown_recorded = True
            except Exception as exc:
                logger.warning("Impossibile salvare %s allo spegnimento: %s", self.state_path.name, exc)


_DEFAULT_TRACKER: SystemAwarenessTracker | None = None
_DEFAULT_LOCK = threading.Lock()
_ATEXIT_REGISTERED = False


def get_default_tracker() -> SystemAwarenessTracker:
    """Restituisce il singleton di ``SystemAwarenessTracker`` e registra l'hook ``atexit``."""
    global _DEFAULT_TRACKER, _ATEXIT_REGISTERED
    with _DEFAULT_LOCK:
        if _DEFAULT_TRACKER is None:
            _DEFAULT_TRACKER = SystemAwarenessTracker()
        if not _ATEXIT_REGISTERED:
            def _on_process_exit() -> None:
                try:
                    if _DEFAULT_TRACKER is not None and _DEFAULT_TRACKER.get_boot_report() is not None:
                        _DEFAULT_TRACKER.record_shutdown(refresh_snapshot=True)
                except Exception:
                    pass

            atexit.register(_on_process_exit)
            _ATEXIT_REGISTERED = True
        return _DEFAULT_TRACKER

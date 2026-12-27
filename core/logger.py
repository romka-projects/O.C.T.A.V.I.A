"""
core/logger.py — Sistema di logging strutturato e centralizzato per O.C.T.A.V.I.A.

Caratteristiche:
- RotatingFileHandler (2 MB max per file, backupCount=3, UTF-8) nella directory `logs/`.
- Logger di dominio dedicati (`octavia.core`, `octavia.voice`, `octavia.ui`, `octavia.plugins`)
  con file di dominio dedicati e propagazione gerarchica verso:
  - `logs/octavia.log` (log aggregato di sistema)
  - `logs/errors.log` (solo livello ERROR e superiori)
- Meccanismo thread-safe di notifica via callback per errori di livello CRITICAL
  verso l'interfaccia grafica (con protezione anti-ricorsione).
- Hook centralizzato per eccezioni non gestite (`sys.excepthook` e `threading.excepthook`).
"""
from __future__ import annotations

import logging
import os
import sys
import threading
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Callable, Optional

MAX_BYTES = 2 * 1024 * 1024  # 2 MB
BACKUP_COUNT = 3
LOG_ENCODING = "utf-8"

ROOT_LOGGER_NAME = "octavia"
DOMAIN_FILES: dict[str, str] = {
    "octavia.core": "core.log",
    "octavia.voice": "voice.log",
    "octavia.ui": "ui.log",
    "octavia.plugins": "plugins.log",
}

CriticalCallback = Callable[[str, str], None]
ErrorCallback = Callable[[str, str, str], None]

_FILE_FORMAT = "[%(asctime)s] [%(levelname)-8s] [%(name)s] [%(threadName)s] %(message)s"
_CONSOLE_FORMAT = "[%(asctime)s] [%(levelname)s] [%(name)s] %(message)s"
_FILE_DATEFMT = "%Y-%m-%d %H:%M:%S"
_CONSOLE_DATEFMT = "%H:%M:%S"

_init_lock = threading.RLock()
_initialized = False
_active_log_dir: Optional[Path] = None

_callback_lock = threading.RLock()
_critical_callbacks: list[CriticalCallback] = []
_error_callbacks: list[ErrorCallback] = []
_callback_guard = threading.local()


def get_base_dir() -> Path:
    """Restituisce la directory root del progetto (o dell'eseguibile in modalità frozen)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def get_log_dir(log_dir: Path | str | None = None) -> Path:
    """Restituisce il percorso della directory `logs/` e lo crea se mancante."""
    target = Path(log_dir) if log_dir is not None else (get_base_dir() / "logs")
    target.mkdir(parents=True, exist_ok=True)
    return target


class _SafeStreamHandler(logging.StreamHandler):
    """StreamHandler resistente a stream chiusi durante lo shutdown dell'interprete."""

    def emit(self, record: logging.LogRecord) -> None:
        stream = self.stream
        if stream is None or getattr(stream, "closed", False):
            return
        try:
            super().emit(record)
        except ValueError:
            # Ignora "I/O operation on closed file" in chiusura processo / pytest teardown
            pass


class _CriticalCallbackHandler(logging.Handler):
    """Handler leggero che notifica la UI sui record di livello CRITICAL."""

    def __init__(self) -> None:
        super().__init__(level=logging.CRITICAL)

    def emit(self, record: logging.LogRecord) -> None:
        if getattr(_callback_guard, "active", False):
            return

        with _callback_lock:
            callbacks = list(_critical_callbacks)

        if not callbacks:
            return

        message = record.getMessage()
        source = record.name
        _callback_guard.active = True
        try:
            for cb in callbacks:
                try:
                    cb(source, message)
                except Exception:
                    pass
        finally:
            _callback_guard.active = False


def register_critical_callback(callback: CriticalCallback) -> None:
    """Registra una callback `cb(logger_name, message)` notificata su ogni log CRITICAL."""
    if not callable(callback):
        return
    with _callback_lock:
        if callback not in _critical_callbacks:
            _critical_callbacks.append(callback)


def unregister_critical_callback(callback: CriticalCallback) -> None:
    """Rimuove una callback precedentemente registrata."""
    with _callback_lock:
        try:
            _critical_callbacks.remove(callback)
        except ValueError:
            pass


def clear_critical_callbacks() -> None:
    """Rimuove tutte le callback di errore critico registrate."""
    with _callback_lock:
        _critical_callbacks.clear()


class _ErrorCallbackHandler(logging.Handler):
    """Handler leggero che notifica l'HUD sui record di livello ERROR e superiori."""

    def __init__(self) -> None:
        super().__init__(level=logging.ERROR)

    def emit(self, record: logging.LogRecord) -> None:
        if getattr(_callback_guard, "error_active", False):
            return

        with _callback_lock:
            callbacks = list(_error_callbacks)

        if not callbacks:
            return

        message = record.getMessage()
        source = record.name
        level_name = record.levelname
        _callback_guard.error_active = True
        try:
            for cb in callbacks:
                try:
                    cb(source, level_name, message)
                except Exception:
                    pass
        finally:
            _callback_guard.error_active = False


def register_error_callback(callback: ErrorCallback) -> None:
    """Registra una callback `cb(logger_name, level_name, message)` notificata su ogni log ERROR+."""
    if not callable(callback):
        return
    with _callback_lock:
        if callback not in _error_callbacks:
            _error_callbacks.append(callback)


def unregister_error_callback(callback: ErrorCallback) -> None:
    """Rimuove una callback di errore registrata."""
    with _callback_lock:
        try:
            _error_callbacks.remove(callback)
        except ValueError:
            pass


def clear_error_callbacks() -> None:
    """Rimuove tutte le callback di errore registrate."""
    with _callback_lock:
        _error_callbacks.clear()


def get_errors_log_path(log_dir: Path | str | None = None) -> Path:
    """Restituisce il percorso corrente del file `logs/errors.log`."""
    if log_dir is not None:
        return Path(log_dir) / "errors.log"
    if _active_log_dir is not None:
        return _active_log_dir / "errors.log"
    return get_log_dir() / "errors.log"


def _close_managed_handlers(logger: logging.Logger) -> None:
    """Chiude e rimuove in sicurezza solo gli handler gestiti da `core.logger`."""
    for handler in list(logger.handlers):
        if getattr(handler, "_octavia_managed", False):
            logger.removeHandler(handler)
            try:
                handler.flush()
            except Exception:
                pass
            try:
                handler.close()
            except Exception:
                pass


def _make_rotating_handler(
    path: Path,
    level: int,
    formatter: logging.Formatter,
) -> RotatingFileHandler:
    handler = RotatingFileHandler(
        filename=str(path),
        maxBytes=MAX_BYTES,
        backupCount=BACKUP_COUNT,
        encoding=LOG_ENCODING,
    )
    handler.setLevel(level)
    handler.setFormatter(formatter)
    handler._octavia_managed = True  # type: ignore[attr-defined]
    return handler


def _resolve_level(level: int | str | None) -> int:
    if isinstance(level, int):
        return level
    raw = level or os.environ.get("OCTAVIA_LOG_LEVEL", "INFO")
    if isinstance(raw, str):
        return getattr(logging, raw.strip().upper(), logging.INFO)
    return logging.INFO


def setup_logging(
    log_dir: Path | str | None = None,
    level: int | str | None = None,
    console: bool = True,
    force: bool = False,
) -> logging.Logger:
    """
    Inizializza e configura il sistema di logging centralizzato di O.C.T.A.V.I.A.

    È idempotente: chiamate successive senza `force=True` restituiscono il logger
    principale già configurato senza duplicare handler.
    """
    global _initialized, _active_log_dir

    with _init_lock:
        resolved_dir = get_log_dir(log_dir)
        if _initialized and not force and _active_log_dir == resolved_dir:
            return logging.getLogger(ROOT_LOGGER_NAME)

        resolved_level = _resolve_level(level)
        file_formatter = logging.Formatter(_FILE_FORMAT, datefmt=_FILE_DATEFMT)
        console_formatter = logging.Formatter(_CONSOLE_FORMAT, datefmt=_CONSOLE_DATEFMT)

        # 1. Configurazione logger principale `octavia`
        root_logger = logging.getLogger(ROOT_LOGGER_NAME)
        _close_managed_handlers(root_logger)
        root_logger.setLevel(resolved_level)
        root_logger.propagate = False

        # Log aggregato `logs/octavia.log`
        all_handler = _make_rotating_handler(
            resolved_dir / "octavia.log",
            level=resolved_level,
            formatter=file_formatter,
        )
        root_logger.addHandler(all_handler)

        # Log dedicato agli errori `logs/errors.log` (ERROR e superiori)
        err_handler = _make_rotating_handler(
            resolved_dir / "errors.log",
            level=logging.ERROR,
            formatter=file_formatter,
        )
        root_logger.addHandler(err_handler)

        # Console handler sicuro
        if console:
            stream_handler = _SafeStreamHandler(sys.stdout)
            stream_handler.setLevel(resolved_level)
            stream_handler.setFormatter(console_formatter)
            stream_handler._octavia_managed = True  # type: ignore[attr-defined]
            root_logger.addHandler(stream_handler)

        # Handler notifiche CRITICAL e ERROR per la UI / Auto-Diagnosi HUD
        crit_handler = _CriticalCallbackHandler()
        crit_handler._octavia_managed = True  # type: ignore[attr-defined]
        root_logger.addHandler(crit_handler)

        err_cb_handler = _ErrorCallbackHandler()
        err_cb_handler._octavia_managed = True  # type: ignore[attr-defined]
        root_logger.addHandler(err_cb_handler)

        # 2. Configurazione logger di dominio con file rotanti dedicati
        for domain_name, filename in DOMAIN_FILES.items():
            domain_logger = logging.getLogger(domain_name)
            _close_managed_handlers(domain_logger)
            domain_logger.setLevel(resolved_level)
            domain_logger.propagate = True
            domain_handler = _make_rotating_handler(
                resolved_dir / filename,
                level=resolved_level,
                formatter=file_formatter,
            )
            domain_logger.addHandler(domain_handler)

        _active_log_dir = resolved_dir
        _initialized = True
        return root_logger


def shutdown_logging() -> None:
    """Chiude ordinatamente tutti gli handler gestiti (utile per teardown e test)."""
    global _initialized, _active_log_dir
    with _init_lock:
        for domain_name in DOMAIN_FILES:
            _close_managed_handlers(logging.getLogger(domain_name))
        _close_managed_handlers(logging.getLogger(ROOT_LOGGER_NAME))
        _initialized = False
        _active_log_dir = None


def get_logger(name: str = "core") -> logging.Logger:
    """
    Restituisce un logger nel namespace `octavia.*`, inizializzando il sistema
    se non ancora attivo.

    Esempi:
        get_logger("core")          -> logging.getLogger("octavia.core")
        get_logger("voice")         -> logging.getLogger("octavia.voice")
        get_logger("ui")            -> logging.getLogger("octavia.ui")
        get_logger("plugins")       -> logging.getLogger("octavia.plugins")
        get_logger("octavia.core")  -> logging.getLogger("octavia.core")
    """
    if not _initialized:
        setup_logging()

    clean = (name or "core").strip()
    if clean == ROOT_LOGGER_NAME or clean.startswith(f"{ROOT_LOGGER_NAME}."):
        full_name = clean
    else:
        full_name = f"{ROOT_LOGGER_NAME}.{clean}"
    return logging.getLogger(full_name)


def install_global_excepthook(logger: Optional[logging.Logger] = None) -> None:
    """Installa `sys.excepthook` e `threading.excepthook` instradandoli su `octavia.core`."""
    target_logger = logger or get_logger("core")

    def _global_excepthook(exc_type, exc_val, exc_tb) -> None:
        if issubclass(exc_type, (KeyboardInterrupt, SystemExit)):
            sys.__excepthook__(exc_type, exc_val, exc_tb)
            return
        err_trace = "".join(traceback.format_exception(exc_type, exc_val, exc_tb)).strip()
        target_logger.critical("Eccezione non gestita intercettata:\n%s", err_trace)

    sys.excepthook = _global_excepthook

    if hasattr(threading, "excepthook"):
        def _thread_excepthook(args: threading.ExceptHookArgs) -> None:
            _global_excepthook(args.exc_type, args.exc_value, args.exc_traceback)

        threading.excepthook = _thread_excepthook

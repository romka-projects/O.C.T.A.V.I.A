"""
tests/test_logger.py — Suite di test per il sistema di logging centralizzato `core/logger.py`.
"""
from __future__ import annotations

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

root_dir = Path(__file__).resolve().parent.parent
if str(root_dir) not in sys.path:
    sys.path.insert(0, str(root_dir))

import pytest

import core.logger as octavia_logger


@pytest.fixture
def isolated_logs(tmp_path):
    """Configura `core.logger` in una directory temporanea e ripristina al teardown."""
    log_dir = tmp_path / "logs"
    octavia_logger.clear_critical_callbacks()
    octavia_logger.setup_logging(log_dir=log_dir, level=logging.INFO, console=False, force=True)
    yield log_dir
    octavia_logger.clear_critical_callbacks()
    octavia_logger.shutdown_logging()
    octavia_logger.setup_logging()


def test_log_directory_and_rotating_handlers(isolated_logs):
    assert isolated_logs.is_dir()

    expected_files = [
        "octavia.log",
        "errors.log",
        "core.log",
        "voice.log",
        "ui.log",
        "plugins.log",
    ]
    for name in expected_files:
        assert (isolated_logs / name).exists(), f"File di log mancante: {name}"

    root = logging.getLogger("octavia")
    rotating_handlers = [h for h in root.handlers if isinstance(h, RotatingFileHandler)]
    assert len(rotating_handlers) == 2
    for handler in rotating_handlers:
        assert handler.maxBytes == 2 * 1024 * 1024
        assert handler.backupCount == 3
        assert (handler.encoding or "").lower() == "utf-8"

    for domain in ("octavia.core", "octavia.voice", "octavia.ui", "octavia.plugins"):
        d_logger = logging.getLogger(domain)
        d_rotating = [h for h in d_logger.handlers if isinstance(h, RotatingFileHandler)]
        assert len(d_rotating) == 1
        assert d_rotating[0].maxBytes == 2 * 1024 * 1024
        assert d_rotating[0].backupCount == 3
        assert (d_rotating[0].encoding or "").lower() == "utf-8"


def test_domain_routing_and_error_filtering(isolated_logs):
    core_log = octavia_logger.get_logger("core")
    voice_log = octavia_logger.get_logger("voice")
    ui_log = octavia_logger.get_logger("ui")
    plugins_log = octavia_logger.get_logger("plugins")

    core_log.info("CORE_INFO_MSG")
    voice_log.warning("VOICE_WARN_MSG")
    ui_log.error("UI_ERROR_MSG")
    plugins_log.critical("PLUGINS_CRITICAL_MSG")

    for name in ("octavia", "octavia.core", "octavia.voice", "octavia.ui", "octavia.plugins"):
        for h in logging.getLogger(name).handlers:
            h.flush()

    agg_text = (isolated_logs / "octavia.log").read_text(encoding="utf-8")
    err_text = (isolated_logs / "errors.log").read_text(encoding="utf-8")

    # Tutti i messaggi confluiscono nel log aggregato
    assert "CORE_INFO_MSG" in agg_text
    assert "VOICE_WARN_MSG" in agg_text
    assert "UI_ERROR_MSG" in agg_text
    assert "PLUGINS_CRITICAL_MSG" in agg_text

    # Solo ERROR e CRITICAL in errors.log
    assert "CORE_INFO_MSG" not in err_text
    assert "VOICE_WARN_MSG" not in err_text
    assert "UI_ERROR_MSG" in err_text
    assert "PLUGINS_CRITICAL_MSG" in err_text

    # File di dominio separati
    assert "CORE_INFO_MSG" in (isolated_logs / "core.log").read_text(encoding="utf-8")
    assert "VOICE_WARN_MSG" in (isolated_logs / "voice.log").read_text(encoding="utf-8")
    assert "UI_ERROR_MSG" in (isolated_logs / "ui.log").read_text(encoding="utf-8")
    assert "PLUGINS_CRITICAL_MSG" in (isolated_logs / "plugins.log").read_text(encoding="utf-8")


def test_critical_callback_mechanism(isolated_logs):
    received: list[tuple[str, str]] = []

    def on_critical(source: str, message: str) -> None:
        received.append((source, message))

    def faulty_callback(source: str, message: str) -> None:
        raise RuntimeError("UI callback error should never crash logger")

    octavia_logger.register_critical_callback(faulty_callback)
    octavia_logger.register_critical_callback(on_critical)

    log = octavia_logger.get_logger("core")
    log.error("NON_CRITICAL_ERROR")
    assert received == []

    log.critical("CRITICAL_FAILURE_DETECTED")
    assert received == [("octavia.core", "CRITICAL_FAILURE_DETECTED")]

    octavia_logger.unregister_critical_callback(on_critical)
    octavia_logger.unregister_critical_callback(faulty_callback)

    log.critical("AFTER_UNREGISTER")
    assert len(received) == 1


def test_setup_logging_is_idempotent(isolated_logs):
    root = logging.getLogger("octavia")
    before = len(root.handlers)
    octavia_logger.setup_logging(log_dir=isolated_logs, level=logging.INFO, console=False)
    after = len(root.handlers)
    assert after == before

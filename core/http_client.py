"""
core/http_client.py - Gestore centralizzato di client HTTP con Connection Pooling per Octavia AI.

Elimina i colli di bottiglia e la latenza di handshake TLS ripetuti attraverso
il riutilizzo di pool di connessioni persistenti (HTTP/1.1 e HTTP/2 keep-alive).
"""
from __future__ import annotations

import logging
from typing import Optional
import httpx

logger = logging.getLogger("octavia.http_client")

_async_client: Optional[httpx.AsyncClient] = None
_sync_client: Optional[httpx.Client] = None

# Limiti del pool di connessioni ad alte prestazioni
_POOL_LIMITS = httpx.Limits(
    max_keepalive_connections=25,
    max_connections=50,
    keepalive_expiry=60.0
)
_DEFAULT_TIMEOUT = httpx.Timeout(10.0, connect=5.0)


def init_http_clients() -> None:
    """Inizializza i client HTTP all'avvio dell'assistente per azzerare la latenza."""
    global _async_client, _sync_client
    if _async_client is None or _async_client.is_closed:
        _async_client = httpx.AsyncClient(
            limits=_POOL_LIMITS,
            timeout=_DEFAULT_TIMEOUT,
            follow_redirects=True,
            headers={"User-Agent": "OctaviaAI/1.0"}
        )
        logger.info("Client HTTP asincrono persistente con connection pooling inizializzato.")

    if _sync_client is None or _sync_client.is_closed:
        _sync_client = httpx.Client(
            limits=_POOL_LIMITS,
            timeout=_DEFAULT_TIMEOUT,
            follow_redirects=True,
            headers={"User-Agent": "OctaviaAI/1.0"}
        )
        logger.info("Client HTTP sincrono persistente con connection pooling inizializzato.")


def get_async_client() -> httpx.AsyncClient:
    """Restituisce il client asincrono singleton con pool attivo."""
    global _async_client
    if _async_client is None or _async_client.is_closed:
        init_http_clients()
    return _async_client  # type: ignore


def get_sync_client() -> httpx.Client:
    """Restituisce il client sincrono singleton con pool attivo."""
    global _sync_client
    if _sync_client is None or _sync_client.is_closed:
        init_http_clients()
    return _sync_client  # type: ignore


def close_clients() -> None:
    """Rilascia le connessioni del pool in modo pulito durante la chiusura del sistema."""
    global _async_client, _sync_client
    if _async_client and not _async_client.is_closed:
        try:
            # Chiusura non bloccante
            import asyncio
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(_async_client.aclose())
            except RuntimeError:
                pass
        except Exception:
            pass
        _async_client = None

    if _sync_client and not _sync_client.is_closed:
        try:
            _sync_client.close()
        except Exception:
            pass
        _sync_client = None
    logger.info("Client HTTP rilasciati.")

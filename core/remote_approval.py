"""
core/remote_approval.py — Ponte thread-safe di approvazione remota tra `core/confirm.py`
e la Dashboard / app Android Octavia Remote.
"""
from __future__ import annotations

import threading
import time
import uuid
from dataclasses import asdict, dataclass
from typing import Any, Callable, Dict, List, Optional


@dataclass
class ApprovalRequest:
    request_id: str
    action: str
    details: str
    created_at: float
    expires_at: float
    status: str = "pending"  # "pending" | "approved" | "rejected" | "timeout"
    resolved_by: Optional[str] = None


class RemoteApprovalBridge:
    """
    Gestisce una coda thread-safe di richieste di approvazione remota.
    Se nessuno risponde entro il timeout, la richiesta viene rifiutata in sicurezza.
    """

    def __init__(self, default_timeout_sec: float = 30.0):
        self.default_timeout_sec = default_timeout_sec
        self._lock = threading.RLock()
        self._requests: Dict[str, ApprovalRequest] = {}
        self._events: Dict[str, threading.Event] = {}
        self._callbacks: Dict[str, Callable[[bool, str], Any]] = {}
        self._non_blocking_ids: set[str] = set()
        self._on_created_cb: Optional[Callable[[Dict[str, Any]], Any]] = None
        self._on_resolved_cb: Optional[Callable[[Dict[str, Any]], Any]] = None

    def set_hooks(
        self,
        *,
        on_created: Optional[Callable[[Dict[str, Any]], Any]] = None,
        on_resolved: Optional[Callable[[Dict[str, Any]], Any]] = None,
    ) -> None:
        """Registra hook opzionali (es. broadcast WebSocket dashboard) su creazione/risoluzione."""
        with self._lock:
            self._on_created_cb = on_created
            self._on_resolved_cb = on_resolved

    def _emit_hook(self, cb: Optional[Callable[[Dict[str, Any]], Any]], payload: Dict[str, Any]) -> None:
        if cb is None:
            return
        try:
            cb(payload)
        except Exception:
            pass

    def _purge_expired_locked(self, now: float) -> None:
        expired_non_blocking = [
            rid
            for rid in list(self._non_blocking_ids)
            if rid in self._requests and self._requests[rid].expires_at <= now
        ]
        for rid in expired_non_blocking:
            req = self._requests.pop(rid, None)
            if req is not None and req.status == "pending":
                req.status = "timeout"
            self._events.pop(rid, None)
            self._callbacks.pop(rid, None)
            self._non_blocking_ids.discard(rid)

    def register_pending(
        self,
        action: str,
        details: str = "",
        timeout_sec: Optional[float] = None,
        on_resolve: Optional[Callable[[bool, str], Any]] = None,
    ) -> str:
        """
        Registra una richiesta non-bloccante (per il flusso differito di `core/confirm.py`).
        Restituisce il `request_id` univoco.
        """
        timeout = float(timeout_sec if timeout_sec is not None else self.default_timeout_sec)
        req_id = uuid.uuid4().hex[:8]
        now = time.time()
        ev = threading.Event()
        req = ApprovalRequest(
            request_id=req_id,
            action=action,
            details=details,
            created_at=now,
            expires_at=now + timeout,
        )

        with self._lock:
            self._purge_expired_locked(now)
            self._requests[req_id] = req
            self._events[req_id] = ev
            self._non_blocking_ids.add(req_id)
            if on_resolve is not None:
                self._callbacks[req_id] = on_resolve
            created_cb = self._on_created_cb
            payload = asdict(req)

        self._emit_hook(created_cb, payload)
        return req_id

    def request_approval(
        self,
        action: str,
        details: str = "",
        timeout_sec: Optional[float] = None,
    ) -> bool:
        """
        Crea una richiesta di approvazione remota e attende fino al timeout.
        Restituisce True solo se viene approvata esplicitamente, altrimenti False.
        """
        timeout = float(timeout_sec if timeout_sec is not None else self.default_timeout_sec)
        req_id = uuid.uuid4().hex[:8]
        now = time.time()
        ev = threading.Event()

        req = ApprovalRequest(
            request_id=req_id,
            action=action,
            details=details,
            created_at=now,
            expires_at=now + timeout,
        )

        with self._lock:
            self._purge_expired_locked(now)
            self._requests[req_id] = req
            self._events[req_id] = ev
            created_cb = self._on_created_cb
            payload = asdict(req)

        self._emit_hook(created_cb, payload)

        # Attesa bloccante ma sicura fino a risoluzione o scadenza
        resolved = ev.wait(timeout=timeout)

        with self._lock:
            final_req = self._requests.pop(req_id, req)
            self._events.pop(req_id, None)
            self._callbacks.pop(req_id, None)
            self._non_blocking_ids.discard(req_id)
            if not resolved and final_req.status == "pending":
                final_req.status = "timeout"
            return final_req.status == "approved"

    def get_pending(self) -> List[Dict[str, Any]]:
        """Restituisce l'elenco delle richieste ancora in attesa e non scadute."""
        now = time.time()
        pending: List[Dict[str, Any]] = []
        with self._lock:
            self._purge_expired_locked(now)
            for req in self._requests.values():
                if req.status == "pending" and req.expires_at > now:
                    item = asdict(req)
                    item["remaining_seconds"] = max(0, int(round(req.expires_at - now)))
                    pending.append(item)
        return pending

    def resolve(
        self,
        request_id: str,
        approved: bool,
        resolved_by: str = "remote",
    ) -> bool:
        """
        Approva o rifiuta una richiesta in attesa.
        Restituisce True se la richiesta esisteva ed era ancora pending e non scaduta.
        """
        now = time.time()
        cb: Optional[Callable[[bool, str], Any]] = None
        resolved_cb: Optional[Callable[[Dict[str, Any]], Any]] = None
        payload: Optional[Dict[str, Any]] = None

        with self._lock:
            req = self._requests.get(request_id)
            ev = self._events.get(request_id)
            if not req or not ev or req.status != "pending":
                return False

            if req.expires_at <= now:
                req.status = "timeout"
                if request_id in self._non_blocking_ids:
                    self._requests.pop(request_id, None)
                    self._events.pop(request_id, None)
                    self._callbacks.pop(request_id, None)
                    self._non_blocking_ids.discard(request_id)
                return False

            req.status = "approved" if approved else "rejected"
            req.resolved_by = resolved_by
            cb = self._callbacks.pop(request_id, None)
            if request_id in self._non_blocking_ids:
                self._requests.pop(request_id, None)
                self._events.pop(request_id, None)
                self._non_blocking_ids.discard(request_id)
            resolved_cb = self._on_resolved_cb
            payload = asdict(req)
            ev.set()

        if cb is not None:
            try:
                cb(bool(approved), resolved_by)
            except Exception:
                pass
        if payload is not None:
            self._emit_hook(resolved_cb, payload)
        return True


# Istanza globale condivisa
remote_approval = RemoteApprovalBridge()

"""
core/confirm.py — una conferma che il modello non può falsificare.

IL PROBLEMA CON IL VECCHIO MECCANISMO DI PROTEZIONE
    computer_settings proteggeva lo spegnimento e il riavvio in questo modo:

        confirmed = str(params.get("confirmed", "")).lower()
        if confirmed not in ("yes", "true", "1", "confirm"):
            return "Please confirm by calling again with confirmed=yes."

    `confirmed` è un parametro dello strumento, il che significa che è il *modello*
    a scriverlo. Nulla gli impedisce di inviare confirmed=yes alla prima chiamata,
    e nulla verifica che sia mai stato coinvolto un essere umano. È una convenzione,
    non un controllo di sicurezza reale — e la sua copertura era limitata a due azioni,
    quindi l'eliminazione di file e la disattivazione del WiFi su cui l'assistente stava
    comunicando avvenivano senza alcuna protezione.

LA STRUTTURA ADOTTATA QUI
    Il token di conferma viene rilasciato dall'*interfaccia*, mai dal modello:

      1. Un'azione chiama `request(...)` con un callable che esegue il lavoro reale.
      2. Questo modulo presenta alla UI un banner con CONFERMA / ANNULLA e restituisce
         IMMEDIATAMENTE una frase che il modello pronuncerà a voce.
      3. Se — e solo se — l'utente preme CONFERMA, la UI invoca `resolve()`,
         che esegue il callable memorizzato all'esterno del thread Qt.

    Nulla è bloccante. Il modello continua a parlare mentre il banner è visibile, quindi
    non comporta alcuna latenza; in effetti è più efficiente del vecchio meccanismo, che
    sprecava due round-trip dello strumento (rifiuto, poi richiamata) per ogni spegnimento.

COSA DEVE ESSERE INCLUSO E COSA NO
    Esclusivamente operazioni autenticamente irreversibili. Tutto ciò che può essere annullato
    dovrebbe essere eseguito subito e registrato in core/undo.py — l'annullamento è più rapido
    di una domanda, e un assistente che chiede conferma prima di ogni azione finisce per non essere usato.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

# Una conferma in sospeso viene abbandonata dopo questo intervallo di tempo. Scelto per superare
# una normale pausa del tipo "un attimo, fammi guardare lo schermo" senza lasciare un pulsante
# di spegnimento attivo sull'HUD per il resto della giornata.
TIMEOUT_SECONDS = 90.0


@dataclass
class _Pending:
    key:        str
    title:      str
    detail:     str
    run:        Callable[[], str]
    at:         float
    request_id: str = ""
    on_done:    Optional[Callable[[bool], None]] = None


_pending: Optional[_Pending] = None
_lock = threading.Lock()

# Impostato una volta all'avvio da main.py. Firma: (title, detail) -> None per la visualizzazione,
# e () -> None per nascondere. Entrambi vengono instradati sul thread Qt dall'interfaccia utente.
_show_cb: Optional[Callable[[str, str], None]] = None
_hide_cb: Optional[Callable[[], None]] = None
_log_cb:  Optional[Callable[[str], None]] = None


def bind(show, hide, log=None) -> None:
    """Collega questo modulo all'HUD. Chiamato una volta all'avvio da main.py."""
    global _show_cb, _hide_cb, _log_cb
    _show_cb, _hide_cb, _log_cb = show, hide, log


def _log(msg: str) -> None:
    if _log_cb:
        try:
            _log_cb(msg)
        except Exception:
            pass


def request(
    key: str,
    title: str,
    detail: str,
    run: Callable[[], str],
    *,
    _on_done: Optional[Callable[[bool], None]] = None,
) -> str:
    """Protegge un'azione irreversibile dietro il controllo a schermo (HUD PC + ponte remoto Android).

    Restituisce la frase che lo strumento deve passare al modello — formulata come
    un'istruzione affinché l'assistente chieda conferma all'utente a voce nella propria lingua,
    anziché leggere letteralmente una stringa inglese."""
    global _pending
    from core.remote_approval import remote_approval

    if _show_cb is None:
        # Nessuna interfaccia collegata (modalità headless o chiamata anticipata).
        # Rifiuta l'operazione anziché eseguire silenziosamente un'azione irreversibile.
        return (f"I cannot confirm '{title}' right now because the interface is "
                f"not available, so I have not done it.")

    prev_req_id = ""
    req_id_holder: list[str] = [""]

    def _on_remote_resolve(accepted: bool, _source: str) -> None:
        if _source == "local":
            return
        resolve(bool(accepted), _from_remote=True, _expected_request_id=req_id_holder[0])

    req_id = remote_approval.register_pending(
        action=title,
        details=detail,
        timeout_sec=TIMEOUT_SECONDS,
        on_resolve=_on_remote_resolve,
    )
    req_id_holder[0] = req_id

    with _lock:
        if _pending is not None and _pending.request_id:
            prev_req_id = _pending.request_id
        _pending = _Pending(
            key=key,
            title=title,
            detail=detail,
            run=run,
            at=time.monotonic(),
            request_id=req_id,
            on_done=_on_done,
        )

    if prev_req_id:
        remote_approval.resolve(prev_req_id, False, resolved_by="local")

    try:
        _show_cb(title, detail)
    except Exception as e:
        with _lock:
            if _pending is not None and _pending.request_id == req_id:
                _pending = None
        remote_approval.resolve(req_id, False, resolved_by="local")
        return f"Could not ask for confirmation: {e}. Nothing was done."

    _log(f"SYS: In attesa di conferma — {title}")
    return (
        f"[CONFIRMATION_PENDING] Ho mostrato una richiesta di conferma a schermo per: {title}. "
        f"Pronuncia UNA sola breve frase in italiano chiedendo all'utente di confermare a schermo sull'HUD "
        f"prima di procedere. Non dire che l'azione è già completata."
    )


def resolve(
    accepted: bool,
    *,
    _from_remote: bool = False,
    _expected_request_id: str = "",
) -> None:
    """Chiamato dalla UI locale o dal ponte di approvazione remota quando l'utente conferma o annulla.

    Esegue il callable memorizzato su un thread di lavoro — viene invocato dal thread Qt o ASGI,
    e arrestare il computer dall'interno dell'handler congelerebbe l'interfaccia durante la chiusura."""
    global _pending
    from core.remote_approval import remote_approval

    with _lock:
        if _expected_request_id and (_pending is None or _pending.request_id != _expected_request_id):
            return
        p, _pending = _pending, None

    if _hide_cb:
        try:
            _hide_cb()
        except Exception:
            pass

    if p is None:
        return

    if not _from_remote and p.request_id:
        remote_approval.resolve(p.request_id, bool(accepted), resolved_by="local")

    if time.monotonic() - p.at > TIMEOUT_SECONDS:
        _log(f"SYS: Confirmation expired — {p.title}")
        if p.on_done:
            try:
                p.on_done(False)
            except Exception:
                pass
        return

    if not accepted:
        _log(f"SYS: Cancelled — {p.title}")
        if p.on_done:
            try:
                p.on_done(False)
            except Exception:
                pass
        return

    if p.on_done:
        try:
            p.on_done(True)
        except Exception:
            pass

    def _worker():
        try:
            result = p.run() or "Done."
            _log(f"SYS: Confirmed — {p.title}. {result}")
        except Exception as e:
            _log(f"ERR: {p.title} failed — {e}")

    threading.Thread(target=_worker, daemon=True,
                     name=f"confirm-{p.key}").start()


def ask(
    title: str,
    detail: str = "",
    *,
    timeout: float = TIMEOUT_SECONDS,
    player=None,
) -> bool:
    """
    Variante sincrona bloccante (usata da `ToolDispatcher` su tool `requires_confirm=True`).
    Mostra la conferma sia sull'HUD PC (se collegato) sia sul ponte remoto Android e attende
    fino a `timeout` secondi. In caso di timeout o rifiuto restituisce sempre `False` (fail-closed).
    """
    from core.remote_approval import remote_approval

    if _show_cb is None:
        return remote_approval.request_approval(
            action=title,
            details=detail,
            timeout_sec=timeout,
        )

    done_ev = threading.Event()
    decision = {"ok": False}

    def _on_done(accepted: bool) -> None:
        decision["ok"] = bool(accepted)
        done_ev.set()

    request(
        key="ask",
        title=title,
        detail=detail,
        run=lambda: "ok",
        _on_done=_on_done,
    )
    resolved = done_ev.wait(timeout=max(0.1, float(timeout)))
    if not resolved:
        resolve(False)
        return False
    return bool(decision["ok"])


def pending_title() -> str:
    """Restituisce '' quando non ci sono richieste in attesa. Consente a un'azione di evitare la sovrapposizione di due banner."""
    with _lock:
        if _pending is None:
            return ""
        if time.monotonic() - _pending.at > TIMEOUT_SECONDS:
            return ""
        return _pending.title

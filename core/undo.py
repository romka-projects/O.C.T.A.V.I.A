"""
core/undo.py — uno stack di annullamento (undo) condiviso per ogni azione che modifica lo stato.

PERCHÉ ESISTE
    Un assistente vocale può fraintendere. Quando succede, "mi dispiace" non risolve il problema —
    il file si trova già in un'altra cartella e la luminosità è già al 10%.
    Prima di questo modulo l'unico rimedio consisteva nel correggere manualmente l'errore.

    L'alternativa — chiedere "sei sicuro?" prima di ogni operazione — è peggiore. Ogni
    conferma rappresenta un round-trip verso il modello e ritorno, e con un assistente che
    chiede conferma persino prima di abbassare il volume si finisce per smettere di parlare.

    Quindi: agire immediatamente, ricordare come annullare l'azione, e consentire all'utente di dire
    "annulla" (undo). La richiesta di conferma è quindi riservata a quel ristretto gruppo di azioni
    che sono autenticamente irreversibili (vedere core/confirm.py).

COME ADERISCE UN'AZIONE
    Le azioni non devono conoscere i dettagli interni di questo file. Acquisiscono
    lo stato precedente e restituiscono un callable senza argomenti:

        from core.undo import push_undo
        old = volume_get()
        volume_set(new)
        push_undo(f"volume → {new}%", lambda: volume_set(old))

    Solo l'azione stessa sa che il contrario di "sposta da A a B" è "sposta da B ad A",
    motivo per cui questo meccanismo non può essere totalmente centralizzato. Ciò che È centralizzato
    è lo stack, l'ordinamento cronologico, la thread-safety e lo strumento interrogato dal modello.

COSTO COMPUTAZIONALE
    L'inserimento (push) è un semplice append su lista protetto da lock: pochi microsecondi.
    Nulla qui viene eseguito finché l'utente non chiede esplicitamente di annullare qualcosa.
    Questo modulo non può in alcun modo rallentare l'assistente.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Callable

# Quante operazioni reversibili vengono mantenute. Dieci corrisponde approssimativamente a "questa conversazione":
# abbastanza indietro per recuperare un errore notato alcuni comandi dopo,
# sufficientemente contenuto per evitare che closure con vecchi contenuti di file si accumulino nella RAM.
MAX_DEPTH = 10


@dataclass
class _Entry:
    label:   str                    # frase discorsiva, pronunciata all'utente
    undo:    Callable[[], str]      # restituisce una breve stringa di esito
    at:      float = field(default_factory=time.monotonic)


_stack: list[_Entry] = []
_lock = threading.Lock()


def push_undo(label: str, undo_fn: Callable[[], str]) -> None:
    """Registra che `label` è appena avvenuta e che `undo_fn()` la annulla.

    Chiamato dagli handler delle azioni, che vengono eseguiti nei thread dell'executor —
    da cui la necessità del lock. Non solleva mai eccezioni: una registrazione di undo errata
    non deve compromettere l'azione andata a buon fine."""
    if not callable(undo_fn):
        return
    try:
        with _lock:
            _stack.append(_Entry(label=str(label)[:120], undo=undo_fn))
            # Rimuove l'elemento più vecchio anziché rifiutare il più recente:
            # il passato prossimo è ciò che gli utenti chiedono di annullare.
            while len(_stack) > MAX_DEPTH:
                _stack.pop(0)
    except Exception as e:                                  # pragma: no cover
        print(f"[Undo] push failed: {e}")


def can_undo() -> bool:
    with _lock:
        return bool(_stack)


def peek() -> str:
    """Etichetta dell'operazione che `undo_last()` andrebbe ad annullare, oppure ''."""
    with _lock:
        return _stack[-1].label if _stack else ""


def history() -> list[str]:
    """Dalla più recente alla meno recente — usato dal pannello UI e dalla modalità 'list' del tool undo."""
    with _lock:
        return [e.label for e in reversed(_stack)]


def undo_last() -> str:
    """Annulla l'operazione reversibile più recente.

    La voce viene estratta (popped) *prima* dell'esecuzione in modo che un annullamento fallito
    non venga ritentato all'infinito contro uno stato del sistema già mutato (il file che l'utente
    sta cercando di ripristinare potrebbe essere stato cancellato da un altro processo nel frattempo)."""
    with _lock:
        entry = _stack.pop() if _stack else None

    if entry is None:
        return ("There is nothing to undo. I only track things I changed myself — "
                "files I moved or wrote, and settings I adjusted.")

    try:
        detail = entry.undo() or ""
    except Exception as e:
        return f"Could not undo '{entry.label}': {e}"

    return f"Undone: {entry.label}." + (f" {detail}" if detail else "")


def clear() -> None:
    """Azzera lo stack. Chiamato alla chiusura dell'app affinché le closure che trattengono vecchi
    contenuti di file non sopravvivano alla sessione."""
    with _lock:
        _stack.clear()

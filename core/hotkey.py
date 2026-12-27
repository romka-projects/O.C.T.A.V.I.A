"""
Push-to-talk — tieni premuto un tasto, parla, rilascia.

Perché esiste
-------------
La wake-word è comoda a mani libere ma non è sempre ciò che si desidera: durante una riunione,
in una stanza rumorosa, o quando semplicemente non si vuole pronunciare un nome ad alta voce,
tenere premuto un tasto è più rapido e non causa fraintendimenti. È anche il modo naturale
di interagire con l'assistente mentre un'altra finestra ha il focus.

Come funziona e quanto consuma
------------------------------
Zero nuove dipendenze, miglior meccanismo disponibile per ciascuna piattaforma:

* **Windows** — `GetAsyncKeyState` interrogato tramite polling da un piccolo thread dedicato.
  È deliberatamente *diverso* da `RegisterHotKey`, che notifica solo la pressione: il push-to-talk
  richiede anche il rilascio, e deve funzionare mentre un'altra applicazione ha il focus.
  Eseguire il polling di due codici tasto virtuali 30 volte al secondo ha un impatto irrisorio sulla CPU
  e non richiede un loop di messaggi.
* **macOS / Linux** — non esiste un metodo portabile per leggere lo stato globale dei tasti senza
  aggiungere nuovi pacchetti o richiedere permessi di accessibilità; la combinazione di tasti
  viene quindi associata come scorciatoia dell'applicazione: funziona ogni volta che la finestra
  dell'assistente ha il focus. `scope` segnala quale delle due modalità è attiva, in modo che
  l'interfaccia utente possa mostrarlo con chiarezza anziché fingere.

La classe non solleva mai eccezioni. Se l'hook di piattaforma non può essere installato,
segnala semplicemente `scope == "window"` e la scorciatoia Qt prende il suo posto.
"""

from __future__ import annotations

import platform
import threading
import time
from typing import Callable

_OS = platform.system()

# La combinazione predefinita. Ctrl+Spazio è libera nella maggior parte degli ambienti desktop
# ed ha la stessa disposizione delle dita su qualsiasi layout di tastiera, elemento importante per un'app globale.
DEFAULT_CHORD = ("ctrl", "space")
VISION_DEFAULT_CHORD = ("ctrl", "alt", "v")

# Codici virtual-key di Windows per i nomi supportati.
_VK = {
    "ctrl": 0x11, "shift": 0x10, "alt": 0x12,
    "space": 0x20, "f8": 0x77, "f9": 0x78, "f10": 0x79,
    "capslock": 0x14, "insert": 0x2D,
    **{chr(c): c - 32 for c in range(ord("a"), ord("z") + 1)},
    **{str(d): 0x30 + d for d in range(10)},
}

# Testo della sequenza di tasti Qt per la medesima combinazione, usata dal fallback per finestra.
_QT_NAME = {
    "ctrl": "Ctrl", "shift": "Shift", "alt": "Alt", "space": "Space",
    "f8": "F8", "f9": "F9", "f10": "F10",
    "capslock": "CapsLock", "insert": "Ins",
    **{chr(c): chr(c).upper() for c in range(ord("a"), ord("z") + 1)},
    **{str(d): str(d) for d in range(10)},
}

_POLL_HZ = 30.0
# Un tasto deve rimanere premuto per questo tempo prima di considerarlo parlato.
# Evita che un tocco accidentale della combinazione apra il microfono.
_DEBOUNCE_S = 0.06


def parse_chord(spec: str | tuple[str, ...] | list[str], default=DEFAULT_CHORD) -> tuple[str, ...]:
    """Converte una stringa come 'Ctrl+Alt+V' o una tupla in un chord normalizzato lowercase."""
    if isinstance(spec, (tuple, list)):
        parts = [str(k).strip().lower() for k in spec if str(k).strip()]
    else:
        parts = [p.strip().lower() for p in str(spec or "").replace("-", "+").split("+") if p.strip()]
    if not parts:
        return tuple(default)
    alias_map = {"control": "ctrl", "ins": "insert"}
    normalized = tuple(alias_map.get(p, p) for p in parts)
    return normalized if all(k in _VK for k in normalized) else tuple(default)


def chord_label(chord=DEFAULT_CHORD) -> str:
    """Nome leggibile della combinazione di tasti, per la UI e i log."""
    return "+".join(_QT_NAME.get(k, k.title()) for k in chord)


def qt_sequence(chord=DEFAULT_CHORD) -> str:
    """La medesima combinazione di tasti come stringa QKeySequence."""
    return "+".join(_QT_NAME.get(k, k.title()) for k in chord)


class PushToTalk:
    """Invoca `on_change(held: bool)` ogni volta che la combinazione viene premuta o rilasciata.

    Avviarlo una volta; è sicuro avviarlo e arrestarlo ripetutamente, ed è sicuro arrestare un
    rilevatore mai avviato.
    """

    def __init__(self, on_change: Callable[[bool], None], chord=DEFAULT_CHORD):
        self._on_change = on_change
        self._chord = tuple(chord)
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._held = False
        self._scope = "window"

    # ── stato ───────────────────────────────────────────────────────────────

    @property
    def held(self) -> bool:
        return self._held

    @property
    def scope(self) -> str:
        """'global' se un hook a livello di sistema è in esecuzione, altrimenti 'window'."""
        return self._scope

    @property
    def label(self) -> str:
        return chord_label(self._chord)

    # ── ciclo di vita ───────────────────────────────────────────────────────────

    def start(self) -> str:
        """Avvia il monitoraggio. Restituisce lo scope effettivamente ottenuto."""
        self.stop()
        self._stop.clear()
        if _OS == "Windows" and self._can_poll():
            self._scope = "global"
            self._thread = threading.Thread(
                target=self._poll_loop, name="push-to-talk", daemon=True)
            self._thread.start()
        else:
            self._scope = "window"
        return self._scope

    def stop(self) -> None:
        self._stop.set()
        t, self._thread = self._thread, None
        if t is not None and t.is_alive():
            t.join(timeout=1.0)
        self._set_held(False)

    # ── il fallback a finestra controlla direttamente questo metodo ──────────────────

    def set_held(self, held: bool) -> None:
        """Invia un evento di pressione/rilascio da una scorciatoia Qt (non Windows o assenza di hook)."""
        self._set_held(bool(held))

    # ── elementi interni ───────────────────────────────────────────────────────────

    def _can_poll(self) -> bool:
        try:
            import ctypes
            ctypes.windll.user32.GetAsyncKeyState  # noqa: B018 — controllo di presenza
            return all(k in _VK for k in self._chord)
        except Exception:
            return False

    def _set_held(self, held: bool) -> None:
        if held == self._held:
            return
        self._held = held
        if held:
            # Barge-in istantaneo: tronca subito la riproduzione vocale pendente
            try:
                from edge_voice_manager import OctaviaVoice
                OctaviaVoice.stop()
            except Exception:
                pass
        try:
            self._on_change(held)
        except Exception:
            pass          # un errore del listener non deve mai arrestare il watcher

    def _poll_loop(self) -> None:
        import ctypes
        user32 = ctypes.windll.user32
        codes = [_VK[k] for k in self._chord]
        period = 1.0 / _POLL_HZ
        down_since = 0.0

        while not self._stop.is_set():
            try:
                # Il bit più significativo del valore restituito indica "attualmente premuto".
                down = all(user32.GetAsyncKeyState(c) & 0x8000 for c in codes)
            except Exception:
                break     # chiusura driver o sessione — ripiega su modalità finestra
            now = time.monotonic()
            if down:
                if down_since == 0.0:
                    down_since = now
                elif now - down_since >= _DEBOUNCE_S:
                    self._set_held(True)
            else:
                down_since = 0.0
                self._set_held(False)
            self._stop.wait(period)

        self._set_held(False)
        self._scope = "window"


class GlobalActionHotkey:
    """
    Scorciatoia globale leggera ad attivazione su fronte di salita (edge-triggered) per azioni
    su richiesta come Active Vision (`Ctrl+Alt+V`), senza alcun consumo continuo di visione in background.
    """

    def __init__(
        self,
        on_trigger: Callable[[], None],
        chord: str | tuple[str, ...] = VISION_DEFAULT_CHORD,
        *,
        cooldown_s: float = 1.5,
        poll_hz: float = 15.0,
    ):
        self._on_trigger = on_trigger
        self._chord = parse_chord(chord, default=VISION_DEFAULT_CHORD)
        self._cooldown_s = max(0.2, float(cooldown_s))
        self._poll_hz = max(5.0, float(poll_hz))
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._scope = "window"
        self._last_trigger = 0.0
        self._lock = threading.Lock()

    @property
    def chord(self) -> tuple[str, ...]:
        return self._chord

    @property
    def label(self) -> str:
        return chord_label(self._chord)

    @property
    def qt_shortcut(self) -> str:
        return qt_sequence(self._chord)

    @property
    def scope(self) -> str:
        return self._scope

    def start(self) -> str:
        """Avvia l'ascolto leggero della combinazione di tasti. Restituisce 'global' o 'window'."""
        self.stop()
        self._stop.clear()
        if _OS == "Windows" and self._can_poll():
            self._scope = "global"
            self._thread = threading.Thread(
                target=self._poll_loop,
                name=f"hotkey-{self.label.lower()}",
                daemon=True,
            )
            self._thread.start()
        else:
            self._scope = "window"
        return self._scope

    def stop(self) -> None:
        self._stop.set()
        t, self._thread = self._thread, None
        if t is not None and t.is_alive():
            t.join(timeout=1.0)
        self._scope = "window"

    def trigger(self) -> bool:
        """Attiva il callback rispettando il cooldown (utilizzabile anche da QShortcut o test)."""
        now = time.monotonic()
        with self._lock:
            if (now - self._last_trigger) < self._cooldown_s:
                return False
            self._last_trigger = now
        try:
            self._on_trigger()
        except Exception:
            pass
        return True

    def _can_poll(self) -> bool:
        try:
            import ctypes

            ctypes.windll.user32.GetAsyncKeyState  # noqa: B018
            return all(k in _VK for k in self._chord)
        except Exception:
            return False

    def _poll_loop(self) -> None:
        import ctypes

        user32 = ctypes.windll.user32
        codes = [_VK[k] for k in self._chord]
        period = 1.0 / self._poll_hz
        was_down = False
        down_since = 0.0

        while not self._stop.is_set():
            try:
                down = all(user32.GetAsyncKeyState(c) & 0x8000 for c in codes)
            except Exception:
                break
            now = time.monotonic()
            if down:
                if not was_down:
                    if down_since == 0.0:
                        down_since = now
                    elif (now - down_since) >= _DEBOUNCE_S:
                        was_down = True
                        self.trigger()
            else:
                was_down = False
                down_since = 0.0
            self._stop.wait(period)

        self._scope = "window"


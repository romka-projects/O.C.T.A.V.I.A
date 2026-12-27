"""
Testo → conformazione della bocca, fuso con l'audio effettivamente pronunciato dall'avatar.

Perché entrambe le sorgenti
---------------------------
L'analisi delle formanti dell'audio (vedere `_pcm_visemes` in main.py) offre una sincronizzazione temporale
eccellente e un'interpretazione accurata delle vocali, ma è cieca esattamente rispetto a quelle consonanti
da cui dipende la lettura labiale. /m/, /b/ e /p/ vengono articolate con le labbra serrate,
e nulla nello spettro indica in modo affidabile che "le labbra sono chiuse" — una /m/ nasale
e una /n/ nasale appaiono pressoché identiche a un banco di filtri pur presentandosi in modo del tutto
differente su un volto.

La trascrizione testuale conosce tali consonanti con certezza. Pertanto il testo fornisce la forma del visema,
l'audio fornisce la temporizzazione e l'intensità, e i due flussi vengono fusi insieme.
Se la trascrizione è in ritardo o assente, la bocca ripiega silenziosamente sulla forma derivata dal solo audio,
che è esattamente quanto faceva autonomamente la versione precedente.

Indipendenza dalla lingua
-------------------------
Non esiste alcuna tabella dipendente dalla lingua. Ogni carattere viene ridotto a una delle
26 lettere latine di base — tramite scomposizione Unicode per le lettere accentate, tramite translitterazione
per il cirillico e il greco — e l'articolazione viene cercata su di essa. Quindi italiano, inglese,
turco, tedesco, francese, spagnolo, polacco, vietnamita, russo, ucraino e greco funzionano tutti a partire
dalle stesse venti regole, e aggiungere una lingua non comporta costi computazionali né codice aggiuntivo.

Le scritture la cui ortografia non rivela la pronuncia (CJK, arabo, devanagari, ebraico, tailandese)
vengono rilevate in base alla percentuale di copertura e saltate; in tal caso la bocca opera sulla sola forma
audio — la quale è intrinsecamente indipendente dalla lingua, trattandosi di pura fisica acustica.
Il risultato non è mai errato, soltanto meno dettagliato.
"""

from __future__ import annotations

import unicodedata
from collections import deque

# (apertura 0..1, larghezza -1..+1, chiusura 0..1)
#   la chiusura forza le labbra a serrarsi indipendentemente dal volume sonoro — è l'intera
#   ragione per cui consultare la trascrizione è vantaggioso.
VISEMES: dict[str, tuple[float, float, float]] = {
    "REST": (0.00, 0.00, 0.00),
    "AA": (0.92, -0.05, 0.00),   # a
    "E":  (0.52, 0.42, 0.00),    # e
    "I":  (0.20, 0.62, 0.00),    # i, ı
    "O":  (0.55, -0.52, 0.00),   # o, ö
    "U":  (0.26, -0.74, 0.00),   # u, ü, w
    "MBP": (0.00, 0.00, 1.00),   # m, b, p — labbra serrate
    "FV": (0.10, 0.22, 0.55),    # f, v — labbro inferiore a contatto con i denti
    "S":  (0.16, 0.42, 0.00),    # s, ş, z, c, ç, j
    "L":  (0.36, 0.18, 0.00),    # l
    "TD": (0.28, 0.12, 0.00),    # t, d, n
    "K":  (0.30, -0.04, 0.00),   # k, g, ğ, h
    "R":  (0.28, -0.16, 0.00),   # r
}

# Durata relativa di ciascuna classe. Le vocali sostengono la sillaba; le occlusive sono un tocco rapido.
_DUR = {"REST": 1.0, "AA": 1.15, "E": 1.05, "I": 1.0, "O": 1.1, "U": 1.05,
        "MBP": 0.5, "FV": 0.8, "S": 0.9, "L": 0.65, "TD": 0.5, "K": 0.55,
        "R": 0.55}

# L'articolazione è una proprietà del *suono*, non della lingua, quindi la tabella è
# indicizzata sulle 26 lettere latine di base e ogni sistema di scrittura vi converge per riduzione:
#   * i segni diacritici vengono rimossi tramite scomposizione Unicode (é→e, ü→u, ế→e, ł→l …),
#     il che copre contemporaneamente tutte le lingue a caratteri latini anziché una alla volta;
#   * le lettere prive di decomposizione Unicode hanno una breve voce esplicita qui sotto;
#   * cirillico e greco vengono translitterati nelle medesime 26 lettere.
# Tutto il resto — CJK, arabo, devanagari, ebraico, tailandese — non è deducibile dalla sola
# forma scritta senza un dizionario fonetico, quindi tali scritture ripiegano semplicemente
# sulla bocca pilotata dal solo audio. Si tratta di una degradazione controllata, non di una lingua mancante.
_LETTER = {
    "a": "AA",
    "e": "E",
    "i": "I", "y": "I",
    "o": "O",
    "u": "U", "w": "U",
    "b": "MBP", "p": "MBP", "m": "MBP",
    "f": "FV", "v": "FV",
    "s": "S", "z": "S", "c": "S", "j": "S", "x": "S",
    "l": "L",
    "t": "TD", "d": "TD", "n": "TD",
    "k": "K", "g": "K", "h": "K", "q": "K",
    "r": "R",
}

# Lettere prive di decomposizione Unicode in una base latina.
_UNDECOMPOSED = {
    "ı": "i", "ø": "o", "đ": "d", "ħ": "h", "ŀ": "l", "ŧ": "t",
    "ß": "s", "æ": "a", "œ": "o", "þ": "t", "ð": "d", "ŋ": "n",
    "ł": "l",
}

_CYRILLIC = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "j", "з": "z", "и": "i", "й": "i", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "s", "ч": "s", "ш": "s", "щ": "s", "ъ": "",
    "ы": "i", "ь": "", "э": "e", "ю": "u", "я": "a",
    "і": "i", "ї": "i", "є": "e", "ґ": "g", "ў": "u",
}

_GREEK = {
    "α": "a", "β": "v", "γ": "g", "δ": "d", "ε": "e", "ζ": "z", "η": "i",
    "θ": "t", "ι": "i", "κ": "k", "λ": "l", "μ": "m", "ν": "n", "ξ": "s",
    "ο": "o", "π": "p", "ρ": "r", "σ": "s", "ς": "s", "τ": "t", "υ": "i",
    "φ": "f", "χ": "h", "ψ": "s", "ω": "o",
}

# Sotto questa quota di lettere mappabili il testo appartiene a una scrittura non leggibile
# foneticamente, e forzare le conformazioni sarebbe peggio che non provarci.
_MIN_COVERAGE = 0.55

# Ortografie che non sopravvivono a una lettura lettera per lettera.
_DIGRAPH = {
    "sh": "S", "ch": "S", "ts": "S",
    "th": "TD", "ck": "K", "ng": "K", "gh": "K",
    "ph": "FV",
    "oo": "U", "ou": "O", "ow": "O", "wh": "U",
    "ee": "I", "ea": "I", "ie": "I",
    "qu": "K",
}

_PAUSE = set(".,;:!?…\n")


def to_latin(ch: str) -> str:
    """Riduce qualsiasi carattere a una lettera latina elementare, oppure a "" se non ne ha una.

    Questo passaggio rende la conformazione della bocca indipendente dalla lingua: un'unica
    riduzione sostituisce tabelle ortografiche separate per lingua.
    """
    c = ch.lower()
    if "a" <= c <= "z":
        return c
    if c in _UNDECOMPOSED:
        return _UNDECOMPOSED[c]
    if c in _CYRILLIC:
        return _CYRILLIC[c]
    if c in _GREEK:
        return _GREEK[c]
    # Rimuove i segni diacritici combinanti: é→e, ü→u, ş→s, ğ→g, ế→e, ñ→n, å→a …
    base = "".join(k for k in unicodedata.normalize("NFD", c)
                   if not unicodedata.combining(k))
    if len(base) == 1 and "a" <= base <= "z":
        return base
    if base and base != c:                     # es. ﬁ → fi, prendi il primo
        return to_latin(base[0])
    return ""


def coverage(text: str) -> float:
    """Frazione di lettere in `text` che possiamo ricondurre a un suono latino."""
    letters = [c for c in (text or "") if c.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for c in letters if to_latin(c)) / len(letters)


def text_to_visemes(text: str) -> list[tuple[str, float]]:
    """Divide una riga di testo parlato in coppie (visema, peso-durata).

    Restituisce [] per le scritture la cui forma scritta non rivela la pronuncia, consentendo
    al chiamante di ripiegare sull'animazione guidata dal solo audio anziché mimare forme errate.
    """
    s = (text or "").lower()
    if coverage(s) < _MIN_COVERAGE:
        return []

    out: list[tuple[str, float]] = []
    i, n = 0, len(s)
    while i < n:
        ch = s[i]
        if ch in _PAUSE:
            out.append(("REST", 1.4))
            i += 1
            continue
        if ch.isspace():
            # Lo spazio tra parole è una pausa ritmica, non una bocca serrata — chiudere la bocca tra ogni parola farebbe sembrare che l'avatar stia masticando.
            if out and out[-1][0] != "REST":
                out.append((out[-1][0], 0.35))
            i += 1
            continue

        # I digrammi sono peculiarità ortografiche; verificali sulle lettere ridotte così da far corrispondere anche "SCH"/"Sch" e forme accentate.
        two = to_latin(ch) + (to_latin(s[i + 1]) if i + 1 < n else "")
        if len(two) == 2 and two in _DIGRAPH:
            v = _DIGRAPH[two]
            i += 2
        else:
            base = to_latin(ch)
            i += 1
            if not base:
                continue
            v = _LETTER.get(base)
            if v is None:
                continue
        # Una lettera doppia rappresenta un unico suono in ogni ortografia gestita qui.
        if out and out[-1][0] == v:
            continue
        out.append((v, _DUR[v]))
    return out


class VisemeStream:
    """Sincronizza la sequenza di forme della trascrizione sulla temporizzazione dell'audio.

    Nota sui thread: `feed_text` viene eseguito sulla coroutine di ricezione e `frames` su quella
    di riproduzione. Entrambe risiedono nello stesso loop asyncio, e append e popleft di `deque`
    sono atomici, quindi non occorrono lock.
    """

    # Secondi occupati da un fonema a una normale velocità di parlato. Il clock si adatta
    # all'interno di questo intervallo quando la coda cresce (il modello parla rapidamente) o
    # si riduce (sta sfumando).
    _MIN_STEP = 0.045
    _MAX_STEP = 0.105

    def __init__(self) -> None:
        self._q: deque[tuple[str, float]] = deque()
        self._cur = ("REST", 1.0)
        self._carry = 0.0

    def reset(self) -> None:
        self._q.clear()
        self._cur = ("REST", 1.0)
        self._carry = 0.0

    def feed_text(self, text: str) -> None:
        for item in text_to_visemes(text):
            self._q.append(item)
        # Non consentire mai che un turno bloccato accumuli un backlog indefinito.
        while len(self._q) > 600:
            self._q.popleft()

    @property
    def pending(self) -> int:
        return len(self._q)

    def _step_seconds(self) -> float:
        # Un accumulo prolungato indica che il parlato supera la velocità del clock; accorcia il passo
        # in modo che la bocca recuperi anziché rimanere indietro rispetto alla voce.
        backlog = min(1.0, len(self._q) / 45.0)
        return self._MAX_STEP - (self._MAX_STEP - self._MIN_STEP) * backlog

    def frames(self, audio, hop: float):
        """Fonde i frame audio [(level, openness, width)] con la coda di testo."""
        out = []
        for level, a_open, a_wide in audio:
            if level <= 0.0:
                # Silenzio: lascia attendere la coda anziché consumarla durante una pausa, per evitare che la bocca anticipi la voce.
                out.append((0.0, 0.0, 0.0))
                continue

            self._carry += hop / max(1e-3, self._step_seconds() * self._cur[1])
            while self._carry >= 1.0 and self._q:
                self._cur = self._q.popleft()
                self._carry -= 1.0
            if self._carry >= 1.0:
                self._carry = 1.0          # coda vuota — mantiene l'ultima forma

            t_open, t_wide, closure = VISEMES.get(self._cur[0], VISEMES["REST"])
            if self._q or self._cur[0] != "REST":
                # Il testo guida la forma; l'audio ne garantisce la coerenza reale in modo che un disallineamento della trascrizione segua comunque la voce effettiva.
                o = 0.72 * t_open + 0.28 * a_open
                w = 0.78 * t_wide + 0.22 * a_wide
            else:
                o, w = a_open, a_wide
                closure = 0.0
            o *= 1.0 - closure
            out.append((level, max(0.0, min(1.0, o)), max(-1.0, min(1.0, w))))
        return out

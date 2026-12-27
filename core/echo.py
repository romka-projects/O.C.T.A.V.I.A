"""
Distingue la voce dell'utente dalla nostra voce emessa dagli altoparlanti.

A cosa serve oggi
-----------------
La *coda dell'eco* (echo tail): per un istante dopo il termine di una risposta,
il suono continua a uscire dagli altoparlanti, poiché la scrittura su un dispositivo audio
restituisce il controllo quando il buffer accetta l'audio e non quando la stanza ha finito di diffonderlo.
Acquisire dal microfono durante quell'intervallo è il motivo per cui un assistente sente la propria
ultima frase e risponde a se stesso. Questo modulo consente alla coda di eliminare la nostra stessa voce
facendo comunque passare un utente che risponde all'istante, anziché silenziare indiscriminatamente tutto.

L'interruzione a metà frase tramite voce è l'altra funzionalità possibile, e tutto il necessario
è presente e testato — ma dipende dall'acustica della stanza dell'ascoltatore, quindi rimane
disattivata finché non potrà essere collaudata su hardware reale. Vedere la nota in `_listen_audio`
per quanto poco sia necessario per riattivarla.

Il problema con un semplice test di livello
-------------------------------------------
Decidere se "il microfono è più forte dell'eco" richiede di sapere quanto sia forte l'eco,
e questo valore non è una costante. Dipende dal volume degli altoparlanti, dalla posizione del microfono,
dalla stanza, dall'uso di cuffie e dal fatto che l'utente stia eventualmente coprendo il microfono con la mano.
Un singolo numero calibrato a priori risulta errato per quasi chiunque: troppo sensibile su altoparlanti potenti,
troppo sordo su un laptop silenzioso.

Cosa fa invece questo modulo
----------------------------
Due segnali indipendenti, nessuno dei quali richiede calibrazione per singola macchina:

1. **Contenuto.** L'eco non è semplicemente rumoroso — è *lo stesso identico suono appena riprodotto*.
   Entrambi i flussi vengono ridotti a poche energie di banda, e poi — anziché essere semplicemente confrontati —
   la maggior parte possibile dell'output recente viene *sottratta* dal blocco del microfono.
   L'eco puro si cancella quasi totalmente. Una seconda voce non può essere cancellata dalla nostra,
   poiché le sue formanti risiedono in bande dove la nostra voce era debole, sopravvivendo così alla sottrazione.
   Questa distinzione è valida anche quando le due voci arrivano alla medesima intensità sonora,
   che è esattamente il caso in cui un test di livello fallisce.

2. **Un guadagno dell'eco appreso dinamicamente.** Ogni volta che il controllo del contenuto conferma che
   "si tratta sicuramente solo di eco", il rapporto osservato tra microfono e uscita viene integrato
   in una stima progressiva. Il sistema si calibra quindi autonomamente alla stanza reale entro pochi secondi
   dalla prima frase, e si ricalibra quando il volume varia o una mano copre il microfono.

Le energie di banda anziché gli spettri grezzi rendono il confronto indipendente dalla frequenza di campionamento,
aspetto fondamentale qui: il microfono opera a 16 kHz e la riproduzione a 24 kHz.
"""

from __future__ import annotations

import time

import threading
import numpy as np

# Bordi di banda a spaziatura logaritmica lungo l'intervallo che veicola il parlato.
# Grossolani di proposito: bin troppo stretti traccerebbero il pitch, e il pitch è
# esattamente ciò che differenzia due persone che pronunciano la stessa parola —
# a noi interessa il *timbro* che l'eco preserva.
_BAND_EDGES = (200, 400, 700, 1100, 1700, 2600, 3800, 5200, 7000)

_HISTORY_S = 1.5      # quanto indietro nel tempo un eco potrebbe verosimilmente essere stato riprodotto
_MIN_LEVEL = 0.06     # al di sotto di questo valore il microfono rileva solo rumore ambientale; nulla da valutare

# La soglia non è una costante calibrata staticamente. È posizionata appena sopra sostanzialmente TUTTO
# l'eco che questa specifica stanza ha dimostrato di produrre. Residui misurati su
# materiale sintetico, mediana su molti blocchi:
#
#   stanza                  p99 eco   voce distinta      voce simile
#   cuffie                    0.09           0.28              0.16
#   scrivania normale         0.13           0.28              0.16
#   stanza riverberante       0.23           0.27              0.18
#   forte, distorta, rumorosa 0.31           0.33              0.26
#
# Questa tabella va interpretata realisticamente. La qualità acustica della stanza determina cosa sia possibile:
# in una configurazione silenziosa persino una voce le cui formanti sono vicine alle nostre emerge nettamente
# dall'eco, mentre in un ambiente pessimo nulla lo fa in modo affidabile. La risposta corretta all'ultima
# riga è segnalarlo — non interrompere a caso.
_MIN_USER = 0.15      # non definire mai voce nulla al di sotto di questo valore
_HEAD_Q = 97          # percentile dell'eco osservato che la soglia deve superare
_HEAD_MULT = 1.15     # ...con questo margine di sicurezza (headroom) al di sopra

# Al di sopra di questo limite minimo di eco, il contenuto distingue male le due sorgenti.
# Il livello sonoro non può compensare — proprio in quelle stanze l'eco satura già il misuratore di livello,
# quindi un test di livello non potrà mai essere superato. Il tempo può: l'eco oscilla attorno alla sua mediana
# mentre una persona che parla si mantiene stabilmente al di sopra di essa; pertanto tali stanze mantengono l'evidenza più a lungo.
_UNRELIABLE_FLOOR = 0.22
_BLOCKS_NORMAL = 5    # ~320 ms di evidenza continuativa
_BLOCKS_NOISY = 12    # ~770 ms quando l'ambiente è così difficile

_FLOOR_WINDOW = 60    # blocchi mantenuti per caratterizzare l'eco della stanza
_FLOOR_Q = 35         # percentile assunto come "eco tipico locale"
_WARMUP = 16          # blocchi (~1 s) di ascolto prima di giudicare qualsiasi voce
_RELEARN_RUN = 28     # una 'voce' che dura così a lungo indica che l'acustica della stanza è cambiata

# Parametri Barge-In Universale (Full-Duplex)
DEFAULT_BARGE_IN_MS = 280.0      # durata continua voce sopra soglia (250-300 ms) per evitare falsi trigger
_BASE_BARGE_IN_VAD = 0.14        # soglia VAD minima in assenza di audio in uscita
_MAX_BARGE_IN_VAD = 0.65         # tetto massimo per garantire che una voce vicina interrompa sempre

STOP_KEYWORDS = frozenset({
    "stop",
    "ferma",
    "fermati",
    "basta",
    "zitta",
    "silenzio",
    "aspetta",
    "interrompi",
    "alt",
})


def is_stop_keyword(text: str) -> bool:
    """Restituisce True se il testo contiene una parola chiave rapida di interruzione vocale."""
    cleaned = "".join(ch if (ch.isalnum() or ch.isspace()) else " " for ch in str(text or "").lower()).strip()
    if not cleaned:
        return False
    tokens = cleaned.split()
    if len(tokens) > 4:
        return False
    return any(tok in STOP_KEYWORDS for tok in tokens)


from functools import lru_cache


@lru_cache(maxsize=16)
def _hanning_f32(size: int) -> np.ndarray:
    return np.hanning(size).astype(np.float32)


@lru_cache(maxsize=16)
def _band_masks(n: int, sr: int) -> tuple[np.ndarray, ...]:
    freqs = np.fft.rfftfreq(n, 1.0 / sr)
    return tuple(
        (freqs >= _BAND_EDGES[i]) & (freqs < _BAND_EDGES[i + 1])
        for i in range(len(_BAND_EDGES) - 1)
    )


def band_energies(pcm, sr: int) -> np.ndarray:
    """Energia grezza per banda del parlato — l'impronta digitale che confrontiamo.

    Lasciata non normalizzata di proposito: la decisione sottostante proietta uno di questi vettori
    sull'altro, e una proiezione richiede ampiezze reali.
    """
    x = np.asarray(pcm, dtype=np.float32)
    if x.size < 64:
        return np.zeros(len(_BAND_EDGES) - 1, dtype=np.float32)
    x = x - x.mean()
    n = 1 << (int(x.size) - 1).bit_length()          # potenza di due successiva
    mag = np.abs(np.fft.rfft(x * _hanning_f32(int(x.size)), n=n))
    masks = _band_masks(n, int(sr))
    out = np.empty(len(masks), dtype=np.float32)
    for i, m in enumerate(masks):
        out[i] = float(mag[m].sum())
    return out


class EchoGuard:
    """Classifica i blocchi del microfono mentre l'assistente sta parlando.

    Uso: `note_output()` dal percorso di riproduzione, `is_user_speech()` dalla
    callback del microfono. Entrambe sono sufficientemente leggere per risiedere in un thread audio —
    una piccola FFT ciascuna.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._hist: list[tuple[float, np.ndarray, float]] = []   # (t, bande, livello)
        self._gain = 0.6          # livello microfono per unità di livello di uscita; appreso
        self._seen = 0            # quanti blocchi di eco la stima ha elaborato
        self._last_sim = 0.0
        self._last_expected = 0.0
        self._residuals: list[float] = []   # solo residui recenti di ECO
        self._floor = 0.10        # residuo tipico di eco locale; appreso
        self._run = 0             # blocchi consecutivi classificati come parlato
        self._head = 0.13         # residuo quasi peggiore di eco locale; appreso
        self.barge_in_duration_ms: float = DEFAULT_BARGE_IN_MS
        self._barge_in_ms: float = 0.0

    # ── diagnostica, per i log e per i test ──────────────────────────────

    @property
    def gain(self) -> float:
        return self._gain

    @property
    def calibrated(self) -> bool:
        """True una volta che la stima si basa su una quantità sufficiente di eco reale da essere attendibile."""
        return self._seen >= 8

    @property
    def floor(self) -> float:
        """Residuo lasciato dall'eco specifico di questa stanza. Più è alto, più è difficile separare le voci."""
        return self._floor

    @property
    def reliable(self) -> bool:
        """False quando l'acustica è troppo scadente per valutare basandosi solo sul contenuto.

        Gli altoparlanti ad alto volume in una stanza riverberante lasciano un eco che sopravvive alla
        sottrazione quasi quanto una voce bassa. Anziché tirare a indovinare, il modulo lo segnala
        e inizia a richiedere prove corroboranti.
        """
        return self._floor < _UNRELIABLE_FLOOR

    @property
    def threshold(self) -> float:
        """Il residuo che un blocco deve superare in questo momento per essere considerato voce."""
        return max(_MIN_USER, self._head * _HEAD_MULT)

    @property
    def required_blocks(self) -> int:
        """Blocchi positivi consecutivi prima di considerare attendibile un'interruzione."""
        return _BLOCKS_NORMAL if self.reliable else _BLOCKS_NOISY

    @property
    def last_similarity(self) -> float:
        """1.0 = interamente spiegato dal nostro output, 0.0 = del tutto indipendente da esso."""
        return self._last_sim

    def reset(self) -> None:
        """Riproduzione interrotta — elimina la cronologia, conserva quanto appreso."""
        with self._lock:
            self._hist.clear()
            self._last_sim = 0.0
            self._barge_in_ms = 0.0

    def reset_barge_in(self) -> None:
        """Azzera il contatore di durata continua del barge-in vocale."""
        with self._lock:
            self._barge_in_ms = 0.0

    def dynamic_vad_threshold(self, out_level: float = 0.0) -> float:
        """
        Calcola la soglia VAD dinamica mentre il TTS è in riproduzione:
        si alza proporzionalmente al livello in uscita dagli altoparlanti e al guadagno eco appreso
        per evitare auto-interruzioni, restando sotto `_MAX_BARGE_IN_VAD`.
        """
        out_clamped = max(0.0, min(1.0, float(out_level or 0.0)))
        elevated = _BASE_BARGE_IN_VAD + (out_clamped * max(0.25, self._gain) * 0.55)
        return min(_MAX_BARGE_IN_VAD, max(_BASE_BARGE_IN_VAD, elevated))

    def detect_barge_in(
        self,
        pcm,
        sr: int,
        level: float,
        *,
        out_level: float = 0.0,
        block_ms: float | None = None,
        when: float | None = None,
    ) -> bool:
        """
        Monitoraggio leggero Full-Duplex durante la riproduzione TTS:
        restituisce True solo se la voce dell'utente supera la soglia VAD dinamica
        (e il filtro spettrale anti-eco) in modo continuativo per almeno `barge_in_duration_ms` (250-300 ms).
        """
        with self._lock:
            try:
                vad_thr = self.dynamic_vad_threshold(out_level)
                if level < vad_thr:
                    self._barge_in_ms = 0.0
                    return False

                if not self.is_user_speech(pcm, sr, level, when=when):
                    self._barge_in_ms = 0.0
                    return False

                if block_ms is None:
                    arr = np.asarray(pcm)
                    block_ms = (arr.size / max(1, int(sr))) * 1000.0 if arr.size else 64.0
                self._barge_in_ms += float(block_ms)

                if self._barge_in_ms >= self.barge_in_duration_ms:
                    self._barge_in_ms = 0.0
                    return True
                return False
            except Exception:
                self._barge_in_ms = 0.0
                return False

    # ── i due punti di ingresso ────────────────────────────────────────────────

    def note_output(self, pcm, sr: int, level: float, when: float | None = None) -> None:
        """Registra una porzione di quanto viene riprodotto, per il confronto successivo."""
        try:
            t = time.monotonic() if when is None else when
            energies = band_energies(pcm, sr)
            with self._lock:
                self._hist.append((t, energies, float(level)))
                cutoff = t - _HISTORY_S
                if len(self._hist) > 8:
                    self._hist = [h for h in self._hist if h[0] >= cutoff]
        except Exception:
            pass          # non lasciare mai che la gestione contabile disturbi la riproduzione

    def is_user_speech(self, pcm, sr: int, level: float,
                       when: float | None = None) -> bool:
        """True se questo blocco del microfono è una voce differente e non il nostro eco."""
        with self._lock:
            return self._is_user_speech_locked(pcm, sr, level, when=when)

    def _is_user_speech_locked(self, pcm, sr: int, level: float,
                               when: float | None = None) -> bool:
        try:
            if level < _MIN_LEVEL:
                # Stiamo riproducendo e il microfono non riceve nulla indietro:
                # questa configurazione non restituisce alcun eco (cuffie o microfono
                # lontano dall'altoparlante). Registralo, altrimenti la finestra rimane
                # vuota e la prima persona che parla verrebbe scambiata per
                # il campione di calibrazione.
                if self._hist and max(h[2] for h in self._hist) > 0.15:
                    self._residuals.append(0.0)
                    if len(self._residuals) > _FLOOR_WINDOW:
                        del self._residuals[:-_FLOOR_WINDOW]
                    if len(self._residuals) >= _WARMUP:
                        self._floor = float(np.percentile(self._residuals, _FLOOR_Q))
                        self._head = float(np.percentile(self._residuals, _HEAD_Q))
                self._run = 0
                return False
            if not self._hist:
                # Nulla in riproduzione di nostra conoscenza — qualsiasi suono udibile è dell'utente.
                return True

            t = time.monotonic() if when is None else when
            bands = band_energies(pcm, sr)
            total = float(bands.sum())
            if total <= 1e-9:
                return False

            # Trova la recente porzione di output che spiega meglio questo blocco, e
            # sottrai quanto più possibile di essa. Ciò che rimane è qualsiasi cosa
            # udita dal microfono che non abbiamo riprodotto noi.
            best_res, best_level = 1.0, 0.0
            for ts, ref, ref_level in self._hist:
                if ts > t or t - ts > _HISTORY_S:
                    continue
                denom = float(np.dot(ref, ref))
                if denom < 1e-12:
                    continue
                alpha = max(0.0, float(np.dot(bands, ref)) / denom)
                residual = np.maximum(bands - alpha * ref, 0.0)
                ratio = float(residual.sum()) / total
                if ratio < best_res:
                    best_res, best_level = ratio, ref_level
            self._last_sim = 1.0 - best_res

            # Nulla nella finestra temporale lo spiega — non è un suono nostro.
            if best_level <= 0.0:
                return True

            # L'apprendimento avviene in due fasi, e l'ordine è fondamentale in entrambe.
            #
            # Durante il preriscaldamento (warmup), impara da OGNI blocco. Giudicare prima è una trappola:
            # in una stanza scarsa il primissimo blocco di eco supera già qualsiasi soglia iniziale ragionevole,
            # quindi verrebbe etichettato come voce, non verrebbe mai usato per apprendere,
            # e la stanza rimarrebbe mal caratterizzata per sempre.
            #
            # Una volta completato il warmup, impara solo dai blocchi SOTTO la soglia. Reinserire
            # i blocchi dell'utente è la trappola opposta: essi alzerebbero la soglia
            # al di sopra di loro stessi e il sistema diventerebbe sordo proprio a ciò che sta cercando.
            warming = len(self._residuals) < _WARMUP
            thr = self.threshold
            speech = (not warming) and best_res >= thr

            if speech:
                self._run += 1
                # Una sequenza così prolungata non è qualcuno che sta interrompendo — nessuno parla
                # sopra un assistente per secondi consecutivi. L'acustica della stanza è cambiata
                # (volume, cuffie scollegate), quindi la si caratterizza nuovamente.
                if self._run > _RELEARN_RUN:
                    self._residuals.clear()
                    self._run = 0
                    return False
                return True

            self._run = 0
            self._residuals.append(best_res)
            if len(self._residuals) > _FLOOR_WINDOW:
                del self._residuals[:-_FLOOR_WINDOW]
            if len(self._residuals) >= _WARMUP:
                self._floor = float(np.percentile(self._residuals, _FLOOR_Q))
                self._head = float(np.percentile(self._residuals, _HEAD_Q))
            if warming:
                # Se il blocco del microfono ha un forte residuo distinto e un livello udibile,
                # lascia passare la voce dell'utente anche durante il warmup per evitare un microfono insensibile.
                if best_res > 0.30 and level > 0.12:
                    return True
                return False

            # Confortevolmente solo noi: è anche un momento sicuro per apprendere quanto
            # intensamente questa stanza restituisce la nostra voce.
            if best_res <= self._floor * 1.15 and best_level > 0.05:
                obs = level / max(best_level, 1e-6)
                self._gain += (min(obs, 3.0) - self._gain) * 0.08
                self._seen = min(self._seen + 1, 999)
            return False
        except Exception:
            return False      # in caso di dubbio: non interrompere

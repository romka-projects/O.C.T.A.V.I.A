"""
core/audio_devices.py — seleziona quale microfono e quali altoparlanti vengono usati da Octavia.

PERCHÉ
    Entrambi i flussi audio in main.py venivano aperti senza l'argomento `device=`,
    quindi acquisivano sempre ciò che il sistema operativo definiva come "predefinito". Su un portatile
    con microfono integrato, microfono della webcam e cuffie, questo equivaleva a un terno al lotto — e su
    Windows il predefinito *cambia da solo* non appena si collegano delle cuffie.
    "Octavia non mi sente" significa quasi sempre "Octavia sta ascoltando il microfono
    del monitor".

PERCHÉ I NOMI E NON GLI INDICI
    sounddevice identifica i dispositivi tramite indice intero, e questi indici cambiano
    ogni volta che un dispositivo viene collegato o rimosso. Memorizzare l'indice 3 significa che, dopo
    aver scollegato un'interfaccia USB, l'impostazione salvata punterà silenziosamente a qualcos'altro.
    Memorizziamo il *nome* del dispositivo e lo risolviamo in un indice al momento dell'apertura del flusso.

PERCHÉ VIENE MEMORIZZATO IN CACHE
    `sd.query_devices()` comunica con l'API audio dell'host e può richiedere alcune centinaia
    di millisecondi su un sistema Windows con molti endpoint. Mark LV ha imparato questa
    lezione nel modo più difficile: un'importazione di 2.1 secondi di `openwakeword` sul thread Qt
    faceva sembrare bloccato il pannello delle impostazioni. L'elenco viene quindi recuperato
    una sola volta su un thread in background all'avvio e servito dalla cache.
"""

from __future__ import annotations

import threading
import time

# L'etichetta mostrata per "lascia decidere al SO" e il valore memorizzato nella configurazione.
# Stringa vuota, così un'installazione intatta e una deliberatamente predefinita
# coincidono: nulla cambia per chi non apre mai il selettore.
DEFAULT_LABEL = "Predefinito di sistema"
DEFAULT_VALUE = ""

_cache: dict[str, list[str]] | None = None
_cache_lock = threading.RLock()
_query_lock = threading.RLock()

# A quale host API si è attestata ciascuna direzione, in modo che resolve() apra lo stesso endpoint
# elencato dal selettore. Compilato da _query().
_chosen_api: dict = {"input": None, "output": None}


# ── Perché l'elenco grezzo è inutilizzabile e cosa viene filtrato ───────────────
#
# `sd.query_devices()` restituisce una voce per (dispositivo × host API), non una per
# dispositivo. Misurato su una tipica macchina Windows: 41 voci per quelli che le impostazioni
# audio di Windows mostrano come 4 microfoni e 4 altoparlanti. Lo stesso microfono
# Realtek appare quattro volte — una volta ciascuno sotto MME, DirectSound, WASAPI e
# WDM-KS — e nessuno dei quattro riporta un'etichetta per chiarire quale sia quale.
#
# Presentare questo a un utente non è una scelta, è un indovinello. L'elenco viene quindi ridotto
# nello stesso modo in cui fa il pannello di controllo del sistema operativo:
#
#   1. UN'UNICA host API per direzione — scelta tramite misurazione, non per deduzione teorica.
#      Vedere la nota sulle preferenze qui sotto.
#   2. Nessun pseudo-dispositivo. "Microsoft Sound Mapper", "Driver audio primario",
#      gli alias ALSA "default"/"sysdefault"/"dmix" sono sinonimi di "qualsiasi cosa scelga il SO" —
#      che corrisponde esattamente alla voce "Predefinito di sistema" già in cima all'elenco.
#      Proporli nuovamente come se fossero hardware genera solo rumore.
#   3. Nessuna voce con zero canali o senza nome (WASAPI ne segnala una per tipo).
#   4. Deduplicazione per nome.
#
# Non viene nascosto nulla che un utente possa realmente desiderare: lo stesso hardware
# è sempre presente, elencato una sola volta, con il nome che il sistema operativo usa per esso.

# ── Ordine di preferenza, che rappresenta solo un punto di partenza ─────────────
#
# Due versioni precedenti di questo file presentavano lo stesso errore concettuale: decidevano
# quale host API utilizzare tramite ragionamento teorico anziché misurazioni empiriche.
#
#   v1 classificava le API in base alla pulizia dei nomi dei dispositivi e sceglieva WASAPI.
#      WASAPI in modalità condivisa non esegue il ricampionamento — l'hardware opera a 48 kHz,
#      questa applicazione trasmette 16 kHz in ingresso e 24 kHz in uscita, e ogni apertura falliva
#      con "Invalid sample rate". Il selettore sembrava corretto ma non funzionava nulla.
#
#   v2 aggiungeva un controllo della frequenza e sceglieva DirectSound, che superava il test
#      su entrambi i lati. L'*output* DirectSound di PortAudio è un pozzo silenzioso: il flusso
#      si apre, ogni scrittura restituisce successo in ~0 ms, ma non si sente mai nulla.
#      Stesso fallimento, un livello più in profondità.
#
# Questo elenco è quindi una preferenza, non una garanzia. Quale API venga effettivamente impiegata
# viene deciso in seguito da _usable() (apertura reale) e _transport_works() (verifica dell'effettivo passaggio dell'audio),
# per direzione. Su questa piattaforma la combinazione ottimale è DirectSound per il microfono
# e MME per gli altoparlanti — una separazione che nessun ragionamento a priori avrebbe prodotto.
_PREFERRED_APIS = {
    "Windows": ("directsound", "mme", "wasapi"),
    # macOS dispone solo di Core Audio, quindi non c'è nulla da disambiguare.
    "Darwin":  ("core audio",),
    # PulseAudio/PipeWire presentano un endpoint pulito per dispositivo; ALSA grezzo
    # presenta decine di permutazioni di routing della stessa scheda.
    "Linux":   ("pulse", "pipewire", "jack", "alsa"),
}

# ── "Si apre" non significa "funziona" ───────────────────────────────────────
#
# Aprire correttamente un flusso non dimostra nulla. Dati misurati scrivendo 2.0 s di audio:
#
#     device=None (MME)                    2.02 s   consumati in tempo reale
#     DirectSound, qualsiasi output        0.00 s   inghiottiti istantaneamente
#
# Nessun flag o campo di capacità segnala questo comportamento. L'unico elemento che distingue
# un sink reale da uno fittizio è se consuma l'audio alla velocità naturale di riproduzione —
# questo è ciò che viene misurato, una volta per host API per direzione,
# sul thread in background all'avvio, usando il silenzio.
#
# Ciascuna direzione viene testata **esattamente nel modo in cui main.py la usa concretamente**.
# Questo non è un dettaglio trascurabile: l'input DirectSound accetta un flusso a callback ma fallisce
# una lettura bloccante; una versione precedente di questo probe rifiutava un microfono perfettamente funzionante
# nell'applicazione. Testa sempre la modalità di produzione, non quella più comoda da scrivere.
_PROBE_SECONDS = {"output": 0.6, "input": 0.35}

# Cache: {(api_name_or_None, kind): bool}
_probe_results: dict = {}


def _transport_works(idx: int, kind: str, api_key) -> bool:
    """Questo host API trasferisce effettivamente l'audio o finge soltanto?

    Testato una volta per API per direzione e memorizzato in cache. L'output scrive silenzio,
    rendendo il probe impercettibile; l'input legge ed elimina i campioni."""
    with _query_lock:
        if api_key in _probe_results:
            return _probe_results[api_key]

    ok = False
    try:
        import sounddevice as sd
        rate = _RATES.get(kind, 16000)
        secs = _PROBE_SECONDS.get(kind, 0.5)

        # Ciascuna direzione viene testata nel modo esatto in cui main.py la usa concretamente.
        # Non è un dettaglio: l'input DirectSound passa un flusso con callback e fallisce
        # una lettura bloccante; testare la modalità errata rifiutava un microfono
        # perfettamente funzionante nell'app.
        if kind == "output":
            # main.py scrive con stream.write() — un sink reale è vincolato dal clock
            # hardware, uno fittizio consuma il buffer istantaneamente.
            st = sd.RawOutputStream(samplerate=rate, channels=1, dtype="int16",
                                    blocksize=1024, device=idx)
            st.start()
            t0 = time.monotonic()
            st.write(bytes(int(rate * secs) * 2))   # silenzio — non udibile
            elapsed = time.monotonic() - t0
            st.stop(); st.close()
            ok = elapsed > secs * 0.5
            if not ok:
                print(f"[Audio] output: host API reports success but moves no "
                      f"audio ({elapsed*1000:.0f} ms for {secs*1000:.0f} ms) "
                      f"— skipping it")
        else:
            # main.py legge tramite una callback — conteggia ciò che arriva.
            frames = [0]

            def _cb(indata, n, *_a):
                frames[0] += n

            st = sd.InputStream(samplerate=rate, channels=1, dtype="int16",
                                blocksize=1024, device=idx, callback=_cb)
            st.start()
            time.sleep(secs)
            st.stop(); st.close()
            ok = frames[0] > rate * secs * 0.3
            if not ok:
                print(f"[Audio] input: host API delivered {frames[0]} frames in "
                      f"{secs*1000:.0f} ms — skipping it")
    except Exception as e:
        print(f"[Audio] {kind} transport probe failed: {e}")
        ok = False

    with _query_lock:
        _probe_results[api_key] = ok
    return ok


def _display_name(name: str, devices) -> str:
    """MME tronca i nomi dei dispositivi a 31 caratteri, quindi l'API che trasferisce
    realmente l'audio potrebbe non mostrare il nome completo. Se un'altra host API
    conosce un nome più lungo che inizia con questo prefisso, mostra quello — l'utente
    legge 'Realtek HD Audio 2nd output (Realtek(R) Audio)' mentre il flusso viene eseguito
    sull'endpoint denominato 'Realtek HD Audio 2nd output (Re'."""
    if len(name) < 30:
        return name
    best = name
    for dev in devices:
        other = (dev.get("name") or "").strip()
        if len(other) > len(best) and other.startswith(name):
            best = other
    return best

# Frequenze di campionamento con cui l'app apre i flussi. I valori predefiniti coincidono con main.py;
# main.py chiama configure() all'avvio con le proprie costanti in modo che i due valori non divergano mai
# reintroducendo silenziosamente il bug sopra descritto.
_RATES = {"input": 16000, "output": 24000}


def configure(input_rate: int, output_rate: int) -> None:
    """Comunica a questo modulo le frequenze di campionamento usate dai flussi audio,
    in modo che il selettore possa escludere i dispositivi che non possono essere aperti con esse.

    Invalida l'elenco in cache: i dispositivi utilizzabili dipendono dalla frequenza,
    quindi un elenco generato con le frequenze precedenti risulterebbe obsoleto."""
    global _cache
    _RATES["input"]  = int(input_rate)
    _RATES["output"] = int(output_rate)
    with _cache_lock:
        _cache = None


def _usable(idx: int, kind: str) -> bool:
    """Questo dispositivo può essere effettivamente aperto alla frequenza richiesta?

    Apre deliberatamente un flusso reale anziché interrogare `check_output_settings`,
    poiché tale funzione non è attendibile: dava esito positivo per un endpoint MME
    che poi falliva l'apertura con "The specified format is not supported or cannot be translated" [errore MME 32].
    Aprire e chiudere immediatamente richiede pochi millisecondi ed è l'unico riscontro certo."""
    st = None
    try:
        import sounddevice as sd
        rate = _RATES.get(kind, 16000)
        if kind == "input":
            st = sd.InputStream(samplerate=rate, channels=1, dtype="int16",
                                blocksize=1024, device=idx,
                                callback=lambda *_a: None)
        else:
            st = sd.RawOutputStream(samplerate=rate, channels=1, dtype="int16",
                                    blocksize=1024, device=idx)
        st.start()
        return True
    except Exception:
        return False
    finally:
        if st is not None:
            try:
                st.stop(); st.close()
            except Exception:
                pass

# Alias per "dispositivo predefinito" ed endpoint di instradamento interno.
# Verificati senza distinzione tra maiuscole e minuscole come sottostringhe del nome del dispositivo.
_PSEUDO_DEVICES = (
    "sound mapper",        # MME Windows
    "primary sound",       # DirectSound Windows ("Primary Sound Capture Driver")
    "sysdefault",          # ALSA
    "default",             # Alias ALSA / PulseAudio
    "dmix", "dsnoop",      # Plugin di missaggio software ALSA
    "surround",            # Permutazioni di layout canali ALSA della stessa scheda
    "samplerate", "speexrate", "upmix", "vdownmix", "null",
)


def _is_pseudo(name: str) -> bool:
    low = name.lower()
    return any(tok in low for tok in _PSEUDO_DEVICES)


def _query() -> dict[str, list[str]]:
    """Restituisce {'input': [nomi...], 'output': [nomi...]}. Non solleva mai eccezioni.

    Solo dispositivi reali e selezionabili — vedere la nota sopra."""
    out: dict[str, list[str]] = {"input": [], "output": []}
    try:
        import platform
        import sounddevice as sd

        devices = list(sd.query_devices())
        try:
            apis = [a.get("name", "") for a in sd.query_hostapis()]
        except Exception:
            apis = []

        preferred = _PREFERRED_APIS.get(platform.system(), ())

        def _collect(api_filter, kind) -> list[tuple[int, str]]:
            """(indice, nome) per dispositivi con nome, non pseudo su un canale che possono
            essere aperti alla frequenza operativa di quel canale."""
            chan = "max_input_channels" if kind == "input" else "max_output_channels"
            found, seen = [], set()
            for idx, dev in enumerate(devices):
                name = (dev.get("name") or "").strip()
                if not name or _is_pseudo(name) or name in seen:
                    continue
                if dev.get(chan, 0) <= 0:
                    continue
                if api_filter is not None:
                    api = apis[dev["hostapi"]].lower() if dev.get("hostapi", -1) < len(apis) else ""
                    if api_filter not in api:
                        continue
                if not _usable(idx, kind):
                    continue
                seen.add(name)
                found.append((idx, name))
            return found

        # Ogni direzione seleziona la propria host API. Rappresentano problemi
        # completamente distinti — su Windows il microfono funziona su DirectSound mentre
        # gli altoparlanti operano solo su MME — e una singola scelta globale non può andar bene per entrambi.
        for kind in ("input", "output"):
            for api_filter in list(preferred) + [None]:
                found = _collect(api_filter, kind)
                if not found:
                    continue
                # Un probe per API per direzione, memorizzato in cache, su questo thread.
                if not _transport_works(found[0][0], kind, (api_filter, kind)):
                    continue
                _chosen_api[kind] = api_filter
                out[kind] = [_display_name(n, devices) for _i, n in found]
                break
            if out[kind]:
                print(f"[Audio] {kind}: using "
                      f"{_chosen_api[kind] or 'any host API'} "
                      f"({len(out[kind])} devices)")
        return out

    except Exception as e:
        print(f"[Audio] Device enumeration failed: {e}")
    return out


def prefetch() -> None:
    """Preriscalda la cache su un thread in background. Chiamato una sola volta all'avvio
    in modo che il cassetto delle impostazioni non paghi il costo dell'enumerazione sul thread Qt."""
    def _work():
        global _cache
        result = _query()
        with _cache_lock:
            _cache = result
        print(f"[Audio] {len(result['input'])} input / "
              f"{len(result['output'])} output devices found")
    threading.Thread(target=_work, daemon=True, name="audio-devices").start()


def list_devices(kind: str, refresh: bool = False) -> list[str]:
    """Nomi dei dispositivi per 'input' o 'output'. Ricorre a una query sincrona
    se il prefetch non è ancora terminato — la correttezza ha la precedenza sulla cache."""
    global _cache
    with _cache_lock:
        cached = None if refresh else _cache
    if cached is None:
        with _query_lock:
            with _cache_lock:
                cached = None if refresh else _cache
            if cached is None:
                cached = _query()
                with _cache_lock:
                    _cache = cached
    return list(cached.get(kind, []))


def resolve(name: str, kind: str):
    """Converte un nome di dispositivo salvato in un identificatore accettato da sounddevice.

    Restituisce None per "predefinito di sistema" — che è anche quanto restituito quando il
    dispositivo memorizzato non è più presente, poiché l'assenza di cuffie deve degradare verso gli
    altoparlanti integrati anziché causare un arresto anomalo all'avvio.

    I candidati vengono esaminati nello stesso ordine di host API usato dal selettore,
    così un nome scelto dall'elenco WASAPI si risolve nell'endpoint WASAPI. Senza tale ordine,
    un nome completo ripiegherebbe sulla copia troncata di MME per lo stesso dispositivo —
    funzionante, ma con il rischio che l'impostazione punti a un endpoint diverso da quello mostrato a schermo."""
    wanted = (name or "").strip()
    if not wanted or wanted == DEFAULT_LABEL:
        return None

    try:
        import platform
        import sounddevice as sd

        devices = list(sd.query_devices())
        try:
            apis = [a.get("name", "") for a in sd.query_hostapis()]
        except Exception:
            apis = []

        want_in  = (kind == "input")
        chan_key = "max_input_channels" if want_in else "max_output_channels"

        def _candidates(api_filter):
            for idx, dev in enumerate(devices):
                if dev.get(chan_key, 0) <= 0:
                    continue
                if api_filter is not None:
                    api = apis[dev["hostapi"]].lower() if dev.get("hostapi", -1) < len(apis) else ""
                    if api_filter not in api:
                        continue
                yield idx, (dev.get("name") or "").strip()

        # L'API stabilita dal selettore per questa direzione viene prima:
        # l'endpoint elencato deve essere quello aperto, altrimenti l'impostazione
        # assume un significato diverso rispetto a quanto indicato. list_devices()
        # la valorizza; chiamarla qui non comporta overhead a cache calda.
        list_devices(kind)
        chosen = _chosen_api.get(kind)
        orders = ([chosen] if chosen is not None else []) \
            + [a for a in _PREFERRED_APIS.get(platform.system(), ()) if a != chosen] \
            + [None]

        # Un candidato è valido solo se può essere aperto alla frequenza operativa di questo lato.
        # La corrispondenza per prefisso è fondamentale perché l'API che trasferisce l'audio non è
        # sempre quella con il nome integro: MME tronca i nomi a 31 caratteri mentre DirectSound
        # e WASAPI non lo fanno; il nome mostrato nel selettore può quindi essere più lungo
        # del nome dell'endpoint che viene effettivamente aperto.
        for api_filter in orders:
            partial = None
            for idx, dev_name in _candidates(api_filter):
                if dev_name == wanted:
                    if _usable(idx, kind):
                        return idx
                    continue
                if partial is None and (dev_name.startswith(wanted[:24])
                                        or wanted.startswith(dev_name[:24])):
                    if _usable(idx, kind):
                        partial = idx
            if partial is not None:
                return partial

        print(f"[Audio] Saved {kind} device '{wanted}' cannot be opened at "
              f"{_RATES.get(kind)} Hz on any host API — using system default")
        return None
    except Exception as e:
        print(f"[Audio] resolve({kind}) failed: {e} — using system default")
        return None

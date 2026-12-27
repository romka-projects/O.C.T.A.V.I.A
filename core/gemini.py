"""
Un unico punto in cui vengono eseguite le chiamate Gemini one-shot dell'assistente.

PERCHÉ ESISTE QUESTO MODULO
    La conversazione in tempo reale si basa sulla Live API e non è ciò di cui si
    occupa questo file. Tutto il resto — leggere uno screenshot, analizzare una pagina
    di voli, trasformare una richiesta in un comando shell, capire quale pulsante
    di WhatsApp risponde a una chiamata — era un `genai.Client(...)` separato creato nel
    punto di utilizzo, con il nome del modello scritto inline. Sedici file lo facevano,
    ventisei volte, e nessuno di essi impostava un timeout.

    Questa non è pulizia, sono tre problemi reali:

    NESSUN TIMEOUT. L'SDK per impostazione predefinita attende all'infinito.
    `gemini-flash-latest` ha trascorso un intero pomeriggio a restituire 504 DEADLINE_EXCEEDED,
    e ciascuna di quelle chiamate è diventata un blocco senza limite di tempo — misurato in
    dieci secondi di silenzio mentre il telefono squillava, e peggio altrove, perché
    non c'era nulla che interrompesse l'attesa.

    NESSUN FALLBACK. Un singolo alias hardcoded significava che quando quell'alias aveva problemi,
    la funzionalità spariva del tutto. Una scala di fallback non costa nulla quando il primo
    gradino funziona e salva la funzionalità quando non va.

    NESSUN SINGOLO PUNTO DI MODIFICA. Il rilascio di un nuovo modello significava modificare
    sedici file sperando di non dimenticarne alcuno.

IL MODELLO LIVE SVOLGE QUESTO COMPITO E GUIDA LA SCALA DI MODELLI
    Non la conversazione dell'utente — una sessione usa-e-getta separata per ciascuna chiamata,
    in modo che nulla di ciò che un plugin richiede venga mai ascoltato dalla persona al microfono.

    È in cima per via della quota. Questo è un assistente vocale; la Live API è la dipendenza
    di cui già dispone e attinge a un pool diverso rispetto ai modelli testuali. Nel tier gratuito
    è il pool TESTUALE che si esaurisce, e quando accade ogni chiamata secondaria fallisce e la
    funzionalità sottostante muore con essa. Mettere Live al primo posto evita che l'uso ordinario
    consumi il pool che tende a prosciugarsi.

    La risposta arriva tramite output_transcription, poiché questi modelli rifiutano
    response_modalities=["TEXT"] con un errore 1007 — possono solo parlare. Sembra fatale
    per l'output strutturato ma non lo è: la trascrizione è il testo del modello stesso di
    ciò che ha pronunciato, e ha restituito "Mamma ❤ clicca qui per info contatto",
    Python indentato all'interno di blocchi markdown e src/utils/helpers_v2.py carattere
    per carattere.

    Non può includere metadati di grounding, quindi la ricerca web con grounding rimane su REST.

LA SCALA, MISURATA
    Live, una sessione usa-e-getta:
        connessione                 0.24s
        JSON breve strutturato      1.7 - 2.8s
        2300 caratteri di codice    3.39s, non troncati
        tre sessioni concorrenti    tutte corrette, 4.77s tempo reale
    Modelli testuali REST, stesso prompt, stesso pomeriggio:
        gemini-2.5-flash-lite       0.76s   ...poi 429, quota esaurita
        gemini-2.5-flash            0.80s   ...poi 429
        gemini-flash-lite-latest    2.58s
        gemini-flash-latest         504, ogni volta
    Quindi REST è da due a quattro volte più veloce finché dura, e l'intero scopo
    della scala di modelli è che spesso non dura. I modelli REST specifici stanno dietro
    a Live; gli alias dinamici `-latest` stanno dietro a quelli, perché erano quelli
    con problemi temporanei.

    Laddove la risposta dipende solo da input stabile, viene memorizzata in cache e nessun
    pool viene toccato due volte: `plugins/_whatsapp_core.py` ne è l'esempio pratico — una
    richiesta per lingua di WhatsApp per l'intera durata dell'installazione.
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
import threading
from pathlib import Path

if getattr(sys, "frozen", False):
    _BASE = Path(sys.executable).parent
else:
    _BASE = Path(__file__).resolve().parent.parent

_KEY_FILE = _BASE / "config" / "api_keys.json"

# Scale di modelli, provate da sinistra a destra. Modifica un modello QUI e l'intera app seguirà.
FAST = "fast"      # classificazione rapida, estrazione, decisioni a riga singola
SMART = "smart"    # ragionamento, generazione, documenti lunghi, immagini
SEARCH = "search"  # ricerca con grounding — solo REST, vedi sotto

# Un gradino che significa "chiedi invece al modello Live", tramite una breve
# sessione usa-e-getta anziché le API REST testuali.
#
# PERCHÉ GUIDA LA SCALA
#     Questo è un assistente vocale: la Live API è la dipendenza che già possiede,
#     e attinge a un pool di quote DIVERSO rispetto ai modelli di testo. Nel livello
#     gratuito il pool di testo è quello che si esaurisce — un pomeriggio di uso normale
#     lo prosciuga e, quando succede, ciascuna di queste chiamate secondarie fallisce
#     e la funzionalità si interrompe. Il pool Live non ne risente.
#
# I SUOI COSTI, MISURATI
#     connessione                  0.24s
#     JSON breve strutturato       1.7 - 2.8s   (REST: 0.76s)
#     2300 caratteri di codice     3.39s, non troncati
#     tre sessioni concorrenti     tutte regolari, 4.77s tempo reale
#     Quindi è da due a quattro volte più lento di REST quando REST è disponibile, ed
#     infinitamente più veloce di REST quando REST ha esaurito la quota.
#
# COSA CONVIENE SAPERE
#     Questi modelli comunicano solo a voce — response_modalities=["TEXT"] viene rifiutato con un
#     errore 1007. La risposta ritorna tramite output_transcription, che sembrerebbe
#     poter alterare i formati strutturati. Non lo fa: è il testo del modello stesso
#     di ciò che ha pronunciato, e ha restituito intatti "Mamma ❤ clicca qui per info contatto",
#     Python indentato dentro blocchi markdown e src/utils/helpers_v2.py
#     carattere per carattere. Questo è ciò che rende la soluzione pienamente utilizzabile.
#
#     Ciò che non può trasmettere sono i metadati di grounding, quindi la ricerca web
#     con grounding resta su REST — vedi SEARCH.
LIVE = "live"

# Tutti i modelli raggiungibili con questa chiave, nell'ordine di tentativo. Un gradino che
# esaurisce la quota viene temporaneamente saltato e risponde il successivo — questo è
# l'intero obiettivo: un modello al giorno implica un solo limite giornaliero, una scala
# rappresenta la loro somma. Nomi verificati rispetto all'elenco dei modelli live anziché ipotizzati.
# L'ordine è misurato, non presunto. Cronometrato con questa chiave, a parità di prompt:
#     gemini-3.5-flash-lite      0.56s      gemini-2.5-flash        0.67s
#     gemini-3.1-flash-lite      0.60s      gemini-2.5-flash-lite   0.74s
#     gemini-flash-lite-latest   0.60s      gemini-3.5-flash        1.13s
#     gemini-3-flash-preview     504, dopo 14.7s di attesa
#     gemini-3.6-flash           504, dopo 12.0s
#     gemini-flash-latest        503 UNAVAILABLE
# I tre che falliscono rimangono in FONDO anziché venire rimossi: rappresentano
# quota reale quando sono operativi, e un gradino non disponibile viene messo in pausa dal
# cooldown dopo un solo tentativo invece di gravare su ogni chiamata.
_LADDERS = {
    FAST: (LIVE,
           "gemini-2.5-flash-lite", "gemini-3.5-flash-lite",
           "gemini-3.1-flash-lite", "gemini-flash-lite-latest",
           "gemini-2.5-flash", "gemini-3.5-flash",
           "gemini-3.6-flash", "gemini-3-flash-preview"),
    SMART: (LIVE,
            "gemini-2.5-flash", "gemini-3.5-flash",
            "gemini-2.5-flash-lite", "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite",
            "gemini-3.6-flash", "gemini-3-flash-preview", "gemini-flash-latest"),
    # La ricerca con grounding richiede response.candidates[...].grounding_metadata, che un
    # turno Live non genera. Solo REST, ed è dichiarato esplicitamente anziché restituire
    # silenziosamente una risposta priva delle relative fonti.
    SEARCH: ("gemini-2.5-flash", "gemini-3.5-flash", "gemini-2.5-flash-lite",
             "gemini-flash-latest"),
}

# Il modello principale della conversazione, e UN accurato fallback di riserva.
#
# Deliberatamente non una scala lunga. La quota Live non è quella che si esaurisce —
# lo sono i modelli di testo — e i modelli Live non sono intercambiabili come i modelli
# di testo: differiscono nei campi di configurazione supportati e nelle loro capacità,
# quindi scorrere un lungo elenco rischia di collegarsi a qualcosa che si comporta come
# un assistente differente. La chiave offre inoltre transcribe-live, live-translate e un
# modello di streaming per la robotica, nessuno dei quali è un assistente.
#
# Ce ne sono quindi due: quello corrente e il modello native-audio che questo assistente
# utilizzava in precedenza, noto per essere compatibile. Una discrepanza nella configurazione
# è già gestita — il loop di connessione rimuove il tuning e i campi proactive-audio e
# si riconnette quando il server li rifiuta.
LIVE_MODELS = (
    "models/gemini-3.1-flash-live-preview",
    "models/gemini-2.5-flash-native-audio-preview-12-2025",
)

# Il modello Live da usare per chiamate one-shot. main.py gestisce quello reale; questo è
# solo il fallback per quando il modulo viene importato senza di esso (test).
_LIVE_FALLBACK = "models/gemini-3.1-flash-live-preview"

# Numero massimo di sessioni Live one-shot simultanee consentite.
#
# LA CONVERSAZIONE DELL'UTENTE HA LA PRECEDENZA SU OGNI CHIAMATA SECONDARIA.
# Nulla qui può accedere al microfono o all'altoparlante — main.py dispone di esattamente un
# `.receive()` associato alla propria sessione, e l'audio raggiunge l'altoparlante solo
# attraverso quel singolo ciclo — una chiamata secondaria non può rispondere all'utente né
# sovrapporsi alla voce. Verificato con una sessione principale attiva: quattro chiamate secondarie
# avviate mentre era connesso hanno ricevuto ciascuna risposta, e la sessione principale ha risposto
# correttamente sia prima che dopo senza errori.
#
# Ciò che una chiamata secondaria PUÒ fare è occupare uno slot di sessione simultanea. Questo è
# l'unico modo in cui potrebbe ostacolare la conversazione, perciò è limitata, e una chiamata che non
# ottiene uno slot rapidamente non si accoda alle altre — passa al gradino REST, che è lo scopo
# della scala di fallback.
# Tre, dalle misurazioni effettuate: quattro chiamate secondarie più la conversazione hanno funzionato
# contemporaneamente senza problemi, quindi tre riserva alla conversazione uno slot di margine
# gestendo comunque qualsiasi picco generato dall'app — i tool call vengono eseguiti in sequenza
# e il loop dell'agente schermo è sequenziale.
_LIVE_SLOTS = threading.BoundedSemaphore(3)
_LIVE_SLOT_WAIT = 3.0

_ONE_SHOT_SYSTEM = (
    "You are a data-processing function, not an assistant and not in a "
    "conversation. There is no person listening to you. Produce exactly the "
    "output the request asks for and nothing else: no greeting, no "
    "acknowledgement, no 'Understood', no explanation, no closing remark, no "
    "restating of the question. If the request asks for JSON, emit only the "
    "JSON. If it asks for code, emit only the code. If it asks for one word, "
    "emit that one word. Preserve the exact spelling, punctuation, capitals "
    "and whitespace of anything you are asked to copy or return."
)

# Millisecondi. Non è una preferenza: l'API rifiuta qualsiasi valore inferiore a dieci secondi
# con "Minimum allowed deadline is 10s", quindi questo è il limite più restrittivo che accetta.
# I chiamanti con operazioni lunghe (un documento intero, un'immagine grande) passano un valore maggiore.
DEFAULT_TIMEOUT_MS = 10_000
MIN_TIMEOUT_MS = 10_000

_key_lock = threading.Lock()
_cached_key: str | None = None

# Un gradino che ha risposto 429 ha esaurito la quota, e nel tier gratuito rimarrà
# in questo stato per un po'. Riprovarlo a ogni singola chiamata genera un ritardo inutile
# prima di ogni richiesta dell'assistente — misurato con questa chiave, il livello
# lite restituiva 429 continuamente, quindi ogni chiamata ne pagava il costo prima di
# raggiungere il modello in grado di rispondere. Ricordarlo per qualche minuto
# trasforma la scala da un costo a un risparmio.
_COOLDOWN_SECONDS = 300
# Un modello che non esiste, o che questa chiave non può usare, non tornerà disponibile
# in cinque minuti. Riprovarlo a ogni chiamata comporterebbe un round-trip sprecato prima
# di qualsiasi attività dell'assistente, perciò viene accantonato per l'intera sessione.
_GONE_SECONDS = 6 * 60 * 60
# Sovraccarico o scadenza del timeout. Di solito è un problema passeggero, quindi un'attesa più breve rispetto a "gone" —
# ma sufficientemente lunga da pagare l'attesa di quattordici secondi una sola volta e non ripetutamente.
_UNAVAILABLE_SECONDS = 30 * 60
_cooldown: dict[str, float] = {}
_cool_lock = threading.Lock()


def _cool(model: str, seconds: float = _COOLDOWN_SECONDS) -> None:
    with _cool_lock:
        _cooldown[model] = time.monotonic() + seconds


def is_quota_error(err: str) -> bool:
    return "429" in err or "RESOURCE_EXHAUSTED" in err


def is_unavailable_error(err: str) -> bool:
    """Il modello è attivo ma non risponde — sovraccarico o scadenza del termine (deadline).

    Merita un caso dedicato per via del suo costo: un errore 504 da uno di questi ha impiegato
    quattordici secondi prima di arrivare. Riprovare a ogni chiamata imporrebbe tale attesa a
    qualsiasi operazione dell'assistente, perciò un gradino che va in timeout viene messo a riposo
    come uno esaurito — per minor tempo, trattandosi solitamente di una condizione temporanea.
    """
    low = err.lower()
    return ("503" in err or "504" in err
            or "unavailable" in low or "deadline_exceeded" in low)


def is_gone_error(err: str) -> bool:
    """Il modello non esiste, oppure non è accessibile per la nostra chiave — un caso diverso da sovraccarico."""
    low = err.lower()
    return ("404" in err or "not found" in low or "is not supported" in low
            or "permission" in low or "403" in err)


def live_model() -> str:
    """Il modello Live con cui iniziare la conversazione: il primo gradino che non è
    in pausa. Se tutti i modelli sono in pausa, la scala viene comunque percorsa dall'inizio —
    rifiutarsi del tutto di connettersi non è mai la scelta migliore."""
    for m in LIVE_MODELS:
        if not _cooling(m):
            return m
    return LIVE_MODELS[0]


def note_live_failure(model: str, err: str) -> bool:
    """Registra il motivo per cui un modello Live ha fallito. True se vale la pena tentare il successivo.

    Solo il superamento della quota e i problemi di disponibilità fanno avanzare la scala. Una chiave API
    errata o una caduta della rete non dipendono dal modello, e scorrere la scala per questi
    motivi proverebbe ogni modello scontrandosi quattro volte con il medesimo ostacolo.
    """
    if is_quota_error(err):
        _cool(model, _COOLDOWN_SECONDS)
        print(f"[Gemini] Live model {model} is out of quota — "
              f"switching for {_COOLDOWN_SECONDS // 60} minutes.")
        return True
    if is_gone_error(err):
        _cool(model, _GONE_SECONDS)
        print(f"[Gemini] Live model {model} is unavailable to this key — "
              f"setting it aside.")
        return True
    return False


def _cooling(model: str) -> bool:
    with _cool_lock:
        until = _cooldown.get(model, 0.0)
        if until and time.monotonic() < until:
            return True
        _cooldown.pop(model, None)
        return False


def api_key(refresh: bool = False) -> str:
    """La chiave Gemini da `config/secrets.json` (con fallback legacy `api_keys.json`)."""
    global _cached_key
    with _key_lock:
        if _cached_key is not None and not refresh:
            return _cached_key
        try:
            from memory.config_manager import get_gemini_key
            _cached_key = str(get_gemini_key() or "")
            if _cached_key:
                return _cached_key
        except Exception:
            pass
        try:
            data = json.loads(_KEY_FILE.read_text(encoding="utf-8"))
            _cached_key = str(data.get("gemini_api_key") or "")
        except Exception:
            _cached_key = ""
        return _cached_key


_client_lock = threading.Lock()
_client_cache: dict[tuple[str, int], object] = {}


def client(timeout_ms: int = DEFAULT_TIMEOUT_MS, key: str = ""):
    """Restituisce un genai.Client persistente (riuso pool HTTP/TLS) per `(key, timeout_ms)`.
    Solleva un'eccezione in assenza di chiave."""
    from google import genai
    from google.genai import types as gtypes

    key = key or api_key()
    if not key:
        raise RuntimeError("no Gemini API key is configured")
    eff_timeout = max(10_000, int(timeout_ms))
    cache_key = (key, eff_timeout)
    with _client_lock:
        cached = _client_cache.get(cache_key)
        if cached is not None:
            return cached
        if len(_client_cache) >= 8:
            _client_cache.clear()
        inst = genai.Client(
            api_key=key,
            http_options=gtypes.HttpOptions(timeout=eff_timeout),
        )
        _client_cache[cache_key] = inst
        return inst


class _Reply:
    """L'oggetto restituito da un turno Live, strutturato come il `.text` della risposta REST
    in modo che tutti i punti di chiamata esistenti continuino a funzionare invariati."""

    __slots__ = ("text",)

    def __init__(self, text: str):
        self.text = text


def _live_model() -> str:
    """Usa il modello Live attivo selezionato da live_model() rispettando il cooldown."""
    try:
        return live_model() or _LIVE_FALLBACK
    except Exception:
        return _LIVE_FALLBACK


def _to_live_parts(contents) -> list:
    """REST `contents` -> Live `parts`. Accetta una stringa semplice, un elenco di
    stringhe e gli oggetti Part dell'SDK (con cui vengono passate tutte le immagini
    qui), essendo queste le tre forme effettivamente utilizzate dai punti di chiamata."""
    import base64

    items = contents if isinstance(contents, (list, tuple)) else [contents]
    parts = []
    for item in items:
        if isinstance(item, str):
            parts.append({"text": item})
            continue
        blob = getattr(item, "inline_data", None)
        if blob is not None:
            data = getattr(blob, "data", None)
            mime = getattr(blob, "mime_type", None) or "application/octet-stream"
            if isinstance(data, bytes):
                data = base64.b64encode(data).decode("ascii")
            parts.append({"inline_data": {"mime_type": mime, "data": data}})
            continue
        txt = getattr(item, "text", None)
        if txt:
            parts.append({"text": txt})
            continue
        if isinstance(item, dict):
            parts.append(item)
    return parts


async def _live_turn(parts: list, system: str, key: str, timeout_s: float) -> str:
    from google import genai
    from google.genai import types as gtypes

    cl = genai.Client(api_key=key, http_options={"api_version": "v1beta"})
    # Silenzia il carattere persona del modello, altrimenti risponde anziché eseguire.
    #
    # Sono modelli conversazionali e si comportano come tali: alla richiesta "Rispondi con
    # una sola parola: ok", un turno Live ha risposto "Ricevuto." — trattando l'istruzione
    # come qualcosa da confermare anziché da eseguire. I modelli REST non lo fanno, poiché
    # non sono stati istruiti a conversare. Ogni chiamata tramite questo modulo richiede un valore,
    # non una risposta, quindi alla sessione viene indicato il suo ruolo prima di assegnarle il compito.
    kwargs = {
        "response_modalities": ["AUDIO"],
        "output_audio_transcription": {},
        "system_instruction": _ONE_SHOT_SYSTEM + (f"\n\n{system}" if system else ""),
    }

    cm = cl.aio.live.connect(model=_live_model(),
                             config=gtypes.LiveConnectConfig(**kwargs))
    session = await asyncio.wait_for(cm.__aenter__(), 30)
    try:
        await session.send_client_content(
            turns={"role": "user", "parts": parts}, turn_complete=True)
        chunks: list[str] = []

        async def drain():
            async for resp in session.receive():
                sc = getattr(resp, "server_content", None)
                if sc and sc.output_transcription and sc.output_transcription.text:
                    chunks.append(sc.output_transcription.text)

        await asyncio.wait_for(drain(), timeout=timeout_s)
        # La trascrizione può seguire il turno audio con un leggero ritardo; un breve secondo
        # drain evita che la risposta venga interrotta a metà token. chat_takeover è stato sviluppato
        # nello stesso modo e per la stessa ragione.
        try:
            await asyncio.wait_for(drain(), timeout=1.5)
        except asyncio.TimeoutError:
            pass
        return "".join(chunks).strip()
    finally:
        try:
            await cm.__aexit__(None, None, None)
        except Exception:
            pass


def _live_call(contents, config, timeout_ms: int, key: str):
    """Una sessione Live usa-e-getta, eseguita sul proprio loop in un thread dedicato.

    Un thread dedicato anziché asyncio.run() su quello del chiamante: queste chiamate vengono
    invocate dai thread degli esecutori dei plugin, dai thread di lavoro della UI e dal loop
    degli eventi di main.py, e invocare asyncio.run() in un thread che possiede già un loop
    attivo genera eccezione. Un thread proprio non ha conflitti di loop, da qualunque punto provenga la chiamata.

    La riconnessione richiede 0.24s, quindi nulla viene mantenuto attivo tra le chiamate — nessun
    limite di durata della sessione da gestire, nessun GoAway da intercettare, nessuno stato condiviso.
    """
    system = ""
    if config is not None:
        system = getattr(config, "system_instruction", None) or \
            (config.get("system_instruction") if isinstance(config, dict) else "") or ""

    parts = _to_live_parts(contents)
    if not parts:
        return None

    if not _LIVE_SLOTS.acquire(timeout=_LIVE_SLOT_WAIT):
        # Tutti gli slot sono occupati. Non attendere oltre: ricadere su REST costa meno
        # che trattenere una sessione di cui la conversazione dell'utente potrebbe avere bisogno.
        raise RuntimeError("no free Live slot — leaving them for the conversation")

    box: dict = {}

    def runner():
        try:
            box["text"] = asyncio.run(
                _live_turn(parts, str(system), key, max(10.0, timeout_ms / 1000.0)))
        except BaseException as e:                     # noqa: BLE001
            box["error"] = e
        finally:
            # Rilascia lo slot SOLO quando la connessione WebSocket è effettivamente terminata
            _LIVE_SLOTS.release()

    th = threading.Thread(target=runner, daemon=True, name="gemini-live-oneshot")
    try:
        th.start()
    except Exception:
        _LIVE_SLOTS.release()
        raise
    th.join(timeout=max(15.0, timeout_ms / 1000.0 + 20.0))
    if th.is_alive():
        raise TimeoutError("Gemini Live one-shot call timed out")
    if "error" in box:
        raise box["error"]
    text = box.get("text")
    return _Reply(text) if text else None


def _contents_preview(contents) -> str:
    """Estrae una breve anteprima testuale da `contents` senza includere payload binari."""
    if isinstance(contents, str):
        return contents.strip()[:120]
    if isinstance(contents, (list, tuple)):
        parts: list[str] = []
        for item in contents:
            if isinstance(item, str) and item.strip():
                parts.append(item.strip())
            else:
                txt = getattr(item, "text", None)
                if isinstance(txt, str) and txt.strip():
                    parts.append(txt.strip())
            if sum(len(p) for p in parts) >= 120:
                break
        return " ".join(parts)[:120]
    txt = getattr(contents, "text", None)
    if isinstance(txt, str):
        return txt.strip()[:120]
    return ""


def _contents_to_prompt_text(contents) -> str:
    """Estrae l'intero prompt testuale da `contents` per il fallback locale su Ollama."""
    if isinstance(contents, str):
        return contents.strip()
    if isinstance(contents, (list, tuple)):
        parts: list[str] = []
        for item in contents:
            if isinstance(item, str) and item.strip():
                parts.append(item.strip())
            elif isinstance(item, dict) and isinstance(item.get("text"), str) and item["text"].strip():
                parts.append(item["text"].strip())
            else:
                txt = getattr(item, "text", None)
                if isinstance(txt, str) and txt.strip():
                    parts.append(txt.strip())
        return "\n".join(parts).strip()
    txt = getattr(contents, "text", None)
    if isinstance(txt, str):
        return txt.strip()
    return ""


def _extract_system_prompt(config) -> str:
    if config is None:
        return ""
    if isinstance(config, dict):
        return str(config.get("system_instruction") or "").strip()
    return str(getattr(config, "system_instruction", None) or "").strip()


def _is_offline_mode() -> bool:
    try:
        from core.model_router import model_router
        if model_router.offline_mode:
            return True
    except Exception:
        pass
    try:
        from memory.config_manager import get_offline_mode
        return bool(get_offline_mode())
    except Exception:
        return False


def _try_ollama_fallback(contents, config, timeout_ms: int, trace_ctx: dict) -> _Reply | None:
    """Tenta il fallback automatico su Ollama locale registrando latenza, token e modello usato."""
    prompt_text = _contents_to_prompt_text(contents)
    if not prompt_text:
        return None

    from core.model_router import model_router
    from core.trace_recorder import trace_recorder

    eff_model = model_router.ollama_model
    eff_url = model_router.ollama_url
    try:
        from memory.config_manager import (
            DEFAULT_OLLAMA_MODEL,
            DEFAULT_OLLAMA_URL,
            get_ollama_model,
            get_ollama_url,
        )
        cfg_model = get_ollama_model()
        if eff_model == DEFAULT_OLLAMA_MODEL and cfg_model:
            eff_model = cfg_model
        cfg_url = get_ollama_url()
        if eff_url == DEFAULT_OLLAMA_URL and cfg_url:
            eff_url = cfg_url
    except Exception:
        pass

    sys_prompt = _extract_system_prompt(config) or None
    llm_t0 = time.perf_counter()
    try:
        resp_text, t_in, t_out = model_router.call_ollama_with_usage(
            prompt=prompt_text,
            system_prompt=sys_prompt,
            model=eff_model,
            url=eff_url,
            timeout_sec=max(10.0, timeout_ms / 1000.0),
        )
        if resp_text:
            llm_ms = (time.perf_counter() - llm_t0) * 1000.0
            trace_recorder.finish_trace(
                trace_ctx,
                model=f"ollama:{eff_model}",
                llm_ms=llm_ms,
                tokens_in=t_in,
                tokens_out=t_out,
                estimated_cost_usd=0.0,
                status="ok",
            )
            return _Reply(resp_text)
    except Exception as ollama_err:
        print(f"[ModelRouter] Fallback Ollama fallito ({eff_model} @ {eff_url}): {ollama_err}")
    return None


def call(contents, tier: str = FAST, config=None,
         timeout_ms: int = DEFAULT_TIMEOUT_MS, key: str = ""):
    """Esegue una generazione, percorrendo la scala finché un modello non risponde.

    Restituisce l'oggetto di risposta dell'SDK, in modo che i chiamanti che necessitano di informazioni
    ulteriori rispetto al testo — metadati di grounding, candidati, utilizzo — possano ottenerle.
    In modalità offline o se tutti i modelli Gemini falliscono, tenta il fallback automatico su Ollama locale.
    Restituisce None se anche il fallback fallisce.
    """
    from core.data_boundary import data_boundary
    from core.trace_recorder import extract_usage_tokens, trace_recorder

    # `tier` è normalmente FAST o SMART. Qualsiasi altro valore viene interpretato come nome
    # esplicito del modello — screen_agent consente all'utente di selezionarne uno nelle impostazioni — e
    # viene provato per primo, seguito dalla scala di ragionamento. In questo modo la scelta dell'utente
    # viene rispettata, e una scelta che subisce un disservizio degrada comunque verso un'alternativa
    # funzionante anziché verso il nulla.
    ladder = _LADDERS.get(tier)
    if ladder is None:
        ladder = (tier,) + tuple(m for m in _LADDERS[SMART] if m != tier)

    resolved_key = key or api_key()
    safe_preview = data_boundary.scan_and_redact(_contents_preview(contents)).sanitized_text
    trace_ctx = trace_recorder.start_trace(safe_preview, model=str(tier))

    if _is_offline_mode():
        print("[ModelRouter] Modalità offline attiva — routing diretto su Ollama locale.")
        fallback_reply = _try_ollama_fallback(contents, config, timeout_ms, trace_ctx)
        if fallback_reply is not None:
            return fallback_reply
        trace_recorder.finish_trace(
            trace_ctx,
            model="ollama",
            status="error",
            error="offline_mode: Ollama non raggiungibile",
        )
        return None

    if not resolved_key:
        print("[Gemini] no Gemini API key is configured — tentativo fallback su Ollama locale.")
        fallback_reply = _try_ollama_fallback(contents, config, timeout_ms, trace_ctx)
        if fallback_reply is not None:
            return fallback_reply
        trace_recorder.finish_trace(
            trace_ctx,
            model=str(tier),
            status="error",
            error="no Gemini API key configured and Ollama unavailable",
        )
        return None

    last_model = str(tier)
    last_error = "all models failed"

    cloud_contents, boundary_findings = data_boundary.redact_contents(contents)
    if boundary_findings:
        print(f"[DataBoundary] Mascherati segreti prima di Gemini cloud: {', '.join(boundary_findings)}")

    cl = None
    tried = [m for m in ladder if not _cooling(m)] or list(ladder)
    # In call_stream() i modelli REST precedono LIVE per garantire vero streaming token-by-token
    ordered = [m for m in tried if m != LIVE] + ([LIVE] if LIVE in tried else [])
    for model in ordered:
        llm_t0 = time.perf_counter()
        last_model = _live_model() if model == LIVE else str(model)
        try:
            if model == LIVE:
                reply = _live_call(cloud_contents, config, timeout_ms, resolved_key)
                if reply is not None:
                    llm_ms = (time.perf_counter() - llm_t0) * 1000.0
                    trace_recorder.finish_trace(
                        trace_ctx,
                        model=last_model,
                        llm_ms=llm_ms,
                        status="ok",
                    )
                    return reply
                raise RuntimeError("the Live turn came back empty")
            if cl is None:
                cl = client(timeout_ms=timeout_ms, key=resolved_key)
            kwargs = {"model": model, "contents": cloud_contents}
            if config is not None:
                kwargs["config"] = config
            resp = cl.models.generate_content(**kwargs)
            llm_ms = (time.perf_counter() - llm_t0) * 1000.0
            t_in, t_out = extract_usage_tokens(resp)
            trace_recorder.finish_trace(
                trace_ctx,
                model=last_model,
                llm_ms=llm_ms,
                tokens_in=t_in,
                tokens_out=t_out,
                status="ok",
            )
            return resp
        except Exception as e:
            msg = str(e)
            last_error = f"{type(e).__name__}: {msg[:180]}"
            if is_quota_error(msg):
                _cool(model)
                print(f"[Gemini] {model}: out of quota — skipping it for "
                      f"{_COOLDOWN_SECONDS // 60} minutes")
            elif is_gone_error(msg):
                _cool(model, _GONE_SECONDS)
                print(f"[Gemini] {model}: unavailable to this key — set aside")
            elif is_unavailable_error(msg):
                _cool(model, _UNAVAILABLE_SECONDS)
                print(f"[Gemini] {model}: not answering — resting it for "
                      f"{_UNAVAILABLE_SECONDS // 60} minutes")
            else:
                print(f"[Gemini] {model}: {type(e).__name__}: {msg[:140]}")

    # Tutti i modelli Gemini hanno fallito: fallback automatico su Ollama locale
    print(f"[ModelRouter] Gemini non disponibile ({last_error}). Tentativo fallback su Ollama...")
    fallback_reply = _try_ollama_fallback(contents, config, timeout_ms, trace_ctx)
    if fallback_reply is not None:
        return fallback_reply

    trace_recorder.finish_trace(
        trace_ctx,
        model=last_model,
        status="error",
        error=last_error,
    )
    return None


def text(contents, tier: str = FAST, config=None,
         timeout_ms: int = DEFAULT_TIMEOUT_MS, key: str = "", default: str = "") -> str:
    """`call`, ridotto al solo testo di risposta. Restituisce `default` se nessun modello ha risposto."""
    resp = call(contents, tier=tier, config=config,
                timeout_ms=timeout_ms, key=key)
    if resp is None:
        return default
    return (getattr(resp, "text", None) or "").strip() or default


def call_gemini_json(contents, schema=None, tier: str = SMART,
                     timeout_ms: int = DEFAULT_TIMEOUT_MS, key: str = "", default: str = "{}") -> str:
    """Esegue una chiamata al ladder Gemini richiedendo un output JSON conforme a uno schema (dict, Pydantic o stringa).
    Restituisce la stringa JSON grezza pulita da eventuali blocchi markdown, pronta per Pydantic model_validate_json.
    """
    full_prompt = contents
    if schema is not None:
        if isinstance(schema, dict):
            schema_repr = json.dumps(schema, indent=2, ensure_ascii=False)
        else:
            schema_repr = str(schema)
        full_prompt = (
            f"{contents}\n\n"
            f"Schema JSON obbligatorio di conformità:\n```json\n{schema_repr}\n```\n"
            f"REGOLE CRITICHE:\n"
            f"1. Restituisci ESCLUSIVAMENTE un singolo oggetto JSON valido conforme allo schema.\n"
            f"2. Nessun testo introduttivo, nessun commento né conclusioni discorsive all'esterno del JSON.\n"
            f"3. Tutti i campi testuali devono essere in lingua italiana.\n"
        )
    raw = text(full_prompt, tier=tier, timeout_ms=timeout_ms, key=key)
    if not raw:
        return default
    clean = raw.strip()
    if "```" in clean:
        parts = clean.split("```")
        for p in parts:
            p_strip = p.strip()
            if p_strip.startswith("json"):
                p_strip = p_strip[4:].strip()
            if "{" in p_strip and "}" in p_strip:
                clean = p_strip
                break
    if "{" in clean and "}" in clean:
        clean = clean[clean.find("{"): clean.rfind("}") + 1]
    return clean


class SentenceChunker:
    """
    Riconoscitore reattivo a livello di frase per lo streaming LLM -> TTS.
    Intercetta la punteggiatura terminale (., ?, !, \n) preservando abbreviazioni
    e numeri per inviare istantaneamente chunk completi alla sintesi vocale.
    """
    TERMINATORS = {".", "?", "!", "\n"}
    MIN_CHUNK_LENGTH = 12

    def __init__(self):
        self._buffer = []

    def feed(self, text_token: str) -> list[str]:
        """Aggiunge un frammento testuale ed emette le frasi complete rilevate."""
        if not text_token:
            return []

        chunks_out = []
        for char in text_token:
            self._buffer.append(char)
            if char in self.TERMINATORS:
                current_str = "".join(self._buffer)
                # Verifica che non sia un'abbreviazione banale o numero decimale
                stripped = current_str.strip()
                if len(stripped) >= self.MIN_CHUNK_LENGTH:
                    # Non troncare se è un numero es. 3.14 o abbreviazione 'es.'
                    if char == "." and len(self._buffer) >= 2 and self._buffer[-2].isdigit():
                        continue
                    chunks_out.append(stripped)
                    self._buffer.clear()
        return chunks_out

    def flush(self) -> str | None:
        """Svuota il buffer residuo alla fine dello streaming."""
        if not self._buffer:
            return None
        rem = "".join(self._buffer).strip()
        self._buffer.clear()
        return rem if rem else None

    @classmethod
    def split(cls, text: str) -> list[str]:
        """Divide un testo monolitico in una sequenza ottimizzata di frasi per Edge-TTS."""
        if not text:
            return []
        import re
        # Separa su punteggiatura terminale seguita da spazio/newline, preservando numeri decimali
        raw_parts = re.split(r'(?<!\d)(?<=[.?!])(?:\s+|\n+)', text.strip())
        sentences = [p.strip() for p in raw_parts if p.strip()]
        return sentences if sentences else [text.strip()]


def call_stream(contents, tier: str = FAST, config=None,
                timeout_ms: int = DEFAULT_TIMEOUT_MS, key: str = ""):
    """
    Esegue una generazione in streaming dal modello Gemini, percorrendo il ladder.
    Effettua yield dei chunk di testo generati in tempo reale per abbattere il TTFA.
    """
    from core.data_boundary import data_boundary
    from core.trace_recorder import extract_usage_tokens, trace_recorder

    ladder = _LADDERS.get(tier)
    if ladder is None:
        ladder = (tier,) + tuple(m for m in _LADDERS[SMART] if m != tier)

    resolved_key = key or api_key()
    safe_preview = data_boundary.scan_and_redact(_contents_preview(contents)).sanitized_text
    trace_ctx = trace_recorder.start_trace(safe_preview, model=str(tier))

    if _is_offline_mode() or not resolved_key:
        fallback_reply = _try_ollama_fallback(contents, config, timeout_ms, trace_ctx)
        if fallback_reply is not None and fallback_reply.text:
            yield fallback_reply.text
            return
        trace_recorder.finish_trace(
            trace_ctx,
            model="ollama" if _is_offline_mode() else str(tier),
            status="error",
            error="offline_mode or missing key and Ollama unavailable",
        )
        return

    cloud_contents, boundary_findings = data_boundary.redact_contents(contents)
    if boundary_findings:
        print(f"[DataBoundary] Mascherati segreti prima di Gemini stream: {', '.join(boundary_findings)}")

    cl = None
    tried = [m for m in ladder if not _cooling(m)] or list(ladder)
    # In call_stream() i modelli REST precedono LIVE per garantire vero streaming token-by-token
    ordered = [m for m in tried if m != LIVE] + ([LIVE] if LIVE in tried else [])
    last_model = str(tier)
    last_error = "all models failed"

    for model in ordered:
        llm_t0 = time.perf_counter()
        last_model = _live_model() if model == LIVE else str(model)
        try:
            if model == LIVE:
                # Per il Live, fallback a text (che registra già la propria traccia)
                txt = text(cloud_contents, tier=tier, config=config, timeout_ms=timeout_ms, key=resolved_key)
                if txt:
                    yield txt
                return
            if cl is None:
                cl = client(timeout_ms=timeout_ms, key=resolved_key)
            kwargs = {"model": model, "contents": cloud_contents}
            if config is not None:
                kwargs["config"] = config
            stream_iter = cl.models.generate_content_stream(**kwargs)
            t_in = 0
            t_out = 0
            for chunk in stream_iter:
                c_in, c_out = extract_usage_tokens(chunk)
                if c_in:
                    t_in = c_in
                if c_out:
                    t_out = c_out
                txt = getattr(chunk, "text", None)
                if txt:
                    yield txt
            llm_ms = (time.perf_counter() - llm_t0) * 1000.0
            trace_recorder.finish_trace(
                trace_ctx,
                model=last_model,
                llm_ms=llm_ms,
                tokens_in=t_in,
                tokens_out=t_out,
                status="ok",
            )
            return
        except Exception as e:
            msg = str(e)
            last_error = f"{type(e).__name__}: {msg[:180]}"
            if is_quota_error(msg):
                _cool(model)
            elif is_gone_error(msg):
                _cool(model, _GONE_SECONDS)
            elif is_unavailable_error(msg):
                _cool(model, _UNAVAILABLE_SECONDS)
            else:
                print(f"[Gemini Stream] {model}: {type(e).__name__}: {msg[:140]}")

    fallback_reply = _try_ollama_fallback(contents, config, timeout_ms, trace_ctx)
    if fallback_reply is not None and fallback_reply.text:
        yield fallback_reply.text
        return

    trace_recorder.finish_trace(
        trace_ctx,
        model=last_model,
        status="error",
        error=last_error,
    )


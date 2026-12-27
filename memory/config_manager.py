import copy
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from threading import RLock
_config_lock = RLock()
_atomic_io_lock = RLock()
_cached_config: dict | None = None
_cached_config_sig: tuple | None = None

_SECRET_EXACT_KEYS: frozenset[str] = frozenset({
    "gemini_api_key",
    "dashboard_pin",
    "remote_pin",
    "pin_hash",
    "device_tokens",
})
_SECRET_SUFFIXES: tuple[str, ...] = ("_api_key", "_secret", "_token", "_pin", "_password")


def is_secret_key(key: str) -> bool:
    """Restituisce True se la chiave appartiene a `config/secrets.json` (mai esposta nei `.bak`)."""
    low = str(key or "").strip().lower()
    return low in _SECRET_EXACT_KEYS or low.endswith(_SECRET_SUFFIXES)


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent

    return Path(__file__).resolve().parent.parent

BASE_DIR     = get_base_dir()
CONFIG_DIR   = BASE_DIR / "config"
CONFIG_FILE  = CONFIG_DIR / "api_keys.json"     # percorso legacy compatibile
SECRETS_FILE = CONFIG_DIR / "secrets.json"
PREFS_FILE   = CONFIG_DIR / "preferences.json"


def _secrets_path() -> Path:
    """Deriva `secrets.json` dalla directory attiva di `CONFIG_FILE` (preserva isolamento tmp_path nei test)."""
    return CONFIG_FILE.parent / "secrets.json"


def _prefs_path() -> Path:
    """Deriva `preferences.json` dalla directory attiva di `CONFIG_FILE` (preserva isolamento tmp_path nei test)."""
    return CONFIG_FILE.parent / "preferences.json"


def _config_files_signature() -> tuple:
    sig = []
    for p in (_secrets_path(), _prefs_path(), CONFIG_FILE):
        try:
            st = p.stat()
            sig.append((str(p), st.st_mtime_ns, st.st_size))
        except OSError:
            sig.append((str(p), 0, 0))
    return tuple(sig)


def config_exists() -> bool:
    return _secrets_path().exists() or _prefs_path().exists() or CONFIG_FILE.exists()


def ensure_config_dir() -> None:
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)

    except Exception as e:
        print(f"⚠️ Warning: Could not create config dir {CONFIG_DIR}: {e}")


def save_json_atomic(file_path: Path, data: dict | list, indent: int | None = 4, backup: bool = True) -> bool:
    """Scrive un dict o list in un file JSON in modo atomico e thread-safe usando un file temporaneo univoco + fsync."""
    if not isinstance(data, (dict, list)):
        return False
    tmp_path: Path | None = None
    with _atomic_io_lock:
        try:
            file_path = Path(file_path)
            file_path.parent.mkdir(parents=True, exist_ok=True)
            if indent is None:
                content = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
            else:
                content = json.dumps(data, indent=indent, ensure_ascii=False)
            fd, raw_tmp = tempfile.mkstemp(
                dir=str(file_path.parent),
                prefix=f".{file_path.name}.",
                suffix=".tmp",
            )
            tmp_path = Path(raw_tmp)
            with os.fdopen(fd, "w", encoding="utf-8") as fp:
                fp.write(content)
                fp.flush()
                try:
                    os.fsync(fp.fileno())
                except OSError:
                    pass
            if backup and file_path.exists():
                bak_path = file_path.with_suffix(".bak")
                try:
                    shutil.copy2(file_path, bak_path)
                except Exception:
                    pass
            for attempt in range(4):
                try:
                    os.replace(tmp_path, file_path)
                    tmp_path = None
                    return True
                except OSError:
                    if attempt == 3:
                        raise
                    time.sleep(0.04)
            return False
        except Exception as e:
            print(f"❌ Failed to write {file_path} atomically: {e}")
            return False
        finally:
            if tmp_path is not None and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except Exception:
                    pass


def _split_config(data: dict) -> tuple[dict, dict]:
    """Separa un dizionario di configurazione in `(secrets_dict, prefs_dict)`."""
    secrets_dict: dict = {}
    prefs_dict: dict = {}
    for k, v in data.items():
        if is_secret_key(k):
            secrets_dict[k] = v
        else:
            prefs_dict[k] = v
    return secrets_dict, prefs_dict


def _read_json_dict(path: Path, *, allow_bak: bool = False) -> dict:
    candidates = [path]
    if allow_bak:
        candidates.append(path.with_suffix(".bak"))
    for cand in candidates:
        if cand.exists():
            try:
                loaded = json.loads(cand.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    return loaded
            except Exception:
                continue
    return {}


def _write_config_atomic(data: dict, *, changed_keys: set[str] | None = None) -> None:
    """
    Salva in modo atomico separando:
    - `secrets.json` (senza `.bak` per non esporre chiavi/PIN in file di backup)
    - `preferences.json` (con `.bak` per posizione widget, tema, FX)
    Quando cambiano solo preferenze, `secrets.json` non viene nemmeno toccato.
    """
    global _cached_config, _cached_config_sig
    if not isinstance(data, dict):
        return
    ensure_config_dir()
    with _config_lock:
        secrets_data, prefs_data = _split_config(data)
        sec_path = _secrets_path()
        pref_path = _prefs_path()

        write_secrets = (
            changed_keys is None
            or any(is_secret_key(k) for k in changed_keys)
            or (bool(secrets_data) and not sec_path.exists())
        )
        write_prefs = (
            changed_keys is None
            or any(not is_secret_key(k) for k in changed_keys)
            or (bool(prefs_data) and not pref_path.exists())
        )

        if write_secrets and (secrets_data or sec_path.exists()):
            save_json_atomic(sec_path, secrets_data, indent=4, backup=False)
            # Retrocompatibilità: se il file legacy api_keys.json esiste già, aggiorna i segreti senza .bak
            if CONFIG_FILE.exists():
                legacy_existing = _read_json_dict(CONFIG_FILE, allow_bak=False)
                legacy_existing.update(secrets_data)
                save_json_atomic(CONFIG_FILE, legacy_existing, indent=4, backup=False)

        if write_prefs:
            save_json_atomic(pref_path, prefs_data, indent=4, backup=True)

        _cached_config = copy.deepcopy(data)
        _cached_config_sig = _config_files_signature()


def update_config_atomic(updates: dict) -> dict:
    """Aggiorna atomicamente una o più chiavi sotto _config_lock instradando segreti e preferenze."""
    if not isinstance(updates, dict):
        return load_api_keys()
    with _config_lock:
        data = load_api_keys()
        data.update(updates)
        _write_config_atomic(data, changed_keys=set(updates.keys()))
        return copy.deepcopy(data)


def load_secrets() -> dict:
    """Legge le sole chiavi segrete (API key, PIN, token) da `secrets.json` (con fallback legacy)."""
    sec, _ = _split_config(load_api_keys())
    return sec


def load_preferences() -> dict:
    """Legge le sole preferenze UI/sistema (tema, FX, posizioni widget) da `preferences.json`."""
    _, prefs = _split_config(load_api_keys())
    return prefs


def save_api_keys(gemini_api_key: str) -> None:
    update_config_atomic({"gemini_api_key": gemini_api_key.strip()})


def load_api_keys() -> dict:
    """Carica la vista unificata di configurazione (legacy `api_keys.json` -> `preferences.json` -> `secrets.json`)."""
    global _cached_config, _cached_config_sig
    with _config_lock:
        sec_path = _secrets_path()
        pref_path = _prefs_path()
        sig = _config_files_signature()

        if _cached_config is not None and _cached_config_sig is not None and sig == _cached_config_sig:
            return copy.deepcopy(_cached_config)

        merged: dict = {}
        # 1. Fallback legacy (migrazione trasparente da api_keys.json esistente)
        if CONFIG_FILE.exists():
            merged.update(_read_json_dict(CONFIG_FILE, allow_bak=False))
        # 2. Preferenze (con fallback .bak sicuro)
        if pref_path.exists() or pref_path.with_suffix(".bak").exists():
            merged.update(_read_json_dict(pref_path, allow_bak=True))
        # 3. Segreti (precedenza massima, mai letti da .bak)
        if sec_path.exists():
            merged.update(_read_json_dict(sec_path, allow_bak=False))

        if not merged and _cached_config and not any(p.exists() for p in (sec_path, pref_path, CONFIG_FILE)):
            return copy.deepcopy(_cached_config)

        _cached_config = copy.deepcopy(merged)
        _cached_config_sig = sig
        return copy.deepcopy(merged)


def get_gemini_key() -> str | None:
    return load_api_keys().get("gemini_api_key")


def is_configured() -> bool:
    key = get_gemini_key()
    return bool(key and len(key) > 15)


def get_assistant_name() -> str:
    """Restituisce il nome configurato dell'assistente, o 'Octavia' se non impostato."""
    return load_api_keys().get("assistant_name", "Octavia") or "Octavia"


def get_user_name() -> str:
    """Restituisce il nome configurato dell'utente per l'interazione."""
    return load_api_keys().get("user_name", "")


def save_assistant_config(assistant_name: str, user_name: str) -> None:
    """Salva il nome dell'assistente e il nome utente nella configurazione."""
    data = load_api_keys()
    data["assistant_name"] = assistant_name.strip() or "Octavia"
    data["user_name"] = user_name.strip()
    _write_config_atomic(data)


def get_wake_word_enabled() -> bool:
    """Indica se il controllo locale della parola chiave (wake word) è attivo (l'assistente resta in standby fino alla wake word)."""
    return load_api_keys().get("wake_word_enabled", False)


def save_wake_word_enabled(enabled: bool) -> None:
    data = load_api_keys()
    data["wake_word_enabled"] = bool(enabled)
    _write_config_atomic(data)


def get_push_to_talk_enabled() -> bool:
    """Premi-per-parlare (Push-to-Talk). Se attivo, il microfono resta chiuso a meno che non si tenga premuta la combinazione di tasti."""
    return load_api_keys().get("push_to_talk_enabled", False)


def save_push_to_talk_enabled(enabled: bool) -> None:
    _save_flag("push_to_talk_enabled", enabled)


# ── Ottimizzazione sessione Live ─────────────────────────────────────────────
# Tutti i parametri qui sono opzionali con valori predefiniti validi, quindi una
# configurazione non toccata si comporta esattamente come una configurata. Ogni valore
# è anche reversibile: se un modello futuro non gradisce un valore, basta reimpostarlo.


def get_thinking_enabled() -> bool:
    """Indica se il modello Live può impiegare token di ragionamento (thinking) prima di rispondere.



    Disabilitato di default. Un assistente vocale viene valutato sulla rapidità con cui inizia a parlare,

    e i compiti di ragionamento complessi sono delegati agli strumenti di pianificazione su modello separato.

    """
    return bool(load_api_keys().get("thinking_enabled", False))


def save_thinking_enabled(enabled: bool) -> None:
    _save_flag("thinking_enabled", enabled)


def get_turn_tuning() -> dict:
    """Determina con quale reattività il server stabilisce che l'utente ha terminato di parlare.



    DISATTIVATO di default per garantire stabilità. Accorciare eccessivamente i turni sembra un guadagno

    immediato di reattività ma non lo è: l'audio proattivo deve valutare se una frase è rivolta all'assistente,

    e un turno tagliato anzitempo fornisce meno contesto, rischiando risposte in ritardo di un turno.



    Abilitalo con "turn_tuning": {"enabled": true} se microfono e ritmo dell'eloquio lo consentono.

    `silence_ms` rappresenta la pausa di silenzio attesa dal server prima di chiudere il turno.

    """
    cfg = load_api_keys().get("turn_tuning")
    cfg = cfg if isinstance(cfg, dict) else {}

    def _int(key, default, lo, hi):
        try:
            return max(lo, min(hi, int(cfg.get(key, default))))

        except (TypeError, ValueError):
            return default

    return {
        "enabled":    bool(cfg.get("enabled", False)),
        "silence_ms": _int("silence_ms", 550, 200, 3000),
        "prefix_ms":  _int("prefix_ms", 150, 0, 1000),
        # "high" = più rapido nel decidere che l'eloquio è terminato.
        "end_sensitivity":   str(cfg.get("end_sensitivity", "high")).lower(),
        "start_sensitivity": str(cfg.get("start_sensitivity", "default")).lower(),

    }


def save_turn_tuning(values: dict) -> None:
    data = load_api_keys()
    cur = data.get("turn_tuning")
    cur = dict(cur) if isinstance(cur, dict) else {}
    cur.update(values or {})
    data["turn_tuning"] = cur
    _write_config_atomic(data)


def get_proactive_audio_enabled() -> bool:
    """Indica se il modello può valutare che un enunciato non era rivolto a lui e rimanere in silenzio.



    Attivo di default — impedisce all'assistente di rispondere ai rumori dell'ambiente.

    Tuttavia, è la prima opzione da disattivare se le risposte sembrano arrivare con un turno di ritardo,

    poiché il modello potrebbe aver inizialmente giudicato l'enunciato come non pertinente.

    """
    return bool(load_api_keys().get("proactive_audio", True))


def save_proactive_audio_enabled(enabled: bool) -> None:
    _save_flag("proactive_audio", enabled)

MEDIA_RESOLUTIONS = ("default", "low", "medium", "high")


def get_media_resolution() -> str:
    """Definisce il livello di dettaglio con cui il modello tokenizza screenshot e frame video inviati.

    'medium' mantiene il testo su schermo leggibile a una frazione dei token di un frame a piena risoluzione;

    'low' è più economico ma può perdere testi piccoli, che sono la funzione principale delle catture schermo."""
    v = str(load_api_keys().get("media_resolution", "medium")).strip().lower()
    return v if v in MEDIA_RESOLUTIONS else "medium"


def save_media_resolution(value: str) -> None:
    v = str(value or "").strip().lower()
    _save_flag("media_resolution", v if v in MEDIA_RESOLUTIONS else "medium")


def _save_flag(key: str, value) -> None:
    """Operazione read-modify-write su una singola chiave senza alterare il resto della configurazione."""
    data = load_api_keys()
    data[key] = bool(value) if isinstance(value, bool) else value
    _write_config_atomic(data)


def get_brief_enabled() -> bool:
    """Morning Briefing disabilitato di default (False) in favore del saluto rapido stile J.A.R.V.I.S."""
    return bool(load_api_keys().get("morning_brief_enabled", False))


def save_brief_enabled(enabled: bool) -> None:
    _save_flag("morning_brief_enabled", enabled)


# ── Dispositivi audio ────────────────────────────────────────────────────────
# Memorizzati come NOMI dei dispositivi, non indici sounddevice. Gli indici cambiano
# ogni volta che un dispositivo USB viene connesso o rimosso. La stringa vuota indica
# il "dispositivo predefinito di sistema", su cui ripiegare in sicurezza se un dispositivo
# non è disponibile, degradando agli altoparlanti integrati senza crash.


def _patch_config(**fields) -> None:
    """Operazione read-modify-write su una o più chiavi in api_keys.json."""
    data = load_api_keys()
    data.update(fields)
    _write_config_atomic(data)


def get_input_device() -> str:
    """Nome del dispositivo microfono, o '' per il predefinito di sistema."""
    return (load_api_keys().get("input_device", "") or "").strip()


def save_input_device(name: str) -> None:
    _patch_config(input_device=(name or "").strip())


def get_output_device() -> str:
    """Nome del dispositivo altoparlante, o '' per il predefinito di sistema."""
    return (load_api_keys().get("output_device", "") or "").strip()


def save_output_device(name: str) -> None:
    _patch_config(output_device=(name or "").strip())


def get_plugin_enabled(plugin_name: str) -> bool:
    """I plugin sono abilitati di default al momento della scoperta (modello opt-out)."""
    return load_api_keys().get("plugins_enabled", {}).get(plugin_name, True)


# ── Impostazioni per singolo plugin ("token" / dettagli di connessione) ───────
# Archivio generico che consente a un plugin di dichiarare i propri campi di configurazione
# (PLUGIN_SETTINGS). L'interfaccia li visualizza e salva SENZA modifiche al core.
# I valori risiedono sotto plugin_config[<namespace>][<key>]. Il namespace predefinito
# è il nome del plugin, ma una suite di plugin può condividere un unico namespace.

def get_plugin_config(namespace: str) -> dict:
    """Tutti i valori memorizzati per un namespace (dizionario vuoto se non ancora impostati)."""
    cfg = load_api_keys().get("plugin_config")
    val = cfg.get(namespace) if isinstance(cfg, dict) else None
    return dict(val) if isinstance(val, dict) else {}


def get_plugin_setting(namespace: str, key: str, default=None):
    """Un singolo valore da un namespace, o `default` se non impostato."""
    return get_plugin_config(namespace).get(key, default)


def save_plugin_config(namespace: str, values: dict) -> None:
    """Unisce `values` nella configurazione salvata del namespace (read-modify-write).

    Vengono toccate solo le chiavi fornite."""
    data = load_api_keys()
    pc = data.get("plugin_config")
    if not isinstance(pc, dict):
        pc = {}

    cur = pc.get(namespace)
    if not isinstance(cur, dict):
        cur = {}

    cur.update(values)
    pc[namespace] = cur
    data["plugin_config"] = pc
    _write_config_atomic(data)


def save_plugin_enabled(plugin_name: str, enabled: bool) -> None:
    data = load_api_keys()
    plugins_cfg = data.get("plugins_enabled")
    if not isinstance(plugins_cfg, dict):
        plugins_cfg = {}

    plugins_cfg[plugin_name] = enabled
    data["plugins_enabled"] = plugins_cfg
    _write_config_atomic(data)


# ── Opacità / stile sfondo (opaque, translucent, transparent) ────────────────
BG_STYLE_OPAQUE      = "opaque"
BG_STYLE_TRANSLUCENT = "translucent"
BG_STYLE_TRANSPARENT = "transparent"
AVAILABLE_BG_STYLES  = (BG_STYLE_OPAQUE, BG_STYLE_TRANSLUCENT, BG_STYLE_TRANSPARENT)


def get_bg_style() -> str:
    """Restituisce lo stile di sfondo configurato ('opaque', 'translucent', 'transparent')."""
    s = load_api_keys().get("bg_style", BG_STYLE_TRANSPARENT)
    return s if s in AVAILABLE_BG_STYLES else BG_STYLE_TRANSPARENT


def save_bg_style(style: str) -> None:
    """Salva lo stile di sfondo."""
    data = load_api_keys()
    s = (style or "").strip().lower()
    data["bg_style"] = s if s in AVAILABLE_BG_STYLES else BG_STYLE_TRANSPARENT
    _write_config_atomic(data)


# ── Modalità HUD compatto ('bar' o 'core') ───────────────────────────────────

def get_compact_hud_mode() -> str:
    """Restituisce la modalità HUD compatto configurata ('bar' o 'core')."""
    m = load_api_keys().get("compact_hud_mode", "core")
    return m if m in ("bar", "core") else "core"


def save_compact_hud_mode(mode: str) -> None:
    """Salva la modalità HUD compatto ('bar' o 'core')."""
    m = (mode or "").strip().lower()
    _save_flag("compact_hud_mode", m if m in ("bar", "core") else "core")

# ── Effetti visivi e temi grafici ─────────────────────────────────────────────
DEFAULT_VISUAL_SETTINGS = {
    "fx_crt_scanlines": True,
    "fx_floating_particles": True,
    "theme_time_mode": False,       # Tema automatico giorno/notte stile JARVIS
    "theme_sys_alerts": True,       # Allarme visivo CPU/RAM critica
    "fx_glass_shadows": True,       # Ombre di profondità (Drop Shadows)
    "fx_circular_waveform": True,   # Visualizzatore audio circolare attorno al core
    "chat_visible": True,           # Visibilità del pannello cronologia Chat Dialogo
}


def get_chat_visible() -> bool:
    """Restituisce la preferenza salvata per la visibilità della cronologia Chat (default True)."""
    return get_visual_setting("chat_visible")


def save_chat_visible(visible: bool) -> None:
    """Salva la preferenza di visibilità della Chat Dialogo nelle impostazioni UI."""
    save_visual_setting("chat_visible", bool(visible))


def get_visual_settings() -> dict:
    """Restituisce le impostazioni degli effetti visivi e temi grafici, applicando i default."""
    cfg = load_api_keys()
    out = dict(DEFAULT_VISUAL_SETTINGS)
    for k in DEFAULT_VISUAL_SETTINGS:
        if k in cfg:
            out[k] = bool(cfg[k])
    return out


def get_visual_setting(key: str) -> bool:
    """Restituisce il valore di una singola impostazione visiva, o il suo default."""
    default_val = DEFAULT_VISUAL_SETTINGS.get(key, False)
    cfg = load_api_keys()
    if key in cfg:
        return bool(cfg[key])
    return default_val


def save_visual_setting(key: str, enabled: bool) -> None:
    """Salva una singola impostazione visiva su api_keys.json."""
    if key not in DEFAULT_VISUAL_SETTINGS:
        return
    _save_flag(key, bool(enabled))


def save_visual_settings(settings: dict) -> None:
    """Salva un dizionario di impostazioni visive su api_keys.json."""
    data = load_api_keys()
    for k, v in settings.items():
        if k in DEFAULT_VISUAL_SETTINGS:
            data[k] = bool(v)
    _write_config_atomic(data)


# ── Stile Timer Z.O.N.E. ─────────────────────────────────────────────────────
ZONE_STYLE_CYBER   = "cyber_blocks"    # 48 tasselli rettangolari unidirezionali + anello rotante
ZONE_STYLE_CLASSIC = "classic_hud"     # Ottagono classico HUD con sfondo opaco e barre continue

def get_zone_style() -> str:
    """Restituisce lo stile visivo selezionato per il timer Z.O.N.E."""
    cfg = load_api_keys()
    s = str(cfg.get("zone_timer_style", ZONE_STYLE_CYBER)).strip().lower()
    return s if s in (ZONE_STYLE_CYBER, ZONE_STYLE_CLASSIC) else ZONE_STYLE_CYBER

def save_zone_style(style: str) -> None:
    """Salva la preferenza dello stile visivo del timer Z.O.N.E."""
    s = str(style).strip().lower()
    if s in (ZONE_STYLE_CYBER, ZONE_STYLE_CLASSIC):
        _save_flag("zone_timer_style", s)

# Alias per compatibilità con moduli UI
_read_full_config = load_api_keys


# ── Posizione Widget HUD Musicale ─────────────────────────────────────────────
def get_music_widget_pos() -> tuple[int, int] | None:
    """Restituisce le coordinate (x, y) salvate per il mini-widget musicale o None."""
    cfg = load_api_keys()
    pos = cfg.get("music_widget_pos")
    if isinstance(pos, (list, tuple)) and len(pos) == 2:
        try:
            return (int(pos[0]), int(pos[1]))
        except (ValueError, TypeError):
            pass
    return None


def save_music_widget_pos(x: int, y: int) -> None:
    """Salva le coordinate dello schermo del widget musicale su api_keys.json."""
    data = load_api_keys()
    data["music_widget_pos"] = [int(x), int(y)]
    _write_config_atomic(data)


# ── PIN Persistente Dashboard Remota & App Mobile ────────────────────────────
def generate_dashboard_pin(length: int = 6) -> str:
    """Genera un PIN numerico leggibile (default 6 cifre) per il pairing dell'app mobile."""
    import secrets
    n = max(4, min(12, int(length)))
    return "".join(secrets.choice("0123456789") for _ in range(n))


def save_dashboard_pin(pin: str) -> str:
    """Salva il PIN persistente `dashboard_pin` in `config/secrets.json` (senza `.bak`) in modo atomico."""
    clean = "".join(ch for ch in str(pin or "").strip() if ch.isalnum()).upper()
    if len(clean) < 4 or len(clean) > 16:
        raise ValueError("Il PIN deve contenere tra 4 e 16 caratteri alfanumerici.")
    update_config_atomic({"dashboard_pin": clean})
    return clean


def get_dashboard_pin(*, auto_create: bool = True) -> str:
    """
    Restituisce il `dashboard_pin` persistente salvato in `config/api_keys.json`.
    Se assente e `auto_create=True`, genera un PIN a 6 cifre una sola volta e lo salva.
    """
    cfg = load_api_keys()
    existing = str(cfg.get("dashboard_pin") or "").strip().upper()
    if len(existing) >= 4:
        return existing
    if not auto_create:
        return ""
    return save_dashboard_pin(generate_dashboard_pin(6))


def regenerate_dashboard_pin(length: int = 6) -> str:
    """Genera e salva immediatamente un nuovo PIN persistente per la dashboard remota."""
    return save_dashboard_pin(generate_dashboard_pin(length))


# ── Modalità Offline & Fallback Ollama Locale ────────────────────────────────
DEFAULT_OLLAMA_URL = "http://localhost:11434/api/generate"
DEFAULT_OLLAMA_MODEL = "llama3.2"


def get_offline_mode() -> bool:
    """Indica se forzare il routing locale verso Ollama saltando Gemini cloud."""
    env_val = str(os.environ.get("OCTAVIA_OFFLINE", "")).strip().lower()
    if env_val in ("1", "true", "yes"):
        return True
    return bool(load_api_keys().get("offline_mode", False))


def save_offline_mode(enabled: bool) -> None:
    """Salva `offline_mode` in `config/preferences.json`."""
    _save_flag("offline_mode", bool(enabled))


def get_ollama_model() -> str:
    """Restituisce il modello Ollama locale configurato (env `OLLAMA_MODEL` → preferences → default)."""
    env_val = str(os.environ.get("OLLAMA_MODEL", "")).strip()
    if env_val:
        return env_val
    return str(load_api_keys().get("ollama_model", DEFAULT_OLLAMA_MODEL) or DEFAULT_OLLAMA_MODEL).strip()


def save_ollama_model(model: str) -> None:
    """Salva `ollama_model` in `config/preferences.json`."""
    clean = str(model or "").strip() or DEFAULT_OLLAMA_MODEL
    _save_flag("ollama_model", clean)


def get_ollama_url() -> str:
    """Restituisce l'endpoint Ollama configurato (env `OLLAMA_URL` → preferences → default)."""
    env_val = str(os.environ.get("OLLAMA_URL", "")).strip()
    if env_val:
        return env_val
    return str(load_api_keys().get("ollama_url", DEFAULT_OLLAMA_URL) or DEFAULT_OLLAMA_URL).strip()


def save_ollama_url(url: str) -> None:
    """Salva `ollama_url` in `config/preferences.json`."""
    clean = str(url or "").strip() or DEFAULT_OLLAMA_URL
    _save_flag("ollama_url", clean)


# ── Persona Attiva (`config/personas/*.md`) ──────────────────────────────────
DEFAULT_PERSONA = "octavia"


def _sanitize_persona_name(name: str | None) -> str:
    raw = str(name or "").strip().lower()
    cleaned = "".join(ch for ch in raw if ch.isalnum() or ch in ("_", "-"))
    return cleaned or DEFAULT_PERSONA


def get_active_persona() -> str:
    """Restituisce il nome della persona attiva (env `OCTAVIA_PERSONA` → preferences → 'octavia')."""
    env_val = str(os.environ.get("OCTAVIA_PERSONA", "")).strip()
    if env_val:
        return _sanitize_persona_name(env_val)
    stored = load_api_keys().get("active_persona", DEFAULT_PERSONA)
    return _sanitize_persona_name(stored)


def save_active_persona(name: str) -> str:
    """Salva la persona attiva in `config/preferences.json` (mai in `secrets.json`)."""
    clean = _sanitize_persona_name(name)
    _save_flag("active_persona", clean)
    return clean



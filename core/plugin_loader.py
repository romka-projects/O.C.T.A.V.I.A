"""
Rilevamento, convalida, risoluzione delle collisioni e dispatch dei plugin.

Il rilevamento viene eseguito una sola volta (OctaviaEngine.__init__ chiama discover_plugins());
il PluginRegistry risultante viene mantenuto in cache per l'intera durata del processo. Lo stato
di abilitazione/disabilitazione viene riletto dalla configurazione a ogni chiamata a
get_tool_declarations() / run() / list_for_ui(), quindi attivare o disattivare un plugin
non richiede il riavvio dell'applicazione né la re-importazione di moduli.
"""
from __future__ import annotations

import importlib
import importlib.util
import inspect
import re
import sys
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from memory.config_manager import get_plugin_enabled, get_plugin_config

_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$")
_DEFAULT_PARAMS = {"type": "OBJECT", "properties": {}}

# Opzionale, e segue lo stesso contratto usato dalle azioni: un plugin che richiede tempo per l'elaborazione
# può dichiararlo, così il modello continua a parlare anziché attendere il suo completamento.
# Vedere core/action_loader.py per il significato di ciascun valore.
_BEHAVIORS = ("BLOCKING", "NON_BLOCKING")
_SCHEDULING = ("WHEN_IDLE", "SILENT", "INTERRUPT")


def _opt_upper(value, allowed: tuple[str, ...]) -> Optional[str]:
    v = str(value or "").strip().upper()
    return v if v in allowed else None


@dataclass
class PluginRecord:
    name: str
    description: str = ""
    parameters: dict = field(default_factory=lambda: dict(_DEFAULT_PARAMS))
    run: Optional[Callable] = None
    file: str = ""
    valid: bool = False
    error: str = ""
    settings: Optional[dict] = None   # schema opzionale PLUGIN_SETTINGS (campi di configurazione)
    behavior: Optional[str] = None    # None = predefinito dell'API (bloccante)
    scheduling: Optional[str] = None  # None = predefinito dell'API (WHEN_IDLE)
    permissions: tuple[str, ...] = ()
    requires_confirm: bool = False
    inject_current_file: Optional[str] = None
    show_hud_panel: bool = False


class PluginRegistry:
    def __init__(
        self,
        plugins: dict[str, PluginRecord],
        logger: Callable[[str], None],
        notify: Callable[[str], None] | None = None,
        *,
        plugins_dir: Optional[Path] = None,
        core_tool_names: Optional[set[str]] = None,
        modules: Optional[dict[str, object]] = None,
    ):
        self._plugins = plugins          # name -> PluginRecord, solo voci VALIDE
        self._all_records: list[PluginRecord] = []   # valide + non valide, per l'elenco nell'interfaccia UI
        self._logger = logger
        self._plugins_dir = plugins_dir
        self._core_tool_names: set[str] = set(core_tool_names or set())
        self._modules: dict[str, object] = dict(modules or {})
        # Destinazione delle notifiche rivolte all'utente. `logger` rappresenta la trascrizione su console
        # e include tutto; `notify` scrive nel log delle attività, quindi riceve solo informazioni
        # che l'utente deve necessariamente conoscere. L'impostazione predefinita ignora le notifiche,
        # mantenendo compatibili tutti i chiamanti a destinazione singola preesistenti.
        self._notify = notify or (lambda _msg: None)

    def reload_all(self, *, core_tool_names: Optional[set[str]] = None) -> dict:
        """
        Ricarica a caldo (Hot-Reload) tutti i moduli nella directory `plugins/` usando `importlib.reload`
        senza riavviare il processo Python né alterare SessionState o la memoria attiva.
        """
        if core_tool_names is not None:
            self._core_tool_names = set(core_tool_names)
        if self._plugins_dir is None:
            return {"active": len(self._plugins), "reloaded": [], "added": [], "removed": [], "rejected": []}

        prev_names = set(self._plugins.keys())
        prev_modules = dict(self._modules)

        importlib.invalidate_caches()
        valid, all_records, loaded_modules, reloaded_mods = _scan_plugins(
            self._plugins_dir,
            self._core_tool_names,
            logger=self._logger,
            reload_existing=True,
            previous_modules=prev_modules,
        )

        # Rimuove da sys.modules i plugin eliminati dal disco
        removed_mod_keys = set(prev_modules.keys()) - set(loaded_modules.keys())
        for mod_key in removed_mod_keys:
            sys.modules.pop(mod_key, None)

        self._plugins = valid
        self._all_records = all_records
        self._modules = loaded_modules

        new_names = set(valid.keys())
        added = sorted(new_names - prev_names)
        removed = sorted(prev_names - new_names)
        rejected = [{"file": r.file, "error": r.error} for r in all_records if not r.valid]

        self._logger(
            f"Plugin hot-reload complete: {len(valid)} active "
            f"(reloaded={len(reloaded_mods)}, added={len(added)}, removed={len(removed)}, rejected={len(rejected)})."
        )
        return {
            "active": len(valid),
            "reloaded": sorted(reloaded_mods),
            "added": added,
            "removed": removed,
            "rejected": rejected,
        }

    # -- chiamato da main.py durante la generazione di LiveConnectConfig --
    def get_tool_declarations(self) -> list[dict]:
        decls = []
        for name, rec in self._plugins.items():
            if get_plugin_enabled(name):
                decl = {
                    "name": rec.name,
                    "description": rec.description,
                    "parameters": rec.parameters,
                }
                if rec.behavior:
                    decl["behavior"] = rec.behavior
                decls.append(decl)
        return decls

    def has(self, name: str) -> bool:
        return name in self._plugins

    def scheduling(self, name: str) -> Optional[str]:
        """In che modo il risultato di questo plugin deve rientrare nella conversazione, se specificato."""
        rec = self._plugins.get(name)
        return rec.scheduling if rec else None

    # -- chiamato da main.py dal ramo else di _execute_tool --
    def run(self, name: str, parameters: dict, player=None, session_memory=None) -> str:
        rec = self._plugins.get(name)
        if rec is None or not rec.valid:
            return f"Plugin '{name}' is not available."
        if not get_plugin_enabled(name):
            return f"The '{name}' plugin is currently disabled."
        try:
            return _call_run(rec.run, parameters, player, session_memory) or "Done."
        except Exception as e:
            self._logger(f"Plugin '{name}' crashed during run(): {e}")
            self._notify(f"Plugin '{name}' failed — see the console for details.")
            traceback.print_exc()
            return f"Sir, the '{name}' plugin failed: {e}"

    # -- chiamato dalla scheda impostazioni di ui.py per generare i form di configurazione dei plugin --
    def settings_schemas(self) -> list[dict]:
        """Una voce per SEZIONE di impostazioni, per i plugin abilitati che dichiarano uno
        schema PLUGIN_SETTINGS. Le sezioni sono deduplicate per namespace in modo che una suite
        di plugin che condividono lo stesso namespace (es. il trio della stampante) mostri un unico
        form. I valori correnti memorizzati vengono uniti per consentire alla UI di precompilare i campi.
        """
        seen: set[str] = set()
        out: list[dict] = []
        for name, rec in self._plugins.items():
            if not rec.settings or not get_plugin_enabled(name):
                continue
            ns = rec.settings.get("namespace") or rec.name
            if ns in seen:
                continue
            seen.add(ns)
            out.append({
                "plugin":    rec.name,
                "namespace": ns,
                "title":     rec.settings.get("title") or rec.name,
                "fields":    rec.settings.get("fields", []),
                "values":    get_plugin_config(ns),
                "action":    rec.settings.get("action"),   # pulsante opzionale di test/connessione
            })
        return out

    # -- chiamato dalla schermata di gestione dei plugin di ui.py --
    def get_record(self, name: str) -> Optional[PluginRecord]:
        return self._plugins.get(name)

    def list_for_ui(self) -> list[dict]:
        out = []
        for rec in self._all_records:
            out.append({
                "name": rec.name,
                "description": rec.description,
                "file": rec.file,
                "valid": rec.valid,
                "error": rec.error,
                "enabled": get_plugin_enabled(rec.name) if rec.valid else False,
                "permissions": list(rec.permissions),
                "requires_confirm": rec.requires_confirm,
            })
        return out


def _call_run(run_fn, parameters, player, session_memory):
    """Invoca run() passando solo i kwargs effettivamente dichiarati (o tutti se include **kwargs),
    in modo che un plugin minimale con `def run(parameters):` continui a funzionare."""
    sig = inspect.signature(run_fn)
    has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
    kwargs = {}
    if has_var_kw or "player" in sig.parameters:
        kwargs["player"] = player
    if has_var_kw or "session_memory" in sig.parameters:
        kwargs["session_memory"] = session_memory
    return run_fn(parameters, **kwargs)


def _validate(module, filename: str) -> PluginRecord:
    """Restituisce un PluginRecord; .valid=False + .error impostato per qualsiasi problema. Non solleva mai eccezioni."""
    plugin_meta = getattr(module, "PLUGIN", None)
    if not isinstance(plugin_meta, dict):
        return PluginRecord(name=Path(filename).stem, file=filename,
                             error="Missing PLUGIN dict constant.")

    name = plugin_meta.get("name")
    if not isinstance(name, str) or not _NAME_RE.match(name):
        return PluginRecord(name=str(name or Path(filename).stem), file=filename,
                             error="PLUGIN['name'] missing or not a valid identifier "
                                   "(letters/digits/underscore, must start with letter/underscore).")

    description = plugin_meta.get("description")
    if not isinstance(description, str) or not description.strip():
        return PluginRecord(name=name, file=filename,
                             error="PLUGIN['description'] missing or empty.")

    parameters = plugin_meta.get("parameters", _DEFAULT_PARAMS)
    if not isinstance(parameters, dict) or parameters.get("type") != "OBJECT":
        return PluginRecord(name=name, file=filename,
                             error="PLUGIN['parameters'] must be a dict with \"type\": \"OBJECT\".")

    run_fn = getattr(module, "run", None)
    if not callable(run_fn):
        return PluginRecord(name=name, file=filename,
                             error="Missing callable run(parameters, ...) function.")

    # Schema di impostazioni opzionale e autodescrittivo (renderizzato dalla UI impostazioni).
    # Uno schema malformato viene ignorato e non è mai fatale — il plugin viene comunque caricato.
    settings = getattr(module, "PLUGIN_SETTINGS", None)
    if not (isinstance(settings, dict) and isinstance(settings.get("fields"), list)):
        settings = None

    from core.action_loader import _parse_permissions

    inject_field = plugin_meta.get("inject_current_file")
    inject_field = str(inject_field).strip() if isinstance(inject_field, str) and inject_field.strip() else None

    return PluginRecord(
        name=name,
        description=description.strip(),
        parameters=parameters,
        run=run_fn,
        file=filename,
        valid=True,
        error="",
        settings=settings,
        behavior=_opt_upper(plugin_meta.get("behavior"), _BEHAVIORS),
        scheduling=_opt_upper(plugin_meta.get("scheduling"), _SCHEDULING),
        permissions=_parse_permissions(plugin_meta.get("permissions")),
        requires_confirm=bool(plugin_meta.get("requires_confirm", False)),
        inject_current_file=inject_field,
        show_hud_panel=bool(plugin_meta.get("show_hud_panel", False)),
    )


def _load_error(path: Path, plugins_dir: Path, exc: Exception) -> str:
    """Converte un errore di importazione in un'informazione utile e attuabile per l'utente
    che ha scaricato il file.

    I plugin vengono condivisi come file singoli, ma alcuni si appoggiano a moduli di supporto —
    qualsiasi file il cui nome inizi con un trattino basso (underscore), che questo loader salta
    deliberatamente per non trattarlo come plugin autonomo. Scaricando il plugin senza il relativo helper,
    Python segnala `No module named 'plugins._x'`, messaggio accurato ma poco comprensibile per chi non programma.
    Specificare il nome del file mancante e chiarire che va collocato accanto ad esso trasforma
    una richiesta di assistenza in una risoluzione da trenta secondi. Nulla qui è specifico per un singolo plugin:
    il nome dell'helper viene estratto direttamente dall'eccezione stessa.
    """
    if isinstance(exc, ModuleNotFoundError):
        missing = (getattr(exc, "name", "") or "").split(".")
        if len(missing) == 2 and missing[0] == "plugins" and missing[1].startswith("_"):
            helper = missing[1] + ".py"
            return (f"Needs the shared file '{helper}', which is not in "
                    f"{plugins_dir.name}/. It comes with this plugin — download "
                    f"'{helper}' into the same folder as {path.name} and restart.")
        if missing and missing[0] not in ("plugins",):
            return (f"Needs a package that is not installed: "
                    f"pip install {missing[0]}")
    return f"Failed to load: {exc}"


def _purge_pyc(path: Path) -> None:
    """Rimuove eventuale bytecode `.pyc` stantio così il reload ricompila sempre il sorgente aggiornato."""
    try:
        pyc = Path(importlib.util.cache_from_source(str(path)))
        if pyc.exists():
            pyc.unlink()
    except Exception:
        pass


def _load_or_reload_plugin_module(
    module_name: str,
    path: Path,
    *,
    reload_existing: bool,
    previous_modules: dict[str, object],
) -> tuple[object, bool]:
    """Carica un modulo plugin o lo ricarica a caldo via `importlib.reload` se già caricato dallo stesso path."""
    existing = previous_modules.get(module_name) or sys.modules.get(module_name)
    if reload_existing and existing is not None:
        existing_file = getattr(existing, "__file__", None)
        if existing_file and Path(existing_file).resolve() == path.resolve():
            _purge_pyc(path)
            try:
                reloaded = importlib.reload(existing)
                return reloaded, True
            except ModuleNotFoundError:
                spec = importlib.util.spec_from_file_location(module_name, path)
                if spec is None or spec.loader is None:
                    raise ImportError("could not build import spec")
                existing.__spec__ = spec
                spec.loader.exec_module(existing)
                return existing, True

    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError("could not build import spec")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(module_name, None)
        raise
    return module, False


def _scan_plugins(
    plugins_dir: Path,
    core_tool_names: set[str],
    *,
    logger: Callable[[str], None] = print,
    reload_existing: bool = False,
    previous_modules: Optional[dict[str, object]] = None,
) -> tuple[dict[str, PluginRecord], list[PluginRecord], dict[str, object], list[str]]:
    plugins_dir.mkdir(parents=True, exist_ok=True)
    valid: dict[str, PluginRecord] = {}
    all_records: list[PluginRecord] = []
    loaded_modules: dict[str, object] = {}
    reloaded_names: list[str] = []
    prev_mods = previous_modules or {}

    files = sorted(plugins_dir.glob("*.py"), key=lambda p: p.name)  # ordine deterministico
    for path in files:
        if path.name.startswith("_"):
            continue
        try:
            module_name = f"plugins.{path.stem}"
            module, was_reloaded = _load_or_reload_plugin_module(
                module_name,
                path,
                reload_existing=reload_existing,
                previous_modules=prev_mods,
            )
            loaded_modules[module_name] = module
            if was_reloaded:
                reloaded_names.append(path.stem)

            rec = _validate(module, path.name)

            if rec.valid and rec.name in core_tool_names:
                rec = PluginRecord(name=rec.name, file=path.name,
                                    error=f"Name '{rec.name}' collides with a core tool — rejected.")
            elif rec.valid and rec.name in valid:
                other = valid[rec.name].file
                rec = PluginRecord(name=rec.name, file=path.name,
                                    error=f"Name '{rec.name}' already used by plugin '{other}' — rejected.")

        except Exception as e:
            rec = PluginRecord(name=path.stem, file=path.name,
                                error=_load_error(path, plugins_dir, e))
            traceback.print_exc()

        all_records.append(rec)
        if rec.valid:
            valid[rec.name] = rec
            logger(f"Plugin loaded: {rec.name} ({path.name})")
        else:
            logger(f"Plugin rejected: {path.name} — {rec.error}")

    return valid, all_records, loaded_modules, reloaded_names


def discover_plugins(plugins_dir: Path, core_tool_names: set[str],
                      logger: Callable[[str], None] = print,
                      notify: Callable[[str], None] | None = None) -> PluginRegistry:
    """
    Esegue la scansione di plugins_dir alla ricerca di file *.py (salta i file che iniziano con '_',
    ad es. __init__.py, _template.py e qualsiasi modulo helper condiviso con prefisso '_').
    Errori di importazione, problemi di convalida e collisioni di nomi vengono registrati e il file
    incriminato viene saltato — non sollevano MAI eccezioni all'esterno di questa funzione e non
    interrompono mai la scansione dei file rimanenti.
    """
    valid, all_records, loaded_modules, _ = _scan_plugins(
        plugins_dir,
        core_tool_names,
        logger=logger,
        reload_existing=False,
    )

    notify = notify or (lambda _msg: None)
    registry = PluginRegistry(
        valid,
        logger,
        notify,
        plugins_dir=plugins_dir,
        core_tool_names=core_tool_names,
        modules=loaded_modules,
    )
    registry._all_records = all_records
    rejected = len(all_records) - len(valid)
    logger(f"Plugin discovery complete: {len(valid)} active, "
           f"{rejected} rejected, {len(all_records)} total.")
    # Il log delle attività rappresenta la conversazione dell'utente, non una trascrizione di avvio:
    # un plugin caricato correttamente non richiede notifiche, quindi solo i fallimenti vengono segnalati lì —
    # e in una sola riga, poiché il dettaglio per ciascun plugin è presente nella console.
    if rejected:
        notify(f"{rejected} plugin(s) could not be loaded — see the console.")
    return registry

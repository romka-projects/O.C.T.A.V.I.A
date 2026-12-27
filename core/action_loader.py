"""
Rilevamento, convalida e dispatch delle azioni — l'equivalente integrato di plugin_loader.

Ogni file in actions/*.py che espone un dizionario ``TOOL`` a livello di modulo viene
rilevato automaticamente qui, esattamente come un plugin modulare, in modo che main.py non
debba mai codificare una dichiarazione di strumento o un ramo di dispatch per esso. L'aggiunta
di una nuova azione integrata è quindi la stessa operazione a singolo file della scrittura di un plugin:
basta definire ``TOOL`` e una funzione di gestione (handler).

Struttura di ``TOOL`` (vedere actions/open_app.py per un esempio pratico):

    TOOL = {
        "name":        "open_app",              # univoco, ^[a-zA-Z_][a-zA-Z0-9_]{0,63}$
        "description":  "...",                   # ciò che Gemini legge per instradare la chiamata
        "parameters":  {"type": "OBJECT", ...}, # schema di dichiarazione funzione per Gemini
        "handler":      open_app,                # il callable da eseguire
    }

L'handler viene invocato tramite introspezione della signature: riceve ``parameters``
più i parametri tra ``player`` / ``speak`` / ``response`` / ``session_memory`` che
dichiara effettivamente — quindi le firme delle azioni esistenti funzionano invariate.

Il rilevamento viene eseguito una sola volta all'avvio; gli errori di importazione, di convalida
e le collisioni di nomi vengono registrati e il file incriminato viene saltato — non sollevano
MAI eccezioni all'esterno di discover_actions() e non interrompono mai la scansione dei file rimanenti.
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

_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$")
_DEFAULT_PARAMS = {"type": "OBJECT", "properties": {}}
_CTX_KEYS = ("player", "speak", "response", "session_memory")


# Uno strumento può dichiarare che il modello NON deve attendere il suo completamento.
# `behavior` viene inviato all'API con la dichiarazione; `scheduling` stabilisce quando
# l'eventuale risultato può rientrare nella conversazione:
#   WHEN_IDLE  — attende una pausa nel parlato (il valore predefinito logico)
#   SILENT     — lo registra, senza richiedere una risposta (lo strumento ha già annunciato l'esito)
#   INTERRUPT  — interviene immediatamente (solo quando la risposta non può attendere)
_BEHAVIORS = ("BLOCKING", "NON_BLOCKING")
_SCHEDULING = ("WHEN_IDLE", "SILENT", "INTERRUPT")
VALID_PERMISSIONS: tuple[str, ...] = ("fs_read", "fs_write", "network", "shell", "ui")


def _parse_permissions(raw) -> tuple[str, ...]:
    if not raw or not isinstance(raw, (list, tuple, set)):
        return ()
    out: list[str] = []
    for item in raw:
        p = str(item or "").strip().lower()
        if p in VALID_PERMISSIONS and p not in out:
            out.append(p)
    return tuple(out)


def _opt_upper(value, allowed: tuple[str, ...]) -> Optional[str]:
    v = str(value or "").strip().upper()
    return v if v in allowed else None


@dataclass
class ActionRecord:
    name: str
    description: str = ""
    parameters: dict = field(default_factory=lambda: dict(_DEFAULT_PARAMS))
    handler: Optional[Callable] = None
    file: str = ""
    valid: bool = False
    error: str = ""
    behavior: Optional[str] = None     # None = predefinito dell'API (bloccante)
    scheduling: Optional[str] = None   # None = predefinito dell'API (WHEN_IDLE)
    inject_current_file: Optional[str] = None
    inject_current_file_skip_actions: tuple[str, ...] = ()
    show_hud_panel: bool = False
    permissions: tuple[str, ...] = ()
    requires_confirm: bool = False


class ActionRegistry:
    def __init__(
        self,
        actions: dict[str, ActionRecord],
        logger: Callable[[str], None],
        *,
        actions_dir: Optional[Path] = None,
        reserved_names: Optional[set[str]] = None,
        modules: Optional[dict[str, object]] = None,
    ):
        self._actions = actions          # name -> ActionRecord, solo voci VALIDE
        self._all_records: list[ActionRecord] = []
        self._logger = logger
        self._actions_dir = actions_dir
        self._reserved_names: set[str] = set(reserved_names or set())
        self._modules: dict[str, object] = dict(modules or {})

    def reload_all(self, *, reserved_names: Optional[set[str]] = None) -> dict:
        """
        Ricarica a caldo (Hot-Reload) tutti i moduli in `actions/` usando `importlib.reload`
        preservando il processo e lo stato di sessione attivi.
        """
        if reserved_names is not None:
            self._reserved_names = set(reserved_names)
        if self._actions_dir is None:
            return {"active": len(self._actions), "reloaded": [], "added": [], "removed": [], "rejected": []}

        prev_names = set(self._actions.keys())
        prev_modules = dict(self._modules)

        importlib.invalidate_caches()
        valid, all_records, loaded_modules, reloaded_mods = _scan_actions(
            self._actions_dir,
            self._reserved_names,
            logger=self._logger,
            reload_existing=True,
            previous_modules=prev_modules,
        )

        removed_mod_keys = set(prev_modules.keys()) - set(loaded_modules.keys())
        for mod_key in removed_mod_keys:
            sys.modules.pop(mod_key, None)

        self._actions = valid
        self._all_records = all_records
        self._modules = loaded_modules

        new_names = set(valid.keys())
        added = sorted(new_names - prev_names)
        removed = sorted(prev_names - new_names)
        rejected = [{"file": r.file, "error": r.error} for r in all_records if not r.valid]

        self._logger(
            f"Action hot-reload complete: {len(valid)} active "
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
        out = []
        for rec in self._actions.values():
            decl = {"name": rec.name, "description": rec.description,
                    "parameters": rec.parameters}
            if rec.behavior:
                decl["behavior"] = rec.behavior
            out.append(decl)
        return out

    def has(self, name: str) -> bool:
        return name in self._actions

    def get_record(self, name: str) -> Optional[ActionRecord]:
        """Restituisce l'ActionRecord completo (inclusi metadati dichiarativi)."""
        return self._actions.get(name)

    def scheduling(self, name: str) -> Optional[str]:
        """In che modo il risultato di questa azione deve rientrare nella conversazione, se specificato."""
        rec = self._actions.get(name)
        return rec.scheduling if rec else None

    def names(self) -> set[str]:
        return set(self._actions.keys())

    def list_for_ui(self) -> list[dict]:
        """Restituisce metadati e permessi dichiarativi delle azioni caricate."""
        return [
            {
                "name": rec.name,
                "description": rec.description,
                "file": rec.file,
                "valid": rec.valid,
                "permissions": list(rec.permissions),
                "requires_confirm": rec.requires_confirm,
            }
            for rec in self._actions.values()
        ]

    # -- chiamato da main.py da _execute_tool --
    def run(self, name: str, parameters: dict, ctx: dict | None = None) -> str:
        rec = self._actions.get(name)
        if rec is None or not rec.valid:
            return f"Action '{name}' is not available."
        try:
            return _call_handler(rec.handler, parameters, ctx or {}) or "Done."
        except Exception as e:
            self._logger(f"Action '{name}' crashed during run(): {e}")
            traceback.print_exc()
            return f"Tool '{name}' failed: {e}"


def _call_handler(fn: Callable, parameters: dict, ctx: dict) -> str:
    """Invoca l'handler passando solo i kwargs di contesto che dichiara effettivamente
    (o tutti se include **kwargs), in modo che la firma esistente di ogni azione
    funzioni inalterata."""
    sig = inspect.signature(fn)
    has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
    kwargs = {}
    for key in _CTX_KEYS:
        if has_var_kw or key in sig.parameters:
            kwargs[key] = ctx.get(key)
    return fn(parameters=parameters, **kwargs)


def _validate_dict(tool: dict, filename: str) -> ActionRecord:
    if not isinstance(tool, dict):
        return ActionRecord(name=Path(filename).stem, file=filename,
                            error="No valid tool dict (not a discoverable action).")

    name = tool.get("name")
    if not isinstance(name, str) or not _NAME_RE.match(name):
        return ActionRecord(name=str(name or Path(filename).stem), file=filename,
                            error="TOOL['name'] missing or not a valid identifier.")

    description = tool.get("description")
    if not isinstance(description, str) or not description.strip():
        return ActionRecord(name=name, file=filename,
                            error="TOOL['description'] missing or empty.")

    parameters = tool.get("parameters", _DEFAULT_PARAMS)
    if not isinstance(parameters, dict) or parameters.get("type") != "OBJECT":
        return ActionRecord(name=name, file=filename,
                            error="TOOL['parameters'] must be a dict with \"type\": \"OBJECT\".")

    handler = tool.get("handler")
    if not callable(handler):
        return ActionRecord(name=name, file=filename,
                            error="TOOL['handler'] missing or not callable.")

    skip_actions_raw = tool.get("inject_current_file_skip_actions") or ()
    skip_actions = tuple(str(x).strip().lower() for x in skip_actions_raw if str(x).strip())
    inject_field = tool.get("inject_current_file")
    inject_field = str(inject_field).strip() if isinstance(inject_field, str) and inject_field.strip() else None

    return ActionRecord(
        name=name,
        description=description.strip(),
        parameters=parameters,
        handler=handler,
        file=filename,
        valid=True,
        error="",
        behavior=_opt_upper(tool.get("behavior"), _BEHAVIORS),
        scheduling=_opt_upper(tool.get("scheduling"), _SCHEDULING),
        inject_current_file=inject_field,
        inject_current_file_skip_actions=skip_actions,
        show_hud_panel=bool(tool.get("show_hud_panel", False)),
        permissions=_parse_permissions(tool.get("permissions")),
        requires_confirm=bool(tool.get("requires_confirm", False)),
    )


def _validate(module, filename: str) -> list[ActionRecord]:
    """Restituisce una lista di ActionRecord, supportando sia TOOL sia TOOLS."""
    tools_list = getattr(module, "TOOLS", None)
    if isinstance(tools_list, (list, tuple)):
        records = []
        for t in tools_list:
            if isinstance(t, dict):
                records.append(_validate_dict(t, filename))
        if records:
            return records

    single_tool = getattr(module, "TOOL", None)
    if isinstance(single_tool, dict):
        return [_validate_dict(single_tool, filename)]

    return [ActionRecord(name=Path(filename).stem, file=filename,
                         error="No module-level TOOL dict or TOOLS list.")]


def _purge_pyc(path: Path) -> None:
    """Rimuove eventuale bytecode `.pyc` stantio così il reload ricompila sempre il sorgente aggiornato."""
    try:
        pyc = Path(importlib.util.cache_from_source(str(path)))
        if pyc.exists():
            pyc.unlink()
    except Exception:
        pass


def _load_or_reload_action_module(
    module_name: str,
    path: Path,
    *,
    reload_existing: bool,
    previous_modules: dict[str, object],
) -> tuple[object, bool]:
    existing = previous_modules.get(module_name) or sys.modules.get(module_name)
    if existing is not None:
        existing_file = getattr(existing, "__file__", None)
        same_file = bool(existing_file) and Path(existing_file).resolve() == path.resolve()
        if reload_existing and same_file:
            _purge_pyc(path)
            try:
                return importlib.reload(existing), True
            except ModuleNotFoundError:
                spec = importlib.util.spec_from_file_location(module_name, path)
                if spec is None or spec.loader is None:
                    raise ImportError("could not build import spec")
                existing.__spec__ = spec
                spec.loader.exec_module(existing)
                return existing, True
        if not reload_existing and same_file:
            return existing, False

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


def _scan_actions(
    actions_dir: Path,
    reserved_names: set[str],
    *,
    logger: Callable[[str], None] = print,
    reload_existing: bool = False,
    previous_modules: Optional[dict[str, object]] = None,
) -> tuple[dict[str, ActionRecord], list[ActionRecord], dict[str, object], list[str]]:
    actions_dir.mkdir(parents=True, exist_ok=True)
    valid: dict[str, ActionRecord] = {}
    all_records: list[ActionRecord] = []
    loaded_modules: dict[str, object] = {}
    reloaded_names: list[str] = []
    prev_mods = previous_modules or {}

    files = sorted(actions_dir.glob("*.py"), key=lambda p: p.name)  # ordine deterministico
    for path in files:
        if path.name.startswith("_"):
            continue
        try:
            module_name = f"actions.{path.stem}"
            module, was_reloaded = _load_or_reload_action_module(
                module_name,
                path,
                reload_existing=reload_existing,
                previous_modules=prev_mods,
            )

            if getattr(module, "TOOL", None) is None and getattr(module, "TOOLS", None) is None:
                continue   # non è un file di azione — modulo di supporto o di sola acquisizione

            loaded_modules[module_name] = module
            if was_reloaded:
                reloaded_names.append(path.stem)

            records = _validate(module, path.name)
            for rec in records:
                if rec.valid and rec.name in reserved_names:
                    rec = ActionRecord(name=rec.name, file=path.name,
                                       error=f"Name '{rec.name}' collides with a reserved core tool — rejected.")
                elif rec.valid and rec.name in valid:
                    other = valid[rec.name].file
                    rec = ActionRecord(name=rec.name, file=path.name,
                                       error=f"Name '{rec.name}' already used by action '{other}' — rejected.")

                all_records.append(rec)
                if rec.valid:
                    valid[rec.name] = rec
                    logger(f"Action loaded: {rec.name} ({path.name})")
                else:
                    logger(f"Action rejected: {path.name} — {rec.error}")

        except Exception as e:
            rec = ActionRecord(name=path.stem, file=path.name,
                               error=f"Failed to load: {e}")
            traceback.print_exc()
            all_records.append(rec)
            logger(f"Action rejected: {path.name} — {rec.error}")

    return valid, all_records, loaded_modules, reloaded_names


def discover_actions(actions_dir: Path, reserved_names: set[str] | None = None,
                     logger: Callable[[str], None] = print) -> ActionRegistry:
    """
    Esegue la scansione di actions_dir alla ricerca di file *.py (salta i file che iniziano con '_').
    Un file viene trattato come un'azione solo se espone TOOL o TOOLS a livello di modulo; i file
    che ne sono privi (helper condivisi, moduli di sola acquisizione) vengono ignorati silenziosamente.
    Errori di importazione/convalida e collisioni di nomi vengono registrati e il file viene saltato —
    non sollevano MAI eccezioni fuori da questa funzione.
    """
    reserved = reserved_names or set()
    valid, all_records, loaded_modules, _ = _scan_actions(
        actions_dir,
        reserved,
        logger=logger,
        reload_existing=False,
    )

    registry = ActionRegistry(
        valid,
        logger,
        actions_dir=actions_dir,
        reserved_names=reserved,
        modules=loaded_modules,
    )
    registry._all_records = all_records
    logger(f"Action discovery complete: {len(valid)} active.")
    return registry

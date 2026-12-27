"""
core/protocol_runner.py — Motore dichiarativo di "Protocolli" (macro multi-azione stile J.A.R.V.I.S.)
per O.C.T.A.V.I.A.

Legge e aggiorna `config/protocols.json`, esegue sequenze di step in modo asincrono con
isolamento degli errori per singolo step e restituisce un report operativo sintetico.
"""
from __future__ import annotations

import asyncio
import inspect
import json
import shutil
import socket
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from core.logger import get_logger
from memory.config_manager import save_json_atomic

logger = get_logger("octavia.core")

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PROTOCOLS_PATH = _PROJECT_ROOT / "config" / "protocols.json"

# Processi di sistema critici che `close_apps` non deve mai terminare
_PROTECTED_PROCESSES = frozenset({
    "explorer.exe",
    "system",
    "svchost.exe",
    "csrss.exe",
    "wininit.exe",
    "lsass.exe",
    "python.exe",
    "pythonw.exe",
    "code.exe",
})


@dataclass
class StepResult:
    """Esito strutturato di un singolo step di protocollo."""

    index: int
    step_type: str
    ok: bool
    message: str = ""
    error: str = ""
    duration_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "type": self.step_type,
            "ok": self.ok,
            "message": self.message,
            "error": self.error,
            "duration_ms": round(self.duration_ms, 1),
        }


@dataclass
class ProtocolReport:
    """Report sintetico di esecuzione di un protocollo."""

    protocol_name: str
    ok: bool
    steps: list[StepResult] = field(default_factory=list)
    error: str = ""

    @property
    def total(self) -> int:
        return len(self.steps)

    @property
    def succeeded(self) -> int:
        return sum(1 for s in self.steps if s.ok)

    @property
    def failed(self) -> int:
        return sum(1 for s in self.steps if not s.ok)

    def to_dict(self) -> dict[str, Any]:
        return {
            "protocol": self.protocol_name,
            "ok": self.ok,
            "total": self.total,
            "succeeded": self.succeeded,
            "failed": self.failed,
            "error": self.error,
            "steps": [s.to_dict() for s in self.steps],
        }

    def to_summary(self) -> str:
        """Restituisce un report sintetico leggibile in italiano."""
        if self.error and not self.steps:
            return f"Protocollo '{self.protocol_name}' non eseguito: {self.error}"

        header = (
            f"Protocollo '{self.protocol_name}' completato ({self.succeeded}/{self.total} step riusciti)."
            if self.failed == 0
            else f"Protocollo '{self.protocol_name}' completato con {self.failed} avvisi ({self.succeeded}/{self.total} step riusciti)."
        )
        details: list[str] = []
        for s in self.steps:
            icon = "OK" if s.ok else "ERR"
            body = s.message if s.ok else s.error
            details.append(f"[{icon}] {s.step_type}: {body}")
        return header + ("\n" + "\n".join(details) if details else "")


def _normalize_protocol_key(raw: str) -> str:
    """Normalizza un nome o comando vocale di protocollo (es. 'Attiva Protocollo Studio' -> 'studio')."""
    text = str(raw or "").strip().lower()
    for prefix in (
        "attiva il protocollo ",
        "attiva protocollo ",
        "avvia il protocollo ",
        "avvia protocollo ",
        "esegui il protocollo ",
        "esegui protocollo ",
        "protocollo ",
        "modalita ",
        "modalità ",
    ):
        if text.startswith(prefix):
            text = text[len(prefix):].strip()
    return text


def _invoke_ui_call(ui: Any, method_name: str, *args: Any, **kwargs: Any) -> bool:
    """Invoca un metodo UI sul main thread Qt se necessario, oppure direttamente sui mock/stesso thread."""
    if ui is None:
        return False
    win = getattr(ui, "_win", ui)
    fn = getattr(win, method_name, None)
    if not callable(fn):
        return False

    if threading.current_thread() is threading.main_thread():
        fn(*args, **kwargs)
        return True

    # Se è un QObject Qt chiamato da un thread secondario, pianifica sul main thread
    try:
        from PyQt6.QtCore import QObject, QTimer

        if isinstance(win, QObject):
            QTimer.singleShot(0, win, lambda: fn(*args, **kwargs))
            return True
    except Exception:
        pass

    fn(*args, **kwargs)
    return True


class ProtocolRunner:
    """
    Motore di esecuzione e gestione runtime dei protocolli dichiarativi di O.C.T.A.V.I.A.
    """

    def __init__(
        self,
        config_path: Optional[Path | str] = None,
        *,
        ui: Any = None,
        session_state: Any = None,
        speak_cb: Optional[Callable[[str], Any]] = None,
        get_dashboard_cb: Optional[Callable[[], Any]] = None,
        workspace_dir: Optional[Path | str] = None,
        action_handlers: Optional[dict[str, Callable[[dict[str, Any]], Any]]] = None,
    ) -> None:
        self.config_path = Path(config_path) if config_path else DEFAULT_PROTOCOLS_PATH
        self.ui = ui
        self.session_state = session_state
        self.speak_cb = speak_cb
        self.get_dashboard_cb = get_dashboard_cb
        self.workspace_dir = Path(workspace_dir) if workspace_dir else _PROJECT_ROOT
        self._lock = threading.RLock()
        self._custom_handlers: dict[str, Callable[[dict[str, Any]], Any]] = dict(action_handlers or {})

    # ── Persistenza e gestione CRUD runtime ──────────────────────────────────

    def _read_raw_payload(self) -> dict[str, Any]:
        if not self.config_path.exists():
            return {"version": 1, "protocols": {}}
        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("protocols"), dict):
                return raw
            if isinstance(raw, dict):
                return {"version": 1, "protocols": raw}
        except Exception as exc:
            logger.error("Errore lettura %s: %s", self.config_path, exc)
        return {"version": 1, "protocols": {}}

    def _write_raw_payload(self, payload: dict[str, Any]) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        save_json_atomic(self.config_path, payload, indent=2, backup=False)

    def load_protocols(self) -> dict[str, dict[str, Any]]:
        """Carica e restituisce il dizionario dei protocolli configurati."""
        with self._lock:
            payload = self._read_raw_payload()
            return dict(payload.get("protocols", {}))

    def list_protocols(self) -> list[dict[str, Any]]:
        """Restituisce l'elenco sintetico dei protocolli disponibili."""
        protocols = self.load_protocols()
        return [
            {
                "name": name,
                "description": str(cfg.get("description", "")),
                "aliases": list(cfg.get("aliases", [])),
                "step_count": len(cfg.get("steps", [])),
            }
            for name, cfg in protocols.items()
        ]

    def resolve_protocol(self, name: str) -> tuple[Optional[str], Optional[dict[str, Any]]]:
        """Risolve un protocollo per chiave esatta o alias (case-insensitive)."""
        query = _normalize_protocol_key(name)
        if not query:
            return None, None
        protocols = self.load_protocols()

        # 1. Corrispondenza esatta sulla chiave
        for key, cfg in protocols.items():
            if key.strip().lower() == query:
                return key, dict(cfg)

        # 2. Corrispondenza sugli alias
        raw_lower = str(name or "").strip().lower()
        for key, cfg in protocols.items():
            aliases = [str(a).strip().lower() for a in cfg.get("aliases", [])]
            if query in aliases or raw_lower in aliases:
                return key, dict(cfg)

        return None, None

    def get_protocol(self, name: str) -> Optional[dict[str, Any]]:
        """Restituisce la configurazione del protocollo richiesto oppure None."""
        _, cfg = self.resolve_protocol(name)
        return cfg

    @staticmethod
    def _validate_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not isinstance(steps, list) or not steps:
            raise ValueError("Il protocollo deve contenere una lista non vuota di step.")
        cleaned: list[dict[str, Any]] = []
        for idx, step in enumerate(steps):
            if not isinstance(step, dict):
                raise ValueError(f"Lo step #{idx + 1} deve essere un dizionario.")
            step_type = str(step.get("type") or step.get("action_type") or "").strip().lower()
            if not step_type:
                raise ValueError(f"Lo step #{idx + 1} deve specificare il campo 'type'.")
            normalized = dict(step)
            normalized["type"] = step_type
            cleaned.append(normalized)
        return cleaned

    def save_protocol(
        self,
        name: str,
        steps: list[dict[str, Any]],
        *,
        description: str = "",
        aliases: Optional[list[str]] = None,
        overwrite: bool = True,
    ) -> dict[str, Any]:
        """Crea o aggiorna un protocollo a runtime e lo salva su `config/protocols.json`."""
        key = _normalize_protocol_key(name)
        if not key:
            raise ValueError("Il nome del protocollo non può essere vuoto.")
        cleaned_steps = self._validate_steps(steps)

        with self._lock:
            payload = self._read_raw_payload()
            protocols = payload.setdefault("protocols", {})
            if key in protocols and not overwrite:
                raise ValueError(f"Il protocollo '{key}' esiste già.")

            existing = protocols.get(key, {})
            entry = {
                "description": description or existing.get("description") or f"Protocollo personalizzato '{key}'.",
                "aliases": list(aliases) if aliases is not None else list(existing.get("aliases", [f"protocollo {key}"])),
                "steps": cleaned_steps,
            }
            protocols[key] = entry
            self._write_raw_payload(payload)
            logger.info("Protocollo '%s' salvato (%d step) in %s", key, len(cleaned_steps), self.config_path)
            return {"name": key, **entry}

    def update_protocol(
        self,
        name: str,
        *,
        steps: Optional[list[dict[str, Any]]] = None,
        description: Optional[str] = None,
        aliases: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        """Modifica parzialmente un protocollo esistente e persiste le modifiche."""
        resolved_key, existing = self.resolve_protocol(name)
        if not resolved_key or existing is None:
            raise KeyError(f"Protocollo '{name}' non trovato.")

        new_steps = self._validate_steps(steps) if steps is not None else list(existing.get("steps", []))
        new_desc = description if description is not None else str(existing.get("description", ""))
        new_aliases = list(aliases) if aliases is not None else list(existing.get("aliases", []))

        return self.save_protocol(
            resolved_key,
            new_steps,
            description=new_desc,
            aliases=new_aliases,
            overwrite=True,
        )

    def delete_protocol(self, name: str) -> bool:
        """Elimina un protocollo da `config/protocols.json`. Restituisce True se rimosso."""
        resolved_key, _ = self.resolve_protocol(name)
        if not resolved_key:
            return False
        with self._lock:
            payload = self._read_raw_payload()
            protocols = payload.get("protocols", {})
            if resolved_key not in protocols:
                return False
            del protocols[resolved_key]
            self._write_raw_payload(payload)
            logger.info("Protocollo '%s' eliminato da %s", resolved_key, self.config_path)
            return True

    # ── Esecuzione asincrona con isolamento errori ───────────────────────────

    async def run_protocol(self, name: str) -> ProtocolReport:
        """
        Esegue tutti gli step del protocollo in sequenza asincrona.
        Un errore in un singolo step viene catturato, registrato nei log e riportato
        nel `ProtocolReport` senza interrompere l'esecuzione degli step successivi.
        """
        resolved_key, cfg = self.resolve_protocol(name)
        if not resolved_key or cfg is None:
            available = ", ".join(sorted(self.load_protocols().keys())) or "nessuno"
            return ProtocolReport(
                protocol_name=str(name),
                ok=False,
                error=f"Protocollo '{name}' non trovato. Disponibili: {available}.",
            )

        steps = list(cfg.get("steps", []))
        results: list[StepResult] = []
        logger.info("Avvio protocollo '%s' (%d step)", resolved_key, len(steps))
        if self.ui and hasattr(self.ui, "write_log"):
            try:
                self.ui.write_log(f"PROTOCOL: Avvio '{resolved_key}' ({len(steps)} step)...")
            except Exception:
                pass

        for idx, step in enumerate(steps):
            step_type = str(step.get("type", "unknown")).strip().lower()
            t0 = time.perf_counter()
            try:
                msg = await self._execute_step(step_type, step)
                elapsed = (time.perf_counter() - t0) * 1000.0
                results.append(
                    StepResult(
                        index=idx,
                        step_type=step_type,
                        ok=True,
                        message=str(msg or "Completato."),
                        duration_ms=elapsed,
                    )
                )
            except Exception as exc:
                elapsed = (time.perf_counter() - t0) * 1000.0
                logger.error(
                    "Protocollo '%s' step #%d (%s) fallito: %s",
                    resolved_key,
                    idx + 1,
                    step_type,
                    exc,
                )
                results.append(
                    StepResult(
                        index=idx,
                        step_type=step_type,
                        ok=False,
                        error=str(exc),
                        duration_ms=elapsed,
                    )
                )

        report = ProtocolReport(
            protocol_name=resolved_key,
            ok=all(r.ok for r in results),
            steps=results,
        )
        if self.ui and hasattr(self.ui, "write_log"):
            try:
                self.ui.write_log(
                    f"PROTOCOL: '{resolved_key}' concluso ({report.succeeded}/{report.total} OK)."
                )
            except Exception:
                pass
        return report

    async def _execute_step(self, step_type: str, step: dict[str, Any]) -> str:
        # 1. Handler iniettati / sovrascritti a runtime (es. test o estensioni)
        if step_type in self._custom_handlers:
            handler = self._custom_handlers[step_type]
            res = handler(step)
            if inspect.isawaitable(res):
                res = await res
            return str(res or "Completato.")

        # 2. Dispatcher dei tipi di step nativi
        builtin = {
            "session_mode": self._step_session_mode,
            "pomodoro": self._step_pomodoro,
            "music": self._step_music,
            "hud": self._step_hud,
            "open_app": self._step_open_app,
            "close_apps": self._step_close_apps,
            "dashboard_status": self._step_dashboard_status,
            "proactive_quiet": self._step_proactive_quiet,
            "speak": self._step_speak,
            "delay": self._step_delay,
        }
        handler = builtin.get(step_type)
        if handler is None:
            raise ValueError(f"Tipo di step non supportato: '{step_type}'.")
        return await handler(step)

    # ── Handler nativi per ciascun dominio ───────────────────────────────────

    async def _step_session_mode(self, step: dict[str, Any]) -> str:
        focus = bool(step.get("focus_mode", False))
        study = step.get("study_mode")
        proto = str(step.get("protocol", ""))
        if self.session_state is None:
            return "SessionState non collegato (stato locale aggiornato)."

        if hasattr(self.session_state, "set_focus_mode"):
            self.session_state.set_focus_mode(focus, protocol=proto)
        else:
            setattr(self.session_state, "focus_mode", focus)

        if study is not None and hasattr(self.session_state, "set_study_mode"):
            self.session_state.set_study_mode(bool(study), action=proto if study else "", topic="")

        st = "attiva" if focus else "disattivata"
        return f"Modalità Focus {st}."

    async def _step_pomodoro(self, step: dict[str, Any]) -> str:
        action = str(step.get("action", "start")).strip().lower()
        mode = str(step.get("mode", "intense")).strip().lower()
        duration = step.get("duration_minutes")

        win = getattr(self.ui, "_win", self.ui) if self.ui is not None else None
        if action in ("start", "avvia", "inizia"):
            if win is not None and hasattr(win, "show_pomodoro"):
                try:
                    _invoke_ui_call(win, "show_pomodoro", mode, duration)
                except TypeError:
                    _invoke_ui_call(win, "show_pomodoro", mode)
                    if duration is not None and hasattr(win, "pomodoro_engine"):
                        win.pomodoro_engine.start(mode, duration_minutes=int(duration))
            elif win is not None and hasattr(win, "pomodoro_engine"):
                win.pomodoro_engine.start(mode, duration_minutes=int(duration) if duration is not None else None)
            else:
                from actions.pomodoro import pomodoro_action

                return await asyncio.to_thread(
                    pomodoro_action,
                    {"action": action, "mode": mode},
                    player=self.ui,
                )
            mins = int(duration) if duration is not None else (25 if mode == "light" else 45)
            return f"Timer Z.O.N.E. avviato ({mins} min, modalità {mode})."

        if action in ("pause", "pausa"):
            if win is not None and hasattr(win, "pomodoro_engine"):
                pe = win.pomodoro_engine
                state_snap = pe.get_state() if hasattr(pe, "get_state") else {"running": True}
                if state_snap.get("running", True) and state_snap.get("state", "IDLE") != "IDLE":
                    pe.pause()
                    return "Timer Z.O.N.E. messo in pausa."
                return "Timer Z.O.N.E. già in pausa o inattivo."
            from actions.pomodoro import pomodoro_action

            return await asyncio.to_thread(pomodoro_action, {"action": "pause"}, player=self.ui)

        if action in ("stop", "reset", "ferma"):
            if win is not None and hasattr(win, "hide_pomodoro"):
                _invoke_ui_call(win, "hide_pomodoro")
            elif win is not None and hasattr(win, "pomodoro_engine"):
                if action == "reset" and hasattr(win.pomodoro_engine, "reset"):
                    win.pomodoro_engine.reset()
                else:
                    win.pomodoro_engine.stop()
            else:
                from actions.pomodoro import pomodoro_action

                return await asyncio.to_thread(pomodoro_action, {"action": "stop"}, player=self.ui)
            return "Timer Z.O.N.E. fermato."

        from actions.pomodoro import pomodoro_action

        return await asyncio.to_thread(pomodoro_action, {"action": action, "mode": mode}, player=self.ui)

    async def _step_music(self, step: dict[str, Any]) -> str:
        from actions.music_player import async_play_music, control_music

        action = str(step.get("action", "play")).strip().lower()
        if action in ("play", "avvia", "riproduci"):
            query = str(step.get("query", "")).strip()
            if not query:
                raise ValueError("Lo step 'music' con action='play' richiede 'query'.")
            if step.get("volume") is not None:
                try:
                    await asyncio.to_thread(control_music, {"action": "volume", "volume": int(step["volume"])}, player=self.ui)
                except Exception:
                    pass
            return await async_play_music({"query": query}, player=self.ui)

        params: dict[str, Any] = {"action": action}
        if "volume" in step and step["volume"] is not None:
            params["volume"] = step["volume"]
        return await asyncio.to_thread(control_music, params, player=self.ui)

    async def _step_proactive_quiet(self, step: dict[str, Any]) -> str:
        """Attiva/disattiva la coda silenziosa Focus Autopilot e spinge lo stato al bridge remoto."""
        from actions.proactive import flush_global_pending_notes, set_global_focus_quiet_mode

        enabled = bool(step.get("enabled", True))
        show_summary = bool(step.get("show_summary", not enabled))
        set_global_focus_quiet_mode(enabled)

        dash = self.get_dashboard_cb() if callable(self.get_dashboard_cb) else None
        if dash is not None and hasattr(dash, "broadcast"):
            try:
                await dash.broadcast({"type": "focus_autopilot", "active": enabled})
            except Exception:
                pass

        if enabled:
            return "Coda silenziosa ProactiveEngine attivata (notifiche non critiche differite)."

        notes = flush_global_pending_notes() if show_summary else []
        if notes:
            summary_txt = "Note accodate durante la sessione Focus:\n" + "\n".join(f"- {n}" for n in notes)
            if self.ui is not None and hasattr(self.ui, "show_content"):
                _invoke_ui_call(self.ui, "show_content", "RIEPILOGO SESSIONE FOCUS", summary_txt)
            return f"Modalità silenziosa terminata. {len(notes)} note accodate mostrate in riepilogo."
        return "Modalità silenziosa terminata. Nessuna notifica accodata durante il focus."

    async def _step_hud(self, step: dict[str, Any]) -> str:
        mode = str(step.get("mode", "compact")).strip().lower()
        if self.ui is None:
            return f"HUD non collegato (modalità richiesta: {mode})."

        if mode in ("compact", "mini", "compatta"):
            if _invoke_ui_call(self.ui, "switch_to_mini"):
                return "HUD ridotto in modalità compatta."
            return "Metodo switch_to_mini non disponibile sulla UI."

        if mode in ("normal", "full", "normale", "restore"):
            if _invoke_ui_call(self.ui, "restore_from_mini"):
                return "HUD ripristinato in modalità normale."
            return "Metodo restore_from_mini non disponibile sulla UI."

        raise ValueError(f"Modalità HUD sconosciuta: '{mode}'. Usa 'compact' o 'normal'.")

    async def _step_open_app(self, step: dict[str, Any]) -> str:
        app_name = str(step.get("app_name", "")).strip()
        if not app_name:
            raise ValueError("Lo step 'open_app' richiede 'app_name'.")

        use_workspace = bool(step.get("use_workspace", False))
        extra_args = list(step.get("args", []))
        if use_workspace and app_name.lower() in ("vscode", "code", "visual studio code"):
            target_dir = str(self.workspace_dir)
            code_bin = shutil.which("code") or shutil.which("code.cmd")
            if code_bin:
                await asyncio.to_thread(
                    subprocess.Popen,
                    [code_bin, target_dir, *extra_args],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return f"VS Code avviato sul workspace '{self.workspace_dir.name}'."

        from actions.open_app import open_app

        return await asyncio.to_thread(open_app, {"app_name": app_name}, player=self.ui)

    async def _step_close_apps(self, step: dict[str, Any]) -> str:
        apps = [str(a).strip() for a in step.get("apps", []) if str(a).strip()]
        if not apps:
            return "Nessuna applicazione di distrazione configurata."

        def _terminate_targets() -> list[str]:
            try:
                import psutil
            except ImportError:
                return []

            targets_lower = [a.lower().replace(".exe", "") for a in apps]
            closed: list[str] = []
            for proc in psutil.process_iter(["name"]):
                try:
                    pname = (proc.info.get("name") or "").strip()
                    pname_lower = pname.lower()
                    if not pname_lower or pname_lower in _PROTECTED_PROCESSES:
                        continue
                    stem = pname_lower.removesuffix(".exe")
                    if any(t == stem or (len(t) >= 4 and t in stem) for t in targets_lower):
                        proc.terminate()
                        closed.append(pname)
                except Exception:
                    continue
            return sorted(set(closed))

        closed_apps = await asyncio.to_thread(_terminate_targets)
        if closed_apps:
            return f"Chiuse app di distrazione: {', '.join(closed_apps)}."
        return "Nessuna app di distrazione attiva rilevata."

    async def _step_dashboard_status(self, step: dict[str, Any]) -> str:
        port = int(step.get("port", 8000))
        dashboard = self.get_dashboard_cb() if callable(self.get_dashboard_cb) else None
        if dashboard is not None:
            get_url = getattr(dashboard, "get_url", None)
            url = get_url() if callable(get_url) else getattr(dashboard, "url", None)
            return f"Server dashboard attivo ({url or f'porta {port}'})."

        def _probe_port() -> bool:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.settimeout(0.35)
                return sock.connect_ex(("127.0.0.1", port)) == 0

        listening = await asyncio.to_thread(_probe_port)
        if listening:
            return f"Server dashboard raggiungibile su porta {port}."
        return f"Server dashboard non attivo su porta {port}."

    async def _step_speak(self, step: dict[str, Any]) -> str:
        text = str(step.get("text", "")).strip()
        if not text:
            return "Nessun testo vocale specificato."

        if callable(self.speak_cb):
            res = self.speak_cb(text)
            if inspect.isawaitable(res):
                await res
            return f"Conferma vocale inviata: '{text}'."

        try:
            from edge_voice_manager import OctaviaVoice

            await asyncio.to_thread(OctaviaVoice.speak, text)
            return f"Conferma vocale pronunciata: '{text}'."
        except Exception as exc:
            raise RuntimeError(f"Sintesi vocale non disponibile: {exc}") from exc

    async def _step_delay(self, step: dict[str, Any]) -> str:
        seconds = max(0.0, min(10.0, float(step.get("seconds", 0.5))))
        await asyncio.sleep(seconds)
        return f"Attesa completata ({seconds:.1f}s)."

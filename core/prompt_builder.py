"""
Generatore di prompt e configurazioni per Octavia AI.
Costruisce i prompt di sistema, gli elenchi delle funzionalità dei tool, i limiti operativi e LiveConnectConfig per Gemini.
Ottimizzato con caching in RAM per abbattere i tempi di I/O e la latenza di avvio turni.
"""
from __future__ import annotations

import json
import os
import platform as _platform
from datetime import datetime
from pathlib import Path
from typing import Any

from google.genai import types

from core.persona_loader import PersonaLoader, persona_loader
from memory.config_manager import (
    DEFAULT_PERSONA,
    get_active_persona,
    get_media_resolution,
    get_proactive_audio_enabled,
    get_turn_tuning,
    save_active_persona,
)
from memory.memory_manager import (
    format_identity_for_prompt,
    load_memory,
    retrieve_relevant_context as _retrieve_memory_context,
)

def get_base_dir() -> Path:
    return Path(__file__).resolve().parent.parent

BASE_DIR        = get_base_dir()
API_CONFIG_PATH = BASE_DIR / "config" / "api_keys.json"
PROMPT_PATH     = BASE_DIR / "core" / "prompt.txt"
PERSONAS_DIR    = BASE_DIR / "config" / "personas"

LIVE_MODEL          = "models/gemini-3.1-flash-live-preview"
DEFAULT_LIVE_VOICE  = "Aoede"
CHANNELS            = 1
SEND_SAMPLE_RATE    = 16000
RECEIVE_SAMPLE_RATE = 24000
WAKE_SLEEP_TIMEOUT  = 120.0  # secondi

# ── Cache in memoria per eliminare letture ripetute su disco e computazioni ──
_CACHED_PROMPT: str | None = None
_CACHED_PROMPT_MTIME: float = 0.0

_CACHED_TOOLS_KEY: Any = None
_CACHED_TOOLS_DESC: str = ""

_CACHED_CONFIG: dict | None = None
_CACHED_CONFIG_MTIME: float = 0.0


def describe_tools(declarations: list[Any], max_desc_chars: int = 110) -> str:
    """Elenco compatto (1 riga per tool, prima frase max ~110 char) per evitare la doppia
    serializzazione verbosa dei tool già dichiarati integralmente in `function_declarations`.
    """
    global _CACHED_TOOLS_KEY, _CACHED_TOOLS_DESC
    decl_key = (
        max_desc_chars,
        tuple(
            (d.get("name") if isinstance(d, dict) else getattr(d, "name", ""))
            for d in (declarations or ())
        ),
    )
    if _CACHED_TOOLS_KEY == decl_key and _CACHED_TOOLS_DESC:
        return _CACHED_TOOLS_DESC

    lines = []
    for d in declarations or ():
        try:
            name = d.get("name") if isinstance(d, dict) else getattr(d, "name", None)
            desc = (d.get("description") if isinstance(d, dict)
                    else getattr(d, "description", "")) or ""
        except Exception:
            continue
        if not name:
            continue
        desc = " ".join(str(desc).split())
        if desc:
            # Taglia alla prima frase se ragionevole, altrimenti al limite compatto
            dot_idx = desc.find(". ")
            if 15 <= dot_idx <= max_desc_chars:
                short = desc[:dot_idx + 1]
            elif len(desc) > max_desc_chars:
                short = desc[:max_desc_chars - 1].rstrip(" ,;:-") + "…"
            else:
                short = desc
            lines.append(f"- {name}: {short}")
        else:
            lines.append(f"- {name}")
    _CACHED_TOOLS_KEY = decl_key
    _CACHED_TOOLS_DESC = "\n".join(lines)
    return _CACHED_TOOLS_DESC


def describe_limits(has_vision: bool, has_mic: bool) -> str:
    """L'altra metà dell'autoconsapevolezza: cosa è fuori portata e perché."""
    out = [
        "- Anything not listed above is outside your reach. Say so in one clause "
        "and offer the nearest thing you can actually do — never mime an action "
        "you cannot take, and never report a result you did not get.",
        "- You act on this machine only. You cannot reach the user's other "
        "devices, accounts or hardware except through the tools listed above.",
        "- You remember what is in the memory block and what has been said this "
        "session. Anything else you were told before is gone unless it was saved.",
    ]
    if has_vision:
        out.append(
            "- Your sight is not continuous. You see nothing until you call a "
            "vision tool, and then only that single frame at that moment — you "
            "cannot watch, monitor or notice something changing on screen.")
    else:
        out.append("- You have no sight at all in this build.")
    if has_mic:
        out.append(
            "- You hear nothing while the microphone is muted, and you cannot "
            "unmute it yourself.")
    return "\n".join(out)


def render_prompt(template: str, values: dict) -> str:
    """Sostituisce i {token} nel template del prompt."""
    out = template or ""
    for key, val in values.items():
        out = out.replace("{" + key + "}", str(val))
    return out


def _load_cached_config() -> dict:
    """Carica la configurazione API/Utente mantenendola in cache via mtime."""
    global _CACHED_CONFIG, _CACHED_CONFIG_MTIME
    try:
        if API_CONFIG_PATH.exists():
            mtime = API_CONFIG_PATH.stat().st_mtime
            if _CACHED_CONFIG is not None and mtime == _CACHED_CONFIG_MTIME:
                return _CACHED_CONFIG
            _CACHED_CONFIG = json.loads(API_CONFIG_PATH.read_text(encoding="utf-8"))
            _CACHED_CONFIG_MTIME = mtime
            return _CACHED_CONFIG
    except Exception:
        pass
    return _CACHED_CONFIG or {}


def get_api_key() -> str:
    cfg = _load_cached_config()
    return cfg.get("gemini_api_key", "")


def load_system_prompt() -> str:
    """Carica il system prompt con cache in RAM verificando timestamp di modifica."""
    global _CACHED_PROMPT, _CACHED_PROMPT_MTIME
    try:
        if PROMPT_PATH.exists():
            mtime = PROMPT_PATH.stat().st_mtime
            if _CACHED_PROMPT is not None and mtime == _CACHED_PROMPT_MTIME:
                return _CACHED_PROMPT
            _CACHED_PROMPT = PROMPT_PATH.read_text(encoding="utf-8")
            _CACHED_PROMPT_MTIME = mtime
            return _CACHED_PROMPT
    except Exception:
        pass
    if _CACHED_PROMPT:
        return _CACHED_PROMPT
    return (
        "Sei Octavia, un'assistente AI avanzata e femminile. "
        "Rispondi sempre in italiano in modo conciso, diretto e naturale. "
        "Usa sempre gli strumenti forniti per completare i comandi richiesti."
    )


def _sanitize_persona_name(name: str | None) -> str:
    raw = str(name or "").strip().lower()
    cleaned = "".join(ch for ch in raw if ch.isalnum() or ch in ("_", "-"))
    return cleaned or DEFAULT_PERSONA


def list_personas(personas_dir: Path | None = None) -> list[str]:
    """Elenca i nomi delle personas disponibili in `config/personas/*.md`."""
    loader = PersonaLoader(personas_dir=personas_dir) if personas_dir is not None else persona_loader
    return loader.list_personas()


def load_persona_prompt(
    name: str | None = None,
    *,
    personas_dir: Path | None = None,
) -> tuple[str, str]:
    """
    Delega a `PersonaLoader` il caricamento del file Markdown della persona attiva
    con fallback sicuro su `octavia.md` o stringa vuota.
    Restituisce `(nome_risolto, contenuto_markdown)`.
    """
    pdir = Path(personas_dir) if personas_dir is not None else persona_loader.personas_dir
    requested = _sanitize_persona_name(name) if name is not None else get_active_persona()
    loader = PersonaLoader(personas_dir=pdir, default_persona=DEFAULT_PERSONA)
    if loader.set_persona(requested):
        return loader.active_persona, loader.load_active_prompt()
    loader.set_persona(DEFAULT_PERSONA)
    return DEFAULT_PERSONA, loader.load_active_prompt()


class PromptBuilder:
    """Costruisce le istruzioni di sistema e LiveConnectConfig per la sessione Gemini."""

    def __init__(
        self,
        assistant_name: str = "Octavia",
        semantic_index: Any = None,
        awareness_tracker: Any = None,
        persona: str | None = None,
    ):
        self.assistant_name = assistant_name
        self._semantic_index = semantic_index
        self._awareness_tracker = awareness_tracker
        self._persona: str | None = _sanitize_persona_name(persona) if persona else None

    def get_persona(self) -> str:
        """Restituisce la persona attiva (override runtime → env → preferences → 'octavia')."""
        return self._persona or get_active_persona()

    def set_persona(self, name: str, *, persist: bool = False) -> str:
        """Imposta la persona attiva a runtime (e opzionalmente la salva in `preferences.json`)."""
        clean = _sanitize_persona_name(name)
        if persona_loader.set_persona(clean):
            self._persona = persona_loader.active_persona
        else:
            self._persona = DEFAULT_PERSONA
        if persist:
            save_active_persona(self._persona)
        return self._persona

    def retrieve_relevant_context(self, query: str, top_k: int = 5) -> str:
        """
        Recupera i soli `top_k` frammenti semanticamente pertinenti alla richiesta
        corrente dell'utente da `memory/vault/` e `memory/long_term.json`.
        """
        return _retrieve_memory_context(query, top_k=top_k, index=self._semantic_index)

    def build_config(
        self,
        tool_declarations: list[dict],
        resume_handle: str | None = None,
        enhanced_live: bool = True,
        tuned_live: bool = True,
        single_turn_context: bool = True,
        query: str = "",
        top_k: int = 5,
        awareness_context: str = "",
        persona: str | None = None,
    ) -> types.LiveConnectConfig:
        _cfg = _load_cached_config()
        self.assistant_name = (_cfg.get("assistant_name") or "Octavia").strip()
        user_name = (_cfg.get("user_name") or "").strip()

        memory = load_memory()
        # Mantiene fissi nel prompt solo i dati essenziali d'identità (evita dump completi)
        mem_str = format_identity_for_prompt(memory)
        rag_ctx = self.retrieve_relevant_context(query, top_k=top_k) if query else ""
        sys_prompt = load_system_prompt()

        now      = datetime.now()
        time_str = now.strftime("%A, %d %B %Y — %H:%M")
        time_ctx = (
            f"[DATA E ORA ATTUALE]\n"
            f"Adesso è: {time_str}\n"
            f"Usa questo dato per calcolare gli orari esatti dei promemoria.\n\n"
        )

        user_label = user_name or "Romano"
        identity_ctx = (
            f"[IDENTITÀ E REGOLE DI RISPOSTA (PRIORITÀ ASSOLUTA)]\n"
            f"- Il tuo nome è {self.assistant_name} (assistente femminile). L'interlocutore si chiama {user_label}.\n"
            f"- Comunica sempre in lingua italiana.\n"
            f"- DIVIETO DI PRESENTAZIONE: Non dire MAI 'Sono {self.assistant_name}', 'Mi chiamo {self.assistant_name}' o 'Sono la tua assistente'. L'utente sa già chi sei.\n"
            f"- DIVIETO DI SALUTI ALL'INIZIO DELLE RISPOSTE: Non iniziare MAI la risposta con un saluto ('Ciao', 'Buongiorno', 'Salve', 'Ciao {user_label}'). Non salutare a meno che l'utente non ti abbia salutato per primo in quel turno.\n"
            f"- DIVIETO DI FORMULE FISSE E DI STATO: Non usare MAI formule come 'Sistema online', 'Sistemi online', 'Sistemi pronti', 'Operativa', 'Connessione attiva', 'Sono pronta', 'Certamente', 'D'accordo', 'Comando ricevuto'.\n"
            f"- RISPOSTA PURA E DIRETTA: Inizia SEMPRE la risposta direttamente dal contenuto richiesto o dall'esito dell'azione, dal primissimo carattere, senza alcun preambolo o convenevole.\n"
            f"- ISOLAMENTO DEL TURNO (SINGLE-TURN CONTEXT): Ogni richiesta dell'utente è autonoma. Rispondi unicamente al comando attuale ignorando residui o discorsi dei turni precedenti a meno che l'utente non li richiami espressamente.\n"
            f"- PROTOCOLLO S.T.R.A.T.O.S. (MULTITASKING SOLO SU RICHIESTA ESPLICITA): Durante le partite attive a scacchi, dedicati primariamente al gioco e all'analisi strategica. Esegui compiti esterni, ricerche o comandi SOLO su richiesta esplicita di {user_label}. Non avviare task autonomi o distrazioni di tua iniziativa.\n\n"
        )

        names = {
            (d.get("name") if isinstance(d, dict) else getattr(d, "name", ""))
            for d in tool_declarations
        }
        platform_str = f"{_platform.system()} {_platform.release()}".strip()
        sys_prompt = render_prompt(sys_prompt, {
            "assistant_name": self.assistant_name,
            "user_name": user_label,
            "platform": platform_str,
            "capabilities": describe_tools(tool_declarations),
            "limits": describe_limits(
                has_vision="screen_process" in names,
                has_mic=True,
            ),
        })

        selected_persona = _sanitize_persona_name(persona) if persona else self._persona
        persona_name, persona_raw = load_persona_prompt(selected_persona)
        persona_ctx = ""
        if persona_raw:
            rendered_persona = render_prompt(persona_raw, {
                "assistant_name": self.assistant_name,
                "user_name": user_label,
                "platform": platform_str,
            })
            persona_ctx = f"\n[STILE E PERSONA ATTIVA: {persona_name}]\n{rendered_persona}\n"

        awareness_ctx = (awareness_context or "").strip()
        if not awareness_ctx:
            tracker = self._awareness_tracker
            if tracker is None:
                try:
                    from core.system_awareness import get_default_tracker
                    tracker = get_default_tracker()
                except Exception:
                    tracker = None
            if tracker is not None:
                try:
                    awareness_ctx = (tracker.get_prompt_context() or "").strip()
                except Exception:
                    awareness_ctx = ""

        parts = [time_ctx, identity_ctx]
        if awareness_ctx:
            parts.append(awareness_ctx + "\n")
        if mem_str:
            parts.append(mem_str)
        if rag_ctx:
            parts.append(rag_ctx)
        parts.append(sys_prompt)
        if persona_ctx:
            parts.append(persona_ctx)

        cfg: dict[str, Any] = dict(
            response_modalities=["AUDIO"],
            output_audio_transcription={},
            input_audio_transcription={},
            system_instruction="\n".join(parts),
            tools=[{"function_declarations": tool_declarations}],
            session_resumption=(
                types.SessionResumptionConfig()
                if single_turn_context
                else types.SessionResumptionConfig(handle=resume_handle)
            ),
            context_window_compression=(
                types.ContextWindowCompressionConfig(
                    trigger_tokens=6000,
                    sliding_window=types.SlidingWindow(target_tokens=1500),
                )
                if single_turn_context
                else types.ContextWindowCompressionConfig(
                    trigger_tokens=25000,
                    sliding_window=types.SlidingWindow(target_tokens=4000),
                )
            ),
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(
                        voice_name=DEFAULT_LIVE_VOICE
                    )
                )
            ),
        )

        if enhanced_live and get_proactive_audio_enabled():
            cfg["proactivity"] = types.ProactivityConfig(proactive_audio=True)

        if tuned_live:
            cfg.update(self.build_tuning_config())

        return types.LiveConnectConfig(**cfg)

    def build_tuning_config(self) -> dict[str, Any]:
        """Parametri opzionali per la sensibilità del turn-taking e la risoluzione dei file multimediali."""
        out: dict[str, Any] = {}
        turn = get_turn_tuning() or {}
        if turn.get("enabled", True):
            detect = types.AutomaticActivityDetection(
                silence_duration_ms=int(turn.get("silence_ms", 500)),
                prefix_padding_ms=int(turn.get("prefix_ms", 200)),
            )
            end_sens = str(turn.get("end_sensitivity", "default")).lower()
            start_sens = str(turn.get("start_sensitivity", "default")).lower()
            if end_sens == "high":
                detect.end_of_speech_sensitivity = types.EndSensitivity.END_SENSITIVITY_HIGH
            elif end_sens == "low":
                detect.end_of_speech_sensitivity = types.EndSensitivity.END_SENSITIVITY_LOW
            if start_sens == "high":
                detect.start_of_speech_sensitivity = types.StartSensitivity.START_SENSITIVITY_HIGH
            elif start_sens == "low":
                detect.start_of_speech_sensitivity = types.StartSensitivity.START_SENSITIVITY_LOW
            out["realtime_input_config"] = types.RealtimeInputConfig(
                automatic_activity_detection=detect
            )

        res = str(get_media_resolution() or "default").lower()
        res_map = {
            "low":    types.MediaResolution.MEDIA_RESOLUTION_LOW,
            "medium": types.MediaResolution.MEDIA_RESOLUTION_MEDIUM,
            "high":   types.MediaResolution.MEDIA_RESOLUTION_HIGH,
        }
        if res in res_map:
            out["media_resolution"] = res_map[res]

        return out

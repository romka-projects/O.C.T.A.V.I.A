"""
Dispatcher degli strumenti per Octavia AI.
Dichiara i tool inline e instrada le chiamate ad azioni, plugin e comandi di sistema.
"""
from __future__ import annotations

import asyncio
import time
import traceback
from pathlib import Path
from typing import Any, Callable

from google.genai import types

from actions.background_monitor import add_monitor, list_monitors, remove_monitor
from actions.screen_processor import (
    _capture_camera,
    _capture_screen,
    analyze_screen_context,
    format_screen_context_result,
)
from actions.system_monitor import get_system_status
from core import undo as undo_stack
from core.action_loader import discover_actions
from core.logger import get_logger
from core.mcp_client import McpManager
from core.plugin_loader import discover_plugins
from core.protocol_runner import ProtocolRunner
from memory.memory_manager import search_memory, update_memory

logger = get_logger("core")

TOOL_DECLARATIONS = [
    {
        "name": "open_stratos_chess",
        "description": (
            "Opens the S.T.R.A.T.O.S. interactive chessboard in the central HUD with rules and suggestions underneath the activity log. "
            "Call when the user wants to play chess, start a chess game, opens stratos, or challenges Octavia to chess."
        ),
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "close_stratos_chess",
        "description": "Closes the S.T.R.A.T.O.S. central chessboard and restores standard HUD layout.",
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "analyze_last_stratos_game",
        "description": (
            "Analizza l'ultima partita di scacchi S.T.R.A.T.O.S. salvata in PGN, identifica i 3 momenti "
            "più critici (Blunder o Mistake), li archivia in stratos_blunders.json ed evidenzia sulla scacchiera "
            "la mossa sbagliata e la migliore spiegandola a voce. "
            "Chiamalo quando l'utente dice 'analizza ultima partita', 'rivedi i miei errori a scacchi', "
            "'analisi post-partita stratos', o chiede dove ha sbagliato a scacchi."
        ),
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "start_stratos_blunder_puzzle",
        "description": (
            "Avvia la modalità 'Puzzle dai tuoi errori' di S.T.R.A.T.O.S., caricando sulla scacchiera "
            "una posizione critica reale estratta dagli errori passati dell'utente in stratos_blunders.json "
            "e sfidandolo a trovare la mossa migliore per riscattarsi. "
            "Chiamalo quando l'utente dice 'puzzle dai miei errori', 'fammi un puzzle di scacchi', "
            "'allenamento errori stratos', o 'voglio riscattarmi a scacchi'."
        ),
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "show_music_hud",
        "description": (
            "Mostra in primo piano sullo schermo il mini-widget HUD della musica di Octavia. "
            "Chiamalo quando l'utente dice: 'mostra che cosa stai riproducendo', 'mostra musica', "
            "'apri widget musica', 'mostra canzone', 'visualizza brano'."
        ),
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "hide_music_hud",
        "description": (
            "Nasconde il mini-widget HUD della musica dallo schermo SENZA interrompere la riproduzione audio "
            "e senza alterare gli altri pannelli dell'HUD. Chiamalo quando l'utente dice: "
            "'nascondi', 'nascondi musica', 'chiudi widget musica', 'togli widget musica'."
        ),
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "toggle_chat_visibility",
        "description": (
            "Nasconde o mostra la cronologia messaggi della chat di dialogo nell'HUD desktop di Octavia, "
            "lasciando visibili il pannello Notifiche superiore e la barra rapida di inserimento. "
            "Chiamalo quando l'utente dice 'nascondi chat', 'chiudi chat', 'mostra chat', 'riapri chat' o 'toggle chat'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": "'hide' per nascondere, 'show' per mostrare, 'toggle' (default) per invertire.",
                },
            },
        },
    },
    {
        "name": "vocal_exam",
        "description": (
            "Modalità Interrogazione Vocale universitaria basata sullo schedulatore SM-2 (Anki). "
            "Chiamalo quando l'utente chiede di essere interrogato, di ripassare per un esame "
            "('interrogami', 'fammi un'interrogazione', 'ripassiamo', 'cosa devo ripassare oggi'), "
            "oppure quando fornisce la risposta alla domanda d'esame per valutarla con correzioni "
            "precise e aggiornare l'intervallo di ripasso."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": (
                        "'start' (pesca l'argomento in scadenza SM-2 e formula una domanda d'esame orale), "
                        "'answer' (valuta la risposta dell'utente, corregge eventuali lacune e aggiorna SM-2), "
                        "'status' (riepiloga quanti argomenti sono in scadenza oggi)."
                    ),
                },
                "subject": {
                    "type": "STRING",
                    "description": "Materia o filtro opzionale (es. 'Biologia', 'Biochimica').",
                },
                "user_answer": {
                    "type": "STRING",
                    "description": "Risposta pronunciata o scritta dall'utente quando action='answer'.",
                },
                "topic_id": {
                    "type": "STRING",
                    "description": "ID opzionale dell'argomento SM-2 (se omesso usa la domanda attiva).",
                },
                "quality": {
                    "type": "INTEGER",
                    "description": "Voto opzionale SM-2 da 0 a 5 (se omesso viene calcolato automaticamente).",
                },
            },
            "required": ["action"],
        },
    },
    {
        "name": "system_status",
        "description": (
            "Returns real-time system metrics: CPU usage, RAM, GPU load, CPU temperature, "
            "uptime, and process count. Use when the user asks about computer performance, "
            "temperature, memory, or resource usage."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {},
        },
    },
    {
        "name": "screen_process",
        "description": (
            "Captures the screen or webcam image and lets you analyze it. "
            "MUST be called when user asks what is on screen, what you see, "
            "look at camera, analyze my screen, etc. "
            "You have NO visual ability without this tool. "
            "After the image is captured it is sent directly to you — describe what you see and answer the user's question. "
            "When using camera: the live view stays open until user says close it or calls close_camera."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "angle": {"type": "STRING", "description": "'screen' to capture display, 'camera' for webcam. Default: 'screen'"},
                "text":  {"type": "STRING", "description": "The question or instruction about the captured image"},
            },
            "required": ["text"],
        },
    },
    {
        "name": "analyze_screen_context",
        "description": (
            "Active Vision & Screen Context: cattura miratamente la finestra attiva in primo piano "
            "(IDE/terminale, PDF/browser scientifico o app generica), rileva automaticamente il contesto "
            "dal titolo e dal processo e fornisce un'analisi mirata. "
            "In IDE/terminale diagnostica traceback/errori di sintassi e copia una fix concisa negli appunti; "
            "su PDF/pagine di studio riassume concetti chiave, traduce termini tecnici ed estrae punti d'esame Prism Study. "
            "Chiamalo quando l'utente dice 'Guarda qui', 'Controlla questo errore', 'Riassumi questa pagina', "
            "'Analizza questa finestra' o 'Cosa significa questo codice/slide'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "mode": {
                    "type": "STRING",
                    "description": "Modalità di analisi: 'auto' (predefinita, rilevamento automatico), 'code' (IDE/terminale), 'study' (PDF/studio), 'general'.",
                },
                "custom_question": {
                    "type": "STRING",
                    "description": "Eventuale domanda specifica dell'utente sulla finestra attiva.",
                },
            },
            "required": [],
        },
    },
    {
        "name": "close_camera",
        "description": (
            "Closes the live camera view shown on screen. "
            "Call when the user says (in ANY language): close camera, stop camera, "
            "turn off camera, that's creepy, etc."
        ),
        "parameters": {"type": "OBJECT", "properties": {}, "required": []},
    },
    {
        "name": "manage_monitor",
        "description": (
            "Add, remove, or list background monitoring topics. "
            "Octavia checks these topics once a day and alerts the user when there is a new development. "
            "Use 'add' when the user says 'monitor X', 'track X', 'follow X'. "
            "Use 'remove' when the user says 'stop monitoring X'. "
            "Use 'list' when the user asks what is being monitored. "
            "Do NOT add crypto, financial, or trading topics."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type":        "STRING",
                    "description": "add | remove | list",
                },
                "topic": {
                    "type":        "STRING",
                    "description": "Topic to monitor or stop monitoring (e.g. 'space exploration', 'AI news')",
                },
            },
            "required": ["action"],
        },
    },
    {
        "name": "sleep_octavia",
        "description": (
            "Mette Octavia in standby / modalità riposo. "
            "Chiamalo quando l'utente saluta ('ciao', 'buonanotte', 'a dopo', 'a presto', 'ci vediamo'), "
            "dice 'vai in standby', 'riposati', 'dormi', 'basta per adesso', 'stop' o vuole terminare "
            "temporaneamente la conversazione. Octavia rimarrà aperta in background sul desktop, "
            "pronta a risvegliarsi quando richiamata con 'Hey Octavia' o con un click sul nucleo."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {},
        },
    },
    {
        "name": "shutdown_octavia",
        "description": (
            "Chiude completamente l'applicazione desktop di Octavia ed esce dal processo. "
            "Chiamalo SOLO ed ESCLUSIVAMENTE quando l'utente comanda in modo esplicito e inequivocabile di "
            "chiudere o uscire dall'applicazione (es. 'chiudi applicazione', 'esci dal programma', "
            "'termina applicazione', 'chiudi la finestra di Octavia'). "
            "NON chiamarlo MAI per saluti di routine ('ciao', 'buonanotte', 'a dopo'), pause o 'stop': "
            "per quelli chiama SEMPRE 'sleep_octavia'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {},
        },
    },
    {
        "name": "save_memory",
        "description": (
            "Save an important personal fact about the user to long-term memory. "
            "Call this silently whenever the user reveals something worth remembering: "
            "name, age, city, job, preferences, hobbies, relationships, projects, or future plans. "
            "Do NOT call for: weather, reminders, searches, or one-time commands. "
            "Do NOT announce that you are saving — just call it silently. "
            "Values must be in English regardless of the conversation language."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "category": {
                    "type": "STRING",
                    "description": (
                        "identity — name, age, birthday, city, job, language, nationality | "
                        "preferences — favorite food/color/music/film/game/sport, hobbies | "
                        "projects — active projects, goals, things being built | "
                        "relationships — friends, family, partner, colleagues | "
                        "wishes — future plans, things to buy, travel dreams | "
                        "notes — habits, schedule, anything else worth remembering"
                    ),
                },
                "key":   {"type": "STRING", "description": "Short snake_case key (e.g. name, favorite_food, sister_name)"},
                "value": {"type": "STRING", "description": "Concise value in English (e.g. Romano, pizza, older sister)"},
            },
            "required": ["category", "key", "value"],
        },
    },
    {
        "name": "recall_memory",
        "description": (
            "Look up a fact you have stored about the user but which is NOT in "
            "the memory block of your system prompt. "
            "The prompt lists the keys it did not have room for under "
            "'[ALSO REMEMBERED]' — if the user asks about anything named there, "
            "call this FIRST. "
            "Also call it before saying you do not know something personal, and "
            "when the user asks what you remember about them (leave query empty "
            "for everything). "
            "This is a local file search: it is instant and costs nothing."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {
                    "type": "STRING",
                    "description": (
                        "Keyword to search for — a name, a topic, a category "
                        "(e.g. 'mario', 'coffee', 'projects'). "
                        "Leave empty to list everything stored."
                    ),
                },
            },
            "required": [],
        },
    },
    {
        "name": "undo",
        "description": (
            "Reverse the last change YOU made to this computer — a file you "
            "moved, renamed, created or wrote, or a setting you changed such as "
            "volume, brightness, dark mode or WiFi. "
            "Call this whenever the user says undo, revert, take it back, put it "
            "back, cancel that, or tells you that you did the wrong thing, in ANY "
            "language. "
            "Use action='list' when they ask what can be undone. "
            "This only covers your own actions — it is not the Ctrl+Z of whatever "
            "application is on screen (that is computer_settings with action 'undo')."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": "undo (default) — reverse the last change | list — show what can be undone",
                },
            },
            "required": [],
        },
    },
    {
        "name": "reset_context",
        "description": (
            "Azzera completamente il contesto di memoria a breve termine e la cronologia della sessione attiva. "
            "Chiamalo quando l'utente dice 'resetta il contesto', 'dimentica quello di cui stavamo parlando', "
            "'cambiamo argomento da zero', 'nuova conversazione', 'cancella contesto', o quando richiede "
            "espressamente di iniziare una nuova conversazione pulita senza alcun ricordo dei turni precedenti."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "reason": {
                    "type": "STRING",
                    "description": "Motivo del reset (es. 'richiesta utente', 'cambio argomento')",
                },
            },
            "required": [],
        },
    },
    {
        "name": "run_protocol",
        "description": (
            "Esegue un protocollo multi-azione dichiarativo definito in config/protocols.json "
            "(es. 'studio', 'dev', 'standby' o protocolli personalizzati) coordinando timer Z.O.N.E., "
            "musica, applicazioni, stato Focus/SessionState e layout dell'HUD. "
            "Chiamalo quando l'utente dice 'Attiva Protocollo Studio', 'Avvia protocollo dev', "
            "'Protocollo standby', 'modalità deep work', o richiama per nome qualsiasi protocollo salvato."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "name": {
                    "type": "STRING",
                    "description": "Nome o alias del protocollo da eseguire (es. 'studio', 'dev', 'standby').",
                },
            },
            "required": ["name"],
        },
    },
    {
        "name": "save_protocol",
        "description": (
            "Crea o aggiorna a runtime un protocollo multi-azione personalizzato salvandolo in config/protocols.json. "
            "Chiamalo quando l'utente dice 'Crea un nuovo protocollo', 'Salva questo protocollo', "
            "'Modifica il protocollo X' specificando nome e sequenza di step (es. session_mode, pomodoro, "
            "music, hud, open_app, close_apps, dashboard_status, speak)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "name": {
                    "type": "STRING",
                    "description": "Nome univoco del protocollo (es. 'lettura', 'relax', 'lab').",
                },
                "steps": {
                    "type": "ARRAY",
                    "description": (
                        "Lista ordinata di step JSON (ciascuno con 'type': 'session_mode' | 'pomodoro' | "
                        "'music' | 'hud' | 'open_app' | 'close_apps' | 'dashboard_status' | 'speak')."
                    ),
                    "items": {"type": "OBJECT"},
                },
                "description": {
                    "type": "STRING",
                    "description": "Breve descrizione opzionale dello scopo del protocollo.",
                },
                "aliases": {
                    "type": "ARRAY",
                    "description": "Lista opzionale di frasi/alias vocali per attivare il protocollo.",
                    "items": {"type": "STRING"},
                },
            },
            "required": ["name", "steps"],
        },
    },
    {
        "name": "reload_modules",
        "description": (
            "Ricarica a caldo (Hot-Reload) tutti i plugin in plugins/ e le azioni in actions/ tramite "
            "importlib.reload senza riavviare l'applicazione né perdere SessionState o la memoria attiva. "
            "Chiamalo quando l'utente dice 'Ricarica i moduli', 'Aggiorna plugin', 'Ricarica azioni' o 'Hot reload'."
        ),
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "diagnose_last_error",
        "description": (
            "Sistema di Auto-Diagnosi integrato: legge l'ultimo traceback da logs/errors.log e genera "
            "una spiegazione chiara con suggerimento di fix (action='diagnose'), oppure restituisce "
            "lo stato di salute completo di O.C.T.A.V.I.A. (action='health'). "
            "Chiamalo quando l'utente dice 'Cosa è andato storto?', 'Esegui diagnostica', "
            "'Controlla gli errori' o 'Stato di salute del sistema'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": "'diagnose' (default) per analizzare l'ultimo errore, oppure 'health' per la telemetria di salute completa.",
                },
            },
            "required": [],
        },
    },
    {
        "name": "android_pilot",
        "description": (
            "Controlla lo smartphone Android associato tramite Pilot Mode (Servizio di Accessibilità opt-in): "
            "legge i testi sullo schermo, clicca un elemento per testo, scorre in alto/basso o torna alla Home/Indietro. "
            "Chiamalo quando l'utente chiede di leggere lo schermo del telefono o interagire con l'app Android connessa."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": "Azione Pilot: 'read_screen' | 'click_text' | 'scroll_down' | 'scroll_up' | 'go_home' | 'go_back'.",
                },
                "target": {
                    "type": "STRING",
                    "description": "Testo dell'elemento da cliccare quando action='click_text'.",
                },
            },
            "required": ["action"],
        },
    },
    {
        "name": "set_persona",
        "description": (
            "Cambia la personalità/registro attivo di O.C.T.A.V.I.A. caricando il profilo da config/personas/*.md "
            "(es. 'octavia' standard, 'study' tutor studio, 'debug' tecnico sintetico). "
            "Usalo quando l'utente chiede di cambiare modalità di personalità o stile di risposta."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "name": {
                    "type": "STRING",
                    "description": "Nome del profilo persona (es. 'octavia', 'study', 'debug').",
                },
            },
            "required": ["name"],
        },
    },
]


class ToolDispatcher:
    """Gestisce il rilevamento e l'esecuzione dei tool inline, delle azioni esterne e dei plugin."""

    def __init__(
        self,
        ui: Any,
        base_dir: Path,
        speak_cb: Callable[[str], None],
        speak_error_cb: Callable[[str, Any], None],
        save_session_summary_cb: Callable[[], Any],
        get_session_cb: Callable[[], Any],
        sleep_cb: Callable[[str], None] | None = None,
        shutdown_cb: Callable[[], None] | None = None,
        reset_context_cb: Callable[..., Any] | None = None,
        session_state: Any = None,
        get_dashboard_cb: Callable[[], Any] | None = None,
        protocols_path: Path | str | None = None,
        engine_ref: Any = None,
        errors_log_path: Path | str | None = None,
        mcp_config_path: Path | str | None = None,
    ):
        self.ui = ui
        self.base_dir = base_dir
        self.speak = speak_cb
        self.speak_error = speak_error_cb
        self.save_session_summary = save_session_summary_cb
        self.get_session = get_session_cb
        self.sleep_cb = sleep_cb
        self.shutdown_cb = shutdown_cb
        self.reset_context_cb = reset_context_cb
        self.session_state = session_state
        self.get_dashboard_cb = get_dashboard_cb
        self.engine_ref = engine_ref
        self.errors_log_path = errors_log_path

        self.protocol_runner = ProtocolRunner(
            config_path=protocols_path or (base_dir / "config" / "protocols.json"),
            ui=ui,
            session_state=session_state,
            speak_cb=speak_cb,
            get_dashboard_cb=get_dashboard_cb,
            workspace_dir=base_dir,
        )

        self.pending_vision: tuple[bytes, str, str, str] | None = None
        self.vision_cam_active: bool = False
        self.vision_close_pending: bool = False
        self.vision_last_time: float = 0.0
        self.vision_busy: bool = False

        inline_names = {t["name"] for t in TOOL_DECLARATIONS}

        self.action_registry = discover_actions(
            actions_dir=base_dir / "actions",
            reserved_names=inline_names,
            logger=lambda msg: print(f"[Actions] {msg}"),
        )

        core_names = inline_names | self.action_registry.names()
        self.plugin_registry = discover_plugins(
            plugins_dir=base_dir / "plugins",
            core_tool_names=core_names,
            logger=lambda msg: print(f"[Plugins] {msg}"),
            notify=lambda msg: self.ui.write_log(f"SYS: {msg}"),
        )

        self.mcp_manager = McpManager(
            config_path=mcp_config_path or (base_dir / "config" / "mcp_servers.json")
        )
        self.mcp_manager.load_and_start()

    def get_all_declarations(self) -> list[dict]:
        return (
            TOOL_DECLARATIONS
            + self.action_registry.get_tool_declarations()
            + self.plugin_registry.get_tool_declarations()
            + self.mcp_manager.get_tool_schemas()
        )

    def reload_modules(self) -> dict[str, Any]:
        """
        Ricarica a caldo azioni e plugin aggiornando immediatamente le definizioni dei tool
        senza alterare SessionState o la memoria attiva.
        """
        inline_names = {t["name"] for t in TOOL_DECLARATIONS}
        actions_report = self.action_registry.reload_all(reserved_names=inline_names)
        core_names = inline_names | self.action_registry.names()
        plugins_report = self.plugin_registry.reload_all(core_tool_names=core_names)
        if getattr(self, "mcp_manager", None) is not None:
            self.mcp_manager.reload()
        total_tools = len(self.get_all_declarations())

        summary = (
            f"Hot-Reload completato: {actions_report['active']} azioni e "
            f"{plugins_report['active']} plugin attivi ({total_tools} tool totali registrati; "
            f"ricaricati: {len(actions_report['reloaded'])} azioni, {len(plugins_report['reloaded'])} plugin)."
        )
        if self.ui and hasattr(self.ui, "write_log"):
            try:
                self.ui.write_log(f"SYS: {summary}")
            except Exception:
                pass
        # Se c'è una sessione Live attiva e sono cambiati tool, aggiorna le dichiarazioni riconnettendo
        changed = bool(
            actions_report.get("reloaded") or actions_report.get("added") or actions_report.get("removed")
            or plugins_report.get("reloaded") or plugins_report.get("added") or plugins_report.get("removed")
        )
        if changed and self.engine_ref is not None and getattr(self.engine_ref, "session", None) is not None:
            req_rc = getattr(self.engine_ref, "request_reconnect", None)
            if callable(req_rc):
                try:
                    req_rc(keep_context=True, reason="hot-reload moduli")
                except Exception:
                    pass
        return {
            "actions": actions_report,
            "plugins": plugins_report,
            "total_tools": total_tools,
            "summary": summary,
        }

    async def flush_pending_vision(self, session: Any) -> bool:
        if not self.pending_vision or not session:
            return False
        img_bytes, mime_type, user_text, angle = self.pending_vision
        self.pending_vision = None
        try:
            print(f"[Vision] 📤 Uploading image ({len(img_bytes):,} bytes, {mime_type})...")
            turns = {
                "role": "user",
                "parts": [
                    {"inline_data": {"mime_type": mime_type, "data": img_bytes}},
                    {"text": user_text},
                ],
            }
            await session.send_client_content(turns=turns, turn_complete=True)
            print("[Vision] ✅ Image sent to Octavia")
            if angle == "camera":
                self.vision_close_pending = True
            return True
        except Exception as e:
            print(f"[Vision] ❌ Failed to send image: {e}")
            self.vision_busy = False
            return False

    async def execute_tool(self, fc: Any) -> types.FunctionResponse:
        name = fc.name
        args = dict(fc.args or {})
        print(f"[OCTAVIA] 🔧 {name}  {args}")
        self.ui.set_state("THINKING")

        if name == "save_memory":
            category = args.get("category", "notes")
            key      = args.get("key", "")
            value    = args.get("value", "")
            if key and value:
                update_memory({category: {key: {"value": value}}})
                print(f"[Memory] 💾 save_memory: {category}/{key} = {value}")
            if not self.ui.muted:
                self.ui.set_state("LISTENING")
            return types.FunctionResponse(
                id=fc.id, name=name,
                response={"result": "ok", "silent": True},
            )

        loop   = asyncio.get_running_loop()
        result = "Done."

        try:
            if name == "recall_memory":
                result = search_memory(args.get("query", ""), limit=8)

            elif name == "undo":
                if str(args.get("action", "")).lower().strip() == "list":
                    items = undo_stack.history()
                    result = (
                        "Things I can undo, most recent first:\n"
                        + "\n".join(f"{i+1}. {t}" for i, t in enumerate(items))
                    ) if items else "I have not changed anything I can undo yet."
                else:
                    result = await loop.run_in_executor(None, undo_stack.undo_last)

            elif name == "screen_process":
                now = time.monotonic()
                cooldown = 4.0
                if self.vision_busy or (now - self.vision_last_time) < cooldown:
                    wait = max(0, cooldown - (now - self.vision_last_time))
                    print(f"[Vision] ⏳ Cooldown active ({wait:.1f}s remaining) — ignoring duplicate call")
                    result = "Vision is still processing the previous request. I will not call this again."
                else:
                    self.vision_busy      = True
                    self.vision_last_time = now
                    angle     = args.get("angle", "screen").lower()
                    user_text = args.get("text", "What do you see?")
                    if angle == "camera":
                        img_b, mime_t = await loop.run_in_executor(None, _capture_camera)
                        self.ui.start_camera_stream()
                        self.vision_cam_active = True
                        print(f"[Vision] 📷 Camera: {len(img_b):,} bytes")
                        stall = "camera"
                    else:
                        img_b, mime_t = await loop.run_in_executor(None, _capture_screen)
                        print(f"[Vision] 🖥️  Screen: {len(img_b):,} bytes")
                        stall = "screen"
                    self.pending_vision = (img_b, mime_t, user_text, angle)
                    result = (
                        f"[VISION_ACTIVE] {stall.capitalize()} captured and attached to this "
                        f"same exchange. Do not acknowledge and do not answer yet — the image "
                        f"is arriving with this result. Reply once, from what you actually see "
                        f"in it."
                    )

            elif name == "close_camera":
                self.ui.stop_camera_stream()
                result = "Camera closed."

            elif name == "analyze_screen_context":
                mode = str(args.get("mode") or "auto").strip()
                custom_question = str(args.get("custom_question") or "").strip()
                self.ui.write_log(f"VISION: Active Vision avviata (mode={mode})...")
                res = await loop.run_in_executor(
                    None,
                    lambda: analyze_screen_context(mode=mode, custom_question=custom_question),
                )
                formatted = format_screen_context_result(res)
                if hasattr(self.ui, "show_content"):
                    ctx_lbl = str(res.get("context", "general")).upper()
                    win_title = str((res.get("window") or {}).get("title") or "Finestra attiva")
                    self.ui.show_content(f"VISION ({ctx_lbl}) — {win_title[:36]}", formatted)
                result = formatted

            elif name == "system_status":
                r = await loop.run_in_executor(None, get_system_status)
                result = str(r)

            elif name == "manage_monitor":
                action = args.get("action", "").lower().strip()
                topic  = args.get("topic", "").strip()
                if action == "add" and topic:
                    result = await asyncio.to_thread(add_monitor, topic)
                elif action == "remove" and topic:
                    result = await asyncio.to_thread(remove_monitor, topic)
                elif action == "list":
                    topics = await asyncio.to_thread(list_monitors)
                    result = ("Monitoring: " + ", ".join(topics)) if topics else "No topics are being monitored."
                else:
                    result = "Specify action (add/remove/list) and a topic."

            elif name in ("sleep_octavia", "standby_octavia"):
                self.ui.write_log("SYS: Messa in standby richiesta.")
                if self.sleep_cb:
                    try:
                        self.sleep_cb(reason="richiesta utente", force=True)
                    except TypeError:
                        self.sleep_cb(reason="richiesta utente")
                    except Exception as e:
                        print(f"[OCTAVIA] Errore messa in standby: {e}")
                self.ui.set_state("SLEEPING")
                result = "Octavia è ora in modalità standby e riposo."

            elif name in ("shutdown_octavia", "shutdown_jarvis"):
                self.ui.write_log("SYS: Chiusura applicazione richiesta.")
                async def _do_shutdown():
                    await self.save_session_summary()
                    session = self.get_session()
                    if session:
                        try:
                            await session.send_client_content(
                                turns={"role": "user", "parts": [{"text": "Dì un breve e naturale arrivederci all'utente in italiano prima della chiusura."}]},
                                turn_complete=True,
                            )
                        except Exception:
                            pass
                    await asyncio.sleep(2.0)
                    if self.shutdown_cb:
                        self.shutdown_cb()
                    else:
                        from PyQt6.QtWidgets import QApplication
                        app = QApplication.instance()
                        if app:
                            app.quit()
                        else:
                            import sys
                            sys.exit(0)
                asyncio.create_task(_do_shutdown())
                result = "Chiusura di Octavia completata."

            elif name == "open_stratos_chess":
                self.ui.write_log("SYS: Apertura interfaccia S.T.R.A.T.O.S. Scacchi.")
                if hasattr(self.ui, "show_chess"):
                    self.ui.show_chess()
                result = "Interfaccia scacchistica S.T.R.A.T.O.S. aperta con successo. È il turno del giocatore."

            elif name == "close_stratos_chess":
                self.ui.write_log("SYS: Chiusura interfaccia S.T.R.A.T.O.S. Scacchi.")
                if hasattr(self.ui, "hide_chess"):
                    self.ui.hide_chess()
                result = "Interfaccia scacchistica S.T.R.A.T.O.S. chiusa."

            elif name == "analyze_last_stratos_game":
                self.ui.write_log("SYS: Analisi post-partita S.T.R.A.T.O.S. avviata.")
                if hasattr(self.ui, "analyze_last_chess_game"):
                    self.ui.analyze_last_chess_game()
                    result = (
                        "Analisi post-partita S.T.R.A.T.O.S. avviata sulla scacchiera HUD: "
                        "sto evidenziando i momenti critici dell'ultima partita."
                    )
                else:
                    from ui_components.stratos.engine_bridge import analyze_pgn_game, get_latest_pgn_path

                    latest = get_latest_pgn_path()
                    if not latest:
                        result = "Nessuna partita PGN salvata trovata per l'analisi."
                    else:
                        moments = await loop.run_in_executor(None, lambda: analyze_pgn_game(latest))
                        result = (
                            f"Analisi completata su {latest.name}: individuati {len(moments)} momenti critici."
                            if moments
                            else f"Partita {latest.name} molto solida: nessun errore critico rilevato."
                        )

            elif name == "start_stratos_blunder_puzzle":
                from memory.stratos_tracker import get_blunder_sm2_stats, get_random_blunder_puzzle

                stats = await loop.run_in_executor(None, get_blunder_sm2_stats)
                self.ui.write_log(
                    f"SYS: Modalità 'Puzzle dai tuoi errori' S.T.R.A.T.O.S. (SM-2: {stats['due_today']} in scadenza oggi)."
                )
                if hasattr(self.ui, "start_chess_blunder_puzzle"):
                    self.ui.start_chess_blunder_puzzle()
                    result = (
                        f"Puzzle SM-2 caricato sulla scacchiera S.T.R.A.T.O.S. "
                        f"({stats['due_today']} in scadenza oggi su {stats['total']} archiviati): "
                        f"trova la mossa migliore per riscattarti."
                    )
                else:
                    puzzle = await loop.run_in_executor(None, get_random_blunder_puzzle)
                    result = (
                        f"Puzzle SM-2 estratto alla mossa {puzzle.get('move_num', '?')} "
                        f"(prossimo ripasso: {puzzle.get('next_review', 'oggi')}, FEN: {puzzle.get('fen', '')})."
                        if puzzle
                        else "Nessun errore archiviato disponibile: completa o analizza prima una partita."
                    )

            elif name == "show_music_hud":
                self.ui.write_log("SYS: Visualizzazione mini-widget musicale HUD richiesta.")
                if hasattr(self.ui, "show_music_hud"):
                    from music_engine import engine_instance
                    curr = engine_instance.get_current_track()
                    self.ui.show_music_hud(curr)
                result = "Widget musicale mostrato in primo piano."

            elif name == "hide_music_hud":
                self.ui.write_log("SYS: Chiusura visuale mini-widget musicale richiesta.")
                if hasattr(self.ui, "hide_music_hud"):
                    self.ui.hide_music_hud()
                result = "Widget musicale nascosto. La riproduzione continua in sottofondo."

            elif name == "toggle_chat_visibility":
                action = str(args.get("action") or "toggle").strip().lower()
                target = None
                if action in ("hide", "nascondi", "chiudi", "false", "0"):
                    target = False
                elif action in ("show", "mostra", "apri", "true", "1"):
                    target = True
                if hasattr(self.ui, "toggle_chat_visibility"):
                    new_state = self.ui.toggle_chat_visibility(visible=target)
                else:
                    new_state = True if target is None else bool(target)
                result = (
                    "Chat di dialogo mostrata nell'HUD."
                    if new_state
                    else "Cronologia chat nascosta. Il pannello Notifiche e la barra rapida restano disponibili."
                )

            elif name == "vocal_exam":
                from plugins.prism_study import run_vocal_exam_command

                self.ui.write_log("SYS: Modalità Interrogazione Vocale (SM-2) invocata.")
                result = await loop.run_in_executor(
                    None,
                    lambda: run_vocal_exam_command(args, player=self.ui),
                )

            elif name == "reset_context":
                reason = args.get("reason", "richiesta utente")
                self.ui.write_log("SYS: Reset del contesto di sessione richiesto.")
                if self.reset_context_cb:
                    self.reset_context_cb(reason=reason)
                result = "Contesto della sessione e memoria a breve termine azzerati con successo."

            elif name == "run_protocol":
                proto_name = str(args.get("name", "")).strip()
                report = await self.protocol_runner.run_protocol(proto_name)
                result = report.to_summary()

            elif name == "save_protocol":
                proto_name = str(args.get("name", "")).strip()
                steps = args.get("steps") or []
                description = str(args.get("description", "")).strip()
                aliases = args.get("aliases")
                saved = self.protocol_runner.save_protocol(
                    proto_name,
                    steps,
                    description=description,
                    aliases=aliases if isinstance(aliases, list) else None,
                )
                result = (
                    f"Protocollo '{saved['name']}' salvato correttamente con "
                    f"{len(saved['steps'])} step in config/protocols.json."
                )

            elif name == "reload_modules":
                report = await loop.run_in_executor(None, self.reload_modules)
                result = report["summary"]

            elif name == "diagnose_last_error":
                from core.diagnostics import (
                    diagnose_last_error as _diagnose_last,
                    format_diagnosis_report,
                    format_health_report,
                    get_system_health,
                )

                mode = str(args.get("action") or "diagnose").strip().lower()
                if mode in ("health", "stato", "status"):
                    health = await loop.run_in_executor(
                        None,
                        lambda: get_system_health(
                            engine=self.engine_ref,
                            dispatcher=self,
                            log_path=self.errors_log_path,
                        ),
                    )
                    result = format_health_report(health)
                    if hasattr(self.ui, "show_content"):
                        self.ui.show_content("STATO SISTEMA (HEALTH)", result)
                else:
                    diag = await loop.run_in_executor(
                        None,
                        lambda: _diagnose_last(log_path=self.errors_log_path),
                    )
                    result = format_diagnosis_report(diag)
                    if hasattr(self.ui, "show_content"):
                        self.ui.show_content("AUTO-DIAGNOSI SISTEMA", result)

            elif name == "android_pilot":
                action = str(args.get("action") or "").strip().lower()
                target = str(args.get("target") or "").strip()
                dashboard = self.get_dashboard_cb() if callable(self.get_dashboard_cb) else None
                if dashboard is None or not hasattr(dashboard, "send_pilot_action"):
                    result = "Dashboard remota non attiva: collega prima lo smartphone Android per usare Pilot Mode."
                else:
                    if action in ("click_text", "go_home", "go_back"):
                        from core import confirm as _confirm_gate
                        ok = await loop.run_in_executor(
                            None,
                            lambda: _confirm_gate.ask(
                                f"Conferma azione Android Pilot: {action}",
                                f"Target: {target or '-'}",
                                player=self.ui,
                            ),
                        )
                        if not ok:
                            result = f"Azione Android Pilot '{action}' annullata dall'utente."
                            return types.FunctionResponse(
                                id=getattr(fc, "id", None),
                                name=name,
                                response={"result": result},
                            )
                    res = await dashboard.send_pilot_action(action=action, target=target)
                    out = str(res.get("output") or "").strip()
                    if res.get("ok"):
                        result = out[:3000] if out else f"Azione Pilot '{action}' completata."
                    else:
                        result = f"Errore Pilot '{action}': {out or 'operazione non riuscita'}"

            elif name == "set_persona":
                from core.persona_loader import persona_loader
                from memory.config_manager import save_active_persona

                target_persona = str(args.get("name") or "").strip().lower()
                if persona_loader.set_persona(target_persona):
                    try:
                        save_active_persona(persona_loader.active_persona)
                    except Exception:
                        pass
                    result = f"Persona attiva cambiata in '{persona_loader.active_persona}'."
                else:
                    avail = ", ".join(persona_loader.list_personas()) or "octavia"
                    result = f"Persona '{target_persona}' non trovata. Profili disponibili: {avail}."

            elif self.action_registry.has(name):
                rec = self.action_registry.get_record(name)
                if rec and rec.requires_confirm:
                    from core import confirm as _confirm_gate
                    ok = await loop.run_in_executor(
                        None,
                        lambda: _confirm_gate.ask(
                            f"Conferma azione '{name}'",
                            f"Parametri: {str(args)[:140]}",
                            player=self.ui,
                        ),
                    )
                    if not ok:
                        result = f"Azione '{name}' annullata dall'utente."
                        return types.FunctionResponse(
                            id=getattr(fc, "id", None),
                            name=name,
                            response={"result": result},
                        )
                if rec and rec.inject_current_file and not args.get(rec.inject_current_file) and self.ui.current_file:
                    act_val = str(args.get("action") or "extract").strip().lower()
                    if act_val not in rec.inject_current_file_skip_actions:
                        args[rec.inject_current_file] = self.ui.current_file
                ctx = {
                    "player": self.ui,
                    "speak": self.speak,
                    "response": None,
                    "session_memory": None,
                }
                r = await loop.run_in_executor(None, lambda: self.action_registry.run(name, args, ctx))
                result = r or "Done."
                if (rec and rec.show_hud_panel and r
                        and not r.startswith("No results")
                        and not r.startswith("Search failed")):
                    mode  = args.get("mode", "search")
                    query = args.get("query") or ", ".join(args.get("items", []))
                    label = f"{mode.upper()} — {query[:38]}" if query else mode.upper()
                    self.ui.show_content(label, r)

            else:
                if self.plugin_registry.has(name):
                    prec = self.plugin_registry.get_record(name)
                    if prec and prec.requires_confirm:
                        from core import confirm as _confirm_gate
                        ok = await loop.run_in_executor(
                            None,
                            lambda: _confirm_gate.ask(
                                f"Conferma plugin '{name}'",
                                f"Parametri: {str(args)[:140]}",
                                player=self.ui,
                            ),
                        )
                        if not ok:
                            result = f"Plugin '{name}' annullato dall'utente."
                            return types.FunctionResponse(
                                id=getattr(fc, "id", None),
                                name=name,
                                response={"result": result},
                            )
                    if prec and prec.inject_current_file and not args.get(prec.inject_current_file) and self.ui.current_file:
                        args[prec.inject_current_file] = self.ui.current_file
                    r = await loop.run_in_executor(
                        None,
                        lambda: self.plugin_registry.run(name, args, player=self.ui, session_memory=None),
                    )
                    result = r or "Done."
                    if prec and prec.show_hud_panel and r and hasattr(self.ui, "show_content"):
                        self.ui.show_content(name.upper(), r)
                elif self.mcp_manager.has_tool(name):
                    if self.mcp_manager.requires_confirm(name):
                        from core import confirm as _confirm_gate
                        ok = await loop.run_in_executor(
                            None,
                            lambda: _confirm_gate.ask(
                                f"Conferma tool MCP '{name}'",
                                f"Parametri: {str(args)[:140]}",
                                player=self.ui,
                            ),
                        )
                        if not ok:
                            result = f"Tool MCP '{name}' annullato dall'utente."
                            return types.FunctionResponse(
                                id=getattr(fc, "id", None),
                                name=name,
                                response={"result": result},
                            )
                    r = await loop.run_in_executor(
                        None,
                        lambda: self.mcp_manager.execute_tool(name, args),
                    )
                    result = r or "Done."
                else:
                    result = f"Unknown tool: {name}"

        except Exception as e:
            result = f"Tool '{name}' failed: {e}"
            logger.error("Errore esecuzione tool '%s': %s", name, e, exc_info=True)
            self.speak_error(name, e)

        if not self.ui.muted and name not in ("sleep_octavia", "standby_octavia"):
            self.ui.set_state("LISTENING")

        if isinstance(result, str) and result:
            from core.data_boundary import data_boundary
            boundary_res = data_boundary.scan_and_redact(result)
            if boundary_res.has_sensitive_data:
                logger.warning(
                    "DataBoundary: mascherati segreti nell'output del tool '%s': %s",
                    name,
                    boundary_res.findings,
                )
                result = boundary_res.sanitized_text

        print(f"[OCTAVIA] 📤 {name} → {str(result)[:80]}")

        sched = (
            self.action_registry.scheduling(name)
            or self.plugin_registry.scheduling(name)
        )
        extra = {"scheduling": sched} if sched else {}
        return types.FunctionResponse(
            id=fc.id, name=name,
            response={"result": result},
            **extra
        )

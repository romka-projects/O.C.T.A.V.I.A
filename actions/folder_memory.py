"""
Folder Memory Vault - Sistema di archiviazione gerarchico nativo basato su cartelle e file Markdown.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

# Directory base per l'archiviazione gerarchica
BASE_DIR = Path(__file__).resolve().parent.parent
VAULT_DIR = BASE_DIR / "memory" / "vault"

# Cache in memoria per i contenuti dei file Markdown del Vault (path -> (mtime, content))
_VAULT_CACHE_LOCK = threading.RLock()
_VAULT_FILE_CACHE: dict[str, tuple[float, str]] = {}


def handle(tool_name: str = "", arguments: dict | None = None, **kwargs) -> str:
    """
    Gestore unificato per le operazioni di scrittura e lettura nel Vault gerarchico.
    """
    try:
        VAULT_DIR.mkdir(parents=True, exist_ok=True)

        if not tool_name:
            tool_name = kwargs.get("tool_name", "")
        if arguments is None:
            arguments = kwargs.get("parameters", {}) or {}

        player = kwargs.get("player") or kwargs.get("ui") or kwargs.get("app_ui")

        if tool_name == "save_to_vault":
            folder_path = arguments.get("folder_path", "").strip("/\\")
            file_name = arguments.get("file_name", "nota").strip()
            content = arguments.get("content", "").strip()

            if not folder_path or not content:
                return "Errore: Specificare un percorso di cartella e un contenuto valido."

            vault_root = VAULT_DIR.resolve()
            target_folder = (VAULT_DIR / folder_path).resolve()
            if not target_folder.is_relative_to(vault_root):
                return "Errore sicurezza: percorso cartella fuori dal Vault."
            target_folder.mkdir(parents=True, exist_ok=True)

            safe_name = Path(file_name).name
            if not safe_name or safe_name in (".", ".."):
                return "Errore: nome file non valido."
            if not safe_name.endswith(".md"):
                safe_name += ".md"

            target_file = (target_folder / safe_name).resolve()
            if not target_file.is_relative_to(vault_root):
                return "Errore sicurezza: percorso file fuori dal Vault."
            file_name = safe_name

            timestamp = time.strftime("%Y-%m-%d %H:%M")
            formatted_entry = f"\n\n--- aggiunto il {timestamp} ---\n{content}"

            with open(target_file, "a", encoding="utf-8") as f:
                f.write(formatted_entry)

            # Invalida/aggiorna la cache in memoria per il file modificato
            _VAULT_FILE_CACHE.pop(str(target_file), None)

            msg = f"Successo. Informazione catalogata nel file '{file_name}' dentro 'memory/vault/{folder_path}'."
            if player and hasattr(player, "write_log"):
                player.write_log(f"OCTAVIA [Vault]: Salvato in '{folder_path}/{file_name}'")
            return msg

        elif tool_name == "read_vault_folder":
            folder_path = arguments.get("folder_path", "").strip("/\\")
            vault_root = VAULT_DIR.resolve()
            target_folder = (VAULT_DIR / folder_path).resolve() if folder_path and folder_path != "." else vault_root
            if not target_folder.is_relative_to(vault_root):
                return "Errore sicurezza: accesso negato fuori dal Vault."

            if not target_folder.exists() or not target_folder.is_dir():
                return f"La cartella 'memory/vault/{folder_path}' non esiste ancora."

            files = list(target_folder.glob("**/*.md"))
            if not files:
                return f"La cartella 'memory/vault/{folder_path}' è vuota."

            result = []
            for file_path in files:
                rel_path = file_path.relative_to(VAULT_DIR)
                f_key = str(file_path)
                try:
                    mtime = file_path.stat().st_mtime
                    with _VAULT_CACHE_LOCK:
                        cached = _VAULT_FILE_CACHE.get(f_key)
                    if cached is not None and cached[0] == mtime:
                        content = cached[1]
                    else:
                        content = file_path.read_text(encoding="utf-8", errors="replace")
                        with _VAULT_CACHE_LOCK:
                            _VAULT_FILE_CACHE[f_key] = (mtime, content)
                except OSError as exc:
                    content = f"[Errore lettura file: {exc}]"
                result.append(f"📁 **[{rel_path}]**:\n{content}\n")

            res_text = "\n".join(result)
            if player and hasattr(player, "write_log"):
                player.write_log(f"OCTAVIA [Vault]: Consultata cartella '{folder_path or 'root'}' ({len(files)} file letti)")
            return res_text

        return "Tool non riconosciuto per il Vault."

    except Exception as e:
        return f"Errore del sistema Vault: {e}"


# 1. TOOL PER SALVARE O AGGIORNARE INFORMAZIONI
TOOL_SAVE = {
    "name": "save_to_vault",
    "description": "Salva o aggiunge un'informazione, una nota o un dettaglio in una cartella gerarchica specifica (es. 'amici/fra', 'universita/biochimica', 'progetti/octavia').",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "folder_path": {
                "type": "STRING",
                "description": "Il percorso della cartella di destinazione, usando lo slash (es. 'amici/fra' oppure 'universita/biochimica').",
            },
            "file_name": {
                "type": "STRING",
                "description": "Il nome del file Markdown in cui salvare l'informazione (es. 'preferenze', 'idee', 'appunti').",
            },
            "content": {
                "type": "STRING",
                "description": "Il contenuto testuale o l'informazione da registrare.",
            },
        },
        "required": ["folder_path", "file_name", "content"],
    },
    "handler": lambda parameters=None, **kw: handle(
        tool_name="save_to_vault",
        arguments=parameters or kw.get("parameters", {}),
        **kw,
    ),
}

# 2. TOOL PER LEGGERE DALLA MEMORIA A CARTELLE
TOOL_READ = {
    "name": "read_vault_folder",
    "description": "Legge i file presenti in una specifica cartella o sotto-cartella del vault per recuperare informazioni salvate in precedenza.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "folder_path": {
                "type": "STRING",
                "description": "Il percorso della cartella da consultare (es. 'amici/fra' o lascia vuoto o '.' per la radice).",
            },
        },
        "required": [],
    },
    "handler": lambda parameters=None, **kw: handle(
        tool_name="read_vault_folder",
        arguments=parameters or kw.get("parameters", {}),
        **kw,
    ),
}

TOOLS = [TOOL_SAVE, TOOL_READ]
TOOL = TOOL_SAVE

"""
core/mcp_client.py — Client MCP minimale via stdio (JSON-RPC 2.0) in sola stdlib Python.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

_SAFE_IDENT_RE = re.compile(r"[^a-zA-Z0-9_]+")
_GEMINI_TYPE_MAP = {
    "object": "OBJECT",
    "string": "STRING",
    "integer": "INTEGER",
    "number": "NUMBER",
    "boolean": "BOOLEAN",
    "array": "ARRAY",
}


def _default_mcp_config_path() -> Path:
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).parent
    else:
        base = Path(__file__).resolve().parent.parent
    return base / "config" / "mcp_servers.json"


def _sanitize_tool_segment(raw: str) -> str:
    cleaned = _SAFE_IDENT_RE.sub("_", str(raw or "").strip()).strip("_")
    return cleaned or "tool"


def normalize_schema_for_gemini(schema: Any) -> Dict[str, Any]:
    """
    Converte un `inputSchema` JSON Schema standard MCP nel sottoinsieme accettato da
    `google-genai` (tipi MAIUSCOLI e rimozione di chiavi non supportate come `$schema` o `additionalProperties`).
    """
    if not isinstance(schema, dict):
        return {"type": "OBJECT", "properties": {}}

    raw_type = schema.get("type", "object")
    if isinstance(raw_type, list):
        raw_type = next((t for t in raw_type if t != "null"), "string")
    g_type = _GEMINI_TYPE_MAP.get(str(raw_type).strip().lower(), "OBJECT")

    out: Dict[str, Any] = {"type": g_type}

    desc = schema.get("description")
    if isinstance(desc, str) and desc.strip():
        out["description"] = desc.strip()

    enum_vals = schema.get("enum")
    if isinstance(enum_vals, list) and enum_vals:
        out["enum"] = [str(v) for v in enum_vals]

    if g_type == "OBJECT":
        props = schema.get("properties")
        norm_props: Dict[str, Any] = {}
        if isinstance(props, dict):
            for k, v in props.items():
                if isinstance(k, str) and k:
                    norm_props[k] = normalize_schema_for_gemini(v)
        out["properties"] = norm_props
        req = schema.get("required")
        if isinstance(req, list):
            valid_req = [str(r) for r in req if isinstance(r, str) and r in norm_props]
            if valid_req:
                out["required"] = valid_req
    elif g_type == "ARRAY":
        items = schema.get("items")
        out["items"] = normalize_schema_for_gemini(items) if isinstance(items, dict) else {"type": "STRING"}

    return out


class McpStdioClient:
    """
    Client MCP minimale via stdio (JSON-RPC 2.0) usando solo la stdlib Python.
    """

    def __init__(
        self,
        name: str,
        command: str,
        args: Optional[List[str]] = None,
        env: Optional[Dict[str, str]] = None,
        require_confirm: bool = True,
    ):
        self.name = name
        self.command = command
        self.args = args or []
        self.env = env or {}
        self.require_confirm = require_confirm

        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()
        self._req_id = 0
        self.tools: List[Dict[str, Any]] = []

    def start(self) -> bool:
        """Avvia il processo del server MCP ed esegue l'handshake initialize."""
        if self._proc and self._proc.poll() is None:
            return True

        merged_env = os.environ.copy()
        merged_env.update(self.env)

        try:
            self._proc = subprocess.Popen(
                [self.command, *self.args],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                bufsize=1,
                env=merged_env,
            )
            # Handshake MCP standard
            self._rpc(
                "initialize",
                {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "octavia-mcp", "version": "1.0.0"},
                },
            )
            self._notify("notifications/initialized", {})
            self.refresh_tools()
            return True
        except Exception as err:
            print(f"[MCP:{self.name}] Errore avvio: {err}")
            self.stop()
            return False

    def _notify(self, method: str, params: Dict[str, Any]) -> None:
        if not self._proc or not self._proc.stdin:
            return
        msg = {"jsonrpc": "2.0", "method": method, "params": params}
        self._proc.stdin.write(json.dumps(msg) + "\n")
        self._proc.stdin.flush()

    def _rpc(self, method: str, params: Dict[str, Any]) -> Dict[str, Any]:
        if not self._proc or not self._proc.stdin or not self._proc.stdout:
            raise RuntimeError(f"Server MCP '{self.name}' non attivo.")

        with self._lock:
            self._req_id += 1
            rid = self._req_id
            payload = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params}
            self._proc.stdin.write(json.dumps(payload) + "\n")
            self._proc.stdin.flush()

            while True:
                line = self._proc.stdout.readline()
                if not line:
                    raise RuntimeError(f"Connessione chiusa dal server MCP '{self.name}'.")
                line = line.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if data.get("id") == rid:
                    if "error" in data:
                        raise RuntimeError(f"Errore MCP '{self.name}': {data['error']}")
                    return data.get("result", {})

    def refresh_tools(self) -> List[Dict[str, Any]]:
        result = self._rpc("tools/list", {})
        self.tools = result.get("tools", [])
        return self.tools

    def call_tool(self, tool_name: str, arguments: Optional[Dict[str, Any]] = None) -> str:
        result = self._rpc(
            "tools/call",
            {"name": tool_name, "arguments": arguments or {}},
        )
        content = result.get("content", [])
        parts = [c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"]
        return "\n".join(parts).strip() or json.dumps(result, ensure_ascii=False)

    def stop(self) -> None:
        if self._proc:
            try:
                if self._proc.stdin:
                    self._proc.stdin.close()
            except Exception:
                pass
            try:
                self._proc.terminate()
                self._proc.wait(timeout=2)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None


class McpManager:
    """Carica e gestisce tutti i server MCP definiti in config/mcp_servers.json."""

    def __init__(self, config_path: str | Path = "config/mcp_servers.json"):
        if isinstance(config_path, str) and config_path == "config/mcp_servers.json":
            self.config_path = _default_mcp_config_path()
        else:
            self.config_path = Path(config_path)
        self.clients: Dict[str, McpStdioClient] = {}
        self._tool_map: Dict[str, tuple[str, str]] = {}  # full_name -> (server_name, raw_tool_name)

    def load_and_start(self) -> int:
        if not self.config_path.exists():
            return 0
        try:
            data = json.loads(self.config_path.read_text(encoding="utf-8"))
        except Exception as err:
            print(f"[MCP] Errore lettura {self.config_path}: {err}")
            return 0

        started = 0
        for cfg in data.get("servers", []):
            if not isinstance(cfg, dict) or not cfg.get("enabled", False):
                continue
            name = cfg.get("name")
            cmd = cfg.get("command")
            if not name or not cmd:
                continue

            client = McpStdioClient(
                name=str(name),
                command=str(cmd),
                args=list(cfg.get("args", []) or []),
                env=dict(cfg.get("env", {}) or {}),
                require_confirm=bool(cfg.get("require_confirm", True)),
            )
            if client.start():
                self.clients[str(name)] = client
                safe_srv = _sanitize_tool_segment(str(name))
                for tool in client.tools:
                    raw_name = str(tool.get("name", "") or "").strip()
                    if raw_name:
                        safe_tool = _sanitize_tool_segment(raw_name)
                        full_name = f"mcp__{safe_srv}__{safe_tool}"[:64]
                        self._tool_map[full_name] = (str(name), raw_name)
                started += 1
        return started

    def reload(self) -> int:
        """Arresto pulito e riavvio dei server MCP da configurazione."""
        self.stop_all()
        return self.load_and_start()

    def get_tool_schemas(self) -> List[Dict[str, Any]]:
        """Restituisce i tool in formato compatibile con Gemini (`name`, `description`, `parameters`)."""
        schemas: List[Dict[str, Any]] = []
        for full_name, (server_name, raw_name) in self._tool_map.items():
            client = self.clients.get(server_name)
            if not client:
                continue
            for tool in client.tools:
                if tool.get("name") == raw_name:
                    desc = str(tool.get("description", "") or "").strip() or f"MCP tool {raw_name}"
                    raw_schema = tool.get("inputSchema", {"type": "object", "properties": {}})
                    schemas.append(
                        {
                            "name": full_name,
                            "description": f"[MCP:{server_name}] {desc}",
                            "parameters": normalize_schema_for_gemini(raw_schema),
                        }
                    )
                    break
        return schemas

    def has_tool(self, full_name: str) -> bool:
        return full_name in self._tool_map

    def requires_confirm(self, full_name: str) -> bool:
        if full_name not in self._tool_map:
            return False
        server_name, _ = self._tool_map[full_name]
        client = self.clients.get(server_name)
        return client.require_confirm if client else True

    def execute_tool(self, full_name: str, arguments: Optional[Dict[str, Any]] = None) -> str:
        if full_name not in self._tool_map:
            raise KeyError(f"Tool MCP non trovato: {full_name}")
        server_name, raw_name = self._tool_map[full_name]
        return self.clients[server_name].call_tool(raw_name, arguments)

    def stop_all(self) -> None:
        for client in self.clients.values():
            client.stop()
        self.clients.clear()
        self._tool_map.clear()


# Istanza globale condivisa
mcp_manager = McpManager()

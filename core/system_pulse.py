import json
import os
import time
from typing import Any, Dict, Optional

_OLLAMA_PROBE_CACHE: Dict[str, Any] = {"ts": 0.0, "available": False}
_OLLAMA_CACHE_TTL_SEC = 5.0


def _safe_call(fn, fallback):
    try:
        return fn()
    except Exception:
        return fallback


def _probe_ollama_cached(timeout: float = 0.4) -> Dict[str, Any]:
    from core.model_router import model_router

    now = time.monotonic()
    if (now - float(_OLLAMA_PROBE_CACHE["ts"])) > _OLLAMA_CACHE_TTL_SEC:
        avail = bool(_safe_call(lambda: model_router.is_ollama_available(timeout=timeout), False))
        _OLLAMA_PROBE_CACHE["ts"] = now
        _OLLAMA_PROBE_CACHE["available"] = avail
    return {
        "offline_mode": bool(model_router.offline_mode),
        "ollama_model": str(model_router.ollama_model),
        "ollama_available": bool(_OLLAMA_PROBE_CACHE["available"]),
    }


def build_system_pulse(
    *,
    approval_bridge: Any = None,
    trace_rec: Any = None,
    check_ollama: bool = True,
) -> Dict[str, Any]:
    """
    Raccoglie in un unico payload leggero lo stato dei moduli integrati
    (Ollama/offline, MCP, approvazioni pendenti, persona attiva, tracce).
    """
    env_offline = os.getenv("OCTAVIA_OFFLINE", "").strip().lower() in ("1", "true", "yes")
    llm_info = (
        _safe_call(lambda: _probe_ollama_cached(), {"offline_mode": env_offline, "ollama_model": "llama3.2", "ollama_available": False})
        if check_ollama
        else {"offline_mode": env_offline, "ollama_model": "llama3.2", "ollama_available": False}
    )
    offline_mode = env_offline or bool(llm_info.get("offline_mode", False))
    llm_info["offline_mode"] = offline_mode

    # 1. Persona attiva
    active_persona = _safe_call(
        lambda: __import__("core.persona_loader", fromlist=["persona_loader"]).persona_loader.active_persona,
        "octavia",
    )

    # 2. Approvazioni remote pendenti
    def _pending_approvals_count() -> int:
        bridge = approval_bridge
        if bridge is None:
            from core.remote_approval import remote_approval
            bridge = remote_approval
        if hasattr(bridge, "get_pending"):
            return len(bridge.get_pending() or [])
        if hasattr(bridge, "list_pending"):
            return len(bridge.list_pending() or [])
        return 0

    pending_approvals = _safe_call(_pending_approvals_count, 0)

    # 3. Stato server MCP
    def _mcp_status() -> Dict[str, Any]:
        from core.mcp_client import mcp_manager

        active_servers = len(getattr(mcp_manager, "clients", {}) or {})
        active_tools = len(getattr(mcp_manager, "_tool_map", {}) or {})
        configured_servers = 0
        cfg_path = getattr(mcp_manager, "config_path", None)
        if cfg_path is not None and cfg_path.exists():
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("servers"), list):
                configured_servers = len(raw["servers"])
        return {
            "configured_servers": configured_servers,
            "active_servers": active_servers,
            "active_tools": active_tools,
        }

    mcp_info = _safe_call(
        _mcp_status,
        {"configured_servers": 0, "active_servers": 0, "active_tools": 0},
    )

    # 4. Ultime tracce ed errori recenti
    def _traces_status() -> Dict[str, Any]:
        rec = trace_rec
        if rec is None:
            from core.trace_recorder import trace_recorder
            rec = trace_recorder
        recent = rec.get_recent(limit=20) or []
        errors = sum(1 for t in recent if t.get("status") == "error")
        last_model = recent[0].get("model", "-") if recent else "-"
        return {
            "recent_count": len(recent),
            "recent_errors": errors,
            "last_model": last_model,
        }

    traces_info = _safe_call(
        _traces_status,
        {"recent_count": 0, "recent_errors": 0, "last_model": "-"},
    )

    return {
        "status": "degraded" if traces_info["recent_errors"] > 0 else "ok",
        "timestamp": int(time.time()),
        "offline_mode": offline_mode,
        "llm": llm_info,
        "active_persona": active_persona,
        "pending_approvals": pending_approvals,
        "mcp": mcp_info,
        "traces": traces_info,
    }

"""
core/trace_recorder.py — Tracciamento thread-safe di latenza, tool e costi LLM in formato JSONL.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.logger import get_log_dir, get_logger

logger = get_logger("core")

# Tariffe indicative USD per 1 milione di token: (input_per_1M, output_per_1M)
_MODEL_PRICING_PER_1M: tuple[tuple[str, tuple[float, float]], ...] = (
    ("ollama", (0.0, 0.0)),
    ("flash-lite", (0.075, 0.30)),
    ("native-audio", (0.50, 2.00)),
    ("live", (0.50, 2.00)),
    ("pro", (1.25, 5.00)),
    ("flash", (0.15, 0.60)),
)
_DEFAULT_PRICING_PER_1M: tuple[float, float] = (0.15, 0.60)


def estimate_cost_usd(model: str, tokens_in: int = 0, tokens_out: int = 0) -> float:
    """Stima il costo in USD dato il nome del modello Gemini e i token in ingresso/uscita."""
    t_in = max(0, int(tokens_in or 0))
    t_out = max(0, int(tokens_out or 0))
    if t_in == 0 and t_out == 0:
        return 0.0

    low = (model or "").lower()
    in_rate, out_rate = _DEFAULT_PRICING_PER_1M
    for needle, rates in _MODEL_PRICING_PER_1M:
        if needle in low:
            in_rate, out_rate = rates
            break

    cost = (t_in / 1_000_000.0) * in_rate + (t_out / 1_000_000.0) * out_rate
    return round(cost, 6)


def extract_usage_tokens(obj: Any) -> tuple[int, int]:
    """Estrae `(tokens_in, tokens_out)` da `usage_metadata` dell'SDK Gemini (REST o Live)."""
    if obj is None:
        return 0, 0
    usage = getattr(obj, "usage_metadata", None)
    if usage is None and isinstance(obj, dict):
        usage = obj.get("usage_metadata")
    if usage is None:
        return 0, 0

    def _get_int(container: Any, *names: str) -> int:
        for name in names:
            val = container.get(name) if isinstance(container, dict) else getattr(container, name, None)
            if val is not None:
                try:
                    return max(0, int(val))
                except (TypeError, ValueError):
                    pass
        return 0

    tokens_in = _get_int(usage, "prompt_token_count", "input_token_count", "tokens_in")
    tokens_out = _get_int(usage, "candidates_token_count", "response_token_count", "output_token_count", "tokens_out")
    if tokens_in == 0 and tokens_out == 0:
        total = _get_int(usage, "total_token_count")
        if total > 0:
            tokens_out = total
    return tokens_in, tokens_out


@dataclass
class TraceEvent:
    trace_id: str
    timestamp: float
    prompt_preview: str
    model: str = "gemini"
    stt_ms: float = 0.0
    llm_ms: float = 0.0
    total_ms: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    estimated_cost_usd: float = 0.0
    tools_called: List[str] = field(default_factory=list)
    status: str = "ok"  # "ok" | "error"
    error: Optional[str] = None


class TraceRecorder:
    """Registra latenza, tool chiamati e stima token/costi in formato JSONL."""

    def __init__(self, log_path: str | Path = "logs/traces.jsonl", max_in_memory: int = 200):
        if isinstance(log_path, str) and log_path == "logs/traces.jsonl":
            self.log_path = get_log_dir() / "traces.jsonl"
        else:
            self.log_path = Path(log_path)
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.max_in_memory = max(1, int(max_in_memory))
        self._lock = threading.RLock()
        self._recent: List[Dict[str, Any]] = []
        self._preload_recent()

    def _preload_recent(self) -> None:
        """Carica in memoria le ultime `max_in_memory` righe valide se il file JSONL esiste già."""
        if not self.log_path.exists():
            return
        try:
            lines = self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()
            parsed: List[Dict[str, Any]] = []
            for raw in lines[-self.max_in_memory :]:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    item = json.loads(raw)
                    if isinstance(item, dict):
                        parsed.append(item)
                except json.JSONDecodeError:
                    continue
            self._recent = parsed[-self.max_in_memory :]
        except Exception as exc:
            logger.debug("Impossibile precaricare %s: %s", self.log_path, exc)

    def start_trace(self, prompt: str, model: str = "gemini") -> Dict[str, Any]:
        """Avvia una traccia per una nuova richiesta."""
        return {
            "trace_id": uuid.uuid4().hex[:8],
            "t_start": time.perf_counter(),
            "timestamp": time.time(),
            "prompt_preview": (prompt or "")[:120],
            "model": model or "gemini",
            "stt_ms": 0.0,
            "llm_ms": 0.0,
            "tokens_in": 0,
            "tokens_out": 0,
            "estimated_cost_usd": 0.0,
            "tools_called": [],
            "status": "ok",
            "error": None,
        }

    def record_tool(self, ctx: Dict[str, Any], tool_name: str) -> None:
        if not ctx or not tool_name:
            return
        with self._lock:
            tools = ctx.setdefault("tools_called", [])
            if tool_name not in tools:
                tools.append(tool_name)

    def finish_trace(
        self,
        ctx: Dict[str, Any],
        *,
        model: Optional[str] = None,
        prompt_preview: Optional[str] = None,
        stt_ms: float = 0.0,
        llm_ms: float = 0.0,
        tokens_in: int = 0,
        tokens_out: int = 0,
        estimated_cost_usd: Optional[float] = None,
        status: str = "ok",
        error: Optional[str] = None,
    ) -> TraceEvent:
        total_ms = round(max(0.0, (time.perf_counter() - ctx["t_start"]) * 1000.0), 1)
        resolved_model = str(model or ctx.get("model") or "gemini")
        resolved_prompt = (
            (prompt_preview or "")[:120]
            if prompt_preview is not None
            else str(ctx.get("prompt_preview") or "")[:120]
        )
        final_tokens_in = int(tokens_in or ctx.get("tokens_in", 0) or 0)
        final_tokens_out = int(tokens_out or ctx.get("tokens_out", 0) or 0)

        if estimated_cost_usd is None:
            raw_cost = float(ctx.get("estimated_cost_usd", 0.0) or 0.0)
            if raw_cost <= 0.0 and (final_tokens_in > 0 or final_tokens_out > 0):
                raw_cost = estimate_cost_usd(resolved_model, final_tokens_in, final_tokens_out)
        else:
            raw_cost = float(estimated_cost_usd)
            if raw_cost <= 0.0 and (final_tokens_in > 0 or final_tokens_out > 0):
                raw_cost = estimate_cost_usd(resolved_model, final_tokens_in, final_tokens_out)

        with self._lock:
            tools_snapshot = list(ctx.get("tools_called", []))

        event = TraceEvent(
            trace_id=ctx["trace_id"],
            timestamp=ctx["timestamp"],
            prompt_preview=resolved_prompt,
            model=resolved_model,
            stt_ms=round(float(stt_ms or ctx.get("stt_ms", 0.0) or 0.0), 1),
            llm_ms=round(float(llm_ms or ctx.get("llm_ms", 0.0) or 0.0), 1),
            total_ms=total_ms,
            tokens_in=final_tokens_in,
            tokens_out=final_tokens_out,
            estimated_cost_usd=round(raw_cost, 6),
            tools_called=tools_snapshot,
            status=status,
            error=str(error)[:300] if error else None,
        )
        data = asdict(event)

        with self._lock:
            self._recent.append(data)
            if len(self._recent) > self.max_in_memory:
                self._recent.pop(0)
            try:
                self.log_path.parent.mkdir(parents=True, exist_ok=True)
                with self.log_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(data, ensure_ascii=False) + "\n")
            except Exception as exc:
                logger.warning("Impossibile scrivere trace su %s: %s", self.log_path, exc)

        return event

    def get_recent(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Restituisce le ultime tracce (più recenti per prime)."""
        n = int(limit or 0)
        if n <= 0:
            return []
        with self._lock:
            return list(reversed(self._recent[-n:]))

    def summarize(self, traces: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        """Calcola un riepilogo sintetico (conteggi, latenza media, token e costo totale)."""
        items = traces if traces is not None else self.get_recent(self.max_in_memory)
        count = len(items)
        if count == 0:
            return {
                "count": 0,
                "error_count": 0,
                "avg_total_ms": 0.0,
                "avg_llm_ms": 0.0,
                "total_tokens_in": 0,
                "total_tokens_out": 0,
                "total_estimated_cost_usd": 0.0,
            }
        error_count = sum(1 for t in items if t.get("status") == "error")
        avg_total = round(sum(float(t.get("total_ms", 0.0) or 0.0) for t in items) / count, 1)
        avg_llm = round(sum(float(t.get("llm_ms", 0.0) or 0.0) for t in items) / count, 1)
        total_in = sum(int(t.get("tokens_in", 0) or 0) for t in items)
        total_out = sum(int(t.get("tokens_out", 0) or 0) for t in items)
        total_cost = round(sum(float(t.get("estimated_cost_usd", 0.0) or 0.0) for t in items), 6)
        return {
            "count": count,
            "error_count": error_count,
            "avg_total_ms": avg_total,
            "avg_llm_ms": avg_llm,
            "total_tokens_in": total_in,
            "total_tokens_out": total_out,
            "total_estimated_cost_usd": total_cost,
        }


def build_trace_summary(traces: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Calcola un riepilogo compatto in stile XRayFooter + CostComparison
    a partire dalla lista di tracce restituita da trace_recorder.get_recent().
    """
    total = len(traces)
    if total == 0:
        return {
            "total_requests": 0,
            "ok_count": 0,
            "error_count": 0,
            "error_rate_pct": 0.0,
            "avg_total_ms": 0.0,
            "avg_llm_ms": 0.0,
            "local_count": 0,
            "cloud_count": 0,
            "local_share_pct": 0.0,
            "total_tokens_in": 0,
            "total_tokens_out": 0,
            "total_cost_usd": 0.0,
            "top_tools": [],
        }

    ok_count = 0
    error_count = 0
    local_count = 0
    cloud_count = 0
    sum_total_ms = 0.0
    sum_llm_ms = 0.0
    sum_tokens_in = 0
    sum_tokens_out = 0
    sum_cost = 0.0
    tool_counts: Dict[str, int] = {}

    for t in traces:
        if t.get("status") == "error":
            error_count += 1
        else:
            ok_count += 1

        model_name = str(t.get("model", "")).lower()
        if "ollama" in model_name or "local" in model_name:
            local_count += 1
        else:
            cloud_count += 1

        sum_total_ms += float(t.get("total_ms", 0.0) or 0.0)
        sum_llm_ms += float(t.get("llm_ms", 0.0) or 0.0)
        sum_tokens_in += int(t.get("tokens_in", 0) or 0)
        sum_tokens_out += int(t.get("tokens_out", 0) or 0)
        sum_cost += float(t.get("estimated_cost_usd", 0.0) or 0.0)

        for tool in t.get("tools_called", []) or []:
            tool_counts[tool] = tool_counts.get(tool, 0) + 1

    top_tools = sorted(
        [{"name": k, "count": v} for k, v in tool_counts.items()],
        key=lambda x: x["count"],
        reverse=True,
    )[:8]

    return {
        "total_requests": total,
        "ok_count": ok_count,
        "error_count": error_count,
        "error_rate_pct": round((error_count / total) * 100, 1),
        "avg_total_ms": round(sum_total_ms / total, 1),
        "avg_llm_ms": round(sum_llm_ms / total, 1),
        "local_count": local_count,
        "cloud_count": cloud_count,
        "local_share_pct": round((local_count / total) * 100, 1),
        "total_tokens_in": sum_tokens_in,
        "total_tokens_out": sum_tokens_out,
        "total_cost_usd": round(sum_cost, 6),
        "top_tools": top_tools,
    }


# Istanza globale condivisa
trace_recorder = TraceRecorder()

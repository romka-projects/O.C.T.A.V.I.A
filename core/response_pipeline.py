"""
core/response_pipeline.py — Pipeline di elaborazione delle risposte LLM per O.C.T.A.V.I.A.

Responsabilità incapsulate:
- Consumo dello stream di risposte dalla sessione Gemini Live (`consume_session`).
- Gestione degli aggiornamenti di ripristino sessione (`session_resumption_update`).
- Slicing e accodamento dei pacchetti PCM audio in ingresso.
- Pulizia e deduplicazione delle trascrizioni (output/input) e alimentazione dei visemi.
- Pulizia testo per sintesi TTS (`clean_text_for_tts`).
- Invocazione asincrona dei tool dichiarati, gestione errori tool e invio delle `FunctionResponse`.
"""
from __future__ import annotations

import asyncio
import re
import threading
import time
from typing import Any, Callable, Optional

from google.genai import types

from core.audio_io import clean_transcript, is_repeat_chunk
from core.logger import get_logger
from core.message_channels import make_chat_record, make_notification_record
from core.session_state import SessionState
from core.trace_recorder import extract_usage_tokens

logger = get_logger("core")

AUDIO_SLICE_BYTES = 2400

_MD_CODE_FENCE_RE = re.compile(r"```[\s\S]*?```")
_MD_INLINE_RE = re.compile(r"[`*_~#]+")
_MULTI_SPACE_RE = re.compile(r"\s+")


def clean_text_for_tts(text: str) -> str:
    """
    Pulisce una stringa prodotta dall'LLM per renderla adatta al TTS e ai visemi:
    rimuove token di controllo Gemini, blocchi/simboli Markdown e spazi ridondanti.
    """
    if not text:
        return ""
    cleaned = clean_transcript(text)
    cleaned = _MD_CODE_FENCE_RE.sub(" ", cleaned)
    cleaned = _MD_INLINE_RE.sub("", cleaned)
    return _MULTI_SPACE_RE.sub(" ", cleaned).strip()


def is_tool_error_result(res_text: str) -> bool:
    """Determina se il risultato testuale restituito da un tool rappresenta un errore."""
    low_res = (res_text or "").lower().strip()
    return (
        (low_res.startswith("tool '") and "failed:" in low_res)
        or "plugin failed:" in low_res
        or low_res.startswith("errore")
        or low_res.startswith("error:")
        or low_res.startswith("unknown tool:")
    )


class ResponsePipeline:
    """Elabora le risposte in streaming del modello Live (audio, trascrizioni, visemi, tool calls)."""

    def __init__(
        self,
        *,
        state: SessionState,
        audio: Any,
        dispatcher: Any,
        ui: Any,
        live_network_errors: tuple[type[BaseException], ...],
        request_reconnect_cb: Callable[..., None],
        on_user_transcript_cb: Optional[Callable[[str], None]] = None,
        get_dashboard_cb: Optional[Callable[[], Any]] = None,
        trace_recorder: Optional[Any] = None,
    ) -> None:
        self.state = state
        self.audio = audio
        self.dispatcher = dispatcher
        self.ui = ui
        self._live_network_errors = live_network_errors
        self._request_reconnect = request_reconnect_cb
        self._on_user_transcript = on_user_transcript_cb
        self._get_dashboard = get_dashboard_cb
        self._trace_recorder = trace_recorder
        self._trace_lock = threading.Lock()
        self._active_trace: Optional[dict[str, Any]] = None
        self._active_model: str = "gemini-live"
        self._bg_tasks: set[asyncio.Task] = set()

    def set_active_model(self, model: str) -> None:
        """Aggiorna il nome del modello Live attivo per i record di tracciamento."""
        if model:
            with self._trace_lock:
                self._active_model = str(model)

    def start_request_trace(self, prompt: str = "", model: Optional[str] = None) -> Optional[dict[str, Any]]:
        """Avvia (o sostituisce) la traccia attiva per una nuova richiesta testuale/vocale."""
        if self._trace_recorder is None:
            return None
        with self._trace_lock:
            resolved_model = str(model or self._active_model or "gemini-live")
            ctx = self._trace_recorder.start_trace(prompt, model=resolved_model)
            self._active_trace = ctx
            return ctx

    def _ensure_active_trace(self, prompt: str = "") -> Optional[dict[str, Any]]:
        if self._trace_recorder is None:
            return None
        with self._trace_lock:
            if self._active_trace is None:
                self._active_trace = self._trace_recorder.start_trace(
                    prompt,
                    model=self._active_model or "gemini-live",
                )
            elif prompt and not self._active_trace.get("prompt_preview"):
                self._active_trace["prompt_preview"] = prompt[:120]
            return self._active_trace

    def _finish_active_trace(
        self,
        *,
        prompt_preview: Optional[str] = None,
        status: str = "ok",
        error: Optional[str] = None,
    ) -> None:
        if self._trace_recorder is None:
            return
        with self._trace_lock:
            ctx = self._active_trace
            self._active_trace = None
        if ctx is None:
            return
        try:
            self._trace_recorder.finish_trace(
                ctx,
                prompt_preview=prompt_preview if prompt_preview else None,
                stt_ms=float(ctx.get("stt_ms", 0.0) or 0.0),
                llm_ms=float(ctx.get("llm_ms", 0.0) or 0.0),
                tokens_in=int(ctx.get("tokens_in", 0) or 0),
                tokens_out=int(ctx.get("tokens_out", 0) or 0),
                status=status,
                error=error,
            )
        except Exception as exc:
            logger.debug("Errore chiusura traccia Live: %s", exc)

    def _track_task(self, coro: Any) -> asyncio.Task:
        """Crea un task asyncio mantenendone un riferimento forte fino al completamento."""
        task = asyncio.create_task(coro)
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)
        return task

    async def consume_session(self, session: Any) -> None:
        """Consuma in streaming tutte le risposte provenienti da `session.receive()`."""
        logger.info("Ricezione avviata")
        out_buf: list[str] = []
        in_buf: list[str] = []

        try:
            async for response in session.receive():
                should_continue = await self.process_response(
                    response=response,
                    session=session,
                    in_buf=in_buf,
                    out_buf=out_buf,
                )
                if not should_continue:
                    return

            logger.warning("Sessione Live completata dal server.")
            self.ui.write_log("SYS: Sessione completata dal server — riconnessione automatica...")
            self._request_reconnect(keep_context=True, reason="fine flusso live da server")
            return

        except asyncio.CancelledError:
            raise

        except self._live_network_errors as net_err:
            self._finish_active_trace(status="error", error=f"{type(net_err).__name__}: {net_err}")
            logger.warning("Disconnessione/Timeout ricezione Live (%s): %s", type(net_err).__name__, net_err)
            self.ui.write_log(f"SYS: Connessione Live interrotta ({type(net_err).__name__}) — riconnessione...")
            self._request_reconnect(keep_context=True, reason=f"errore rete ricezione ({type(net_err).__name__})")
            return

        except Exception as e:
            self._finish_active_trace(status="error", error=f"{type(e).__name__}: {e}")
            logger.error("Errore imprevisto ricezione audio (%s): %s", type(e).__name__, e, exc_info=True)
            self.ui.write_log(f"SYS: Errore ricezione audio ({type(e).__name__}) — riconnessione...")
            self._request_reconnect(keep_context=True, reason=f"errore ricezione ({type(e).__name__})")
            return

    async def process_response(
        self,
        *,
        response: Any,
        session: Any,
        in_buf: list[str],
        out_buf: list[str],
    ) -> bool:
        """
        Elabora un singolo pacchetto `response` dello stream Gemini Live.
        Restituisce False solo se la sessione deve essere interrotta (es. errore rete su tool response).
        """
        self._handle_session_resumption(response)

        if self._trace_recorder is not None:
            t_in, t_out = extract_usage_tokens(response)
            if t_in or t_out:
                ctx = self._ensure_active_trace()
                if ctx is not None:
                    if t_in:
                        ctx["tokens_in"] = t_in
                    if t_out:
                        ctx["tokens_out"] = t_out

        audio_data = getattr(response, "data", None)
        if audio_data:
            self._handle_audio_chunk(audio_data)

        server_content = getattr(response, "server_content", None)
        if server_content:
            interrupted_skip = self._handle_server_content(server_content, in_buf, out_buf)
            if interrupted_skip:
                return True

        tool_call = getattr(response, "tool_call", None)
        if tool_call:
            ok = await self._handle_tool_calls(tool_call, session)
            if not ok:
                return False

        return True

    def _handle_session_resumption(self, response: Any) -> None:
        sru = getattr(response, "session_resumption_update", None)
        if sru is None:
            return
        if getattr(sru, "resumable", False) and getattr(sru, "new_handle", None):
            if self.state.update_resume_handle(sru.new_handle):
                logger.info("Ripristino sessione abilitato")

    def _handle_audio_chunk(self, audio_data: bytes) -> None:
        if self.audio.interrupted:
            return
        ctx = self._ensure_active_trace()
        if ctx is not None and not ctx.get("llm_ms"):
            ctx["llm_ms"] = (time.perf_counter() - ctx["t_start"]) * 1000.0
        self.state.mark_turn_started()
        queue = getattr(self.audio, "audio_in_queue", None)
        if queue is None:
            return
        for i in range(0, len(audio_data), AUDIO_SLICE_BYTES):
            queue.put_nowait(audio_data[i : i + AUDIO_SLICE_BYTES])

    def _feed_visemes(self, text: str) -> None:
        visemes = getattr(self.audio, "visemes", None)
        cleaned = clean_text_for_tts(text)
        if visemes is not None and cleaned:
            visemes.feed_text(cleaned)

    def _handle_server_content(
        self,
        sc: Any,
        in_buf: list[str],
        out_buf: list[str],
    ) -> bool:
        """
        Elabora trascrizioni in ingresso/uscita, visemi e completamento del turno.
        Restituisce True se il turno era interrotto e il resto del frame va saltato.
        """
        out_tr = getattr(sc, "output_transcription", None)
        if out_tr and getattr(out_tr, "text", None):
            txt = clean_transcript(out_tr.text)
            if txt and not is_repeat_chunk(txt, out_buf):
                ctx = self._ensure_active_trace()
                if ctx is not None and not ctx.get("llm_ms"):
                    ctx["llm_ms"] = (time.perf_counter() - ctx["t_start"]) * 1000.0
                out_buf.append(txt)
                self._feed_visemes(txt)

        in_tr = getattr(sc, "input_transcription", None)
        if in_tr and getattr(in_tr, "text", None):
            txt = clean_transcript(in_tr.text)
            if txt:
                ctx = self._ensure_active_trace(prompt=txt)
                if ctx is not None and not ctx.get("stt_ms"):
                    ctx["stt_ms"] = (time.perf_counter() - ctx["t_start"]) * 1000.0
                in_buf.append(txt)
                self.state.touch_user_speech()

        if getattr(sc, "turn_complete", False):
            self.state.mark_turn_complete()

            if self.audio.interrupted:
                full_in = " ".join(in_buf).strip()
                self._finish_active_trace(prompt_preview=full_in or None, status="ok")
                self.audio.interrupted = False
                in_buf.clear()
                out_buf.clear()
                visemes = getattr(self.audio, "visemes", None)
                if visemes is not None:
                    visemes.reset()
                return True

            self._finalize_turn(in_buf, out_buf)

        return False

    def _finalize_turn(self, in_buf: list[str], out_buf: list[str]) -> None:
        full_in = " ".join(in_buf).strip()
        if full_in:
            self.audio.last_out_logged = ""
            self.ui.write_log(f"Tu: {full_in}")
            self.state.record_user_message(full_in)
            if self._on_user_transcript is not None:
                self._on_user_transcript(full_in)
            self._schedule_dashboard_log("user", full_in)
        in_buf.clear()

        full_out = " ".join(out_buf).strip()
        if full_out and len(full_out) >= 12 and self.audio.last_out_logged:
            if full_out in self.audio.last_out_logged:
                full_out = ""

        if full_out:
            self.audio.last_out_logged = full_out
            self.ui.write_log(f"{self.state.assistant_name}: {full_out}")
            self.state.record_assistant_message(full_out)
            self._schedule_dashboard_log("octavia", full_out)
        out_buf.clear()

        self._finish_active_trace(prompt_preview=full_in or None, status="ok")

        if getattr(self.dispatcher, "vision_close_pending", False):
            self.dispatcher.vision_close_pending = False
            self.dispatcher.vision_busy = False
            self._schedule_vision_close()
        elif (
            getattr(self.dispatcher, "vision_busy", False)
            and getattr(self.dispatcher, "pending_vision", None) is None
        ):
            self.dispatcher.vision_busy = False

    def _schedule_dashboard_log(self, speaker: str, text: str) -> None:
        if self._get_dashboard is None:
            return
        dashboard = self._get_dashboard()
        if dashboard is None:
            return
        try:
            payload = make_chat_record(speaker, text)
            self._track_task(dashboard.broadcast(payload))
        except RuntimeError:
            pass

    def _schedule_dashboard_notification(self, text: str, category: str = "SYSTEM") -> None:
        if self._get_dashboard is None:
            return
        dashboard = self._get_dashboard()
        if dashboard is None:
            return
        try:
            payload = make_notification_record(text, category=category)
            self._track_task(dashboard.broadcast(payload))
        except RuntimeError:
            pass

    def _schedule_vision_close(self) -> None:
        async def _cam_close() -> None:
            await asyncio.sleep(2.0)
            self.ui.stop_camera_stream()

        try:
            self._track_task(_cam_close())
        except RuntimeError:
            pass

    async def _execute_single_tool_call(self, fc: Any) -> Any:
        logger.info("Tool call: %s", fc.name)
        ctx = self._ensure_active_trace()
        if ctx is not None and self._trace_recorder is not None:
            self._trace_recorder.record_tool(ctx, fc.name)
        try:
            if fc.name != "save_memory":
                self.ui.write_log(f"SYS: [IN CORSO] Esecuzione '{fc.name}'...")
        except Exception:
            pass

        try:
            fr = await self.dispatcher.execute_tool(fc)

            res_text = ""
            try:
                if isinstance(fr.response, dict):
                    res_text = str(fr.response.get("result", "") or "")
            except Exception:
                pass

            if fc.name != "save_memory":
                if is_tool_error_result(res_text):
                    self.ui.write_log(f"SYS: [ERRORE] '{fc.name}' — {res_text[:140]}")
                    self._schedule_dashboard_notification(
                        f"[ERRORE] '{fc.name}' — {res_text[:140]}",
                        category="SYSTEM",
                    )
                else:
                    self.ui.write_log(f"SYS: [COMPLETATO] '{fc.name}' eseguito.")
                    if fc.name in ("run_protocol", "pomodoro", "reminder", "diagnose_last_error"):
                        cat = (
                            "Z.O.N.E."
                            if fc.name == "pomodoro"
                            else ("REMINDER" if fc.name == "reminder" else "SYSTEM")
                        )
                        self._schedule_dashboard_notification(
                            f"'{fc.name}' eseguito con successo.",
                            category=cat,
                        )
            return fr

        except Exception as tool_err:
            logger.error("Errore esecuzione tool '%s': %s", fc.name, tool_err, exc_info=True)
            try:
                self.ui.write_log(f"SYS: [ERRORE] '{fc.name}' — {tool_err}")
            except Exception:
                pass
            self._schedule_dashboard_notification(
                f"[ERRORE] '{fc.name}' — {tool_err}",
                category="SYSTEM",
            )
            return types.FunctionResponse(
                id=getattr(fc, "id", None),
                name=fc.name,
                response={"result": f"Tool '{fc.name}' failed: {tool_err}"},
            )

    async def _handle_tool_calls(self, tool_call: Any, session: Any) -> bool:
        calls = list(tool_call.function_calls or ())
        if len(calls) > 1:
            fn_responses = list(await asyncio.gather(*(self._execute_single_tool_call(fc) for fc in calls)))
        else:
            fn_responses = [await self._execute_single_tool_call(fc) for fc in calls]

        try:
            await session.send_tool_response(function_responses=fn_responses)
            await self.dispatcher.flush_pending_vision(session)
            return True
        except self._live_network_errors as tool_net_err:
            logger.warning(
                "Errore rete invio tool response (%s): %s",
                type(tool_net_err).__name__,
                tool_net_err,
            )
            self.ui.write_log("SYS: Errore di rete invio risposta strumenti — riconnessione...")
            self._request_reconnect(
                keep_context=True,
                reason=f"errore rete tool response ({type(tool_net_err).__name__})",
            )
            return False

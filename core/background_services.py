"""
Servizi in background per Octavia AI.
Gestisce controlli proattivi, monitoraggio dello stato di salute del sistema, riassunti dello stato dell'active workspace a lungo termine.
"""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Callable

from actions.background_monitor import check_all as monitor_check_all
from actions.background_monitor import list_monitors
from actions.proactive import ProactiveEngine
from actions.system_monitor import SystemMonitor
from memory.memory_manager import load_memory, save_session_summary


class BackgroundServices:
    """Gestisce i thread in background e le attività ricorrenti per l'assistente Octavia."""

    def __init__(self):
        self.sys_monitor = SystemMonitor()
        self.proactive = ProactiveEngine()

    async def save_session_summary(self, session_log: list[str]) -> None:
        """Riassume la sessione e aggiorna l'Active Workspace State in long_term.json."""
        if len(session_log) < 3:
            return
        log_copy = list(session_log)
        convo = "\n".join(log_copy[-40:])
        prompt = (
            "Analizza questa conversazione e restituisci ESCLUSIVAMENTE un oggetto JSON valido "
            "(senza markdown o testo aggiuntivo) con queste chiavi in italiano:\n"
            '{\n'
            '  "summary": "Riassunto di 1-2 frasi su cosa è stato fatto nella sessione",\n'
            '  "active_project": "Nome del progetto o ambito attivo (es. O.C.T.A.V.I.A., pipeline bioinformatica, ecc.)",\n'
            '  "last_task": "Ultimo task o file specifico toccato",\n'
            '  "next_step": "Prossimo step rimasto da completare"\n'
            '}\n\n'
            "Conversazione:\n" + convo
        )
        try:
            from core import gemini
            raw = await asyncio.to_thread(
                gemini.text, prompt, gemini.SMART, None, 30_000,
            )
            if not raw:
                return
            cleaned = raw.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.strip("`")
                if cleaned.lower().startswith("json"):
                    cleaned = cleaned[4:].strip()
            ws_dict: dict[str, str] = {}
            summary = cleaned
            try:
                parsed = json.loads(cleaned)
                if isinstance(parsed, dict):
                    summary = str(parsed.get("summary", "") or "").strip()
                    ws_dict = {
                        "active_project": str(parsed.get("active_project", "") or "").strip(),
                        "last_task":      str(parsed.get("last_task", "") or "").strip(),
                        "next_step":      str(parsed.get("next_step", "") or "").strip(),
                        "summary":        summary,
                    }
            except Exception:
                ws_dict = {"summary": summary[:260]}

            if summary or ws_dict:
                save_session_summary(summary or cleaned[:260], "Italian", workspace_state=ws_dict)
                print(f"[Memory] 💾 Riassunto e Active Workspace State salvati: {(summary or cleaned)[:60]}...")
                if len(session_log) > 10:
                    del session_log[:-6]
        except Exception as e:
            print(f"[Memory] ⚠️ Salvataggio riassunto sessione fallito: {e}")

    async def run_system_monitor(
        self,
        get_session_cb: Callable[[], Any],
        is_awake_cb: Callable[[], bool],
        is_speaking_cb: Callable[[], bool],
        get_last_user_speech_cb: Callable[[], float],
        ui_log_cb: Callable[[str], None] | None = None,
    ) -> None:
        """Notifiche CRITICHE vocali quando le metriche hardware superano le soglie."""
        while True:
            await asyncio.sleep(10)
            try:
                alert = await asyncio.to_thread(self.sys_monitor.check)
                session = get_session_cb()
                if not alert or not session or not is_awake_cb():
                    continue
                if ui_log_cb:
                    try:
                        ui_log_cb(f"SYS: [ALLARME CRITICO] {alert}")
                    except Exception:
                        pass
                if is_speaking_cb() or (time.monotonic() - get_last_user_speech_cb()) < 10:
                    continue
                await session.send_client_content(
                    turns={"role": "user", "parts": [{"text": alert}]},
                    turn_complete=True,
                )
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"[Monitor] ⚠️ Avviso di sistema non inviato: {e}")

    async def run_background_monitor(
        self,
        get_session_cb: Callable[[], Any],
        is_awake_cb: Callable[[], bool],
        is_speaking_cb: Callable[[], bool],
        get_last_user_speech_cb: Callable[[], float],
        ui_log_cb: Callable[[str], None] | None = None,
        is_chess_active_cb: Callable[[], bool] | None = None,
    ) -> None:
        """Verifica gli argomenti monitorati; accoda silenziosamente le novità non critiche. Rispetta la concentrazione in S.T.R.A.T.O.S."""
        await asyncio.sleep(300)
        while True:
            try:
                session = get_session_cb()
                if session and is_awake_cb():
                    chess_active = bool(is_chess_active_cb and is_chess_active_cb())
                    alerts = await asyncio.to_thread(monitor_check_all)
                    for alert in alerts:
                        if self.proactive.is_critical(alert):
                            if not chess_active and not is_speaking_cb() and (time.monotonic() - get_last_user_speech_cb()) >= 15:
                                msg = (
                                    f"{alert}\n\n"
                                    "Informa l'utente di questo aggiornamento critico in italiano in una sola frase."
                                )
                                await session.send_client_content(
                                    turns={"role": "user", "parts": [{"text": msg}]},
                                    turn_complete=True,
                                )
                                await asyncio.sleep(4)
                        else:
                            if not chess_active:
                                self.proactive.enqueue_note(alert, ui_log_cb=ui_log_cb)
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"[Monitor] ⚠️ Background check error: {e}")
            await asyncio.sleep(1800)

    async def run_proactive_mode(
        self,
        get_session_cb: Callable[[], Any],
        is_awake_cb: Callable[[], bool],
        is_speaking_cb: Callable[[], bool],
        get_last_user_speech_cb: Callable[[], float],
        get_session_log_cb: Callable[[], list[str]],
        ui_log_cb: Callable[[str], None] | None = None,
        is_chess_active_cb: Callable[[], bool] | None = None,
    ) -> None:
        """
        Modalità proattiva non-disturbante:
        I check-in informativi non interrompono l'utente a voce ma vengono registrati
        nel log UI e accodati in `pending_notes` per la prossima risposta utile.
        Durante le partite a scacchi S.T.R.A.T.O.S. la proattività autonoma è sospesa per preservare il focus.
        """
        while True:
            await asyncio.sleep(60)
            try:
                session = get_session_cb()
                if not session or not is_awake_cb():
                    continue
                if is_speaking_cb():
                    continue
                chess_active = bool(is_chess_active_cb and is_chess_active_cb())
                if chess_active or not self.proactive.should_trigger(get_last_user_speech_cb(), is_chess_active=chess_active):
                    continue

                self.proactive.mark_triggered()
                memory = await asyncio.to_thread(load_memory)
                monitors = await asyncio.to_thread(list_monitors)
                log = get_session_log_cb()
                recent_turns = log[-8:] if log else []

                note = self.proactive.build_silent_note(
                    memory=memory,
                    monitors=monitors or None,
                    recent_turns=recent_turns or None,
                )
                self.proactive.enqueue_note(note, ui_log_cb=ui_log_cb)
                print(f"[OCTAVIA] Nota proattiva accodata silenziosamente: {note}")
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"[Proactive] ⚠️ {e}")

    async def run_sleep_watch(
        self,
        is_awake_cb: Callable[[], bool],
        timeout: float,
        get_last_user_speech_cb: Callable[[], float],
        sleep_cb: Callable[[str], None],
        is_chess_active_cb: Callable[[], bool] | None = None,
    ) -> None:
        """Sospensione automatica (sleep) dopo un timeout di inattività. Non addormenta Octavia se una partita S.T.R.A.T.O.S. è in corso."""
        while True:
            await asyncio.sleep(5)
            try:
                if is_chess_active_cb and is_chess_active_cb():
                    continue
                is_silent_for_too_long = (time.monotonic() - get_last_user_speech_cb()) > timeout
                if is_awake_cb() and is_silent_for_too_long:
                    sleep_cb("inattività")
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"[SleepWatch] ⚠️ {e}")

    async def run_memory_trimmer(self, interval: float = 300.0) -> None:
        """Garbage collection periodica in background e riduzione del working set della memoria a livello di SO."""
        import gc
        import platform
        _is_win = platform.system() == "Windows"
        while True:
            await asyncio.sleep(interval)
            try:
                gc.collect()
                if _is_win:
                    import ctypes
                    ctypes.windll.psapi.EmptyWorkingSet(
                        ctypes.windll.kernel32.GetCurrentProcess()
                    )
            except asyncio.CancelledError:
                break
            except Exception:
                pass

    async def run_state_heartbeat(
        self,
        record_heartbeat_cb: Callable[[], None],
        interval: float = 60.0,
    ) -> None:
        """Aggiorna periodicamente `last_active_ts` in `memory/system_state.json` senza bloccare il loop."""
        while True:
            await asyncio.sleep(interval)
            try:
                await asyncio.to_thread(record_heartbeat_cb)
            except asyncio.CancelledError:
                break
            except Exception:
                pass

    async def run_scheduler(
        self,
        schedule_runner: Any,
        interval: float = 20.0,
    ) -> None:
        """Esegue periodicamente `schedule_runner.tick()` senza bloccare l'event loop."""
        while True:
            try:
                await asyncio.to_thread(schedule_runner.tick)
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"[ScheduleRunner] ⚠️ Errore tick periodico: {e}")
            await asyncio.sleep(interval)

    async def run_cenerentola_watch(
        self,
        ui_log_cb: Callable[[str], None] | None = None,
        player: Any = None,
        config_path: Any = None,
    ) -> None:
        """Monitora `config/cenerentola.json` e avvia il Protocollo Cenerentola al secondo configurato."""
        from actions.protocollo_cenerentola import (
            check_cenerentola_due,
            run_protocollo_cenerentola,
        )

        while True:
            try:
                is_due, seconds_left = await asyncio.to_thread(
                    check_cenerentola_due,
                    config_path=config_path,
                )
                if is_due:
                    if ui_log_cb:
                        try:
                            ui_log_cb("SYS: [Cenerentola] Avvio invio auguri WhatsApp...")
                        except Exception:
                            pass
                    report = await asyncio.to_thread(
                        run_protocollo_cenerentola,
                        False,
                        player=player,
                        config_path=config_path,
                    )
                    print(f"[Cenerentola] Esecuzione completata:\n{report}")
                    if ui_log_cb:
                        try:
                            ui_log_cb(f"SYS: [Cenerentola]\n{report}")
                        except Exception:
                            pass
                    sleep_for = 30.0
                elif seconds_left <= 60.0:
                    sleep_for = max(0.25, min(0.5, seconds_left))
                else:
                    sleep_for = min(30.0, max(1.0, seconds_left - 30.0))
                await asyncio.sleep(sleep_for)
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"[Cenerentola] ⚠️ Errore watcher: {e}")
                await asyncio.sleep(30.0)

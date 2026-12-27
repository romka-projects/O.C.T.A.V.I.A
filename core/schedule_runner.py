"""
core/schedule_runner.py — Scheduler dichiarativo leggero basato su `config/schedules.json`.
"""
from __future__ import annotations

import datetime
import json
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

DAY_MAP = {0: "mon", 1: "tue", 2: "wed", 3: "thu", 4: "fri", 5: "sat", 6: "sun"}


def _default_schedules_path() -> Path:
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).parent
    else:
        base = Path(__file__).resolve().parent.parent
    return base / "config" / "schedules.json"


class ScheduleRunner:
    """
    Scheduler dichiarativo leggero basato su config/schedules.json.
    Supporta routine di tipo: 'protocol', 'action', 'notify'.
    """

    def __init__(
        self,
        config_path: str | Path = "config/schedules.json",
        on_protocol: Optional[Callable[[str], Any]] = None,
        on_action: Optional[Callable[[str], Any]] = None,
        on_notify: Optional[Callable[[str], Any]] = None,
    ):
        if isinstance(config_path, str) and config_path == "config/schedules.json":
            self.config_path = _default_schedules_path()
        else:
            self.config_path = Path(config_path)
        self.on_protocol = on_protocol
        self.on_action = on_action
        self.on_notify = on_notify

        self._lock = threading.Lock()
        self._last_run: Dict[str, str] = {}  # {schedule_id: "YYYY-MM-DD HH:MM"}
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def load_schedules(self) -> List[Dict[str, Any]]:
        if not self.config_path.exists():
            return []
        try:
            data = json.loads(self.config_path.read_text(encoding="utf-8"))
            return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []
        except Exception as err:
            print(f"[ScheduleRunner] Errore lettura {self.config_path}: {err}")
            return []

    def check_due(self, now: Optional[datetime.datetime] = None) -> List[Dict[str, Any]]:
        """Controlla e restituisce le routine in scadenza nel minuto corrente."""
        now = now or datetime.datetime.now()
        current_time = now.strftime("%H:%M")
        current_day = DAY_MAP[now.weekday()]
        run_key = now.strftime("%Y-%m-%d %H:%M")

        due: List[Dict[str, Any]] = []
        with self._lock:
            for item in self.load_schedules():
                if not item.get("enabled", False):
                    continue
                sched_id = item.get("id")
                if not sched_id:
                    continue
                days = [str(d).lower() for d in item.get("days", list(DAY_MAP.values()))]
                if current_day not in days:
                    continue
                if item.get("time") != current_time:
                    continue
                if self._last_run.get(sched_id) == run_key:
                    continue

                self._last_run[sched_id] = run_key
                due.append(item)
        return due

    def execute_item(self, item: Dict[str, Any]) -> None:
        sched_type = str(item.get("type", "") or "").lower()
        target = str(item.get("target", "") or "")
        sched_id = item.get("id", "unknown")

        try:
            if sched_type == "protocol" and self.on_protocol:
                self.on_protocol(target)
            elif sched_type == "action" and self.on_action:
                self.on_action(target)
            elif sched_type == "notify" and self.on_notify:
                self.on_notify(target)
            else:
                print(f"[ScheduleRunner] Routine '{sched_id}' ignorata (tipo '{sched_type}' non collegato).")
        except Exception as err:
            print(f"[ScheduleRunner] Errore esecuzione '{sched_id}': {err}")

    def tick(self, now: Optional[datetime.datetime] = None) -> int:
        """Esegue un singolo controllo. Comodo da agganciare a un loop già esistente."""
        due = self.check_due(now=now)
        for item in due:
            self.execute_item(item)
        return len(due)

    def start(self, interval_sec: float = 20.0) -> None:
        """Avvia un thread daemon opzionale se non hai già un loop periodico."""
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()

        def _loop():
            while not self._stop_event.is_set():
                self.tick()
                self._stop_event.wait(interval_sec)

        self._thread = threading.Thread(target=_loop, daemon=True, name="OctaviaScheduler")
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)


# Istanza globale condivisa
schedule_runner = ScheduleRunner()

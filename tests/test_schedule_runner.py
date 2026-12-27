"""
tests/test_schedule_runner.py — Test unitari e di integrazione per `core/schedule_runner.py`,
`config/schedules.json` e `BackgroundServices.run_scheduler`.
"""
from __future__ import annotations

import asyncio
import datetime
import json
import sys
import time
from pathlib import Path

root_dir = Path(__file__).resolve().parent.parent
if str(root_dir) not in sys.path:
    sys.path.insert(0, str(root_dir))

from core.background_services import BackgroundServices
from core.schedule_runner import ScheduleRunner, schedule_runner


def test_default_schedules_json_is_valid():
    schedules = schedule_runner.load_schedules()
    assert isinstance(schedules, list)
    assert len(schedules) >= 2
    ids = {s.get("id") for s in schedules}
    assert "morning_briefing" in ids
    assert "study_reminder" in ids


def test_schedule_runner_check_due_dedup_and_execute(tmp_path):
    cfg = tmp_path / "schedules.json"
    cfg.write_text(
        json.dumps([
            {
                "id": "proto_job",
                "enabled": True,
                "time": "08:30",
                "days": ["mon", "tue"],
                "type": "protocol",
                "target": "studio",
            },
            {
                "id": "action_job",
                "enabled": True,
                "time": "08:30",
                "days": ["mon"],
                "type": "action",
                "target": "weather_report",
            },
            {
                "id": "notify_job",
                "enabled": True,
                "time": "08:30",
                "days": ["mon"],
                "type": "notify",
                "target": "Sessione di studio!",
            },
            {
                "id": "disabled_job",
                "enabled": False,
                "time": "08:30",
                "days": ["mon"],
                "type": "notify",
                "target": "Non deve partire",
            },
        ]),
        encoding="utf-8",
    )

    events: list[tuple[str, str]] = []
    runner = ScheduleRunner(
        config_path=cfg,
        on_protocol=lambda t: events.append(("protocol", t)),
        on_action=lambda t: events.append(("action", t)),
        on_notify=lambda t: events.append(("notify", t)),
    )

    # Lunedi 08:30 -> scattano 3 routine attive
    mon_0830 = datetime.datetime(2026, 12, 28, 8, 30, 5)
    assert runner.tick(now=mon_0830) == 3
    assert events == [
        ("protocol", "studio"),
        ("action", "weather_report"),
        ("notify", "Sessione di studio!"),
    ]

    # Stesso minuto (deduplicazione) -> 0 esecuzioni
    assert runner.tick(now=datetime.datetime(2026, 12, 28, 8, 30, 45)) == 0

    # Martedi 08:30 -> solo proto_job
    events.clear()
    tue_0830 = datetime.datetime(2026, 12, 29, 8, 30, 0)
    assert runner.tick(now=tue_0830) == 1
    assert events == [("protocol", "studio")]

    # Mercoledi 08:30 -> nessuna
    assert runner.tick(now=datetime.datetime(2026, 12, 30, 8, 30, 0)) == 0


def test_schedule_runner_handles_invalid_json_and_callback_errors(tmp_path):
    bad_cfg = tmp_path / "broken.json"
    bad_cfg.write_text("{not valid json", encoding="utf-8")
    runner = ScheduleRunner(config_path=bad_cfg)
    assert runner.load_schedules() == []
    assert runner.tick() == 0

    # Callback che solleva eccezione non deve crashare tick()
    ok_cfg = tmp_path / "ok.json"
    ok_cfg.write_text(
        json.dumps([
            {
                "id": "boom",
                "enabled": True,
                "time": "10:00",
                "days": ["mon"],
                "type": "notify",
                "target": "ciao",
            }
        ]),
        encoding="utf-8",
    )
    runner2 = ScheduleRunner(
        config_path=ok_cfg,
        on_notify=lambda _: (_ for _ in ()).throw(RuntimeError("errore simulato")),
    )
    assert runner2.tick(now=datetime.datetime(2026, 12, 28, 10, 0, 0)) == 1


def test_schedule_runner_thread_start_stop_and_async_service(tmp_path):
    now = datetime.datetime.now()
    day_name = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"][now.weekday()]
    cfg = tmp_path / "live.json"
    cfg.write_text(
        json.dumps([
            {
                "id": "now_job",
                "enabled": True,
                "time": now.strftime("%H:%M"),
                "days": [day_name],
                "type": "notify",
                "target": "ping",
            }
        ]),
        encoding="utf-8",
    )

    received: list[str] = []
    runner = ScheduleRunner(config_path=cfg, on_notify=received.append)
    runner.start(interval_sec=0.05)
    deadline = time.monotonic() + 1.5
    while not received and time.monotonic() < deadline:
        time.sleep(0.02)
    runner.stop()
    assert received == ["ping"]

    # Verifica BackgroundServices.run_scheduler su asyncio
    received2: list[str] = []
    runner2 = ScheduleRunner(config_path=cfg, on_notify=received2.append)
    services = BackgroundServices()

    async def _run():
        task = asyncio.create_task(services.run_scheduler(runner2, interval=0.05))
        await asyncio.sleep(0.15)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(_run())
    assert received2 == ["ping"]

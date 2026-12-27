"""
Test suite per core/system_awareness.py e iniezione silenziosa in core/prompt_builder.py.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from core.prompt_builder import PromptBuilder
from core.system_awareness import (
    SystemAwarenessTracker,
    format_awareness_for_prompt,
    format_duration_it,
)


def test_format_duration_it():
    assert format_duration_it(0) == "0 secondi"
    assert format_duration_it(45) == "45 secondi"
    assert format_duration_it(3600) == "1 ora"
    assert format_duration_it(3 * 3600) == "3 ore"
    assert format_duration_it(3 * 3600 + 15 * 60) == "3 ore e 15 minuti"
    assert format_duration_it(86400 + 2 * 3600 + 5 * 60) == "1 giorno, 2 ore e 5 minuti"


def test_first_boot_shutdown_downtime_and_source_diff(tmp_path: Path):
    proj = tmp_path / "proj"
    (proj / "core").mkdir(parents=True)
    (proj / "__pycache__").mkdir(parents=True)

    f_main = proj / "main.py"
    f_core = proj / "core" / "mod.py"
    f_cache = proj / "__pycache__" / "ignored.py"
    f_main.write_text("print('v1')\n", encoding="utf-8")
    f_core.write_text("X = 1\n", encoding="utf-8")
    f_cache.write_text("IGNORED = True\n", encoding="utf-8")

    state_file = tmp_path / "system_state.json"
    t0 = 1_700_000_000.0

    # 1. Primo avvio: crea la baseline
    tracker1 = SystemAwarenessTracker(base_dir=proj, state_path=state_file)
    r1 = tracker1.on_boot(now_ts=t0)
    assert r1.first_run is True
    assert r1.downtime_seconds is None
    assert r1.total_tracked_files == 2  # __pycache__ escluso
    assert not r1.has_code_changes

    # 2. Spegnimento pulito dopo 10 minuti
    t_shutdown = t0 + 600.0
    tracker1.record_shutdown(now_ts=t_shutdown, refresh_snapshot=True)
    saved = json.loads(state_file.read_text(encoding="utf-8"))
    assert saved["clean_shutdown"] is True
    assert saved["last_shutdown_ts"] == t_shutdown

    # 3. Modifiche offline: modifica core/mod.py, aggiungi nuovo.py, rimuovi main.py
    f_core.write_text("X = 2  # modificato offline\n", encoding="utf-8")
    (proj / "nuovo.py").write_text("NEW = True\n", encoding="utf-8")
    f_main.unlink()

    # 4. Riavvio esattamente 3 ore dopo lo spegnimento
    t_reboot = t_shutdown + 3 * 3600.0
    tracker2 = SystemAwarenessTracker(base_dir=proj, state_path=state_file)
    r2 = tracker2.on_boot(now_ts=t_reboot)
    assert r2.first_run is False
    assert r2.previous_clean_shutdown is True
    assert r2.downtime_seconds == 3 * 3600.0
    assert r2.downtime_human == "3 ore"
    assert r2.modified_files == ["core/mod.py"]
    assert r2.added_files == ["nuovo.py"]
    assert r2.removed_files == ["main.py"]

    # 5. Verifica blocco silenzioso nel system prompt di PromptBuilder
    pb = PromptBuilder(assistant_name="Octavia", awareness_tracker=tracker2)
    cfg = pb.build_config(tool_declarations=[])
    sys_instr = str(cfg.system_instruction)
    assert "CONSAPEVOLEZZA DI SESSIONE E INTEGRITÀ CODICE" in sys_instr
    assert "3 ore" in sys_instr
    assert "core/mod.py" in sys_instr
    assert "nuovo.py" in sys_instr
    assert "main.py" in sys_instr
    assert "USO SILENZIOSO OBBLIGATORIO" in sys_instr


def test_unclean_shutdown_falls_back_to_heartbeat(tmp_path: Path):
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "app.py").write_text("A = 1\n", encoding="utf-8")
    state_file = tmp_path / "system_state.json"

    t0 = 1_700_000_000.0
    t1 = SystemAwarenessTracker(base_dir=proj, state_path=state_file)
    t1.on_boot(now_ts=t0)
    t1.record_heartbeat(now_ts=t0 + 120.0)
    # Simula crash: nessun record_shutdown() chiamato

    t2 = SystemAwarenessTracker(base_dir=proj, state_path=state_file)
    r2 = t2.on_boot(now_ts=t0 + 120.0 + 1800.0)
    assert r2.previous_clean_shutdown is False
    assert r2.downtime_seconds == 1800.0
    assert r2.downtime_human == "30 minuti"
    ctx = format_awareness_for_prompt(r2)
    assert "ultimo heartbeat registrato" in ctx


def test_corrupted_state_json_recovers_safely(tmp_path: Path):
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "a.py").write_text("pass\n", encoding="utf-8")
    state_file = tmp_path / "system_state.json"
    state_file.write_text("{corrupted json!!!", encoding="utf-8")

    tracker = SystemAwarenessTracker(base_dir=proj, state_path=state_file)
    report = tracker.on_boot(now_ts=time.time())
    assert report.first_run is True
    assert report.total_tracked_files == 1
    assert json.loads(state_file.read_text(encoding="utf-8"))["schema_version"] == 1

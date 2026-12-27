"""
tests/test_ecosystem_features.py — Test end-to-end per le 5 nuove funzionalità della Sezione 4:
1. Second Brain Unificato (POST /api/links/archive, GET /api/links, VaultMemoryPanel links view)
2. S.T.R.A.T.O.S. + Ripetizione Spaziata SM-2
3. Focus Autopilot (Z.O.N.E. + Music soft + Proactive quiet + riepilogo note)
4. Briefing "Cosa è cambiato" su richiesta (`actions/session_briefing.py`)
5. Manifest Dichiarativo & Pannello Permessi in `PluginManagerOverlay`
"""
from __future__ import annotations

import asyncio
import json
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace


def test_feature1_second_brain_unified_api_and_hud(tmp_path):
    from fastapi.testclient import TestClient
    from PyQt6.QtWidgets import QApplication
    from dashboard.server import DashboardServer
    from ui_components.overlays import VaultMemoryPanel

    srv = DashboardServer()
    links_dir = tmp_path / "vault" / "links"
    links_dir.mkdir(parents=True)
    archive_file = links_dir / "archivio_link.json"
    srv._links_archive_path = archive_file

    tok = "test_second_brain_token"
    srv._tokens.add(tok)
    headers = {"Authorization": f"Bearer {tok}"}
    client = TestClient(srv.app)

    # 1. Senza auth -> 401
    assert client.post("/api/links/archive", json={"url": "https://github.com/octavia"}).status_code == 401

    # 2. Schema pericoloso bloccato -> 400
    bad = client.post("/api/links/archive", json={"url": "file:///C:/Windows/win.ini"}, headers=headers)
    assert bad.status_code == 400

    # 3. Archiviazione valida con classificazione dominio + scrittura Markdown Vault
    ok = client.post(
        "/api/links/archive",
        json={"url": "https://github.com/google/python-fire", "context": "CLI Python utile"},
        headers=headers,
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["ok"] is True
    assert body["category"] == "Sviluppo & Codice"
    assert archive_file.exists()
    assert any(p.suffix == ".md" for p in links_dir.iterdir())

    # 4. Lettura e filtro via GET /api/links
    listed = client.get("/api/links?q=fire", headers=headers)
    assert listed.status_code == 200
    ldata = listed.json()
    assert ldata["total"] == 1
    assert "Sviluppo & Codice" in ldata["links"]

    # 5. VaultMemoryPanel vista Link Archiviati
    app = QApplication.instance() or QApplication([])
    panel = VaultMemoryPanel()
    panel.vault_path = tmp_path / "vault"
    panel.toggle_links_view()
    assert panel.stack.currentIndex() == 2
    assert panel.links_list.count() == 1
    panel.close()
    panel.deleteLater()


def test_feature2_stratos_sm2_spaced_repetition(tmp_path):
    from memory.stratos_tracker import (
        get_blunder_sm2_stats,
        get_due_blunders,
        get_random_blunder_puzzle,
        record_blunder_review,
        save_stratos_blunders,
    )

    bf = tmp_path / "stratos_blunders.json"
    today = date(2026, 12, 13)

    added = save_stratos_blunders(
        [
            {
                "fen": "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1",
                "played_move": "e7e6",
                "best_move": "e7e5",
                "eval_drop": 250,
                "move_num": 1,
                "next_review": today.isoformat(),
            },
            {
                "fen": "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2",
                "played_move": "f2f4",
                "best_move": "g1f3",
                "eval_drop": 180,
                "move_num": 2,
                "next_review": (today + timedelta(days=10)).isoformat(),
            },
        ],
        blunders_file=bf,
    )
    assert added == 2

    # Solo il primo è in scadenza oggi
    due = get_due_blunders(bf, as_of=today)
    assert len(due) == 1
    assert due[0]["played_move"] == "e7e6"

    picked = get_random_blunder_puzzle(bf, as_of=today)
    assert picked is not None and picked["played_move"] == "e7e6"

    # Ripasso perfetto (quality=5): avanza repetitions=1, interval=1, next_review=domani
    upd = record_blunder_review(due[0]["fen"], "e7e6", quality=5, blunders_file=bf, as_of=today)
    assert upd is not None
    assert upd["repetitions"] == 1
    assert upd["interval"] == 1
    assert upd["next_review"] == (today + timedelta(days=1)).isoformat()
    assert upd["solved_count"] == 1

    # Nessun blunder scaduto oggi ora
    assert get_due_blunders(bf, as_of=today) == []
    stats = get_blunder_sm2_stats(bf, as_of=today)
    assert stats["total"] == 2
    assert stats["due_today"] == 0
    assert stats["accuracy_pct"] == 100.0


def test_feature3_focus_autopilot_protocol():
    from actions.proactive import ProactiveEngine, is_global_focus_quiet_mode
    from core.protocol_runner import ProtocolRunner

    engine = ProactiveEngine()
    shown: list[tuple[str, str]] = []
    broadcasts: list[dict] = []

    class _DummyUI:
        def write_log(self, _msg: str) -> None:
            pass

        def show_content(self, title: str, text: str) -> None:
            shown.append((title, text))

        def switch_to_mini(self) -> None:
            pass

        def switch_to_full(self) -> None:
            pass

    class _DummyDash:
        async def broadcast(self, payload: dict) -> None:
            broadcasts.append(payload)

    runner = ProtocolRunner(
        ui=_DummyUI(),
        get_dashboard_cb=lambda: _DummyDash(),
        action_handlers={
            "pomodoro": lambda step: f"pomodoro:{step.get('action')}",
            "music": lambda step: f"music:{step.get('action')}:{step.get('volume')}",
            "speak": lambda step: f"speak:{step.get('text')}",
        },
    )

    # 1. Avvio Focus Autopilot tramite alias naturale "sessione profonda"
    rep_start = asyncio.run(runner.run_protocol("sessione profonda"))
    assert rep_start.ok is True
    assert rep_start.protocol_name == "focus_autopilot"
    assert is_global_focus_quiet_mode() is True
    assert any(b.get("type") == "focus_autopilot" and b.get("active") is True for b in broadcasts)

    # 2. Durante la sessione focus si accoda una nota proattiva
    engine.enqueue_note("Promemoria: rispondere all'email del laboratorio")

    # 3. Stop / Standby disattiva quiet mode e mostra il riepilogo delle note accodate
    rep_stop = asyncio.run(runner.run_protocol("standby"))
    assert rep_stop.ok is True
    assert is_global_focus_quiet_mode() is False
    assert any(t == "RIEPILOGO SESSIONE FOCUS" and "laboratorio" in body for t, body in shown)


def test_feature4_session_briefing_on_demand(tmp_path):
    from actions.session_briefing import build_session_briefing, session_briefing
    from memory.stratos_tracker import save_stratos_blunders

    class _FakeTracker:
        def get_boot_report(self):
            return {
                "downtime_human": "3 ore e 15 minuti",
                "added_files": ["actions/session_briefing.py"],
                "modified_files": ["core/engine.py"],
                "removed_files": [],
            }

    class _FakeSRS:
        def get_due_items(self):
            return [SimpleNamespace(title="Ciclo di Krebs", subject="Biologia")]

    bf = tmp_path / "stratos_blunders.json"
    save_stratos_blunders(
        [{"fen": "8/8/8/8/8/8/8/4K2k w - - 0 1", "played_move": "e1d1", "best_move": "e1f1"}],
        blunders_file=bf,
    )

    brief = build_session_briefing(
        awareness_tracker=_FakeTracker(),
        memory_data={
            "workspace_state": {
                "active_project": "O.C.T.A.V.I.A.",
                "last_task": "Refactor MainWindow",
                "next_step": "Testare Second Brain",
            }
        },
        srs_engine=_FakeSRS(),
        blunders_file=bf,
    )
    assert "3 ore e 15 minuti" in brief["hud_report"]
    assert "O.C.T.A.V.I.A." in brief["hud_report"]
    assert brief["srs_due_count"] == 1
    assert brief["stratos_due_count"] == 1
    assert "Ciclo di Krebs" in brief["hud_report"]
    assert "3 ore e 15 minuti" in brief["voice_summary"]

    # Verifica handler tool con player HUD
    captured: dict[str, str] = {}

    class _DummyPlayer:
        def show_content(self, title: str, text: str) -> None:
            captured["title"] = title
            captured["text"] = text

        def write_log(self, _msg: str) -> None:
            pass

    spoken = session_briefing({}, player=_DummyPlayer())
    assert isinstance(spoken, str) and len(spoken) > 10
    assert captured.get("title") == "BRIEFING DI RIENTRO"


def test_feature5_declarative_permissions_and_plugin_overlay(tmp_path):
    from PyQt6.QtWidgets import QApplication
    from core.action_loader import discover_actions
    from core.plugin_loader import discover_plugins
    from ui_components.overlays import PluginManagerOverlay

    # 1. Azione con permissions e requires_confirm
    actions_dir = tmp_path / "actions"
    actions_dir.mkdir()
    (actions_dir / "demo_perm_action.py").write_text(
        'def _h(parameters=None): return "ok"\n'
        'TOOL = {\n'
        '    "name": "demo_perm_action",\n'
        '    "description": "Azione test permessi",\n'
        '    "parameters": {"type": "OBJECT", "properties": {}},\n'
        '    "handler": _h,\n'
        '    "permissions": ["fs_read", "network", "invalid_perm"],\n'
        '    "requires_confirm": True,\n'
        '}\n',
        encoding="utf-8",
    )
    areg = discover_actions(actions_dir=actions_dir, reserved_names=set())
    arec = areg.get_record("demo_perm_action")
    assert arec is not None
    assert arec.permissions == ("fs_read", "network")
    assert arec.requires_confirm is True

    # 2. Plugin con permissions e requires_confirm
    plugins_dir = tmp_path / "plugins"
    plugins_dir.mkdir()
    (plugins_dir / "demo_perm_plugin.py").write_text(
        'PLUGIN = {\n'
        '    "name": "demo_perm_plugin",\n'
        '    "description": "Plugin test permessi",\n'
        '    "parameters": {"type": "OBJECT", "properties": {}},\n'
        '    "permissions": ["shell", "ui"],\n'
        '    "requires_confirm": True,\n'
        '}\n'
        'def run(parameters): return "done"\n',
        encoding="utf-8",
    )
    preg = discover_plugins(plugins_dir=plugins_dir, core_tool_names=set())
    ui_items = preg.list_for_ui()
    assert len(ui_items) == 1
    assert ui_items[0]["permissions"] == ["shell", "ui"]
    assert ui_items[0]["requires_confirm"] is True

    # 3. PluginManagerOverlay renderizza badge permessi ed espone segnali reload_requested/plugin_toggled
    app = QApplication.instance() or QApplication([])
    ov = PluginManagerOverlay(ui_items)
    assert hasattr(ov, "reload_requested")
    assert hasattr(ov, "plugin_toggled")
    ov.close()
    ov.deleteLater()

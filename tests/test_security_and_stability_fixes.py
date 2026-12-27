"""
Test di regressione per i bug critici, deadlock, sicurezza e stabilità di priorità ALTA.
"""
from __future__ import annotations

import os
import threading
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_gemini_client_timeout_is_in_milliseconds():
    from core import gemini

    with patch("google.genai.Client") as mock_client:
        gemini.client(timeout_ms=10_000, key="fake-key")
        kwargs = mock_client.call_args.kwargs
        assert kwargs["http_options"].timeout == 10_000

        gemini.client(timeout_ms=30_000, key="fake-key")
        kwargs2 = mock_client.call_args.kwargs
        assert kwargs2["http_options"].timeout == 30_000


def test_wake_word_start_listening_does_not_deadlock():
    from core.wake_word import WakeWordManager

    mgr = WakeWordManager()
    done = threading.Event()

    with patch.object(mgr, "_load_engine", lambda: None):
        def _run():
            mgr.start_listening()
            done.set()

        th = threading.Thread(target=_run, daemon=True)
        th.start()
        assert done.wait(timeout=2.0), "Deadlock in WakeWordManager.start_listening()"


def test_vision_busy_resets_after_screenshot_turn():
    from core.response_pipeline import ResponsePipeline
    from core.session_state import SessionState

    ui = MagicMock()
    audio = MagicMock()
    audio.last_out_logged = ""
    dispatcher = MagicMock()
    dispatcher.vision_busy = True
    dispatcher.vision_close_pending = False
    dispatcher.pending_vision = None

    pipe = ResponsePipeline(
        state=SessionState(),
        audio=audio,
        dispatcher=dispatcher,
        ui=ui,
        live_network_errors=(OSError,),
        request_reconnect_cb=lambda **_: None,
    )
    pipe._finalize_turn([], ["Ecco lo schermo."])
    assert dispatcher.vision_busy is False


def test_session_state_keeps_summary_log_under_single_turn_context():
    st = __import__("core.session_state", fromlist=["SessionState"]).SessionState(
        single_turn_context=True
    )
    st.record_user_message("Domanda 1")
    st.record_assistant_message("Risposta 1")
    st.record_user_message("Domanda 2")
    st.record_assistant_message("Risposta 2")
    assert len(st.get_session_log_snapshot()) == 2
    assert len(st.get_summary_log_snapshot()) == 4


def test_contact_manager_saves_all_fields_and_blocks_traversal(tmp_path: Path):
    from core.contact_manager import ContactManager

    cm = ContactManager(vault_path=str(tmp_path))
    cm.save_contact_data(
        name="Marco Rossi",
        role="Collega",
        details={
            "COMPLEANNO": "15/04/1995",
            "SOCIAL": "@marco_rossi",
            "NOTE": "Preferisce caffè amaro",
        },
    )
    fp = cm.get_contact_filepath("Marco Rossi")
    assert fp is not None and fp.exists()
    content = fp.read_text(encoding="utf-8")
    assert "15/04/1995" in content
    assert "@marco_rossi" in content
    assert "Preferisce caffè amaro" in content
    assert "data_creazione:" in content

    # Path traversal sanitizzato e contenuto dentro vault_dir
    p_evil = cm.create_or_get_contact("../../evil_escape")
    assert p_evil.resolve().is_relative_to(cm.vault_dir.resolve())


def test_dashboard_music_auth_ssrf_auto_login_and_rate_limit():
    from dashboard.server import DashboardServer

    srv = DashboardServer()
    client = TestClient(srv.app)

    # 1. Endpoint musicali richiedono auth
    assert client.get("/api/music/current").status_code == 401
    assert client.post("/api/music/control", json={"action": "pause"}).status_code == 401
    assert client.post("/api/music/play", json={"query": "test"}).status_code == 401
    assert client.get("/api/music/proxy?url=file:///C:/Windows/win.ini").status_code == 401

    # 2. Login + SSRF/file:// bloccati anche con token valido
    pin = srv.get_dashboard_pin()
    login_res = client.post("/login", json={"pin": pin})
    assert login_res.status_code == 200
    tok = login_res.json()["token"]
    headers = {"Authorization": f"Bearer {tok}"}

    assert client.get("/api/music/proxy?url=file:///C:/Windows/win.ini", headers=headers).status_code == 403
    assert client.get("/api/music/proxy?url=http://127.0.0.1:8000/health", headers=headers).status_code == 403

    # 3. /auto-login accetta il PIN persistente del QR
    auto_res = client.get(f"/auto-login?key={pin}")
    assert auto_res.status_code == 200
    assert "octavia_token" in auto_res.text

    # 4. login.html accetta cifre 0 e 1
    login_html = (Path(__file__).resolve().parent.parent / "dashboard" / "static" / "login.html").read_text(encoding="utf-8")
    assert "[^A-Z2-9]" not in login_html
    assert "[^A-Z0-9]" in login_html

    # 5. Rate limiting su tentativi falliti
    for _ in range(10):
        r = client.post("/login", json={"pin": "WRONG9"})
        assert r.status_code in (401, 429)
    assert client.post("/login", json={"pin": "WRONG9"}).status_code == 429


def test_timer_widget_handles_durations_over_60_minutes():
    from PyQt6.QtWidgets import QApplication
    from ui_components.timer_widget import OctaviaTimerWidget

    _app = QApplication.instance() or QApplication([])
    w = OctaviaTimerWidget()
    w.start_countdown(minutes=90)
    assert w.time_label.text() == "01:30:00"
    w.stop_timer()
    w.close()


def test_actions_security_and_bug_fixes(tmp_path: Path):
    from actions.browser_control import _normalize_url
    from actions.desktop import _build_sandbox, desktop_control
    from actions.file_controller import rename_file
    from actions.file_processor import _process_archive
    from actions.flight_finder import _build_google_flights_url
    from actions.folder_memory import handle as vault_handle
    from actions.open_app import _launch_windows

    # Desktop sandbox non espone ctypes né getattr e rifiuta azioni sconosciute
    sb = _build_sandbox()
    assert "ctypes" not in sb
    assert "getattr" not in sb["__builtins__"]
    assert "Unknown desktop action" in desktop_control({"action": "azione_inesistente_xyz"})

    # Browser blocca file://
    with pytest.raises(ValueError):
        _normalize_url("file:///C:/Windows/win.ini")

    # Flight finder non ha più tfs hardcoded IST->LHR
    url = _build_google_flights_url("ROM", "NYC", "2026-06-01")
    assert "tfs=CBwQA" not in url

    # Folder memory blocca path traversal
    assert "sicurezza" in vault_handle("save_to_vault", {"folder_path": "../../evil", "file_name": "x", "content": "hi"}).lower()
    assert "sicurezza" in vault_handle("read_vault_folder", {"folder_path": "../../evil"}).lower()

    # File controller blocca path traversal in rename_file
    f = tmp_path / "a.txt"
    f.write_text("ok", encoding="utf-8")
    with patch("actions.file_controller._is_safe_path", return_value=True):
        res_ren = rename_file(str(f), new_name="../escape.txt")
        assert "blocked" in res_ren.lower() or "invalid" in res_ren.lower()

    # File processor blocca Zip Slip
    evil_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil_zip, "w") as z:
        z.writestr("../../outside.txt", "pwned")
    res_ext = _process_archive(evil_zip, "extract", {"destination": str(tmp_path / "out")})
    assert "unsafe path" in res_ext.lower()

    # open_app blocca metacaratteri shell
    assert _launch_windows("ms-settings: & calc.exe") is False


def test_medium_priority_fixes_pwa_icon_plugin_error_xml_and_code_helper(tmp_path: Path):
    from actions.code_helper import _has_error
    from actions.file_processor import file_processor
    from core.gemini import _live_model
    from core.response_pipeline import is_tool_error_result
    from dashboard.server import DashboardServer

    # 1. /icon.png restituisce 200 PNG valido (PWA Service Worker non fallisce)
    srv = DashboardServer()
    client = TestClient(srv.app)
    icon_res = client.get("/icon.png")
    assert icon_res.status_code == 200
    assert icon_res.headers["content-type"].startswith("image/png")
    assert icon_res.content.startswith(b"\x89PNG")

    # 2. Plugin error riconosciuto correttamente da is_tool_error_result
    assert is_tool_error_result("Sir, the 'prism_study' plugin failed: db locked") is True

    # 3. _live_model() restituisce un modello valido (non fallisce cercando main.LIVE_MODEL)
    assert isinstance(_live_model(), str) and "gemini" in _live_model()

    # 4. XML in file_processor non viene piu instradato a json.loads ("Invalid JSON")
    xml_f = tmp_path / "sample.xml"
    xml_f.write_text("<root><item>ciao mondo</item></root>", encoding="utf-8")
    xml_out = file_processor({"file_path": str(xml_f), "action": "word_count"})
    assert "Invalid JSON" not in xml_out
    assert "Word count:" in xml_out

    # 5. _has_error non da falso positivo su "0 errors"
    assert _has_error("Output:\nCompleted with 0 errors and 0 warnings") is False
    assert _has_error("Stderr:\nTraceback (most recent call last):\nValueError: boom") is True
    assert _has_error("Output:\nok\nExit code: 1") is True


def test_low_priority_fixes_regression(monkeypatch):
    """Verifica i fix di Priorita BASSA su PromptBuilder, SessionState, HTML escaping e schemi tool."""
    import core.prompt_builder as pb_mod
    from core.prompt_builder import PromptBuilder
    from core.session_state import SessionState
    from actions.study_mode import handle as study_handle
    from actions.weather_report import TOOL as WEATHER_TOOL
    from actions.web_search import TOOL as SEARCH_TOOL
    from actions.video_player import TOOL as VIDEO_TOOL

    # 1. PromptBuilder.build_tuning_config non crasha su chiavi mancanti o media_resolution sconosciuta
    pb = PromptBuilder()
    monkeypatch.setattr(pb_mod, "get_turn_tuning", lambda: {})
    monkeypatch.setattr(pb_mod, "get_media_resolution", lambda: "INVALID_RES")
    cfg = pb.build_tuning_config()
    assert isinstance(cfg, dict)
    assert "media_resolution" not in cfg
    assert "realtime_input_config" in cfg

    # 2. SessionState.update_resume_handle ritorna False se single_turn_context=True
    st = SessionState(single_turn_context=True)
    assert st.update_resume_handle("handle_abc") is False
    assert st.resume_handle is None

    # 3. study_mode esegue HTML escaping su title e focus
    captured: dict[str, str] = {}

    class _DummyUI:
        def show_content(self, title: str, html_body: str) -> None:
            captured["title"] = title
            captured["html"] = html_body

    study_handle(
        {"topic_or_file": "<script>alert(1)</script>", "focus": "<img src=x onerror=1>"},
        player=_DummyUI(),
    )
    assert "<script>" not in captured["html"]
    assert "<img " not in captured["html"]
    assert "&lt;script&gt;" in captured["html"]
    assert "&lt;img " in captured["html"]

    # 4. Schemi tool: weather_report espone 'time', web_search non richiede 'query', video_player ha spaziatura corretta
    assert "time" in WEATHER_TOOL["parameters"]["properties"]
    assert SEARCH_TOOL["parameters"]["required"] == []
    assert "specificallyIf" not in VIDEO_TOOL["description"]
    assert "featurePlays" not in VIDEO_TOOL["description"]


def test_retheme_aliases_and_single_pass():
    """Verifica che apply_ui_accent aggiorni gli alias e retheme_all_widgets non soffra di collisioni hex."""
    from PyQt6.QtWidgets import QApplication, QLabel
    from ui_components.theme import C, DEFAULT_UI_COLOR, apply_ui_accent, current_palette, retheme_all_widgets

    app = QApplication.instance() or QApplication([])
    try:
        old = current_palette()
        assert apply_ui_accent("#ff5500") is True
        new = current_palette()
        assert C.PRIMARY == C.PRI
        assert C.CARD == C.PANEL
        assert C.HOVER == C.PANEL2
        assert C.BACKGROUND == C.BG
        assert C.TEXT_MUTED == C.TEXT_DIM
        assert "PRIMARY" in new and "CARD" in new

        # Test single-pass swap senza collisione sequenziale (#111111 <-> #222222)
        lbl = QLabel("test")
        lbl.setStyleSheet("color: #111111; background: #222222;")
        retheme_all_widgets({"A": "#111111", "B": "#222222"}, {"A": "#222222", "B": "#111111"})
        assert lbl.styleSheet() == "color: #222222; background: #111111;"
        lbl.deleteLater()
    finally:
        apply_ui_accent(DEFAULT_UI_COLOR)


def test_perf_and_hardening_high_priority():
    """Verifica ottimizzazioni Priorita ALTA: taglio token, budget indice memoria, lazy metrics, hash/TTL/rate-limit device_token."""
    from fastapi.testclient import TestClient
    from core.prompt_builder import describe_tools
    from memory.memory_manager import format_memory_for_prompt, PROMPT_INDEX_CHARS
    from ui_components.widgets import _SysMetrics
    from ui_components.quantum_core import project_3d
    from dashboard.server import DashboardServer

    # 1. describe_tools taglia descrizioni lunghe a una riga compatta (risparmio token)
    long_desc = "Questa e una descrizione molto lunga. " + ("dettaglio extra " * 30)
    out_desc = describe_tools([{"name": "demo_tool", "description": long_desc}])
    assert len(out_desc) < 130
    assert out_desc.startswith("- demo_tool: Questa e una descrizione molto lunga.")

    # 2. format_memory_for_prompt rispetta PROMPT_INDEX_CHARS sull'overflow
    big_mem = {
        "identity": {"name": {"value": "Romano", "updated": "2026-01-01"}},
        "notes": {f"nota_estesa_molto_lunga_{i:04d}": {"value": f"valore {i}", "updated": "2025-01-01"} for i in range(400)},
    }
    prompt_mem = format_memory_for_prompt(big_mem)
    assert "altre " in prompt_mem
    idx_part = prompt_mem.split("[INDICE CHIAVI", 1)[1]
    assert len(idx_part) <= PROMPT_INDEX_CHARS + 500

    # 3. _SysMetrics non avvia il thread a __init__ (lazy startup)
    m = _SysMetrics()
    assert m._started is False and m._running is False

    # 4. project_3d produce coordinate finite e coerenti
    px, py, sc, z2 = project_3d(10.0, 20.0, 30.0, 0.2, 0.3, 0.1, 100.0, 100.0)
    assert sc > 0 and isinstance(px, float) and isinstance(py, float) and isinstance(z2, float)

    # 5. DashboardServer: device_token salvato come SHA-256 (mai in chiaro), TTL rispettato e rate-limit su /api/device-login
    srv = DashboardServer()
    raw_dev_tok = "secret_device_token_xyz_12345"
    srv._register_device_session(raw_dev_tok, "PIN999")
    assert raw_dev_tok not in srv._device_sessions
    assert srv._lookup_device_session(raw_dev_tok) is not None

    client = TestClient(srv.app)
    ok_res = client.post("/api/device-login", json={"device_token": raw_dev_tok})
    assert ok_res.status_code == 200 and ok_res.json()["ok"] is True

    # Verifica rate-limit dopo 10 tentativi falliti su /api/device-login
    for _ in range(10):
        r = client.post("/api/device-login", json={"device_token": "invalid_tok"})
        assert r.status_code == 401
    blocked = client.post("/api/device-login", json={"device_token": "invalid_tok"})
    assert blocked.status_code == 429


def test_perf_and_modularity_medium_priority(tmp_path):
    """Verifica ottimizzazioni Priorita MEDIA: cache FFT, RAG precalcolato/compatto, metadati dichiarativi ActionRecord."""
    import numpy as np
    from core.audio_io import pcm_visemes, _viseme_fft_tables
    from core.echo import band_energies, _band_masks, _hanning_f32
    from core.action_loader import discover_actions
    from memory.semantic_index import SemanticIndex

    # 1. Cache FFT in audio_io ed echo
    t1 = _viseme_fft_tables(1024, 24000)
    t2 = _viseme_fft_tables(1024, 24000)
    assert t1 is t2
    sig = (np.sin(np.linspace(0, 50, 2048)) * 0.5).astype(np.float32)
    vis = pcm_visemes(sig, sr=24000)
    assert len(vis) > 0
    assert _hanning_f32(512) is _hanning_f32(512)
    assert _band_masks(512, 16000) is _band_masks(512, 16000)
    be = band_energies(sig[:512], 16000)
    assert be.shape[0] > 0

    # 2. SemanticIndex precalcola TF/3-gram, usa cache JSON compatta e rispetta il cooldown su auto_sync
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "note.md").write_text("# Test\nOttimizzazione RAG locale con precalcolo BM25.", encoding="utf-8")
    (vault / "chess_history.json").write_text('{"moves": ["e4", "e5"]}', encoding="utf-8")
    lt = tmp_path / "long_term.json"
    lt.write_text("{}", encoding="utf-8")
    idx = SemanticIndex(vault_dir=vault, long_term_path=lt, cache_dir=tmp_path / "cache", embedding_backend="none")
    idx.sync()
    assert len(idx._tf_by_id) > 0
    assert len(idx._ngrams_by_id) > 0
    # chess_history.json escluso dal RAG generico
    assert all("chess_history.json" not in c.file_path for c in idx._all_chunks)
    # index_cache.json compatto (niente newline di indentazione)
    raw_cache = (tmp_path / "cache" / "index_cache.json").read_text(encoding="utf-8")
    assert "\n" not in raw_cache.strip()

    # 3. ActionRecord espone metadati dichiarativi (inject_current_file, show_hud_panel)
    reg = discover_actions(actions_dir=Path(__file__).resolve().parent.parent / "actions", reserved_names=set())
    fp_rec = reg.get_record("file_processor")
    wa_rec = reg.get_record("whatsapp_link_archiver")
    ws_rec = reg.get_record("web_search")
    assert fp_rec and fp_rec.inject_current_file == "file_path"
    assert wa_rec and wa_rec.inject_current_file == "file_path" and "list" in wa_rec.inject_current_file_skip_actions
    assert ws_rec and ws_rec.show_hud_panel is True


def test_secrets_preferences_split_and_ui_architecture(tmp_path, monkeypatch):
    """Verifica Priorita BASSA: separazione secrets.json/preferences.json (zero .bak segreti), QSS globale e controller MainWindow."""
    import json
    from PyQt6.QtWidgets import QApplication
    import memory.config_manager as cfg_mod
    from ui_components.theme import build_app_stylesheet, apply_app_theme
    from ui_components.main_window import MainWindow
    from ui_components.main_window.camera_controller import CameraControllerMixin
    from ui_components.main_window.video_controller import VideoControllerMixin
    from ui_components.main_window.overlay_manager import OverlayManagerMixin
    from ui_components.main_window.vault_controller import VaultCommandControllerMixin

    # 1. Separazione secrets.json vs preferences.json isolata in tmp_path
    monkeypatch.setattr(cfg_mod, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(cfg_mod, "CONFIG_FILE", tmp_path / "api_keys.json")
    monkeypatch.setattr(cfg_mod, "_cached_config", None)
    monkeypatch.setattr(cfg_mod, "_cached_config_sig", None)

    cfg_mod.save_api_keys("AIzaSyFakeKeyForTest1234567890")
    cfg_mod.save_dashboard_pin("987654")
    cfg_mod.save_music_widget_pos(120, 240)
    cfg_mod.save_music_widget_pos(150, 260)  # seconda scrittura -> genera preferences.bak

    sec_file = tmp_path / "secrets.json"
    pref_file = tmp_path / "preferences.json"
    assert sec_file.exists()
    assert pref_file.exists()
    # I segreti NON devono mai produrre file .bak
    assert not (tmp_path / "secrets.bak").exists()
    assert (tmp_path / "preferences.bak").exists()

    sec_data = json.loads(sec_file.read_text(encoding="utf-8"))
    pref_data = json.loads(pref_file.read_text(encoding="utf-8"))
    assert sec_data["gemini_api_key"] == "AIzaSyFakeKeyForTest1234567890"
    assert sec_data["dashboard_pin"] == "987654"
    assert "music_widget_pos" not in sec_data
    assert "gemini_api_key" not in pref_data
    assert "dashboard_pin" not in pref_data
    assert pref_data["music_widget_pos"] == [150, 260]

    # Vista unificata load_api_keys() contiene tutto correttamente
    merged = cfg_mod.load_api_keys()
    assert merged["gemini_api_key"] == "AIzaSyFakeKeyForTest1234567890"
    assert merged["music_widget_pos"] == [150, 260]

    # 2. Generatore QSS unificato su QApplication
    app = QApplication.instance() or QApplication([])
    qss = build_app_stylesheet()
    assert "QToolTip" in qss and "QScrollBar" in qss and "QMenu" in qss
    assert apply_app_theme(app) is True

    # 3. MainWindow compone tutti e 4 i controller dedicati
    for mixin_cls in (
        CameraControllerMixin,
        VideoControllerMixin,
        OverlayManagerMixin,
        VaultCommandControllerMixin,
    ):
        assert issubclass(MainWindow, mixin_cls)







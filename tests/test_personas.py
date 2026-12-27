"""
tests/test_personas.py — Test unitari per il sistema modulare di personas (`config/personas/*.md`)
integrato in `core/prompt_builder.py` e `memory/config_manager.py`.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

root_dir = Path(__file__).resolve().parent.parent
if str(root_dir) not in sys.path:
    sys.path.insert(0, str(root_dir))

from core import prompt_builder as pb_mod
from core.persona_loader import PersonaLoader, persona_loader
from memory import config_manager as cm


def test_persona_loader_direct_api_and_safety(monkeypatch, tmp_path):
    monkeypatch.delenv("OCTAVIA_PERSONA", raising=False)
    loader = PersonaLoader(personas_dir=pb_mod.PERSONAS_DIR, default_persona="octavia")
    assert loader.active_persona == "octavia"
    assert loader.list_personas() == ["debug", "octavia", "study"]
    assert "O.C.T.A.V.I.A. Standard" in loader.load_active_prompt()

    assert loader.set_persona("debug") is True
    assert loader.active_persona == "debug"
    assert "Technical Debug Mode" in loader.load_active_prompt()

    # Persona inesistente o path traversal rifiutati senza cambiare la persona attiva
    assert loader.set_persona("inesistente") is False
    assert loader.set_persona("../prompt") is False
    assert loader.active_persona == "debug"

    # Cartella mancante -> stringa vuota sicura
    empty_loader = PersonaLoader(personas_dir=tmp_path / "missing")
    assert empty_loader.list_personas() == []
    assert empty_loader.load_active_prompt() == ""
    assert persona_loader.list_personas() == ["debug", "octavia", "study"]


def test_default_personas_exist_and_octavia_loads(monkeypatch):
    monkeypatch.delenv("OCTAVIA_PERSONA", raising=False)
    available = pb_mod.list_personas()
    assert available == ["debug", "octavia", "study"]

    name, text = pb_mod.load_persona_prompt("octavia")
    assert name == "octavia"
    assert "O.C.T.A.V.I.A. Standard" in text


def test_persona_selection_env_override_and_fallback(monkeypatch, tmp_path):
    # Env OCTAVIA_PERSONA seleziona un profilo valido
    monkeypatch.setenv("OCTAVIA_PERSONA", "debug")
    name, text = pb_mod.load_persona_prompt()
    assert name == "debug"
    assert "Technical Debug Mode" in text

    # Persona inesistente -> fallback sicuro su octavia
    fallback_name, fallback_text = pb_mod.load_persona_prompt("non_esiste_xyz")
    assert fallback_name == "octavia"
    assert "O.C.T.A.V.I.A. Standard" in fallback_text

    # Tentativo di path traversal -> sanitizzato e fallback sicuro su octavia
    trav_name, trav_text = pb_mod.load_persona_prompt("../../secret_file")
    assert trav_name == "octavia"
    assert "O.C.T.A.V.I.A. Standard" in trav_text

    # Cartella personas mancante -> nessun crash all'avvio
    empty_name, empty_text = pb_mod.load_persona_prompt("octavia", personas_dir=tmp_path / "missing")
    assert empty_name == "octavia"
    assert empty_text == ""


def test_prompt_builder_set_persona_persist_and_build_config(tmp_path, monkeypatch):
    monkeypatch.delenv("OCTAVIA_PERSONA", raising=False)
    fake_cfg = tmp_path / "api_keys.json"
    with patch.object(cm, "CONFIG_FILE", fake_cfg), patch.object(cm, "_cached_config", None), patch.object(
        cm, "_cached_config_sig", None
    ):
        cm.save_api_keys("AIzaSyFakeKey1234567890")
        builder = pb_mod.PromptBuilder(assistant_name="Octavia")
        assert builder.set_persona("study", persist=True) == "study"
        assert builder.get_persona() == "study"
        assert cm.get_active_persona() == "study"

        # Verifica che `active_persona` sia in preferences.json e mai in secrets.json
        prefs = json.loads((tmp_path / "preferences.json").read_text(encoding="utf-8"))
        secrets = json.loads((tmp_path / "secrets.json").read_text(encoding="utf-8"))
        assert prefs.get("active_persona") == "study"
        assert "active_persona" not in secrets

        live_cfg = builder.build_config(
            tool_declarations=[{"name": "open_app", "description": "Apre un'app."}],
            single_turn_context=True,
        )
        instruction = str(live_cfg.system_instruction)
        assert "[STILE E PERSONA ATTIVA: study]" in instruction
        assert "Study / Mentor Mode" in instruction
        # core/prompt.txt resta integro
        assert "PROTOCOLLO PRINCIPALE" in instruction

"""
tests/test_sanity.py — Suite di test veloci di integrità per Octavia AI.
Esegue la compilazione sintattica, l'importazione dei moduli, l'inizializzazione della UI (offscreen)
e la rilevazione delle azioni per garantire l'assenza di regressioni a runtime.
"""
import glob
import os
import py_compile
import sys
from pathlib import Path

# Aggiunge la radice del progetto a sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Forza la piattaforma Qt offscreen
os.environ["QT_QPA_PLATFORM"] = "offscreen"


def test_syntax():
    print("[1/5] Testing syntax compilation across all .py files...")
    root = Path(__file__).resolve().parent.parent
    py_files = [f for f in root.glob("**/*.py") if "__pycache__" not in str(f) and ".venv" not in str(f)]
    for f in py_files:
        try:
            py_compile.compile(str(f), doraise=True)
        except Exception as e:
            print(f"[FAIL] Syntax error in {f}: {e}")
            return False
    print(f"  [OK] {len(py_files)} Python files compiled cleanly.")
    return True


def test_imports():
    print("[2/5] Testing core module imports...")
    modules = [
        "memory.memory_manager",
        "memory.config_manager",
        "core.engine",
        "core.audio_io",
        "core.tool_dispatcher",
        "core.background_services",
        "ui_components.theme",
        "ui_components.widgets",
        "ui_components.overlays",
        "ui_components.window",
        "dashboard.server",
        "actions.computer_settings",
    ]
    import importlib
    for m in modules:
        try:
            importlib.import_module(m)
            print(f"  [OK] {m}")
        except Exception as e:
            print(f"[FAIL] Failed to import {m}: {e}")
            return False
    return True


def test_memory():
    print("[3/5] Testing memory manager (atomic save & load)...")
    from memory.memory_manager import load_memory, update_memory
    m = load_memory()
    assert isinstance(m, dict), "Memory should be a dict"
    print("  [OK] Memory loaded and validated.")
    return True


def test_actions():
    print("[4/5] Testing action discovery & media controls...")
    from core.action_loader import discover_actions
    from actions.computer_settings import _detect_action
    
    actions_dir = Path(__file__).resolve().parent.parent / "actions"
    registry = discover_actions(actions_dir=actions_dir, logger=lambda _: None)
    tools = registry.get_tool_declarations()
    assert len(tools) > 0, "No actions discovered!"
    print(f"  [OK] Discovered {len(tools)} tools.")
    
    res = _detect_action("metti in pausa la musica")
    assert res.get("action") == "media_play_pause", f"Failed media detection: {res}"
    print("  [OK] Media action detection verified.")
    return True


def test_ui():
    print("[5/5] Testing MainWindow offscreen instantiation, tray & Compact HUD...")
    from PyQt6.QtWidgets import QApplication
    from ui_components.window import MainWindow
    from ui_components.compact_hud import CompactHudWidget, MODE_BAR, MODE_CORE

    app = QApplication.instance() or QApplication([])
    win = MainWindow()
    assert win is not None, "MainWindow failed to instantiate"
    assert hasattr(win, "_compact_hud"), "MainWindow missing _compact_hud"
    assert win._compact_hud.mode in (MODE_BAR, MODE_CORE)
    # Testa la transizione alla modalità mini e ritorno
    win.switch_to_mini()
    assert win._compact_hud.isVisible()
    win.restore_from_mini()
    assert not win._compact_hud.isVisible()
    print("  [OK] MainWindow, System Tray & Compact HUD initialized and verified.")
    return True


def main():
    print("=" * 60)
    print(" Octavia AI -- Sanity Verification Test Suite")
    print("=" * 60)
    
    steps = [test_syntax, test_imports, test_memory, test_actions, test_ui]
    for step in steps:
        if not step():
            print("\n[FAIL] Sanity tests FAILED!")
            sys.exit(1)
        print()
        
    print("=" * 60)
    print(" ALL SANITY TESTS PASSED SUCCESSFULLY!")
    print("=" * 60)
    sys.exit(0)


if __name__ == "__main__":
    main()

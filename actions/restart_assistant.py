"""
Restart Assistant - Riavvia Octavia in modo pulito solo dopo aver completato il parlato.
"""
from __future__ import annotations

import os
import sys
import threading
import time


def handle(**kwargs) -> str:
    """
    Handler eseguito quando Octavia riceve il comando di riavvio.
    Attende che la frase di risposta sia stata riprodotta prima di riavviare il processo.
    """
    player = kwargs.get("player") or kwargs.get("ui") or kwargs.get("app_ui")
    try:
        from core import confirm as _confirm

        def _do_restart() -> str:
            if player and hasattr(player, "write_log"):
                player.write_log("SYS: Riavvio programmato tra 3 secondi...")

            def _delayed_restart():
                time.sleep(3.0)
                try:
                    from core.system_awareness import get_default_tracker
                    get_default_tracker().record_shutdown(refresh_snapshot=True)
                except Exception:
                    pass
                import subprocess
                subprocess.Popen([sys.executable] + sys.argv)
                os._exit(0)

            threading.Thread(target=_delayed_restart, daemon=True, name="restart-thread").start()
            return "Riavvio dei sistemi in corso. Un istante e sarò di nuovo online."

        return _confirm.request(
            key="restart_octavia",
            title="Riavvio completo di O.C.T.A.V.I.A.",
            detail="Conferma per riavviare il processo dell'assistente.",
            run=_do_restart,
        )
    except Exception as e:
        return f"Impossibile completare il riavvio del sistema: {e}"


TOOL = {
    "name": "restart_octavia",
    "description": "Riavvia completamente l'applicazione Octavia solo dopo aver pronunciato la risposta vocale.",
    "parameters": {
        "type": "OBJECT",
        "properties": {},
        "required": [],
    },
    "handler": handle,
}

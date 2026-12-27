"""
Action Pomodoro per Octavia AI (Mark LV).
Consente di avviare, arrestare e gestire le sessioni di studio Pomodoro tramite comandi vocali.
"""
from __future__ import annotations


def pomodoro_action(parameters: dict, player=None, **kwargs) -> str:
    """Handler principale per il controllo vocale del Pomodoro."""
    action = str(parameters.get("action") or parameters.get("azione") or "start").strip().lower()
    mode = str(parameters.get("mode") or parameters.get("modalita") or "light").strip().lower()
    if mode not in ("light", "intense"):
        mode = "light"

    ui = player or kwargs.get("ui")
    if not ui:
        return "Interfaccia utente non disponibile per il Pomodoro."

    # Risoluzione finestra principale
    win = getattr(ui, "_win", ui)

    if action in ("start", "avvia", "inizia"):
        if hasattr(win, "show_pomodoro"):
            win.show_pomodoro(mode)
        elif hasattr(win, "pomodoro_engine"):
            win.pomodoro_engine.start(mode)
        dur = 25 if mode == "light" else 45
        pausa = 5 if mode == "light" else 10
        return f"Sessione Z.O.N.E. avviata in modalità {mode.upper()} ({dur} minuti di focus, {pausa} minuti di pausa)."

    elif action in ("stop", "ferma", "arresta", "chiudi"):
        if hasattr(win, "hide_pomodoro"):
            win.hide_pomodoro()
        elif hasattr(win, "pomodoro_engine"):
            win.pomodoro_engine.stop()
        return "Sessione Z.O.N.E. interrotta. Nucleo HUD ripristinato allo stato nominale."

    elif action in ("pause", "pausa"):
        if hasattr(win, "pomodoro_engine"):
            running = win.pomodoro_engine.pause()
            st = "in ripresa" if running else "in pausa"
            return f"Timer Z.O.N.E. impostato {st}."
        return "Motore Pomodoro non accessibile."

    elif action in ("status", "stato"):
        if hasattr(win, "pomodoro_engine"):
            pe = win.pomodoro_engine
            st = pe.state
            m, s = divmod(max(0, pe.time_left), 60)
            return f"Stato Z.O.N.E.: {st} ({pe.mode}), tempo residuo: {m} minuti e {s} secondi, cicli completati: {pe.cycles_completed}/4."
        return "Informazioni di stato non disponibili."

    return f"Azione Z.O.N.E. '{action}' non riconosciuta. Usa 'start', 'stop', 'pause' o 'status'."


TOOL = {
    "name": "pomodoro",
    "description": (
        "Controlla il protocollo Z.O.N.E. (Zero-distraction Optimization Network Engine), il timer ottagonale di studio e focus avanzato nell'HUD di Octavia. "
        "Permette di avviare il timer in modalità leggera 25/5 ('light') o intensa 45/10 ('intense'), "
        "interromperlo ('stop'), metterlo in pausa ('pause') o verificarne il tempo residuo ('status')."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "L'azione da eseguire: 'start' (avvia), 'stop' (arresta), 'pause' (pausa/riprendi), 'status' (tempo rimanente).",
            },
            "mode": {
                "type": "STRING",
                "description": "La modalità di studio: 'light' (25 min focus / 5 min pausa) oppure 'intense' (45 min focus / 10 min pausa).",
            },
        },
        "required": ["action"],
    },
    "handler": pomodoro_action,
}

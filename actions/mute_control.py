"""
Mute Control - Consente a Octavia di mutarsi o riattivarsi tramite comando vocale.
"""

def handle(muted: bool = None, app_ui=None, **kwargs) -> str:
    """Handler eseguito quando Gemini riconosce l'intento di mutare/riattivare."""
    try:
        if muted is None:
            params = kwargs.get("parameters") or {}
            muted = bool(params.get("muted", True))
        else:
            muted = bool(muted)

        if app_ui is None:
            app_ui = kwargs.get("player") or kwargs.get("ui")

        if app_ui:
            # Chiama il metodo di gestione del muto sull'interfaccia principale
            if hasattr(app_ui, "_set_muted"):
                app_ui._set_muted(muted, "Comando vocale ricevuto.")
            elif hasattr(app_ui, "_win") and hasattr(app_ui._win, "_set_muted"):
                app_ui._win._set_muted(muted, "Comando vocale ricevuto.")
            else:
                return "Interfaccia non supporta il controllo del muto."

            state_str = "mutata" if muted else "riattivata"
            return f"Octavia è stata {state_str} con successo."
        return "Interfaccia non disponibile per la modifica dello stato audio."
    except Exception as e:
        return f"Errore durante la modifica dello stato audio: {e}"


TOOL = {
    "name": "set_assistant_mute",
    "description": "Muta o riattiva l'audio e il microfono di Octavia.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "muted": {
                "type": "BOOLEAN",
                "description": "True per mutare l'assistente, False per riattivarlo."
            }
        },
        "required": ["muted"]
    },
    "handler": handle,
}

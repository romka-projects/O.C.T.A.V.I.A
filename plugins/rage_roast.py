"""Plugin R.A.G.E. per Octavia.
Fornisce generazione di roast e insulti comici/taglienti con motore anti-ripetizione avanzato,
rotazione degli stili e sincronizzazione persistente.
"""

import subprocess
import sys
from pathlib import Path

# Percorso principale del progetto R.A.G.E.
RAGE_DIR = Path.home() / "Desktop" / "R.A.G.E.  Rapid Automated Generation of Expletives"

PLUGIN = {
    "name": "rage_roast",
    "description": (
        "Genera un roast sarcastico, comico o tagliente in italiano usando il motore R.A.G.E. "
        "ATTIVARE SEMPRE questo strumento quando l'utente usa i termini 'blastare' o 'blasta' "
        "(es. 'blasta Marco', 'blastami', 'blastalo', 'blastala', 'voglio blastare questo codice'), "
        "oppure quando chiede di fare un roast, insultare con stile, prendere in giro qualcuno, "
        "attivare il plugin RAGE o preparare una battuta dissacrante da inviare su WhatsApp."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "target": {
                "type": "STRING",
                "description": (
                    "Nome o soggetto bersaglio da blastare (es. 'Marco', 'Luca', 'il mio capo', 'me stesso'). "
                    "Se l'utente dice 'blasta Marco', target è 'Marco'. Se dice 'blastami', impostare 'me stesso'. "
                    "Lasciare vuoto se non c'è un bersaglio specifico."
                ),
            },
            "style": {
                "type": "STRING",
                "description": (
                    "Stile del roast desiderato tra: 'Sarcastico', 'Cattivo', 'Assurdo', "
                    "'Elegante', 'Ironico', 'Freddo', 'Tagliente', 'Tecnologico', 'Spietato'. "
                    "Se non specificato o se l'utente dice semplicemente 'blasta', lasciare vuoto per rotazione automatica."
                ),
            },
            "intensity": {
                "type": "STRING",
                "description": "Intensità del roast tra 'Leggero', 'Tagliente', 'Spietato'. Default: 'Tagliente'.",
            },
            "whatsapp": {
                "type": "BOOLEAN",
                "description": "Impostare a True se l'utente chiede di inviare o aprire il roast su WhatsApp.",
            },
            "copy_clipboard": {
                "type": "BOOLEAN",
                "description": "Impostare a True se l'utente chiede di copiare il testo negli appunti.",
            },
        },
        "required": [],
    },
}

# Singleton persistente in memoria per tutta la durata dell'esecuzione di Octavia
_SERVICE = None
_DATA_STORE = None
_HISTORY = None


def _get_service():
    """Inizializza o restituisce il servizio persistente con memoria anti-ripetizione."""
    global _SERVICE, _DATA_STORE, _HISTORY

    if str(RAGE_DIR) not in sys.path and RAGE_DIR.exists():
        # Appende in coda (non in posizione 0) per non oscurare mai i moduli core/actions di Octavia
        sys.path.append(str(RAGE_DIR))

    try:
        from services import RoastService
        from roasts import CURATED_ROASTS, MODULAR_PARTS
        from storage import DataStore
        from domain import RoastHistory

        if _SERVICE is None:
            _DATA_STORE = DataStore()
            loaded_data = _DATA_STORE.load()
            _HISTORY = RoastHistory(loaded_data)

            # Inizializza con i roast già detti in passato
            past_messages = [
                e["message"] for e in _HISTORY.entries if isinstance(e, dict) and "message" in e
            ]
            _SERVICE = RoastService(
                CURATED_ROASTS, MODULAR_PARTS, initial_history=past_messages
            )

        return _SERVICE, _DATA_STORE, _HISTORY
    except Exception:
        return None, None, None


def _copy_to_clipboard(text: str) -> None:
    try:
        subprocess.run(["clip.exe"], input=text.encode("utf-16"), check=False)
    except Exception:
        pass


def run(parameters: dict, player=None, session_memory=None) -> str:
    """Esegue la generazione del roast con garanzia di non ripetizione."""
    target = parameters.get("target", "").strip()
    # Normalizza se il bersaglio è l'utente stesso (es. "blastami")
    if target.lower() in ("me", "me stesso", "me stessa", "io", "te stesso", "utente", "l'utente"):
        target = ""

    raw_style = parameters.get("style", "").strip().capitalize()
    raw_intensity = parameters.get("intensity", "Tagliente").strip().capitalize()
    intensity = raw_intensity if raw_intensity in ("Leggero", "Tagliente", "Spietato") else "Tagliente"
    send_wa = bool(parameters.get("whatsapp", False))
    copy_clip = bool(parameters.get("copy_clipboard", False))

    service, data_store, history = _get_service()

    if service is None:
        # Fallback di emergenza
        return f"{target + ', ' if target else ''}la tua sicurezza è impressionante considerando quanto poco la realtà collabori con te."

    # Se lo stile non è specificato o non valido, RUOTA AUTOMATICAMENTE stile a ogni chiamata!
    if not raw_style or raw_style not in service.categories:
        chosen_style = service.rotate_category_for_intensity(intensity)
    else:
        chosen_style = raw_style

    # Genera con il mazzo a esaurimento (0% probabilità di duplicato)
    roast = service.generate(category=chosen_style, target_name=target)

    # Sincronizza nel database persistente di R.A.G.E.
    if data_store and history:
        try:
            history.add(roast, chosen_style, intensity)
            data_store.save(history.as_dict())
        except Exception:
            pass

    # Azioni extra opzionali
    extra_note = ""
    if copy_clip:
        _copy_to_clipboard(roast)
        extra_note += " (Copiato negli appunti)."

    if send_wa:
        try:
            import importlib.util as _ilu
            rage_actions_path = RAGE_DIR / "actions.py"
            if rage_actions_path.exists():
                spec = _ilu.spec_from_file_location("_rage_actions_isolated", str(rage_actions_path))
                if spec and spec.loader:
                    mod = _ilu.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    wa_cls = getattr(mod, "WhatsAppAction", None)
                    if wa_cls is not None:
                        wa_status = wa_cls.open(roast)
                        extra_note += f" ({wa_status})."
        except Exception:
            pass

    # Log nell'HUD di Octavia
    if player:
        try:
            player.write_log(f"OCTAVIA [R.A.G.E. {chosen_style}]: {roast}")
        except Exception:
            pass

    return f"{roast}{extra_note}"

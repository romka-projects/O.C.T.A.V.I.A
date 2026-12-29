"""
actions/protocollo_cenerentola.py — Invio automatico degli auguri di mezzanotte su WhatsApp.

Legge `config/cenerentola.json` con struttura:
{
  "enabled": true,
  "target_date": "12-31",
  "target_time": "23:59:58",
  "messages": {
    "NomeContattoWhatsApp": "Testo del messaggio"
  }
}

I contatti con nome o messaggio vuoto ("") vengono saltati automaticamente.
Può essere invocato manualmente (anche in dry_run), tramite comando vocale/tool
oppure attivato automaticamente dal watcher in background all'orario configurato.
"""
from __future__ import annotations

import json
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


if str(_base_dir()) not in sys.path:
    sys.path.insert(0, str(_base_dir()))

from actions.send_message import send_message


CONFIG_PATH = _base_dir() / "config" / "cenerentola.json"
_EXEC_LOCK = threading.Lock()


def _parse_target_datetime(
    data: dict[str, Any],
    now: datetime,
) -> datetime | None:
    """Costruisce il datetime target per l'anno corrente da `target_date` (MM-DD) e `target_time` (HH:MM[:SS])."""
    date_raw = str(data.get("target_date", "") or "").strip()
    time_raw = str(data.get("target_time", "") or "").strip()
    if not date_raw or not time_raw:
        return None

    for time_fmt in ("%H:%M:%S", "%H:%M"):
        try:
            parsed = datetime.strptime(f"{now.year}-{date_raw} {time_raw}", f"%Y-%m-%d {time_fmt}")
            return parsed
        except ValueError:
            continue
    return None


def check_cenerentola_due(
    now: datetime | None = None,
    *,
    config_path: Path | str | None = None,
    window_seconds: int = 300,
) -> tuple[bool, float]:
    """
    Verifica se il Protocollo Cenerentola è pronto per partire.

    Restituisce `(is_due, seconds_until_target)`:
      - `(True, 0.0)` se abilitato e `now` è entro `[target_dt, target_dt + window_seconds]`.
      - `(False, delta)` se manca tempo al target (utile per calibrare lo sleep del watcher).
      - `(False, 30.0)` se disabilitato, mancante o già oltre la finestra.
    """
    cfg_path = Path(config_path) if config_path is not None else CONFIG_PATH
    if not cfg_path.exists():
        return False, 30.0

    try:
        with open(cfg_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return False, 30.0

    if not isinstance(data, dict) or not data.get("enabled", False):
        return False, 30.0

    current = now or datetime.now()
    target_dt = _parse_target_datetime(data, current)
    if target_dt is None:
        return False, 30.0

    delta = (target_dt - current).total_seconds()
    if -window_seconds <= delta <= 0:
        return True, 0.0
    if delta > 0:
        return False, delta
    return False, 30.0


def run_protocollo_cenerentola(
    dry_run: bool = False,
    *,
    player: Any = None,
    config_path: Path | str | None = None,
    delay_seconds: float = 3.0,
) -> str:
    """Esegue il Protocollo Cenerentola inviando i messaggi WhatsApp configurati."""
    cfg_path = Path(config_path) if config_path is not None else CONFIG_PATH

    with _EXEC_LOCK:
        if not cfg_path.exists():
            return "File config/cenerentola.json non trovato."

        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            return f"Errore lettura config/cenerentola.json: {e}"

        if not isinstance(data, dict):
            return "Formato config/cenerentola.json non valido."

        if not data.get("enabled", False) and not dry_run:
            return "Protocollo Cenerentola già eseguito o disabilitato."

        messages = data.get("messages", {})
        if not isinstance(messages, dict) or not messages:
            return "Nessun messaggio configurato nel Protocollo Cenerentola."

        results: list[str] = []
        valid_items: list[tuple[str, str]] = []

        for raw_name, raw_text in messages.items():
            whatsapp_name = str(raw_name or "").strip()
            text = str(raw_text or "").strip()

            if not whatsapp_name or not text:
                results.append(f"Saltato '{whatsapp_name}' (nome o messaggio vuoto).")
                continue

            if dry_run:
                results.append(f"[DRY RUN] A '{whatsapp_name}': {text}")
                continue

            valid_items.append((whatsapp_name, text))

        if not dry_run:
            for idx, (whatsapp_name, text) in enumerate(valid_items):
                try:
                    # Octavia cerca direttamente il nome su WhatsApp e invia il messaggio
                    res = send_message(
                        parameters={
                            "receiver": whatsapp_name,
                            "message_text": text,
                            "platform": "whatsapp",
                        },
                        player=player,
                    )
                    lowered = str(res or "").lower()
                    ok = "sent" in lowered and "not sent" not in lowered
                    if ok:
                        results.append(f"Inviato a {whatsapp_name}")
                    else:
                        results.append(f"Non inviato a {whatsapp_name}: {res}")
                except Exception as e:
                    results.append(f"Errore con {whatsapp_name}: {e}")

                # Pausa tra un contatto e l'altro per dare tempo alla UI di cambiare chat
                if delay_seconds > 0 and idx < len(valid_items) - 1:
                    time.sleep(delay_seconds)

            data["enabled"] = False
            data["last_run"] = datetime.now().isoformat()
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)

        return "\n".join(results)


def protocollo_cenerentola(
    parameters: dict | None = None,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    """Handler del tool Octavia per aprire l'HUD, simulare o eseguire il Protocollo Cenerentola."""
    params = parameters or {}
    if bool(params.get("open_ui", False)):
        if player and hasattr(player, "show_cenerentola_widget"):
            player.show_cenerentola_widget()
            return "Pannello HUD del Protocollo Cenerentola aperto."
        return "Interfaccia HUD non disponibile in questa sessione."

    dry_run = bool(params.get("dry_run", False))
    result = run_protocollo_cenerentola(dry_run=dry_run, player=player)
    if player and hasattr(player, "write_log"):
        try:
            tag = "Cenerentola DRY-RUN" if dry_run else "Cenerentola"
            player.write_log(f"[{tag}] {result.splitlines()[0] if result else 'Completato.'}")
        except Exception:
            pass
    return result


# ── Dichiarazione Tool (rilevato automaticamente da core/action_loader.py) ──────────────
TOOL = {
    "name": "protocollo_cenerentola",
    "description": (
        "Gestisce il Protocollo Cenerentola (config/cenerentola.json): apre il pannello HUD "
        "dedicato (open_ui=true), simula i messaggi di auguri (dry_run=true) oppure invia "
        "i messaggi configurati su WhatsApp a ciascun contatto in lista."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "open_ui": {
                "type": "BOOLEAN",
                "description": "Se true, apre la finestra HUD grafica del Protocollo Cenerentola senza inviare messaggi.",
            },
            "dry_run": {
                "type": "BOOLEAN",
                "description": "Se true, simula l'invio senza mandare messaggi reali su WhatsApp.",
            },
        },
    },
    "handler": protocollo_cenerentola,
}


if __name__ == "__main__":
    is_dry = "--dry-run" in sys.argv
    print(run_protocollo_cenerentola(dry_run=is_dry))

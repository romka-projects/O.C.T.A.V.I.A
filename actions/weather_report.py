import webbrowser
from urllib.parse import quote_plus


def weather_action(
    parameters: dict,
    player=None,
    session_memory=None,
) -> str:
    city     = parameters.get("city")
    when     = parameters.get("time", "oggi")

    if not city or not isinstance(city, str) or not city.strip():
        msg = "La città non è specificata per il bollettino meteo."
        _log(msg, player)
        return msg

    city = city.strip()
    when = (when or "oggi").strip()

    search_query  = f"meteo a {city} {when}"
    url           = f"https://www.google.com/search?q={quote_plus(search_query)}"

    try:
        opened = webbrowser.open(url)
        if not opened:
            raise RuntimeError("webbrowser.open returned False")
    except Exception as e:
        msg = f"Non è stato possibile aprire il browser per il meteo: {e}"
        _log(msg, player)
        return msg

    msg = f"Ecco le previsioni meteo per {city} ({when})."
    _log(msg, player)

    if session_memory:
        try:
            session_memory.set_last_search(query=search_query, response=msg)
        except Exception:
            pass

    return msg


def _log(message: str, player=None) -> None:
    print(f"[Weather] {message}")
    if player:
        try:
            player.write_log(f"OCTAVIA: {message}")
        except Exception:
            pass


# ── Dichiarazione Tool (rilevato automaticamente da core/action_loader.py) ──────────────
TOOL = {
    "name": "weather_report",
    "description": "Gives the weather report to user",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "city": {
                "type": "STRING",
                "description": "City name"
            },
            "time": {
                "type": "STRING",
                "description": "Optional timeframe (e.g. 'oggi', 'domani', 'weekend')"
            }
        },
        "required": [
            "city"
        ]
    },
    "handler": weather_action,
}

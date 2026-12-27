"""
Azioni per il controllo della musica di Octavia AI (YouTube Music Engine).
Rilevato automaticamente da core/action_loader.py.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from music_engine import engine_instance

logger = logging.getLogger("octavia.actions.music")


def play_music(parameters: dict, player=None, speak=None, **kwargs) -> str:
    """Handler per la riproduzione di musica."""
    query = parameters.get("query", "").strip()
    if not query:
        return "Specificare il titolo o l'artista del brano da riprodurre."

    if player and hasattr(player, "write_log"):
        player.write_log(f"MUSIC: Ricerca '{query}' su YouTube Music...")

    res = engine_instance.play_query(query)
    if not res.get("success"):
        return f"Impossibile riprodurre la musica: {res.get('error', 'Errore sconosciuto')}"

    track = res.get("track", {})
    titolo = track.get("title", query)
    artista = track.get("artist", "Artista")

    if player and hasattr(player, "write_log"):
        player.write_log(f"MUSIC: In riproduzione '{titolo}' - {artista}")

    # Notifica e visualizzazione thread-safe del widget HUD musicale
    if player and hasattr(player, "show_music_hud"):
        player.show_music_hud(track)

    return f"Avviata la riproduzione di '{titolo}' di {artista}."


async def async_play_music(parameters: dict, player=None, speak=None, **kwargs) -> str:
    """Versione asincrona non bloccante per l'esecuzione in event loop."""
    query = parameters.get("query", "").strip()
    if not query:
        return "Specificare il titolo o l'artista del brano da riprodurre."

    if player and hasattr(player, "write_log"):
        player.write_log(f"MUSIC: Ricerca '{query}' su YouTube Music (asincrona)...")

    res = await engine_instance.async_play_query(query)
    if not res.get("success"):
        return f"Impossibile riprodurre la musica: {res.get('error', 'Errore sconosciuto')}"

    track = res.get("track", {})
    titolo = track.get("title", query)
    artista = track.get("artist", "Artista")

    if player and hasattr(player, "write_log"):
        player.write_log(f"MUSIC: In riproduzione '{titolo}' - {artista}")

    # Notifica e visualizzazione thread-safe del widget HUD musicale
    if player and hasattr(player, "show_music_hud"):
        player.show_music_hud(track)

    return f"Avviata la riproduzione di '{titolo}' di {artista}."



def control_music(parameters: dict, player=None, **kwargs) -> str:
    """Handler per il controllo di riproduzione (pausa, ripresa, stop, volume, mostra/nascondi widget)."""
    action = parameters.get("action", "").lower().strip()
    volume = parameters.get("volume")

    if not action and volume is not None:
        action = "volume"

    # Supporto esplicito per mostrare o nascondere il widget musicale flottante
    if action in ("show", "show_widget", "mostra", "open", "apri"):
        track = engine_instance.get_current_track()
        if player and hasattr(player, "show_music_hud"):
            player.show_music_hud(track)
        title = track.get("title") if track else None
        msg = f"Widget musicale mostrato a schermo per '{title}'." if title else "Widget musicale mostrato in primo piano."
        if player and hasattr(player, "write_log"):
            player.write_log(f"MUSIC: {msg}")
        return msg

    elif action in ("hide", "hide_widget", "nascondi", "close", "chiudi"):
        if player and hasattr(player, "hide_music_hud"):
            player.hide_music_hud()
        msg = "Widget musicale nascosto. La riproduzione continua in sottofondo."
        if player and hasattr(player, "write_log"):
            player.write_log(f"MUSIC: {msg}")
        return msg

    res = engine_instance.control(action, volume=volume)
    msg = res.get("message") or res.get("error") or "Comando completato."

    if action == "stop" and player and hasattr(player, "hide_music_hud"):
        player.hide_music_hud()

    if player and hasattr(player, "write_log"):
        player.write_log(f"MUSIC: {msg}")

    return msg


def get_current_track(parameters: dict, **kwargs) -> str:
    """Handler per ottenere le informazioni e il testo del brano corrente."""
    track = engine_instance.get_current_track()
    if not track:
        return "Al momento non c'è nessun brano in riproduzione."

    titolo = track.get("title", "Sconosciuto")
    artista = track.get("artist", "Artista")
    album = track.get("album", "")
    stato = track.get("playback_state", "SCONOSCIUTO")
    lyrics = track.get("lyrics", {})

    testo_estratto = lyrics.get("plain_lyrics") or lyrics.get("synced_lyrics")

    risposta = f"Brano: '{titolo}' di {artista}"
    if album:
        risposta += f" (Album: {album})"
    risposta += f" | Stato: {stato}."

    if testo_estratto:
        estratto = testo_estratto[:300].strip()
        risposta += f"\n\nTesto:\n{estratto}..."
    else:
        risposta += "\nNessun testo reperito per questo brano."

    return risposta


# ── Dichiarazioni Tools per Gemini Live (rilevate da core/action_loader.py) ─────
TOOLS = [
    {
        "name": "play_music",
        "description": (
            "Cerca e avvia istantaneamente la riproduzione di un brano, artista o genere musicale "
            "su YouTube Music senza pubblicità. Usalo quando l'utente dice 'metti una canzone', "
            "'fammi ascoltare...', 'play [brano]', 'riproduci musica', ecc."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {
                    "type": "STRING",
                    "description": "Titolo del brano, nome dell'artista o genere da riprodurre.",
                },
            },
            "required": ["query"],
        },
        "handler": play_music,
    },
    {
        "name": "control_music",
        "description": (
            "Controlla la riproduzione musicale corrente e la visibilità del mini-widget HUD a schermo: "
            "metti in pausa, riprendi, ferma, regola il volume, mostra o nascondi il widget a schermo. "
            "Usalo quando l'utente dice: "
            "'mostra che cosa stai riproducendo', 'mostra musica', 'apri widget musica', 'mostra canzone', "
            "'nascondi', 'nascondi musica', 'chiudi widget musica', 'nascondi il player', "
            "'metti in pausa la musica', 'riprendi la musica', 'ferma la musica', 'alza/abbassa il volume'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": "L'azione da compiere: 'show' (mostra widget in primo piano), 'hide' (nascondi widget senza interrompere la riproduzione audio), 'pause', 'resume', 'stop', 'volume'.",
                    "enum": ["show", "hide", "pause", "resume", "stop", "volume"],
                },
                "volume": {
                    "type": "INTEGER",
                    "description": "Livello del volume musicale da 0 a 100 (richiesto per action='volume').",
                },
            },
            "required": ["action"],
        },
        "handler": control_music,
    },
    {
        "name": "get_current_track",
        "description": (
            "Restituisce i metadati del brano musicale attualmente in riproduzione (titolo, artista, album) "
            "e il testo della canzone (lyrics). Chiamalo quando l'utente chiede 'che canzone è?', "
            "'cosa sto ascoltando?', o 'dimmi il testo di questa canzone'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {},
        },
        "handler": get_current_track,
    },
]

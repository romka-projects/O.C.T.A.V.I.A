"""
Modulo per il recupero di testi sincronizzati e in chiaro (LrcLib API).
Ispirato all'architettura di Vivi-Music per fornire testi in tempo reale.
"""
from __future__ import annotations

import logging
from typing import Any, Optional
from core.http_client import get_sync_client

logger = logging.getLogger("octavia.music.lyrics")

LRCLIB_API_URL = "https://lrclib.net/api/get"
LRCLIB_SEARCH_URL = "https://lrclib.net/api/search"


def get_lyrics(track_name: str, artist_name: str, album_name: str = "", duration: int = 0) -> dict[str, Any]:
    """
    Recupera i testi sincronizzati e/o in testo semplice da LrcLib.
    Restituisce un dizionario contenente:
      - "synced_lyrics": str (LRC format [mm:ss.xx]) o None
      - "plain_lyrics": str o None
      - "instrumental": bool
    """
    result = {
        "synced_lyrics": None,
        "plain_lyrics": None,
        "instrumental": False,
        "source": "LrcLib",
    }

    if not track_name:
        return result

    # Pulizia del titolo (rimuove diciture come '(Official Audio)', '[Lyric Video]', 'feat. ...')
    clean_title = track_name.split("(")[0].split("[")[0].strip()
    clean_artist = artist_name.split(",")[0].split("&")[0].split("feat.")[0].strip()

    params: dict[str, Any] = {
        "track_name": clean_title,
        "artist_name": clean_artist,
    }
    if album_name:
        params["album_name"] = album_name
    if duration > 0:
        params["duration"] = int(duration)

    headers = {
        "User-Agent": "OctaviaAI/1.0 (https://github.com/octavia-ai)"
    }

    try:
        client = get_sync_client()
        # 1. Tentativo con endpoint diretto /api/get
        resp = client.get(LRCLIB_API_URL, params=params, headers=headers, timeout=5.0)
        if resp.status_code == 200:
            data = resp.json()
            result["synced_lyrics"] = data.get("syncedLyrics")
            result["plain_lyrics"] = data.get("plainLyrics")
            result["instrumental"] = bool(data.get("instrumental"))
            return result

        # 2. Se non trovato direttamente, fallback su /api/search
        search_params = {"q": f"{clean_title} {clean_artist}".strip()}
        search_resp = client.get(LRCLIB_SEARCH_URL, params=search_params, headers=headers, timeout=5.0)
        if search_resp.status_code == 200:
            items = search_resp.json()
            if isinstance(items, list) and len(items) > 0:
                first = items[0]
                result["synced_lyrics"] = first.get("syncedLyrics")
                result["plain_lyrics"] = first.get("plainLyrics")
                result["instrumental"] = bool(first.get("instrumental"))
                return result

    except Exception as e:
        logger.debug(f"Impossibile recuperare il testo da LrcLib: {e}")

    return result

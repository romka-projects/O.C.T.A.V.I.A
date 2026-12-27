"""
Modulo per la ricerca e i metadati di YouTube Music tramite InnerTube (ytmusicapi).
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

logger = logging.getLogger("octavia.music.ytmusic")

_ytmusic_instance = None


def _get_ytmusic():
    global _ytmusic_instance
    if _ytmusic_instance is None:
        try:
            from ytmusicapi import YTMusic
            # Inizializzazione anonima senza header di login (come InnerTube in Vivi-Music)
            _ytmusic_instance = YTMusic()
        except Exception as e:
            logger.warning(f"Impossibile inizializzare ytmusicapi: {e}")
            _ytmusic_instance = None
    return _ytmusic_instance


def search_track(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """
    Cerca brani su YouTube Music.
    Restituisce una lista di tracce normalizzate con video_id, titolo, artista, album, durata e thumbnail.
    """
    yt = _get_ytmusic()
    tracks: list[dict[str, Any]] = []

    if yt is not None:
        try:
            # Ricerca prioritaria filtrata per 'songs'
            results = yt.search(query, filter="songs", limit=limit)
            if not results:
                # Fallback su ricerca generale o video se 'songs' non ha dato esito
                results = yt.search(query, filter="videos", limit=limit)

            for item in results:
                video_id = item.get("videoId")
                if not video_id:
                    continue

                title = item.get("title") or "Brano sconosciuto"

                # Estrazione artisti
                artists_list = item.get("artists") or []
                artist_names = [a.get("name", "") for a in artists_list if isinstance(a, dict) and a.get("name")]
                artist = ", ".join(artist_names) if artist_names else "Artista sconosciuto"

                # Estrazione album
                album_info = item.get("album")
                album = album_info.get("name", "") if isinstance(album_info, dict) else ""

                # Durata
                duration_str = item.get("duration", "0:00")
                duration_sec = item.get("duration_seconds", 0)
                if not duration_sec and duration_str:
                    try:
                        parts = list(map(int, duration_str.split(":")))
                        if len(parts) == 2:
                            duration_sec = parts[0] * 60 + parts[1]
                        elif len(parts) == 3:
                            duration_sec = parts[0] * 3600 + parts[1] * 60 + parts[2]
                    except Exception:
                        duration_sec = 0

                # Thumbnail ad alta risoluzione
                thumbs = item.get("thumbnails") or []
                thumbnail_url = thumbs[-1].get("url", "") if thumbs else f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"

                tracks.append({
                    "video_id": video_id,
                    "title": title,
                    "artist": artist,
                    "album": album,
                    "duration": duration_sec,
                    "duration_str": duration_str,
                    "thumbnail": thumbnail_url,
                    "url": f"https://music.youtube.com/watch?v={video_id}",
                })
        except Exception as e:
            logger.error(f"Errore durante la ricerca con ytmusicapi: {e}")

    return tracks


async def async_search_track(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Esecuzione asincrona non bloccante della ricerca su YouTube Music."""
    return await asyncio.to_thread(search_track, query, limit)


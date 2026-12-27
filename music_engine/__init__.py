"""
Pacchetto music_engine per Octavia AI.
Streaming musicale ad alta qualità da YouTube Music (InnerTube + yt-dlp + LrcLib).
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

from music_engine.ytmusic import search_track
from music_engine.stream import extract_audio_stream
from music_engine.lyrics import get_lyrics
from music_engine.player import player_instance, MusicPlayer

logger = logging.getLogger("octavia.music")


class MusicEngine:
    """
    Motore musicale principale di Octavia.
    Gestisce la ricerca, l'estrazione audio ad alta fedeltà, il recupero testi e il player.
    """

    def __init__(self, player: Optional[MusicPlayer] = None):
        self.player = player or player_instance

    def play_query(self, query: str) -> dict[str, Any]:
        """
        Cerca una canzone o artista, estrae l'audio stream e avvia la riproduzione.
        Restituisce un dizionario con i dettagli della traccia e lo stato dell'operazione.
        """
        query = (query or "").strip()
        if not query:
            return {"success": False, "error": "Query di ricerca vuota."}

        # 1. Ricerca del brano su YouTube Music
        results = search_track(query, limit=1)
        if not results:
            # Fallback se non trovato tramite filtro canzoni
            stream_url, meta, err = extract_audio_stream(f"ytsearch1:{query}")
            if not stream_url or err:
                return {"success": False, "error": f"Nessun brano trovato per: '{query}'."}
            track_info = {
                "video_id": meta.get("video_id", ""),
                "title": meta.get("title", query),
                "artist": meta.get("artist", "Artista sconosciuto"),
                "album": "",
                "duration": meta.get("duration", 0),
                "duration_str": f"{meta.get('duration', 0)//60}:{meta.get('duration', 0)%60:02d}",
                "thumbnail": meta.get("thumbnail", ""),
            }
        else:
            track_info = results[0]
            stream_url, _, err = extract_audio_stream(track_info["video_id"])
            if not stream_url or err:
                return {"success": False, "error": f"Errore estrazione flusso per '{track_info['title']}': {err}"}

        # 2. Avvio immediato della riproduzione senza attendere LrcLib (evita blocchi fino a 10s)
        track_info.setdefault("lyrics", {})
        self.player.play(track_info, stream_url)

        # 3. Recupero asincrono dei testi in background (LrcLib)
        def _fetch_lyrics_bg(t_info: dict[str, Any]) -> None:
            try:
                lyrics_data = get_lyrics(
                    track_name=t_info["title"],
                    artist_name=t_info["artist"],
                    album_name=t_info.get("album", ""),
                    duration=t_info.get("duration", 0),
                )
                if lyrics_data:
                    with self.player._lock:
                        cur = self.player._current_track
                        if cur and cur.get("title") == t_info["title"]:
                            cur["lyrics"] = lyrics_data
            except Exception:
                pass

        import threading as _threading
        _threading.Thread(
            target=_fetch_lyrics_bg, args=(dict(track_info),), daemon=True, name="OctaviaLyricsFetch"
        ).start()

        return {
            "success": True,
            "track": self.player.get_current_track(),
            "message": f"In riproduzione: {track_info['title']} di {track_info['artist']}",
        }

    async def async_play_query(self, query: str) -> dict[str, Any]:
        """Esegue l'estrazione e la riproduzione in un thread separato senza bloccare asyncio o UI."""
        return await asyncio.to_thread(self.play_query, query)

    def duck(self, level: int = 15) -> bool:
        """Attiva il ducking audio abbassando il volume musicale."""
        return self.player.duck(level)

    def unduck(self) -> bool:
        """Ripristina il volume musicale dopo il ducking."""
        return self.player.unduck()

    def control(self, action: str, volume: Optional[int] = None) -> dict[str, Any]:
        """
        Gestisce i comandi di riproduzione: pause, resume, stop, volume.
        """
        act = (action or "").lower().strip()
        if act == "pause":
            ok = self.player.pause()
            return {"success": ok, "state": self.player.state, "message": "Musica in pausa." if ok else "Nessun brano in riproduzione."}
        elif act in ("resume", "play"):
            ok = self.player.resume()
            return {"success": ok, "state": self.player.state, "message": "Riproduzione ripresa." if ok else "Nessun brano in pausa."}
        elif act == "stop":
            ok = self.player.stop()
            return {"success": ok, "state": self.player.state, "message": "Riproduzione interrotta."}
        elif act == "volume" and volume is not None:
            vol = self.player.set_volume(volume)
            return {"success": True, "volume": vol, "message": f"Volume impostato al {vol}%."}
        else:
            return {"success": False, "error": f"Azione non riconosciuta: '{action}'."}

    def get_current_track(self) -> Optional[dict[str, Any]]:
        return self.player.get_current_track()


# Istanza condivisa del motore
engine_instance = MusicEngine()

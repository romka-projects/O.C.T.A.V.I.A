"""
Modulo per l'estrazione diretta del flusso audio senza annunci tramite yt-dlp.
Include caching locale in memoria per ridurre i tempi di latenza e le richieste di rete.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Optional

logger = logging.getLogger("octavia.music.stream")

# Cache in memoria: video_id -> {"stream_url": str, "expires_at": float, "metadata": dict, "http_headers": dict}
_STREAM_CACHE: dict[str, dict[str, Any]] = {}
_CACHE_TTL_SECONDS = 3600 * 4  # Gli URL diretti di googlevideo scadono tipicamente dopo circa 6 ore


def purge_stream_cache(video_id: Optional[str] = None) -> None:
    """Svuota la cache stream (per un ID specifico o interamente) in caso di errore 403 o di riproduzione."""
    global _STREAM_CACHE
    if video_id:
        clean_id = video_id.strip()
        if "v=" in clean_id:
            clean_id = clean_id.split("v=")[-1].split("&")[0]
        elif "youtu.be/" in clean_id:
            clean_id = clean_id.split("youtu.be/")[-1].split("?")[0]
        _STREAM_CACHE.pop(clean_id, None)
        logger.debug(f"Cache stream rimossa per ID: {clean_id}")
    else:
        _STREAM_CACHE.clear()
        logger.debug("Cache stream completamente svuotata.")


def extract_audio_stream(video_id_or_url: str) -> tuple[Optional[str], dict[str, Any], Optional[str]]:
    """
    Estrae l'URL diretto del flusso audio per un dato video_id o URL.
    Privilegia formati AAC/m4a nativamente compatibili con tutti i decoder di sistema
    (Windows Media Foundation / CoreAudio) con fallback automatico su bestaudio / best.
    Restituisce: (stream_url, metadata, error_message)
    """
    clean_id = video_id_or_url.strip()
    if "v=" in clean_id:
        clean_id = clean_id.split("v=")[-1].split("&")[0]
    elif "youtu.be/" in clean_id:
        clean_id = clean_id.split("youtu.be/")[-1].split("?")[0]

    # Verifica cache locale
    now = time.time()
    if clean_id in _STREAM_CACHE:
        entry = _STREAM_CACHE[clean_id]
        if entry["expires_at"] > now:
            logger.info(f"Stream URL recuperato dalla cache per ID: {clean_id}")
            return entry["stream_url"], entry.get("metadata", {}), None
        else:
            _STREAM_CACHE.pop(clean_id, None)

    try:
        import yt_dlp
    except ImportError:
        err = "yt-dlp non è installato. Esegui: pip install yt-dlp"
        logger.error(err)
        return None, {}, err

    url = f"https://www.youtube.com/watch?v={clean_id}" if len(clean_id) == 11 and not clean_id.startswith("http") else clean_id

    # Configurazione ottimizzata per stream audio: priorità a codec m4a/aac nativi,
    # fallback trasparente su opus/webm o bestaudio.
    ydl_opts = {
        "format": "bestaudio[ext=m4a]/bestaudio[ext=mp3]/bestaudio/best",
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "extract_flat": False,
        "socket_timeout": 15,
        "youtube_include_dash_manifest": False,
        "youtube_include_hls_manifest": False,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            if not info:
                return None, {}, "Nessuna informazione estratta dal video."

            # Se si tratta di un risultato di ricerca (playlist wrapper)
            if "entries" in info and info["entries"]:
                info = info["entries"][0]

            stream_url = info.get("url")
            http_headers = info.get("http_headers") or {}

            if not stream_url:
                # Cerca nei formati disponibili il formato audio migliore
                formats = info.get("formats", [])
                audio_formats = [
                    f for f in formats
                    if f.get("acodec") != "none" and (f.get("vcodec") == "none" or not f.get("vcodec"))
                ]
                if audio_formats:
                    # Preferisci formati universali (m4a/aac/mp3), poi ordina per bitrate
                    def _score_format(f: dict) -> int:
                        ext = (f.get("ext") or "").lower()
                        abr = int(f.get("abr") or f.get("tbr") or 0)
                        bonus = 1000 if ext in ("m4a", "mp3", "aac") else 0
                        return bonus + abr

                    audio_formats.sort(key=_score_format, reverse=True)
                    stream_url = audio_formats[0].get("url")
                    if not http_headers:
                        http_headers = audio_formats[0].get("http_headers") or {}
                elif formats:
                    stream_url = formats[-1].get("url")
                    if not http_headers:
                        http_headers = formats[-1].get("http_headers") or {}

            if not stream_url:
                return None, {}, "Nessun flusso audio diretto trovato per questo brano."

            meta = {
                "title": info.get("title") or "Sconosciuto",
                "artist": info.get("uploader") or info.get("artist") or "Sconosciuto",
                "duration": info.get("duration") or 0,
                "thumbnail": info.get("thumbnail") or "",
                "video_id": info.get("id") or clean_id,
                "http_headers": http_headers,
            }

            # Verifica scadenza reale del link googlevideo tramite query param expire
            expires_at = now + _CACHE_TTL_SECONDS
            if "expire=" in stream_url:
                try:
                    exp_str = stream_url.split("expire=")[1].split("&")[0]
                    exp_val = float(exp_str)
                    # Invalida 5 minuti prima della scadenza effettiva di Google
                    expires_at = min(expires_at, exp_val - 300)
                except Exception:
                    pass

            # Salva nella cache
            _STREAM_CACHE[clean_id] = {
                "stream_url": stream_url,
                "expires_at": expires_at,
                "metadata": meta,
            }

            return stream_url, meta, None

    except Exception as e:
        err_msg = f"Errore estrazione flusso audio: {e}"
        logger.error(err_msg)
        return None, {}, err_msg


async def async_extract_audio_stream(video_id_or_url: str) -> tuple[Optional[str], dict[str, Any], Optional[str]]:
    """Esecuzione asincrona dell'estrazione stream per prevenire blocchi dell'event loop."""
    return await asyncio.to_thread(extract_audio_stream, video_id_or_url)


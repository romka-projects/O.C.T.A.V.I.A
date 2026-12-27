r"""
Riproduce un video dove normalmente si trova l'avatar.

L'HUD disponeva già di una superficie per questo — la telecamera live occupa il centro
dello schermo e poi lo rilascia — quindi un video è la stessa idea con una sorgente
diversa, e condivide lo stesso stack anziché inventarne un secondo. Ciò
significa che l'avatar, la telecamera e un video non possono mai trovarsi contemporaneamente sullo schermo.

COSA ACCETTA
    un file locale        C:\Users\me\clip.mp4, ~/Videos/holiday.mkv
    un URL multimediale   https://example.com/trailer.mp4
    un link di YouTube    https://youtube.com/watch?v=...
    una ricerca YouTube   "play the new Dune trailer"

    I primi due vengono passati direttamente a Qt. Gli ultimi due devono essere prima risolti
    in qualcosa di riproducibile, ed è ciò che fa yt-dlp; senza di esso, la funzione
    lo segnala e propone di aprire il video nel browser invece di fallire.

L'AUDIO È DISATTIVATO FINCHÉ NON RICHIESTO
    Una traccia audio che sovrasta la voce dell'assistente è l'unico modo in cui questa funzionalità
    potrebbe peggiorare Octavia invece di migliorarla, e il microfono resta aperto mentre
    è in riproduzione. Pertanto si avvia muto, e l'utente attiva l'audio — dal pulsante
nell'intestazione del video o chiedendolo a voce. Anche chiuderlo funziona in entrambi i modi.
"""
from __future__ import annotations

import re
import threading
import webbrowser
from pathlib import Path

_YT = re.compile(r"(youtube\.com/|youtu\.be/)", re.I)

# Quale richiesta di apertura è quella corrente. L'apertura ora avviene su un thread dedicato,
# quindi lo "stop" può arrivare mentre un video è ancora in fase di risoluzione — e senza questo
# lo stop troverebbe nulla in riproduzione, lo segnalerebbe, e poi il video comparirebbe
# comunque un secondo dopo. Incrementare il numero annulla qualsiasi operazione in corso.
_open_lock = threading.Lock()
_open_seq = 0


def _begin_open() -> int:
    global _open_seq
    with _open_lock:
        _open_seq += 1
        return _open_seq


def _still_wanted(token: int) -> bool:
    with _open_lock:
        return token == _open_seq


def _is_url(text: str) -> bool:
    return text.lower().startswith(("http://", "https://", "file://"))


def _local_path(text: str) -> str:
    """Il testo come file esistente su disco, oppure ''."""
    raw = (text or "").strip().strip('"').strip("'")
    if not raw:
        return ""
    try:
        p = Path(raw).expanduser()
        if p.exists() and p.is_file():
            return str(p)
    except Exception:
        pass
    return ""


def _resolve_youtube(url_or_query: str, quality: str = "Auto") -> tuple[str, str, str, str]:
    """(video_url, audio_url, title, error). Needs yt-dlp; says so when absent.

    TWO urls, because YouTube no longer offers one.
    The first version of this asked for a format carrying both picture and
    sound and got "Requested format is not available". That was not a bad
    selector, it was a wrong assumption: checked against three videos —
    including the oldest upload on the site — every one offered ZERO combined
    formats. Picture and sound are separate streams now, and both are returned
    so the player can run them together.

    `audio_url` comes back empty when only a combined or video-only stream
    exists, which is the normal case for everything that is not YouTube.
    """
    try:
        import yt_dlp
    except Exception:
        return "", "", "", ("yt-dlp is not installed, so a YouTube video "
                            "cannot be played inside the HUD. "
                            "Run: pip install yt-dlp")

    query = url_or_query if _YT.search(url_or_query) else f"ytsearch1:{url_or_query}"
    # Nessun "format" qui intenzionalmente: chiedi tutto e seleziona sotto, così un
    # video privo di quanto richiesto non fallisce direttamente.
    opts = {"quiet": True, "no_warnings": True, "skip_download": True,
            "noplaylist": True}
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(query, download=False)
        if info and info.get("entries"):
            info = info["entries"][0]
        if not info:
            return "", "", "", "nothing was found for that."
    except Exception as e:
        return "", "", "", f"the video could not be resolved: {e}"

    formats = [f for f in (info.get("formats") or [])
               if str(f.get("protocol") or "").startswith("http") and f.get("url")]

    def has(f, key):
        return f.get(key) not in (None, "none")

    def best(candidates):
        """Highest quality — but the ORIGINAL language before quality.

        YouTube auto-dubs a lot of videos now, and it offers every dub as its
        own audio stream at the SAME bitrate as the original: measured on one
        video, English original at 129.483 and Arabic, Bangla, German, Spanish,
        French, Hindi and Indonesian all at 129.482. Choosing on bitrate alone
        therefore came down to a thousandth of a kilobit, and a video would play
        in Arabic one time and English the next for no reason the user could
        see.

        YouTube marks the original track with language_preference 10 and every
        dub with -1, so that decides it first and bitrate only breaks ties
        within the same track. Video formats carry no language, so this is the
        same ordering for them with the first term always equal.
        """
        if not candidates:
            return None
        return max(candidates,
                   key=lambda f: (f.get("language_preference") or 0,
                                  f.get("tbr") or 0))

    # Combinato per primo — se un video ne ha ancora uno, un solo player è più semplice e
    # non può perdere sincronia. Poi video e audio separatamente.
    combined = best([f for f in formats if has(f, "vcodec") and has(f, "acodec")])
    if combined:
        return combined["url"], "", info.get("title") or "", ""

    # 720p è il limite massimo intenzionale: il pannello HUD è lontano dal 4K, e un
    # flusso più leggero si avvia prima e desincronizza meno.
    video = best([f for f in formats
                  if has(f, "vcodec") and not has(f, "acodec")
                  and f.get("ext") == "mp4" and (f.get("height") or 0) <= (1080 if quality == "1080p" else (720 if quality in ("Auto", "720p") else (480 if quality == "480p" else 360)))])
    if not video:
        video = best([f for f in formats
                      if has(f, "vcodec") and not has(f, "acodec")])
    audio = best([f for f in formats
                  if has(f, "acodec") and not has(f, "vcodec")
                  and f.get("ext") == "m4a"])
    if not audio:
        audio = best([f for f in formats
                      if has(f, "acodec") and not has(f, "vcodec")])

    if not video:
        return "", "", "", "no playable stream was offered for that video."
    if audio and audio.get("language"):
        print(f"[Video] audio track: {audio.get('language')} "
              f"({audio.get('format_note') or audio.get('format_id')})")
    return video["url"], (audio or {}).get("url", ""), info.get("title") or "", ""


def _search_page(query: str) -> str:
    from urllib.parse import quote_plus
    return f"https://www.youtube.com/results?search_query={quote_plus(query)}"


def video_player(parameters: dict = None, response=None, player=None,
                 session_memory=None) -> str:
    params = parameters or {}
    action = (params.get("action") or "play").strip().lower()
    source = (params.get("source") or "").strip()

    if player is None:
        return "There is no display to play a video on."

    # ---- stop -------------------------------------------------------------
    if action in ("stop", "close", "hide"):
        # Annulla un'apertura non ancora completata, in modo che un video per cui
        # l'utente ha già cambiato idea non raggiunga mai lo schermo.
        was_opening = not player.video_is_playing()
        _begin_open()
        player.stop_video()
        if was_opening:
            return "Stopped it before it opened."
        return "Closed the video."

    # ---- pause ------------------------------------------------------------
    if action == "pause":
        if hasattr(player, "pause_video"):
            player.pause_video()
            return "Video in pausa."
        return "Pausa non supportata."

    # ---- resume -----------------------------------------------------------
    if action in ("resume", "unpause", "play_again"):
        if hasattr(player, "resume_video"):
            player.resume_video()
            return "Riproduzione video ripresa."
        return "Ripresa non supportata."

    # ---- volume -----------------------------------------------------------
    if action in ("volume", "set_volume"):
        vol = params.get("volume")
        if vol is not None and hasattr(player, "set_video_volume"):
            try:
                player.set_video_volume(int(vol))
                return f"Volume video impostato al {vol}%."
            except Exception as e:
                return f"Errore regolazione volume: {e}"
        return "Specifica un livello di volume valido (0-100)."

    # ---- sound ------------------------------------------------------------
    if action in ("mute", "unmute", "sound_on", "sound_off"):
        if not player.video_is_playing():
            return "Nothing is playing."
        muted = action in ("mute", "sound_off")
        player.set_video_muted(muted)
        return "Muted the video." if muted else "Turned the video's sound on."

    # ---- play -------------------------------------------------------------
    if not source:
        return "What should I play?"

    local = _local_path(source)
    if local:
        player.show_video(local, Path(local).name, muted=True)
        return f"Playing {Path(local).name} on the display, muted."

    # Un URL multimediale diretto può andare dritto al player; una pagina YouTube no.
    if _is_url(source) and not _YT.search(source):
        player.show_video(source, source.rsplit("/", 1)[-1][:44], muted=True)
        return "Playing that on the display, muted."

    # RISPONDI PRIMA, APRI DOPO.
    #
    # Determinare cosa riprodurre richiede secondi inevitabili: misurati
    # rispetto a YouTube, 3.3s per una frase parlata (una ricerca, poi il video) e
    # 2.0s per un link, oltre al tempo che Qt impiega a bufferizzare prima del primo
    # frame. Limitare yt-dlp a un client più leggero è stato provato e non è la
    # soluzione — i client veloci tornavano con zero formati utilizzabili.
    #
    # Quindi i secondi rimangono, e ciò che cambia è dove l'utente li trascorre:
    # ascoltando Octavia dire che sta arrivando, invece di fissare il nulla.
    # La stessa struttura adottata da whatsapp_call, e per la stessa ragione.
    threading.Thread(target=_play_youtube, args=(player, source, _begin_open()),
                     daemon=True, name="video-open").start()
    # Intenzionalmente una riga di stato piuttosto che una frase rifinita in inglese: il
    # modello formula le parole, nella lingua dell'utente.
    return f"status=opening source={source}"


def _play_youtube(player, source: str, token: int) -> None:
    """The part that takes seconds. Speaks only if something goes wrong —
    silence means the video is on screen, which the user can see for
    themselves."""
    try:
        quality = getattr(player, "get_video_quality", lambda: "Auto")()
        url, audio_url, title, err = _resolve_youtube(source, quality=quality)
    except Exception as e:                                  # noqa: BLE001
        url = audio_url = title = ""
        err = str(e)

    if not _still_wanted(token):
        return                       # l'utente l'ha chiuso mentre era in fase di risoluzione

    if url:
        try:
            if hasattr(player, "_win"):
                player._win._current_video_source = source
                player._win._current_video_title = title or source
            player.show_video(url, title or source, muted=True,
                              audio_source=audio_url)
            return
        except Exception as e:                              # noqa: BLE001
            err = str(e)

    # Risoluzione fallita. Aprirlo in un browser è peggio che riprodurlo
    # nell'HUD, ma è nettamente meglio di non fare nulla, e la ragione viene
    # segnalata anziché ignorata.
    page = source if _YT.search(source) else _search_page(source)
    opened = ""
    try:
        webbrowser.open(page)
        opened = " and it has been opened in the browser instead"
    except Exception:
        pass
    _say(player, "Tell the user, in one short sentence in their own language: "
                 f"'{source}' could not be played on the display "
                 f"({err}){opened}.")


def _say(player, instruction: str) -> None:
    if player is not None and hasattr(player, "request_say"):
        try:
            player.request_say(instruction)
        except Exception:
            pass


# ── Dichiarazione Tool (rilevato automaticamente da core/action_loader.py) ──────────────
TOOL = {
    "name": "video_player",
    "description": (
        "If user wants to open a video on YouTube, he will tell you that specifically. "
        "If user wants to play a video, then he wants to call this feature. "
        "Plays a VIDEO on the assistant's own display, where the avatar "
        "normally is — and stops it, mutes it or unmutes it. Use whenever the "
        "user wants to WATCH something on screen: 'play the new Dune trailer', "
        "'şu videoyu oynat', 'play C:/clips/holiday.mp4', 'put that YouTube "
        "video on the screen', 'stop the video', 'videoyu kapat', 'turn the "
        "sound on', 'sesi aç', 'mute it'. Accepts a local file path, a direct "
        "video URL, a YouTube link, or a description to search YouTube for. "
        "Video always starts MUTED — only call action='unmute' when the user "
        "actually asks to hear it. "
        "This returns the moment it is asked, before the picture appears: when "
        "it answers 'status=opening', say in one short sentence that you are "
        "putting it on the display, and do not wait or call it again. "
        "Do NOT use 'youtube_video' for this: that optional plugin opens videos "
        "in the web browser and summarises transcripts, it never plays anything "
        "on the assistant's display."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": ("'play' (default), 'stop' to close it, 'pause' to pause, "
                                "'resume' to resume playback, 'volume' to set volume (0-100), "
                                "'unmute' to turn the sound on, 'mute' to silence it."),
                "enum": ["play", "stop", "pause", "resume", "volume", "mute", "unmute"],
            },
            "source": {
                "type": "STRING",
                "description": (
                    "For action='play': a local file path, a direct video URL, "
                    "a YouTube link, or what to search YouTube for. Pass what "
                    "the user actually named, in their own words."
                ),
            },
            "volume": {
                "type": "INTEGER",
                "description": "For action='volume': video volume level between 0 and 100.",
            },
        },
        "required": ["action"],
    },
    "handler": video_player,
}

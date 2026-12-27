"""
whatsapp_links.py — Estrazione, classificazione ibrida e archiviazione link da chat WhatsApp (.zip / .txt).

Salva l'archivio strutturato in ``memory/vault/links/archivio_link.json`` e genera file Markdown
per categoria nella stessa cartella, cosi da renderli automaticamente indicizzabili dalla ricerca
semantica locale (``memory/semantic_index.py``) e consultabili dal Vault (``actions/folder_memory.py``).
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import tempfile
import threading
import unicodedata
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_LINKS_DIR = BASE_DIR / "memory" / "vault" / "links"
DEFAULT_ARCHIVE_PATH = DEFAULT_LINKS_DIR / "archivio_link.json"
_ARCHIVE_LOCK = threading.RLock()

# Limite di sicurezza per file di testo non compressi estratti da archivi ZIP (50 MB)
_MAX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024

# Caratteri invisibili direzionali spesso inseriti da WhatsApp negli export
_BIDI_MARKS_RE = re.compile(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069\ufeff]")

# Header tipici dei messaggi esportati da WhatsApp (Android e iOS, formato EU e US)
_WA_ANDROID_HEADER_RE = re.compile(
    r"^(?P<date>\d{1,2}/\d{1,2}/\d{2,4}),?\s+"
    r"(?P<time>\d{1,2}:\d{2}(?::\d{2})?(?:\s?[APMapm]{2})?)\s*[-–]\s+"
    r"(?P<body>.*)$"
)
_WA_IOS_HEADER_RE = re.compile(
    r"^\[(?P<date>\d{1,2}/\d{1,2}/\d{2,4}),?\s+"
    r"(?P<time>\d{1,2}:\d{2}(?::\d{2})?(?:\s?[APMapm]{2})?)\]\s+"
    r"(?P<body>.*)$"
)

# Regex per URL con schema http(s) o prefisso www.
_URL_RE = re.compile(r"(https?://[^\s<>\"']+|(?<![A-Za-z0-9@./])www\.[^\s<>\"']+)", re.IGNORECASE)

# Domini noti: match esatto o sottodominio (es. music.youtube.com -> youtube.com)
DOMINI_NOTI: dict[str, str] = {
    # Video
    "youtube.com": "Video",
    "youtu.be": "Video",
    "vimeo.com": "Video",
    "twitch.tv": "Video",
    "dailymotion.com": "Video",
    # Sviluppo & Codice
    "github.com": "Sviluppo & Codice",
    "gitlab.com": "Sviluppo & Codice",
    "bitbucket.org": "Sviluppo & Codice",
    "stackoverflow.com": "Sviluppo & Codice",
    "pypi.org": "Sviluppo & Codice",
    "npmjs.com": "Sviluppo & Codice",
    "huggingface.co": "Sviluppo & Codice",
    "codepen.io": "Sviluppo & Codice",
    "replit.com": "Sviluppo & Codice",
    "netlify.app": "Sviluppo & Codice",
    "vercel.app": "Sviluppo & Codice",
    # Documentazione & Studio
    "docs.python.org": "Documentazione & Studio",
    "developer.mozilla.org": "Documentazione & Studio",
    "wikipedia.org": "Documentazione & Studio",
    "arxiv.org": "Documentazione & Studio",
    "ncbi.nlm.nih.gov": "Documentazione & Studio",
    "scholar.google.com": "Documentazione & Studio",
    "federica.eu": "Documentazione & Studio",
    "coursera.org": "Documentazione & Studio",
    "udemy.com": "Documentazione & Studio",
    "notion.so": "Documentazione & Studio",
    # Social
    "instagram.com": "Social",
    "tiktok.com": "Social",
    "x.com": "Social",
    "twitter.com": "Social",
    "facebook.com": "Social",
    "fb.watch": "Social",
    "reddit.com": "Social",
    "linkedin.com": "Social",
    "threads.net": "Social",
    "pinterest.com": "Social",
    "pinterest.it": "Social",
    "t.me": "Social",
    "discord.gg": "Social",
    "discord.com": "Social",
    # Shopping
    "amazon.it": "Shopping",
    "amazon.com": "Shopping",
    "amzn.eu": "Shopping",
    "amzn.to": "Shopping",
    "ebay.it": "Shopping",
    "ebay.com": "Shopping",
    "aliexpress.com": "Shopping",
    "temu.com": "Shopping",
    "shein.com": "Shopping",
    "zalando.it": "Shopping",
    "subito.it": "Shopping",
    "vinted.it": "Shopping",
    "etsy.com": "Shopping",
    "ikea.com": "Shopping",
    "displate.com": "Shopping",
    # Musica & Podcast
    "open.spotify.com": "Musica & Podcast",
    "spotify.com": "Musica & Podcast",
    "soundcloud.com": "Musica & Podcast",
    "music.apple.com": "Musica & Podcast",
    "deezer.com": "Musica & Podcast",
    "bandcamp.com": "Musica & Podcast",
    # Luoghi & Mappe
    "maps.google.com": "Luoghi & Mappe",
    "maps.app.goo.gl": "Luoghi & Mappe",
    "goo.gl": "Luoghi & Mappe",
    "openstreetmap.org": "Luoghi & Mappe",
    "tripadvisor.it": "Luoghi & Mappe",
    "booking.com": "Luoghi & Mappe",
    "airbnb.it": "Luoghi & Mappe",
    # Rete Locale & Tunnel Dev
    "trycloudflare.com": "Rete Locale & Dev",
    "loca.lt": "Rete Locale & Dev",
    "ngrok.io": "Rete Locale & Dev",
    "ngrok-free.app": "Rete Locale & Dev",
    # Cloud & File
    "drive.google.com": "Cloud & File",
    "docs.google.com": "Cloud & File",
    "dropbox.com": "Cloud & File",
    "wetransfer.com": "Cloud & File",
    "mega.nz": "Cloud & File",
}

_AI_CATEGORIES = (
    "Articolo & News",
    "Documentazione & Studio",
    "Tool & Software",
    "Shopping",
    "Video",
    "Social",
    "Musica & Podcast",
    "Ricetta & Cucina",
    "Luoghi & Mappe",
    "Eventi & Intrattenimento",
    "Sviluppo & Codice",
    "Altro",
)


def _decode_bytes(raw: bytes) -> str:
    """Decodifica i byte di una chat gestendo UTF-8 con/senza BOM e fallback Latin-1."""
    if not raw:
        return ""
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            return raw.decode("utf-8", errors="replace")
        except Exception:
            return raw.decode("latin-1", errors="ignore")


def _pick_chat_txt_from_zip(z: zipfile.ZipFile) -> str:
    """Seleziona il file .txt piu probabile di una chat WhatsApp all'interno di uno ZIP."""
    candidates = [
        info for info in z.infolist()
        if not info.is_dir()
        and info.filename.lower().endswith(".txt")
        and not info.filename.startswith("__MACOSX/")
        and not Path(info.filename).name.startswith("._")
    ]
    if not candidates:
        raise ValueError("Nessun file .txt trovato nell'archivio ZIP.")

    def _score(info: zipfile.ZipInfo) -> tuple[int, int]:
        name_l = Path(info.filename).name.lower()
        priority = 0
        if "whatsapp" in name_l or name_l in ("_chat.txt", "chat.txt"):
            priority = 2
        elif "chat" in name_l:
            priority = 1
        return (priority, info.file_size)

    chosen = max(candidates, key=_score)
    if chosen.file_size > _MAX_UNCOMPRESSED_BYTES:
        raise ValueError(
            f"Il file '{chosen.filename}' supera il limite di sicurezza "
            f"({_MAX_UNCOMPRESSED_BYTES // (1024 * 1024)} MB)."
        )
    return chosen.filename


def leggi_chat(percorso_file: str | Path) -> str:
    """
    Estrae il testo della chat da un file .zip (export WhatsApp) o .txt.

    Solleva:
      - FileNotFoundError se il file non esiste
      - ValueError se il formato non e supportato, lo ZIP e corrotto, manca un .txt o il file e vuoto
    """
    path = Path(percorso_file)
    if not path.exists():
        raise FileNotFoundError(f"File non trovato: {path}")
    if not path.is_file():
        raise ValueError(f"Il percorso non e un file valido: {path}")

    suffix = path.suffix.lower()
    if suffix == ".zip":
        if path.stat().st_size == 0:
            raise ValueError("L'archivio ZIP e vuoto.")
        try:
            with zipfile.ZipFile(path, "r") as z:
                target_txt = _pick_chat_txt_from_zip(z)
                with z.open(target_txt, "r") as fp:
                    raw = fp.read(_MAX_UNCOMPRESSED_BYTES + 1)
                    if len(raw) > _MAX_UNCOMPRESSED_BYTES:
                        raise ValueError("Contenuto del file .txt nello ZIP troppo grande.")
        except zipfile.BadZipFile as exc:
            raise ValueError(f"Archivio ZIP corrotto o non valido: {path.name}") from exc
        except RuntimeError as exc:
            raise ValueError(f"Impossibile leggere l'archivio ZIP (protetto o danneggiato): {exc}") from exc
        text = _decode_bytes(raw)
    elif suffix == ".txt":
        if path.stat().st_size > _MAX_UNCOMPRESSED_BYTES:
            raise ValueError("Il file .txt supera il limite massimo supportato (50 MB).")
        text = _decode_bytes(path.read_bytes())
    else:
        raise ValueError(f"Formato non supportato ({suffix or 'nessuno'}). Usa un file .zip o .txt.")

    if not text.strip():
        raise ValueError("Il file della chat e vuoto.")
    return text


def is_whatsapp_export(percorso_file: str | Path) -> bool:
    """
    Rileva in modo rapido e sicuro se un file .zip o .txt sembra un export di chat WhatsApp.
    Non solleva mai eccezioni.
    """
    try:
        path = Path(percorso_file)
        if not path.exists() or not path.is_file():
            return False
        ext = path.suffix.lower()
        if ext not in (".zip", ".txt"):
            return False

        name_l = path.name.lower()
        if "whatsapp" in name_l or name_l == "_chat.txt":
            if ext == ".txt":
                return path.stat().st_size > 0
            with zipfile.ZipFile(path, "r") as z:
                return any(
                    not info.is_dir()
                    and info.filename.lower().endswith(".txt")
                    and not info.filename.startswith("__MACOSX/")
                    for info in z.infolist()
                )

        # Ispeziona solo i primi 2 KB per verificare la presenza di header WhatsApp
        if ext == ".zip":
            with zipfile.ZipFile(path, "r") as z:
                target = _pick_chat_txt_from_zip(z)
                if "whatsapp" in Path(target).name.lower() or Path(target).name.lower() == "_chat.txt":
                    return True
                with z.open(target, "r") as fp:
                    sample = _decode_bytes(fp.read(2048))
        else:
            with open(path, "rb") as fp:
                sample = _decode_bytes(fp.read(2048))

        for raw_line in sample.splitlines()[:15]:
            line = _BIDI_MARKS_RE.sub("", raw_line).strip()
            if _WA_ANDROID_HEADER_RE.match(line) or _WA_IOS_HEADER_RE.match(line):
                return True
        return False
    except Exception:
        return False


def _clean_url(raw_url: str) -> str:
    """Pulisce punteggiatura finale da un URL preservando eventuali parentesi bilanciate."""
    url = _BIDI_MARKS_RE.sub("", raw_url).strip()
    trailing_always = ".,;:!?'\"»›<>*~`"

    changed = True
    while changed and url:
        changed = False
        stripped = url.rstrip(trailing_always)
        if stripped != url:
            url = stripped
            changed = True
        for open_ch, close_ch in (("(", ")"), ("[", "]"), ("{", "}")):
            if url.endswith(close_ch) and url.count(close_ch) > url.count(open_ch):
                url = url[:-1]
                changed = True
    return url


def _normalize_url_and_domain(raw_url: str) -> tuple[str, str]:
    """Restituisce (url_normalizzato, dominio_pulito) oppure ('', '') se non valido."""
    cleaned = _clean_url(raw_url)
    if not cleaned:
        return "", ""

    normalized = cleaned
    if not re.match(r"^https?://", normalized, re.IGNORECASE):
        if normalized.lower().startswith("www."):
            normalized = "https://" + normalized
        else:
            return "", ""

    try:
        parsed = urlparse(normalized)
    except Exception:
        return "", ""

    netloc = (parsed.netloc or "").strip().lower()
    if not netloc or "." not in netloc and not netloc.startswith("localhost"):
        return "", ""

    # Rimuove eventuali credenziali user@host
    if "@" in netloc:
        netloc = netloc.rsplit("@", 1)[-1]

    domain_no_www = netloc[4:] if netloc.startswith("www.") else netloc
    # Controllo minimo di validita del dominio
    host_only = domain_no_www.split(":", 1)[0]
    if not host_only or host_only.startswith(".") or host_only.endswith("."):
        return "", ""

    return normalized, domain_no_www


def _parse_chat_messages(testo_chat: str) -> list[dict[str, str]]:
    """
    Raggruppa le righe in messaggi WhatsApp (gestendo messaggi multi-riga).
    Se il testo non usa header WhatsApp, tratta ogni riga non vuota come un messaggio autonomo.
    """
    messages: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    saw_wa_header = False

    for raw_line in testo_chat.splitlines():
        line = _BIDI_MARKS_RE.sub("", raw_line).rstrip()
        match = _WA_ANDROID_HEADER_RE.match(line) or _WA_IOS_HEADER_RE.match(line)
        if match:
            saw_wa_header = True
            if current is not None:
                messages.append(current)
            date_str = f"{match.group('date')} {match.group('time')}".strip()
            body = match.group("body").strip()
            sender = ""
            text_body = body
            if ": " in body:
                maybe_sender, maybe_text = body.split(": ", 1)
                # Evita di scambiare un URL ("https://...") come mittente in messaggi di sistema
                if "://" not in maybe_sender and len(maybe_sender) <= 80:
                    sender = maybe_sender.strip()
                    text_body = maybe_text.strip()
            current = {"data": date_str, "mittente": sender, "testo": text_body}
        elif current is not None:
            if line.strip():
                current["testo"] = (current["testo"] + "\n" + line.strip()).strip()
        elif line.strip():
            # Testo prima del primo header o file .txt generico non-WhatsApp
            messages.append({"data": "", "mittente": "", "testo": line.strip()})

    if current is not None:
        messages.append(current)

    if not saw_wa_header:
        return [
            {"data": "", "mittente": "", "testo": _BIDI_MARKS_RE.sub("", l).strip()}
            for l in testo_chat.splitlines()
            if _BIDI_MARKS_RE.sub("", l).strip()
        ]
    return messages


def estrai_link_con_contesto(testo_chat: str) -> list[dict[str, str]]:
    """
    Estrae tutti i link validi presenti nel testo della chat insieme a dominio e contesto messaggio.
    Supporta messaggi WhatsApp multi-riga e link che iniziano con http://, https:// o www.
    """
    if not testo_chat or not testo_chat.strip():
        return []

    risultati: list[dict[str, str]] = []
    messages = _parse_chat_messages(testo_chat)

    for msg in messages:
        body = msg["testo"]
        if not body:
            continue
        raw_urls = _URL_RE.findall(body)
        if not raw_urls:
            continue

        # Compatta il contesto su una riga leggibile
        compact_body = re.sub(r"\s+", " ", body).strip()
        if len(compact_body) > 300:
            compact_body = compact_body[:297].rstrip() + "..."

        prefix_parts = [p for p in (msg["data"], msg["mittente"]) if p]
        contesto = f"[{' - '.join(prefix_parts)}] {compact_body}" if prefix_parts else compact_body

        for raw_url in raw_urls:
            url_pulito, dominio = _normalize_url_and_domain(raw_url)
            if not url_pulito:
                continue
            entry: dict[str, str] = {
                "url": url_pulito,
                "dominio": dominio,
                "contesto_messaggio": contesto,
            }
            if msg["data"]:
                entry["data"] = msg["data"]
            if msg["mittente"]:
                entry["mittente"] = msg["mittente"]
            risultati.append(entry)

    return risultati


def _match_dominio_noto(dominio: str) -> str | None:
    """Restituisce la categoria da DOMINI_NOTI con match esatto o per sottodominio."""
    host = (dominio or "").strip().lower().split(":", 1)[0]
    if host.startswith("www."):
        host = host[4:]
    if not host:
        return None

    # Rilevamento rete locale / IP privati / localhost
    if host == "localhost" or host.endswith(".local"):
        return "Rete Locale & Dev"
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local:
            return "Rete Locale & Dev"
    except ValueError:
        pass

    # Cerca prima il match piu specifico (chiavi piu lunghe prima, es. docs.python.org)
    for key in sorted(DOMINI_NOTI.keys(), key=len, reverse=True):
        if host == key or host.endswith("." + key):
            return DOMINI_NOTI[key]
    return None


def _sanitize_category(raw: str, fallback: str = "Altro") -> str:
    """Pulisce il nome categoria restituito dall'AI."""
    if not raw:
        return fallback
    first_line = raw.strip().splitlines()[0].strip()
    cleaned = re.sub(r"^[\-\*\d\.\)\s]+", "", first_line).strip(" `'\"*.:")
    if not cleaned or len(cleaned) > 50:
        return fallback
    return cleaned


def classifica_link(
    item: dict[str, Any],
    llm_callback: Callable[[str], str] | None = None,
) -> dict[str, Any]:
    """
    Classifica un singolo link usando prima le regole di dominio noto e poi l'eventuale llm_callback.
    """
    out = dict(item)
    dominio = out.get("dominio", "")
    if not dominio and out.get("url"):
        _, dominio = _normalize_url_and_domain(out["url"])
        out["dominio"] = dominio

    cat_nota = _match_dominio_noto(dominio)
    if cat_nota:
        out["categoria"] = cat_nota
        out["metodo"] = "regola_dominio"
        return out

    if llm_callback is not None:
        prompt = (
            "Classifica questo link in una sola categoria breve in italiano "
            f"(scegli preferibilmente tra: {', '.join(_AI_CATEGORIES)}).\n"
            f"URL: {out.get('url', '')}\n"
            f"Messaggio: {out.get('contesto_messaggio', '')}\n"
            "Rispondi solo con il nome della categoria."
        )
        try:
            raw_cat = llm_callback(prompt)
            out["categoria"] = _sanitize_category(str(raw_cat or ""), fallback="Altro")
            out["metodo"] = "ai"
            return out
        except Exception:
            out["categoria"] = "Da classificare (Generico)"
            out["metodo"] = "fallback"
            return out

    out["categoria"] = "Da classificare (Generico)"
    out["metodo"] = "fallback"
    return out


def _classify_batch_with_gemini(items: list[dict[str, Any]]) -> dict[int, str]:
    """
    Classifica un batch di link sconosciuti con una singola chiamata a core.gemini (tier FAST).
    Restituisce una mappa {indice_locale: categoria}. In caso di errore restituisce {}.
    """
    if not items:
        return {}
    try:
        from core import gemini
    except Exception:
        return {}

    payload = [
        {
            "id": i,
            "url": it.get("url", ""),
            "dominio": it.get("dominio", ""),
            "contesto": it.get("contesto_messaggio", "")[:160],
        }
        for i, it in enumerate(items)
    ]
    prompt = (
        "Classifica ciascun link qui sotto in UNA sola categoria breve in italiano, "
        f"scegliendo preferibilmente tra: {', '.join(_AI_CATEGORIES)}.\n"
        "Restituisci SOLO un oggetto JSON valido che mappa l'id (stringa) al nome della categoria, "
        "senza testo aggiuntivo o markdown.\n"
        f"Link:\n{json.dumps(payload, ensure_ascii=False)}"
    )

    try:
        resp = gemini.call(prompt, tier=gemini.FAST, timeout_ms=30000)
        if resp is None or not getattr(resp, "text", None):
            return {}
        raw_text = resp.text.strip()
        json_match = re.search(r"\{.*\}", raw_text, re.DOTALL)
        if not json_match:
            return {}
        parsed = json.loads(json_match.group(0))
        if not isinstance(parsed, dict):
            return {}
        result: dict[int, str] = {}
        for k, v in parsed.items():
            try:
                idx = int(k)
            except (TypeError, ValueError):
                continue
            if 0 <= idx < len(items):
                result[idx] = _sanitize_category(str(v), fallback="Altro")
        return result
    except Exception:
        return {}


def classifica_tutti(
    items: list[dict[str, Any]],
    llm_callback: Callable[[str], str] | None = None,
    *,
    use_ai: bool = True,
    batch_size: int = 25,
) -> list[dict[str, Any]]:
    """
    Classifica una lista di link deduplicando prima gli URL identici per evitare chiamate AI ripetute.
    """
    if not items:
        return []

    # Deduplica per URL esatto mantenendo il primo contesto utile
    unique_items: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for it in items:
        url = (it.get("url") or "").strip()
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        unique_items.append(dict(it))

    classified: list[dict[str, Any] | None] = [None] * len(unique_items)
    unknown_indices: list[int] = []

    for idx, it in enumerate(unique_items):
        dominio = it.get("dominio", "")
        if not dominio and it.get("url"):
            _, dominio = _normalize_url_and_domain(it["url"])
            it["dominio"] = dominio
        cat_nota = _match_dominio_noto(dominio)
        if cat_nota:
            it["categoria"] = cat_nota
            it["metodo"] = "regola_dominio"
            classified[idx] = it
        else:
            unknown_indices.append(idx)

    if unknown_indices:
        if llm_callback is not None:
            for idx in unknown_indices:
                classified[idx] = classifica_link(unique_items[idx], llm_callback=llm_callback)
        elif use_ai:
            for start in range(0, len(unknown_indices), max(1, batch_size)):
                chunk_indices = unknown_indices[start:start + max(1, batch_size)]
                chunk_items = [unique_items[i] for i in chunk_indices]
                ai_map = _classify_batch_with_gemini(chunk_items)
                for local_i, global_i in enumerate(chunk_indices):
                    entry = unique_items[global_i]
                    if local_i in ai_map:
                        entry["categoria"] = ai_map[local_i]
                        entry["metodo"] = "ai"
                    else:
                        entry["categoria"] = "Da classificare (Generico)"
                        entry["metodo"] = "fallback"
                    classified[global_i] = entry
        else:
            for idx in unknown_indices:
                entry = unique_items[idx]
                entry["categoria"] = "Da classificare (Generico)"
                entry["metodo"] = "fallback"
                classified[idx] = entry

    return [c for c in classified if c is not None]


def _slugify_category(cat: str) -> str:
    """Converte un nome di categoria in un nome file sicuro (es. 'Sviluppo & Codice' -> 'sviluppo_codice')."""
    norm = unicodedata.normalize("NFKD", cat).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", norm.lower()).strip("_")
    return slug or "altro"


def _atomic_write_text(target: Path, text: str) -> None:
    """Scrive un file in modo atomico e concorrenza-sicuro tramite file temporaneo univoco + os.replace."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, raw_tmp = tempfile.mkstemp(
        dir=str(target.parent),
        prefix=f".{target.name}.",
        suffix=".tmp",
    )
    tmp_path = Path(raw_tmp)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fp:
            fp.write(text)
            fp.flush()
            try:
                os.fsync(fp.fileno())
            except OSError:
                pass
        os.replace(tmp_path, target)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _sync_markdown_vault(archivio: dict[str, list[dict[str, Any]]], output_dir: Path) -> list[Path]:
    """
    Genera un file Markdown leggibile per ciascuna categoria nella cartella dell'archivio,
    cosi che memory/semantic_index.py e folder_memory.py possano indicizzarli e leggerli.
    """
    written: list[Path] = []
    for cat, entries in sorted(archivio.items()):
        if not entries:
            continue
        md_path = output_dir / f"{_slugify_category(cat)}.md"
        lines = [
            f"# Link Archiviati — {cat}",
            "",
            f"_Totale link: {len(entries)}_",
            "",
        ]
        for entry in entries:
            url = entry.get("url", "")
            dom = entry.get("dominio", "")
            ctx = entry.get("contesto", "")
            added = entry.get("archiviato_il", "")
            meta = f" `{dom}`" if dom else ""
            if added:
                meta += f" · {added}"
            lines.append(f"- [{url}]({url}){meta}")
            if ctx:
                lines.append(f"  - Contesto: {ctx}")
        lines.append("")
        _atomic_write_text(md_path, "\n".join(lines))
        written.append(md_path)
    return written


def archivia_link(
    link_classificati: list[dict[str, Any]],
    file_output: str | Path = DEFAULT_ARCHIVE_PATH,
    *,
    write_markdown: bool = True,
    merge_existing: bool = True,
) -> dict[str, list[dict[str, Any]]]:
    """
    Archivia i link classificati per tipologia in formato JSON (con merge atomico senza duplicati)
    e opzionalmente aggiorna i file Markdown per categoria nella stessa cartella.
    """
    with _ARCHIVE_LOCK:
        return _archivia_link_locked(
            link_classificati,
            file_output=file_output,
            write_markdown=write_markdown,
            merge_existing=merge_existing,
        )


def _archivia_link_locked(
    link_classificati: list[dict[str, Any]],
    file_output: str | Path = DEFAULT_ARCHIVE_PATH,
    *,
    write_markdown: bool = True,
    merge_existing: bool = True,
) -> dict[str, list[dict[str, Any]]]:
    out_path = Path(file_output)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    archivio: dict[str, list[dict[str, Any]]] = {}
    if merge_existing and out_path.exists():
        try:
            loaded = json.loads(out_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                for k, v in loaded.items():
                    if isinstance(v, list):
                        archivio[str(k)] = list(v)
        except Exception:
            archivio = {}

    existing_urls: set[str] = {
        str(item.get("url", "")).strip()
        for entries in archivio.values()
        for item in entries
        if isinstance(item, dict) and item.get("url")
    }

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    for entry in link_classificati:
        url = str(entry.get("url", "")).strip()
        if not url or url in existing_urls:
            continue
        cat = str(entry.get("categoria") or "Da classificare (Generico)").strip()
        archivio.setdefault(cat, [])
        record: dict[str, Any] = {
            "url": url,
            "dominio": entry.get("dominio", ""),
            "contesto": entry.get("contesto_messaggio", entry.get("contesto", "")),
            "metodo": entry.get("metodo", "fallback"),
            "archiviato_il": now_str,
        }
        if entry.get("data"):
            record["data_messaggio"] = entry["data"]
        if entry.get("mittente"):
            record["mittente"] = entry["mittente"]
        archivio[cat].append(record)
        existing_urls.add(url)

    _atomic_write_text(out_path, json.dumps(archivio, indent=2, ensure_ascii=False))
    if write_markdown:
        _sync_markdown_vault(archivio, out_path.parent)
    return archivio


def processa_chat_whatsapp(
    percorso_file: str | Path,
    *,
    file_output: str | Path = DEFAULT_ARCHIVE_PATH,
    llm_callback: Callable[[str], str] | None = None,
    use_ai: bool = True,
    write_markdown: bool = True,
    merge_existing: bool = True,
) -> dict[str, Any]:
    """Pipeline completa end-to-end: lettura -> estrazione -> classificazione -> archiviazione."""
    out_path = Path(file_output)
    prev_count = 0
    if merge_existing and out_path.exists():
        try:
            prev_data = json.loads(out_path.read_text(encoding="utf-8"))
            if isinstance(prev_data, dict):
                prev_count = sum(len(v) for v in prev_data.values() if isinstance(v, list))
        except Exception:
            prev_count = 0

    testo = leggi_chat(percorso_file)
    estratti = estrai_link_con_contesto(testo)
    if not estratti:
        return {
            "ok": True,
            "totale_trovati": 0,
            "unici_nella_chat": 0,
            "nuovi_archiviati": 0,
            "duplicati_saltati": 0,
            "categorie": {},
            "percorso_archivio": str(out_path),
            "archivio": {},
        }

    classificati = classifica_tutti(estratti, llm_callback=llm_callback, use_ai=use_ai)
    archivio = archivia_link(
        classificati,
        file_output=out_path,
        write_markdown=write_markdown,
        merge_existing=merge_existing,
    )

    total_after = sum(len(v) for v in archivio.values())
    nuovi_archiviati = max(0, total_after - prev_count) if merge_existing else total_after
    duplicati_saltati = max(0, len(estratti) - nuovi_archiviati)
    categorie_nuove: dict[str, int] = {}
    for item in classificati:
        c = item["categoria"]
        categorie_nuove[c] = categorie_nuove.get(c, 0) + 1

    return {
        "ok": True,
        "totale_trovati": len(estratti),
        "unici_nella_chat": len(classificati),
        "nuovi_archiviati": nuovi_archiviati,
        "duplicati_saltati": duplicati_saltati,
        "categorie": categorie_nuove,
        "totale_archivio": total_after,
        "percorso_archivio": str(out_path),
        "archivio": archivio,
    }


def leggi_archivio_link(
    categoria: str = "",
    query: str = "",
    file_output: str | Path = DEFAULT_ARCHIVE_PATH,
) -> str:
    """Consulta l'archivio link per categoria o parola chiave."""
    out_path = Path(file_output)
    if not out_path.exists():
        return "L'archivio link e ancora vuoto. Carica un file .zip o .txt di una chat WhatsApp per iniziare."

    try:
        archivio = json.loads(out_path.read_text(encoding="utf-8"))
        if not isinstance(archivio, dict) or not archivio:
            return "L'archivio link e vuoto."
    except Exception as exc:
        return f"Errore nella lettura dell'archivio link: {exc}"

    cat_filter = (categoria or "").strip().lower()
    q_filter = (query or "").strip().lower()

    if not cat_filter and not q_filter:
        totale = sum(len(v) for v in archivio.values() if isinstance(v, list))
        righe = [f"Archivio link ({totale} link totali in {len(archivio)} categorie):"]
        for cat, items in sorted(archivio.items(), key=lambda kv: -len(kv[1])):
            righe.append(f"- {cat}: {len(items)} link")
        righe.append(f"\nPercorso: {out_path}")
        return "\n".join(righe)

    matches: list[tuple[str, dict[str, Any]]] = []
    for cat, items in archivio.items():
        if cat_filter and cat_filter not in cat.lower():
            continue
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            if q_filter:
                haystack = " ".join(
                    str(item.get(k, "")) for k in ("url", "dominio", "contesto", "mittente")
                ).lower()
                if q_filter not in haystack and q_filter not in cat.lower():
                    continue
            matches.append((cat, item))

    if not matches:
        criterio = f"categoria='{categoria}'" if categoria else f"query='{query}'"
        return f"Nessun link trovato nell'archivio per {criterio}."

    righe = [f"Trovati {len(matches)} link nell'archivio:"]
    for cat, item in matches[:30]:
        righe.append(f"- [{cat}] {item.get('url', '')} ({item.get('dominio', '')})")
        ctx = str(item.get("contesto", "")).strip()
        if ctx:
            righe.append(f"  {ctx[:140]}")
    if len(matches) > 30:
        righe.append(f"... e altri {len(matches) - 30} link in {out_path}")
    return "\n".join(righe)


def whatsapp_link_archiver(parameters: dict, player=None, speak=None) -> str:
    """Handler del tool Octavia per estrarre, smistare e consultare i link delle chat WhatsApp."""
    params = parameters or {}
    action = str(params.get("action") or "extract").strip().lower()
    output_override = str(params.get("output_path") or "").strip()
    if output_override:
        cand_out = Path(output_override).resolve()
        safe_roots = (
            DEFAULT_LINKS_DIR.resolve(),
            (BASE_DIR / "memory").resolve(),
            Path(tempfile.gettempdir()).resolve(),
        )
        if not any(cand_out.is_relative_to(r) for r in safe_roots):
            return "Errore sicurezza: percorso di salvataggio archivio non consentito."
        target_output = cand_out
    else:
        target_output = DEFAULT_ARCHIVE_PATH

    if action in ("list", "show", "view", "mostra", "elenca"):
        res = leggi_archivio_link(
            categoria=str(params.get("category") or ""),
            query=str(params.get("query") or ""),
            file_output=target_output,
        )
        if player and hasattr(player, "show_content"):
            player.show_content("ARCHIVIO LINK WHATSAPP", res)
        return res

    if action in ("search", "find", "cerca"):
        res = leggi_archivio_link(
            categoria=str(params.get("category") or ""),
            query=str(params.get("query") or ""),
            file_output=target_output,
        )
        if player and hasattr(player, "show_content"):
            player.show_content("RICERCA LINK ARCHIVIATI", res)
        return res

    file_path = str(params.get("file_path") or "").strip()
    if not file_path:
        return (
            "Nessun file specificato. Trascina prima il file .zip o .txt della chat WhatsApp "
            "nel riquadro CARICAMENTO FILE oppure indica il percorso."
        )

    use_ai = params.get("use_ai", True)
    if isinstance(use_ai, str):
        use_ai = use_ai.strip().lower() not in ("false", "0", "no")

    try:
        report = processa_chat_whatsapp(
            file_path,
            file_output=target_output,
            use_ai=bool(use_ai),
            write_markdown=True,
            merge_existing=True,
        )
    except FileNotFoundError as exc:
        return f"Errore: {exc}"
    except ValueError as exc:
        return f"Impossibile elaborare la chat: {exc}"
    except Exception as exc:
        return f"Errore imprevisto durante l'estrazione dei link: {exc}"

    if report["totale_trovati"] == 0:
        return f"Ho letto '{Path(file_path).name}', ma non ho trovato alcun link valido nella chat."

    cat_lines = [
        f"- {cat}: {count}"
        for cat, count in sorted(report["categorie"].items(), key=lambda kv: -kv[1])
    ]
    summary = (
        f"Smistamento completato per '{Path(file_path).name}':\n"
        f"• Link trovati nella chat: {report['totale_trovati']} "
        f"({report['unici_nella_chat']} unici)\n"
        f"• Nuovi link archiviati: {report['nuovi_archiviati']} "
        f"(duplicati saltati: {report['duplicati_saltati']})\n"
        f"• Totale nell'archivio: {report['totale_archivio']}\n\n"
        f"Suddivisione per categoria:\n" + "\n".join(cat_lines) + "\n\n"
        f"Salvato in: memory/vault/links/ (JSON + file Markdown per categoria)."
    )

    if player:
        if hasattr(player, "write_log"):
            player.write_log(
                f"OCTAVIA [WhatsApp Links]: {report['nuovi_archiviati']} nuovi link "
                f"archiviati in {len(report['categorie'])} categorie"
            )
        if hasattr(player, "show_content"):
            player.show_content("SMISTAMENTO LINK WHATSAPP", summary)

    return summary


# ── Dichiarazione Tool (rilevato automaticamente da core/action_loader.py) ──────────────
TOOL = {
    "name": "whatsapp_link_archiver",
    "description": (
        "Estrae, pulisce, classifica per categoria (Video, Social, Shopping, Sviluppo & Codice, "
        "Documentazione & Studio, Musica & Podcast, Luoghi & Mappe, ecc. + AI per domini generici) "
        "e archivia senza duplicati tutti i link contenuti in una chat WhatsApp esportata (.zip o .txt), "
        "salvando sia l'archivio JSON sia i file Markdown nel Vault (memory/vault/links/). "
        "Chiamalo quando l'utente dice 'smista i link', 'estrai e archivia i link', "
        "'dividi i link di questa chat WhatsApp', 'salva i link dello zip', oppure quando chiede "
        "di vedere o cercare i link gia archiviati ('mostrami i link archiviati', 'che link ho in Video'). "
        "Se il file e gia stato caricato nel riquadro CARICAMENTO FILE, lascia file_path vuoto."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "'extract' (default: estrae e archivia i link dal file .zip/.txt), 'list' (mostra categorie o link archiviati), 'search' (cerca nei link salvati).",
            },
            "file_path": {
                "type": "STRING",
                "description": "Percorso del file .zip o .txt della chat WhatsApp. Lascia vuoto per usare il file caricato nel riquadro CARICAMENTO FILE.",
            },
            "category": {
                "type": "STRING",
                "description": "Filtro opzionale per categoria quando action='list' o 'search' (es. 'Video', 'Shopping', 'Sviluppo & Codice').",
            },
            "query": {
                "type": "STRING",
                "description": "Parola chiave opzionale per cercare link salvati quando action='search' o 'list'.",
            },
            "use_ai": {
                "type": "BOOLEAN",
                "description": "Se true (default), usa l'AI per classificare i domini non presenti nelle regole note.",
            },
        },
        "required": [],
    },
    "handler": whatsapp_link_archiver,
    "inject_current_file": "file_path",
    "inject_current_file_skip_actions": ("list", "show", "view", "mostra", "elenca", "search", "find", "cerca"),
}

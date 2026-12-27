"""
Cattura schermo e webcam per la visione di Octavia.

Fornisce i due punti di ingresso di acquisizione utilizzati da main.py — `_capture_screen()` e
`_capture_camera()` — oltre ai relativi helper (compressione, rilevamento automatico videocamera,
accesso alla configurazione). main.py cattura un fotogramma su richiesta, quindi lo inietta nella
sessione principale di Gemini Live; non vi è alcuna sessione di visione separata qui.
"""
from __future__ import annotations

import io
import json
import platform
import re
import sys
from pathlib import Path
from typing import Any, Callable, Optional

from core.logger import get_logger

logger = get_logger("octavia.core")

_CV2 = None
_MSS = None
_PIL = None
cv2  = None
mss  = None

def _get_pil() -> bool:
    global _PIL
    if _PIL is None:
        try:
            import PIL.Image
            _PIL = True
        except ImportError:
            _PIL = False
    return _PIL

def _get_cv2():
    global cv2, _CV2
    if _CV2 is None:
        try:
            import cv2 as _c
            cv2 = _c
            _CV2 = True
        except ImportError:
            _CV2 = False
    return cv2

def _get_mss():
    global mss, _MSS
    if _MSS is None:
        try:
            import mss as _m
            mss = _m
            _MSS = True
        except ImportError:
            _MSS = False
    return mss


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


_BASE        = _base_dir()
_CONFIG_PATH = _BASE / "config" / "api_keys.json"


def _load_config() -> dict:
    try:
        return json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_config_key(key: str, value) -> None:
    try:
        from memory.config_manager import update_config_atomic
        update_config_atomic({key: value})
    except Exception as e:
        print(f"[Vision] ⚠️  Could not save config key '{key}': {e}")


def _get_os() -> str:
    return _load_config().get("os_system", "windows").lower()


_IMG_MAX_W = 1280
_IMG_MAX_H = 720
_JPEG_Q    = 82


def _compress(img_bytes: bytes, source_format: str = "PNG") -> tuple[bytes, str]:
    if not _get_pil():
        return img_bytes, f"image/{source_format.lower()}"

    try:
        import PIL.Image
        img = PIL.Image.open(io.BytesIO(img_bytes)).convert("RGB")
        img.thumbnail((_IMG_MAX_W, _IMG_MAX_H), PIL.Image.BILINEAR)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=_JPEG_Q, optimize=False)
        return buf.getvalue(), "image/jpeg"
    except Exception as e:
        print(f"[Vision] ⚠️  Image compress failed: {e}")
        return img_bytes, f"image/{source_format.lower()}"


def _capture_screen() -> tuple[bytes, str]:
    m = _get_mss()
    if not m:
        raise RuntimeError("mss is not installed. Run: pip install mss")

    with m.mss() as sct:
        monitors = sct.monitors          # [0] = tutti combinati, [1..n] = schermi reali
        target   = monitors[1] if len(monitors) > 1 else monitors[0]
        shot     = sct.grab(target)
        import mss.tools
        png      = mss.tools.to_png(shot.rgb, shot.size)

    return _compress(png, "PNG")


def _cv2_backend() -> int:
    """Return the best OpenCV camera backend for the current OS."""
    c = _get_cv2()
    if not c:
        return 0
    os_name = _get_os()
    if os_name == "windows":
        return c.CAP_DSHOW
    if os_name == "mac":
        return c.CAP_AVFOUNDATION
    return c.CAP_ANY


def _probe_camera(index: int, backend: int, warmup: int = 5) -> bool:
    c = _get_cv2()
    if not c:
        return False
    cap = c.VideoCapture(index, backend)
    if not cap.isOpened():
        cap.release()
        return False
    try:
        for _ in range(warmup):
            cap.read()
        ret, frame = cap.read()
        if not ret or frame is None:
            return False
        return bool(frame.mean() > 8)
    finally:
        cap.release()


def _detect_camera_index() -> int:

    backend = _cv2_backend()
    print("[Vision] 🔍 Auto-detecting camera...")
    for idx in range(6):
        if _probe_camera(idx, backend):
            print(f"[Vision] ✅ Camera found at index {idx}")
            _save_config_key("camera_index", idx)
            return idx
        print(f"[Vision] ⚠️  Camera index {idx}: no usable frame")

    print("[Vision] ⚠️  No camera found — defaulting to index 0")
    _save_config_key("camera_index", 0)
    return 0


def _get_camera_index() -> int:
    cfg = _load_config()
    if "camera_index" in cfg:
        return int(cfg["camera_index"])
    return _detect_camera_index()


def _capture_camera() -> tuple[bytes, str]:
    c = _get_cv2()
    if not c:
        raise RuntimeError("OpenCV (cv2) is not installed. Run: pip install opencv-python")

    index   = _get_camera_index()
    backend = _cv2_backend()
    cap     = c.VideoCapture(index, backend)

    if not cap.isOpened():
        raise RuntimeError(f"Camera index {index} could not be opened.")

    try:
        for _ in range(10):
            cap.read()

        ret, frame = cap.read()
    finally:
        cap.release()

    if not ret or frame is None:
        raise RuntimeError("Camera returned no frame.")

    if _get_pil():
        import PIL.Image
        rgb = c.cvtColor(frame, c.COLOR_BGR2RGB)
        img = PIL.Image.fromarray(rgb)
        img.thumbnail((_IMG_MAX_W, _IMG_MAX_H), PIL.Image.BILINEAR)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=_JPEG_Q)
        return buf.getvalue(), "image/jpeg"

    _, buf = c.imencode(".jpg", frame, [c.IMWRITE_JPEG_QUALITY, _JPEG_Q])
    return buf.tobytes(), "image/jpeg"


# ── Active Vision & Screen Context (Fase 3.2) ───────────────────────────────

_CODE_PROCESSES = frozenset({
    "code.exe",
    "code - insiders.exe",
    "cursor.exe",
    "windowsterminal.exe",
    "wt.exe",
    "cmd.exe",
    "powershell.exe",
    "pwsh.exe",
    "pycharm64.exe",
    "pycharm.exe",
    "idea64.exe",
    "devenv.exe",
    "alacritty.exe",
    "wezterm-gui.exe",
    "mintty.exe",
    "bash.exe",
    "conhost.exe",
})

_CODE_TITLE_HINTS = (
    "visual studio code",
    "windows powershell",
    "powershell",
    "command prompt",
    "prompt dei comandi",
    "windows terminal",
    "pycharm",
    "intellij",
    "traceback",
    "cursor",
    ".py ",
    ".py -",
    ".js ",
    ".ts ",
    ".cpp ",
    ".rs ",
)

_PDF_AND_STUDY_PROCESSES = frozenset({
    "acrobat.exe",
    "acrord32.exe",
    "foxitpdfreader.exe",
    "foxitreader.exe",
    "sumatrapdf.exe",
    "zotero.exe",
    "mendeley.exe",
    "obsidian.exe",
    "anki.exe",
    "evince",
    "okular",
})

_BROWSER_PROCESSES = frozenset({
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "brave.exe",
    "opera.exe",
    "vivaldi.exe",
    "arc.exe",
})

_STUDY_TITLE_HINTS = (
    ".pdf",
    "pdf",
    "arxiv",
    "pubmed",
    "ncbi",
    "scholar",
    "doi",
    "wikipedia",
    "nature",
    "science",
    "journal",
    "paper",
    "dispensa",
    "lezione",
    "appunti",
    "slide",
    "biologia",
    "biochimica",
    "chimica",
    "genetica",
    "universit",
    "esame",
    "corso",
    "prism",
    "flashcard",
)


def _get_process_name_for_window(win: Any) -> tuple[str, int]:
    """Rileva nome processo e PID associati a una finestra pygetwindow (best-effort su Windows)."""
    if win is None:
        return "", 0
    if platform.system() != "Windows":
        return "", 0
    try:
        import ctypes
        import psutil

        hwnd = getattr(win, "_hWnd", None)
        if not hwnd:
            hwnd = ctypes.windll.user32.GetForegroundWindow()
        if not hwnd:
            return "", 0

        pid = ctypes.c_ulong(0)
        ctypes.windll.user32.GetWindowThreadProcessId(int(hwnd), ctypes.byref(pid))
        pid_val = int(pid.value)
        if pid_val <= 0:
            return "", 0
        proc = psutil.Process(pid_val)
        return str(proc.name() or ""), pid_val
    except Exception:
        return "", 0


def capture_active_window() -> tuple[bytes, str, dict[str, Any]]:
    """
    Rileva la finestra attiva in primo piano tramite `pygetwindow` (titolo, processo e coordinate)
    e cattura lo screenshot mirato esclusivamente di quell'area.
    Ripiega automaticamente sullo schermo intero se la finestra è minimizzata o non rilevabile.
    """
    meta: dict[str, Any] = {
        "title": "",
        "process_name": "",
        "pid": 0,
        "bbox": None,
        "fallback_fullscreen": True,
    }

    try:
        import pygetwindow as gw

        win = gw.getActiveWindow()
    except Exception as exc:
        logger.debug("pygetwindow non disponibile per capture_active_window: %s", exc)
        win = None

    if win is not None:
        title = str(getattr(win, "title", "") or "").strip()
        proc_name, pid = _get_process_name_for_window(win)
        is_min = bool(getattr(win, "isMinimized", False))
        left = int(getattr(win, "left", 0) or 0)
        top = int(getattr(win, "top", 0) or 0)
        width = int(getattr(win, "width", 0) or 0)
        height = int(getattr(win, "height", 0) or 0)

        meta.update({
            "title": title,
            "process_name": proc_name,
            "pid": pid,
            "bbox": {"left": left, "top": top, "width": width, "height": height},
        })

        if not is_min and width >= 80 and height >= 80:
            m = _get_mss()
            if m:
                try:
                    with m.mss() as sct:
                        virtual = sct.monitors[0]
                        v_left = int(virtual["left"])
                        v_top = int(virtual["top"])
                        v_right = v_left + int(virtual["width"])
                        v_bottom = v_top + int(virtual["height"])

                        c_left = max(v_left, left)
                        c_top = max(v_top, top)
                        c_right = min(v_right, left + width)
                        c_bottom = min(v_bottom, top + height)

                        c_w = c_right - c_left
                        c_h = c_bottom - c_top
                        if c_w >= 80 and c_h >= 80:
                            region = {
                                "left": c_left,
                                "top": c_top,
                                "width": c_w,
                                "height": c_h,
                            }
                            shot = sct.grab(region)
                            import mss.tools

                            png = mss.tools.to_png(shot.rgb, shot.size)
                            img_bytes, mime = _compress(png, "PNG")
                            meta["bbox"] = region
                            meta["fallback_fullscreen"] = False
                            return img_bytes, mime, meta
                except Exception as exc:
                    logger.warning("Cattura mirata finestra '%s' fallita, fallback fullscreen: %s", title, exc)

    img_bytes, mime = _capture_screen()
    meta["fallback_fullscreen"] = True
    return img_bytes, mime, meta


def detect_window_context(title: str = "", process_name: str = "", mode: str = "auto") -> str:
    """
    Determina la modalità di analisi contestuale ('code', 'study' o 'general')
    in base a `mode` esplicito oppure a processo e titolo della finestra attiva.
    """
    m = str(mode or "auto").strip().lower()
    if m in ("code", "ide", "terminal", "debug"):
        return "code"
    if m in ("study", "pdf", "academic", "prism"):
        return "study"
    if m in ("general", "generic", "screen"):
        return "general"

    proc_low = str(process_name or "").strip().lower()
    title_low = str(title or "").strip().lower()

    if proc_low in _CODE_PROCESSES or any(h in title_low for h in _CODE_TITLE_HINTS):
        return "code"

    if proc_low in _PDF_AND_STUDY_PROCESSES:
        return "study"

    if ".pdf" in title_low or any(h in title_low for h in _STUDY_TITLE_HINTS):
        if not proc_low or proc_low in _BROWSER_PROCESSES or ".pdf" in title_low:
            return "study"

    return "general"


def build_screen_context_prompt(
    context_kind: str,
    window_meta: Optional[dict[str, Any]] = None,
    custom_question: str = "",
) -> str:
    """Costruisce il prompt multimodale mirato al contesto rilevato della finestra attiva."""
    meta = window_meta or {}
    title = str(meta.get("title") or "sconosciuta")
    proc = str(meta.get("process_name") or "sconosciuto")
    question = str(custom_question or "").strip()

    header = f"Finestra attiva: '{title}' (processo: {proc})."

    if context_kind == "code":
        body = (
            "Contesto rilevato: IDE / Terminale di sviluppo. "
            "Analizza lo screenshot cercando eventuali traceback, errori di sintassi, bug logici o codice evidenziato. "
            "1) Indica in 1-2 frasi la causa radice esatta dell'errore o cosa fa il codice. "
            "2) Fornisci subito una fix concisa, completa e pronta da copiare in un singolo blocco markdown ```...```."
        )
    elif context_kind == "study":
        body = (
            "Contesto rilevato: materiale didattico/scientifico (PDF o pagina di studio). "
            "1) Riassumi in modo rigoroso i concetti chiave visibili nella pagina. "
            "2) Traduci o chiarisci eventuali termini tecnici/scientifici complessi. "
            "3) Estrai 2-3 punti d'esame sintetici (concetto -> domanda/risposta breve) compatibili con Prism Study."
        )
    else:
        body = (
            "Contesto rilevato: schermata generica. "
            "Descrivi e rispondi in modo conciso e operativo a ciò che è visibile nella finestra attiva."
        )

    parts = [header, body, "Rispondi in italiano con stile asciutto e ad alto segnale."]
    if question:
        parts.append(f"Richiesta specifica dell'utente: {question}")
    return "\n".join(parts)


def _extract_first_code_block(text: str) -> str:
    """Estrae il contenuto del primo blocco di codice markdown ```...``` (per copia rapida negli appunti)."""
    if not text:
        return ""
    match = re.search(r"```(?:[a-zA-Z0-9_+-]+)?\s*\n(.*?)```", text, flags=re.DOTALL)
    if match:
        return match.group(1).strip()
    return ""


def _copy_to_clipboard_best_effort(content: str) -> bool:
    if not content:
        return False
    try:
        import pyperclip

        pyperclip.copy(content)
        return True
    except Exception:
        return False


def analyze_screen_context(
    mode: str = "auto",
    custom_question: str = "",
    *,
    copy_fix_to_clipboard: bool = True,
    capture_fn: Optional[Callable[[], tuple[bytes, str, dict[str, Any]]]] = None,
    model_call_fn: Optional[Callable[[list[Any]], str]] = None,
) -> dict[str, Any]:
    """
    Cattura la finestra attiva, rileva automaticamente il contesto (IDE/terminale, PDF/studio
    o generico) e invia immagine + prompt mirato al pipeline multimodale Gemini.
    """
    cap = capture_fn or capture_active_window
    img_bytes, mime_type, window_meta = cap()

    context_kind = detect_window_context(
        title=str(window_meta.get("title", "")),
        process_name=str(window_meta.get("process_name", "")),
        mode=mode,
    )
    prompt = build_screen_context_prompt(context_kind, window_meta, custom_question=custom_question)

    try:
        from google.genai import types as gtypes

        img_part: Any = gtypes.Part.from_bytes(data=img_bytes, mime_type=mime_type)
    except Exception:
        img_part = {"inline_data": {"mime_type": mime_type, "data": img_bytes}}

    contents = [img_part, prompt]

    if model_call_fn is not None:
        analysis = str(model_call_fn(contents) or "").strip()
    else:
        from core import gemini

        analysis = gemini.text(contents, tier=gemini.SMART, timeout_ms=25_000).strip()

    copied_fix = ""
    if context_kind == "code" and copy_fix_to_clipboard and analysis:
        snippet = _extract_first_code_block(analysis)
        if snippet and _copy_to_clipboard_best_effort(snippet):
            copied_fix = snippet

    if not analysis:
        return {
            "ok": False,
            "context": context_kind,
            "window": window_meta,
            "analysis": "Non sono riuscita ad analizzare la finestra attiva in questo momento.",
            "copied_fix": "",
        }

    return {
        "ok": True,
        "context": context_kind,
        "window": window_meta,
        "analysis": analysis,
        "copied_fix": copied_fix,
    }


def format_screen_context_result(res: dict[str, Any]) -> str:
    """Formatta l'esito di `analyze_screen_context` in testo pronto per UI/voce."""
    ctx = str(res.get("context", "general")).upper()
    win_title = str((res.get("window") or {}).get("title") or "Schermo")
    analysis = str(res.get("analysis") or "").strip()
    copied = bool(res.get("copied_fix"))
    suffix = "\n\n(Fix copiata negli appunti.)" if copied else ""
    return f"[ACTIVE VISION · {ctx} · {win_title}]\n{analysis}{suffix}"



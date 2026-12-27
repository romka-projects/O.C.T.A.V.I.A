"""
Tema, palette di colori e costanti di base per l'interfaccia utente di Octavia.
"""
from __future__ import annotations
import json
import math
import os
import platform
import random
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

if platform.system() == "Windows":
    _WIN_HIDE: dict = {"creationflags": subprocess.CREATE_NO_WINDOW}
else:
    _WIN_HIDE: dict = {}

# Il backend video di Qt stampa sulla console il banner del flusso ffmpeg — codec, bitrate,
# l'intero URL firmato di googlevideo — per ogni flusso che apre. Si tratta di
# due schermate per video, sembra un errore per chiunque legga i log,
# e inserisce un URL contenente l'indirizzo IP dell'utente in un terminale che le persone
# incollano nelle segnalazioni di bug. Viene silenziato qui, prima che Qt inizializzi il logging.
# Un'impostazione esplicita definita dall'utente viene mantenuta intatta.
os.environ.setdefault("QT_LOGGING_RULES", "qt.multimedia.*=false")

from PyQt6.QtCore import (
    QEasingCurve, QLineF, QMimeData, QObject, QParallelAnimationGroup, QPointF,
    QPoint, QPropertyAnimation, QRect, QRectF, QSize, QSizeF, Qt, QTimer,
    QUrl, pyqtSignal,
)
from PyQt6.QtGui import (
    QBrush, QColor, QConicalGradient, QDragEnterEvent, QDropEvent, QFont,
    QFontDatabase, QKeySequence, QLinearGradient, QPainter, QPainterPath,
    QPen, QPixmap, QRadialGradient, QShortcut,
)
# Riproduzione video per l'HUD. Fa parte di PyQt6, quindi non richiede nuove dipendenze —
# ma i plugin multimediali sono un componente separato dell'installazione di Qt e possono essere
# assenti su un sistema ridotto al minimo, quindi un errore qui disabilita una singola funzionalità
# piuttosto che impedire l'avvio di Octavia.
try:
    from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
    from PyQt6.QtMultimediaWidgets import QGraphicsVideoItem
    HAVE_VIDEO = True
except Exception as _e:            # noqa: BLE001 - segnalato, mai fatale
    QAudioOutput = QMediaPlayer = QGraphicsVideoItem = None
    HAVE_VIDEO = False
    print(f"[Video] playback unavailable ({_e}) — the HUD will not show video.")

from PyQt6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QPushButton, QScrollArea, QSizePolicy, QSplitter,
    QGraphicsScene, QGraphicsView,
    QStackedWidget, QTextEdit, QVBoxLayout, QWidget, QProgressBar,
)



def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

BASE_DIR   = _base_dir()
CONFIG_DIR = BASE_DIR / "config"
API_FILE   = CONFIG_DIR / "api_keys.json"


from memory.config_manager import save_json_atomic, load_api_keys


def _read_full_config() -> dict:
    """Legge il dizionario di configurazione api_keys.json tramite config_manager."""
    return load_api_keys()

# Unica fonte di verità per il nome della release — il titolo della finestra, il badge
# nell'intestazione e il readme non devono più essere discordanti.
APP_VERSION  = "MARK LV"
APP_PROTOCOL = APP_VERSION.split()[-1]

_DEFAULT_W, _DEFAULT_H = 980, 700
_MIN_W,     _MIN_H     = 820, 580
_LEFT_W  = 200
_RIGHT_W = 340

_OS = platform.system()  # "Windows" | "Darwin" | "Linux"


class C:
    BG        = "#00060a"
    PANEL     = "#010d14"
    PANEL2    = "#010f18"
    BORDER    = "#0d3347"
    BORDER_B  = "#1a5c7a"
    BORDER_A  = "#0f4060"
    PRI       = "#00d4ff"
    PRI_DIM   = "#007a99"
    PRI_GHO   = "#001f2e"
    ACC       = "#ff6b00"
    ACC2      = "#ffcc00"
    GREEN     = "#00ff88"
    GREEN_D   = "#00aa55"
    RED       = "#ff3355"
    MUTED_C   = "#ff3366"
    TEXT      = "#8ffcff"
    TEXT_DIM  = "#3a8a9a"
    TEXT_MED  = "#5ab8cc"
    WHITE     = "#d8f8ff"
    TEXT_ON_DARK = "#d8f8ff"
    DARK      = "#000d14"
    BAR_BG    = "#011520"

    # Palette dual-accent centralizzata (Struttura Ciano + Telemetria/Core Ambra)
    CYAN_STRUCT       = "#00e5ff"
    CYAN_BORDER       = "rgba(0, 229, 255, 68)"
    CYAN_BORDER_HOVER = "rgba(0, 229, 255, 170)"
    CYAN_MUTED        = "#9fb6c3"
    AMBER_CORE        = "#ff8c00"
    AMBER_BRIGHT      = "#ffa500"
    AMBER_SOFT        = "rgba(255, 165, 0, 175)"
    AMBER_GLOW        = "rgba(255, 140, 0, 42)"
    AMBER_BORDER      = "rgba(255, 140, 0, 165)"
    EMBER_RED         = "#ff1e00"

    # Alias di compatibilità stile unificato
    BACKGROUND = "#00060a"
    PRIMARY    = "#00d4ff"
    CARD       = "#010f18"
    CARD_ALT   = "#010f18"
    HOVER      = "#001f2e"
    TEXT_MUTED = "#3a8a9a"
    FONT_FAMILY = "Courier New"

    @staticmethod
    def font(size: int = 9, weight: str = "normal") -> QFont:
        from PyQt6.QtGui import QFont
        w = QFont.Weight.Bold if str(weight).lower() in ("bold", "700") else QFont.Weight.Normal
        return QFont("Courier New", size, w)


# Chiavi legate al colore di accento — i colori di stato (ACC, GREEN, RED…) rimangono fissi
_HUE_LINKED = (
    "BG", "PANEL", "PANEL2", "BORDER", "BORDER_B", "BORDER_A",
    "PRI", "PRI_DIM", "PRI_GHO", "TEXT", "TEXT_DIM", "TEXT_MED",
    "WHITE", "DARK", "BAR_BG",
)
_ALIAS_TO_BASE: dict[str, str] = {
    "BACKGROUND":   "BG",
    "PRIMARY":      "PRI",
    "CARD":         "PANEL",
    "CARD_ALT":     "PANEL",
    "HOVER":        "PANEL2",
    "TEXT_MUTED":   "TEXT_DIM",
    "TEXT_ON_DARK": "WHITE",
}
_PALETTE_DEFAULTS: dict[str, str] = {k: getattr(C, k) for k in _HUE_LINKED}

DEFAULT_UI_COLOR = _PALETTE_DEFAULTS["PRI"]

# Dizionario di tema centralizzato dual-accent (Struttura Ciano + Accenti Ambra/Telemetria)
HUD_THEME: dict[str, str] = {
    "cyan_struct":       C.CYAN_STRUCT,
    "cyan_border":       C.CYAN_BORDER,
    "cyan_border_hover": C.CYAN_BORDER_HOVER,
    "cyan_muted":        C.CYAN_MUTED,
    "amber_core":        C.AMBER_CORE,
    "amber_bright":      C.AMBER_BRIGHT,
    "amber_soft":        C.AMBER_SOFT,
    "amber_glow":        C.AMBER_GLOW,
    "amber_border":      C.AMBER_BORDER,
    "ember_red":         C.EMBER_RED,
    "surface_dark":      "rgba(6, 13, 21, 215)",
    "surface_card":      "rgba(9, 18, 28, 200)",
    "surface_input":     "rgba(4, 11, 18, 225)",
    "text_bright":       "#f2f7fa",
}


def apply_ui_accent(accent_hex: str) -> bool:
    """
    Ricalcola l'intera palette della famiglia teal a partire dal colore di accento scelto
    (spostamento di tonalità — i rapporti di luminosità/saturazione vengono preservati, il design rimane intatto).
    Sincronizza anche gli alias (`PRIMARY`, `CARD`, `HOVER`, ecc.) così tutti i pannelli seguono il tema.
    """
    import colorsys

    accent_hex = (accent_hex or "").strip().lower()
    if not (accent_hex.startswith("#") and len(accent_hex) == 7):
        return False
    try:
        int(accent_hex[1:], 16)
    except ValueError:
        return False

    def _hsv(h: str) -> tuple[float, float, float]:
        r = int(h[1:3], 16) / 255
        g = int(h[3:5], 16) / 255
        b = int(h[5:7], 16) / 255
        return colorsys.rgb_to_hsv(r, g, b)

    base_h            = _hsv(_PALETTE_DEFAULTS["PRI"])[0]
    acc_h, acc_s, _av = _hsv(accent_hex)
    dh   = acc_h - base_h
    grey = acc_s < 0.08   # accento quasi grigio → l'intero tema viene desaturato

    for key, hex0 in _PALETTE_DEFAULTS.items():
        h, s, v = _hsv(hex0)
        if grey:
            s *= 0.15
        r, g, b = colorsys.hsv_to_rgb((h + dh) % 1.0, s, v)
        setattr(C, key, "#{:02x}{:02x}{:02x}".format(
            int(r * 255 + 0.5), int(g * 255 + 0.5), int(b * 255 + 0.5)))

    for alias_key, base_key in _ALIAS_TO_BASE.items():
        setattr(C, alias_key, getattr(C, base_key))
    return True


def current_palette() -> dict[str, str]:
    """Un'istantanea di tutti i colori legati all'accento (inclusi alias) attualmente definiti nella classe C."""
    snap = {k: getattr(C, k) for k in _HUE_LINKED}
    for alias_key in _ALIAS_TO_BASE:
        snap[alias_key] = getattr(C, alias_key)
    return snap


def build_app_stylesheet() -> str:
    """Genera il foglio di stile QSS globale coerente con i token dual-accent della classe `C`."""
    return (
        f"QToolTip {{ background-color: #060f19; color: #f2f7fa; "
        f"border: 1px solid {C.CYAN_BORDER_HOVER}; border-left: 2px solid {C.AMBER_CORE}; "
        f"border-radius: 0px; padding: 4px 7px; font-family: '{C.FONT_FAMILY}'; font-size: 8pt; }}\n"
        f"QMenu {{ background-color: #060f19; color: #d8f8ff; "
        f"border: 1px solid {C.CYAN_BORDER_HOVER}; padding: 4px; font-family: '{C.FONT_FAMILY}'; }}\n"
        f"QMenu::item {{ padding: 5px 14px; border-radius: 0px; }}\n"
        f"QMenu::item:selected {{ background-color: rgba(54, 28, 9, 220); color: #fff4e0; border-left: 2px solid {C.AMBER_CORE}; }}\n"
        f"QScrollBar:vertical {{ background: rgba(4, 10, 17, 190); width: 6px; border-radius: 0px; margin: 0; }}\n"
        f"QScrollBar::handle:vertical {{ background: rgba(0, 229, 255, 85); min-height: 22px; border-radius: 0px; }}\n"
        f"QScrollBar::handle:vertical:hover {{ background: {C.AMBER_CORE}; }}\n"
        f"QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}\n"
        f"QScrollBar:horizontal {{ background: rgba(4, 10, 17, 190); height: 6px; border-radius: 0px; margin: 0; }}\n"
        f"QScrollBar::handle:horizontal {{ background: rgba(0, 229, 255, 85); min-width: 22px; border-radius: 0px; }}\n"
        f"QScrollBar::handle:horizontal:hover {{ background: {C.AMBER_CORE}; }}\n"
        f"QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0px; }}\n"
    )


def apply_app_theme(app: QApplication | None = None) -> bool:
    """Applica il QSS unificato corrente all'istanza `QApplication` attiva."""
    target = app or QApplication.instance()
    if target is None:
        return False
    try:
        target.setStyleSheet(build_app_stylesheet())
        return True
    except Exception:
        return False


def retheme_all_widgets(old: dict[str, str], new: dict[str, str]) -> None:
    """
    Cambio completo del tema IN TEMPO REALE. Sostituisce in un'unica passata atomica (senza
    collisioni sequenziali tra codici hex) i vecchi colori della palette con quelli nuovi
    nel foglio di stile di OGNI widget dell'applicazione (incluso QApplication) e ne forza il ridisegno.
    """
    import re

    mapping = {
        old[k].lower(): new[k].lower()
        for k in old
        if k in new and old[k].lower() != new[k].lower()
    }
    if not mapping:
        return
    pattern = re.compile(
        "|".join(re.escape(k) for k in sorted(mapping, key=len, reverse=True)),
        re.IGNORECASE,
    )
    app = QApplication.instance()
    if app is None:
        return
    apply_app_theme(app)
    for w in app.allWidgets():
        try:
            ss = w.styleSheet()
            if ss:
                s2 = pattern.sub(lambda m: mapping[m.group(0).lower()], ss)
                if s2 != ss:
                    w.setStyleSheet(s2)
            w.update()
        except Exception:
            pass


def qcol(h: str, a: int = 255) -> QColor:
    c = QColor(h); c.setAlpha(a); return c


# ── GPU Windows tramite DLL NVML (nessun sottoprocesso, nessuna finestra di console) ──
_nvml_lib: object = None   # DLL ctypes memorizzata nella cache
_nvml_ok:  object = None   # None=non testato, True=funzionante, False=non disponibile


def _nvml_gpu_windows() -> float:
    """Restituisce la percentuale di utilizzo della GPU NVIDIA usando direttamente nvml.dll — zero sottoprocessi."""
    global _nvml_lib, _nvml_ok
    if _nvml_ok is False:
        return -1.0
    try:
        import ctypes

        class _Util(ctypes.Structure):
            _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]

        if _nvml_lib is None:
            sys_root = os.environ.get("SystemRoot", r"C:\Windows")
            nvml_dll = os.path.join(sys_root, "System32", "nvml.dll")
            for dll_name in ("nvml", nvml_dll):
                try:
                    lib = ctypes.WinDLL(dll_name)
                    lib.nvmlInit_v2()
                    _nvml_lib = lib
                    break
                except Exception:
                    continue

        if _nvml_lib is None:
            global _pynvml_mod, _pynvml_handle
            if "_pynvml_mod" not in globals() or _pynvml_mod is None:
                import pynvml  # type: ignore
                pynvml.nvmlInit()
                _pynvml_mod = pynvml
                _pynvml_handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            _nvml_ok = True
            return float(_pynvml_mod.nvmlDeviceGetUtilizationRates(_pynvml_handle).gpu)

        dev = ctypes.c_void_p()
        _nvml_lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(dev))
        util = _Util()
        _nvml_lib.nvmlDeviceGetUtilizationRates(dev, ctypes.byref(util))
        _nvml_ok = True
        return float(util.gpu)
    except Exception:
        _nvml_ok = False
        return -1.0


__all__ = [
    "C", "HUD_THEME", "qcol", "apply_ui_accent", "current_palette", "retheme_all_widgets",
    "build_app_stylesheet", "apply_app_theme",
    "_read_full_config", "_OS", "_DEFAULT_W", "_DEFAULT_H", "_MIN_W", "_MIN_H",
    "_LEFT_W", "_RIGHT_W", "_WIN_HIDE", "_base_dir", "BASE_DIR", "CONFIG_DIR",
    "API_FILE", "APP_VERSION", "APP_PROTOCOL", "DEFAULT_UI_COLOR", "HAVE_VIDEO",
    "_nvml_gpu_windows", "_PALETTE_DEFAULTS", "_HUE_LINKED",
    "save_json_atomic",
]

"""
Barre metriche, monitor di sistema, widget log attività e area di trascinamento file.
"""
from __future__ import annotations
import logging
import math
import os
import platform
import subprocess
import sys
import threading
import time
from pathlib import Path
import psutil
from PyQt6.QtCore import (
    QEasingCurve, QLineF, QMimeData, QPointF, QPoint, QPropertyAnimation,
    QRect, QRectF, QSize, Qt, QTimer, QUrl, pyqtSignal,
)
from PyQt6.QtGui import (QBrush, QColor, QDragEnterEvent, QDropEvent, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient, QTextCursor)
from PyQt6.QtWidgets import (
    QWidget, QTextEdit, QVBoxLayout, QHBoxLayout, QLabel, QFrame, QFileDialog,
    QPushButton, QScrollArea, QSizePolicy, QStackedWidget,
)
from ui_components.hud_frames import ChamferedButton, ChamferedPanel, chamfered_polygon
from ui_components.octagon_gauge import OctagonGauge
from ui_components.theme import C, qcol, _nvml_gpu_windows, _OS

logger = logging.getLogger("octavia.metrics")
_WMI_ERROR: tuple[type[BaseException], ...] = (KeyError, IndexError, AttributeError)


class _SysMetrics:
    def __init__(self):
        self.cpu  = 0.0
        self.mem  = 0.0
        self.net  = 0.0
        self.gpu  = -1.0
        self.gpu_temp = -1.0
        self.gpu_freq = -1.0
        self.gpu_freq_max = -1.0
        self.cpu_freq = -1.0
        self.cpu_freq_max = -1.0
        self.tmp  = -1.0
        self.uptime = "--:--"
        self.procs  = 0
        self._lock = threading.Lock()
        self._last_net = None
        self._last_net_t = 0.0
        self._running = False
        self._started = False
        # Cache delle sonde — inizializzate lazy al primo snapshot() per non rallentare l'avvio
        self._slow_tick = 0
        self._pynvml    = None
        self._pynvml_h  = None
        self._pynvml_ok = None
        self._nv_win    = None
        self._nv_win_ok = None
        self._nv_unix   = None
        self._wmi_conn  = None
        self._wmi_ok    = None

    def _ensure_started(self) -> None:
        """Avvia il thread di polling hardware solo alla prima lettura reale (zero overhead a import-time)."""
        if self._started:
            return
        with self._lock:
            if self._started:
                return
            self._started = True
            self._running = True
            try:
                if _OS == "Windows":
                    import ctypes
                    s = ctypes.windll.kernel32.GetTickCount64() // 1000
                    self.uptime = f"{int(s // 3600):02d}:{int((s % 3600) // 60):02d}"
                else:
                    el = time.time() - psutil.boot_time()
                    self.uptime = f"{int(el // 3600):02d}:{int((el % 3600) // 60):02d}"
            except (psutil.Error, OSError, AttributeError, KeyError) as e:
                self.write_log("Errore inizializzazione uptime, uso fallback di default", e)
            try:
                self.procs = len(psutil.pids())
            except (psutil.Error, OSError) as e:
                self.write_log("Errore inizializzazione conteggio processi, uso fallback di default", e)
            try:
                self._last_net = psutil.net_io_counters()
                self._last_net_t = time.time()
            except (psutil.Error, OSError):
                self._last_net = None
                self._last_net_t = time.time()
            t = threading.Thread(target=self._loop, daemon=True)
            t.start()

    def write_log(self, msg: str, exc: Exception | None = None) -> None:
        """Registra le anomalie di polling hardware tramite logging di sistema."""
        if exc is not None:
            logger.debug("%s: %s", msg, exc)
        else:
            logger.debug("%s", msg)

    def stop(self) -> None:
        """Arresta il thread di polling hardware in modo pulito."""
        self._running = False

    def _loop(self):
        com_inited = False
        if _OS == "Windows":
            try:
                import pythoncom
                pythoncom.CoInitialize()
                com_inited = True
            except (ImportError, Exception) as e:
                self.write_log("Inizializzazione COM fallita nel thread metriche", e)
        try:
            while self._running:
                try:
                    self._update()
                except (psutil.Error, OSError, KeyError, TimeoutError) as e:
                    self.write_log("Errore durante il ciclo di aggiornamento metriche hardware", e)
                except Exception as e:
                    self.write_log("Errore imprevisto nel polling delle metriche di sistema", e)
                time.sleep(2.0)
        finally:
            if com_inited:
                try:
                    import pythoncom
                    pythoncom.CoUninitialize()
                except Exception:
                    pass

    def _update(self):
        cpu = psutil.cpu_percent(interval=None)
        mem = psutil.virtual_memory().percent

        nc  = psutil.net_io_counters()
        now = time.time()
        dt  = now - self._last_net_t
        if dt > 0:
            sent = (nc.bytes_sent - self._last_net.bytes_sent) / dt
            recv = (nc.bytes_recv - self._last_net.bytes_recv) / dt
            net  = (sent + recv) / (1024 * 1024)
        else:
            net = 0.0
        self._last_net   = nc
        self._last_net_t = now

        # Frequenza CPU (istantanea via psutil, zero sottoprocessi)
        cpu_freq, cpu_freq_max = self._get_cpu_freq()

        # GPU e temperatura cambiano lentamente e sono le sonde più onerose
        # (NVML / WMI) — vengono aggiornate ogni 3 cicli (~6 s) invece che a ogni
        # ciclo, riutilizzando nel frattempo la lettura precedente.
        self._slow_tick = (self._slow_tick + 1) % 3
        if self._slow_tick == 1:
            gpu, gpu_temp, gpu_freq, gpu_freq_max = self._get_gpu_metrics()
            tmp = self._get_temp()
        else:
            gpu = self.gpu
            gpu_temp = self.gpu_temp
            gpu_freq = self.gpu_freq
            gpu_freq_max = self.gpu_freq_max
            tmp = self.tmp

        # Uptime (API kernel Windows GetTickCount64 o fallback psutil boot_time)
        try:
            if _OS == "Windows":
                import ctypes
                s = ctypes.windll.kernel32.GetTickCount64() // 1000
                uptime = f"{int(s // 3600):02d}:{int((s % 3600) // 60):02d}"
            else:
                elapsed = time.time() - psutil.boot_time()
                uptime = f"{int(elapsed // 3600):02d}:{int((elapsed % 3600) // 60):02d}"
        except (psutil.Error, OSError, AttributeError, KeyError) as e:
            self.write_log("Errore calcolo uptime, mantenuto valore precedente", e)
            uptime = self.uptime

        # Conteggio processi
        try:
            procs = len(psutil.pids())
        except (psutil.Error, OSError) as e:
            self.write_log("Errore conteggio processi psutil, mantenuto valore precedente", e)
            procs = self.procs

        with self._lock:
            self.cpu = cpu
            self.mem = mem
            self.net = net
            self.gpu = gpu
            self.gpu_temp = gpu_temp
            self.gpu_freq = gpu_freq
            self.gpu_freq_max = gpu_freq_max
            self.cpu_freq = cpu_freq
            self.cpu_freq_max = cpu_freq_max
            self.tmp = tmp
            self.uptime = uptime
            self.procs  = procs

    def _get_cpu_freq(self) -> tuple[float, float]:
        """Restituisce (current_mhz, max_mhz) della CPU tramite psutil."""
        try:
            f = psutil.cpu_freq()
            if f and f.current and f.current > 0:
                cur = float(f.current)
                mx = float(f.max) if (f.max and f.max > 0) else cur
                return cur, max(cur, mx)
        except (psutil.Error, AttributeError, OSError, NotImplementedError) as e:
            self.write_log("Query frequenza CPU psutil fallita", e)
        return -1.0, -1.0

    def _get_gpu_metrics(self) -> tuple[float, float, float, float]:
        """
        Restituisce (util_pct, temp_c, clock_mhz, max_clock_mhz) della GPU
        via NVML (pynvml o DLL/SO ctypes) senza alcun sottoprocesso.
        """
        # 1. pynvml (handle in cache)
        if self._pynvml_ok is not False:
            try:
                if self._pynvml_h is None:
                    import warnings
                    with warnings.catch_warnings():
                        warnings.filterwarnings("ignore", category=FutureWarning)
                        import pynvml  # type: ignore
                    pynvml.nvmlInit()
                    self._pynvml    = pynvml
                    self._pynvml_h  = pynvml.nvmlDeviceGetHandleByIndex(0)
                    self._pynvml_ok = True
                nv = self._pynvml
                h = self._pynvml_h
                util = float(nv.nvmlDeviceGetUtilizationRates(h).gpu)
                try:
                    temp = float(nv.nvmlDeviceGetTemperature(h, 0))
                except Exception:
                    temp = -1.0
                try:
                    clk = float(nv.nvmlDeviceGetClockInfo(h, 0))
                except Exception:
                    clk = -1.0
                try:
                    max_clk = float(nv.nvmlDeviceGetMaxClockInfo(h, 0))
                except Exception:
                    max_clk = clk
                return util, temp, clk, max_clk
            except (ImportError, AttributeError, RuntimeError, OSError, Exception) as e:
                self.write_log("Query GPU pynvml fallita, disabilitazione NVML", e)
                self._pynvml_ok = False

        # 2. Windows: nvml.dll tramite ctypes (cached)
        if _OS == "Windows" and self._nv_win_ok is not False:
            try:
                import ctypes

                class _Util(ctypes.Structure):
                    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]

                if self._nv_win is None:
                    sys_root = os.environ.get("SystemRoot", r"C:\Windows")
                    nvml_dll = os.path.join(sys_root, "System32", "nvml.dll")
                    lib = None
                    for dll_name in ("nvml", nvml_dll):
                        try:
                            cand = ctypes.WinDLL(dll_name)
                            cand.nvmlInit_v2()
                            lib = cand
                            break
                        except Exception:
                            continue
                    if lib is None:
                        self._nv_win_ok = False
                    else:
                        dev = ctypes.c_void_p()
                        lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(dev))
                        self._nv_win = (lib, dev)
                        self._nv_win_ok = True

                if self._nv_win is not None:
                    lib, dev = self._nv_win
                    u = _Util()
                    lib.nvmlDeviceGetUtilizationRates(dev, ctypes.byref(u))
                    util = float(u.gpu)
                    temp_v = ctypes.c_uint()
                    temp = float(temp_v.value) if lib.nvmlDeviceGetTemperature(dev, 0, ctypes.byref(temp_v)) == 0 else -1.0
                    clk_v = ctypes.c_uint()
                    clk = float(clk_v.value) if lib.nvmlDeviceGetClockInfo(dev, 0, ctypes.byref(clk_v)) == 0 else -1.0
                    max_v = ctypes.c_uint()
                    max_clk = float(max_v.value) if lib.nvmlDeviceGetMaxClockInfo(dev, 0, ctypes.byref(max_v)) == 0 else clk
                    return util, temp, clk, max_clk
            except (OSError, AttributeError, TypeError, ValueError, Exception) as e:
                self.write_log("Query GPU nvml.dll ctypes fallita", e)
                self._nv_win_ok = False

            # Fallback solo utilizzo tramite helper legacy
            util = _nvml_gpu_windows()
            return util, -1.0, -1.0, -1.0

        # 3. Linux / macOS: libreria condivisa libnvidia-ml tramite ctypes
        try:
            import ctypes

            class _Util(ctypes.Structure):
                _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]

            if self._nv_unix is None:
                _lib = "libnvidia-ml.so.1" if _OS == "Linux" else "libnvidia-ml.dylib"
                nv = ctypes.CDLL(_lib)
                nv.nvmlInit_v2()
                dev = ctypes.c_void_p()
                nv.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(dev))
                self._nv_unix = (nv, dev)

            nv, dev = self._nv_unix
            u = _Util()
            nv.nvmlDeviceGetUtilizationRates(dev, ctypes.byref(u))
            temp_v = ctypes.c_uint()
            temp = float(temp_v.value) if nv.nvmlDeviceGetTemperature(dev, 0, ctypes.byref(temp_v)) == 0 else -1.0
            clk_v = ctypes.c_uint()
            clk = float(clk_v.value) if nv.nvmlDeviceGetClockInfo(dev, 0, ctypes.byref(clk_v)) == 0 else -1.0
            max_v = ctypes.c_uint()
            max_clk = float(max_v.value) if nv.nvmlDeviceGetMaxClockInfo(dev, 0, ctypes.byref(max_v)) == 0 else clk
            return float(u.gpu), temp, clk, max_clk
        except (OSError, AttributeError, TypeError, ValueError) as e:
            self.write_log("Query GPU NVML ctypes fallita", e)

        return -1.0, -1.0, -1.0, -1.0   # N/D — zero sottoprocessi su tutte le piattaforme

    def _get_temp(self) -> float:
        # psutil — funziona su Linux; talvolta su Windows con supporto driver
        try:
            temps = psutil.sensors_temperatures()
            for name in ["coretemp", "k10temp", "cpu_thermal", "acpitz",
                         "cpu-thermal", "zenpower", "it8688"]:
                if name in temps and temps[name]:
                    return temps[name][0].current
            for entries in temps.values():
                if entries:
                    return entries[0].current
        except (psutil.Error, AttributeError, KeyError, IndexError, OSError) as e:
            self.write_log("Query sensori temperatura psutil fallita", e)

        # Windows: modulo wmi (COM Python puro, zero sottoprocessi). Riutilizza una singola
        # connessione — creare un nuovo wmi.WMI() a ogni polling attiva ogni volta
        # una connessione COM ed è molto lento. Rinuncia dopo il primo fallimento.
        if _OS == "Windows" and self._wmi_ok is not False:
            try:
                if self._wmi_conn is None:
                    import wmi  # type: ignore
                    self._wmi_conn = wmi.WMI(namespace="root/wmi")
                tz = self._wmi_conn.MSAcpi_ThermalZoneTemperature()
                if tz:
                    return (tz[0].CurrentTemperature / 10.0) - 273.15
            except _WMI_ERROR as e:
                self.write_log("Query temperatura WMI fallita, disabilitazione WMI", e)
                self._wmi_ok   = False
                self._wmi_conn = None
            except (ImportError, OSError, Exception) as e:
                self.write_log("Errore imprevisto temperatura WMI, disabilitazione WMI", e)
                self._wmi_ok   = False
                self._wmi_conn = None

        return -1.0   # N/D — zero sottoprocessi su tutte le piattaforme

    def snapshot(self) -> dict:
        self._ensure_started()
        with self._lock:
            return {
                "cpu": self.cpu,
                "mem": self.mem,
                "net": self.net,
                "gpu": self.gpu,
                "gpu_temp": self.gpu_temp,
                "gpu_freq": self.gpu_freq,
                "gpu_freq_max": self.gpu_freq_max,
                "cpu_freq": self.cpu_freq,
                "cpu_freq_max": self.cpu_freq_max,
                "tmp": self.tmp,
                "uptime": self.uptime,
                "procs": self.procs,
            }


_metrics = _SysMetrics()


class LogWidget(QTextEdit):
    _sig = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        # Limita lo storico di scorrimento così che una sessione di ore non incrementi
        # il documento a dismisura — mantiene la memoria stabile e ogni inserimento economico.
        # Le righe più vecchie vengono eliminate automaticamente dall'alto.
        self.document().setMaximumBlockCount(600)
        self.setFont(QFont("Courier New", 9))
        self.setStyleSheet(f"""
            QTextEdit {{
                background: transparent;
                color: {C.TEXT};
                border: none;
                padding: 4px 5px;
                selection-background-color: {C.AMBER_GLOW};
            }}
            QScrollBar:vertical {{
                background: transparent;
                width: 6px;
                border: none;
            }}
            QScrollBar::handle:vertical {{
                background: {C.CYAN_BORDER};
                border-radius: 3px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: {C.AMBER_CORE};
            }}
        """)
        self._queue: list[str] = []
        self._last_printed_text = ""
        self._last_print_time = 0.0
        self._typing  = False
        self._text    = ""
        self._pos     = 0
        self._tag     = "sys"
        self._ai_name_lc = "octavia"   # aggiornato quando cambia il nome dell'assistente
        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._step)
        self._sig.connect(self._enqueue)

    def append_log(self, text: str):
        self._sig.emit(text)

    def _enqueue(self, text: str):
        # Evita lo spam se il messaggio è identico all'ultimo inserito nella coda o appena stampato
        if self._queue and self._queue[-1] == text:
            return
        if hasattr(self, "_last_printed_text") and self._last_print_time:
            # Se è lo stesso identico testo ricevuto negli ultimi 3 secondi, lo scartiamo
            if text == self._last_printed_text and (time.time() - self._last_print_time) < 3.0:
                return

        self._queue.append(text)
        self._last_printed_text = text
        self._last_print_time = time.time()

        if len(self._queue) > 200:
            self._queue = self._queue[-200:]
        if not self._typing:
            self._next()

    def _next(self):
        if not self._queue:
            self._typing = False
            return
        self._typing = True
        self._text   = self._queue.pop(0)
        self._pos    = 0
        tl = self._text.lower()
        _ai_pfx = f"{self._ai_name_lc}:"
        if   tl.startswith("you:") or tl.startswith("tu:"):         self._tag = "you"
        elif tl.startswith(_ai_pfx) or tl.startswith("octavia:"): self._tag = "ai"
        elif tl.startswith("file:"):                             self._tag = "file"
        elif (
            tl.startswith("err:")
            or tl.startswith("error:")
            or tl.startswith("eccezione:")
            or tl.startswith("sys: [errore]")
            or tl.startswith("sys: errore")
        ):
            self._tag = "err"
        else:                                                    self._tag = "sys"
        self._tmr.start(6)

    def _step(self):
        if self._pos < len(self._text):
            cur = self.textCursor()
            fmt = cur.charFormat()
            col = {
                "you":  qcol(C.WHITE),
                "ai":   qcol(C.PRI),
                "err":  qcol(C.RED),
                "file": qcol(C.GREEN),
                # Le righe SYS costituiscono la maggior parte del log. Il colore ambra strideva con l'HUD ciano
                # e, trattandosi di un colore di stato fisso anziché legato alla tonalità,
                # rimaneva ambra anche dopo aver ricolorato tutto il resto con il selettore
                # d'accento. TEXT_MED segue il tema e attenua il contrasto a un livello
                # leggibile e discreto.
                "sys":  qcol(C.TEXT_MED),
            }.get(self._tag, qcol(C.TEXT))
            fmt.setForeground(QBrush(col))
            cur.movePosition(cur.MoveOperation.End)

            if len(self._queue) > 0 or (len(self._text) - self._pos) > 150:
                chunk = self._text[self._pos:]
                cur.insertText(chunk + "\n", fmt)
                self.setTextCursor(cur)
                self.ensureCursorVisible()
                self._pos = len(self._text)
                self._tmr.stop()
                self._next()
                return

            chunk = self._text[self._pos : self._pos + 3]
            cur.insertText(chunk, fmt)
            self.setTextCursor(cur)
            self.ensureCursorVisible()
            self._pos += len(chunk)
        else:
            self._tmr.stop()
            cur = self.textCursor()
            cur.movePosition(cur.MoveOperation.End)
            cur.insertText("\n")
            self.setTextCursor(cur)
            self.ensureCursorVisible()
            QTimer.singleShot(20, self._next)

_FILE_ICONS = {
    "image":   ("🖼", "#00d4ff"), "video":   ("🎬", "#ff6b00"),
    "audio":   ("🎵", "#cc44ff"), "pdf":     ("📄", "#ff4444"),
    "word":    ("📝", "#4488ff"), "excel":   ("📊", "#44bb44"),
    "code":    ("💻", "#ffcc00"), "archive": ("📦", "#ff8844"),
    "pptx":    ("📊", "#ff6622"), "text":    ("📃", "#aaaaaa"),
    "data":    ("🔧", "#88ddff"), "unknown": ("📎", "#888888"),
}
_EXT_TO_CAT = {
    **dict.fromkeys(["jpg","jpeg","png","gif","webp","bmp","tiff","svg","ico"], "image"),
    **dict.fromkeys(["mp4","avi","mov","mkv","wmv","flv","webm","m4v"],         "video"),
    **dict.fromkeys(["mp3","wav","ogg","m4a","aac","flac","wma","opus"],        "audio"),
    **dict.fromkeys(["pdf"],                                                     "pdf"),
    **dict.fromkeys(["doc","docx"],                                              "word"),
    **dict.fromkeys(["xls","xlsx","ods"],                                        "excel"),
    **dict.fromkeys(["ppt","pptx"],                                              "pptx"),
    **dict.fromkeys(["py","js","ts","jsx","tsx","html","css","java","c","cpp",
                     "cs","go","rs","rb","php","swift","kt","sh","sql","lua"],   "code"),
    **dict.fromkeys(["zip","rar","tar","gz","7z","bz2","xz"],                   "archive"),
    **dict.fromkeys(["txt","md","rst","log"],                                    "text"),
    **dict.fromkeys(["csv","tsv","json","xml"],                                  "data"),
}

def _file_category(path: Path) -> str:
    return _EXT_TO_CAT.get(path.suffix.lower().lstrip("."), "unknown")

def _fmt_size(size: int) -> str:
    if   size < 1024:    return f"{size} B"
    elif size < 1024**2: return f"{size/1024:.1f} KB"
    elif size < 1024**3: return f"{size/1024**2:.1f} MB"
    else:                return f"{size/1024**3:.1f} GB"


class FileDropZone(ChamferedPanel):
    file_selected = pyqtSignal(str)

    def __init__(self, parent=None, title: str = "CARICAMENTO FILE"):
        super().__init__(parent, chamfer=9.0, active=False, bg_alpha=205, border_alpha=70)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._current_file: str | None = None
        self._hovering  = False
        self._drag_over = False
        self._dash_offset = 0.0
        self._anim_tmr = QTimer(self)
        self._anim_tmr.timeout.connect(self._animate)
        self._anim_tmr.start(40)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(9, 7, 9, 7)
        layout.setSpacing(5)
        self._title_lbl = QLabel(
            f"<span style='color:{C.AMBER_CORE};'>◈</span> "
            f"<span style='color:{C.CYAN_STRUCT};'>{title}</span>"
        )
        self._title_lbl.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        self._title_lbl.setStyleSheet("background: transparent; border: none;")
        layout.addWidget(self._title_lbl)
        self._canvas = _DropCanvas(self)
        self._canvas.setFixedHeight(84)
        layout.addWidget(self._canvas)
        self.hint_label = QLabel("Nessun file caricato — trascina o clicca sopra per caricare")
        self.hint_label.setFont(QFont("Courier New", 7))
        self.hint_label.setStyleSheet(f"color: {C.CYAN_MUTED}; background: transparent; border: none;")
        self.hint_label.setWordWrap(True)
        layout.addWidget(self.hint_label)

    def _animate(self):
        # Il bordo tratteggiato animato ha senso solo mentre l'utente posiziona il cursore
        # o trascina un file sopra la zona. In stato inattivo, salta interamente il ridisegno
        # anziché ridisegnare l'intera zona 25 volte al secondo — quel ridisegno a vuoto
        # tratteneva il GIL e sottraeva tempo ai thread audio e di risposta.
        if not (self._hovering or self._drag_over):
            return
        self._dash_offset = (self._dash_offset + 0.8) % 20
        self._canvas.update()

    def dragEnterEvent(self, e: QDragEnterEvent):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self._drag_over = True; self._canvas.update()

    def dragLeaveEvent(self, e):
        self._drag_over = False; self._canvas.update()

    def dropEvent(self, e: QDropEvent):
        self._drag_over = False
        urls = e.mimeData().urls()
        if urls:
            path = urls[0].toLocalFile()
            if Path(path).is_file():
                self._set_file(path)
        self._canvas.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._browse()

    def enterEvent(self, e):
        self._hovering = True; self._canvas.update()

    def leaveEvent(self, e):
        self._hovering = False; self._canvas.update()

    def current_file(self) -> str | None:
        return self._current_file

    def clear_file(self):
        self._current_file = None; self._canvas.update()

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select a file for Octavia", str(Path.home()),
            "All Files (*.*);;"
            "Images (*.jpg *.jpeg *.png *.gif *.webp *.bmp *.svg);;"
            "Documents (*.pdf *.docx *.txt *.md *.pptx);;"
            "Data (*.csv *.xlsx *.json *.xml);;"
            "Code (*.py *.js *.ts *.html *.css *.java *.cpp *.go);;"
            "Audio (*.mp3 *.wav *.ogg *.m4a *.aac *.flac);;"
            "Video (*.mp4 *.avi *.mov *.mkv *.wmv *.webm);;"
            "Archives (*.zip *.rar *.tar *.gz *.7z)",
        )
        if path:
            self._set_file(path)

    def _set_file(self, path: str):
        self._current_file = path
        try:
            self._current_file_size_str = _fmt_size(Path(path).stat().st_size)
        except OSError:
            self._current_file_size_str = "—"
        self._canvas.update()
        self.file_selected.emit(path)


class _DropCanvas(QWidget):
    def __init__(self, zone: FileDropZone):
        super().__init__(zone)
        self._z = zone

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        z    = self._z
        W, H = self.width(), self.height()
        pad  = 1.5
        rect = QRectF(pad, pad, max(1.0, W - pad * 2.0), max(1.0, H - pad * 2.0))
        c    = 6.0
        poly = chamfered_polygon(rect, c)

        if z._drag_over:
            bg_col = QColor(14, 28, 38, 210)
        elif z._hovering:
            bg_col = QColor(10, 21, 32, 195)
        else:
            bg_col = QColor(4, 10, 17, 170)
        p.setBrush(QBrush(bg_col)); p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(poly)

        if z._current_file:   border_col = QColor(255, 165, 0, 175)
        elif z._drag_over:    border_col = QColor(255, 140, 0, 220)
        elif z._hovering:     border_col = QColor(0, 229, 255, 145)
        else:                 border_col = QColor(0, 229, 255, 62)

        pen = QPen(border_col, 1.0, Qt.PenStyle.DashLine if not z._current_file else Qt.PenStyle.SolidLine)
        pen.setDashOffset(z._dash_offset)
        p.setPen(pen); p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPolygon(poly)

        if z._current_file:   self._paint_file(p, W, H)
        elif z._drag_over:    self._paint_drag_over(p, W, H)
        else:                 self._paint_idle(p, W, H, z._hovering)

        p.end()

    def _paint_idle(self, p, W, H, hover):
        cx, cy = W / 2, H / 2
        col = QColor(C.AMBER_BRIGHT if hover else C.CYAN_STRUCT)
        if not hover:
            col.setAlpha(175)
        p.setPen(QPen(col, 1.8)); p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawLine(QPointF(cx, cy - 14), QPointF(cx, cy + 4))
        p.drawLine(QPointF(cx - 8, cy - 6), QPointF(cx, cy - 14))
        p.drawLine(QPointF(cx + 8, cy - 6), QPointF(cx, cy - 14))
        p.drawLine(QPointF(cx - 14, cy + 4), QPointF(cx + 14, cy + 4))
        p.setFont(QFont("Courier New", 8))
        p.setPen(QPen(QColor("#F2F7FA" if hover else C.CYAN_MUTED), 1))
        p.drawText(QRectF(0, cy + 8, W, 16), Qt.AlignmentFlag.AlignCenter,
                   "Trascina file qui  o  Clicca per sfogliare")
        p.setFont(QFont("Courier New", 7))
        p.setPen(QPen(QColor(159, 182, 195, 130), 1))
        p.drawText(QRectF(0, cy + 24, W, 14), Qt.AlignmentFlag.AlignCenter,
                   "Immagini · Video · Audio · PDF · Documenti · Codice · Dati")

    def _paint_drag_over(self, p, W, H):
        cx, cy = W / 2, H / 2
        p.setFont(QFont("Courier New", 20))
        p.setPen(QPen(qcol(C.PRI), 1))
        p.drawText(QRectF(0, cy - 24, W, 32), Qt.AlignmentFlag.AlignCenter, "⬇")
        p.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        p.setPen(QPen(qcol(C.PRI), 1))
        p.drawText(QRectF(0, cy + 12, W, 16), Qt.AlignmentFlag.AlignCenter, "Rilascia per caricare")

    def _paint_file(self, p, W, H):
        path = Path(self._z._current_file)
        cat  = _file_category(path)
        icon, icon_col = _FILE_ICONS.get(cat, _FILE_ICONS["unknown"])
        size_str = getattr(self._z, "_current_file_size_str", None)
        if size_str is None:
            try:
                size_str = _fmt_size(path.stat().st_size)
            except OSError:
                size_str = "—"
        ext_str  = path.suffix.upper().lstrip(".") or "FILE"

        block_x, block_w = 10, 60
        p.setFont(QFont("Segoe UI Emoji", 22) if _OS == "Windows" else QFont("Arial", 22))
        p.setPen(QPen(qcol(icon_col), 1))
        p.drawText(QRectF(block_x, 0, block_w, H), Qt.AlignmentFlag.AlignCenter, icon)

        tx = block_x + block_w + 6
        tw = W - tx - 38

        p.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        p.setPen(QPen(qcol(C.WHITE), 1))
        name = path.name if len(path.name) <= 34 else path.name[:31] + "..."
        p.drawText(QRectF(tx, H * 0.18, tw, 16),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)

        p.setFont(QFont("Courier New", 7))
        p.setPen(QPen(qcol(C.TEXT_DIM), 1))
        p.drawText(QRectF(tx, H * 0.18 + 18, tw, 14),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   f"{ext_str}  ·  {size_str}")

        p.setFont(QFont("Courier New", 6))
        p.setPen(QPen(qcol("#1e5c6a"), 1))
        par = str(path.parent)
        if len(par) > 42: par = "…" + par[-41:]
        p.drawText(QRectF(tx, H * 0.18 + 34, tw, 12),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, par)

        p.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        p.setPen(QPen(qcol(C.RED, 180), 1))
        p.drawText(QRectF(W - 34, 0, 28, H), Qt.AlignmentFlag.AlignCenter, "✕")

    def mousePressEvent(self, e):
        z = self._z
        if z._current_file and e.pos().x() > self.width() - 34:
            z.clear_file()
        else:
            z.mousePressEvent(e)


_NOTIF_CAT_COLORS = {
    "Z.O.N.E.": "#ffa500",
    "PROACTIVE": "#ff8c00",
    "REMINDER": "#ffb347",
    "SYSTEM": "#00e5ff",
}


class NotificationFeedWidget(ChamferedPanel):
    """
    Blocco superiore compatto e collassabile dedicato esclusivamente alle notifiche di sistema:
    Z.O.N.E., REMINDER, PROACTIVE e SYSTEM (mai mescolate nella cronologia chat LLM).
    """

    _notif_sig = pyqtSignal(str, str)  # (text, category)
    notifications_cleared = pyqtSignal()
    collapsed_changed = pyqtSignal(bool)

    MAX_FEED_HEIGHT = 124

    def __init__(self, parent=None, collapsed: bool = False, max_notifications: int = 50):
        super().__init__(parent, chamfer=8.0, active=False, bg_alpha=205, border_alpha=68)
        self._collapsed = bool(collapsed)
        self._max_notifications = max_notifications
        self._notifications: list[dict] = []
        self._unread_count = 0
        self._anim: QPropertyAnimation | None = None

        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(9, 6, 9, 6)
        outer.setSpacing(4)

        # ── Header compatto: titolo NOTIFICHE + badge + Svuota + collasso ▲/▼ ─
        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0)
        hdr.setSpacing(5)

        self._lbl_title = QLabel(
            f"<span style='color:{C.AMBER_CORE};'>◈</span> "
            f"<span style='color:{C.CYAN_STRUCT};'>NOTIFICHE</span>"
        )
        self._lbl_title.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        self._lbl_title.setStyleSheet("border: none; background: transparent;")
        hdr.addWidget(self._lbl_title)

        self.lbl_badge = QLabel("0")
        self.lbl_badge.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        self.lbl_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_badge.setMinimumWidth(20)
        hdr.addWidget(self.lbl_badge)

        hdr.addStretch()

        self.btn_clear_notifications = ChamferedButton("Svuota", self, chamfer=4.0, accent="danger")
        self.btn_clear_notifications.setFixedSize(54, 20)
        self.btn_clear_notifications.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        self.btn_clear_notifications.clicked.connect(self.clear_notifications)
        hdr.addWidget(self.btn_clear_notifications)

        self.btn_collapse = ChamferedButton("▼" if self._collapsed else "▲", self, chamfer=4.0, accent="cyan")
        self.btn_collapse.setFixedSize(22, 20)
        self.btn_collapse.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        self.btn_collapse.setToolTip("Comprimi / espandi notifiche")
        self.btn_collapse.clicked.connect(lambda: self.toggle_collapsed(animate=True))
        hdr.addWidget(self.btn_collapse)

        outer.addLayout(hdr)

        # ── Lista scrollabile compatta (max ~124 px) ─────────────────────────
        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")
        self._scroll.setMaximumHeight(0 if self._collapsed else self.MAX_FEED_HEIGHT)
        self._scroll.setVisible(not self._collapsed)

        self._container = QWidget()
        self._container.setStyleSheet("background: transparent; border: none;")
        self._cards_lay = QVBoxLayout(self._container)
        self._cards_lay.setContentsMargins(0, 0, 0, 0)
        self._cards_lay.setSpacing(4)

        self._empty_lbl = QLabel("Nessun avviso in coda.")
        self._empty_lbl.setFont(QFont("Courier New", 7))
        self._empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; padding: 10px 4px; border: none;")
        self._cards_lay.addWidget(self._empty_lbl)
        self._cards_lay.addStretch()

        self._scroll.setWidget(self._container)
        outer.addWidget(self._scroll)

        self._notif_sig.connect(self._append_notification_card)
        self._refresh_badge()

    @property
    def is_collapsed(self) -> bool:
        return self._collapsed

    @property
    def notifications(self) -> list[dict]:
        return list(self._notifications)

    @property
    def count(self) -> int:
        return len(self._notifications)

    @property
    def unread_count(self) -> int:
        return self._unread_count

    def _refresh_badge(self) -> None:
        total = len(self._notifications)
        self.set_active(total > 0)
        display_num = self._unread_count if (self._collapsed and self._unread_count > 0) else total
        self.lbl_badge.setText(str(display_num))
        if self._unread_count > 0 and self._collapsed:
            self.lbl_badge.setStyleSheet(
                f"QLabel {{ background: {C.AMBER_GLOW}; color: {C.AMBER_BRIGHT}; "
                f"border: 1px solid {C.AMBER_CORE}; border-radius: 7px; padding: 0 5px; }}"
            )
        elif total > 0:
            self.lbl_badge.setStyleSheet(
                f"QLabel {{ background: rgba(255, 140, 0, 26); color: {C.AMBER_BRIGHT}; "
                f"border: 1px solid {C.AMBER_BORDER}; border-radius: 7px; padding: 0 5px; }}"
            )
        else:
            self.lbl_badge.setStyleSheet(
                f"QLabel {{ background: rgba(8, 20, 32, 140); color: {C.CYAN_MUTED}; "
                f"border: 1px solid {C.CYAN_BORDER}; border-radius: 7px; padding: 0 5px; }}"
            )

    def set_collapsed(self, collapsed: bool, animate: bool = True) -> None:
        target = bool(collapsed)
        if target == self._collapsed and (self._scroll.isVisible() != target):
            return
        self._collapsed = target
        self.btn_collapse.setText("▼" if target else "▲")
        if not target:
            self._unread_count = 0

        if self._anim is not None:
            try:
                self._anim.stop()
            except Exception:
                pass
            self._anim = None

        if not animate:
            self._scroll.setVisible(not target)
            self._scroll.setMaximumHeight(0 if target else self.MAX_FEED_HEIGHT)
            self._refresh_badge()
            self.updateGeometry()
            self.collapsed_changed.emit(self._collapsed)
            return

        if not target:
            self._scroll.setMaximumHeight(0)
            self._scroll.setVisible(True)
            start_h, end_h = 0, self.MAX_FEED_HEIGHT
        else:
            start_h = max(0, min(self.MAX_FEED_HEIGHT, self._scroll.height() or self._scroll.maximumHeight()))
            end_h = 0

        anim = QPropertyAnimation(self._scroll, b"maximumHeight", self)
        anim.setDuration(160)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.setStartValue(start_h)
        anim.setEndValue(end_h)

        def _on_done():
            if self._collapsed:
                self._scroll.setVisible(False)
            self.updateGeometry()

        anim.finished.connect(_on_done)
        self._anim = anim
        anim.start()
        self._refresh_badge()
        self.collapsed_changed.emit(self._collapsed)

    def toggle_collapsed(self, animate: bool = True) -> bool:
        self.set_collapsed(not self._collapsed, animate=animate)
        return self._collapsed

    def push_notification(self, text: str, category: str = "SYSTEM") -> None:
        """Thread-safe: aggiunge una card notifica al feed superiore."""
        self._notif_sig.emit(str(text), str(category or "SYSTEM"))

    def _append_notification_card(self, text: str, category: str) -> None:
        from core.message_channels import make_notification_record

        rec = make_notification_record(text, category=category)
        if not rec["text"]:
            return

        self._notifications.append(rec)
        if len(self._notifications) > self._max_notifications:
            self._notifications = self._notifications[-self._max_notifications:]

        self._empty_lbl.setVisible(False)
        card = self._build_card(rec)
        self._cards_lay.insertWidget(0, card)
        while self._cards_lay.count() > self._max_notifications + 2:
            item = self._cards_lay.takeAt(self._cards_lay.count() - 2)
            if item and item.widget() and item.widget() is not self._empty_lbl:
                item.widget().deleteLater()

        if self._collapsed:
            self._unread_count += 1
        self._refresh_badge()

    def _build_card(self, rec: dict) -> QFrame:
        cat = rec.get("category", "SYSTEM")
        accent = _NOTIF_CAT_COLORS.get(cat, "#00e5ff")

        card = QFrame(self._container)
        card.setStyleSheet(
            f"QFrame {{ background: rgba(6, 14, 23, 225); "
            f"border: 1px solid rgba(0, 229, 255, 58); "
            f"border-left: 3px solid {accent}; border-radius: 0px; }}"
        )
        cl = QVBoxLayout(card)
        cl.setContentsMargins(6, 4, 6, 4)
        cl.setSpacing(1)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        cat_lbl = QLabel(cat)
        cat_lbl.setFont(QFont("Courier New", 6, QFont.Weight.Bold))
        cat_lbl.setStyleSheet(f"color: {accent}; border: none; background: transparent;")
        top.addWidget(cat_lbl)
        top.addStretch()

        time_lbl = QLabel(rec.get("time", ""))
        time_lbl.setFont(QFont("Courier New", 6))
        time_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; border: none; background: transparent;")
        top.addWidget(time_lbl)
        cl.addLayout(top)

        body = QLabel(rec.get("text", ""))
        body.setFont(QFont("Courier New", 7))
        body.setWordWrap(True)
        body.setStyleSheet(f"color: {C.TEXT}; border: none; background: transparent;")
        cl.addWidget(body)
        return card

    def clear_notifications(self) -> None:
        """Svuota il feed notifiche e azzera contatore e badge."""
        self._notifications.clear()
        self._unread_count = 0
        for i in reversed(range(self._cards_lay.count())):
            item = self._cards_lay.itemAt(i)
            w = item.widget() if item else None
            if w is not None and w is not self._empty_lbl:
                self._cards_lay.removeWidget(w)
                w.deleteLater()
        self._empty_lbl.setVisible(True)
        self._refresh_badge()
        self.notifications_cleared.emit()


class ChatDialogWidget(QWidget):
    """
    Contenitore trasparente che ospita due card modulari indipendenti e staccate:
      1. Card `CHAT DIALOGO` (intestazione + toggle Nascondi/Mostra + cronologia messaggi)
      2. Card `INSERIMENTO COMANDO` (staccata verticalmente con 11px di spaziatura trasparente)
    """

    visibility_toggled = pyqtSignal(bool)

    def __init__(self, parent=None, initial_visible: bool = True):
        super().__init__(parent)
        self._chat_visible = bool(initial_visible)
        self._anim: QPropertyAnimation | None = None

        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self.setStyleSheet("background: transparent; border: none;")
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding if self._chat_visible else QSizePolicy.Policy.Maximum,
        )

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(11)

        # ── Card indipendente: CHAT DIALOGO ──────────────────────────────────
        self._chat_card = ChamferedPanel(self, chamfer=9.0, active=True, bg_alpha=205, border_alpha=70)
        self._chat_card.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding if self._chat_visible else QSizePolicy.Policy.Maximum,
        )
        card_lay = QVBoxLayout(self._chat_card)
        card_lay.setContentsMargins(9, 7, 9, 8)
        card_lay.setSpacing(5)

        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0)
        hdr.setSpacing(6)

        self._lbl_title = QLabel(
            f"<span style='color:{C.AMBER_CORE};'>◈</span> "
            f"<span style='color:{C.CYAN_STRUCT};'>CHAT DIALOGO</span>"
        )
        self._lbl_title.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        self._lbl_title.setStyleSheet("background: transparent; border: none;")
        hdr.addWidget(self._lbl_title)
        hdr.addStretch()

        self.btn_toggle_chat = ChamferedButton("", self._chat_card, chamfer=4.0, accent="amber")
        self.btn_toggle_chat.setFixedHeight(22)
        self.btn_toggle_chat.setMinimumWidth(112)
        self.btn_toggle_chat.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        self.btn_toggle_chat.setToolTip("Nascondi o mostra la cronologia della chat di dialogo")
        self.btn_toggle_chat.clicked.connect(lambda: self.toggle_chat_visibility(animate=True))
        hdr.addWidget(self.btn_toggle_chat)
        card_lay.addLayout(hdr)

        # ── Contenitore collassabile della cronologia messaggi ───────────────
        self._history_container = QWidget(self._chat_card)
        self._history_container.setStyleSheet("background: transparent; border: none;")
        hc_lay = QVBoxLayout(self._history_container)
        hc_lay.setContentsMargins(0, 0, 0, 0)
        hc_lay.setSpacing(0)

        self.chat_log = LogWidget(self._history_container)
        hc_lay.addWidget(self.chat_log)

        if not self._chat_visible:
            self._history_container.setMaximumHeight(0)
            self._history_container.setVisible(False)
        card_lay.addWidget(self._history_container, stretch=1 if self._chat_visible else 0)
        lay.addWidget(self._chat_card, stretch=1 if self._chat_visible else 0)

        # ── Card indipendente: INSERIMENTO COMANDO (staccata di 11px) ────────
        self._input_slot = ChamferedPanel(self, chamfer=9.0, active=False, bg_alpha=210, border_alpha=72)
        self._input_slot_lay = QVBoxLayout(self._input_slot)
        self._input_slot_lay.setContentsMargins(9, 7, 9, 7)
        self._input_slot_lay.setSpacing(4)
        self._input_slot.setVisible(False)
        lay.addWidget(self._input_slot, stretch=0)

        self._root_lay = lay
        self._card_lay = card_lay
        self._refresh_toggle_button()

    @property
    def is_chat_visible(self) -> bool:
        return self._chat_visible

    def set_input_layout(self, input_layout, label_text: str | None = None) -> None:
        """Popola la card indipendente INSERIMENTO COMANDO sotto la card CHAT DIALOGO."""
        while self._input_slot_lay.count():
            item = self._input_slot_lay.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()
        if label_text:
            lbl = QLabel(
                f"<span style='color:{C.AMBER_CORE};'>◈</span> "
                f"<span style='color:{C.CYAN_STRUCT};'>{label_text}</span>"
            )
            lbl.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
            lbl.setStyleSheet("background: transparent; border: none;")
            self._input_slot_lay.addWidget(lbl)
        self._input_slot_lay.addLayout(input_layout)
        self._input_slot.setVisible(True)

    def _refresh_toggle_button(self) -> None:
        if self._chat_visible:
            self.btn_toggle_chat.setText("🙈 Nascondi Chat")
        else:
            self.btn_toggle_chat.setText("👁 Mostra Chat")
        self.btn_toggle_chat.update()

    def set_chat_visible(self, visible: bool, animate: bool = True) -> None:
        """Mostra o nasconde la cronologia messaggi con transizione fluida e ricalcolo layout pulito."""
        target = bool(visible)
        self._chat_visible = target
        self._refresh_toggle_button()

        if self._anim is not None:
            try:
                self._anim.stop()
            except Exception:
                pass
            self._anim = None

        self.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding if target else QSizePolicy.Policy.Maximum,
        )
        self._chat_card.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding if target else QSizePolicy.Policy.Maximum,
        )
        self._card_lay.setStretchFactor(self._history_container, 1 if target else 0)
        self._root_lay.setStretchFactor(self._chat_card, 1 if target else 0)

        if not animate:
            if target:
                self._history_container.setMaximumHeight(16777215)
                self._history_container.setVisible(True)
            else:
                self._history_container.setMaximumHeight(0)
                self._history_container.setVisible(False)
            self.updateGeometry()
            self.visibility_toggled.emit(self._chat_visible)
            return

        if target:
            target_h = max(160, self.parentWidget().height() // 2 if self.parentWidget() else 220)
            self._history_container.setMaximumHeight(0)
            self._history_container.setVisible(True)
            start_h, end_h = 0, target_h
        else:
            start_h = max(0, self._history_container.height() or 180)
            end_h = 0

        anim = QPropertyAnimation(self._history_container, b"maximumHeight", self)
        anim.setDuration(180)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.setStartValue(start_h)
        anim.setEndValue(end_h)

        def _on_done():
            if self._chat_visible:
                self._history_container.setMaximumHeight(16777215)
            else:
                self._history_container.setVisible(False)
            self.updateGeometry()

        anim.finished.connect(_on_done)
        self._anim = anim
        anim.start()
        self.visibility_toggled.emit(self._chat_visible)

    def toggle_chat_visibility(self, animate: bool = True) -> bool:
        self.set_chat_visible(not self._chat_visible, animate=animate)
        return self._chat_visible

    def append_log(self, text: str) -> None:
        self.chat_log.append_log(str(text))

    def clear(self) -> None:
        self.chat_log.clear()

    def toPlainText(self) -> str:
        return self.chat_log.toPlainText()


class DualChannelPanel(QWidget):
    """
    Contenitore verticale impilato dell'area comunicazioni HUD:
      - Blocco superiore: `NotificationFeedWidget` (notifiche compatte collassabili)
      - Blocco inferiore: `ChatDialogWidget` (cronologia dialogo puro + toggle Nascondi/Mostra + barra input)
    """

    notifications_cleared = pyqtSignal()
    chat_visibility_changed = pyqtSignal(bool)

    def __init__(self, parent=None, assistant_name: str = "Octavia", chat_visible: bool = True):
        super().__init__(parent)
        self._assistant_name = assistant_name
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self.setStyleSheet("background: transparent; border: none;")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(11)
        self._lay = lay

        # Blocco superiore: Pannello Notifiche compatto e collassabile
        self.notification_feed = NotificationFeedWidget(self, collapsed=False)
        self.notification_feed.notifications_cleared.connect(self.notifications_cleared.emit)
        lay.addWidget(self.notification_feed, stretch=0)

        # Blocco inferiore: Chat di Dialogo con toggle visibilità
        self.chat_dialog = ChatDialogWidget(self, initial_visible=chat_visible)
        self.chat_dialog.visibility_toggled.connect(self._on_chat_visibility_toggled)
        lay.addWidget(self.chat_dialog, stretch=1 if chat_visible else 0)

        # Spacer elastico attivato solo quando la chat è nascosta, evitando stiramenti o sovrapposizioni
        self._bottom_spacer = QWidget(self)
        self._bottom_spacer.setStyleSheet("background: transparent; border: none;")
        self._bottom_spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._bottom_spacer.setVisible(not chat_visible)
        lay.addWidget(self._bottom_spacer, stretch=0 if chat_visible else 1)

        # Alias di retrocompatibilità
        self.chat_log = self.chat_dialog.chat_log
        self.btn_clear_notifications = self.notification_feed.btn_clear_notifications
        self.btn_toggle_chat = self.chat_dialog.btn_toggle_chat

    def _on_chat_visibility_toggled(self, visible: bool) -> None:
        self._lay.setStretchFactor(self.chat_dialog, 1 if visible else 0)
        self._bottom_spacer.setVisible(not visible)
        self._lay.setStretchFactor(self._bottom_spacer, 0 if visible else 1)
        self.updateGeometry()
        self.chat_visibility_changed.emit(visible)

    def set_input_layout(self, input_layout, label_text: str | None = None) -> None:
        self.chat_dialog.set_input_layout(input_layout, label_text=label_text)

    @property
    def unread_count(self) -> int:
        return self.notification_feed.unread_count

    @property
    def notifications(self) -> list[dict]:
        return self.notification_feed.notifications

    @property
    def is_chat_visible(self) -> bool:
        return self.chat_dialog.is_chat_visible

    def set_chat_visible(self, visible: bool, animate: bool = True) -> None:
        self.chat_dialog.set_chat_visible(visible, animate=animate)

    def toggle_chat_visibility(self, animate: bool = True) -> bool:
        return self.chat_dialog.toggle_chat_visibility(animate=animate)

    def append_log(self, text: str, channel: str | None = None, category: str | None = None) -> None:
        """Smista automaticamente `text` in `NotificationFeedWidget` (`notification`) o `ChatDialogWidget` (`chat`)."""
        from core.message_channels import CHANNEL_NOTIFICATION, classify_message

        ch, cat = classify_message(
            str(text),
            channel=channel,
            category=category,
            assistant_name=self._assistant_name,
        )
        if ch == CHANNEL_NOTIFICATION:
            self.notification_feed.push_notification(str(text), category=cat)
        else:
            self.chat_dialog.append_log(str(text))

    def push_notification(self, text: str, category: str = "SYSTEM") -> None:
        self.notification_feed.push_notification(str(text), category=category)

    def clear_notifications(self) -> None:
        self.notification_feed.clear_notifications()

    def clear(self) -> None:
        self.chat_dialog.clear()

    def toPlainText(self) -> str:
        return self.chat_dialog.toPlainText()


__all__ = [
    "_SysMetrics", "_metrics", "OctagonGauge", "LogWidget",
    "NotificationFeedWidget", "ChatDialogWidget", "DualChannelPanel",
    "FileDropZone", "_DropCanvas",
    "_file_category", "_fmt_size", "_FILE_ICONS", "_EXT_TO_CAT",
]

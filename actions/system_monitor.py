"""
System Monitor — controlli delle metriche in background con supporto per avvisi vocali.
Zero chiamate a sottoprocessi su tutte le piattaforme — utilizza solo ctypes/pynvml/psutil/wmi.
"""
import ctypes
import platform
import time

import psutil
import random

_OS = platform.system()  # "Windows" | "Darwin" | "Linux"

DEFAULT_THRESHOLDS = {
    "cpu":  90.0,
    "ram":  90.0,
    "temp": 85.0,
    "gpu":  95.0,
}

_COOLDOWN   = 300
_CPU_STREAK = 3

# ── Cache DLL NVML (Windows: nvml.dll, Linux: libnvidia-ml.so.1) ─────────────
_nvml_lib: object = None
_nvml_ok:  object = None   # None=non testato  True=funziona  False=non disponibile

_pynvml_lib: object = None
_pynvml_h:   object = None
_pynvml_ok:  object = None  # None=non testato  True=funziona  False=non disponibile

_wmi_conn: object = None
_wmi_ok:   object = None    # None=non testato  True=funziona  False=non disponibile


def _nvml_gpu() -> float:
    """GPU utilisation via NVML — zero subprocess on all platforms."""
    global _nvml_lib, _nvml_ok
    if _nvml_ok is False:
        return -1.0
    try:
        class _Util(ctypes.Structure):
            _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]

        if _nvml_lib is None:
            if _OS == "Windows":
                candidates = ("nvml", r"C:\Windows\System32\nvml.dll")
                _load = ctypes.WinDLL
            else:
                candidates = (
                    "libnvidia-ml.so.1",
                    "libnvidia-ml.so",
                    "libnvidia-ml.dylib",
                )
                _load = ctypes.CDLL
            for name in candidates:
                try:
                    lib = _load(name)
                    lib.nvmlInit_v2()
                    _nvml_lib = lib
                    break
                except Exception:
                    continue

        if _nvml_lib is None:
            _nvml_ok = False
            return -1.0

        dev = ctypes.c_void_p()
        _nvml_lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(dev))
        u = _Util()
        _nvml_lib.nvmlDeviceGetUtilizationRates(dev, ctypes.byref(u))
        _nvml_ok = True
        return float(u.gpu)
    except Exception:
        _nvml_ok = False
        return -1.0


def _pynvml_gpu() -> float:
    """GPU utilisation via pynvml python package with cached initialization."""
    global _pynvml_lib, _pynvml_h, _pynvml_ok
    if _pynvml_ok is False:
        return -1.0
    try:
        if _pynvml_lib is None:
            import pynvml  # type: ignore
            pynvml.nvmlInit()
            _pynvml_lib = pynvml
            _pynvml_h = pynvml.nvmlDeviceGetHandleByIndex(0)
            _pynvml_ok = True
        return float(_pynvml_lib.nvmlDeviceGetUtilizationRates(_pynvml_h).gpu)
    except Exception:
        _pynvml_ok = False
        return -1.0


def _get_gpu_usage() -> float:
    gpu = _pynvml_gpu()
    if gpu >= 0:
        return gpu
    return _nvml_gpu()


import threading as _threading
_wmi_tls = _threading.local()


def _wmi_cpu_temp() -> float:
    """Windows ACPI CPU temperature via thread-local WMI COM connection (thread-safe)."""
    global _wmi_ok
    if _wmi_ok is False or _OS != "Windows":
        return -1.0
    try:
        conn = getattr(_wmi_tls, "conn", None)
        if conn is None:
            try:
                import pythoncom  # type: ignore
                pythoncom.CoInitialize()
            except Exception:
                pass
            import wmi  # type: ignore
            conn = wmi.WMI(namespace="root/wmi")
            _wmi_tls.conn = conn
        tz = conn.MSAcpi_ThermalZoneTemperature()
        if tz:
            _wmi_ok = True
            return (tz[0].CurrentTemperature / 10.0) - 273.15
        _wmi_ok = False
        return -1.0
    except Exception:
        _wmi_ok = False
        return -1.0


def _get_cpu_temp() -> float:
    # psutil — funziona su Linux; occasionalmente su Windows con driver appropriati
    try:
        temps = psutil.sensors_temperatures()
        if temps:
            for name in ["coretemp", "k10temp", "cpu_thermal", "acpitz",
                         "cpu-thermal", "zenpower", "it8688"]:
                if name in temps and temps[name]:
                    return temps[name][0].current
            for entries in temps.values():
                if entries:
                    return entries[0].current
    except Exception:
        pass

    # Windows: modulo wmi (COM puro Python, zero sottoprocessi)
    if _OS == "Windows":
        temp = _wmi_cpu_temp()
        if temp > 0:
            return temp

    return -1.0


def get_system_status() -> dict:
    """Istantanea delle metriche di sistema correnti per il tool system_status."""
    cpu  = psutil.cpu_percent(interval=0.2)
    ram  = psutil.virtual_memory()
    temp = _get_cpu_temp()
    gpu  = _get_gpu_usage()

    boot_time   = psutil.boot_time()
    uptime_secs = time.time() - boot_time
    uptime_h    = int(uptime_secs // 3600)
    uptime_m    = int((uptime_secs % 3600) // 60)

    return {
        "cpu_percent":   round(cpu, 1),
        "ram_percent":   round(ram.percent, 1),
        "ram_used_gb":   round(ram.used   / 1024 ** 3, 1),
        "ram_total_gb":  round(ram.total  / 1024 ** 3, 1),
        "cpu_temp_c":    round(temp, 1) if temp > 0 else None,
        "gpu_percent":   round(gpu,  1) if gpu  >= 0 else None,
        "uptime":        f"{uptime_h}h {uptime_m}m",
        "process_count": len(psutil.pids()),
    }


class SystemMonitor:
    """
    Monitor con stato — lo stato di cooldown persiste attraverso le riconnessioni di sessione.
    Chiama check() periodicamente; restituisce una stringa [SYSTEM_ALERT] o None.
    """

    def __init__(self, thresholds: dict | None = None):
        self.thresholds   = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
        self._last_alert: dict[str, float] = {}
        self._cpu_streak  = 0

    def _can_alert(self, key: str) -> bool:
        return (time.monotonic() - self._last_alert.get(key, 0)) > _COOLDOWN

    def _record(self, key: str):
        self._last_alert[key] = time.monotonic()

    def check(self) -> str | None:
        try:
            cpu  = psutil.cpu_percent(interval=None)
            ram  = psutil.virtual_memory().percent
            temp = _get_cpu_temp()
            gpu  = _get_gpu_usage()
        except Exception:
            return None

        alerts: list[str] = []

        if cpu >= self.thresholds["cpu"]:
            self._cpu_streak += 1
            if self._cpu_streak >= _CPU_STREAK and self._can_alert("cpu"):
                alerts.append(
                    f"[SYSTEM_ALERT] CPU usage has been critically high ({cpu:.0f}%) "
                    "for several seconds. Warn the user in their language and suggest "
                    "closing heavy applications."
                )
                self._record("cpu")
                self._cpu_streak = 0
        else:
            self._cpu_streak = 0

        if ram >= self.thresholds["ram"] and self._can_alert("ram"):
            alerts.append(
                f"[SYSTEM_ALERT] RAM is at {ram:.0f}% — nearly exhausted. "
                "Warn the user in their language and suggest freeing memory."
            )
            self._record("ram")

        if temp > 0 and temp >= self.thresholds["temp"] and self._can_alert("temp"):
            alerts.append(
                f"[SYSTEM_ALERT] CPU temperature is {temp:.0f}°C — above the safe limit. "
                "Warn the user in their language and advise reducing system load "
                "or checking cooling."
            )
            self._record("temp")

        if gpu >= 0 and gpu >= self.thresholds["gpu"] and self._can_alert("gpu"):
            alerts.append(
                f"[SYSTEM_ALERT] GPU load is at {gpu:.0f}%. "
                "Briefly inform the user in their language."
            )
            self._record("gpu")

        return " ".join(alerts) if alerts else None


# Alias per retrocompatibilità trasparente con il resto dei moduli
def get_jarvis_startup_report(user_name: str = "Romano") -> str:
    """Genera un briefing dinamico di avvio in stile J.A.R.V.I.S. con saluto contestuale all'orario,
    metriche hardware reali tramite _metrics e frasi di ingaggio variate."""
    # Rileva l'orario per selezionare un saluto contestuale ma vario
    hour = time.localtime().tm_hour
    if 5 <= hour < 12:
        greetings = [
            f"Buongiorno, {user_name}.",
            f"Bentornato, {user_name}.",
            f"Sistemi attivi per la sessione mattutina, {user_name}."
        ]
    elif 12 <= hour < 18:
        greetings = [
            f"Buon pomeriggio, {user_name}.",
            f"Auguro un pomeriggio produttivo, {user_name}.",
            f"Sistemi operativi per la sessione pomeridiana, {user_name}."
        ]
    else:
        greetings = [
            f"Buonasera, {user_name}.",
            f"Lavoro ininterrotto anche stasera, {user_name}?",
            f"Sistemi pronti per la sessione serale, {user_name}."
        ]

    greeting = random.choice(greetings)

    # Cattura lo snapshot dei sistemi tramite il modulo integrato
    try:
        from ui_components.widgets import _metrics
        snap = _metrics.snapshot()
        cpu = snap.get("cpu", 0.0)
        mem = snap.get("mem", 0.0)
        gpu = snap.get("gpu", -1.0)
    except Exception:
        cpu = psutil.cpu_percent(interval=None) if hasattr(psutil, "cpu_percent") else 12.0
        mem = psutil.virtual_memory().percent if hasattr(psutil, "virtual_memory") else 45.0
        gpu = -1.0

    if mem == 0.0:
        try:
            mem = psutil.virtual_memory().percent
            cpu = psutil.cpu_percent(interval=None)
        except Exception:
            pass

    gpu_str = f"Accelerazione grafica attiva al {gpu:.0f}%." if gpu >= 0 else "Sottosistema grafico in stato nominale."

    # Pool di varianti per la diagnostica hardware
    status_templates = [
        f"Diagnostica completata. CPU al {cpu:.0f}%, memoria RAM al {mem:.0f}%. {gpu_str}",
        f"Tutti i protocolli primari rispondono correttamente. Carico processore al {cpu:.0f}%, RAM occupata al {mem:.0f}%. {gpu_str}",
        f"Integrità dei sistemi verificata. CPU stabile al {cpu:.0f}%, RAM al {mem:.0f}%. {gpu_str}",
        f"Rapporto di sistema: CPU al {cpu:.0f}%, RAM al {mem:.0f}%. {gpu_str} Memoria a lungo termine sincronizzata."
    ]

    status_text = random.choice(status_templates)

    # Pool di frasi di chiusura / ingaggio
    closings = [
        "Quali disposizioni abbiamo per oggi?",
        "Da dove desidera cominciare?",
        "Come posso assisterla in questa sessione?",
        "In attesa di istruzioni, signore.",
        "A cosa ci dedichiamo adesso?"
    ]

    closing_text = random.choice(closings)

    # Assemblaggio finale dinamico
    report = f"{greeting} {status_text} {closing_text}"
    return report


def get_dynamic_boot_status(assistant_name: str = None) -> str:
    """Restituisce il report di avvio stile J.A.R.V.I.S. con il nome utente configurato."""
    try:
        from memory.config_manager import get_user_name
        uname = get_user_name() or "Romano"
    except Exception:
        uname = "Romano"
    return get_jarvis_startup_report(user_name=uname)

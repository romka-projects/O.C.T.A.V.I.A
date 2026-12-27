# computer_settings.py
import json
import re
import sys
import time
import subprocess
import platform
from pathlib import Path

_real_pyautogui = None
_PYAUTOGUI = True

def _get_pyautogui():
    global _real_pyautogui, _PYAUTOGUI
    if _real_pyautogui is None:
        try:
            import pyautogui as _pg
            _pg.FAILSAFE = True
            _pg.PAUSE    = 0.05
            _real_pyautogui = _pg
        except ImportError:
            _PYAUTOGUI = False
            raise RuntimeError("PyAutoGUI not installed. Run: pip install pyautogui")
    return _real_pyautogui

class _PyAutoGUIProxy:
    def __getattr__(self, name):
        pg = _get_pyautogui()
        return getattr(pg, name)
    def __bool__(self):
        try:
            _get_pyautogui()
            return True
        except Exception:
            return False

pyautogui = _PyAutoGUIProxy()

from core import confirm
from core.undo import push_undo

_OS = platform.system()  # "Windows" | "Darwin" | "Linux"

if _OS == "Windows":
    _WIN_HIDE: dict = {"creationflags": subprocess.CREATE_NO_WINDOW}
else:
    _WIN_HIDE: dict = {}


def _get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

def _get_macos_wifi_interface() -> str:
    try:
        result = subprocess.run(
            ["networksetup", "-listallhardwareports"],
            capture_output=True, text=True, timeout=5
        )
        lines = result.stdout.splitlines()
        for i, line in enumerate(lines):
            if "Wi-Fi" in line or "AirPort" in line:
                for j in range(i, min(i + 4, len(lines))):
                    if lines[j].startswith("Device:"):
                        return lines[j].split(":", 1)[1].strip()
    except Exception:
        pass
    return "en0" 

def volume_up():
    if _OS == "Windows":
        for _ in range(5): pyautogui.press("volumeup")
    elif _OS == "Darwin":
        subprocess.run(["osascript", "-e",
            "set volume output volume (output volume of (get volume settings) + 10)"],
            capture_output=True)
    else:
        subprocess.run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", "+10%"],
            capture_output=True)

def volume_down():
    if _OS == "Windows":
        for _ in range(5): pyautogui.press("volumedown")
    elif _OS == "Darwin":
        subprocess.run(["osascript", "-e",
            "set volume output volume (output volume of (get volume settings) - 10)"],
            capture_output=True)
    else:
        subprocess.run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", "-10%"],
            capture_output=True)

def volume_mute():
    if _OS == "Windows":
        pyautogui.press("volumemute")
    elif _OS == "Darwin":
        subprocess.run(["osascript", "-e", "set volume with output muted"],
            capture_output=True)
    else:
        subprocess.run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"],
            capture_output=True)

def volume_get() -> int | None:
    """Volume master corrente 0-100, o None se questa piattaforma non lo indica.

    L\'annullamento (undo) ha bisogno di un valore "prima", e leggerne uno è economico su ogni SO che
    supportiamo. Dove non è leggibile, l\'azione semplicemente non viene registrata come
    annullabile — un annullamento errato è peggio di nessun annullamento."""
    try:
        if _OS == "Windows":
            import math
            from ctypes import cast, POINTER
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
            devices   = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            vol       = cast(interface, POINTER(IAudioEndpointVolume))
            db        = vol.GetMasterVolumeLevel()
            if db <= -65.0:
                return 0
            return max(0, min(100, round(10 ** (db / 20) * 100)))
        if _OS == "Darwin":
            r = subprocess.run(["osascript", "-e", "output volume of (get volume settings)"],
                               capture_output=True, text=True, timeout=5)
            return max(0, min(100, int(r.stdout.strip())))
        r = subprocess.run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"],
                           capture_output=True, text=True, timeout=5)
        m = re.search(r"(\d+)%", r.stdout)
        return max(0, min(100, int(m.group(1)))) if m else None
    except Exception:
        return None


def brightness_get() -> int | None:
    """Luminosità corrente 0-100, o None dove non può essere letta."""
    try:
        if _OS == "Windows":
            r = subprocess.run(
                ["powershell", "-Command",
                 "(Get-WmiObject -Namespace root/wmi -Class WmiMonitorBrightness)"
                 ".CurrentBrightness"],
                capture_output=True, text=True, timeout=5, **_WIN_HIDE
            )
            return max(0, min(100, int(r.stdout.strip())))
        if _OS == "Linux" and subprocess.run(
                ["which", "brightnessctl"], capture_output=True).returncode == 0:
            cur = int(subprocess.run(["brightnessctl", "get"],
                                     capture_output=True, text=True, timeout=5).stdout.strip())
            mx  = int(subprocess.run(["brightnessctl", "max"],
                                     capture_output=True, text=True, timeout=5).stdout.strip())
            return max(0, min(100, round(cur * 100 / mx))) if mx else None
    except Exception:
        pass
    return None


def brightness_set(value: int) -> None:
    """Imposta la luminosità a una percentuale assoluta. Usato solo per ripristinare un valore
    catturato prima di una modifica, quindi è la controparte di annullamento per la coppia up/down."""
    value = max(0, min(100, int(value)))
    if _OS == "Windows":
        subprocess.run(
            ["powershell", "-Command",
             "(Get-WmiObject -Namespace root/wmi -Class WmiMonitorBrightnessMethods)"
             f".WmiSetBrightness(1, {value})"],
            capture_output=True, timeout=5, **_WIN_HIDE
        )
    elif _OS == "Linux":
        subprocess.run(["brightnessctl", "set", f"{value}%"], capture_output=True)


def volume_set(value: int):
    value = max(0, min(100, int(value)))
    if _OS == "Windows":
        try:
            import math
            from ctypes import cast, POINTER
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
            devices   = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            vol       = cast(interface, POINTER(IAudioEndpointVolume))
            vol_db    = -65.25 if value == 0 else max(-65.25, 20 * math.log10(value / 100))
            vol.SetMasterVolumeLevel(vol_db, None)
            return
        except Exception as e:
            print(f"[Settings] pycaw failed, using keypress fallback: {e}")
            pyautogui.press("volumemute")
            pyautogui.press("volumemute")
    elif _OS == "Darwin":
        subprocess.run(["osascript", "-e", f"set volume output volume {value}"],
            capture_output=True)
        return
    else:
        subprocess.run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{value}%"],
            capture_output=True)
        return

def brightness_up():
    if _OS == "Darwin":
        subprocess.run(["osascript", "-e",
            'tell application "System Events" to key code 144'],
            capture_output=True)
    elif _OS == "Linux":
        if subprocess.run(["which", "brightnessctl"],
                capture_output=True).returncode == 0:
            subprocess.run(["brightnessctl", "set", "+10%"], capture_output=True)
        else:
            subprocess.run(
                'xrandr --output $(xrandr | grep " connected" | head -1 | cut -d " " -f1)'
                ' --brightness $(python3 -c "import subprocess; '
                'b=float(subprocess.check_output([\"xrandr\",\"--verbose\"]).decode()'
                '.split(\"Brightness:\")[1].split()[0]); print(min(1.0,b+0.1))")',
                shell=True, capture_output=True
            )
    else:
        try:
            subprocess.run(
                ["powershell", "-Command",
                 "(Get-WmiObject -Namespace root/wmi -Class WmiMonitorBrightnessMethods)"
                 ".WmiSetBrightness(1, [math]::Min(100, "
                 "(Get-WmiObject -Namespace root/wmi -Class WmiMonitorBrightness).CurrentBrightness + 10))"],
                capture_output=True, timeout=5, **_WIN_HIDE
            )
        except Exception as e:
            print(f"[Settings] Brightness up failed on Windows: {e}")

def brightness_down():
    if _OS == "Darwin":
        subprocess.run(["osascript", "-e",
            'tell application "System Events" to key code 145'],
            capture_output=True)
    elif _OS == "Linux":
        if subprocess.run(["which", "brightnessctl"],
                capture_output=True).returncode == 0:
            subprocess.run(["brightnessctl", "set", "10%-"], capture_output=True)
        else:
            subprocess.run(
                'xrandr --output $(xrandr | grep " connected" | head -1 | cut -d " " -f1)'
                ' --brightness $(python3 -c "import subprocess; '
                'b=float(subprocess.check_output([\"xrandr\",\"--verbose\"]).decode()'
                '.split(\"Brightness:\")[1].split()[0]); print(max(0.1,b-0.1))")',
                shell=True, capture_output=True
            )
    else:
        try:
            subprocess.run(
                ["powershell", "-Command",
                 "(Get-WmiObject -Namespace root/wmi -Class WmiMonitorBrightnessMethods)"
                 ".WmiSetBrightness(1, [math]::Max(0, "
                 "(Get-WmiObject -Namespace root/wmi -Class WmiMonitorBrightness).CurrentBrightness - 10))"],
                capture_output=True, timeout=5, **_WIN_HIDE
            )
        except Exception as e:
            print(f"[Settings] Brightness down failed on Windows: {e}")


def _send_media_vk(vk_code: int, fallback_key: str):
    if _OS == "Windows":
        try:
            import ctypes
            ctypes.windll.user32.keybd_event(vk_code, 0, 0, 0)
            time.sleep(0.04)
            ctypes.windll.user32.keybd_event(vk_code, 0, 2, 0)
            return
        except Exception:
            pass
    if _PYAUTOGUI:
        try:
            pyautogui.press(fallback_key)
        except Exception:
            pass

def media_play_pause():
    _send_media_vk(0xB3, "playpause")

def pause_video():
    media_play_pause()

def media_next_track():
    _send_media_vk(0xB0, "nexttrack")

def media_prev_track():
    _send_media_vk(0xB1, "prevtrack")

def media_stop():
    _send_media_vk(0xB2, "stop")


def lock_screen():
    if _OS == "Windows":
        pyautogui.hotkey("win", "l")
    elif _OS == "Darwin":
        subprocess.run(["pmset", "displaysleepnow"], capture_output=True)
    else:
        for cmd in [
            ["gnome-screensaver-command", "-l"],
            ["xdg-screensaver", "lock"],
            ["loginctl", "lock-session"],
        ]:
            if subprocess.run(["which", cmd[0]], capture_output=True).returncode == 0:
                subprocess.run(cmd, capture_output=True)
                return


def sleep_display():
    if _OS == "Windows":
        try:
            import ctypes
            ctypes.windll.user32.SendMessageW(0xFFFF, 0x0112, 0xF170, 2)
        except Exception as e:
            print(f"[Settings] sleep_display failed: {e}")
    elif _OS == "Darwin":
        subprocess.run(["pmset", "displaysleepnow"], capture_output=True)
    else:
        subprocess.run(["xset", "dpms", "force", "off"], capture_output=True)


def dark_mode():
    if _OS == "Darwin":
        subprocess.run(["osascript", "-e",
            'tell app "System Events" to tell appearance preferences '
            'to set dark mode to not dark mode'],
            capture_output=True)
    elif _OS == "Windows":
        try:
            import winreg
            key_path = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Themes\Personalize"
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_ALL_ACCESS)
            current, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            winreg.SetValueEx(key, "AppsUseLightTheme", 0, winreg.REG_DWORD, 1 - current)
            winreg.SetValueEx(key, "SystemUsesLightTheme", 0, winreg.REG_DWORD, 1 - current)
            winreg.CloseKey(key)
        except Exception as e:
            print(f"[Settings] dark_mode registry failed: {e}")
    else:
        try:
            result = subprocess.run(
                ["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"],
                capture_output=True, text=True
            )
            current = result.stdout.strip()
            new_scheme = "'default'" if "dark" in current else "'prefer-dark'"
            subprocess.run(
                ["gsettings", "set", "org.gnome.desktop.interface", "color-scheme", new_scheme],
                capture_output=True
            )
        except Exception as e:
            print(f"[Settings] dark_mode Linux failed: {e}")

def toggle_wifi():
    if _OS == "Darwin":
        iface = _get_macos_wifi_interface()
        result = subprocess.run(
            ["networksetup", "-getairportpower", iface],
            capture_output=True, text=True
        )
        state = "off" if "On" in result.stdout else "on"
        subprocess.run(["networksetup", "-setairportpower", iface, state],
            capture_output=True)
    elif _OS == "Windows":
        try:
            subprocess.run(
                ["powershell", "-Command",
                 "$adapter = Get-NetAdapter | Where-Object {$_.PhysicalMediaType -eq 'Native 802.11'};"
                 "if ($adapter.Status -eq 'Up') { Disable-NetAdapter -Name $adapter.Name -Confirm:$false }"
                 "else { Enable-NetAdapter -Name $adapter.Name -Confirm:$false }"],
                capture_output=True, timeout=10, **_WIN_HIDE
            )
        except Exception as e:
            print(f"[Settings] toggle_wifi Windows failed: {e}")
    else:
        try:
            result = subprocess.run(["nmcli", "radio", "wifi"], capture_output=True, text=True)
            state  = "off" if "enabled" in result.stdout else "on"
            subprocess.run(["nmcli", "radio", "wifi", state], capture_output=True)
        except Exception as e:
            print(f"[Settings] toggle_wifi Linux failed: {e}")

def restart_computer():
    if _OS == "Windows":
        subprocess.run(["shutdown", "/r", "/t", "10"], capture_output=True, timeout=10, **_WIN_HIDE)
    elif _OS == "Darwin":
        subprocess.run(["osascript", "-e",
            'tell application "System Events" to restart'],
            capture_output=True, timeout=10)
    else:
        subprocess.run(["systemctl", "reboot"], capture_output=True, timeout=10)

def shutdown_computer():
    if _OS == "Windows":
        subprocess.run(["shutdown", "/s", "/t", "10"], capture_output=True, timeout=10, **_WIN_HIDE)
    elif _OS == "Darwin":
        subprocess.run(["osascript", "-e",
            'tell application "System Events" to shut down'],
            capture_output=True, timeout=10)
    else:
        subprocess.run(["systemctl", "poweroff"], capture_output=True, timeout=10)

ACTION_MAP: dict[str, callable] = {
    "volume_up":           volume_up,
    "volume_down":         volume_down,
    "mute":                volume_mute,
    "unmute":              volume_mute,
    "toggle_mute":         volume_mute,
    "brightness_up":       brightness_up,
    "brightness_down":     brightness_down,
    "sleep_display":       sleep_display,
    "screen_off":          sleep_display,
    "pause_video":         media_play_pause,
    "play_pause":          media_play_pause,
    "media_play_pause":    media_play_pause,
    "next_track":          media_next_track,
    "prev_track":          media_prev_track,
    "media_stop":          media_stop,
    "lock_screen":         lock_screen,
    "dark_mode":           dark_mode,
    "toggle_wifi":         toggle_wifi,
    "restart":             restart_computer,
    "shutdown":            shutdown_computer,
}

# ── Cosa richiede un umano, e cosa necessita solo di un annullamento ──────────
#
# La vecchia protezione era `_DANGEROUS_ACTIONS = {"restart", "shutdown"}` controllata
# rispetto a un parametro `confirmed` compilato dal MODELLO — quindi il modello confermava i propri
# arresti di sistema, e tutto il resto (disattivare il Wi-Fi attraverso cui questo assistente
# sta comunicando) non aveva alcuna protezione.
#
# Ora ci sono due liste, e la suddivisione riguarda la reversibilità, non quanto allarmante
# suoni la parola:
#
#   _IRREVERSIBLE — un essere umano preme un pulsante sull'HUD. Nient'altro.
#   tutto il resto — eseguito immediatamente, con un annullamento registrato se può essere annullato.
#
# Chiedere prima di ogni azione rende un assistente inutilizzabile, e ogni
# domanda costa un round trip. L'annullamento è sia più veloce che più sicuro di una richiesta preventiva.
_IRREVERSIBLE = {
    "restart":     ("Riavvia questo computer",
                    "I dati non salvati andranno persi. Il computer si riavvierà in 10 secondi."),
    "shutdown":    ("Spegni questo computer",
                    "I dati non salvati andranno persi. Il computer si spegnerà in 10 secondi."),
    # Non palesemente distruttivo, ed è esattamente il motivo per cui è sfuggito: disattivare
    # il Wi-Fi taglia la connessione stessa dell'assistente alla Live API, impedendogli
    # di ricevere il comando per riattivarlo.
    "toggle_wifi": ("Attiva o disattiva il Wi-Fi",
                    "Se il Wi-Fi viene disattivato, Octavia perderà la connessione e "
                    "non potrà riattivarlo tramite voce."),
}

# Mantenuto affinché qualsiasi codice che importa ancora il vecchio nome continui a funzionare.
_DANGEROUS_ACTIONS = set(_IRREVERSIBLE)


# ── Risoluzione locale dell'intento ──────────────────────────────────────────────────
#
# Questa in passato era un'intera chiamata Gemini supplementare, eseguita ALL'INTERNO del tool: il modello
# Live chiamava computer_settings, e computer_settings chiedeva poi a un secondo
# modello quale azione fosse intesa. Ogni "abbassa il volume" costava due round
# trip — e quando quella seconda chiamata falliva, il fallback era
# `description.lower().replace(" ", "_")`, che trasformava il comando turco per "abbassalo"
# in `sesi_kis`, cioè dritto a "Unknown action".
#
# Nulla qui necessita di un modello linguistico. Il modello Live comprende già la
# frase; aveva solo bisogno del vocabolario, che la dichiarazione del tool ora elenca
# per intero. Ciò che resta è la tolleranza ortografica, e difflib la gestisce in
# microsecondi anziché in ~600 ms e un'unità di quota.
_ALIASES = {
    "volume_up":       ("louder", "raise volume", "turn it up", "increase volume"),
    "volume_down":     ("quieter", "lower volume", "turn it down", "decrease volume"),
    "mute":            ("silence", "sound off", "no sound"),
    "brightness_up":   ("brighter", "raise brightness", "increase brightness"),
    "brightness_down": ("dimmer", "dim", "lower brightness", "decrease brightness"),
    "lock_screen":     ("lock", "lock the pc", "lock computer"),
    "sleep_display":   ("screen off", "turn off the screen", "display off"),
    "dark_mode":       ("night mode", "light mode", "toggle theme"),
    "toggle_wifi":     ("wifi", "wi-fi", "internet off", "internet on"),
    "media_play_pause": ("play", "pause", "play music", "pause music", "stop music", "riproduci", "pausa", "musica", "spotify"),
    "next_track":       ("next", "next track", "next song", "skip", "prossima canzone", "traccia successiva", "brano successivo"),
    "prev_track":       ("previous", "prev track", "previous song", "canzone precedente", "traccia precedente", "brano precedente"),
    "media_stop":       ("stop media", "stop playback", "ferma musica"),
    "shutdown":        ("power off", "turn off the computer", "switch off the pc"),
    "restart":         ("reboot", "restart the pc"),
}

_VALUE_ACTIONS = {"volume_set"}


def _normalise(text: str) -> str:
    return (text or "").strip().lower().replace("-", "_").replace(" ", "_")


def _detect_action(description: str) -> dict:
    """Risolve una descrizione in testo libero in un nome di azione, localmente.

    Restituisce {"action": name, "value": ...}; `action` è "" quando nulla corrisponde,
    il che viene trasformato dal chiamante in un messaggio che indica i candidati reali — un solo round
    trip, e solo nel caso che comunque ne sarebbe costato uno."""
    raw  = (description or "").strip()
    norm = _normalise(raw)
    if not norm:
        return {"action": "", "value": None}

    known = set(ACTION_MAP) | _VALUE_ACTIONS

    # 1. Già un nome di azione.
    if norm in known:
        return {"action": norm, "value": None}

    low = raw.lower()

    # 2. "set volume to 30", "sesi 30 yap" — un numero accanto a una parola relativa al volume.
    num = re.search(r"(\d{1,3})\s*%?", low)
    if num and any(w in low for w in ("volume", "ses", "sound", "lautstark", "громкость")):
        return {"action": "volume_set", "value": max(0, min(100, int(num.group(1))))}

    # 3. Frasi alias.
    for action, phrases in _ALIASES.items():
        if any(_normalise(p) == norm or p in low for p in phrases):
            return {"action": action, "value": None}

    # 4. Corrispondenza fuzzy sui nomi delle azioni — cattura "fullscren", "volumeup".
    import difflib
    close = difflib.get_close_matches(norm, sorted(known), n=1, cutoff=0.72)
    if close:
        return {"action": close[0], "value": None}

    # 5. Sottostringa: "increase_the_brightness" contiene "brightness".
    for action in sorted(known, key=len, reverse=True):
        if len(action) > 4 and (action in norm or norm in action):
            return {"action": action, "value": None}

    return {"action": "", "value": None}


def _suggest(description: str) -> str:
    """Cosa comunicare al modello quando nulla corrisponde. Indica le azioni reali affinché
    il suo nuovo tentativo vada a buon fine, invece del vecchio vicolo cieco \'Unknown action\'."""
    import difflib
    near = difflib.get_close_matches(_normalise(description),
                                     sorted(ACTION_MAP), n=5, cutoff=0.3)
    hint = ", ".join(near) if near else ", ".join(sorted(ACTION_MAP)[:12])
    return (f"I could not match '{description}' to a computer action. "
            f"Call computer_settings again with an exact `action` from: {hint}.")

def computer_settings(
    parameters: dict = None,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    if not _PYAUTOGUI:
        return "pyautogui is not installed. Run: pip install pyautogui"

    params      = parameters or {}
    raw_action  = params.get("action", "").strip()
    description = params.get("description", "").strip()
    value       = params.get("value", None)

    if not raw_action and description:
        detected   = _detect_action(description)
        raw_action = detected.get("action", "")
        if value is None:
            value = detected.get("value")

    action = raw_action.lower().strip().replace(" ", "_").replace("-", "_")

    if not action:
        return _suggest(description or raw_action)

    print(f"[Settings] Action: {action}  Value: {value}  OS: {_OS}")
    if player:
        player.write_log(f"[Settings] {action}")

    # ── La protezione (gate) ──────────────────────────────────────────────────
    # Un essere umano preme un pulsante, altrimenti non viene eseguito. Il modello non può più
    # scrivere la propria autorizzazione, e l'azione stessa viene affidata alla UI
    # piuttosto che eseguita qui — quindi ritornare in anticipo non è un "rifiuto", ma un
    # "parcheggiato finché qualcuno non dice di sì".
    if action in _IRREVERSIBLE:
        title, detail = _IRREVERSIBLE[action]
        func = ACTION_MAP.get(action)
        if func is None:
            return f"Unknown action: '{raw_action}'."
        if confirm.pending_title():
            return ("There is already a confirmation waiting on screen. "
                    "Ask the user to answer that one first.")
        return confirm.request(
            key=action, title=title, detail=detail,
            run=lambda f=func, a=action: (f(), f"{a} done.")[1],
        )

    if action == "volume_set":
        try:
            target = int(value if value is not None else 50)
            before = volume_get()
            volume_set(target)
            if before is not None:
                push_undo(f"volume {before}% → {target}%",
                          lambda b=before: (volume_set(b), f"Back to {b}%.")[1])
            return f"Volume set to {target}%."
        except Exception as e:
            return f"Could not set volume: {e}"


    func = ACTION_MAP.get(action)
    if not func:
        return _suggest(raw_action or description)

    # ── Cattura il "prima" in modo che la modifica possa essere annullata ─────
    # Leggi-poi-scrivi è l'intero meccanismo per le impostazioni: non c'è alcun inverso
    # intelligente da calcolare, solo un valore da ricordare. Se la piattaforma non
    # comunica il valore corrente, non viene registrato nulla — un annullamento che ripristina
    # un valore ipotizzato è peggio di nessun annullamento.
    _before = None
    if action in ("volume_up", "volume_down", "mute", "unmute", "toggle_mute"):
        _before = ("volume", volume_get())
    elif action in ("brightness_up", "brightness_down"):
        _before = ("brightness", brightness_get())

    try:
        func()
    except Exception as e:
        print(f"[Settings] Action failed ({action}): {e}")
        return f"Action failed ({action}): {e}"

    if _before:
        kind, old = _before
        if old is not None:
            if kind == "volume":
                push_undo(f"volume ({action})",
                          lambda b=old: (volume_set(b), f"Volume back to {b}%.")[1])
            elif kind == "brightness":
                push_undo(f"brightness ({action})",
                          lambda b=old: (brightness_set(b), f"Brightness back to {b}%.")[1])
    elif action == "dark_mode":
        # Un semplice toggle: chiamarlo di nuovo costituisce l'annullamento.
        push_undo("dark mode toggled",
                  lambda: (dark_mode(), "Theme switched back.")[1])

    return f"Done: {action}."


# ── Dichiarazione Tool (rilevato automaticamente da core/action_loader.py) ──────────────
TOOL = {
    "name": "computer_settings",
    "description": "Controls OS-level hardware and system settings (volume, brightness, wifi, power, dark mode). DO NOT use this tool for keyboard typing, mouse clicks, or window operations.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": (
                    "The exact action. Prefer this over `description` — pick one of: "
                    "volume_up | volume_down | volume_set | mute | unmute | toggle_mute | "
                    "media_play_pause | next_track | prev_track | media_stop | "
                    "brightness_up | brightness_down | sleep_display | lock_screen | "
                    "dark_mode | toggle_wifi | restart | shutdown"
                )
            },
            "description": {
                "type": "STRING",
                "description": (
                    "Fallback only, when no action name above fits. "
                    "Resolved locally — no extra model call."
                )
            },
            "value": {
                "type": "STRING",
                "description": "Optional value: volume level 0-100."
            }
        },
        "required": []
    },
    "handler": computer_settings,
}

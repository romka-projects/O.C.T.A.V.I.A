"""
dashboard/server.py — Dashboard HTTP locale di Octavia

HTTP semplice su porta 8000 (nessun avviso SSL, nessun problema di firewall).
Sicurezza a livello applicativo: AES-256-CBC con chiave derivata dalla chiave di sessione.
CryptoJS viene scaricato automaticamente una volta e servito localmente — nessun CDN necessario successivamente.

Installazione dipendenze:  pip install fastapi "uvicorn[standard]" cryptography
"""

import asyncio
import base64
import hashlib
import ipaddress
import json
import re
import secrets
import socket
import string
import time
import urllib.parse
import webbrowser
from pathlib import Path

from core.logger import get_logger
from core.message_channels import (
    CHANNEL_CHAT,
    CHANNEL_NOTIFICATION,
    make_chat_record,
    make_notification_record,
)
from core.pomodoro import PomodoroEngine

logger = get_logger("core")

_DEPS_OK = False
try:
    from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request
    from fastapi.responses import HTMLResponse, JSONResponse, FileResponse, StreamingResponse
    import uvicorn
    _DEPS_OK = True
except ImportError:
    pass

# python-multipart è richiesto per il caricamento file — dipendenza opzionale
_UPLOAD_OK = False
try:
    from fastapi import UploadFile, File as FastAPIFile
    _UPLOAD_OK = True
except Exception:
    pass

BASE_DIR    = Path(__file__).resolve().parent.parent
STATIC_DIR  = Path(__file__).parent / "static"
PORT        = 8000
MAX_UPLOAD_MB = 500


def _make_uploads_dir() -> Path:
    """Restituisce (e crea) la cartella di upload multipiattaforma."""
    for candidate in [
        Path.home() / "Downloads" / "Octavia Uploads",
        Path.home() / "Documents" / "Octavia Uploads",
        BASE_DIR / "uploads",
    ]:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            return candidate
        except Exception:
            pass
    return BASE_DIR / "uploads"


UPLOADS_DIR = _make_uploads_dir()

_KEY_CHARS = [c for c in (string.ascii_uppercase + string.digits)
              if c not in ('O', 'I', 'L', '0', '1')]

# ── AES-256-CBC ───────────────────────────────────────────────────────────────
_AES_SALT = b'OCTAVIA-DASHBOARD-v1'


def _derive_key(session_key: str) -> bytes:
    """SHA-256(sessionKey‖salt) → chiave AES-256 a 32 byte (microsecondi, nessun PBKDF2 necessario)."""
    return hashlib.sha256(session_key.encode('utf-8') + _AES_SALT).digest()


def _decrypt_cbc(aes_key: bytes, enc_b64: str) -> str:
    """Decrypt base64(IV[16] ‖ ciphertext) with AES-256-CBC + PKCS7."""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.primitives import padding as sym_pad
    raw      = base64.b64decode(enc_b64)
    iv, ct   = raw[:16], raw[16:]
    dec      = Cipher(algorithms.AES(aes_key), modes.CBC(iv)).decryptor()
    padded   = dec.update(ct) + dec.finalize()
    unpadder = sym_pad.PKCS7(128).unpadder()
    return (unpadder.update(padded) + unpadder.finalize()).decode('utf-8')


# ── CryptoJS (scaricato automaticamente una volta, servito in locale) ──────────────
_CRYPTOJS_CDN  = ("https://cdnjs.cloudflare.com/ajax/libs/"
                  "crypto-js/4.2.0/crypto-js.min.js")
_CRYPTOJS_FILE = STATIC_DIR / "crypto-js.min.js"


def _ensure_network_access(port: int) -> None:
    """Multipiattaforma, best-effort: apre la porta nel firewall del SO per l'accesso LAN.

    Eseguito in un thread in background — non blocca mai l'avvio di uvicorn.

    Windows : scrive un file .bat, lo esegue con privilegi elevati tramite ShellExecuteW di Windows
              (dialog UAC nativo, garantito che appaia). Configurazione una tantum.
    macOS   : dialogo admin osascript se il firewall delle applicazioni è attivo.
    Linux   : GUI pkexec → sudo -n → stampa il comando manuale come fallback."""
    import sys, subprocess, os, tempfile, threading

    # ── Windows ──────────────────────────────────────────────────────────────
    if sys.platform == "win32":
        import ctypes, time

        port_rule = f"Octavia Dashboard Port {port}"
        prog_rule  = "Octavia Dashboard Python"
        py_exe     = sys.executable

        def _netsh_rule_exists(name: str) -> bool:
            try:
                r = subprocess.run(
                    ["netsh", "advfirewall", "firewall", "show", "rule", f"name={name}"],
                    capture_output=True, text=True, timeout=5,
                )
                return r.returncode == 0 and "No rules match" not in r.stdout
            except Exception:
                return False

        def _network_is_public() -> bool:
            try:
                r = subprocess.run(
                    ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                     "(Get-NetConnectionProfile | "
                     "Where-Object {$_.NetworkCategory -eq 'Public'} | "
                     "Measure-Object).Count"],
                    capture_output=True, text=True, timeout=6,
                )
                return r.stdout.strip() not in ("", "0")
            except Exception:
                return False

        need_port    = not _netsh_rule_exists(port_rule)
        need_prog    = not _netsh_rule_exists(prog_rule)
        need_private = _network_is_public()

        # Sicurezza: non convertire mai automaticamente reti Public (es. Wi-Fi pubblici) in Private
        # e applica regole firewall solo sul profilo Private senza script .bat temporanei in %TEMP%.
        if not need_port and not need_prog:
            return  # già completamente configurato

        netsh_cmds: list[list[str]] = []
        if need_port:
            netsh_cmds.append([
                "netsh", "advfirewall", "firewall", "add", "rule",
                f"name={port_rule}", "protocol=TCP", "dir=in",
                f"localport={port}", "profile=private", "action=allow",
            ])
        if need_prog:
            netsh_cmds.append([
                "netsh", "advfirewall", "firewall", "add", "rule",
                f"name={prog_rule}", "dir=in", "profile=private",
                "action=allow", f"program={py_exe}", "enable=yes",
            ])

        # Tenta l'esecuzione diretta senza shell=True (ha successo se già amministratore)
        all_ok = True
        for cmd in netsh_cmds:
            try:
                r = subprocess.run(cmd, capture_output=True, timeout=8)
                if r.returncode != 0:
                    all_ok = False
                    break
            except Exception:
                all_ok = False
                break
        if all_ok:
            print(f"[Dashboard] Firewall configured for port {port} (private profile).")
            return

        # Elevazione UAC diretta su netsh.exe senza scrivere file .bat in %TEMP% (no TOCTOU)
        print("[Dashboard] One-time network setup required (private profile only).")
        try:
            for cmd in netsh_cmds:
                params_str = subprocess.list2cmdline(cmd[1:])
                ctypes.windll.shell32.ShellExecuteW(
                    None, "runas", "netsh.exe", params_str, None, 0,
                )
        except Exception as e:
            print(f"[Dashboard] Firewall setup error: {e}")
        return

    # ── macOS ─────────────────────────────────────────────────────────────────
    if sys.platform == "darwin":
        import shlex
        fw_ctl = "/usr/libexec/ApplicationFirewall/socketfilterfw"
        try:
            r = subprocess.run(
                [fw_ctl, "--getglobalstate"], capture_output=True, text=True, timeout=5,
            )
            if "disabled" in r.stdout.lower():
                return  # firewall disattivato — nulla da fare

            py = sys.executable
            listed = subprocess.run(
                [fw_ctl, "--listapps"], capture_output=True, text=True, timeout=5,
            )
            if py in listed.stdout:
                return  # già consentito

            py_q = shlex.quote(py)
            fw_q = shlex.quote(fw_ctl)
            print("[Dashboard] One-time network setup — enter your password in the macOS dialog.")
            subprocess.run(
                ["osascript", "-e",
                 f'do shell script "{fw_q} --add {py_q} && {fw_q} --unblockapp {py_q}"'
                 f' with administrator privileges'],
                timeout=60,
            )
        except Exception:
            pass  # il firewall di macOS è disattivato per impostazione predefinita — il fallimento silenzioso va bene
        return

    # ── Linux ─────────────────────────────────────────────────────────────────
    def _privileged(cmd: list[str]) -> bool:
        for prefix in (["pkexec"], ["sudo", "-n"]):
            try:
                r = subprocess.run(prefix + cmd, capture_output=True, timeout=30)
                if r.returncode == 0:
                    return True
            except Exception:
                pass
        return False

    try:  # ufw
        r = subprocess.run(["ufw", "status"], capture_output=True, text=True, timeout=5)
        if "active" in r.stdout.lower():
            if _privileged(["ufw", "allow", f"{port}/tcp"]):
                print(f"[Dashboard] ufw: port {port} allowed.")
            else:
                print(f"[Dashboard] Run manually:  sudo ufw allow {port}/tcp")
            return
    except FileNotFoundError:
        pass

    try:  # firewalld
        r = subprocess.run(
            ["firewall-cmd", "--state"], capture_output=True, text=True, timeout=5,
        )
        if "running" in r.stdout.lower():
            ok = (_privileged(["firewall-cmd", "--add-port", f"{port}/tcp", "--permanent"])
                  and _privileged(["firewall-cmd", "--reload"]))
            if ok:
                print(f"[Dashboard] firewalld: port {port} allowed.")
            else:
                print(f"[Dashboard] Run manually:  sudo firewall-cmd --add-port={port}/tcp --permanent && sudo firewall-cmd --reload")
            return
    except FileNotFoundError:
        pass

    try:  # iptables (not persistent but works until reboot)
        r = subprocess.run(["iptables", "-L", "INPUT", "-n"], capture_output=True, timeout=5)
        if r.returncode == 0:
            if _privileged(["iptables", "-A", "INPUT", "-p", "tcp", "--dport", str(port), "-j", "ACCEPT"]):
                print(f"[Dashboard] iptables: port {port} opened.")
            else:
                print(f"[Dashboard] Run manually:  sudo iptables -A INPUT -p tcp --dport {port} -j ACCEPT")
    except FileNotFoundError:
        pass  # assenza di iptables indica probabilmente firewall disattivato — nulla da fare


def _ensure_crypto_js() -> None:
    if _CRYPTOJS_FILE.exists():
        return
    try:
        import urllib.request
        print("[Dashboard] Downloading CryptoJS (one-time setup)…")
        with urllib.request.urlopen(_CRYPTOJS_CDN, timeout=5) as resp:
            _CRYPTOJS_FILE.write_bytes(resp.read())
        print("[Dashboard] CryptoJS cached — will serve locally from now on.")
    except Exception as e:
        print(f"[Dashboard] CryptoJS download failed: {e}")
        print("[Dashboard] Encryption will fall back to CDN load on client.")



# ── helpers ───────────────────────────────────────────────────────────────────

def detect_tailscale_ip() -> str | None:
    """
    Rileva automaticamente un eventuale IP IPv4 attivo nel range CGNAT di Tailscale
    (`100.64.0.0/10`, ossia `100.64.0.0` - `100.127.255.255`) sulle interfacce di rete locali.
    Restituisce None se Tailscale non è attivo.
    """
    try:
        import ipaddress
        import psutil

        for _iface_name, addrs in psutil.net_if_addrs().items():
            for addr in addrs:
                if addr.family == socket.AF_INET and addr.address:
                    try:
                        ip_obj = ipaddress.IPv4Address(addr.address)
                        if ip_obj.packed[0] == 100 and 64 <= ip_obj.packed[1] <= 127:
                            return str(ip_obj)
                    except Exception:
                        continue
    except Exception:
        pass
    return None


def _local_ip() -> str:
    """Restituisce il miglior indirizzo IPv4 visibile sulla LAN, non richiede connessione Internet."""
    # Metodo 1: trucco del routing (veloce, funziona con Internet disponibile)
    for probe in ("8.8.8.8", "1.1.1.1", "192.168.1.1"):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(0.5)
            s.connect((probe, 80))
            ip = s.getsockname()[0]
            s.close()
            if not ip.startswith("127."):
                return ip
        except Exception:
            pass

    # Metodo 2: risoluzione hostname (funziona offline sulla maggior parte dei sistemi)
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if not ip.startswith("127."):
            return ip
    except Exception:
        pass

    # Metodo 3: enumerazione di tutte le interfacce (completamente offline, nessuna dipendenza esterna)
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127.") and not ip.startswith("169.254."):
                return ip
    except Exception:
        pass

    return "127.0.0.1"


def _ensure_certs() -> bool:
    """
    Make sure config/certs holds a TLS key pair, generating a self-signed one the
    first time the dashboard runs.

    The pair is deliberately NOT shipped in the repository. A private key that
    every user downloads is the same as having no private key at all: anyone can
    present a certificate that matches it. Generating locally gives each install
    its own key, costs about a second, and happens exactly once.

    Returns True when a usable pair exists afterwards; False leaves the caller on
    plain HTTP, which still works — the QR code simply encodes http:// instead.
    """
    certs = BASE_DIR / "config" / "certs"
    key_p = certs / "octavia.key"
    crt_p = certs / "octavia.crt"
    if key_p.exists() and crt_p.exists():
        return True

    try:
        import datetime
        import ipaddress
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID
    except ImportError:
        print("[Dashboard] cryptography not installed — serving over plain HTTP.")
        print("[Dashboard] For HTTPS run:  pip install cryptography")
        return False

    try:
        certs.mkdir(parents=True, exist_ok=True)
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

        who = x509.Name([
            x509.NameAttribute(NameOID.COMMON_NAME, "Octavia Dashboard"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Octavia"),
        ])

        # Il SAN copre localhost, mDNS, MagicDNS Tailscale (*.ts.net), IP LAN e interfacce VPN (100.x.y.z).
        alt = [
            x509.DNSName("localhost"),
            x509.DNSName("octavia.local"),
            x509.DNSName("*.ts.net"),
            x509.IPAddress(ipaddress.IPv4Address("127.0.0.1")),
        ]
        seen_ips = {"127.0.0.1"}
        try:
            lan = _local_ip()
            if lan and lan not in seen_ips:
                alt.append(x509.IPAddress(ipaddress.IPv4Address(lan)))
                seen_ips.add(lan)
        except Exception:
            pass

        # Include eventuali IP VPN/Tailscale (100.64.0.0/10) e interfacce locali attive
        try:
            import psutil

            for addrs in psutil.net_if_addrs().values():
                for addr in addrs:
                    if addr.family == socket.AF_INET and addr.address and addr.address not in seen_ips:
                        try:
                            ip_obj = ipaddress.IPv4Address(addr.address)
                            if ip_obj.is_private or (ip_obj.packed[0] == 100 and 64 <= ip_obj.packed[1] <= 127):
                                alt.append(x509.IPAddress(ip_obj))
                                seen_ips.add(addr.address)
                        except Exception:
                            continue
        except Exception:
            pass

        # UTC con fuso orario: datetime.utcnow() è deprecato da Python 3.12 in poi,
        # e il builder normalizza i valori aware a UTC autonomamente.
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (
            x509.CertificateBuilder()
            .subject_name(who)
            .issuer_name(who)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=3650))
            .add_extension(x509.SubjectAlternativeName(alt), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(key, hashes.SHA256())
        )

        key_p.write_bytes(key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        ))
        crt_p.write_bytes(cert.public_bytes(serialization.Encoding.PEM))

        try:
            import os as _os
            _os.chmod(key_p, 0o600)   # best effort — in gran parte ininfluente su Windows
        except Exception:
            pass

        print(f"[Dashboard] Generated a self-signed certificate for this machine: {certs}")
        return True
    except Exception as e:
        print(f"[Dashboard] Certificate generation failed ({e}) — serving over plain HTTP.")
        return False


def _read(name: str) -> str:
    return (STATIC_DIR / name).read_text(encoding="utf-8")


# ── DashboardServer ───────────────────────────────────────────────────────────

class DashboardServer:

    def __init__(self):
        self._ip                          = _local_ip()
        self._tokens: set[str]            = set()
        self._token_keys: dict[str, str]  = {}   # auth_token → session_key
        self._aes_cache:  dict[str, bytes]= {}   # session_key → AES bytes
        self._clients: set[WebSocket]     = set()
        self._history: list[dict]         = []
        self._chat_messages: list[dict]   = []   # ultime 100 righe dialogo puro (channel="chat")
        self._notifications: list[dict]   = []   # ultime 50 notifiche (channel="notification")
        self._command_queue               = asyncio.Queue()
        self._wake_callback               = None
        self._connect_callback            = None
        self._pending_keys: dict[str, float] = {}
        self._device_sessions: dict[str, dict] = {}  # sha256(device_token) → {session_key, created_at, expires_at}
        self._device_token_ttl_s: float = 30.0 * 86400.0
        self._auth_failures: dict[str, list[float]] = {}  # ip → timestamps tentativi falliti
        self._phone_audio_queue: asyncio.Queue    = asyncio.Queue(maxsize=200)
        self._uploads_dir                 = UPLOADS_DIR
        self._pomodoro                    = PomodoroEngine()
        self._trace_recorder              = None
        self._approval_bridge             = None
        self._pilot_waiters: dict[str, asyncio.Future] = {}
        self._pilot_history: list[dict]   = []
        self._login_html                  = _read("login.html")
        self._app_html                    = _read("app.html")
        self.app                          = self._build_app()

    def set_trace_recorder(self, recorder) -> None:
        """Collega un'istanza specifica di TraceRecorder alla dashboard (utile anche nei test)."""
        self._trace_recorder = recorder

    def set_approval_bridge(self, bridge) -> None:
        """Collega un'istanza specifica di RemoteApprovalBridge alla dashboard (utile anche nei test)."""
        self._approval_bridge = bridge

    async def send_pilot_action(
        self,
        action: str,
        target: str = "",
        timeout_sec: float = 12.0,
    ) -> dict:
        """
        Invia un comando `pilot_action` ai client WebSocket Android connessi e attende
        il corrispondente messaggio `pilot_result` entro `timeout_sec`.
        """
        allowed = {"click_text", "scroll_down", "scroll_up", "go_home", "go_back", "read_screen"}
        clean_action = str(action or "").strip().lower()
        clean_target = str(target or "").strip()
        if clean_action not in allowed:
            return {"ok": False, "action": clean_action, "output": f"Azione Pilot non supportata: {clean_action}"}

        clients = list(self._clients)
        if not clients:
            return {"ok": False, "action": clean_action, "output": "Nessuno smartphone Android connesso via WebSocket."}

        action_id = secrets.token_hex(4)
        loop = asyncio.get_running_loop()
        fut: asyncio.Future = loop.create_future()
        self._pilot_waiters[action_id] = fut

        payload = {
            "type": "pilot_action",
            "action_id": action_id,
            "action": clean_action,
            "target": clean_target,
        }
        dead: set[WebSocket] = set()
        sent_any = False
        for ws in clients:
            try:
                await asyncio.wait_for(ws.send_json(payload), timeout=3.0)
                sent_any = True
            except Exception:
                dead.add(ws)
        self._clients -= dead

        if not sent_any:
            self._pilot_waiters.pop(action_id, None)
            return {"ok": False, "action_id": action_id, "action": clean_action, "output": "Impossibile inviare il comando allo smartphone."}

        try:
            res = await asyncio.wait_for(fut, timeout=max(1.0, float(timeout_sec)))
            record = {
                "ok": bool(res.get("ok", False)),
                "action_id": action_id,
                "action": clean_action,
                "target": clean_target,
                "output": str(res.get("output") or ""),
            }
        except asyncio.TimeoutError:
            record = {
                "ok": False,
                "action_id": action_id,
                "action": clean_action,
                "target": clean_target,
                "output": "Timeout: nessuna risposta dallo smartphone Android (verifica che Pilot Mode sia attivo).",
            }
        finally:
            self._pilot_waiters.pop(action_id, None)

        self._pilot_history.append(record)
        if len(self._pilot_history) > 30:
            self._pilot_history = self._pilot_history[-30:]
        return record

    @staticmethod
    def _hash_device_token(dev_tok: str) -> str:
        """Restituisce l'hash SHA-256 del device_token (non conserva mai il segreto in chiaro)."""
        return hashlib.sha256(dev_tok.encode("utf-8")).hexdigest()

    def _register_device_session(self, dev_tok: str, session_key: str) -> None:
        now_t = time.time()
        # Purga eventuali sessioni scadute per evitare accumulo in memoria
        expired = [k for k, v in self._device_sessions.items() if float(v.get("expires_at", 0.0)) <= now_t]
        for k in expired:
            self._device_sessions.pop(k, None)
        tok_hash = self._hash_device_token(dev_tok)
        self._device_sessions[tok_hash] = {
            "session_key": session_key,
            "created_at": now_t,
            "expires_at": now_t + self._device_token_ttl_s,
        }

    def _lookup_device_session(self, dev_tok: str) -> dict | None:
        if not dev_tok:
            return None
        tok_hash = self._hash_device_token(dev_tok)
        rec = self._device_sessions.get(tok_hash)
        if not rec:
            return None
        if float(rec.get("expires_at", 0.0)) <= time.time():
            self._device_sessions.pop(tok_hash, None)
            return None
        return rec

    def set_pomodoro_engine(self, engine: PomodoroEngine) -> None:
        """Collega un'istanza esterna di PomodoroEngine (es. quella di MainWindow) alla dashboard."""
        if engine is not None:
            self._pomodoro = engine

    # ── Gestione chiavi monouso ───────────────────────────────────────────

    def new_key(self, expiry_secs: int = 600) -> str:
        now = time.time()
        self._pending_keys = {k: v for k, v in self._pending_keys.items() if v > now}
        key = ''.join(secrets.choice(_KEY_CHARS) for _ in range(6))
        self._pending_keys[key] = now + expiry_secs
        return key

    def get_dashboard_pin(self) -> str:
        """Restituisce il PIN persistente configurato (generandolo una volta sola se mancante)."""
        from memory.config_manager import get_dashboard_pin

        return get_dashboard_pin(auto_create=True)

    def set_dashboard_pin(self, new_pin: str, *, revoke_existing_tokens: bool = False) -> str:
        """Salva un nuovo PIN persistente e opzionalmente revoca i token attivi."""
        from memory.config_manager import save_dashboard_pin

        saved = save_dashboard_pin(new_pin)
        if revoke_existing_tokens:
            self._tokens.clear()
            self._token_keys.clear()
        return saved

    def regenerate_dashboard_pin(self, *, revoke_existing_tokens: bool = False) -> str:
        """Genera un nuovo PIN persistente a 6 cifre, lo salva e opzionalmente revoca i token."""
        from memory.config_manager import regenerate_dashboard_pin

        saved = regenerate_dashboard_pin(6)
        if revoke_existing_tokens:
            self._tokens.clear()
            self._token_keys.clear()
        return saved

    def _validate_pin(self, entered: str) -> bool:
        """Valida sia il PIN persistente `dashboard_pin` sia eventuali chiavi monouso in `_pending_keys`."""
        clean = str(entered or "").strip().upper()
        if not clean:
            return False

        now = time.time()
        if clean in self._pending_keys and self._pending_keys[clean] > now:
            del self._pending_keys[clean]
            return True

        try:
            persistent_pin = self.get_dashboard_pin()
            if persistent_pin and secrets.compare_digest(clean, persistent_pin.upper()):
                return True
        except Exception:
            pass
        return False

    def get_remote_connection_info(self) -> dict:
        """
        Restituisce tutte le informazioni di connessione remota per la UI desktop e l'app mobile:
        - `pin`: PIN persistente attuale
        - `local_url`: URL LAN locale (`https://...` o `http://...`)
        - `tailscale_url`: URL Tailscale `https://100.x.y.z:<PORTA>` se attivo, altrimenti `None`
        - `qr_payload`: JSON compatto `{"local_url", "tailscale_url", "pin"}` per QR Code Smart
        """
        import json as _json

        pin = self.get_dashboard_pin()
        use_ssl = self._ssl_enabled()
        proto = "https" if use_ssl else "http"
        lan_ip = _local_ip()
        self._ip = lan_ip
        local_url = f"{proto}://{lan_ip}:{PORT}"

        ts_ip = detect_tailscale_ip()
        tailscale_url = f"{proto}://{ts_ip}:{PORT}" if ts_ip else None

        qr_payload = _json.dumps(
            {
                "local_url": local_url,
                "tailscale_url": tailscale_url,
                "pin": pin,
            },
            separators=(",", ":"),
        )
        return {
            "pin": pin,
            "local_url": local_url,
            "tailscale_url": tailscale_url,
            "port": PORT,
            "ssl": use_ssl,
            "qr_payload": qr_payload,
        }

    @staticmethod
    def _ssl_enabled() -> bool:
        certs = BASE_DIR / "config" / "certs"
        return (certs / "octavia.key").exists() and (certs / "octavia.crt").exists()

    def get_url(self) -> str:
        proto = "https" if self._ssl_enabled() else "http"
        return f"{proto}://{self._ip}:{PORT}"

    def get_manual_url(self) -> str:
        """URL per l'inserimento manuale nel browser. Quando HTTPS è attivo, punta alla porta alias (anch'essa HTTPS)."""
        if self._ssl_enabled():
            return f"{self._ip}:{PORT + 1}"
        return f"{self._ip}:{PORT}"

    def _aes_key(self, session_key: str) -> bytes:
        if session_key not in self._aes_cache:
            self._aes_cache[session_key] = _derive_key(session_key)
        return self._aes_cache[session_key]

    def _decrypt(self, token: str, enc_b64: str) -> str | None:
        sk = self._token_keys.get(token)
        if not sk:
            return None
        try:
            return _decrypt_cbc(self._aes_key(sk), enc_b64)
        except Exception:
            return None

    # ── Callback ────────────────────────────────────────────────────────

    def set_wake_callback(self, fn) -> None:
        self._wake_callback = fn

    def set_connect_callback(self, fn) -> None:
        self._connect_callback = fn

    # ── Broadcast & Canali (Dialogo vs Notifiche) ────────────────────────

    def _record_channel_message(self, msg: dict) -> dict:
        """Arricchisce `msg` con `channel` ('chat' | 'notification') e aggiorna le code dedicate."""
        enriched = dict(msg)
        msg_type = str(enriched.get("type", "")).lower()
        explicit_channel = str(enriched.get("channel") or "").lower()

        if explicit_channel in (CHANNEL_CHAT, CHANNEL_NOTIFICATION):
            channel = explicit_channel
        elif msg_type == "log" or enriched.get("speaker") in ("user", "octavia"):
            channel = CHANNEL_CHAT
        elif msg_type in ("notification", "sys", "alert"):
            channel = CHANNEL_NOTIFICATION
        else:
            channel = explicit_channel or ""

        if channel:
            enriched["channel"] = channel

        text = str(enriched.get("text") or "").strip()
        if channel == CHANNEL_NOTIFICATION and text:
            rec = make_notification_record(
                text,
                category=enriched.get("category"),
                ts=enriched.get("ts"),
            )
            if enriched.get("id"):
                rec["id"] = str(enriched["id"])
            enriched.setdefault("id", rec["id"])
            enriched.setdefault("category", rec["category"])
            enriched.setdefault("time", rec["time"])
            enriched.setdefault("ts", rec["ts"])
            self._notifications.append(rec)
            if len(self._notifications) > 50:
                self._notifications = self._notifications[-50:]
        elif channel == CHANNEL_CHAT and text:
            rec = make_chat_record(
                speaker=str(enriched.get("speaker") or "octavia"),
                text=text,
                ts=enriched.get("ts"),
            )
            if enriched.get("id"):
                rec["id"] = str(enriched["id"])
            enriched.setdefault("id", rec["id"])
            enriched.setdefault("time", rec["time"])
            enriched.setdefault("ts", rec["ts"])
            self._chat_messages.append(rec)
            if len(self._chat_messages) > 100:
                self._chat_messages = self._chat_messages[-100:]

        return enriched

    def add_notification(self, text: str, category: str = "SYSTEM") -> dict:
        """Registra in modo sincrono una notifica nella coda (ultime 50) senza sporcare il dialogo."""
        rec = make_notification_record(text, category=category)
        self._notifications.append(rec)
        if len(self._notifications) > 50:
            self._notifications = self._notifications[-50:]
        return rec

    def get_notifications(self) -> list[dict]:
        return list(self._notifications)

    def clear_notifications(self) -> None:
        self._notifications.clear()

    async def broadcast(self, msg: dict) -> None:
        enriched = self._record_channel_message(msg)
        self._history.append(enriched)
        if len(self._history) > 300:
            self._history = self._history[-300:]
        clients = list(self._clients)
        if not clients:
            return
        dead: set[WebSocket] = set()

        async def _send_one(ws: WebSocket) -> None:
            try:
                await asyncio.wait_for(ws.send_json(enriched), timeout=5.0)
            except Exception:
                dead.add(ws)

        await asyncio.gather(*(_send_one(ws) for ws in clients), return_exceptions=True)
        self._clients -= dead

    # ── App FastAPI ───────────────────────────────────────────────────────

    def _build_app(self) -> "FastAPI":
        app = FastAPI(docs_url=None, redoc_url=None)

        # Consente richieste cross-origin da LAN privata, Tailscale CGNAT (100.64-127.x.x) e MagicDNS (*.ts.net)
        try:
            from fastapi.middleware.cors import CORSMiddleware

            app.add_middleware(
                CORSMiddleware,
                allow_origin_regex=(
                    r"^https?://("
                    r"localhost|"
                    r"127\.0\.0\.1|"
                    r"10\.\d+\.\d+\.\d+|"
                    r"172\.(?:1[6-9]|2\d|3[01])\.\d+\.\d+|"
                    r"192\.168\.\d+\.\d+|"
                    r"100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d+\.\d+|"
                    r"[a-zA-Z0-9.-]+\.(?:local|ts\.net)"
                    r")(:\d+)?$"
                ),
                allow_credentials=True,
                allow_methods=["*"],
                allow_headers=["*"],
            )
        except Exception:
            pass

        def _auth(req: Request) -> bool:
            tok = req.headers.get("authorization", "").removeprefix("Bearer ").strip()
            return bool(tok) and tok in self._tokens

        @app.get("/api/health")
        async def health_ep():
            """Health-check leggero per auto-discovery / failover remoto Tailscale."""
            return JSONResponse({
                "ok": True,
                "service": "octavia",
                "port": PORT,
                "ssl": self._ssl_enabled(),
            })

        # Serve CryptoJS dalla cache locale, fallback a redirect su CDN
        @app.get("/static/crypto.js")
        async def serve_crypto():
            if _CRYPTOJS_FILE.exists():
                return FileResponse(str(_CRYPTOJS_FILE),
                                    media_type="application/javascript")
            from fastapi.responses import RedirectResponse
            return RedirectResponse(_CRYPTOJS_CDN)

        @app.get("/manifest.json")
        async def manifest():
            manifest_file = STATIC_DIR / "manifest.json"
            if manifest_file.exists():
                return FileResponse(str(manifest_file), media_type="application/manifest+json")
            return JSONResponse({
                "name": "Octavia AI", "short_name": "Octavia",
                "start_url": "/", "display": "standalone"
            })

        @app.get("/sw.js")
        async def service_worker():
            sw_file = STATIC_DIR / "sw.js"
            if sw_file.exists():
                return FileResponse(str(sw_file), media_type="application/javascript")
            return HTMLResponse("", status_code=404)

        @app.get("/icon.png")
        async def app_icon():
            from fastapi.responses import Response
            for cand in (BASE_DIR / "face.png", BASE_DIR / "config" / "octavia.png", STATIC_DIR / "icon.png"):
                if cand.exists():
                    return FileResponse(str(cand), media_type="image/png")
            # Fallback PNG 1x1 valido (cyan) affinché sw.js cache.addAll('/icon.png') non fallisca mai con 404
            _fallback_png = base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/iZk9HQAAAABJRU5ErkJggg=="
            )
            return Response(content=_fallback_png, media_type="image/png")

        @app.get("/login", response_class=HTMLResponse)
        async def login_page():
            return HTMLResponse(self._login_html)

        @app.get("/", response_class=HTMLResponse)
        async def index():
            # L'autenticazione è gestita lato client tramite il bearer token di sessionStorage.
            # L'autenticazione via header lato server non può funzionare qui perché le navigazioni del browser
            # non inviano header personalizzati (location.href non trasporta Authorization).
            html = (self._app_html
                    .replace("__IP__", self._ip)
                    .replace("__PORT__", str(PORT)))
            return HTMLResponse(html)

        def _check_rate_limit(req: Request) -> bool:
            ip = (req.client.host if req.client else "unknown") or "unknown"
            now_t = time.time()
            recent = [t for t in self._auth_failures.get(ip, []) if now_t - t < 60.0]
            self._auth_failures[ip] = recent
            return len(recent) < 10

        def _note_auth_failure(req: Request) -> None:
            ip = (req.client.host if req.client else "unknown") or "unknown"
            now_t = time.time()
            if len(self._auth_failures) > 512:
                self._auth_failures = {
                    k: [t for t in v if now_t - t < 60.0]
                    for k, v in self._auth_failures.items()
                    if any(now_t - t < 60.0 for t in v)
                }
            recent = [t for t in self._auth_failures.get(ip, []) if now_t - t < 60.0]
            recent.append(now_t)
            self._auth_failures[ip] = recent

        @app.post("/login")
        async def login(req: Request):
            if not _check_rate_limit(req):
                return JSONResponse(
                    {"ok": False, "error": "Troppi tentativi falliti. Riprova tra 60 secondi."},
                    status_code=429,
                )
            body    = await req.json()
            entered = str(body.get("pin", "")).strip().upper()
            if self._validate_pin(entered):
                tok = secrets.token_urlsafe(32)
                self._tokens.add(tok)
                self._token_keys[tok] = entered
                self._aes_key(entered)                   # pre-derivazione e cache
                if self._connect_callback:
                    self._connect_callback()
                asyncio.create_task(self.broadcast(
                    {"type": "sys", "text": "Connessione remota smartphone stabilita."}
                ))
                # Bearer token nel corpo della risposta — nessun cookie necessario (funziona su qualsiasi browser/HTTP)
                return JSONResponse({"ok": True, "token": tok, "device_token": tok})
            _note_auth_failure(req)
            return JSONResponse({"ok": False, "error": "Chiave PIN non valida o scaduta"},
                                status_code=401)

        @app.post("/api/auth/pair")
        async def api_auth_pair(req: Request):
            """Pairing nativo per Octavia Remote Android: valida il PIN persistente o monouso e rilascia `device_token`."""
            if not _check_rate_limit(req):
                return JSONResponse(
                    {"ok": False, "error": "Troppi tentativi falliti. Riprova tra 60 secondi."},
                    status_code=429,
                )
            body = await req.json()
            entered = str(body.get("pin", "")).strip().upper()
            device_name = str(body.get("device_name", "Android Remote")).strip() or "Android Remote"
            if self._validate_pin(entered):
                tok = secrets.token_urlsafe(32)
                self._tokens.add(tok)
                self._token_keys[tok] = entered
                self._aes_key(entered)
                if self._connect_callback:
                    self._connect_callback()
                asyncio.create_task(self.broadcast(
                    {"type": "sys", "text": f"Dispositivo associato: {device_name}."}
                ))
                return JSONResponse({
                    "ok": True,
                    "device_token": tok,
                    "token": tok,
                    "device_name": device_name,
                })
            _note_auth_failure(req)
            return JSONResponse({"ok": False, "error": "Chiave PIN non valida o scaduta"}, status_code=401)

        @app.get("/auto-login")
        async def auto_login(req: Request, key: str = ""):
            """Destinazione codice QR — convalida la chiave monouso o il PIN persistente e crea la sessione."""
            if not _check_rate_limit(req):
                return HTMLResponse("<h3>Troppi tentativi. Riprova tra un minuto.</h3>", status_code=429)
            entered = str(key or "").strip().upper()
            if not entered or not self._validate_pin(entered):
                _note_auth_failure(req)
                return HTMLResponse("""<!DOCTYPE html>
<html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width">
<style>
  body{background:#07090f;color:#dde3ed;font-family:sans-serif;
       display:flex;align-items:center;justify-content:center;height:100vh;margin:0;text-align:center}
  h2{color:#f87171;margin-bottom:12px}p{color:#5e6a7e;font-size:14px}
</style></head>
<body><div><h2>Collegamento Scaduto</h2>
<p>Premi <strong style="color:#dde3ed">Controllo Remoto</strong> in Octavia sul PC per visualizzare un nuovo QR code.</p>
</div></body></html>""", status_code=401)

            tok     = secrets.token_urlsafe(32)
            dev_tok = secrets.token_urlsafe(32)
            self._tokens.add(tok)
            self._token_keys[tok] = entered
            self._aes_key(entered)
            self._register_device_session(dev_tok, entered)

            if self._connect_callback:
                self._connect_callback()
            asyncio.create_task(self.broadcast(
                {"type": "sys", "text": "Connessione remota smartphone stabilita tramite codice QR."}
            ))

            tok_js = json.dumps(tok).replace("</", "<\\/")
            key_js = json.dumps(entered).replace("</", "<\\/")
            dev_js = json.dumps(dev_tok).replace("</", "<\\/")
            return HTMLResponse(f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width">
<style>
  body{{background:#07090f;color:#dde3ed;font-family:sans-serif;
       display:flex;align-items:center;justify-content:center;height:100vh;margin:0;text-align:center}}
  p{{color:#5e6a7e;font-size:14px}}
</style></head>
<body>
<script>
  sessionStorage.setItem('octavia_token',{tok_js});
  sessionStorage.setItem('octavia_key',{key_js});
  localStorage.setItem('octavia_device_token',{dev_js});
  setTimeout(function(){{location.replace('/')}},400);
</script>
<p>Connessione a Octavia in corso…</p>
</body></html>""")

        @app.post("/api/device-login")
        async def device_login_ep(req: Request):
            """Restituisce un nuovo token di autenticazione per un token dispositivo precedentemente associato."""
            if not _check_rate_limit(req):
                return JSONResponse(
                    {"ok": False, "error": "Troppi tentativi falliti. Riprova tra 60 secondi."},
                    status_code=429,
                )
            try:
                body = await req.json()
            except Exception:
                return JSONResponse({"ok": False}, status_code=400)
            dev_tok = (body.get("device_token") or "").strip()
            rec = self._lookup_device_session(dev_tok)
            if not rec:
                _note_auth_failure(req)
                return JSONResponse({"ok": False}, status_code=401)
            session_key = rec["session_key"]
            tok = secrets.token_urlsafe(32)
            self._tokens.add(tok)
            self._token_keys[tok] = session_key
            self._aes_key(session_key)
            if self._connect_callback:
                self._connect_callback()
            asyncio.create_task(self.broadcast(
                {"type": "sys", "text": "Smartphone riconosciuto riconnesso automaticamente."}
            ))
            return JSONResponse({"ok": True, "token": tok, "key": session_key})

        @app.post("/api/revoke-devices")
        async def revoke_devices(req: Request):
            """Invalida tutti i token dispositivo persistenti (azione amministratore)."""
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            count = len(self._device_sessions)
            self._device_sessions.clear()
            return JSONResponse({"ok": True, "revoked": count})

        @app.post("/api/command")
        async def command(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            body  = await req.json()
            token = req.headers.get("authorization", "").removeprefix("Bearer ").strip()
            enc   = body.get("enc", "")
            if enc:
                text = self._decrypt(token, enc)
                if text is None:
                    return JSONResponse({"error": "Decryption failed"}, status_code=400)
            else:
                text = (body.get("text") or "").strip()
            if text:
                await self._command_queue.put(text)
                if self._wake_callback:
                    self._wake_callback()
            return JSONResponse({"ok": True})

        @app.post("/api/wake")
        async def wake_ep(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            if self._wake_callback:
                self._wake_callback()
            return JSONResponse({"ok": True})

        # ── Audio microfono smartphone in tempo reale → Gemini Live ──────────────────────────

        @app.websocket("/ws/phone-audio")
        async def phone_audio_ws(websocket: WebSocket, token: str = ""):
            tok = token.strip()
            if not tok or tok not in self._tokens:
                await websocket.close(code=4001)
                return
            await websocket.accept()
            asyncio.create_task(self.broadcast(
                {"type": "sys", "text": "Microfono smartphone attivo."}
            ))
            try:
                while True:
                    data = await websocket.receive_bytes()
                    try:
                        self._phone_audio_queue.put_nowait(
                            {"data": data, "mime_type": "audio/pcm"}
                        )
                    except asyncio.QueueFull:
                        pass  # scarta il frame anziché bloccare
            except WebSocketDisconnect:
                pass
            finally:
                asyncio.create_task(self.broadcast(
                    {"type": "sys", "text": "Microfono smartphone disattivato."}
                ))

        # ── Condivisione file ──────────────────────────────────────────────────────

        def _safe_filename(raw: str) -> str:
            name = Path(raw).name                          # rimuove i componenti del percorso
            name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip(". ")
            return name or "upload"

        if _UPLOAD_OK:
            @app.post("/api/upload")
            async def upload_file(req: Request, file: UploadFile = FastAPIFile(...)):
                if not _auth(req):
                    return JSONResponse({"error": "Unauthorized"}, status_code=401)

                safe = _safe_filename(file.filename or "upload")
                dest = self._uploads_dir / safe
                stem, suffix = Path(safe).stem, Path(safe).suffix
                counter = 1
                while dest.exists():
                    dest = self._uploads_dir / f"{stem}_{counter}{suffix}"
                    counter += 1

                size = 0
                max_bytes = MAX_UPLOAD_MB * 1024 * 1024
                try:
                    with open(dest, "wb") as fout:
                        while True:
                            chunk = await file.read(65536)
                            if not chunk:
                                break
                            size += len(chunk)
                            if size > max_bytes:
                                fout.close()
                                dest.unlink(missing_ok=True)
                                return JSONResponse(
                                    {"error": f"File too large (max {MAX_UPLOAD_MB} MB)"},
                                    status_code=413,
                                )
                            fout.write(chunk)
                except Exception as exc:
                    try:
                        dest.unlink(missing_ok=True)
                    except Exception:
                        pass
                    return JSONResponse({"error": str(exc)}, status_code=500)

                asyncio.create_task(self.broadcast({
                    "type": "file_received",
                    "name": dest.name,
                    "size": size,
                    "saved_to": str(self._uploads_dir),
                }))
                return JSONResponse({"ok": True, "name": dest.name, "size": size})
        else:
            @app.post("/api/upload")
            async def upload_unavailable(req: Request):
                return JSONResponse(
                    {"error": "File uploads require: pip install python-multipart"},
                    status_code=503,
                )

        @app.get("/api/files")
        async def list_files(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            files = []
            try:
                for f in sorted(
                    (p for p in self._uploads_dir.iterdir() if p.is_file()),
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                ):
                    files.append({"name": f.name, "size": f.stat().st_size})
            except Exception:
                pass
            return JSONResponse({"files": files})

        @app.get("/uploads/{filename}")
        async def download_file(filename: str, token: str = ""):
            # Autenticazione tramite parametro di query — <a download> del browser non può inviare header personalizzati
            tok = token.strip()
            if not tok or tok not in self._tokens:
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            safe = Path(re.sub(r'[/\\]', '', filename)).name
            if not safe or safe in (".", ".."):
                return JSONResponse({"error": "Invalid filename"}, status_code=400)
            base_dir = self._uploads_dir.resolve()
            path = (self._uploads_dir / safe).resolve()
            if not path.is_relative_to(base_dir):
                return JSONResponse({"error": "Forbidden"}, status_code=403)
            if not path.exists() or not path.is_file():
                return JSONResponse({"error": "Not found"}, status_code=404)
            return FileResponse(str(path), filename=safe)

        @app.websocket("/ws")
        async def ws_ep(websocket: WebSocket, token: str = ""):
            tok = token.strip()
            if not tok or tok not in self._tokens:
                await websocket.close(code=4001)
                return
            await websocket.accept()
            self._clients.add(websocket)
            for entry in self._history[-50:]:
                try:
                    await websocket.send_json(entry)
                except Exception:
                    break
            try:
                while True:
                    data = await websocket.receive_json()
                    msg_type = str(data.get("type") or "").strip().lower()
                    if msg_type == "command":
                        enc = data.get("enc", "")
                        t   = self._decrypt(tok, enc) if enc else (data.get("text") or "").strip()
                        if t:
                            await self._command_queue.put(t)
                            if self._wake_callback:
                                self._wake_callback()
                    elif msg_type == "pilot_result":
                        aid = str(data.get("action_id") or "").strip()
                        fut = self._pilot_waiters.get(aid)
                        if fut is not None and not fut.done():
                            fut.set_result(data)
            except WebSocketDisconnect:
                pass
            finally:
                self._clients.discard(websocket)

        # ── Endpoints Streaming Audio & Musica (Proxy per Web Audio API / Widget) ──

        @app.get("/api/music/current")
        async def music_current(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            from music_engine import engine_instance
            track = engine_instance.get_current_track()
            return JSONResponse({
                "ok": True,
                "track": track,
                "state": engine_instance.player.state,
            })

        @app.post("/api/music/control")
        async def music_control(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            from music_engine import engine_instance
            body = await req.json()
            action = body.get("action", "")
            volume = body.get("volume")
            res = engine_instance.control(action, volume=volume)
            asyncio.create_task(self.broadcast({
                "type": "music_state",
                "state": engine_instance.player.state,
                "track": engine_instance.get_current_track(),
            }))
            return JSONResponse(res)

        @app.post("/api/music/play")
        async def music_play(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            from music_engine import engine_instance
            body = await req.json()
            query = body.get("query", "").strip()
            if not query:
                return JSONResponse({"ok": False, "error": "Query vuota"}, status_code=400)
            res = await engine_instance.async_play_query(query)
            if res.get("success"):
                asyncio.create_task(self.broadcast({
                    "type": "music_track_changed",
                    "track": res.get("track"),
                }))
            return JSONResponse(res)

        @app.get("/api/music/proxy")
        async def music_proxy(req: Request, url: str = "", token: str = ""):
            """
            Proxy autenticato dello stream audio ATTIVO (anti-SSRF e anti-file://).
            """
            tok_ok = bool(_auth(req)) or (bool(token.strip()) and token.strip() in self._tokens)
            if not tok_ok:
                return JSONResponse({"error": "Unauthorized"}, status_code=401)

            from music_engine import engine_instance
            import urllib.request
            import urllib.parse

            current = engine_instance.get_current_track() or {}
            active_stream_url = str(current.get("stream_url") or "").strip()
            req_url = url.strip()

            # Consente esclusivamente lo stream attivo corrente (nessun URL arbitrario/SSRF/file://)
            if req_url and req_url != active_stream_url:
                return JSONResponse(
                    {"error": "URL non autorizzato: il proxy consente solo lo stream audio attivo"},
                    status_code=403,
                )
            stream_url = active_stream_url
            if not stream_url:
                return JSONResponse({"error": "Nessun flusso audio attivo"}, status_code=400)

            parsed_stream = urllib.parse.urlparse(stream_url)
            if parsed_stream.scheme not in ("http", "https") or not parsed_stream.hostname:
                return JSONResponse({"error": "Schema URL non consentito"}, status_code=403)
            try:
                ip_obj = ipaddress.ip_address(parsed_stream.hostname)
                if ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local:
                    return JSONResponse({"error": "Host interno non consentito"}, status_code=403)
            except ValueError:
                if parsed_stream.hostname.lower() in ("localhost", "localhost.localdomain"):
                    return JSONResponse({"error": "Host locale non consentito"}, status_code=403)

            range_header = req.headers.get("range")
            req_headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            }
            if range_header:
                req_headers["Range"] = range_header

            upstream_req = urllib.request.Request(stream_url, headers=req_headers)

            try:
                upstream_resp = await asyncio.to_thread(urllib.request.urlopen, upstream_req, 10)
            except Exception as e:
                return JSONResponse({"error": f"Errore connessione sorgente audio: {e}"}, status_code=502)

            status_code = 206 if range_header else 200
            content_type = upstream_resp.headers.get("Content-Type", "audio/webm")
            content_length = upstream_resp.headers.get("Content-Length")
            content_range = upstream_resp.headers.get("Content-Range")

            resp_headers = {
                "Accept-Ranges": "bytes",
                "Cache-Control": "no-cache",
            }
            if content_length:
                resp_headers["Content-Length"] = content_length
            if content_range:
                resp_headers["Content-Range"] = content_range

            def iter_chunks():
                try:
                    while True:
                        chunk = upstream_resp.read(64 * 1024)
                        if not chunk:
                            break
                        yield chunk
                finally:
                    upstream_resp.close()

            return StreamingResponse(
                iter_chunks(),
                status_code=status_code,
                media_type=content_type,
                headers=resp_headers,
            )

        # ── Helper Telecomando Remoto (Telemetria, Media, Z.O.N.E., Clipboard/Browser) ──

        def _collect_telemetry() -> dict:
            import psutil
            from actions.system_monitor import get_system_status

            sys_stat = get_system_status()

            # Temperatura GPU via pynvml con init singola in cache (evita leak nvmlInit ripetuto)
            gpu_temp_c = None
            if getattr(self, "_nvml_state", None) is not False:
                try:
                    if getattr(self, "_nvml_handle", None) is None:
                        import pynvml  # type: ignore
                        pynvml.nvmlInit()
                        self._nvml_mod = pynvml
                        self._nvml_handle = pynvml.nvmlDeviceGetHandleByIndex(0)
                        self._nvml_state = True
                    gpu_temp_c = float(
                        self._nvml_mod.nvmlDeviceGetTemperature(
                            self._nvml_handle, self._nvml_mod.NVML_TEMPERATURE_GPU
                        )
                    )
                except Exception:
                    self._nvml_state = False
                    gpu_temp_c = None

            # Batteria (laptop / UPS)
            battery_info = None
            try:
                bat = psutil.sensors_battery()
                if bat is not None:
                    battery_info = {
                        "percent": round(float(bat.percent), 1),
                        "plugged": bool(bat.power_plugged),
                        "secsleft": int(bat.secsleft) if bat.secsleft and bat.secsleft > 0 else None,
                    }
            except Exception:
                battery_info = None

            # Stato moduli attivi di Octavia
            music_state = "STOPPED"
            try:
                from music_engine import engine_instance

                music_state = engine_instance.player.state
            except Exception:
                pass

            voice_speaking = False
            try:
                from edge_voice_manager import _instance as _vm_inst

                if _vm_inst is not None:
                    voice_speaking = bool(_vm_inst.is_speaking())
            except Exception:
                pass

            zone_state = self._pomodoro.get_state() if self._pomodoro else {"state": "IDLE", "running": False}

            srs_due = None
            try:
                from core.spaced_repetition import get_srs_engine

                srs_due = get_srs_engine().get_stats(sync_cache=False).get("due_today")
            except Exception:
                pass

            return {
                "ok": True,
                "cpu_percent": sys_stat.get("cpu_percent", 0.0),
                "ram_percent": sys_stat.get("ram_percent", 0.0),
                "ram_used_gb": sys_stat.get("ram_used_gb", 0.0),
                "ram_total_gb": sys_stat.get("ram_total_gb", 0.0),
                "cpu_temp_c": sys_stat.get("cpu_temp_c"),
                "gpu_percent": sys_stat.get("gpu_percent"),
                "gpu_temp_c": round(gpu_temp_c, 1) if gpu_temp_c is not None else None,
                "battery": battery_info,
                "uptime": sys_stat.get("uptime", ""),
                "process_count": sys_stat.get("process_count", 0),
                "modules": {
                    "music": music_state,
                    "zone_timer": zone_state,
                    "voice_speaking": voice_speaking,
                    "dashboard_clients": len(self._clients),
                    "srs_due_today": srs_due,
                },
            }

        def _press_os_media_key(key_name: str) -> bool:
            try:
                import pyautogui  # type: ignore

                pyautogui.press(key_name)
                return True
            except Exception:
                return False

        def _copy_to_pc_clipboard(text: str) -> bool:
            try:
                import pyperclip  # type: ignore

                pyperclip.copy(text)
                return True
            except Exception:
                pass
            try:
                import subprocess as _sp
                import sys as _sys

                if _sys.platform == "win32":
                    _sp.run(["clip"], input=text.encode("utf-16le"), check=True, timeout=3)
                    return True
            except Exception:
                pass
            return False

        def _is_safe_http_url(raw: str) -> bool:
            try:
                parsed = urllib.parse.urlparse(raw.strip())
                return parsed.scheme in ("http", "https") and bool(parsed.netloc)
            except Exception:
                return False

        @app.get("/api/telemetry")
        async def telemetry_ep(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            data = await asyncio.to_thread(_collect_telemetry)
            return JSONResponse(data)

        @app.get("/api/media/state")
        async def media_state_ep(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            from music_engine import engine_instance

            track = engine_instance.get_current_track() or {}
            player = engine_instance.player
            vol = getattr(player, "volume", getattr(player, "_volume", 80))
            return JSONResponse({
                "ok": True,
                "title": track.get("title", ""),
                "artist": track.get("artist", ""),
                "duration": track.get("duration", 0),
                "duration_str": track.get("duration_str", "0:00"),
                "thumbnail": track.get("thumbnail", ""),
                "state": player.state,
                "volume": int(vol) if vol is not None else 80,
                "track": track or None,
            })

        @app.post("/api/media/control")
        async def media_control_ep(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            from music_engine import engine_instance

            body = await req.json()
            action = str(body.get("action") or "").strip().lower()
            volume = body.get("volume")
            player = engine_instance.player

            if action == "play_pause":
                if player.state == "PLAYING":
                    res = engine_instance.control("pause")
                elif player.state == "PAUSED":
                    res = engine_instance.control("resume")
                else:
                    ok = await asyncio.to_thread(_press_os_media_key, "playpause")
                    res = {
                        "success": ok,
                        "state": player.state,
                        "message": "Play/Pausa sistema inviato." if ok else "Nessun brano attivo.",
                    }
            elif action == "next":
                ok = await asyncio.to_thread(_press_os_media_key, "nexttrack")
                res = {"success": ok, "state": player.state, "message": "Traccia successiva richiesta."}
            elif action == "prev":
                ok = await asyncio.to_thread(_press_os_media_key, "prevtrack")
                res = {"success": ok, "state": player.state, "message": "Traccia precedente richiesta."}
            elif action == "volume":
                try:
                    vol_val = max(0, min(100, int(volume)))
                except (TypeError, ValueError):
                    return JSONResponse({"ok": False, "error": "Volume non valido (0-100)"}, status_code=400)
                res = engine_instance.control("volume", volume=vol_val)
            elif action in ("play", "resume", "pause", "stop"):
                res = engine_instance.control(action)
            else:
                return JSONResponse({"ok": False, "error": f"Azione media non supportata: '{action}'"}, status_code=400)

            track = engine_instance.get_current_track()
            vol = getattr(player, "volume", getattr(player, "_volume", 80))
            asyncio.create_task(self.broadcast({
                "type": "music_state",
                "state": player.state,
                "track": track,
                "volume": int(vol) if vol is not None else 80,
            }))
            return JSONResponse({
                "ok": bool(res.get("success", True)),
                "state": player.state,
                "volume": int(vol) if vol is not None else 80,
                "track": track,
                "message": res.get("message", ""),
            })

        @app.get("/api/zone/state")
        async def zone_state_ep(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            return JSONResponse({"ok": True, **self._pomodoro.get_state()})

        @app.get("/api/notifications")
        async def notifications_list_ep(req: Request):
            """Restituisce le ultime 50 notifiche (`channel='notification'`) per desktop e mobile."""
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            items = self.get_notifications()
            return JSONResponse({
                "ok": True,
                "channel": CHANNEL_NOTIFICATION,
                "notifications": items,
                "count": len(items),
            })

        @app.post("/api/notifications/clear")
        async def notifications_clear_ep(req: Request):
            """Svuota il feed notifiche e notifica i client connessi."""
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            self.clear_notifications()
            asyncio.create_task(self.broadcast({
                "type": "notifications_cleared",
                "channel": CHANNEL_NOTIFICATION,
            }))
            return JSONResponse({"ok": True, "cleared": True, "count": 0})

        @app.get("/api/chat/history")
        async def chat_history_ep(req: Request):
            """Restituisce i messaggi puri di dialogo (`channel='chat'`) per la scheda Dialogo mobile."""
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            items = list(self._chat_messages)
            return JSONResponse({
                "ok": True,
                "channel": CHANNEL_CHAT,
                "messages": items,
                "count": len(items),
            })

        @app.post("/api/zone/control")
        async def zone_control_ep(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            body = await req.json()
            action = str(body.get("action") or "").strip().lower()
            mode = str(body.get("mode") or "light").strip().lower()
            raw_dur = body.get("duration_minutes")
            duration_minutes = None
            if raw_dur is not None and str(raw_dur).strip() != "":
                try:
                    duration_minutes = max(1, min(180, int(raw_dur)))
                except (TypeError, ValueError):
                    return JSONResponse({"ok": False, "error": "Durata non valida (1-180 minuti)"}, status_code=400)

            if action == "start":
                self._pomodoro.start(mode=mode, duration_minutes=duration_minutes)
            elif action in ("pause", "resume", "toggle"):
                self._pomodoro.pause()
            elif action in ("reset", "stop"):
                self._pomodoro.reset()
            else:
                return JSONResponse({"ok": False, "error": f"Azione Z.O.N.E. non valida: '{action}'"}, status_code=400)

            snap = self._pomodoro.get_state()
            asyncio.create_task(self.broadcast({"type": "zone_state", **snap}))
            return JSONResponse({"ok": True, **snap})

        @app.post("/api/remote/command")
        async def remote_command_ep(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            body = await req.json()
            token = req.headers.get("authorization", "").removeprefix("Bearer ").strip()
            enc = body.get("enc", "")
            if enc:
                text = self._decrypt(token, enc)
                if text is None:
                    return JSONResponse({"error": "Decryption failed"}, status_code=400)
            else:
                text = str(body.get("text") or "").strip()

            mode = str(body.get("mode") or "command").strip().lower()
            if not text:
                return JSONResponse({"ok": False, "error": "Testo vuoto"}, status_code=400)

            if mode == "clipboard":
                copied = await asyncio.to_thread(_copy_to_pc_clipboard, text)
                asyncio.create_task(self.broadcast({
                    "type": "sys",
                    "text": f"Appunti PC aggiornati dallo smartphone ({len(text)} caratteri).",
                }))
                return JSONResponse({"ok": copied, "mode": "clipboard", "length": len(text)})

            if mode == "open_url":
                url = text.strip()
                if not _is_safe_http_url(url):
                    return JSONResponse(
                        {"ok": False, "error": "URL non valido: sono consentiti solo link http:// o https://"},
                        status_code=400,
                    )
                opened = await asyncio.to_thread(webbrowser.open, url)
                asyncio.create_task(self.broadcast({
                    "type": "sys",
                    "text": f"Link aperto sul browser del PC: {url[:80]}",
                }))
                return JSONResponse({"ok": bool(opened), "mode": "open_url", "url": url})

            # Default: invia comando testuale diretto a Octavia
            await self._command_queue.put(text)
            if self._wake_callback:
                self._wake_callback()
            return JSONResponse({"ok": True, "mode": "command", "queued": True})

        @app.post("/api/links/archive")
        async def links_archive_ep(req: Request):
            """Second Brain Unificato: classifica e archivia un URL nel Vault (JSON + Markdown)."""
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            try:
                body = await req.json()
            except Exception:
                return JSONResponse({"ok": False, "error": "Payload JSON non valido"}, status_code=400)

            raw_url = str(body.get("url") or body.get("text") or "").strip()
            if not _is_safe_http_url(raw_url):
                return JSONResponse(
                    {"ok": False, "error": "URL non valido: sono consentiti solo link http:// o https://"},
                    status_code=400,
                )
            context = str(body.get("context") or "").strip()
            forced_cat = str(body.get("category") or "").strip()
            use_ai = bool(body.get("use_ai", False))

            def _do_archive() -> dict:
                from actions.whatsapp_links import (
                    DEFAULT_ARCHIVE_PATH,
                    _normalize_url_and_domain,
                    archivia_link,
                    classifica_link,
                )

                norm_url, domain = _normalize_url_and_domain(raw_url)
                if not norm_url:
                    raise ValueError("URL non valido")
                item = {
                    "url": norm_url,
                    "dominio": domain,
                    "contesto_messaggio": context or f"Condiviso da remoto ({domain})",
                }
                if forced_cat:
                    item["categoria"] = forced_cat
                    item["metodo"] = "manuale"
                else:
                    if use_ai:
                        from actions.whatsapp_links import classifica_tutti
                        item = classifica_tutti([item], use_ai=True)[0]
                    else:
                        item = classifica_link(item, llm_callback=None)

                archive_target = getattr(self, "_links_archive_path", None) or DEFAULT_ARCHIVE_PATH
                archivia_link([item], file_output=archive_target, write_markdown=True, merge_existing=True)
                return {
                    "ok": True,
                    "url": item["url"],
                    "domain": item["dominio"],
                    "category": item["categoria"],
                    "method": item.get("metodo", "regola_dominio"),
                }

            try:
                res = await asyncio.to_thread(_do_archive)
            except Exception as exc:
                return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

            asyncio.create_task(self.broadcast({
                "type": "link_archived",
                "url": res["url"],
                "category": res["category"],
                "text": f"Link archiviato nel Vault [{res['category']}]: {res['url'][:80]}",
            }))
            return JSONResponse(res)

        @app.get("/api/links")
        async def links_list_ep(req: Request, category: str = "", q: str = ""):
            """Restituisce i link archiviati nel Vault raggruppati per categoria."""
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            from actions.whatsapp_links import DEFAULT_ARCHIVE_PATH

            archive_target = Path(getattr(self, "_links_archive_path", None) or DEFAULT_ARCHIVE_PATH)
            data: dict = {}
            if archive_target.exists():
                try:
                    loaded = json.loads(archive_target.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        data = loaded
                except Exception:
                    data = {}

            cat_filter = (category or "").strip().lower()
            q_filter = (q or "").strip().lower()
            filtered: dict[str, list[dict]] = {}
            total = 0
            for cat_name, entries in data.items():
                if not isinstance(entries, list):
                    continue
                if cat_filter and cat_filter not in cat_name.lower():
                    continue
                matched = []
                for entry in entries:
                    if not isinstance(entry, dict):
                        continue
                    if q_filter:
                        hay = f"{entry.get('url', '')} {entry.get('dominio', '')} {entry.get('contesto', '')}".lower()
                        if q_filter not in hay:
                            continue
                    matched.append(entry)
                if matched:
                    filtered[cat_name] = matched
                    total += len(matched)

            return JSONResponse({
                "ok": True,
                "total": total,
                "categories": sorted(data.keys()),
                "links": filtered,
            })

        @app.get("/api/traces")
        async def traces_list_ep(
            req: Request,
            limit: int = 50,
            status: str = "",
            model: str = "",
        ):
            """Restituisce le tracce recenti di latenza, tool e costi stimati LLM."""
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)

            from core.trace_recorder import trace_recorder as default_recorder

            recorder = self._trace_recorder or default_recorder
            safe_limit = max(0, min(500, int(limit)))
            status_filter = (status or "").strip().lower()
            model_filter = (model or "").strip().lower()

            def _load_traces() -> tuple[list[dict], dict]:
                fetch_n = max(safe_limit, getattr(recorder, "max_in_memory", 200)) if (status_filter or model_filter) else safe_limit
                items = recorder.get_recent(limit=fetch_n)
                if status_filter:
                    items = [t for t in items if str(t.get("status", "")).lower() == status_filter]
                if model_filter:
                    items = [t for t in items if model_filter in str(t.get("model", "")).lower()]
                items = items[:safe_limit]
                summary = recorder.summarize(items) if hasattr(recorder, "summarize") else {"count": len(items)}
                return items, summary

            items, summary = await asyncio.to_thread(_load_traces)
            return JSONResponse({
                "ok": True,
                "count": len(items),
                "summary": summary,
                "traces": items,
            })

        @app.get("/api/traces/summary")
        async def traces_summary_ep(req: Request, limit: int = 100):
            """Restituisce il riepilogo X-Ray / CostComparison delle tracce recenti."""
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)

            from core.trace_recorder import build_trace_summary, trace_recorder as default_recorder

            recorder = self._trace_recorder or default_recorder
            safe_limit = max(0, min(500, int(limit)))

            def _load_summary() -> dict:
                items = recorder.get_recent(limit=safe_limit)
                return build_trace_summary(items)

            summary = await asyncio.to_thread(_load_summary)
            return JSONResponse({"ok": True, **summary})

        @app.get("/api/approvals/pending")
        async def approvals_pending_ep(req: Request):
            """Restituisce le richieste di approvazione remota in attesa e non scadute."""
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            from core.remote_approval import remote_approval as default_bridge

            bridge = self._approval_bridge or default_bridge
            items = bridge.get_pending()
            return JSONResponse({
                "ok": True,
                "count": len(items),
                "approvals": items,
            })

        @app.post("/api/approvals/{request_id}/resolve")
        async def approvals_resolve_ep(request_id: str, req: Request):
            """Approva o rifiuta una richiesta di approvazione remota identificata da `request_id`."""
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            try:
                body = await req.json()
            except Exception:
                return JSONResponse({"ok": False, "error": "Payload JSON non valido"}, status_code=400)

            if "approved" in body:
                approved = bool(body.get("approved"))
            elif "accepted" in body:
                approved = bool(body.get("accepted"))
            else:
                return JSONResponse({"ok": False, "error": "Campo 'approved' obbligatorio"}, status_code=400)

            resolved_by = str(body.get("resolved_by") or "remote").strip() or "remote"
            from core.remote_approval import remote_approval as default_bridge

            bridge = self._approval_bridge or default_bridge
            ok = bridge.resolve(request_id.strip(), approved=approved, resolved_by=resolved_by)
            if not ok:
                return JSONResponse(
                    {"ok": False, "error": "Richiesta non trovata, già risolta o scaduta"},
                    status_code=404,
                )

            status_lbl = "approved" if approved else "rejected"
            asyncio.create_task(self.broadcast({
                "type": "approval_resolved",
                "request_id": request_id.strip(),
                "approved": approved,
                "status": status_lbl,
                "resolved_by": resolved_by,
            }))
            return JSONResponse({
                "ok": True,
                "request_id": request_id.strip(),
                "approved": approved,
                "status": status_lbl,
                "resolved_by": resolved_by,
            })

        @app.post("/api/pilot/action")
        async def pilot_action_ep(req: Request):
            """Invia un'azione Pilot Mode allo smartphone Android connesso via WebSocket."""
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            try:
                body = await req.json()
            except Exception:
                return JSONResponse({"ok": False, "error": "Payload JSON non valido"}, status_code=400)

            action = str(body.get("action") or "").strip().lower()
            target = str(body.get("target") or "").strip()
            timeout_sec = float(body.get("timeout_sec") or 10.0)
            allowed = {"click_text", "scroll_down", "scroll_up", "go_home", "go_back", "read_screen"}
            if action not in allowed:
                return JSONResponse(
                    {"ok": False, "error": f"Azione Pilot non valida: '{action}'"},
                    status_code=400,
                )

            res = await self.send_pilot_action(action=action, target=target, timeout_sec=min(30.0, max(1.0, timeout_sec)))
            status_code = 200 if res.get("ok") else 503
            return JSONResponse(res, status_code=status_code)

        @app.get("/api/personas")
        async def get_personas_ep(req: Request):
            """Restituisce la persona attiva e l'elenco delle personas disponibili in config/personas/."""
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            from core.persona_loader import persona_loader

            return JSONResponse({
                "ok": True,
                "active": persona_loader.active_persona,
                "available": persona_loader.list_personas(),
            })

        @app.post("/api/personas/active")
        async def set_active_persona_ep(req: Request):
            """Cambia la persona attiva tra i profili presenti in config/personas/."""
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            try:
                body = await req.json()
            except Exception:
                return JSONResponse({"ok": False, "error": "Payload JSON non valido"}, status_code=400)

            name = str(body.get("name") or "").strip()
            if not name:
                return JSONResponse({"ok": False, "error": "Campo 'name' obbligatorio"}, status_code=400)

            from core.persona_loader import persona_loader

            ok = persona_loader.set_persona(name)
            if not ok:
                return JSONResponse(
                    {
                        "ok": False,
                        "detail": f"Persona '{name}' non trovata in config/personas/",
                        "error": f"Persona '{name}' non trovata in config/personas/",
                        "available": persona_loader.list_personas(),
                    },
                    status_code=404,
                )

            try:
                from memory.config_manager import save_active_persona
                save_active_persona(persona_loader.active_persona)
            except Exception:
                pass

            asyncio.create_task(self.broadcast({
                "type": "persona_changed",
                "active": persona_loader.active_persona,
            }))
            return JSONResponse({
                "ok": True,
                "status": "ok",
                "active": persona_loader.active_persona,
                "available": persona_loader.list_personas(),
            })

        @app.get("/api/system/pulse")
        async def get_system_pulse_ep(req: Request, check_ollama: bool = True):
            """Restituisce uno snapshot leggero dello stato dei moduli core (LLM, MCP, Persona, Approvazioni, Tracce)."""
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            from core.system_pulse import build_system_pulse

            payload = await asyncio.to_thread(
                build_system_pulse,
                approval_bridge=self._approval_bridge,
                trace_rec=self._trace_recorder,
                check_ollama=check_ollama,
            )
            return JSONResponse({"ok": True, **payload})

        return app

    # ── serve ─────────────────────────────────────────────────────────────

    async def _serve_alias(self) -> None:
        """Second HTTPS server on PORT+1 sharing the same app and in-memory state.
        Chrome HTTPS-upgrades any bare IP:PORT the user types, so this port also needs TLS.
        User types IP:8001 → Chrome tries https → self-signed cert warning → accept once → done."""
        ssl_key  = BASE_DIR / "config" / "certs" / "octavia.key"
        ssl_cert = BASE_DIR / "config" / "certs" / "octavia.crt"
        asyncio.get_running_loop().run_in_executor(None, _ensure_network_access, PORT + 1)
        cfg = uvicorn.Config(
            self.app, host="0.0.0.0", port=PORT + 1, log_level="warning",
            ssl_keyfile=str(ssl_key), ssl_certfile=str(ssl_cert),
        )
        print(f"[Dashboard] Manual entry:  {self._ip}:{PORT + 1}  (type in browser, accept cert once)")
        try:
            await uvicorn.Server(cfg).serve()
        except OSError:
            pass

    async def serve(self) -> None:
        if not _DEPS_OK:
            print("[Dashboard] fastapi/uvicorn not installed — dashboard disabled.")
            print("[Dashboard] Run:  pip install fastapi 'uvicorn[standard]' cryptography")
            return

        loop = asyncio.get_running_loop()
        loop.run_in_executor(None, _ensure_network_access, PORT)
        loop.run_in_executor(None, _ensure_crypto_js)

        # Genera la coppia TLS in background senza bloccare l'event loop.
        await asyncio.to_thread(_ensure_certs)

        use_ssl  = self._ssl_enabled()
        ssl_key  = BASE_DIR / "config" / "certs" / "octavia.key"
        ssl_cert = BASE_DIR / "config" / "certs" / "octavia.crt"

        if use_ssl:
            asyncio.create_task(self._serve_alias())

        cfg = uvicorn.Config(
            self.app, host="0.0.0.0", port=PORT, log_level="warning",
            **({"ssl_keyfile": str(ssl_key), "ssl_certfile": str(ssl_cert)} if use_ssl else {}),
        )

        proto = "https" if use_ssl else "http"
        print(f"[Dashboard] {proto}://{self._ip}:{PORT}")
        print("[Dashboard] Premi 'Controllo Remoto' nell'interfaccia di Octavia per visualizzare il codice QR.")

        # Annuncio mDNS/NSD `_octavia._tcp.local.` (opzionale se `zeroconf` è installato)
        zc_inst = None
        zc_info = None
        try:
            from zeroconf import ServiceInfo, Zeroconf  # type: ignore

            zc_inst = Zeroconf()
            zc_info = ServiceInfo(
                type_="_octavia._tcp.local.",
                name=f"Octavia-PC._octavia._tcp.local.",
                addresses=[socket.inet_aton(self._ip)],
                port=PORT,
                properties={"proto": proto, "version": "1.0"},
            )
            await asyncio.to_thread(zc_inst.register_service, zc_info)
            print(f"[Dashboard] mDNS attivo: _octavia._tcp.local. ({self._ip}:{PORT}, {proto})")
        except Exception:
            zc_inst = None
            zc_info = None

        try:
            await uvicorn.Server(cfg).serve()
        except OSError as e:
            if getattr(e, "winerror", None) == 10048 or "10048" in str(e):
                print(f"[Dashboard] Nota: porta {PORT} già attiva.")
            else:
                raise
        finally:
            if zc_inst is not None and zc_info is not None:
                try:
                    zc_inst.unregister_service(zc_info)
                    zc_inst.close()
                except Exception:
                    pass

"""
MARK LIV — configurazione iniziale.

Installa le dipendenze Python solo per QUESTO sistema operativo: i pacchetti
specifici per il sistema operativo in requirements.txt contengono i marker `sys_platform`,
quindi un utente macOS o Linux non scaricherà mai librerie solo per Windows (e viceversa).
Successivamente scarica i browser Playwright necessari per l'automazione web (solo build per il SO corrente).

Una cosa che deliberatamente NON installa:
  * la wake word locale opzionale ("Hey Octavia") — con un clic, opzionale, da
    ⚙ → WAKE WORD all'interno dell'app.
"""
import platform
import subprocess
import sys
from pathlib import Path

for _stream in ("stdout", "stderr"):
    try:
        _s = getattr(sys, _stream, None)
        if _s is not None and hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

OS = platform.system()  # "Windows" | "Darwin" | "Linux"
HERE = Path(__file__).resolve().parent

MIN_PY = (3, 11)        # soglia minima: al di sotto di questa la sintassi usata qui non verrà analizzata
MAX_PY = (3, 13)        # versione massima su cui questo è effettivamente testato


def _run(label: str, args: list[str]) -> None:
    print(f"\n▶ {label}")
    subprocess.run(args, check=True)


def _check_python() -> None:
    """Termina immediatamente e chiaramente anziché bloccarsi nelle profondità del risolutore pip.

    Un interprete errato è la causa più comune per cui questa installazione fallisce,
    e l'errore generato di per sé menziona un wheel, non il vero problema.
    """
    v = sys.version_info[:2]
    if v > MAX_PY:
        # Una versione più recente è un avviso, non un blocco. Rifiutare qualcuno che ha installato
        # la versione odierna di Python dà un'impressione peggiore rispetto a una versione che
        # si rivela funzionare correttamente, e se un wheel manca davvero, pip lo segnala
        # chiaramente.
        print(f"\n⚠️  Python {v[0]}.{v[1]} is newer than the "
              f"{MAX_PY[0]}.{MAX_PY[1]} this is tested on. Continuing — if a "
              f"package has no wheel yet, install Python "
              f"{MAX_PY[0]}.{MAX_PY[1]} and run setup with that.")
        return
    if v < MIN_PY:
        print(f"\n❌ Python {v[0]}.{v[1]} detected — MARK LIV needs at "
              f"least Python {MIN_PY[0]}.{MIN_PY[1]}.")
        print("   Install a supported version and run setup with it, e.g.:")
        print(f"     py -{MIN_PY[0]}.{MIN_PY[1]} setup.py        (Windows)")
        print(f"     python{MIN_PY[0]}.{MIN_PY[1]} setup.py      (macOS / Linux)")
        sys.exit(1)



def main() -> None:
    print(f"⚙  OCTAVIA setup — detected OS: {OS or 'unknown'}, "
          f"Python {sys.version_info[0]}.{sys.version_info[1]}")
    _check_python()

    # requirements.txt filtra automaticamente gli extra specifici del SO tramite i marker di pip.
    _run("Installing Python dependencies (OS-specific extras auto-filtered)…",
         [sys.executable, "-m", "pip", "install", "-r", str(HERE / "requirements.txt")])

    # Chromium copre Chrome/Edge/Opera/Brave/Vivaldi; Firefox per Firefox.
    # (L'automazione di Safari richiede in aggiunta: python -m playwright install webkit)
    # Non fatale: sono poche centinaia di megabyte da un CDN che una rete
    # aziendale o una connessione instabile potrebbero rifiutare, e tutto tranne l'automazione
    # del browser funziona senza di essi. Interrompere l'intera installazione qui allontanerebbe
    # l'utente da un'app funzionante.
    try:
        _run("Installing Playwright browsers (chromium + firefox)…",
             [sys.executable, "-m", "playwright", "install", "chromium", "firefox"])
    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        print(f"\n⚠️  Playwright browsers were not installed ({e}).")
        print("    Everything except browser automation works. Retry later with:")
        print(f'    {sys.executable} -m playwright install chromium firefox')

    # ── Note post-installazione specifiche per il SO ─────────────────────────
    if OS == "Windows":
        try:
            import win32com.client  # noqa: F401
        except ImportError:
            postinstall = Path(sys.executable).parent / "Scripts" / "pywin32_postinstall.py"
            print(
                "\n⚠️  pywin32 did not register correctly — desktop-shortcut "
                "creation will use a slower fallback. To fix it, run:\n"
                f'    "{sys.executable}" -m pip install --force-reinstall pywin32\n'
                f'    "{sys.executable}" "{postinstall}" -install'
            )
    elif OS == "Linux":
        print(
            "\nℹ️  Linux note — a few voice-controlled OS actions shell out to "
            "native tools. Install the ones you'll use via your package manager:\n"
            "    • volume      → pulseaudio-utils   (pactl)\n"
            "    • brightness  → brightnessctl\n"
            "    • reminders   → systemd (systemd-run) or 'at'\n"
            "    • open URLs   → xdg-utils          (xdg-open)"
        )
    elif OS == "Darwin":
        print(
            "\nℹ️  macOS note — volume, brightness and reminders use the built-in "
            "'osascript' / LaunchAgents, so no extra tools are required.\n"
            "    For Safari automation only: python -m playwright install webkit"
        )

    print("\n✅ Setup complete!")
    print("   1) Launch it:  python main.py")
    print("   2) Paste your free Gemini API key when the setup screen appears.")
    print("   3) (Optional) Enable 'Hey Octavia' from ⚙ → WAKE WORD.")


if __name__ == "__main__":
    main()

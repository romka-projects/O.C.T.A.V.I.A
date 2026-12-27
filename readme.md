# ⚙️ O.C.T.A.V.I.A. — House Party
**The Ultimate Cross-Platform Personal AI Assistant — By romka**

A real-time voice AI that can hear, see, speak, and control your computer — on Windows, macOS, and Linux. Built around the Gemini Live API for native audio streaming, with local **Ollama fallback**, an optional **native Android companion app (`Octavia Remote`)**, and full digital autonomy with zero subscriptions.

---

## ✨ Overview

**House Party** is the release where everything stops living in isolation and starts talking to each other: the desktop HUD, the **X-Ray / Traces** dashboard, external **MCP servers**, local **Ollama** fallback, and the native **Android companion app**.

Say *"play the new Dune trailer"* and the video appears right at the center of the HUD in place of the **Quantum Core (d8)** during playback — muted by default until you ask for sound. A YouTube link, a local file, a direct URL, or a spoken search query all land in the same surface, and O.C.T.A.V.I.A. acknowledges immediately before the picture arrives instead of leaving you in silence.

Underneath, requests flow through a unified **`core/model_router.py`** with automatic fallback to local **Ollama** when cloud models hit quotas, time out, or go offline. Every outgoing prompt can pass through a lightweight **Data Boundary Scanner** (`core/data_boundary.py`) that detects and redacts API keys, tokens, and credentials before anything leaves your machine.

On top of the core desktop assistant, **House Party** brings together full **observability** (`trace_recorder.py` + the **X-Ray / Traces** dashboard tab), **modular Personas** (`octavia`, `study`, `debug`), **declarative scheduling**, **external MCP server support**, **unified health monitoring** (`System Pulse`), **remote PC ↔ Android approvals**, and a **CI test workflow** on GitHub Actions.

---

## 🚀 Capabilities

### Core & Voice
| Feature | Description |
| :--- | :--- |
| **💠 Quantum Core (d8) & Reactive HUD** | Software-rendered 3D geometric **Quantum Core (d8)** (`ui_components/quantum_core.py`) and reactive HUD (`ui_components/canvas.py`) responding in real time to live audio and assistant state |
| **🎙️ Real-Time Voice & Wake Word** | Native audio streaming via Gemini Live API, local wake-word detection (`core/wake_word.py`), global Push-to-Talk (`core/hotkey.py`), and self-echo guard (`core/echo.py`) |
| **🎧 Live Audio & Voices** | Audio device picker (`core/audio_devices.py`), switchable Gemini/Edge voices, and instant context-aware acknowledgment before longer tasks |
| **♾️ Continuous Memory & Undo** | Recallable persistent memory (`memory/`), semantic index, session summaries, folder memory, and undo (`core/undo.py`) for file operations and setting changes |
| **👁️ Visual & Screen Awareness** | Screen capture (`actions/screen_processor.py`) and webcam vision piped into the main session, plus clipboard intelligence |

### Desktop Control, Study & Entertainment
| Feature | Description |
| :--- | :--- |
| **📺 Video on the HUD** | Plays YouTube, local files, or direct video URLs at the center of the HUD in place of the **Quantum Core** during playback; starts muted, auto-mutes the mic when video sound is enabled, and syncs separate YouTube audio/video streams |
| **🖥️ System & Browser Control** | Launch apps, adjust system settings, manage desktop windows, read/summarize local files, navigate the browser, and send messages |
| **🎵 Integrated Music Engine** | Built-in `music_engine/` with streaming, YouTube Music lookup, and synced lyrics |
| **📚 Study Suite & S.T.R.A.T.O.S.** | Biology study helpers, study package generator, spaced repetition (`core/spaced_repetition.py`), Pomodoro timer, and the integrated **S.T.R.A.T.O.S.** chess module (`ui_components/stratos/`) |
| **🧩 Skills, Protocols & Plugins** | Auto-discovered skills (`actions/`), declarative protocols (`config/protocols.json`), and drop-in `.py` plugins (`plugins/`) |

### Resilience, Security & Observability *(New in House Party)*
| Feature | Description |
| :--- | :--- |
| **🪜 Model Router & Ollama Fallback** | `core/model_router.py` routes requests through Gemini with automatic fallback to local **Ollama** when offline or on failure |
| **🛡️ Data Boundary Scanner** | `core/data_boundary.py` scans and redacts API keys, tokens, private keys, and credentials before cloud requests leave the PC |
| **🔎 X-Ray / Traces Dashboard** | `core/trace_recorder.py` + `GET /api/traces` & `/api/traces/summary` visualized in the **X-Ray / Traces** tab of `dashboard/static/app.html` |
| **💓 System Pulse** | `core/system_pulse.py` + `GET /api/system/pulse` reports real-time status for offline mode, active persona, pending approvals, MCP servers, and recent trace health |
| **🎭 Modular Personas** | Switch assistant behavior on the fly (`octavia`, `study`, `debug`) via `config/personas/*.md`, `core/persona_loader.py`, and the dashboard selector (`/api/personas`) |
| **⏰ Declarative Scheduler** | `config/schedules.json` + `core/schedule_runner.py` for recurring routines |
| **🔌 External MCP Client** | `config/mcp_servers.json` + `core/mcp_client.py` to connect external tool servers over `stdio` |
| **⚠️ Real Confirmation & Remote Approval** | Critical actions wait for explicit user approval via `core/confirm.py` and `core/remote_approval.py` (`/api/approvals/*`) |
| **🧪 Automated CI** | GitHub Actions workflow (`.github/workflows/tests.yml`) running core `pytest` checks on push and pull requests |

### Native Android Companion (`Octavia Remote`)
| Feature | Description |
| :--- | :--- |
| **📱 Native Kotlin App** | Located in `mobile_android/` with auto-discovery, QR pairing, Quick Settings tile (`OctaviaQuickTileService`), and share-to-PC (`ShareReceiverActivity`) |
| **✅ Remote Approval Banner** | `ApprovalBannerCard.kt` lets you approve or reject critical PC actions straight from your phone |
| **🤖 Pilot Mode + Guardrails** | Accessibility-based `PilotService.kt` protected by **`PilotRules.kt`** (blocks sensitive apps and requires confirmation on critical button texts) and **`PilotLessons.kt`** (skips repeatedly failing actions with cooldown) |

---

## 🧰 Bundled Actions (`actions/`)

All bundled skills live in `actions/` and are auto-discovered at launch:

* **System & Desktop:** `open_app.py`, `computer_control.py`, `computer_settings.py`, `desktop.py`, `system_monitor.py`, `mute_control.py`, `restart_assistant.py`, `background_monitor.py`
* **Files & Dev:** `file_controller.py`, `file_processor.py`, `code_helper.py`, `dev_agent.py`, `folder_memory.py`
* **Web & Comms:** `browser_control.py`, `web_search.py`, `send_message.py`, `whatsapp_links.py`, `weather_report.py`, `flight_finder.py`
* **Media:** `music_player.py`, `video_player.py`, `youtube_video.py`, `screen_processor.py`
* **Study & Productivity:** `study_mode.py`, `study_biologia.py`, `generate_study_package.py`, `pomodoro.py`, `reminder.py`, `proactive.py`, `session_briefing.py`
* **Utilities:** `game_updater.py`

---

## 📋 Requirements

| Requirement | Details |
| :--- | :--- |
| **OS** | Windows 10/11, macOS, or Linux |
| **Python** | 3.11 – 3.14 |
| **Microphone & Speakers** | Required for voice interaction and wake word |
| **API Key** | Gemini API key (`config/api_keys.json` / `config/secrets.json`, see `config/api_keys.example.json`) |
| **Ollama *(optional)*** | Local fallback engine used automatically by `core/model_router.py` |
| **Android *(optional)*** | Kotlin/Gradle project in `mobile_android/` for `Octavia Remote` |

---

## ⚡ Quick Start

```bash
git clone https://github.com/romka-projects/o.c.t.a.v.i.a.git
cd o.c.t.a.v.i.a
python setup.py        # installs OS-specific dependencies
python main.py
```

---

## 🔒 Your Data

Everything stays on your machine. There is no external O.C.T.A.V.I.A. server, no telemetry, and no account.

| Data | Location | Notes |
| :--- | :--- | :--- |
| **API keys & plugin credentials** | `config/api_keys.json` / `config/secrets.json` | Plaintext. Treat it like a password file. Never commit it publicly (excluded in `.gitignore`). |
| **Dashboard TLS certificate & key** | `config/certs/` | Generated locally, self-signed, never leaves your machine. |
| **Long-term memory** | `memory/long_term.json` | Delete the file to clear stored facts. |


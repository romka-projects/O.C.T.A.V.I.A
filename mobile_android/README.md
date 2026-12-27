# Octavia Remote (Android — Kotlin + Jetpack Compose)

Client Android nativo per **O.C.T.A.V.I.A.**, progettato per rilevare automaticamente il PC sulla rete Wi-Fi locale tramite **Android NSD (`_octavia._tcp.`)** senza mai inserire indirizzi IP manuali o scansionare QR code.

---

## Funzionalità principali

- **Auto-Discovery Wi-Fi (`OctaviaDiscoveryManager.kt`)**: usa `android.net.nsd.NsdManager` + `MulticastLock` per scoprire `_octavia._tcp.` e risolvere IP e porta di `dashboard/server.py` in tempo reale.
- **Autenticazione one-time sicura (`AuthRepository.kt`)**: pairing iniziale tramite `POST /api/auth/pair` (con fallback `/login`), salvataggio del `device_token` in `EncryptedSharedPreferences` (AES-256-GCM) e gestione sicura dei certificati self-signed limitata esclusivamente agli indirizzi LAN privati.
- **HUD Jetpack Compose Dark / Futuristic**:
  - **Telemetria PC** in tempo reale (`GET /api/telemetry`): CPU, RAM, GPU, temperatura e batteria.
  - **Media Controller** (`GET /api/media/state` & `POST /api/media/control`): brano in corso, Play/Pause, Next, Prev e volume.
  - **Protocolli & Z.O.N.E.**: timer Pomodoro (25m / 50m / Pausa / Stop) e macro J.A.R.V.I.S. 1-tap (*Studio*, *Dev*, *Standby*).
  - **Invio Rapido / Clipboard Sync**: comando diretto a Octavia, copia negli appunti PC o apertura link sul browser del PC (`POST /api/remote/command`).
- **Quick Settings Tile (`OctaviaQuickTileService.kt`)**: toggle Z.O.N.E. / Protocollo Studio direttamente dalla tendina delle impostazioni rapide di Android.
- **Android Share Target (`ShareReceiverActivity.kt`)**: da Chrome, YouTube o WhatsApp seleziona *Condividi → Invia a Octavia* per aprire il link sul browser del PC o copiare testo negli appunti PC.

---

## Requisiti

- **Android Studio** Ladybug (2024.2) o superiore
- **JDK 17** (incluso in Android Studio)
- **Android SDK 35** (minSdk **26** — Android 8.0+)
- Smartphone Android e PC O.C.T.A.V.I.A. collegati alla **stessa rete Wi-Fi**
- (Consigliato sul PC) pacchetto Python `zeroconf` installato (`pip install zeroconf`) affinché `dashboard/server.py` annunci il servizio mDNS `_octavia._tcp.` sulla LAN

---

## Come aprire, compilare e installare l'APK

### 1. Apri il progetto in Android Studio
1. Avvia **Android Studio**.
2. Clicca su **File → Open...** e seleziona la cartella `O.C.T.A.V.I.A/mobile_android`.
3. Attendi il completamento di **Gradle Sync** (scarica automaticamente Compose BOM, OkHttp e AndroidX Security).

### 2. Compila l'APK
- **Da Android Studio (Debug APK rapido):**
  1. Vai su **Build → Build Bundle(s) / APK(s) → Build APK(s)**.
  2. Al termine clicca su **locate** nella notifica per aprire la cartella `app/build/outputs/apk/debug/app-debug.apk`.
- **Da terminale (se Gradle è installato o tramite Gradle Wrapper):**
  ```bash
  cd mobile_android
  ./gradlew assembleDebug
  ```

### 3. Installa sullo smartphone
- **Via cavo USB (consigliato):**
  1. Attiva *Opzioni sviluppatore → Debug USB* sullo smartphone Android.
  2. Collega il telefono al PC e premi **Run ▶** in Android Studio (oppure esegui `adb install -r app/build/outputs/apk/debug/app-debug.apk`).
- **Via file APK:**
  1. Copia `app-debug.apk` sullo smartphone e aprilo per installarlo (autorizzando l'installazione da sorgenti sconosciute se richiesto).

---

## Primo utilizzo e integrazioni native

1. **Pairing unico:** avvia O.C.T.A.V.I.A. sul PC con la dashboard remota attiva, genera il PIN sull'HUD desktop e inseriscilo una sola volta in **Octavia Remote** (quando l'indicatore mostra *"Connesso a Octavia PC"*). Il `device_token` viene salvato cifrato per tutti gli avvii successivi.
2. **Connessione remota 4G/5G via Tailscale VPN:** tocca l'icona **⚙ Impostazioni** nell'header dell'app, inserisci l'URL Tailscale del PC (es. `https://100.x.y.z:8000` oppure `http://100.x.y.z:8000`) e premi **Salva e Riconnetti**. Quando sei fuori dal Wi-Fi domestico, l'app attenderà 3 secondi sul discovery locale NSD e passerà automaticamente all'indirizzo remoto mostrando **"Connesso in remoto"**.
3. **Aggiungi il Quick Settings Tile:** abbassa due volte la tendina delle notifiche su Android → tocca l'icona di modifica (matita) → trascina il riquadro **Octavia Z.O.N.E.** nei controlli rapidi attivi.
4. **Condivisione rapida:** da Chrome, YouTube o WhatsApp premi **Condividi → Invia a Octavia** per copiare negli appunti del PC o aprire il link direttamente nel browser del PC.

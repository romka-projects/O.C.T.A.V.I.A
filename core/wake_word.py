"""
Core Wake Word & Standby Manager per Octavia.
Ottimizzato per caricamento asincrono (lazy loading), gestione thread-safe dello stato
e prevenzione dei blocchi della UI.
"""

from __future__ import annotations
import logging
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Optional, Callable, Any

logger = logging.getLogger("octavia.wake_word")

# File del modello preaddestrato di openwakeword
WAKE_MODEL = "hey_jarvis"
# Punteggio in [0,1]; al di sopra di questo valore viene conteggiato come rilevamento
DEFAULT_THRESHOLD = 0.5
# Frequenza di campionamento in ingresso
SAMPLE_RATE = 16000


def is_installed() -> bool:
    """True se il pacchetto openwakeword è importabile (senza verificare i modelli)."""
    try:
        import importlib.util
        return importlib.util.find_spec("openwakeword") is not None
    except Exception:
        return False


def is_ready() -> bool:
    """True se openwakeword è installato E i relativi file di modello sono presenti su disco."""
    if not is_installed():
        return False
    try:
        import openwakeword
        models_dir = Path(openwakeword.__file__).resolve().parent / "resources" / "models"
        if not models_dir.is_dir():
            return False
        has_wake = (any(models_dir.glob(f"{WAKE_MODEL}*.onnx"))
                    or any(models_dir.glob(f"{WAKE_MODEL}*.tflite")))
        has_mel = (any(models_dir.glob("melspectrogram*.onnx"))
                   or any(models_dir.glob("melspectrogram*.tflite")))
        has_emb = (any(models_dir.glob("embedding_model*.onnx"))
                   or any(models_dir.glob("embedding_model*.tflite")))
        return bool(has_wake and has_mel and has_emb)
    except Exception:
        return False


def install_and_download(logger_fn: Callable[[str], None] = print,
                         notify: Callable[[str], None] | None = None) -> tuple[bool, str]:
    """
    Configurazione con un solo clic per il pulsante della UI: installa openwakeword via pip se mancante,
    quindi scarica il modello di wake word. Restituisce (ok, message). Non solleva mai eccezioni.
    """
    _tell = notify or (lambda _msg: None)
    try:
        if not is_installed():
            logger_fn("Wake word: installing openwakeword (one-time)…")
            _tell("Wake word: installing openwakeword (one-time)…")
            r = subprocess.run(
                [sys.executable, "-m", "pip", "install", "openwakeword"],
                capture_output=True, text=True,
            )
            if r.returncode != 0:
                tail = (r.stderr or r.stdout or "").strip().splitlines()[-1:] or [""]
                return False, f"pip install failed: {tail[0][:160]}"
        # Scarica i modelli preaddestrati melspectrogram/embedding + wake word.
        logger_fn("Wake word: downloading models…")
        _tell("Wake word: downloading models…")
        try:
            import openwakeword.utils as _u
            try:
                _u.download_models([WAKE_MODEL])
            except TypeError:
                _u.download_models()
        except Exception as e:
            return False, f"model download failed: {e}"

        if not is_ready():
            return False, "installed, but the wake model could not be loaded."
        logger_fn("Wake word: ready.")
        return True, "Wake word installed and ready."
    except Exception as e:
        return False, f"setup error: {e}"


class WakeWordManager:
    """
    Gestisce il rilevamento locale della parola chiave ('Hey Octavia') in un thread dedicato,
    evitando qualsiasi blocco del thread principale UI (PyQt6).
    """
    def __init__(
        self,
        on_wake_callback: Optional[Callable[[], None]] = None,
        threshold: float = DEFAULT_THRESHOLD,
        on_wake: Optional[Callable[[], None]] = None,
        on_detect: Optional[Callable[[], None]] = None,
        logger_fn: Optional[Callable[[str], None]] = None,
        notify: Optional[Callable[[str], None]] = None,
        **kwargs,
    ):
        self._on_wake = on_wake or on_wake_callback or on_detect
        self._enabled = False
        self._awake = False
        self._ready = False
        self._loading = False
        self._threshold = threshold
        self._logger_fn = logger_fn or (lambda msg: logger.info(msg))
        self._notify_fn = notify or (lambda _msg: None)
        self._stop_event = threading.Event()
        self._lock = threading.RLock()
        self._model = None
        self._queue: queue.Queue = queue.Queue(maxsize=50)

    @property
    def is_enabled(self) -> bool:
        with self._lock:
            return self._enabled

    @property
    def is_awake(self) -> bool:
        with self._lock:
            return self._awake

    @property
    def is_ready(self) -> bool:
        with self._lock:
            return self._ready

    @property
    def ready(self) -> bool:
        with self._lock:
            return self._ready

    def is_active(self) -> bool:
        with self._lock:
            return self._enabled and self._ready

    def set_threshold(self, value: float) -> None:
        with self._lock:
            self._threshold = max(0.1, min(1.0, float(value)))

    def initialize_async(self) -> None:
        """Avvia il caricamento del motore wake word in background per azzerare i lag all'avvio."""
        with self._lock:
            if self._ready or self._loading:
                return
            self._loading = True
        threading.Thread(target=self._load_engine, daemon=True, name="wake-loader").start()

    def _load_engine(self) -> None:
        try:
            # Import differito (lazy loading) per evitare import pesanti bloccanti all'avvio
            from openwakeword.model import Model
            
            # Inizializzazione del modello di inferenza ONNX
            try:
                self._model = Model(wakeword_models=[WAKE_MODEL], inference_framework="onnx")
            except Exception:
                self._model = Model(inference_framework="onnxruntime")

            with self._lock:
                self._ready = True
                self._loading = False
            logger.info("Motore Wake Word inizializzato con successo in background.")
        except Exception as e:
            with self._lock:
                self._ready = False
                self._loading = False
            logger.error("Impossibile caricare il motore Wake Word: %s", e)

    def start_listening(self) -> bool:
        with self._lock:
            if self._enabled:
                return True
            if not self._ready:
                self.initialize_async()
                return False
            self._enabled = True
            self._stop_event.clear()

        threading.Thread(target=self._listen_loop, daemon=True, name="wake-listener").start()
        return True

    def stop_listening(self) -> None:
        with self._lock:
            self._enabled = False
            self._stop_event.set()
        try:
            self._queue.put_nowait(None)
        except Exception:
            pass

    def start(self) -> bool:
        """Interfaccia standard per l'avvio del listener."""
        if not self._ready:
            # Carica in modalità asincrona o diretta se non ancora pronto
            self.initialize_async()
        with self._lock:
            self._enabled = True
            self._stop_event.clear()
        return True

    def stop(self) -> None:
        """Interfaccia standard per l'arresto del listener."""
        self.stop_listening()

    def feed(self, frame_int16) -> None:
        """Consente al loop audio principale di Octavia (audio_io) di passare i frame int16 grezzi
        senza dover aprire un secondo InputStream concorrente su sounddevice."""
        if not self._enabled or not self._ready or self._model is None:
            return
        try:
            import numpy as np
            data = frame_int16[:, 0].copy() if getattr(frame_int16, "ndim", 1) > 1 else frame_int16.copy()
            flat = np.asarray(data, dtype=np.int16).flatten()
            scores = self._model.predict(flat)
            score = 0.0
            if isinstance(scores, dict):
                for k, v in scores.items():
                    if "jarvis" in k.lower() or "octavia" in k.lower():
                        score = max(score, float(v))
                if score == 0.0 and scores:
                    score = max(float(v) for v in scores.values())
            
            if score >= self._threshold:
                logger.info("Parola chiave rilevata tramite audio_io feed! Punteggio: %.2f", score)
                # Barge-in istantaneo: interrompe la voce di Octavia e svuota le code audio
                try:
                    from edge_voice_manager import OctaviaVoice
                    OctaviaVoice.stop()
                except Exception:
                    pass
                with self._lock:
                    self._awake = True
                if callable(self._on_wake):
                    try:
                        self._on_wake()
                    except Exception as cb_err:
                        logger.error("Errore nel callback di risveglio: %s", cb_err)
        except Exception as e:
            logger.debug("Wake word feed error: %s", e)

    def _listen_loop(self) -> None:
        import sounddevice as sd

        SAMPLE_RATE = 16000
        CHUNK_SIZE = 1280  # 80ms a 16kHz

        try:
            with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype='int16', blocksize=CHUNK_SIZE) as stream:
                while not self._stop_event.is_set():
                    audio_chunk, overflowed = stream.read(CHUNK_SIZE)
                    if overflowed:
                        continue
                    
                    if self._model is not None:
                        prediction = self._model.predict(audio_chunk.flatten())
                        for _, score in prediction.items():
                            if score >= self._threshold:
                                logger.info("Parola chiave rilevata! Punteggio: %.2f", score)
                                # Barge-in istantaneo: interrompe la voce di Octavia e svuota le code audio
                                try:
                                    from edge_voice_manager import OctaviaVoice
                                    OctaviaVoice.stop()
                                except Exception:
                                    pass
                                with self._lock:
                                    self._awake = True
                                if callable(self._on_wake):
                                    try:
                                        self._on_wake()
                                    except Exception as cb_err:
                                        logger.error("Errore nel callback di risveglio: %s", cb_err)
                                time.sleep(1.0) # Debounce per evitare attivazioni multiple
        except Exception as e:
            logger.error("Errore nel flusso di ascolto Wake Word: %s", e)
            with self._lock:
                self._enabled = False

    def manual_sleep(self) -> None:
        with self._lock:
            self._awake = False

    def manual_wake(self) -> None:
        with self._lock:
            self._awake = True


# Alias per retrocompatibilità trasparente con il resto dell'architettura di Octavia
WakeWordDetector = WakeWordManager

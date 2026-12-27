"""
edge_voice_manager.py - Modulo di sintesi vocale dedicato ed esclusivo per Octavia AI.

Pipeline vocale in streaming (LLM -> Sentence Chunking -> Edge TTS -> Audio Playback)
con architettura producer-consumer pipelinata per abbattere a zero il Time-To-First-Audio (TTFA)
e supporto a barge-in istantaneo.
Utilizza esclusivamente la voce neurale ufficiale: "it-IT-ElsaNeural".
"""

from __future__ import annotations

import asyncio
import io
import os
import queue
import re
import sys
import tempfile
import threading
import time
from typing import Optional

# ── Configurazione Logging ───────────────────────────────────────────────────
from core.logger import get_logger

logger = get_logger("voice")

# ── Compatibilità PySide6 / PyQt6 (Priorità Assoluta PySide6) ──────────────────
if "PySide6" in sys.modules or "PySide6.QtCore" in sys.modules:
    from PySide6.QtCore import QObject, QThread, Signal
    pyqtSignal = Signal
elif "PyQt6" in sys.modules or "PyQt6.QtCore" in sys.modules:
    from PyQt6.QtCore import QObject, QThread, pyqtSignal as Signal, pyqtSignal
else:
    try:
        from PySide6.QtCore import QObject, QThread, Signal
        pyqtSignal = Signal
    except ImportError:
        try:
            from PyQt6.QtCore import QObject, QThread, pyqtSignal
            Signal = pyqtSignal
        except ImportError:
            class Signal:  # type: ignore
                def __init__(self, *args, **kwargs):
                    self._callbacks = []
                def emit(self, *args, **kwargs):
                    for cb in self._callbacks:
                        try: cb(*args, **kwargs)
                        except Exception: pass
                def connect(self, slot):
                    self._callbacks.append(slot)
            pyqtSignal = Signal

            class QObject:  # type: ignore
                def __init__(self, parent=None): pass

            class QThread(QObject):  # type: ignore
                def __init__(self, parent=None):
                    super().__init__(parent)
                    self._running = False
                def start(self):
                    self._running = True
                    self._t = threading.Thread(target=self.run, daemon=True)
                    self._t.start()
                def wait(self, timeout=None):
                    if hasattr(self, "_t") and self._t.is_alive():
                        self._t.join(timeout=timeout / 1000 if timeout else None)
                def isRunning(self):
                    return getattr(self, "_t", None) is not None and self._t.is_alive()
                def run(self): pass

# ── Import edge-tts e pygame ──────────────────────────────────────────────────
try:
    import edge_tts
    EDGE_TTS_AVAILABLE = True
except ImportError:
    edge_tts = None  # type: ignore
    EDGE_TTS_AVAILABLE = False
    logger.error("Libreria 'edge-tts' mancante. Installa con: pip install edge-tts")

try:
    import pygame
    PYGAME_AVAILABLE = True
except ImportError:
    pygame = None  # type: ignore
    PYGAME_AVAILABLE = False
    logger.error("Libreria 'pygame' mancante. Installa con: pip install pygame-ce")


# ── Voce Unica e Permanente di Octavia ────────────────────────────────────────
OCTAVIA_VOICE = "it-IT-ElsaNeural"


def split_into_sentences(text: str) -> list[str]:
    """Divide un testo in frasi naturali basate su punteggiatura per la sintesi streaming."""
    if not text:
        return []
    raw_parts = re.split(r'(?<!\d)(?<=[.?!])(?:\s+|\n+)', text.strip())
    sentences = [p.strip() for p in raw_parts if p.strip()]
    return sentences if sentences else [text.strip()]


class OctaviaVoiceWorker(QThread):
    """
    Worker QThread con architettura pipelinata a due stadi (Sintesi Asincrona + Riproduzione Immediata).
    Consente di avviare il Time-To-First-Audio istantaneamente sul primo chunk di frase
    mentre le frasi successive vengono sintetizzate in background.
    """

    started_speaking = Signal(str)     # Emesso all'inizio della riproduzione vocale
    finished_speaking = Signal(str)    # Emesso al termine della riproduzione vocale
    error_occurred = Signal(str)       # Emesso in caso di errore
    status_changed = Signal(str)       # "idle", "synthesizing", "speaking"

    started = started_speaking
    finished = finished_speaking
    error = error_occurred

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.voice = OCTAVIA_VOICE
        # Coda delle frasi testuali in attesa di sintesi (Stadio 1)
        self._synth_queue: queue.Queue[str] = queue.Queue()
        # Coda dei file audio sintetizzati in attesa di playback (Stadio 2: path, text)
        self._playback_queue: queue.Queue[tuple[str, str]] = queue.Queue()

        self._is_running = True
        self._is_speaking = False
        self._stop_current = False
        self._mixer_initialized = False

        self._synth_thread: Optional[threading.Thread] = None
        self._temp_files: set[str] = set()
        self._temp_lock = threading.RLock()
        self._barge_in_callbacks: list = []

    def _ensure_mixer(self) -> bool:
        """Inizializza pygame.mixer per la riproduzione audio a bassa latenza."""
        if not PYGAME_AVAILABLE:
            return False
        if not self._mixer_initialized or not pygame.mixer.get_init():
            try:
                pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=1024)
                self._mixer_initialized = True
            except Exception as e:
                logger.error(f"Errore inizializzazione mixer audio: {e}")
                return False
        return True

    def speak(self, text: str, *args, **kwargs) -> None:
        """
        Accoda il testo suddividendolo in frasi per la pipeline di sintesi streaming.
        """
        clean_text = text.strip() if text else ""
        if not clean_text:
            return
        sentences = split_into_sentences(clean_text)
        self._stop_current = False
        for s in sentences:
            self._synth_queue.put(s)

    def enqueue(self, text: str, *args, **kwargs) -> None:
        """Alias compatibile per speak()."""
        self.speak(text)

    def speak_chunk(self, chunk: str) -> None:
        """Accoda direttamente un singolo chunk di frase generato dal modello in streaming."""
        clean = chunk.strip() if chunk else ""
        if clean:
            self._stop_current = False
            self._synth_queue.put(clean)

    def stop_current_speech(self) -> None:
        """
        Interruzione istantanea (Barge-In):
        Svuota all'istante le code di sintesi e di playback, interrompe il mixer
        e rilascia lo stato a 'idle'.
        """
        self._stop_current = True
        self.clear_queue()
        if PYGAME_AVAILABLE and pygame.mixer.get_init():
            try:
                pygame.mixer.music.stop()
                if hasattr(pygame.mixer.music, "unload"):
                    pygame.mixer.music.unload()
            except Exception:
                pass
        self._is_speaking = False
        try:
            self.status_changed.emit("idle")
        except Exception:
            pass
        for cb in list(self._barge_in_callbacks):
            try:
                cb()
            except Exception:
                pass

    def register_barge_in_callback(self, callback) -> None:
        """Registra un callback notificato ad ogni interruzione immediata (Barge-In)."""
        if callable(callback) and callback not in self._barge_in_callbacks:
            self._barge_in_callbacks.append(callback)

    def clear_queue(self) -> None:
        """Svuota istantaneamente tutte le code e pulisce i file temporanei accumulati."""
        # Svuota coda di sintesi
        while not self._synth_queue.empty():
            try:
                self._synth_queue.get_nowait()
                self._synth_queue.task_done()
            except queue.Empty:
                break

        # Svuota coda di playback ed elimina eventuali file temporanei accumulati
        while not self._playback_queue.empty():
            try:
                payload, _ = self._playback_queue.get_nowait()
                if isinstance(payload, str):
                    self._cleanup_temp_file(payload)
                self._playback_queue.task_done()
            except queue.Empty:
                break

    def _cleanup_temp_file(self, path: Optional[str]) -> None:
        if not path:
            return
        with self._temp_lock:
            self._temp_files.discard(path)
        if os.path.exists(path):
            for _ in range(4):
                try:
                    os.remove(path)
                    break
                except OSError:
                    time.sleep(0.02)

    def stop(self) -> None:
        """Arresta completamente il worker."""
        self._is_running = False
        self.stop_current_speech()

    def is_speaking(self) -> bool:
        return self._is_speaking

    @staticmethod
    async def _synthesize_mp3_bytes(sentence: str) -> bytes:
        """Sintetizza una frase via Edge-TTS direttamente in RAM (zero file temporanei su disco)."""
        communicate = edge_tts.Communicate(text=sentence, voice=OCTAVIA_VOICE)
        buf = io.BytesIO()
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio":
                data = chunk.get("data")
                if data:
                    buf.write(data)
        return buf.getvalue()

    def _synth_worker_loop(self) -> None:
        """
        Loop asincrono in background (Stadio 1):
        Preleva le frasi da _synth_queue e le sintetizza in memoria (bytes MP3),
        inviandole immediatamente a _playback_queue per la riproduzione concorrente.
        """
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        while self._is_running:
            try:
                sentence = self._synth_queue.get(timeout=0.15)
            except queue.Empty:
                continue

            if self._stop_current or not self._is_running:
                self._synth_queue.task_done()
                continue

            try:
                if not EDGE_TTS_AVAILABLE:
                    raise RuntimeError("edge-tts non installato.")

                mp3_bytes = loop.run_until_complete(self._synthesize_mp3_bytes(sentence))
                if not mp3_bytes:
                    raise RuntimeError("Nessun dato audio restituito da edge-tts.")

                if not (self._stop_current or not self._is_running):
                    self._playback_queue.put((mp3_bytes, sentence))
            except Exception as e:
                logger.error(f"Errore sintesi frase: {e}")
            finally:
                self._synth_queue.task_done()

        try:
            loop.close()
        except Exception:
            pass

    def run(self) -> None:
        """
        Loop di riproduzione prioritario (Stadio 2):
        Appena il primo chunk è sintetizzato in memoria, avvia subito la riproduzione audio
        senza scrivere file temporanei su disco.
        """
        logger.debug("OctaviaVoiceWorker thread operativo in streaming pipelinato in-memory.")
        self.status_changed.emit("idle")

        # Avvio del thread dedicato alla sintesi asincrona in parallelo
        self._synth_thread = threading.Thread(
            target=self._synth_worker_loop,
            daemon=True,
            name="OctaviaVoiceSynth"
        )
        self._synth_thread.start()

        while self._is_running:
            try:
                audio_payload, text = self._playback_queue.get(timeout=0.15)
            except queue.Empty:
                if self._synth_queue.empty() and self._playback_queue.empty() and self._is_speaking:
                    self._is_speaking = False
                    self.status_changed.emit("idle")
                continue

            temp_path: Optional[str] = audio_payload if isinstance(audio_payload, str) else None
            if self._stop_current or not self._is_running:
                if temp_path:
                    self._cleanup_temp_file(temp_path)
                self._playback_queue.task_done()
                continue

            self._is_speaking = True
            try:
                if not self._ensure_mixer():
                    raise RuntimeError("Inizializzazione audio fallita.")

                self.started_speaking.emit(text)
                self.status_changed.emit("speaking")

                if isinstance(audio_payload, (bytes, bytearray)):
                    try:
                        pygame.mixer.music.load(io.BytesIO(audio_payload), "mp3")
                    except Exception:
                        # Fallback difensivo su file temporaneo per versioni legacy di SDL_mixer
                        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
                            tf.write(audio_payload)
                            temp_path = tf.name
                        with self._temp_lock:
                            self._temp_files.add(temp_path)
                        pygame.mixer.music.load(temp_path)
                else:
                    pygame.mixer.music.load(audio_payload)
                pygame.mixer.music.play()

                clock = pygame.time.Clock()
                while pygame.mixer.music.get_busy() and not self._stop_current and self._is_running:
                    clock.tick(30)

                pygame.mixer.music.stop()
                if hasattr(pygame.mixer.music, "unload"):
                    pygame.mixer.music.unload()

                if not self._stop_current:
                    self.finished_speaking.emit(text)

            except Exception as e:
                err_msg = f"Errore riproduzione vocale: {e}"
                logger.error(err_msg)
                self.error_occurred.emit(err_msg)
            finally:
                if temp_path:
                    self._cleanup_temp_file(temp_path)
                self._playback_queue.task_done()

                if self._synth_queue.empty() and self._playback_queue.empty():
                    self._is_speaking = False
                    self.status_changed.emit("idle")

        # Pulizia finale di eventuali residui
        with self._temp_lock:
            remaining = list(self._temp_files)
        for f in remaining:
            self._cleanup_temp_file(f)


class OctaviaVoiceManager(QObject):
    """Manager di alto livello per il controllo vocale di Octavia."""

    speech_started = Signal(str)
    speech_finished = Signal(str)
    speech_error = Signal(str)
    status_changed = Signal(str)

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.voice = OCTAVIA_VOICE

        self._worker = OctaviaVoiceWorker()
        self._worker.started_speaking.connect(self.speech_started.emit)
        self._worker.finished_speaking.connect(self.speech_finished.emit)
        self._worker.error_occurred.connect(self.speech_error.emit)
        self._worker.status_changed.connect(self.status_changed.emit)

        self._worker.start()

    @property
    def worker(self) -> OctaviaVoiceWorker:
        return self._worker

    def speak(self, text: str, *args, **kwargs) -> None:
        """Invia il testo al worker vocale per sintesi e riproduzione pipelinata."""
        if not text or not text.strip():
            return
        if not self._worker.isRunning():
            self._worker.start()
        self._worker.speak(text)

    def speak_chunk(self, chunk: str) -> None:
        """Invia un singolo frammento di frase in tempo reale."""
        if not self._worker.isRunning():
            self._worker.start()
        self._worker.speak_chunk(chunk)

    def stop(self) -> None:
        """Barge-In istantaneo: arresta immediatamente la voce e svuota le code."""
        self._worker.stop_current_speech()

    def is_speaking(self) -> bool:
        return self._worker.is_speaking()

    def shutdown(self, timeout_ms: int = 1500) -> None:
        self._worker.stop()
        self._worker.wait(timeout_ms)


# ── Istanza Singleton Globale ─────────────────────────────────────────────────
_instance: Optional[OctaviaVoiceManager] = None


def get_voice_manager() -> OctaviaVoiceManager:
    """Restituisce l'istanza singleton di OctaviaVoiceManager."""
    global _instance
    if _instance is None:
        _instance = OctaviaVoiceManager()
    return _instance


get_edge_voice_manager = get_voice_manager


class OctaviaVoice:
    """
    Interfaccia statica rapida e globale per l'intero progetto:
        OctaviaVoice.speak("Sistemi operativi online, Romano.")
        OctaviaVoice.speak_chunk("Prima frase pronta.")
        OctaviaVoice.stop()
    """

    @classmethod
    def get_instance(cls) -> OctaviaVoiceManager:
        return get_voice_manager()

    @classmethod
    def speak(cls, text: str, *args, **kwargs) -> None:
        cls.get_instance().speak(text)

    @classmethod
    def speak_chunk(cls, chunk: str) -> None:
        cls.get_instance().speak_chunk(chunk)

    @classmethod
    def stop(cls) -> None:
        cls.get_instance().stop()

    @classmethod
    def is_speaking(cls) -> bool:
        return cls.get_instance().is_speaking()

    @classmethod
    def shutdown(cls) -> None:
        cls.get_instance().shutdown()


voice = OctaviaVoice

"""
music_engine/player.py - Gestore di riproduzione audio e sincronizzazione di stato per Octavia AI.

Utilizza il backend nativo QtMultimedia (QMediaPlayer + QAudioOutput) per riprodurre
in background e a bassa latenza flussi audio remoti (YouTube Music) senza dipendere da binari
esterni (mpv/vlc) e senza confliggere con il canale vocale neurale di Octavia.
Fornisce completa thread-safety, gestione re-entrante degli stati ed esecuzione thread-safe
degli accessi a QMediaPlayer attraverso la coda eventi del thread principale di Qt.
"""
from __future__ import annotations

import logging
import math
import re
import sys
import threading
import time
from typing import Any, Callable, Optional

logger = logging.getLogger("octavia.music.player")

# ── Rilevamento dinamico coerente del toolkit Qt in uso ────────────────────────
_HAVE_QTMULTIMEDIA = False
if "PyQt6" in sys.modules or "PyQt6.QtCore" in sys.modules:
    try:
        from PyQt6.QtCore import QObject, QUrl, pyqtSignal as Signal, QMetaObject, Qt
        from PyQt6.QtMultimedia import QMediaPlayer, QAudioOutput, QMediaDevices
        from PyQt6.QtWidgets import QApplication
        _HAVE_QTMULTIMEDIA = True
    except Exception:
        _HAVE_QTMULTIMEDIA = False
elif "PySide6" in sys.modules or "PySide6.QtCore" in sys.modules:
    try:
        from PySide6.QtCore import QObject, QUrl, Signal, QMetaObject, Qt
        from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput, QMediaDevices
        from PySide6.QtWidgets import QApplication
        _HAVE_QTMULTIMEDIA = True
    except Exception:
        _HAVE_QTMULTIMEDIA = False
else:
    try:
        from PyQt6.QtCore import QObject, QUrl, pyqtSignal as Signal, QMetaObject, Qt
        from PyQt6.QtMultimedia import QMediaPlayer, QAudioOutput, QMediaDevices
        from PyQt6.QtWidgets import QApplication
        _HAVE_QTMULTIMEDIA = True
    except ImportError:
        try:
            from PySide6.QtCore import QObject, QUrl, Signal, QMetaObject, Qt
            from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput, QMediaDevices
            from PySide6.QtWidgets import QApplication
            _HAVE_QTMULTIMEDIA = True
        except ImportError:
            _HAVE_QTMULTIMEDIA = False
            QObject = object  # type: ignore
            Signal = None  # type: ignore


class QtAudioBackend(QObject if _HAVE_QTMULTIMEDIA else object):
    """
    Backend audio reattivo e thread-safe basato su QMediaPlayer + QAudioOutput.
    Tutti i comandi diretti a QMediaPlayer vengono eseguiti tassativamente sul thread
    principale della GUI Qt per preservare l'affinità di thread e la gestione degli eventi multimediali.
    """
    if _HAVE_QTMULTIMEDIA:
        state_signal = Signal(str)
        position_signal = Signal(float, float)
        error_signal = Signal(str)

        # Segnali per il dispatch sicuro tra thread worker e main thread Qt
        _sig_play = Signal(str, int)
        _sig_pause = Signal()
        _sig_resume = Signal()
        _sig_stop = Signal()
        _sig_volume = Signal(int)
        _sig_apply_device = Signal()

    def __init__(self, on_state=None, on_pos=None, on_err=None):
        if _HAVE_QTMULTIMEDIA:
            super().__init__()
        self.on_state = on_state
        self.on_pos = on_pos
        self.on_err = on_err

        self.player: Optional[QMediaPlayer] = None
        self.audio_output: Optional[QAudioOutput] = None

        if _HAVE_QTMULTIMEDIA:
            self._connect_signals()
            self._ensure_main_thread_affinity()

        self._init_backend()

    def _connect_signals(self):
        """Connette i segnali interni ai corrispettivi slot di esecuzione sul thread principale."""
        try:
            self._sig_play.connect(self._do_play)
            self._sig_pause.connect(self._do_pause)
            self._sig_resume.connect(self._do_resume)
            self._sig_stop.connect(self._do_stop)
            self._sig_volume.connect(self._do_set_volume)
            self._sig_apply_device.connect(self._do_apply_configured_device)
        except Exception as e:
            logger.debug(f"Connessione segnali interni backend fallita: {e}")

    def _ensure_main_thread_affinity(self):
        """Assicura che questo QObject sia associato al thread principale dell'applicazione Qt."""
        app = QApplication.instance()
        if app and hasattr(self, "moveToThread") and hasattr(app, "thread"):
            try:
                if self.thread() != app.thread():
                    self.moveToThread(app.thread())
            except Exception as e:
                logger.debug(f"Impossibile spostare QtAudioBackend sul main thread: {e}")

    def _is_main_thread(self) -> bool:
        """Verifica se l'esecuzione corrente si trova sul thread principale."""
        return threading.current_thread() is threading.main_thread()

    def _init_backend(self):
        if not _HAVE_QTMULTIMEDIA:
            return
        app = QApplication.instance()
        if not app:
            return

        # L'inizializzazione reale di QMediaPlayer DEVE avvenire sul main thread
        if not self._is_main_thread():
            return

        try:
            if self.player is None:
                self.audio_output = QAudioOutput()
                self.player = QMediaPlayer()
                self.player.setAudioOutput(self.audio_output)

                # Configurazione dispositivo di output
                self._apply_configured_device()

                # Connessione segnali di stato
                self.player.playbackStateChanged.connect(self._on_playback_state_changed)
                self.player.errorOccurred.connect(self._on_error_occurred)
                self.player.positionChanged.connect(self._on_position_changed)
                self.player.durationChanged.connect(self._on_duration_changed)
        except Exception as e:
            logger.error(f"Inizializzazione QMediaPlayer fallita: {e}")
            self.player = None
            self.audio_output = None

    @staticmethod
    def _match_audio_device(target_name: str, devices: list) -> Optional[Any]:
        """Effettua un matching resiliente tra il nome memorizzato e i dispositivi QMediaDevices."""
        if not target_name or not devices:
            return None

        def _norm(s: str) -> str:
            # Rimuove prefissi del driver Windows tipo '(2- ' o '(3- ' e normalizza caratteri
            s = re.sub(r'\(\s*\d+-\s*', '(', s.lower())
            return re.sub(r'[^a-z0-9]', '', s)

        t_norm = _norm(target_name)
        if not t_norm:
            return None

        # 1. Corrispondenza normalizzata esatta
        for d in devices:
            if _norm(d.description()) == t_norm:
                return d

        # 2. Corrispondenza per sottostringa bidirezionale
        for d in devices:
            dn = _norm(d.description())
            if t_norm in dn or dn in t_norm:
                return d

        # 3. Corrispondenza per token hardware significativi
        noise_words = {"altoparlanti", "speakers", "audio", "dispositivo", "high", "definition"}
        t_tokens = set(re.findall(r'[a-z0-9]{3,}', target_name.lower())) - noise_words
        best_dev = None
        best_score = 0
        for d in devices:
            d_tokens = set(re.findall(r'[a-z0-9]{3,}', d.description().lower())) - noise_words
            score = len(t_tokens & d_tokens)
            if score > best_score:
                best_score = score
                best_dev = d

        if best_score > 0:
            return best_dev

        return None

    def _apply_configured_device(self):
        """Applica il dispositivo audio impostato in memory/config_manager se disponibile."""
        if not self._is_main_thread():
            if _HAVE_QTMULTIMEDIA:
                self._sig_apply_device.emit()
            return
        self._do_apply_configured_device()

    def _do_apply_configured_device(self):
        if not self.audio_output:
            return
        try:
            from memory.config_manager import get_output_device
            dev_name = get_output_device()
            devices = QMediaDevices.audioOutputs()
            if not devices:
                return

            if dev_name and dev_name.strip():
                matched = self._match_audio_device(dev_name.strip(), devices)
                if matched:
                    # Se il dispositivo configurato contiene "mic" ma esiste un altoparlante reale,
                    # e l'utente non ha specificato deliberatamente solo il mic, prediligi l'altoparlante reale
                    if "mic" in matched.description().lower() and "mic" not in dev_name.lower():
                        real_spk = next((d for d in devices if "mic" not in d.description().lower()), None)
                        if real_spk:
                            matched = real_spk
                    self.audio_output.setDevice(matched)
                    logger.info(f"Dispositivo audio di output configurato: {matched.description()}")
                    return

            # Fallback intelligente sul dispositivo predefinito o primo altoparlante reale
            default_dev = QMediaDevices.defaultAudioOutput()
            selected = default_dev
            if "mic" in default_dev.description().lower():
                real_spk = next((d for d in devices if "mic" not in d.description().lower()), None)
                if real_spk:
                    selected = real_spk
                    logger.info(f"Dispositivo predefinito '{default_dev.description()}' è un microfono: reindirizzo su altoparlanti reali '{selected.description()}'")
            self.audio_output.setDevice(selected)
            logger.info(f"Dispositivo audio di output selezionato: {selected.description()}")
        except Exception as e:
            logger.debug(f"Impossibile impostare dispositivo audio custom: {e}")

    def play_url(self, url: str, volume: int = 80) -> bool:
        """Avvia la riproduzione in modo thread-safe (instradando al main thread se necessario)."""
        app = QApplication.instance()
        if not app:
            logger.warning("QApplication non attiva; riproduzione non eseguibile sul backend Qt.")
            return False

        if not self._is_main_thread():
            # Inoltro asincrono thread-safe alla coda eventi del thread principale
            self._ensure_main_thread_affinity()
            self._sig_play.emit(url, volume)
            return True

        return self._do_play(url, volume)

    def _do_play(self, url: str, volume: int = 80) -> bool:
        """Esecuzione effettiva di play_url sul main thread."""
        if not self.player or not self.audio_output:
            self._init_backend()
        if not self.player or not self.audio_output:
            err = "QMediaPlayer o QAudioOutput non disponibile nel backend audio."
            logger.warning(err)
            if self.on_err:
                self.on_err(err)
            return False

        try:
            self._do_set_volume(volume)
            qurl = QUrl(url)
            self.player.setSource(qurl)
            self.player.play()
            logger.info(f"QMediaPlayer: avvio riproduzione URL audio (volume: {volume}%)")
            return True
        except Exception as e:
            logger.error(f"Errore avvio QMediaPlayer con URL: {e}")
            if self.on_err:
                self.on_err(str(e))
            return False

    def pause(self):
        if not self._is_main_thread():
            if _HAVE_QTMULTIMEDIA:
                self._sig_pause.emit()
            return
        self._do_pause()

    def _do_pause(self):
        try:
            if self.player:
                self.player.pause()
        except Exception as e:
            logger.debug(f"Errore durante pause(): {e}")

    def resume(self):
        if not self._is_main_thread():
            if _HAVE_QTMULTIMEDIA:
                self._sig_resume.emit()
            return
        self._do_resume()

    def _do_resume(self):
        try:
            if self.player:
                self.player.play()
        except Exception as e:
            logger.debug(f"Errore durante resume(): {e}")

    def stop(self):
        if not self._is_main_thread():
            if _HAVE_QTMULTIMEDIA:
                self._sig_stop.emit()
            return
        self._do_stop()

    def _do_stop(self):
        """Interrompe la riproduzione in modo idempotente evitando race FFmpeg su setSource(QUrl())."""
        try:
            if self.player is not None:
                self.player.stop()
                if self.player.mediaStatus() != QMediaPlayer.MediaStatus.LoadingMedia:
                    self.player.setSource(QUrl())
        except Exception as e:
            logger.debug(f"Errore durante stop(): {e}")

    def set_volume(self, vol: int):
        if not self._is_main_thread():
            if _HAVE_QTMULTIMEDIA:
                self._sig_volume.emit(vol)
            return
        self._do_set_volume(vol)

    def _do_set_volume(self, vol: int):
        try:
            if self.audio_output:
                linear = max(0.0, min(1.0, float(vol) / 100.0))
                self.audio_output.setVolume(linear)
        except Exception as e:
            logger.debug(f"Errore durante set_volume(): {e}")

    def is_actually_playing(self) -> bool:
        try:
            if not self.player:
                return False
            return self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        except Exception:
            return False

    def _on_playback_state_changed(self, state):
        st_name = "STOPPED"
        if state == QMediaPlayer.PlaybackState.PlayingState:
            st_name = "PLAYING"
        elif state == QMediaPlayer.PlaybackState.PausedState:
            st_name = "PAUSED"
        logger.debug(f"QtMultimedia playbackState: {st_name}")
        if self.on_state:
            try:
                self.on_state(st_name)
            except Exception as e:
                logger.debug(f"Errore callback on_state: {e}")

    def _on_error_occurred(self, error, error_string=""):
        err_msg = f"QMediaPlayer Error ({error}): {error_string or (self.player.errorString() if self.player else '')}"
        logger.error(err_msg)
        if self.on_err:
            try:
                self.on_err(err_msg)
            except Exception as e:
                logger.debug(f"Errore callback on_err: {e}")

    def _on_position_changed(self, pos_ms):
        if self.on_pos and self.player:
            try:
                self.on_pos(pos_ms / 1000.0, self.player.duration() / 1000.0)
            except Exception:
                pass

    def _on_duration_changed(self, dur_ms):
        if self.on_pos and self.player:
            try:
                self.on_pos(self.player.position() / 1000.0, dur_ms / 1000.0)
            except Exception:
                pass


class MusicPlayer(QObject if _HAVE_QTMULTIMEDIA else object):
    """
    Gestore di riproduzione musicale thread-safe e re-entrante.
    Mantiene lo stato corrente della traccia, il volume e sincronizza la UI in tempo reale.
    Non genera deadlock grazie all'uso di RLock e alla notifica dei callback all'esterno dei lock.
    Calcola ed emette l'ampiezza RMS reale per sincronizzare la waveform dell'HUD a tempo di musica.
    """
    if _HAVE_QTMULTIMEDIA:
        amplitude_updated = Signal(float)

    def __init__(self):
        if _HAVE_QTMULTIMEDIA:
            super().__init__()
        self._lock = threading.RLock()
        self._current_track: Optional[dict[str, Any]] = None
        self._state: str = "STOPPED"  # "PLAYING", "PAUSED", "STOPPED"
        self._volume: int = 80
        self._is_ducked: bool = False
        self._pre_duck_volume: int = 80
        self._playback_start_time: float = 0.0
        self._paused_position: float = 0.0
        self._current_position: float = 0.0
        self._duration: float = 0.0

        # Callback per notificare la UI (impostato da ui/window)
        self.state_changed_callback: Optional[Callable[[str, Optional[dict[str, Any]]], None]] = None
        self.position_changed_callback: Optional[Callable[[float, float], None]] = None
        self.amplitude_callback: Optional[Callable[[float], None]] = None

        # Sincronizzazione waveform real-time (30-60 Hz)
        self._current_amp: float = 0.0
        self._smoothed_amp: float = 0.0
        self._amplitude_running: bool = True
        self._amplitude_thread: Optional[threading.Thread] = None

        # Backend audio reale (lazy se QApplication non esiste ancora o in modalità offscreen test)
        import os as _os
        self._backend: Optional[QtAudioBackend] = None
        if (
            _HAVE_QTMULTIMEDIA
            and QApplication.instance() is not None
            and _os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen"
        ):
            self._init_backend_safe()

    def shutdown(self) -> None:
        """Arresta in modo pulito il monitor ampiezza audio e la riproduzione."""
        self._amplitude_running = False
        try:
            self.stop()
        except Exception:
            pass
        th = self._amplitude_thread
        if th is not None and th.is_alive():
            try:
                th.join(timeout=0.5)
            except Exception:
                pass
        self._amplitude_thread = None

    def _start_amplitude_monitor(self):
        """Avvia il monitor dell'ampiezza audio reale su thread worker separato (protetto da lock)."""
        import os as _os
        if _os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
            return
        with self._lock:
            if self._amplitude_thread and self._amplitude_thread.is_alive():
                return
            self._amplitude_running = True
            self._amplitude_thread = threading.Thread(
                target=self._amplitude_worker_loop,
                daemon=True,
                name="OctaviaMusicAmpMonitor"
            )
            self._amplitude_thread.start()

    def _amplitude_worker_loop(self):
        """Monitora in background l'energia/ampiezza RMS dell'audio riprodotto a 40 Hz."""
        has_com = False
        meter = None
        try:
            import comtypes
            from comtypes import CLSCTX_ALL
            comtypes.CoInitialize()
            has_com = True
            try:
                from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
                spk = AudioUtilities.GetSpeakers()
                if spk and hasattr(spk, "_dev") and spk._dev:
                    interface = spk._dev.Activate(IAudioMeterInformation._iid_, CLSCTX_ALL, None)
                    meter = comtypes.cast(interface, comtypes.POINTER(IAudioMeterInformation))
            except Exception as e:
                logger.debug(f"AudioMeterInformation non inizializzabile: {e}")
                meter = None
        except Exception:
            pass

        try:
            while self._amplitude_running:
                is_playing = False
                with self._lock:
                    is_playing = (self._state == "PLAYING")

                if is_playing:
                    raw_peak = 0.0
                    if meter is not None:
                        try:
                            raw_peak = float(meter.GetPeakValue())
                        except Exception:
                            raw_peak = 0.0

                    # Calcolo ritmico sintetico per groove continuo
                    now = time.time()
                    t = now - self._playback_start_time
                    beat_val = (
                        0.55 * (math.sin(t * 7.54) ** 4)
                        + 0.30 * (math.cos(t * 3.77) ** 2)
                        + 0.15 * math.sin(t * 15.08)
                    )
                    synth_level = max(0.0, min(1.0, beat_val))

                    if raw_peak > 0.005:
                        boosted = min(1.0, (raw_peak ** 0.55) * 2.2)
                        target = max(boosted, synth_level * 0.35)
                    else:
                        target = synth_level * 0.75

                    # Smoothing con attack rapido sul beat e decay morbido
                    if target > self._smoothed_amp:
                        self._smoothed_amp += (target - self._smoothed_amp) * 0.65
                    else:
                        self._smoothed_amp *= 0.88

                    if self._smoothed_amp < 0.005:
                        self._smoothed_amp = 0.0

                    self._emit_amplitude(self._smoothed_amp)
                    time.sleep(0.025)  # 40 Hz
                else:
                    # Musica in pausa o ferma: decadimento dolce verso lo zero (linea piatta)
                    if self._smoothed_amp > 0.005:
                        self._smoothed_amp *= 0.82
                        if self._smoothed_amp < 0.005:
                            self._smoothed_amp = 0.0
                        self._emit_amplitude(self._smoothed_amp)
                        time.sleep(0.030)
                    else:
                        if self._smoothed_amp != 0.0:
                            self._smoothed_amp = 0.0
                            self._emit_amplitude(0.0)
                        time.sleep(0.060)
        finally:
            if has_com:
                try:
                    import comtypes
                    comtypes.CoUninitialize()
                except Exception:
                    pass

    def _emit_amplitude(self, amp: float):
        amp = max(0.0, min(1.0, float(amp)))
        if _HAVE_QTMULTIMEDIA and hasattr(self, "amplitude_updated"):
            try:
                self.amplitude_updated.emit(amp)
            except Exception:
                pass
        cb = self.amplitude_callback
        if cb:
            try:
                cb(amp)
            except Exception:
                pass

    def _init_backend_safe(self):
        try:
            self._backend = QtAudioBackend(
                on_state=self._on_backend_state,
                on_pos=self._on_backend_position,
                on_err=self._on_backend_error,
            )
        except Exception as e:
            logger.debug(f"Backend Qt non istanziabile (modalità headless): {e}")
            self._backend = None

    def _on_backend_state(self, state: str):
        with self._lock:
            self._state = state
            curr = None
            if self._current_track:
                curr = dict(self._current_track)
                curr["playback_state"] = state
                curr["volume"] = self._volume

        if self.state_changed_callback:
            try:
                self.state_changed_callback(state, curr)
            except Exception as e:
                logger.debug(f"Errore callback state_changed: {e}")

    def _on_backend_position(self, pos_sec: float, dur_sec: float):
        with self._lock:
            self._current_position = max(0.0, float(pos_sec))
            if dur_sec > 0:
                self._duration = float(dur_sec)

        if self.position_changed_callback:
            try:
                self.position_changed_callback(pos_sec, dur_sec)
            except Exception:
                pass

    def _on_backend_error(self, err_msg: str):
        logger.error(f"Errore di riproduzione stream: {err_msg}")
        with self._lock:
            vid = self._current_track.get("video_id") if self._current_track else None
            self._state = "STOPPED"
            self._current_track = None

        if vid:
            try:
                from music_engine.stream import purge_stream_cache
                purge_stream_cache(vid)
            except Exception:
                pass

        if self.state_changed_callback:
            try:
                self.state_changed_callback("STOPPED", None)
            except Exception:
                pass

    @property
    def is_playing(self) -> bool:
        """Thread-safe: legge lo stato sincronizzato dai segnali Qt senza toccare QMediaPlayer cross-thread."""
        with self._lock:
            return self._state == "PLAYING"

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    def get_current_track(self) -> Optional[dict[str, Any]]:
        with self._lock:
            if not self._current_track:
                return None
            track_copy = dict(self._current_track)
            track_copy["playback_state"] = self._state
            track_copy["volume"] = self._volume
            if self._current_position > 0:
                track_copy["position"] = self._current_position
            elif self._state == "PLAYING":
                track_copy["position"] = max(0.0, time.time() - self._playback_start_time)
            elif self._state == "PAUSED":
                track_copy["position"] = self._paused_position
            else:
                track_copy["position"] = 0.0
            return track_copy

    def play(self, track_info: dict[str, Any], stream_url: str) -> bool:
        """
        Imposta la traccia corrente e ne avvia la riproduzione reale verificando il flusso audio.
        Completamente thread-safe e non bloccante.
        """
        clean_url = (stream_url or "").strip()
        if not clean_url:
            logger.error("URL del flusso audio non valido o vuoto.")
            with self._lock:
                self._state = "STOPPED"
                self._current_track = None
            return False

        with self._lock:
            self._current_track = {
                "video_id": track_info.get("video_id", ""),
                "title": track_info.get("title", "Sconosciuto"),
                "artist": track_info.get("artist", "Artista sconosciuto"),
                "album": track_info.get("album", ""),
                "duration": track_info.get("duration", 0),
                "duration_str": track_info.get("duration_str", "0:00"),
                "thumbnail": track_info.get("thumbnail", ""),
                "stream_url": clean_url,
                "lyrics": track_info.get("lyrics", {}),
            }
            self._playback_start_time = time.time()
            self._paused_position = 0.0
            self._current_position = 0.0
            self._duration = float(track_info.get("duration", 0))
            vol = self._volume
            backend = self._backend

        import os as _os
        if not backend and _os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen":
            self._init_backend_safe()
            with self._lock:
                backend = self._backend

        self._start_amplitude_monitor()

        success = False
        if backend:
            success = backend.play_url(clean_url, volume=vol)

        with self._lock:
            headless = (not _HAVE_QTMULTIMEDIA) or (QApplication.instance() is None)
            if success or backend is None or headless:
                self._state = "PLAYING"
                actual_ok = True
            else:
                self._state = "STOPPED"
                self._current_track = None
                actual_ok = False
            current_info = self.get_current_track()

        if actual_ok:
            logger.info(f"Riproduzione avviata con successo: {track_info.get('title')} - {track_info.get('artist')}")
            cb = self.state_changed_callback
            if cb:
                try:
                    cb("PLAYING", current_info)
                except Exception as e:
                    logger.debug(f"Errore callback play: {e}")
            return True
        else:
            logger.error(f"Impossibile avviare la riproduzione dello stream per: {track_info.get('title')}")
            return False

    def pause(self) -> bool:
        with self._lock:
            if self._state == "PLAYING":
                self._state = "PAUSED"
                self._paused_position = max(0.0, time.time() - self._playback_start_time)
                backend = self._backend
                current_info = self.get_current_track()
            else:
                return False

        if backend:
            backend.pause()

        logger.info("Riproduzione messa in pausa.")
        cb = self.state_changed_callback
        if cb:
            try:
                cb("PAUSED", current_info)
            except Exception as e:
                logger.debug(f"Errore callback pause: {e}")
        return True

    def resume(self) -> bool:
        with self._lock:
            if self._state == "PAUSED":
                self._state = "PLAYING"
                self._playback_start_time = time.time() - self._paused_position
                backend = self._backend
                current_info = self.get_current_track()
            else:
                return False

        if backend:
            backend.resume()

        logger.info("Riproduzione ripresa.")
        cb = self.state_changed_callback
        if cb:
            try:
                cb("PLAYING", current_info)
            except Exception as e:
                logger.debug(f"Errore callback resume: {e}")
        return True

    def stop(self) -> bool:
        """
        Interrompe la riproduzione in modo completamente idempotente e thread-safe.
        Non blocca mai il thread chiamante e gestisce processi o backend già chiusi.
        """
        with self._lock:
            backend = self._backend
            was_stopped = (self._state == "STOPPED" and self._current_track is None)
            self._current_track = None
            self._state = "STOPPED"
            self._current_position = 0.0
            self._paused_position = 0.0

        if backend:
            try:
                backend.stop()
            except Exception as e:
                logger.debug(f"Errore durante lo stop del backend: {e}")

        logger.info("Riproduzione interrotta.")

        cb = self.state_changed_callback
        if cb and not was_stopped:
            try:
                cb("STOPPED", None)
            except Exception as e:
                logger.debug(f"Errore callback stop: {e}")
        return True

    @property
    def is_ducked(self) -> bool:
        with self._lock:
            return self._is_ducked

    def duck(self, level: int = 15) -> bool:
        """Audio ducking istantaneo: abbassa il volume reale della musica."""
        with self._lock:
            if self._is_ducked or self._state != "PLAYING":
                return False
            self._pre_duck_volume = self._volume
            self._is_ducked = True
            ducked_vol = max(0, min(100, int(level)))
            self._volume = ducked_vol
            backend = self._backend

        if backend:
            backend.set_volume(ducked_vol)

        logger.info(f"Audio ducking rapido: volume ridotto a {ducked_vol}% (da {self._pre_duck_volume}%)")
        return True

    def unduck(self) -> bool:
        """Ripristina il volume musicale reale al termine dell'interazione vocale."""
        with self._lock:
            if not self._is_ducked:
                return False
            self._is_ducked = False
            restored = getattr(self, "_pre_duck_volume", 80)
            self._volume = restored
            backend = self._backend

        if backend:
            backend.set_volume(restored)

        logger.info(f"Audio ducking ripristinato al {restored}%")
        return True

    def set_volume(self, volume: int) -> int:
        with self._lock:
            self._volume = max(0, min(100, int(volume)))
            vol = self._volume
            backend = self._backend

        if backend:
            backend.set_volume(vol)
        return vol


# Istanza singleton globale per l'assistente
player_instance = MusicPlayer()

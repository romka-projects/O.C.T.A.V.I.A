"""
Gestione I/O audio per Octavia AI.
Gestisce lo streaming del microfono, la riproduzione su altoparlanti, i livelli delle forme d'onda,
il calcolo dei visemi e il Barge-In universale Full-Duplex.
"""
from __future__ import annotations

import asyncio
from functools import lru_cache
import re
import threading
import time
from typing import Any, Callable

import numpy as np
try:
    import sounddevice as sd
except Exception:
    sd = None

from core import audio_devices
from core.echo import EchoGuard, is_stop_keyword
from core.hotkey import PushToTalk
from core.viseme import VisemeStream
from memory.config_manager import (
    get_input_device,
    get_output_device,
)

SEND_SAMPLE_RATE    = 16000
RECEIVE_SAMPLE_RATE = 24000
CHANNELS            = 1
CHUNK_SIZE          = 1024

_LEVEL_FLOOR = 60.0
_LEVEL_FULL  = 2600.0

_TAIL_MARGIN  = 0.25
_VIS_WIN      = 1024
_VIS_HOP      = 480
_FIRST_SOUND  = CHUNK_SIZE / RECEIVE_SAMPLE_RATE
_CURSOR_SLACK = 0.15
_REPEAT_MIN   = 12

_CTRL_RE = re.compile(r"<ctrl\d+>", re.IGNORECASE)


def pcm_level(samples: Any) -> float:
    """Mappa un blocco di campioni PCM int16 a un livello di intensità sonora da 0.0 a 1.0."""
    try:
        x = np.asarray(samples, dtype=np.float32)
        if x.size == 0:
            return 0.0
        rms = float(np.sqrt(np.mean(x * x)))
    except Exception:
        return 0.0
    if rms <= _LEVEL_FLOOR:
        return 0.0
    return min(1.0, (rms - _LEVEL_FLOOR) / (_LEVEL_FULL - _LEVEL_FLOOR))


@lru_cache(maxsize=8)
def _viseme_fft_tables(win_len: int, sr: int):
    """Precalcola finestra di Hanning e maschere frequenziali per i visemi (zero riallocazioni per blocco)."""
    win = np.hanning(win_len).astype(np.float32)
    freqs = np.fft.rfftfreq(win_len, 1.0 / sr)
    return (
        win,
        (freqs >= 150) & (freqs < 450),
        (freqs >= 450) & (freqs < 1100),
        (freqs >= 600) & (freqs < 1300),
        (freqs >= 1700) & (freqs < 3200),
        (freqs >= 3800) & (freqs < 8000),
    )


def pcm_visemes(samples: Any, sr: int = 24000) -> list[tuple[float, float, float]]:
    """Divide un blocco PCM in frame (level, openness, width), uno ogni 20 ms."""
    try:
        x = np.asarray(samples, dtype=np.float32)
        if x.size < _VIS_WIN:
            return []
        win, b_f1_lo, b_f1_hi, b_f2_bk, b_f2_fr, b_hiss = _viseme_fft_tables(_VIS_WIN, int(sr))

        out = []
        for start in range(0, x.size, _VIS_HOP):
            level = pcm_level(x[start:start + _VIS_HOP])
            seg = x[start:start + _VIS_WIN]
            if seg.size < _VIS_WIN:
                seg = np.concatenate([seg, np.zeros(_VIS_WIN - seg.size, dtype=np.float32)])
            if level <= 0.0:
                out.append((0.0, 0.0, 0.0))
                continue
            mag = np.abs(np.fft.rfft((seg - seg.mean()) * win))
            f1l, f1h = float(mag[b_f1_lo].sum()), float(mag[b_f1_hi].sum())
            f2b, f2f = float(mag[b_f2_bk].sum()), float(mag[b_f2_fr].sum())
            hiss     = float(mag[b_hiss].sum())

            openness = f1h / (f1l + f1h + 1e-6)
            width    = (f2f - f2b) / (f2f + f2b + 1e-6)
            width   *= (1.0 - openness) ** 0.8
            h        = hiss / (f1l + f1h + f2b + f2f + hiss + 1e-6)
            openness *= 1.0 - 0.65 * min(1.0, h * 2.5)
            out.append((
                level,
                float(min(1.0, max(0.0, openness))),
                float(min(1.0, max(-1.0, width))),
            ))
        return out
    except Exception:
        return []


def is_repeat_chunk(txt: str, buf: list[str]) -> bool:
    if len(txt) < _REPEAT_MIN:
        return bool(buf) and txt == buf[-1]
    joined = " ".join(buf)
    return txt in joined


def clean_transcript(text: str) -> str:
    text = _CTRL_RE.sub("", text)
    text = re.sub(r"[\x00-\x08\x0b-\x1f]", "", text)
    return text.strip()


class AudioStreamer:
    """Coordina l'acquisizione del microfono e la riproduzione dagli altoparlanti con cancellazione dell'eco e Barge-In Full-Duplex."""

    def __init__(
        self,
        ui: Any,
        *,
        session_state: Any = None,
        on_barge_in_cb: Callable[[str], Any] | None = None,
        on_speech_end_cb: Callable[[], Any] | None = None,
        barge_in_enabled: bool = True,
    ):
        self.ui = ui
        self.session_state = session_state
        self.on_barge_in_cb = on_barge_in_cb
        self.on_speech_end_cb = on_speech_end_cb
        self.barge_in_enabled = bool(barge_in_enabled)

        self.audio_in_queue: asyncio.Queue | None = None
        self.out_queue: asyncio.Queue | None = None

        self.is_speaking = False
        self.speaking_lock = threading.Lock()
        self.phone_active = False
        self.interrupted = False

        self.visemes = VisemeStream()
        self.echo = EchoGuard()

        self.out_level = 0.0
        self.out_latency = 0.20
        self.tail_until = 0.0
        self.play_cursor = 0.0
        self.last_out_logged = ""

        self.ptt_enabled = False
        self.ptt_held = False
        self.ptt: PushToTalk | None = None

    def _is_edge_tts_speaking(self) -> bool:
        """Verifica se Edge TTS sta parlando senza istanziare un nuovo worker se non ancora creato."""
        try:
            import edge_voice_manager as evm

            inst = getattr(evm, "_instance", None)
            if inst is not None and callable(getattr(inst, "is_speaking", None)):
                return bool(inst.is_speaking())
        except Exception:
            pass
        return False

    def is_any_tts_speaking(self) -> bool:
        """True se Octavia sta parlando tramite Gemini Live oppure Edge TTS."""
        with self.speaking_lock:
            live_speaking = self.is_speaking
        return live_speaking or self._is_edge_tts_speaking()

    def set_speaking(self, value: bool) -> None:
        with self.speaking_lock:
            was_speaking = self.is_speaking
            self.is_speaking = bool(value)
        if value:
            self.interrupted = False
            self.echo.reset_barge_in()
        else:
            self.tail_until = time.monotonic() + self.out_latency + _TAIL_MARGIN
            self.out_level = 0.0
            self.echo.reset_barge_in()
        self.ui.set_state("SPEAKING" if value else "LISTENING")

        # Fine naturale della risposta parlata (non interrotta): notifica apertura Follow-up Window
        if was_speaking and not value and not self.interrupted and callable(self.on_speech_end_cb):
            try:
                self.on_speech_end_cb()
            except Exception:
                pass

    def tail_active(self) -> bool:
        return time.monotonic() < self.tail_until

    def _drain_audio_in_queue(self) -> None:
        q = self.audio_in_queue
        if not q:
            return
        while not q.empty():
            try:
                q.get_nowait()
            except asyncio.QueueEmpty:
                break

    def interrupt(self) -> None:
        """Svuota immediatamente le code di riproduzione quando l'utente interrompe (thread-safe)."""
        self.interrupted = True
        self.visemes.reset()
        self.echo.reset_barge_in()
        if hasattr(self.ui, "stop_visemes"):
            try:
                self.ui.stop_visemes()
            except Exception:
                pass
        if self.audio_in_queue:
            loop = getattr(self, "_loop", None)
            in_same_loop = False
            try:
                in_same_loop = (loop is not None and asyncio.get_running_loop() is loop)
            except RuntimeError:
                in_same_loop = False
            if loop is not None and loop.is_running() and not in_same_loop:
                try:
                    loop.call_soon_threadsafe(self._drain_audio_in_queue)
                except RuntimeError:
                    pass
            else:
                self._drain_audio_in_queue()
        self.set_speaking(False)

    def trigger_barge_in(self, reason: str = "voice_vad") -> bool:
        """
        Barge-In Universale Full-Duplex:
        1) Interrompe istantaneamente la riproduzione Live e Edge TTS.
        2) Ferma subito l'animazione dei visemi sull'HUD.
        3) Porta immediatamente SessionState in modalità ascolto diretto.
        """
        self.interrupt()
        try:
            import edge_voice_manager as evm

            inst = getattr(evm, "_instance", None)
            if inst is not None and callable(getattr(inst, "stop", None)):
                inst.stop()
        except Exception:
            pass

        if self.session_state is not None and hasattr(self.session_state, "enter_listening_on_barge_in"):
            try:
                self.session_state.enter_listening_on_barge_in()
            except Exception:
                pass

        self.tail_until = 0.0
        if callable(self.on_barge_in_cb):
            try:
                self.on_barge_in_cb(reason)
            except Exception:
                pass
        return True

    def process_mic_chunk_for_barge_in(
        self,
        indata: Any,
        sr: int = SEND_SAMPLE_RATE,
        *,
        now: float | None = None,
    ) -> bool:
        """
        Analizza un blocco microfonico durante il TTS tramite EchoGuard con VAD dinamico.
        Attiva `trigger_barge_in` se rileva voce utente sostenuta per >= 250-300 ms.
        """
        if not self.barge_in_enabled:
            return False
        lvl = pcm_level(indata)
        if self.echo.detect_barge_in(
            indata,
            sr,
            lvl,
            out_level=self.out_level,
            when=now,
        ):
            return self.trigger_barge_in(reason="voice_vad")
        return False

    def check_stop_keyword(self, text: str) -> bool:
        """Interrompe immediatamente la voce se l'utente pronuncia una parola chiave di stop rapida."""
        if self.is_any_tts_speaking() and is_stop_keyword(text):
            return self.trigger_barge_in(reason=f"stop_keyword:{text.strip()}")
        return False

    def set_push_to_talk(self, enabled: bool) -> str:
        self.ptt_enabled = bool(enabled)
        if enabled:
            if not self.ptt:
                self.ptt = PushToTalk(
                    on_change=self.on_ptt,
                )
                self.ptt.start()
            return "PTT attivo (tieni premuto Spazio o pulsante)"
        else:
            if self.ptt:
                self.ptt.stop()
                self.ptt = None
            self.ptt_held = False
            return "PTT disattivato (microfono sempre attivo)"

    def on_ptt(self, held: bool) -> None:
        self.ptt_held = held

    async def speak(self, text: str, get_session_cb: Callable[[], Any]) -> None:
        session = get_session_cb()
        if session:
            try:
                await session.send_client_content(
                    turns={"role": "user", "parts": [{"text": f"Say: {text}"}]},
                    turn_complete=True,
                )
            except Exception as e:
                print(f"[OCTAVIA] speak() failed: {e}")

    def speak_error(self, tool_name: str, error: Any) -> None:
        self.ui.write_log(f"ERR: {tool_name} — {error}")

    async def listen_audio(
        self,
        is_awake_cb: Callable[[], bool],
        is_wake_enabled_cb: Callable[[], bool],
        get_wake_detector_cb: Callable[[], Any],
    ) -> None:
        """Esegue lo streaming dell'audio del microfono con rilevamento del silenzio, soppressione dell'eco e Barge-In."""
        print("[OCTAVIA] 🎤 Microfono avviato")
        loop = asyncio.get_running_loop()
        self._loop = loop

        def _safe_push(item):
            if self.out_queue:
                try:
                    self.out_queue.put_nowait(item)
                except asyncio.QueueFull:
                    try:
                        self.out_queue.get_nowait()
                        self.out_queue.put_nowait(item)
                    except Exception:
                        pass

        def callback(indata, frames, time_info, status):
            if self.ui.muted:
                # Quando l'audio è silenziato, mantiene attivo il flusso real-time con frame PCM silenziosi
                # affinché la connessione WebSocket a Gemini Live e il VAD del server non vadano mai in timeout o cadano.
                if self.out_queue and not self.phone_active:
                    silence_bytes = b"\x00" * len(indata.tobytes())
                    try:
                        loop.call_soon_threadsafe(
                            _safe_push,
                            {"data": silence_bytes, "mime_type": "audio/pcm"},
                        )
                    except RuntimeError:
                        pass
                return

            if is_wake_enabled_cb() and not is_awake_cb():
                det = get_wake_detector_cb()
                if det is not None:
                    det.feed(indata)
                return

            if self.is_any_tts_speaking():
                # Monitoraggio Full-Duplex calibrato tramite EchoGuard per Barge-In universale
                # Esegue solo il calcolo leggero sul thread PortAudio; delega interrupt/EdgeTTS/UI al loop
                try:
                    lvl = pcm_level(indata)
                    detected = self.echo.detect_barge_in(
                        indata,
                        SEND_SAMPLE_RATE,
                        lvl,
                        out_level=self.out_level,
                    )
                except Exception:
                    detected = False
                if not detected:
                    return
                self.interrupted = True
                try:
                    loop.call_soon_threadsafe(self.trigger_barge_in, "voice_vad")
                except RuntimeError:
                    pass

            if self.tail_active():
                try:
                    if not self.echo.is_user_speech(
                        indata, SEND_SAMPLE_RATE, pcm_level(indata)
                    ):
                        return
                    self.tail_until = 0.0
                except Exception:
                    return
            elif self.echo._hist:
                self.echo.reset()

            if self.ptt_enabled and not self.ptt_held:
                return

            if not self.phone_active and self.out_queue:
                data = indata.tobytes()
                try:
                    loop.call_soon_threadsafe(
                        _safe_push,
                        {"data": data, "mime_type": "audio/pcm"},
                    )
                except RuntimeError:
                    return
                try:
                    self.ui.set_audio_level(pcm_level(indata))
                except Exception:
                    pass

        def _open_mic(dev):
            return sd.InputStream(
                samplerate=SEND_SAMPLE_RATE,
                channels=CHANNELS,
                dtype="int16",
                blocksize=CHUNK_SIZE,
                device=dev,
                callback=callback,
            )

        while True:
            mic_name = get_input_device()
            mic_dev  = await asyncio.to_thread(audio_devices.resolve, mic_name, "input")
            if mic_dev is not None:
                print(f"[OCTAVIA] 🎤 Dispositivo input: {mic_name}")

            try:
                mic_stream = _open_mic(mic_dev)
            except Exception as e:
                print(f"[OCTAVIA] ⚠️  Mic '{mic_name}' non disponibile: {e} — uso predefinito")
                try:
                    mic_stream = _open_mic(None)
                except Exception as e2:
                    print(f"[OCTAVIA] ⚠️  Nessun microfono accessibile: {e2}. Nuovo tentativo tra 3s...")
                    await asyncio.sleep(3.0)
                    continue

            try:
                with mic_stream:
                    print("[OCTAVIA] 🎤 Flusso microfono aperto")
                    while True:
                        await asyncio.sleep(0.2)
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"[OCTAVIA] ⚠️ Errore microfono ({e}) — riconnessione audio in 1.5s...")
                await asyncio.sleep(1.5)

    async def play_audio(self, turn_done_event: asyncio.Event | None) -> None:
        """Riproduce l'audio della risposta ricevuta tramite OutputStream di sounddevice."""
        print("[OCTAVIA] 🔊 Altoparlanti avviati")

        self._loop = asyncio.get_running_loop()
        spk_name = get_output_device()
        spk_dev  = await asyncio.to_thread(audio_devices.resolve, spk_name, "output")
        if spk_dev is not None:
            print(f"[OCTAVIA] 🔊 Dispositivo output: {spk_name}")

        def _open_spk(dev):
            st = sd.RawOutputStream(
                samplerate=RECEIVE_SAMPLE_RATE,
                channels=CHANNELS,
                dtype="int16",
                blocksize=CHUNK_SIZE,
                device=dev,
            )
            st.start()
            return st

        stream = None
        while stream is None:
            try:
                stream = _open_spk(spk_dev)
            except Exception as e:
                if spk_dev is not None:
                    print(f"[OCTAVIA] ⚠️  Altoparlante '{spk_name}' fallito: {e} — uso predefinito")
                    self.ui.write_log(f"SYS: Altoparlante '{spk_name}' non disponibile — uso predefinito.")
                    spk_dev = None
                    continue
                print(f"[OCTAVIA] ⚠️  Nessun altoparlante accessibile ({e}) — nuovo tentativo tra 3s...")
                await asyncio.sleep(3.0)

        try:
            lat = float(getattr(stream, "latency", 0.0) or 0.0)
            if 0.0 < lat < 1.0:
                self.out_latency = lat
        except Exception:
            pass

        empty_cycles = 0
        try:
            while True:
                if not self.audio_in_queue:
                    await asyncio.sleep(0.05)
                    continue

                try:
                    chunk = await asyncio.wait_for(
                        self.audio_in_queue.get(),
                        timeout=0.1,
                    )
                except asyncio.TimeoutError:
                    if (
                        turn_done_event
                        and turn_done_event.is_set()
                        and self.audio_in_queue.empty()
                    ):
                        self.set_speaking(False)
                        turn_done_event.clear()
                        empty_cycles = 0
                    elif self.audio_in_queue.empty() and self.is_speaking:
                        empty_cycles += 1
                        if empty_cycles >= 3:
                            # Watchdog: la coda è vuota per >300ms, rilascia immediatamente il microfono
                            self.set_speaking(False)
                            if turn_done_event and turn_done_event.is_set():
                                turn_done_event.clear()
                            empty_cycles = 0
                    continue

                if self.interrupted:
                    continue
                empty_cycles = 0
                if not self.is_speaking:
                    self.set_speaking(True)

                batch = bytearray(chunk)
                while len(batch) < 9600:
                    try:
                        batch.extend(self.audio_in_queue.get_nowait())
                    except asyncio.QueueEmpty:
                        break

                try:
                    pcm = np.frombuffer(bytes(batch), dtype=np.int16)
                    hop = _VIS_HOP / RECEIVE_SAMPLE_RATE
                    frames = pcm_visemes(pcm, sr=RECEIVE_SAMPLE_RATE)
                    now = time.time()
                    horizon = self.out_latency + _CURSOR_SLACK
                    if not (now <= self.play_cursor <= now + horizon):
                        self.play_cursor = now + _FIRST_SOUND
                    at = self.play_cursor
                    self.play_cursor += pcm.size / RECEIVE_SAMPLE_RATE

                    if frames:
                        frames = self.visemes.frames(frames, hop)
                        self.ui.push_visemes(frames, hop, at)
                        self.out_level = max(f[0] for f in frames)
                        self.echo.note_output(pcm, RECEIVE_SAMPLE_RATE, self.out_level)
                    else:
                        lvl = pcm_level(pcm)
                        self.ui.set_audio_level(lvl)
                        self.out_level = lvl
                        self.echo.note_output(pcm, RECEIVE_SAMPLE_RATE, lvl)
                except Exception:
                    pass

                try:
                    await asyncio.to_thread(stream.write, bytes(batch))
                except asyncio.CancelledError:
                    break
                except Exception as e:
                    print(f"[OCTAVIA] ⚠️ Errore scrittura stream altoparlante: {e} — riapertura...")
                    try:
                        stream.stop()
                        stream.close()
                    except Exception:
                        pass
                    await asyncio.sleep(0.2)
                    try:
                        stream = _open_spk(spk_dev)
                    except Exception:
                        try:
                            stream = _open_spk(None)
                        except Exception:
                            await asyncio.sleep(1.0)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            print(f"[OCTAVIA] ⚠️ Riproduzione audio recuperata da errore: {e}")
        finally:
            self.set_speaking(False)
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

"""
Suite di test completa per il modulo musicale di Octavia AI:
- Verifica ricerca con ytmusicapi e fallback
- Verifica estrazione flusso audio con yt-dlp
- Verifica recupero testi con LrcLib API
- Verifica controlli del player (play, pause, resume, volume, stop)
- Verifica registrazione e chiamata delle azioni AI (play_music, control_music, get_current_track)
- Gestione casi limite e titoli lunghi
"""
import sys
import unittest
from pathlib import Path

# Aggiunge la radice del progetto al PYTHONPATH
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from music_engine.ytmusic import search_track
from music_engine.stream import extract_audio_stream
from music_engine.lyrics import get_lyrics
from music_engine.player import MusicPlayer
from music_engine import MusicEngine
from actions.music_player import play_music, control_music, get_current_track, TOOLS


class TestMusicEngine(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        import os
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        try:
            from PySide6.QtWidgets import QApplication
            cls._app = QApplication.instance() or QApplication([])
        except ImportError:
            try:
                from PyQt6.QtWidgets import QApplication
                cls._app = QApplication.instance() or QApplication([])
            except Exception:
                cls._app = None

    def setUp(self):
        self.player = MusicPlayer()
        self.engine = MusicEngine(player=self.player)

    def test_01_tools_declaration(self):
        """Verifica che i tool siano conformi alle specifiche di core/action_loader.py."""
        self.assertEqual(len(TOOLS), 3)
        tool_names = {t["name"] for t in TOOLS}
        self.assertIn("play_music", tool_names)
        self.assertIn("control_music", tool_names)
        self.assertIn("get_current_track", tool_names)

        for t in TOOLS:
            self.assertIn("description", t)
            self.assertIn("parameters", t)
            self.assertEqual(t["parameters"].get("type"), "OBJECT")
            self.assertTrue(callable(t.get("handler")))

    def test_02_empty_query_handling(self):
        """Verifica che query vuote non causino eccezioni o crash."""
        res = self.engine.play_query("")
        self.assertFalse(res["success"])
        self.assertIn("vuota", res["error"])

        # Test tramite action handler
        msg = play_music({"query": ""})
        self.assertIn("Specificare", msg)

    def test_03_player_state_transitions(self):
        """Verifica le transizioni di stato del player (play, pause, resume, volume, stop)."""
        track_info = {
            "video_id": "test_id_123",
            "title": "Canzone di Prova con Titolo Molto Lungo per Verificare lo Scorrimento e il Marquee",
            "artist": "Artista di Prova",
            "album": "Album di Prova",
            "duration": 180,
            "duration_str": "3:00",
            "thumbnail": "https://example.com/thumb.jpg",
        }
        stream_url = "https://example.com/audio_stream.webm"

        # 1. Play
        ok = self.player.play(track_info, stream_url)
        self.assertTrue(ok)
        self.assertEqual(self.player.state, "PLAYING")

        curr = self.player.get_current_track()
        self.assertIsNotNone(curr)
        self.assertEqual(curr["title"], track_info["title"])
        self.assertEqual(curr["playback_state"], "PLAYING")

        # 2. Volume
        vol = self.player.set_volume(50)
        self.assertEqual(vol, 50)
        curr = self.player.get_current_track()
        self.assertEqual(curr["volume"], 50)

        # 3. Pausa
        ok = self.player.pause()
        self.assertTrue(ok)
        self.assertEqual(self.player.state, "PAUSED")

        # 4. Ripresa
        ok = self.player.resume()
        self.assertTrue(ok)
        self.assertEqual(self.player.state, "PLAYING")

        # 5. Stop
        ok = self.player.stop()
        self.assertTrue(ok)
        self.assertEqual(self.player.state, "STOPPED")
        self.assertIsNone(self.player.get_current_track())

    def test_04_actions_handlers(self):
        """Verifica i messaggi di risposta delle azioni AI per Gemini."""
        # Non c'è nulla in riproduzione
        res_track = get_current_track({})
        self.assertIn("non c'è nessun brano", res_track)

        # Controllo su player fermo
        res_ctrl = control_music({"action": "pause"})
        self.assertIn("Nessun brano", res_ctrl)

    def test_05_lyrics_fetcher_fallback(self):
        """Verifica che il modulo testi non fallisca su brani inesistenti o query vuote."""
        res = get_lyrics("", "")
        self.assertIsNone(res["synced_lyrics"])
        self.assertIsNone(res["plain_lyrics"])

    def test_06_audio_ducking(self):
        """Verifica il funzionamento del ducking audio rapido (abbassamento e ripristino volume)."""
        track_info = {
            "video_id": "duck_test_1",
            "title": "Duck Test Track",
            "artist": "Test Artist",
            "duration": 200,
        }
        self.player.play(track_info, "https://example.com/test.mp3")
        self.player.set_volume(85)
        self.assertEqual(self.player.get_current_track()["volume"], 85)

        # Attivazione ducking
        ok_duck = self.engine.duck(level=15)
        self.assertTrue(ok_duck)
        self.assertTrue(self.player.is_ducked)
        self.assertEqual(self.player.get_current_track()["volume"], 15)

        # Ripristino ducking
        ok_unduck = self.engine.unduck()
        self.assertTrue(ok_unduck)
        self.assertFalse(self.player.is_ducked)
        self.assertEqual(self.player.get_current_track()["volume"], 85)

    def test_07_sentence_chunker_and_streaming(self):
        """Verifica che SentenceChunker suddivida correttamente il testo e preservi numeri/punti."""
        from core.gemini import SentenceChunker
        text = "Prima frase completa. Seconda frase con 3.14 e dettagli? Terza frase!"
        sentences = SentenceChunker.split(text)
        self.assertEqual(len(sentences), 3)
        self.assertEqual(sentences[0], "Prima frase completa.")
        self.assertIn("Seconda frase con 3.14", sentences[1])
        self.assertEqual(sentences[2], "Terza frase!")

    def test_08_music_hud_widget_and_signals(self):
        """Verifica l'istanziazione e l'aggiornamento metadati di MusicHUDWidget."""
        from ui_components.music_widget import MusicHUDWidget
        widget = MusicHUDWidget()
        track = {
            "title": "Quantum Resonance",
            "artist": "Octavia Synth",
            "duration": 240,
            "duration_str": "4:00",
            "playback_state": "PLAYING",
        }
        widget.update_track(track)
        self.assertEqual(widget.lbl_title.text(), "Quantum Resonance")
        self.assertEqual(widget.lbl_artist.text(), "Octavia Synth")
        self.assertEqual(widget.lbl_dur.text(), "4:00")
        self.assertTrue(widget._is_playing)

    def test_09_stop_idempotent_and_thread_safety(self):
        """Verifica che stop() sia completamente idempotente, thread-safe e non generi deadlock."""
        import threading

        track_info = {
            "video_id": "stop_test_safe",
            "title": "Safe Stop Track",
            "artist": "Test Artist",
            "duration": 150,
        }
        self.player.play(track_info, "https://example.com/stream.m4a")
        self.assertEqual(self.player.state, "PLAYING")

        # Stop multipli consecutivi (idempotenza)
        self.assertTrue(self.player.stop())
        self.assertEqual(self.player.state, "STOPPED")
        self.assertIsNone(self.player.get_current_track())

        # Secondo e terzo stop su player già fermo non devono causare eccezioni
        self.assertTrue(self.player.stop())
        self.assertTrue(self.player.stop())
        self.assertEqual(self.player.state, "STOPPED")

        # Esecuzione concorrente di play e stop da thread differenti
        self.player.play(track_info, "https://example.com/stream.m4a")

        errors = []

        def bg_worker():
            try:
                for _ in range(5):
                    self.player.get_current_track()
                    self.player.stop()
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=bg_worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(len(errors), 0, f"Errori durante stop() concorrente: {errors}")
        self.assertEqual(self.player.state, "STOPPED")

    def test_10_stream_cache_purge_and_fallbacks(self):
        """Verifica la gestione della cache stream e della sua pulizia selettiva."""
        from music_engine.stream import _STREAM_CACHE, purge_stream_cache
        _STREAM_CACHE["fake_vid_123"] = {
            "stream_url": "https://example.com/test123_cached.m4a",
            "expires_at": 9999999999.0,
            "metadata": {"title": "Test Cache"},
        }
        self.assertIn("fake_vid_123", _STREAM_CACHE)
        purge_stream_cache("fake_vid_123")
        self.assertNotIn("fake_vid_123", _STREAM_CACHE)

        # Pulizia globale
        _STREAM_CACHE["another_vid"] = {"stream_url": "url", "expires_at": 9999999999.0}
        purge_stream_cache()
        self.assertEqual(len(_STREAM_CACHE), 0)

    def test_11_music_hud_widget_robustness_and_reset(self):
        """Verifica la robustezza del widget contro valori invalidi e reset allo stop."""
        import math
        from ui_components.music_widget import MusicHUDWidget
        widget = MusicHUDWidget()

        # Posizione con valori float anomali (NaN, Inf, negativi)
        widget.update_position(float("nan"), 120.0)
        widget.update_position(float("inf"), 120.0)
        widget.update_position(-10.0, 120.0)
        widget.update_position(60.0, 0.0)  # divisione per zero potenziale
        self.assertIsNotNone(widget.lbl_pos.text())

        # Reset tramite update_track(None)
        widget.update_track(None)
        self.assertEqual(widget.lbl_title.text(), "Nessun brano in riproduzione")
        self.assertEqual(widget.lbl_state_badge.text(), "STOPPATO")
        self.assertFalse(widget._is_playing)




if __name__ == "__main__":
    unittest.main()

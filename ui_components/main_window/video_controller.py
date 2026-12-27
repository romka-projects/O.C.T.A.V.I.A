"""
ui_components/main_window/video_controller.py — Controller dedicato per la riproduzione video sull'HUD (QtMultimedia, volume, qualità, mute).
"""
from __future__ import annotations

from ui_components.main_window._shared import *  # noqa: F401, F403


class VideoControllerMixin:
    """Controller dedicato per la riproduzione video sull'HUD (QtMultimedia, volume, qualità, mute)."""

    def _on_video_open(self, source: str, title: str, muted: bool,
                       audio_source: str = "") -> None:

        if not HAVE_VIDEO or not self._video_player:
            self.write_log("SYS: Video playback is not available in this Qt install.")
            return

        # Un video e la fotocamera in tempo reale non possono condividere il centro dell'HUD.
        self._cam_stop.set()
        self._video_title.setText(f"▶  {(title or 'VIDEO')[:44].upper()}")
        if not hasattr(self, "_current_video_source") or not self._current_video_source:
            self._current_video_source = source
        self._current_video_title = title or getattr(self, "_current_video_title", "VIDEO")
        if hasattr(self, "_video_play_btn"):
            self._video_play_btn.setText("⏸  PAUSA")
        if hasattr(self, "_video_timeline_slider"):
            if getattr(self, "_pending_video_resume_pos", 0) == 0:
                self._video_timeline_slider.setValue(0)

        self._video_split = bool(audio_source)
        self._set_video_muted(bool(muted))
        url = (QUrl.fromLocalFile(source) if Path(source).exists()
               else QUrl(source))

        self._video_player.setSource(url)
        if self._video_split:
            self._video_sound.setSource(QUrl(audio_source))

        self._hud_cam_stack.setCurrentIndex(2)
        self._video_on = True
        # Riesegue ora che il video risulta in riproduzione: _set_video_muted è stato eseguito
        # prima di questa riga e non ha rilevato alcun video, quindi il controllo del microfono non ha avuto effetto.
        self._sync_mic_for_video()
        self._video_player.play()
        if self._video_split:
            self._video_sound.play()
            self._video_sync.start()

    def _fit_video(self, *_a) -> None:
        """Adatta l'immagine al pannello, preservandone le proporzioni."""
        if not (self._video_item and self._video_widget):
            return

        try:
            native = self._video_item.nativeSize()
            if native.isEmpty():
                return

            view = self._video_widget.viewport().size()
            scale = min(view.width() / native.width(),
                        view.height() / native.height())

            w, h = native.width() * scale, native.height() * scale
            self._video_item.setSize(QSizeF(w, h))
            self._video_scene.setSceneRect(0, 0, w, h)
            self._video_widget.centerOn(self._video_item)

        except Exception:
            pass

    def _on_video_media_status(self, status) -> None:
        if HAVE_VIDEO and self._video_player:
            if status == QMediaPlayer.MediaStatus.EndOfMedia:
                self._on_video_close()
            elif status in (QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferedMedia):
                if getattr(self, "_pending_video_resume_pos", 0) > 0:
                    resume_pos = self._pending_video_resume_pos
                    self._pending_video_resume_pos = 0
                    self._video_player.setPosition(resume_pos)
                    if hasattr(self, "_video_sound") and self._video_sound:
                        try:
                            self._video_sound.setPosition(resume_pos)
                        except Exception:
                            pass

    def _on_video_playback_state(self, state) -> None:
        if HAVE_VIDEO and self._video_player:
            if state == QMediaPlayer.PlaybackState.StoppedState and self._video_on:
                self._sync_mic_for_video()

    def _on_video_close(self) -> None:
        if self._video_sync:
            self._video_sync.stop()

        for p in (self._video_player, self._video_sound):
            if p:
                try:
                    p.stop()
                    p.setSource(QUrl())

                except Exception:
                    pass

        self._video_split = False
        self._video_on = False
        self._current_video_source = ""
        self._pending_video_resume_pos = 0
        self._hud_cam_stack.setCurrentIndex(0)
        # Riattiva immediatamente e in modo affidabile il microfono se era stato silenziato automaticamente
        if self._video_auto_muted:
            self._video_auto_muted = False
            self._set_muted(False, "Video terminato/chiuso — microfono ripristinato.")

        else:
            self._sync_mic_for_video()

    def pause_video(self) -> None:
        if threading.current_thread() is not threading.main_thread():
            QTimer.singleShot(0, self.pause_video)
            return
        if HAVE_VIDEO and self._video_player:
            self._video_player.pause()
            if hasattr(self, "_video_sound") and self._video_sound:
                try:
                    self._video_sound.pause()
                except Exception:
                    pass
            if hasattr(self, "_video_play_btn"):
                self._video_play_btn.setText("▶  RIPRENDI")

    def resume_video(self) -> None:
        if threading.current_thread() is not threading.main_thread():
            QTimer.singleShot(0, self.resume_video)
            return
        if HAVE_VIDEO and self._video_player:
            self._video_player.play()
            if hasattr(self, "_video_sound") and self._video_sound:
                try:
                    self._video_sound.play()
                except Exception:
                    pass
            if hasattr(self, "_video_play_btn"):
                self._video_play_btn.setText("⏸  PAUSA")

    def _toggle_video_play_pause(self) -> None:
        if not HAVE_VIDEO or not self._video_player:
            return
        try:
            from PyQt6.QtMultimedia import QMediaPlayer
            state = self._video_player.playbackState()
            if state == QMediaPlayer.PlaybackState.PlayingState:
                self.pause_video()
            else:
                self.resume_video()
        except Exception:
            self.pause_video()

    def _on_video_duration_changed(self, duration: int) -> None:
        """Aggiorna il range massimo dello slider quando si conosce la durata del video."""
        if hasattr(self, "_video_timeline_slider"):
            self._video_timeline_slider.setMaximum(duration if duration > 0 else 0)

    def _on_video_position_changed(self, position: int) -> None:
        """Sposta lo slider automaticamente mentre il video viene riprodotto."""
        if hasattr(self, "_video_timeline_slider") and not self._video_timeline_slider.isSliderDown():
            self._video_timeline_slider.setValue(position)

    def _on_video_slider_moved(self, position: int) -> None:
        """Salta al punto esatto del video quando l'utente trascina lo slider."""
        if HAVE_VIDEO and self._video_player:
            self._video_player.setPosition(position)
            if hasattr(self, "_video_sound") and self._video_sound:
                try:
                    self._video_sound.setPosition(position)
                except Exception:
                    pass

    def _on_quality_changed(self, quality_text: str) -> None:
        """Aggiorna il formato video in base alla qualità selezionata."""
        format_map = {
            "1080p": "bestvideo[height<=1080]+bestaudio/best[height<=1080]",
            "720p":  "bestvideo[height<=720]+bestaudio/best[height<=720]",
            "480p":  "bestvideo[height<=480]+bestaudio/best[height<=480]",
            "360p":  "bestvideo[height<=360]+bestaudio/best[height<=360]",
            "Auto":  "bestvideo+bestaudio/best"
        }
        selected_format = format_map.get(quality_text, "bestvideo+bestaudio/best")
        self.write_log(f"SYS: Qualità video impostata su {quality_text} ({selected_format})")
        self._video_quality = quality_text
        self._video_quality_format = selected_format
        # Se è in riproduzione un video da YouTube, memorizziamo la preferenza 
        # e ricarichiamo il flusso con il nuovo formato.
        if hasattr(self, "_current_video_source") and self._current_video_source and getattr(self, "_video_on", False):
            # Riavvia la riproduzione applicando il formato yt-dlp aggiornato
            self._reload_video_with_quality(quality_text)

    def _reload_video_with_quality(self, quality_text: str) -> None:
        """Ricarica il flusso video in corso alla nuova qualità mantenendo la posizione."""
        if not getattr(self, "_video_on", False) or not getattr(self, "_current_video_source", None):
            return

        source = self._current_video_source
        pos = self._video_player.position() if (HAVE_VIDEO and self._video_player) else 0
        self._pending_video_resume_pos = pos

        def _worker():
            try:
                from actions.video_player import _resolve_youtube, _YT
                if _YT.search(source) or not (Path(source).exists() or source.endswith((".mp4", ".mkv", ".avi", ".webm"))):
                    url, audio_url, title, err = _resolve_youtube(source, quality=quality_text)
                    if url:
                        is_muted = getattr(self, "_video_muted", False)
                        self._video_open_sig.emit(url, title or getattr(self, "_current_video_title", ""), is_muted, audio_url)
            except Exception as e:
                self.write_log(f"SYS: Impossibile ricaricare la qualità video: {e}")

        threading.Thread(target=_worker, daemon=True, name="video-reload-quality").start()

    def get_video_quality(self) -> str:
        """Restituisce l'impostazione di qualità video corrente."""
        if hasattr(self, "_video_quality_combo") and self._video_quality_combo:
            return self._video_quality_combo.currentText()
        return getattr(self, "_video_quality", "Auto")

    def _on_video_volume_changed(self, value: int) -> None:
        """Regola il volume del QMediaPlayer in base allo slider dell'HUD."""
        if HAVE_VIDEO:
            # Converte il valore intero (0-100) in float (0.0 - 1.0) per QAudioOutput
            vol_float = float(value) / 100.0
            if hasattr(self, "_video_audio") and self._video_audio:
                self._video_audio.setVolume(vol_float)
            elif hasattr(self, "_video_player") and self._video_player:
                # Fallback per versioni differenti di QMediaPlayer
                try:
                    self._video_player.setVolume(value)
                except Exception:
                    pass
            if hasattr(self, "_video_sound_out") and self._video_sound_out:
                try:
                    self._video_sound_out.setVolume(vol_float)
                except Exception:
                    pass

    def set_video_volume(self, volume: int) -> None:
        """Imposta il volume da 0 a 100 (thread-safe)."""
        if threading.current_thread() is not threading.main_thread():
            QTimer.singleShot(0, lambda v=volume: self.set_video_volume(v))
            return
        vol_float = max(0.0, min(100.0, float(volume))) / 100.0
        if HAVE_VIDEO and self._video_audio:
            self._video_audio.setVolume(vol_float)
        if hasattr(self, "_video_sound_out") and self._video_sound_out:
            try:
                self._video_sound_out.setVolume(vol_float)
            except Exception:
                pass
        if hasattr(self, "_video_volume_slider"):
            val_int = int(max(0, min(100, volume)))
            if self._video_volume_slider.value() != val_int:
                self._video_volume_slider.blockSignals(True)
                self._video_volume_slider.setValue(val_int)
                self._video_volume_slider.blockSignals(False)

    def _set_video_muted(self, muted: bool) -> None:
        """Silenzia l'uscita audio attiva per questo video."""
        muted = bool(muted)
        self._video_muted = muted
        if self._video_audio:
            # Quando l'audio è un flusso separato questo player non ne possiede, ma
            # silenziare anche questo non costa nulla e mantiene identici i due percorsi.
            self._video_audio.setMuted(muted)

        if self._video_sound_out:
            self._video_sound_out.setMuted(muted)

        self._sync_video_mute_btn()
        self._sync_mic_for_video()

    def _on_video_mute(self, muted: bool) -> None:
        self._set_video_muted(muted)

    def _sync_mic_for_video(self) -> None:
        """Chiude il microfono mentre il video emette audio.



        Octavia sottrae il PROPRIO audio dal microfono — questo è ciò che

        fa core/echo.py — ma un video viene riprodotto attraverso un'uscita

        completamente diversa, quindi il filtro di guardia non lo rileva e l'assistente risponde

        all'audio del filmato. Non esiste configurazione in cui un microfono aperto e un

        altoparlante nella stessa stanza non provochino questo comportamento.



        Pertanto il microfono viene chiuso per l'esatta durata di emissione dell'audio, e

        si riapre automaticamente non appena l'audio cessa o il video viene chiuso.

        Solo se è stata Octavia a chiuderlo: un microfono che l'utente ha silenziato manualmente rimane

        muto, e premere il tasto mute durante un video restituisce definitivamente

        la decisione all'utente.

        """
        out = self._video_sound_out if self._video_split else self._video_audio
        sound_on = bool(self._video_on and out and not out.isMuted())
        if sound_on and not self._muted:
            self._video_auto_muted = True
            self._set_muted(True, "Il suono del video è attivo — silenzialo, chiudilo o premi F4 per parlare.")

        elif not sound_on and self._video_auto_muted:
            self._video_auto_muted = False
            self._set_muted(False, "Video silenziato — microfono ripristinato.")

    def _sync_video_sound(self) -> None:
        """Mantiene la colonna sonora separata sincronizzata con il video.



        Due player avviati nello stesso istante non restano sincronizzati: gestiscono il buffer

        in modo indipendente, e su un flusso reale è stato misurato uno sfasamento di circa mezzo

        secondo dopo nove secondi. Pertanto l'audio viene riallineato al

        video ogni volta che la deviazione diventa percettibile — e solo allora, poiché

        correggere uno scarto inferiore risulterebbe a sua volta udibile.

        """
        if not (self._video_split and self._video_sound and self._video_player):
            return

        try:
            if self._video_player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
                return

            drift = self._video_sound.position() - self._video_player.position()
            if abs(drift) > 300:
                self._video_sound.setPosition(self._video_player.position())

        except Exception:
            pass

    def _sync_video_mute_btn(self) -> None:
        out = self._video_sound_out if self._video_split else self._video_audio
        muted = bool(out and out.isMuted())
        self._video_mute_btn.setText("🔇  MUTO" if muted else "🔊  AUDIO")

    def _toggle_video_mute(self) -> None:
        out = self._video_sound_out if self._video_split else self._video_audio
        if out:
            self._set_video_muted(not out.isMuted())

    def _on_video_error(self, *_a) -> None:
        err = ""
        try:
            err = self._video_player.errorString()

        except Exception:
            pass

        self.write_log(f"SYS: The video could not be played{(' — ' + err) if err else ''}.")
        self._on_video_close()

    def stop_video(self) -> None:
        self._video_close_sig.emit()

    def video_is_playing(self) -> bool:
        return bool(self._video_on)

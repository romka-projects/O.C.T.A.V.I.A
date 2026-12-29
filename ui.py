"""
Octavia UI - Facciata pubblica pulita.
Architettura modularizzata che espone OctaviaUI e i componenti da ui_components.
"""
from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from core.logger import get_logger, register_critical_callback, unregister_critical_callback

logger = get_logger("ui")

# Riesporta tutti i simboli per completa retrocompatibilità
from ui_components.theme import *
from ui_components.canvas import HudCanvas
from ui_components.widgets import (
    _SysMetrics, OctagonGauge, LogWidget,
    NotificationFeedWidget, ChatDialogWidget, DualChannelPanel,
    FileDropZone, _DropCanvas,
)
from ui_components.overlays import (
    _CameraPreview, SetupOverlay, HueWheel, CustomizeOverlay, PluginManagerOverlay,
    _HudOverlay, ConfirmBanner, AudioDeviceOverlay, MemoryOverlay, ClipboardPanel,
    PluginSettingsOverlay, RemoteKeyOverlay
)
from ui_components.compact_hud import CompactHudWidget, MODE_BAR, MODE_CORE
from ui_components.quantum_core import (
    OctaviaD8CoreWidget, OctaviaCoreWidget, Octavia3DCoreWidget, render_quantum_core
)
from ui_components.pomodoro_widget import PomodoroWidget
from ui_components.zone_chess import ZoneChessWidget, ZoneChessBoard
from ui_components.stratos_status_panel import StratosStatusPanel
from ui_components.contact_hud_widget import ContactHUDWidget
from ui_components.window import MainWindow

class _RootShim:
    def __init__(self, app: QApplication):
        self._app = app
    def mainloop(self):
        self._app.exec()
    def protocol(self, *_):
        pass


class OctaviaUI:
    def __init__(self, size=None):
        if QApplication.instance() is None:
            try:
                QApplication.setHighDpiScaleFactorRoundingPolicy(
                    Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
                )
            except Exception:
                pass
        self._app = QApplication.instance() or QApplication(sys.argv)
        self._app.setStyle("Fusion")
        self._win = MainWindow()
        self.root = _RootShim(self._app)
        register_critical_callback(self._on_critical_log)
        try:
            self._win.destroyed.connect(lambda *_: unregister_critical_callback(self._on_critical_log))
        except Exception:
            pass
        self._win.show()
        logger.info("Interfaccia OctaviaUI inizializzata.")

    def _on_critical_log(self, source: str, message: str) -> None:
        """Notifica l'HUD in modo thread-safe quando viene registrato un errore CRITICAL."""
        try:
            summary = (message or "").splitlines()[0][:240]
            self.write_log(f"ERRORE CRITICO [{source}]: {summary}")
        except Exception:
            pass

    @property
    def request_say(self):
        return self._win.request_say

    @request_say.setter
    def request_say(self, cb):
        self._win.request_say = cb

    def toggle_mini_mode(self) -> None:
        """Alterna tra la dashboard completa e l'HUD fluttuante compatto."""
        self._win.toggle_mini_mode()

    def switch_to_mini(self) -> None:
        """Passa all'HUD fluttuante compatto."""
        self._win.switch_to_mini()

    def restore_from_mini(self) -> None:
        """Ripristina la dashboard completa dall'HUD compatto."""
        self._win.restore_from_mini()

    def show_chess(self, voice_announce: bool = True) -> None:
        """Attiva la modalita S.T.R.A.T.O.S. (scacchiera HUD)."""
        self._win.show_chess(voice_announce=voice_announce)

    def hide_chess(self) -> None:
        """Chiude la modalita S.T.R.A.T.O.S."""
        self._win.hide_chess()

    def show_contact_hud_panel(self, name: str = "Romano (Romka)", role: str = None, location: str = None, details: dict = None, avatar_path: str = None):
        """Carica i dati e mostra la scheda olografica del contatto."""
        return self._win.show_contact_hud_panel(name=name, role=role, location=location, details=details, avatar_path=avatar_path)

    def show_contact_hud(self, name: str = None, role: str = None, location: str = None, details: dict = None, comments: str = None, avatar_path: str = None):
        """Crea e mostra la finestra olografica HUD sul desktop gestendo le eccezioni."""
        return self._win.show_contact_hud(name=name, role=role, location=location, details=details, comments=comments, avatar_path=avatar_path)

    def show_all_contacts_hud(self):
        """Apre la schermata con tutte le schede personali e contatti."""
        return self._win.show_all_contacts_hud()

    def show_all_contact_huds(self):
        """Dispone tutte le schede contatto a griglia sullo schermo."""
        return self._win.show_all_contact_huds()

    def show_cenerentola_widget(self):
        """Apre il pannello HUD del Protocollo Cenerentola."""
        return self._win.show_cenerentola_widget()

    def hide_cenerentola_widget(self):
        """Chiude il pannello HUD del Protocollo Cenerentola."""
        return self._win.hide_cenerentola_widget()

    def process_vault_command(self, text: str) -> bool:
        """Intercetta e gestisce in sicurezza i comandi vocali del Vault."""
        return self._win.process_vault_command(text)

    def handle_command(self, text: str) -> bool:
        """Elabora comandi utente a livello UI (inclusa apertura schede a griglia)."""
        return self._win.handle_command(text)

    def handle_user_command(self, text: str) -> bool:
        """Intercetta comandi utente a livello UI."""
        return self._win.handle_user_command(text)

    def handle_voice_command(self, text: str) -> bool:
        """Intercetta comandi vocali a livello UI."""
        return self._win.handle_voice_command(text)

    def create_contact_vault_sheet(self, name: str) -> str:
        """Crea una nuova scheda contatto nel Vault."""
        return self._win.create_contact_vault_sheet(name)

    def search_existing_memory_for_person(self, name: str) -> dict:
        """Cerca informazioni pregresse sulla persona nella memoria."""
        return self._win.search_existing_memory_for_person(name)

    def show_music_hud(self, track: dict = None) -> None:
        """Thread-safe: visualizza il widget musicale centrale nell'HUD tramite Signal."""
        if hasattr(self._win, "_music_track_sig") and track:
            self._win._music_track_sig.emit(track)
        elif hasattr(self._win, "show_music_hud"):
            self._win.show_music_hud(track)

    def hide_music_hud(self) -> None:
        """Thread-safe: nasconde il widget musicale ripristinando il Core avatar."""
        if hasattr(self._win, "hide_music_hud"):
            self._win.hide_music_hud()

    def run(self) -> None:
        """Avvia il ciclo degli eventi dell'applicazione Qt."""
        self._app.exec()

    def exec(self) -> None:
        """Avvia il ciclo degli eventi dell'applicazione Qt."""
        self._app.exec()

    @property
    def muted(self) -> bool:
        return self._win._muted

    @muted.setter
    def muted(self, v: bool):
        if v != self._win._muted:
            self._win._toggle_mute()

    def _set_muted(self, muted: bool, note: str = "") -> None:
        self._win._set_muted(muted, note)

    @property
    def current_file(self) -> str | None:
        return self._win._drop_zone.current_file()

    @property
    def on_text_command(self):
        return self._win.on_text_command

    @on_text_command.setter
    def on_text_command(self, cb):
        self._win.on_text_command = cb

    @property
    def on_remote_clicked(self):
        return self._win.on_remote_clicked

    @on_remote_clicked.setter
    def on_remote_clicked(self, cb):
        self._win.on_remote_clicked = cb

    @property
    def on_interrupt(self):
        return self._win.on_interrupt

    @on_interrupt.setter
    def on_interrupt(self, cb):
        self._win.on_interrupt = cb

    @property
    def on_audio_device_change(self):
        return self._win.on_audio_device_change

    @on_audio_device_change.setter
    def on_audio_device_change(self, cb):
        self._win.on_audio_device_change = cb

    @property
    def on_mute_change(self):
        return self._win.on_mute_change

    @on_mute_change.setter
    def on_mute_change(self, cb):
        self._win.on_mute_change = cb

    def show_confirm(self, title: str, detail: str) -> None:
        """Thread-safe: solleva la schermata di conferma per azioni irreversibili. Chiamato dai
        gestori delle azioni in esecuzione nei thread executor, quindi passa attraverso un segnale."""
        self._win._confirm_sig.emit(str(title)[:120], str(detail)[:300])

    def hide_confirm(self) -> None:
        """Thread-safe: chiude la schermata di conferma."""
        self._win._confirm_hide_sig.emit()

    @property
    def get_plugins(self):
        return self._win.get_plugins

    @get_plugins.setter
    def get_plugins(self, cb):
        self._win.get_plugins = cb

    @property
    def get_plugin_settings(self):
        return self._win.get_plugin_settings

    @get_plugin_settings.setter
    def get_plugin_settings(self, cb):
        self._win.get_plugin_settings = cb

    @property
    def on_wake_toggle(self):
        return self._win.on_wake_toggle

    @on_wake_toggle.setter
    def on_wake_toggle(self, cb):
        self._win.on_wake_toggle = cb

    @property
    def on_wake_manual(self):
        return self._win.on_wake_manual

    @on_wake_manual.setter
    def on_wake_manual(self, cb):
        self._win.on_wake_manual = cb

    @property
    def wake_get_state(self):
        return self._win.wake_get_state

    @wake_get_state.setter
    def wake_get_state(self, cb):
        self._win.wake_get_state = cb

    @property
    def on_wake_install(self):
        return getattr(self._win, "on_wake_install", None)

    @on_wake_install.setter
    def on_wake_install(self, cb):
        self._win.on_wake_install = cb

    @property
    def wake_is_ready(self):
        return getattr(self._win, "wake_is_ready", None)

    @wake_is_ready.setter
    def wake_is_ready(self, cb):
        self._win.wake_is_ready = cb

    def show_remote_key(self, url: str = "", key: str = ""):
        self._win._open_remote()

    def set_audio_level(self, level: float) -> None:
        """Thread-safe: invia un livello audio in tempo reale tra 0.0 e 1.0 alla forma d'onda dell'HUD.
        Chiamato dai thread audio; il salvataggio di un semplice float è atomico sotto il
        GIL, quindi non sono necessari segnali o lock per questo valore estetico."""
        try:
            self._win.hud.set_audio_level(level)
            if hasattr(self._win, "_compact_hud") and self._win._compact_hud:
                self._win._compact_hud.set_audio_level(level)
            if hasattr(self._win, "stratos_hud_widget") and self._win.stratos_hud_widget:
                if hasattr(self._win.stratos_hud_widget, "corner_core") and self._win.stratos_hud_widget.corner_core:
                    self._win.stratos_hud_widget.corner_core.set_audio_level(level)
        except Exception:
            pass


    @property
    def ptt_hold(self):
        return self._win.ptt_hold

    @ptt_hold.setter
    def ptt_hold(self, cb):
        self._win.ptt_hold = cb

    @property
    def on_push_to_talk(self):
        return self._win.on_push_to_talk

    @on_push_to_talk.setter
    def on_push_to_talk(self, cb):
        self._win.on_push_to_talk = cb

    @property
    def on_diagnose_error(self):
        return getattr(self._win, "on_diagnose_error", None)

    @on_diagnose_error.setter
    def on_diagnose_error(self, cb):
        self._win.on_diagnose_error = cb

    @property
    def on_reload_modules(self):
        return getattr(self._win, "on_reload_modules", None)

    @on_reload_modules.setter
    def on_reload_modules(self, cb):
        self._win.on_reload_modules = cb

    def push_visemes(self, frames, hop: float, at: float) -> None:
        """Thread-safe: pianifica una sequenza temporizzata di frame per la bocca (level, openness, width)
        per il parlato di Octavia. `at` è il tempo reale (wall-clock time) in cui il batch inizia
        a suonare, non il momento della chiamata. Vedi HudCanvas.push_visemes()."""
        try:
            self._win.hud.push_visemes(frames, hop, at)
        except Exception:
            pass

    def stop_visemes(self) -> None:
        """Thread-safe: ferma istantaneamente l'animazione dei visemi (Barge-In)."""
        try:
            if hasattr(self._win, "stop_visemes"):
                self._win.stop_visemes()
            elif hasattr(self._win, "hud") and hasattr(self._win.hud, "stop_visemes"):
                self._win.hud.stop_visemes()
        except Exception:
            pass

    def set_followup_window(self, active: bool, remaining_s: float = 0.0) -> None:
        """Thread-safe: mostra visivamente sull'HUD la finestra di conversazione continua."""
        try:
            if hasattr(self._win, "set_followup_window"):
                self._win.set_followup_window(bool(active), float(remaining_s))
        except Exception:
            pass

    def notify_phone_connected(self) -> None:
        self._win.notify_phone_connected()

    def set_state(self, state: str):
        self._win._state_sig.emit(state)

    def write_log(self, text: str, channel: str | None = None, category: str | None = None):
        if channel == "notification" and hasattr(self._win, "_notif_sig"):
            self._win._notif_sig.emit(str(text), str(category or "SYSTEM"))
            return
        self._win._log_sig.emit(str(text))

    def push_notification(self, text: str, category: str = "SYSTEM") -> None:
        """Thread-safe: invia una notifica dedicata al pannello Notifiche dell'HUD desktop."""
        if hasattr(self._win, "_notif_sig"):
            self._win._notif_sig.emit(str(text), str(category or "SYSTEM"))
        else:
            self._win._log_sig.emit(f"SYS: {text}")

    def toggle_chat_visibility(self, visible: bool | None = None, animate: bool = True) -> bool:
        """Thread-safe: nasconde o mostra la cronologia chat nell'HUD desktop salvando la preferenza."""
        if hasattr(self._win, "toggle_chat_visibility"):
            return self._win.toggle_chat_visibility(visible=visible, animate=animate)
        return True

    def wait_for_api_key(self):
        while not self._win._ready:
            time.sleep(0.1)

    def show_content(self, title: str, text: str):
        """Thread-safe: visualizza il contenuto nel pannello sotto l'HUD."""
        self._win._content_sig.emit(title[:48], text[:4000])

    def show_quiz(self, topic: str, questions, grade=None) -> None:
        """Thread-safe: posiziona un quiz interattivo sul pannello.

        `grade(question, given)` valuta ciascuna risposta — il plugin lo fornisce in modo che
        le regole di valutazione risiedano con le domande anziché essere duplicate
        qui. Restituire None indica che "Octavia dovrebbe valutare questa risposta", che
        è il modo in cui vengono gestite le risposte aperte e i testi parzialmente corretti.

        Ritorna immediatamente: l'utente risponde al proprio ritmo e il risultato finale
        viene restituito tramite on_text_command.
        """
        self._win._quiz_sig.emit(str(topic or ""), list(questions or []), grade)

    def hide_quiz(self) -> None:
        """Thread-safe: cancella qualsiasi quiz attualmente mostrato sul pannello."""
        self._win._quiz_hide_sig.emit()

    def show_review(self, title: str, summary: str, findings, unclear=None) -> None:
        """Thread-safe: inserisce una revisione del documento nel pannello sotto l'HUD.

        `findings` è una lista di {heading, detail, severity, quote, suggestion};
        severity è uno tra 'serious' / 'caution' / 'note' e determina il colore e
        l'ordine qui, quindi il chiamante non fornisce alcuno stile proprio.
        """
        self._win._review_sig.emit(str(title or ""), str(summary or ""),
                                   list(findings or []), list(unclear or []))

    def prompt_reconfig(self):
        """Thread-safe: mostra l'overlay di configurazione della chiave API (ad es. dopo un errore di autorizzazione)."""
        self._win._ready = False
        self._win._reconfig_sig.emit()

    def show_camera_frame(self, img_bytes: bytes):
        """Thread-safe: mostra un frame della webcam nel piccolo overlay (catture dello schermo)."""
        self._win._camera_sig.emit(img_bytes)

    def show_video(self, source: str, title: str = "", muted: bool = True,
                   audio_source: str = "") -> None:
        """Thread-safe: riproduce un video al posto dell'avatar abituale.

        `source` è un percorso locale o un URL multimediale diretto. `audio_source` serve
        nel caso in cui il suono arrivi come flusso separato — YouTube non offre
        più un formato combinato — e quando specificato i due vengono riprodotti
        insieme mantenendosi sincronizzati.

        Disattivato (muto) per impostazione predefinita, ed è una scelta ponderata anziché un semplice default:
        una colonna sonora che si sovrappone a Octavia rovinerebbe l'assistente.
        L'utente attiva l'audio dal pulsante nell'intestazione o chiedendolo a voce,
        e lo chiude negli stessi due modi.
        """
        self._win._current_video_source = str(source or "")
        self._win._current_video_title = str(title or "")
        self._win._video_open_sig.emit(str(source or ""), str(title or ""),
                                       bool(muted), str(audio_source or ""))

    def stop_video(self) -> None:
        """Thread-safe: chiude il video e restituisce l'HUD all'avatar."""
        self._win._video_close_sig.emit()

    def set_video_muted(self, muted: bool) -> None:
        """Thread-safe: attiva o disattiva l'audio di ciò che è in riproduzione."""
        self._win._video_mute_sig.emit(bool(muted))

    def video_is_playing(self) -> bool:
        return bool(self._win.video_is_playing())

    def pause_video(self) -> None:
        """Thread-safe: mette in pausa la riproduzione del video."""
        if hasattr(self._win, "pause_video"):
            self._win.pause_video()

    def resume_video(self) -> None:
        """Thread-safe: riprende la riproduzione del video."""
        if hasattr(self._win, "resume_video"):
            self._win.resume_video()

    def set_video_volume(self, volume: int) -> None:
        """Thread-safe: imposta il volume del video da 0 a 100."""
        if hasattr(self._win, "set_video_volume"):
            self._win.set_video_volume(volume)

    def get_video_quality(self) -> str:
        """Restituisce la qualità video attualmente impostata."""
        if hasattr(self._win, "get_video_quality"):
            return self._win.get_video_quality()
        return "Auto"

    def start_camera_stream(self) -> None:
        """Thread-safe: avvia il flusso live della fotocamera nell'intera area dell'HUD."""
        self._win.start_camera_stream()

    def stop_camera_stream(self) -> None:
        """Thread-safe: arresta il flusso live della fotocamera."""
        self._win.stop_camera_stream()

    def show_pomodoro(self, mode: str = "light") -> None:
        """Mostra e avvia il timer Pomodoro ottagonale nell'interfaccia."""
        if hasattr(self._win, "show_pomodoro"):
            self._win.show_pomodoro(mode)

    def hide_pomodoro(self) -> None:
        """Arresta e nasconde il timer Pomodoro ottagonale."""
        if hasattr(self._win, "hide_pomodoro"):
            self._win.hide_pomodoro()

    def open_chess(self) -> None:
        """Apre la modalità scacchi Z.O.N.E. posizionando la scacchiera al centro e il core di lato."""
        if hasattr(self._win, "show_chess"):
            self._win.show_chess()

    def close_chess(self) -> None:
        """Chiude la modalità scacchi e ripristina il nucleo centrale."""
        if hasattr(self._win, "hide_chess"):
            self._win.hide_chess()

    def toggle_chess(self) -> None:
        """Alterna tra la modalità scacchi e il nucleo centrale."""
        if hasattr(self._win, "toggle_chess"):
            self._win.toggle_chess()

    # Alias ufficiali per il protocollo S.T.R.A.T.O.S.
    open_stratos = open_chess
    close_stratos = close_chess
    toggle_stratos = toggle_chess

    @property
    def assistant_name(self) -> str:
        return self._win._assistant_name

    def start_speaking(self):
        self.set_state("SPEAKING")

    def stop_speaking(self):
        if not self.muted:
            self.set_state("LISTENING")


__all__ = ["OctaviaUI", "MainWindow", "HudCanvas", "CompactHudWidget", "MODE_BAR", "MODE_CORE", "ZoneChessWidget", "ZoneChessBoard"]

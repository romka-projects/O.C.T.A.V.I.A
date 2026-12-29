"""
ui_components/main_window/window.py — Classe principale MainWindow, setup layout e ciclo di vita.
"""
from __future__ import annotations
from ui_components.main_window._shared import *  # noqa: F401, F403
from ui_components.main_window.camera_controller import CameraControllerMixin
from ui_components.main_window.events import WindowEventsMixin
from ui_components.main_window.hud_sync import HudSyncMixin
from ui_components.main_window.overlay_manager import OverlayManagerMixin
from ui_components.main_window.vault_controller import VaultCommandControllerMixin
from ui_components.main_window.video_controller import VideoControllerMixin

def _apply_advanced_glassmorphism(widget):
    """Applica ombre glassmorphism e profondità ottica (drop shadows) ai cassetti fluttuanti."""
    if widget is None:
        return
    try:
        from memory.config_manager import get_visual_setting
        enabled = get_visual_setting("fx_glass_shadows")
    except Exception:
        cfg = _read_full_config().get("visual_fx", {})
        enabled = cfg.get("fx_glass_shadows", True)

    if enabled:
        shadow = QGraphicsDropShadowEffect(widget)
        shadow.setBlurRadius(20)
        shadow.setColor(QColor(0, 212, 255, 80))
        shadow.setOffset(0, 4)
        widget.setGraphicsEffect(shadow)
    else:
        widget.setGraphicsEffect(None)

class MainWindow(
    WindowEventsMixin,
    HudSyncMixin,
    CameraControllerMixin,
    VideoControllerMixin,
    OverlayManagerMixin,
    VaultCommandControllerMixin,
    QMainWindow,
):
    _log_sig        = pyqtSignal(str)
    _notif_sig      = pyqtSignal(str, str)   # (testo, categoria) — feed notifiche separato dal dialogo
    _toggle_chat_sig = pyqtSignal(object)    # bool | None — nasconde/mostra la chat di dialogo thread-safe
    _state_sig      = pyqtSignal(str)
    _content_sig    = pyqtSignal(str, str)   # (titolo, testo) — visualizzazione contenuti thread-safe
    _reconfig_sig   = pyqtSignal()           # attiva l'overlay di configurazione da qualsiasi thread
    _camera_sig     = pyqtSignal(bytes)      # mostra l'anteprima del fotogramma fotocamera (piccolo overlay)
    _cam_stream_sig = pyqtSignal(bool)       # True=avvia flusso in tempo reale, False=interrompi
    _cam_frame_sig  = pyqtSignal(bytes)      # fotogramma fotocamera in tempo reale → area HUD
    _video_open_sig  = pyqtSignal(str, str, bool, str)  # video, titolo, muto, audio
    _wake_btns_sig   = pyqtSignal()          # stato del wake word risolto fuori dal thread
    _video_close_sig = pyqtSignal()
    _video_mute_sig  = pyqtSignal(bool)
    _clipboard_sig  = pyqtSignal(str)        # testo negli appunti modificato (thread-safe)
    _confirm_sig    = pyqtSignal(str, str)   # (titolo, dettaglio) — controllo di sicurezza per azioni irreversibili
    _confirm_hide_sig = pyqtSignal()
    _wake_dl_sig    = pyqtSignal(bool, str)  # installazione wake-word completata (ok, messaggio)
    _quiz_sig       = pyqtSignal(str, object, object)  # (argomento, domande, valutatore)
    _quiz_hide_sig  = pyqtSignal()
    _pomodoro_state_sig = pyqtSignal(str, str, int)    # stato, modalità, tempo_rimanente
    _pomodoro_tick_sig  = pyqtSignal(int, int)          # tempo_rimanente, durata_totale
    _review_sig     = pyqtSignal(str, str, object, object)  # payload revisione del documento
    _phone_conn_sig = pyqtSignal()
    _show_contact_hud_sig = pyqtSignal(str, str, object, object, str, str)  # name, role, location (str or list), details, comments, avatar_path
    _show_all_contact_huds_sig = pyqtSignal()
    _music_track_sig = pyqtSignal(dict)
    _music_state_sig = pyqtSignal(str, object)
    _music_pos_sig = pyqtSignal(float, float)
    _music_amp_sig = pyqtSignal(float)
    _music_show_hud_sig = pyqtSignal(object)
    _music_hide_hud_sig = pyqtSignal()
    _stratos_show_sig = pyqtSignal(bool)
    _stratos_hide_sig = pyqtSignal()
    _stratos_toggle_sig = pyqtSignal()
    _stratos_analyze_sig = pyqtSignal()
    _stratos_puzzle_sig = pyqtSignal()
    _followup_sig = pyqtSignal(bool, float)
    _stop_visemes_sig = pyqtSignal()
    _error_indicator_sig = pyqtSignal(str, str, str)
    _REVIEW_MARKS = {"serious": ("RED", "▲"), "caution": ("ACC2", "●"), "note": ("PRI_DIM", "·")}

    def __init__(self):
        super().__init__()
        # Carica la personalizzazione dalla configurazione
        _cfg = _read_full_config()
        self._assistant_name: str = (_cfg.get("assistant_name") or "Octavia").strip()
        _display = self._assistant_name.upper()
        # Applica il colore UI salvato PRIMA della costruzione di pannelli e fogli di stile
        _ui_color = (_cfg.get("ui_color") or "").strip()
        self._user_ui_color: str = (_ui_color or DEFAULT_UI_COLOR).strip().lower()
        self._active_theme_color: str = self._user_ui_color
        if _ui_color and _ui_color.lower() != DEFAULT_UI_COLOR:
            apply_ui_accent(_ui_color)
        apply_app_theme()

        self.setWindowTitle(f"{_display} — {APP_VERSION}")
        self.setMinimumSize(_MIN_W, _MIN_H)
        self.resize(_DEFAULT_W, _DEFAULT_H)
        self._preferred_size = QSize(_DEFAULT_W, _DEFAULT_H)
        self._screen_hooked = False
        self._in_screen_transition = False
        self._last_screen_name = ""
        self._last_dpr = 0.0
        screen = QApplication.primaryScreen().availableGeometry()
        self.move(
            screen.x() + max(0, (screen.width()  - _DEFAULT_W) // 2),
            screen.y() + max(0, (screen.height() - _DEFAULT_H) // 2),
        )
        self.on_text_command   = None
        self.on_remote_clicked = None   # callable: () -> (url, key) | None
        self.on_interrupt      = None   # callable: () -> None — interrompe Octavia mentre parla
        self.on_audio_device_change = None  # callable: () -> None — riapre i flussi audio
        self.on_mute_change    = None   # callable: (muted: bool) -> None — notifica al motore audio la modifica dello stato muto
        self._mute_btn         = None   # viene usato il pulsante muto nell'intestazione; rimosso il pulsante in basso a destra
        self._confirm_overlay  = None   # ConfirmBanner attivo, se presente a schermo
        self.get_plugins       = None   # callable: () -> list[dict], impostato da OctaviaEngine
        self.get_plugin_settings = None # callable: () -> list[dict] schemi di impostazione, impostato da OctaviaEngine
        self.on_wake_toggle    = None   # callable: (enable: bool) -> str, impostato da OctaviaEngine
        self.on_wake_manual    = None   # callable: () -> None — sospensione/risveglio manuale
        self.on_wake_install   = None   # callable: () -> None — scarica/installa il modello di attivazione vocale
        self.wake_is_ready     = None   # callable: () -> bool — verifica la disponibilità del wake word
        self.on_push_to_talk   = None   # callable: (enable: bool) -> str ambito
        self.ptt_hold          = None   # callable: (held: bool) -> None — combinazione di tasti nella finestra
        self.wake_get_state    = None   # callable: () -> dict {enabled, awake, ready}
        self._request_say      = None   # callable: (text: str) -> None
        self._muted            = False
        self._sending_lock     = False
        self._current_file: str | None = None
        self._remote_overlay: RemoteKeyOverlay | None = None
        self._customize_overlay: CustomizeOverlay | None = None
        from memory.config_manager import (
            get_bg_style, BG_STYLE_TRANSLUCENT, BG_STYLE_OPAQUE, BG_STYLE_TRANSPARENT

        )
        self._bg_style = get_bg_style()
        self._drag_pos = None
        # Obbligatorio su Windows per abilitare il canale alfa per-pixel senza sfondo bianco
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet("QMainWindow { background: transparent; }")
        central = HudBackgroundWidget(bg_style=self._bg_style)
        self._bg_root = central
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_header())
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self._left_panel = self._build_left_panel()
        body.addWidget(self._left_panel, stretch=0)
        # Colonna centrale: HUD + pannello contenuti ridimensionabile tramite QSplitter
        self.hud = HudCanvas(_display)
        self.core_visualizer = self.hud
        self.is_study_mode = False
        self.hud.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._content_panel = self._build_content_panel()
        self._quiz_panel = self._build_quiz_panel()
        # Inizializzazione del widget Pomodoro Ottagonale
        self.pomodoro_widget = OctagonPomodoroWidget(self)
        self.pomodoro_engine = PomodoroEngine(
            on_state_change=lambda st, md, tl: self._pomodoro_state_sig.emit(st, md, tl),
            on_tick=lambda t, tot: self._pomodoro_tick_sig.emit(t, tot)
        )
        self.pomodoro_widget.request_start.connect(self.show_pomodoro)
        self.pomodoro_widget.request_stop.connect(self.hide_pomodoro)
        self.pomodoro_widget.phase_started.connect(self._on_pomodoro_phase_started)
        self.pomodoro_widget.phase_completed.connect(self._on_pomodoro_phase_completed)
        self.pomodoro_widget.tick.connect(self._on_pomodoro_octagon_tick)
        self._pomodoro_state_sig.connect(self._on_pomodoro_state_changed)
        self._pomodoro_tick_sig.connect(self._on_pomodoro_tick)
        if hasattr(self, "pomodoro_sidebar"):
            self.pomodoro_sidebar.request_start.connect(self.show_pomodoro)
            self.pomodoro_sidebar.request_stop.connect(self.hide_pomodoro)
            if hasattr(self.pomodoro_sidebar, "request_pause"):
                def _toggle_both_pomodoro():
                    if hasattr(self, "pomodoro_widget") and hasattr(self.pomodoro_widget, "toggle_pause"):
                        self.pomodoro_widget.toggle_pause()
                    if hasattr(self, "pomodoro_engine") and self.pomodoro_engine:
                        if getattr(self.pomodoro_engine, "is_paused", False):
                            self.pomodoro_engine.resume()
                        else:
                            self.pomodoro_engine.pause()
                self.pomodoro_sidebar.request_pause.connect(_toggle_both_pomodoro)

        # Contenitore fotocamera in tempo reale — sostituisce l'HUD quando il flusso fotocamera è attivo
        _cam_cont = QWidget()
        _cam_cont.setStyleSheet("background: #000308;")
        _cam_v = QVBoxLayout(_cam_cont)
        _cam_v.setContentsMargins(0, 0, 0, 0)
        _cam_v.setSpacing(0)
        _cam_hdr = QHBoxLayout()
        _cam_hdr.setContentsMargins(8, 5, 8, 5)
        _cam_title = QLabel("◈  FLUSSO FOTOCAMERA")
        _cam_title.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        _cam_title.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        _cam_hdr.addWidget(_cam_title)
        _cam_hdr.addStretch()
        _cam_x = QPushButton("✕  CHIUDI")
        _cam_x.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        _cam_x.setCursor(Qt.CursorShape.PointingHandCursor)
        _cam_x.setStyleSheet(f"""

            QPushButton {{

                color: {C.TEXT_DIM}; background: transparent;

                border: none; padding: 2px 6px;

            }}

            QPushButton:hover {{ color: {C.PRI}; }}

        """)
        _cam_x.clicked.connect(self.stop_camera_stream)
        _cam_hdr.addWidget(_cam_x)
        _cam_v.addLayout(_cam_hdr)
        self._cam_live_lbl = QLabel()
        self._cam_live_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._cam_live_lbl.setStyleSheet("background: transparent;")
        self._cam_live_lbl.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding

        )
        _cam_v.addWidget(self._cam_live_lbl, stretch=1)

        # ── Superficie video ─────────────────────────────────────────────
        # Costruita esattamente come la pagina della fotocamera sopra e impilata accanto ad essa,
        # poiché segue la stessa logica: un elemento occupa il centro dell'HUD
        # temporaneamente per poi restituirlo. Condividere lo stack anziché
        # inventare un secondo meccanismo garantisce che avatar, fotocamera e video
        # non possano mai trovarsi contemporaneamente a schermo.
        self._video_split = False        # l'audio proviene da un flusso separato?
        self._video_auto_muted = False   # il microfono è stato chiuso da Octavia o dall'utente?
        # Un semplice flag anziché leggere il widget. video_is_playing() viene
        # chiamato dai thread dei plugin, e leggere lo stato di un widget da lì
        # non è affidabile; un attributo invece lo è.
        self._video_on = False
        self._current_video_source = ""
        self._pending_video_resume_pos = 0
        self._video_cont = QWidget()
        self._video_cont.setStyleSheet(f"background: {C.BG};")
        _vid_v = QVBoxLayout(self._video_cont)
        _vid_v.setContentsMargins(8, 6, 8, 8)
        _vid_v.setSpacing(4)
        _vid_hdr = QHBoxLayout()
        self._video_title = QLabel("▶  VIDEO")
        self._video_title.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        self._video_title.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        _vid_hdr.addWidget(self._video_title)
        _vid_hdr.addStretch()

        def _vid_btn(text: str) -> QPushButton:
            b = QPushButton(text)
            b.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            # Stile coerente con l'estetica cyber di Octavia
            b.setStyleSheet(f"""
                QPushButton {{
                    color: {C.PRI}; 
                    background: {C.PANEL2};
                    border: 1px solid {C.BORDER}; 
                    border-radius: 3px; 
                    padding: 3px 8px;
                }}
                QPushButton:hover {{ 
                    background: {C.PRI_GHO}; 
                    border-color: {C.PRI}; 
                }}
            """)
            return b

        # Pulsante Pausa / Riprendi
        self._video_play_btn = _vid_btn("⏸  PAUSA")
        self._video_play_btn.clicked.connect(self._toggle_video_play_pause)
        _vid_hdr.addWidget(self._video_play_btn)
        # Pulsante Audio Muto / Attivo
        self._video_mute_btn = _vid_btn("🔇  MUTO")
        self._video_mute_btn.clicked.connect(self._toggle_video_mute)
        _vid_hdr.addWidget(self._video_mute_btn)
        # Slider del volume (da 0 a 100)
        self._video_volume_slider = QSlider(Qt.Orientation.Horizontal)
        self._video_volume_slider.setRange(0, 100)
        self._video_volume_slider.setValue(50)  # Volume iniziale al 50%
        self._video_volume_slider.setFixedWidth(80)
        self._video_volume_slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self._video_volume_slider.setStyleSheet(f"""
            QSlider::groove:horizontal {{
                border: 1px solid {C.BORDER};
                height: 4px;
                background: {C.PANEL2};
                border-radius: 2px;
            }}
            QSlider::sub-page:horizontal {{
                background: {C.PRI};
                border-radius: 2px;
            }}
            QSlider::handle:horizontal {{
                background: {C.TEXT_ON_DARK};
                border: 1px solid {C.PRI};
                width: 10px;
                margin: -4px 0;
                border-radius: 5px;
            }}
        """)
        self._video_volume_slider.valueChanged.connect(self._on_video_volume_changed)
        _vid_hdr.addWidget(self._video_volume_slider)
        # Selettore Qualità Video (aggiunto in _vid_hdr)
        self._video_quality_combo = QComboBox()
        self._video_quality_combo.addItems(["Auto", "1080p", "720p", "480p", "360p"])
        self._video_quality_combo.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        self._video_quality_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self._video_quality_combo.setStyleSheet(f"""
            QComboBox {{
                background: {C.PANEL2};
                color: {C.PRI};
                border: 1px solid {C.BORDER};
                border-radius: 3px;
                padding: 2px 6px;
            }}
            QComboBox QAbstractItemView {{
                background: {C.PANEL2};
                color: {C.TEXT};
                selection-background-color: {C.PRI_GHO};
            }}
        """)
        self._video_quality_combo.currentTextChanged.connect(self._on_quality_changed)
        _vid_hdr.addWidget(self._video_quality_combo)
        # Pulsante Chiusura / Stop
        _vid_x = _vid_btn("✕  CHIUDI")
        _vid_x.clicked.connect(self.stop_video)
        _vid_hdr.addWidget(_vid_x)
        _vid_v.addLayout(_vid_hdr)
        # 1. Slider di posizionamento temporale (Timeline del video)
        self._video_timeline_slider = QSlider(Qt.Orientation.Horizontal)
        self._video_timeline_slider.setRange(0, 1000)  # Mappato da 0 a 1000 per una precisione fluida
        self._video_timeline_slider.setValue(0)
        self._video_timeline_slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self._video_timeline_slider.setStyleSheet(f"""
            QSlider::groove:horizontal {{
                border: 1px solid {C.BORDER};
                height: 3px;
                background: {C.PANEL2};
                border-radius: 1px;
            }}
            QSlider::sub-page:horizontal {{
                background: {C.PRI};
                border-radius: 1px;
            }}
            QSlider::handle:horizontal {{
                background: {C.TEXT_ON_DARK};
                border: 1px solid {C.PRI};
                width: 8px;
                margin: -4px 0;
                border-radius: 4px;
            }}
        """)
        # Quando l'utente trascina lo slider, aggiorna la posizione nel video
        self._video_timeline_slider.sliderMoved.connect(self._on_video_slider_moved)
        # Aggiungiamo lo slider della timeline
        _vid_v.addWidget(self._video_timeline_slider)
        if HAVE_VIDEO:
            # UN GRAPHICS ITEM, NON UN QVideoWidget.
            #
            # QVideoWidget ottiene una propria finestra nativa, e una finestra nativa
            # viene disegnata dal compositor sopra ogni normale widget che
            # condivide lo schermo con essa — in questo modo il cassetto delle impostazioni si apriva
            # *sotto* il video e raise_() non poteva risolvere, poiché i
            # due elementi non appartengono allo stesso ordine di rendering. Un video item disegnato
            # all'interno di una QGraphicsView passa attraverso il painter di Qt come qualsiasi altro
            # widget, e qualsiasi elemento sovrapposto vi rimane sopra.
            self._video_scene = QGraphicsScene(self)
            self._video_item = QGraphicsVideoItem()
            self._video_scene.addItem(self._video_item)
            self._video_widget = QGraphicsView(self._video_scene)
            self._video_widget.setStyleSheet("background: #000; border: none;")
            self._video_widget.setFrameShape(QGraphicsView.Shape.NoFrame)
            self._video_widget.setHorizontalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

            self._video_widget.setVerticalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

            self._video_widget.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding

            )
            _vid_v.addWidget(self._video_widget, stretch=1)
            self._video_audio = QAudioOutput()
            self._video_audio.setMuted(True)
            self._video_player = QMediaPlayer()
            self._video_player.setVideoOutput(self._video_item)
            # Mantiene l'immagine adattata alla vista durante il ridimensionamento della finestra.
            self._video_item.nativeSizeChanged.connect(self._fit_video)
            self._video_player.setAudioOutput(self._video_audio)
            self._video_player.errorOccurred.connect(self._on_video_error)
            self._video_player.mediaStatusChanged.connect(self._on_video_media_status)
            self._video_player.playbackStateChanged.connect(self._on_video_playback_state)
            self._video_player.positionChanged.connect(self._on_video_position_changed)
            self._video_player.durationChanged.connect(self._on_video_duration_changed)
            # Un SECONDO player, per l'audio che arriva separatamente.
            #
            # YouTube non fornisce più un singolo flusso contenente sia video che
            # audio — né per i nuovi caricamenti né per quelli vecchi; verificato su
            # tre video incluso il più vecchio del sito, e ciascuno di
            # essi offriva zero formati combinati. Video e audio sono due
            # URL, quindi due player avviati insieme e riallineati
            # dal timer sottostante.
            #
            # Un file locale o un URL video diretto usa ancora il primo player
            # da solo: un unico flusso, un solo player, niente da sincronizzare.
            self._video_sound = QMediaPlayer()
            self._video_sound_out = QAudioOutput()
            self._video_sound_out.setMuted(True)
            self._video_sound.setAudioOutput(self._video_sound_out)
            self._video_sync = QTimer(self)
            self._video_sync.setInterval(1000)
            self._video_sync.timeout.connect(self._sync_video_sound)

        else:
            self._video_scene = None
            self._video_item = None
            self._video_widget = None
            self._video_player = None
            self._video_audio = None
            self._video_sound = None
            self._video_sound_out = None
            self._video_sync = None
            _miss = QLabel("Video playback is not available in this Qt install.")
            _miss.setAlignment(Qt.AlignmentFlag.AlignCenter)
            _miss.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
            _vid_v.addWidget(_miss, stretch=1)

        # Stack: 0 = HUD animato, 1 = fotocamera in tempo reale, 2 = video, 3 = Pomodoro Ottagonale
        self._hud_cam_stack = QStackedWidget()
        self._hud_cam_stack.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._hud_cam_stack.setStyleSheet("background: transparent;")
        self._hud_cam_stack.addWidget(self.hud)
        self._hud_cam_stack.addWidget(_cam_cont)
        self._hud_cam_stack.addWidget(self._video_cont)
        # Aggiungilo allo stack dell'HUD (Indice 3: Sostituisce il nucleo al centro)
        self._hud_cam_stack.addWidget(self.pomodoro_widget)
        # Indice 4: Octavia Timer Widget (Stile HUD / JARVIS)
        self.core_widget = OctaviaTimerWidget(self)
        self.core_widget.timer_expired.connect(self._on_timer_widget_expired)
        if hasattr(self.core_widget, "request_close"):
            self.core_widget.request_close.connect(self.hide_timer_widget)
        self._hud_cam_stack.addWidget(self.core_widget)
        # S.T.R.A.T.O.S. Widget Scacchistico Centrale nell'HUD principale (Indice 5)
        self.stratos_hud_widget = StratosHudWidget(self, main_hud=self.hud)
        self.stratos_hud_widget.request_close.connect(self.hide_chess)
        if hasattr(self, "stratos_status_panel"):
            self.stratos_hud_widget.game_state_changed.connect(self.stratos_status_panel.update_game_state)
            if hasattr(self.stratos_status_panel, "request_analyze_last_game"):
                self.stratos_status_panel.request_analyze_last_game.connect(self.analyze_last_chess_game)
            if hasattr(self.stratos_status_panel, "request_blunder_puzzle"):
                self.stratos_status_panel.request_blunder_puzzle.connect(self.start_chess_blunder_puzzle)
        self._hud_cam_stack.addWidget(self.stratos_hud_widget)
        # YouTube Music Engine Mini-Widget Flottante Indipendente
        self.music_widget = MusicHUDWidget(self)
        self.music_widget.request_pause.connect(lambda: player_instance.pause())
        self.music_widget.request_resume.connect(lambda: player_instance.resume())
        self.music_widget.request_stop.connect(lambda: (player_instance.stop(), QTimer.singleShot(0, self.hide_music_hud)))
        self.music_widget.request_volume.connect(lambda v: player_instance.set_volume(v))
        self.music_widget.request_close.connect(lambda: QTimer.singleShot(0, self.hide_music_hud))
        # Connessione segnali thread-safe per il Player musicale
        self._music_track_sig.connect(self._on_music_track_signal)
        self._music_state_sig.connect(self._on_music_state_signal)
        self._music_pos_sig.connect(self._on_music_pos_signal)
        self._music_amp_sig.connect(lambda amp: self.music_widget.set_audio_amplitude(amp) if hasattr(self, "music_widget") and self.music_widget else None)
        self._music_show_hud_sig.connect(self._do_show_music_hud)
        self._music_hide_hud_sig.connect(self._do_hide_music_hud)
        # Connessione segnali thread-safe per S.T.R.A.T.O.S.
        self._stratos_show_sig.connect(lambda va: self.show_chess(voice_announce=va))
        self._stratos_hide_sig.connect(self.hide_chess)
        self._stratos_toggle_sig.connect(self.toggle_chess)
        self._stratos_analyze_sig.connect(self.analyze_last_chess_game)
        self._stratos_puzzle_sig.connect(self.start_chess_blunder_puzzle)
        self._followup_sig.connect(self._apply_followup_window)
        self._stop_visemes_sig.connect(self._apply_stop_visemes)
        self._error_indicator_sig.connect(self._apply_error_indicator)
        # Registrazione callback del player verso i segnali Qt
        def _bridge_player_state(st, trk):
            if trk:
                self._music_track_sig.emit(trk)
            self._music_state_sig.emit(st, trk)
        player_instance.state_changed_callback = _bridge_player_state
        player_instance.position_changed_callback = lambda pos, dur: self._music_pos_sig.emit(pos, dur)
        player_instance.amplitude_callback = lambda amp: self._music_amp_sig.emit(amp)
        self._center_split = QSplitter(Qt.Orientation.Vertical)
        self._center_split.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._center_split.setStyleSheet(f"""

            QSplitter {{

                background: transparent;

            }}

            QSplitter::handle {{

                background: {C.BORDER};

                height: 4px;

            }}

            QSplitter::handle:hover {{

                background: {C.PRI_DIM};

            }}

        """)
        self._center_split.addWidget(self._hud_cam_stack)
        self._center_split.addWidget(self._content_panel)
        self._center_split.addWidget(self._quiz_panel)
        self._center_split.setStretchFactor(0, 3)
        self._center_split.setStretchFactor(1, 1)
        self._center_split.setCollapsible(0, False)

        # Colonna centrale: HUD/linea vocale sopra + riquadro INSERIMENTO COMANDO centrato subito sotto
        center_col = QVBoxLayout()
        center_col.setContentsMargins(6, 0, 6, 10)
        center_col.setSpacing(8)
        center_col.addWidget(self._center_split, stretch=1)
        self._command_card = self._build_command_card(central)
        cmd_wrap = QHBoxLayout()
        cmd_wrap.setContentsMargins(10, 0, 10, 0)
        cmd_wrap.setSpacing(0)
        cmd_wrap.addWidget(self._command_card)
        center_col.addLayout(cmd_wrap, stretch=0)
        body.addLayout(center_col, stretch=5)
        self._right_panel = self._build_right_panel()
        body.addWidget(self._right_panel, stretch=0)
        root.addLayout(body, stretch=1)
        root.addWidget(self._build_footer())
        # Cassetto di accesso rapido (overlay fluttuante, costruito al termine del layout del widget centrale)
        self._quick_drawer = self._build_quick_drawer()
        self._ctrl_drawer = self._build_controls_drawer()
        self._warm_wake_state()
        self._update_autostart_btn(self._check_autostart())
        from memory.config_manager import get_brief_enabled as _gbe
        self._update_brief_btn(_gbe())
        self._clock_tmr = QTimer(self)
        self._clock_tmr.timeout.connect(self._tick_clock)
        self._clock_tmr.start(1000)
        self._tick_clock()
        # Timer di aggiornamento metriche
        self._metric_tmr = QTimer(self)
        self._metric_tmr.timeout.connect(self._update_metrics)
        self._metric_tmr.start(2000)
        self._update_metrics()
        self._log_sig.connect(self._log.append_log)
        if hasattr(self._log, "push_notification"):
            self._notif_sig.connect(self._log.push_notification)
        self._toggle_chat_sig.connect(self._apply_toggle_chat_visibility)
        self._state_sig.connect(self._apply_state)
        # Sincronizzazione totale stato vocale con OctaviaVoiceManager
        try:
            from edge_voice_manager import OctaviaVoice
            v_worker = OctaviaVoice.get_instance().worker
            v_worker.status_changed.connect(self._on_voice_status_changed)
            v_worker.started_speaking.connect(lambda _: self._apply_state("SPEAKING"))
            v_worker.finished_speaking.connect(lambda _: self._apply_state("MUTED" if getattr(self, "_muted", False) else "LISTENING"))
            v_worker.error_occurred.connect(lambda _: self._apply_state("MUTED" if getattr(self, "_muted", False) else "LISTENING"))
        except Exception:
            pass

        self._content_sig.connect(self._show_content)
        self._reconfig_sig.connect(self._show_setup)
        self._camera_sig.connect(self._show_camera_frame)
        self._confirm_sig.connect(self._show_confirm_banner)
        self._confirm_hide_sig.connect(self._hide_confirm_banner)
        self._cam_stream_sig.connect(self._on_cam_stream)
        self._cam_frame_sig.connect(self._on_cam_frame)
        self._wake_btns_sig.connect(self._refresh_wake_btns)
        self._video_open_sig.connect(self._on_video_open)
        self._video_close_sig.connect(self._on_video_close)
        self._video_mute_sig.connect(self._on_video_mute)
        self._clipboard_sig.connect(self._show_clipboard_panel)
        self._show_contact_hud_sig.connect(self._do_show_contact_hud_main_thread)
        self._show_all_contact_huds_sig.connect(self._do_show_all_contact_huds_main_thread)
        self._wake_dl_sig.connect(self._on_wake_install_done)
        self._quiz_sig.connect(self._show_quiz)
        self._quiz_hide_sig.connect(self._hide_quiz)
        self._review_sig.connect(self._show_review)
        self._phone_conn_sig.connect(self._on_phone_connected)
        self._cam_stop = threading.Event()
        # Overlay anteprima fotocamera (figlio del widget centrale, posizionato in resizeEvent)
        self._cam_preview = _CameraPreview(self.centralWidget())
        # Indicatore discreto di Auto-Diagnosi (appare automaticamente su ERROR in core/logger.py)
        self.on_diagnose_error = None
        self.on_reload_modules = None
        self._diag_badge = DiagnosticBadgeOverlay(self.centralWidget())
        self._diag_badge.request_diagnose.connect(self._run_hud_diagnostics)
        self._diag_badge.request_health.connect(self._show_hud_health)
        self._diag_badge.request_reload.connect(self._run_hud_hot_reload)
        try:
            from core.logger import register_error_callback
            self._logger_err_cb = lambda src, lvl, msg: self._error_indicator_sig.emit(str(src), str(lvl), str(msg))
            register_error_callback(self._logger_err_cb)
        except Exception:
            self._logger_err_cb = None

        # Pannello appunti (figlio del widget centrale, in basso al centro)
        self._clipboard_panel = ClipboardPanel(self.centralWidget())
        self._clipboard_panel.action_requested.connect(self._on_clipboard_action)
        QApplication.clipboard().dataChanged.connect(self._on_clipboard_changed)
        self._overlay: SetupOverlay | None = None
        self._ready = self._check_config()
        if not self._ready:
            self._show_setup()

        # Widget HUD compatto fluttuante (Barra Vocale / Mini Nucleo)
        self._compact_hud = CompactHudWidget(assistant_name=self._assistant_name)
        self._compact_hud.request_expand.connect(self.restore_from_mini)
        self._compact_hud.request_mute_toggle.connect(self._toggle_mute)
        self._compact_hud.request_tray_hide.connect(self._compact_hud.hide)
        self._compact_hud.request_interrupt.connect(self._do_interrupt)
        self._compact_hud.bg_style_changed.connect(self._on_compact_bg_style_changed)
        self._compact_hud.mode_changed.connect(self._on_compact_hud_mode_changed)
        sc_mini = QShortcut(QKeySequence("F2"), self)
        sc_mini.activated.connect(self.toggle_mini_mode)
        sc_bg = QShortcut(QKeySequence("F3"), self)
        sc_bg.activated.connect(self._cycle_bg_style)
        sc_mute = QShortcut(QKeySequence("F4"), self)
        sc_mute.activated.connect(self._toggle_mute)
        sc_mute_ctrl = QShortcut(QKeySequence("Ctrl+M"), self)
        sc_mute_ctrl.activated.connect(self._toggle_mute)
        sc_full = QShortcut(QKeySequence("F11"), self)
        sc_full.activated.connect(self._toggle_fullscreen)
        sc_intr = QShortcut(QKeySequence("Escape"), self)
        sc_intr.activated.connect(self._do_interrupt)
        sc_chess = QShortcut(QKeySequence("F6"), self)
        sc_chess.activated.connect(self.toggle_chess)
        self._setup_tray()
        self._apply_bg_style(self._bg_style)
































    def _build_header(self) -> QWidget:
        w = HudHeaderBar(self)

        def _hdr_mouse_press(e):
            if e.button() == Qt.MouseButton.LeftButton:
                self._drag_press_global = e.globalPosition().toPoint()
                self._drag_pos = self._drag_press_global - self.frameGeometry().topLeft()
                e.accept()

        def _hdr_mouse_move(e):
            if e.buttons() == Qt.MouseButton.LeftButton and getattr(self, "_drag_pos", None) is not None:
                cur_global = e.globalPosition().toPoint()
                press_pt = getattr(self, "_drag_press_global", None)
                if press_pt is not None and (cur_global - press_pt).manhattanLength() >= QApplication.startDragDistance():
                    wh = self.windowHandle()
                    if wh is not None and wh.startSystemMove():
                        self._drag_pos = None
                        self._drag_press_global = None
                        e.accept()
                        return
                self.move(cur_global - self._drag_pos)
                e.accept()

        def _hdr_mouse_release(e):
            self._drag_pos = None
            self._drag_press_global = None
            e.accept()

        w.mousePressEvent = _hdr_mouse_press
        w.mouseMoveEvent = _hdr_mouse_move
        w.mouseReleaseEvent = _hdr_mouse_release
        lay = QHBoxLayout(w)
        lay.setContentsMargins(14, 2, 14, 6)

        def _badge(txt, color=C.CYAN_MUTED):
            l = QLabel(txt)
            l.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
            l.setStyleSheet(f"color: {color}; background: transparent; border: none;")
            return l

        self._drawer_btn = HeaderIconButton("⚙", w, accent="cyan")
        self._drawer_btn.setFont(QFont("Courier New", 11))
        self._drawer_btn.setToolTip("Configurazione — impostazioni di sistema")
        self._drawer_btn.setCheckable(True)
        self._drawer_btn.clicked.connect(self._toggle_drawer)

        self._ctrl_btn = HeaderIconButton("🎛", w, accent="cyan")
        self._ctrl_btn.setFont(QFont("Courier New", 11))
        self._ctrl_btn.setToolTip("Controlli — comandi rapidi quotidiani")
        self._ctrl_btn.setCheckable(True)
        self._ctrl_btn.clicked.connect(self._toggle_controls)

        self._header_mute_btn = HeaderIconButton("🎙", w, accent="amber", active=True)
        self._header_mute_btn.setFont(QFont("Segoe UI Emoji", 10))
        self._header_mute_btn.setToolTip("Muta / Riattiva Octavia  [F4 / Ctrl+M]")
        self._header_mute_btn.clicked.connect(self._toggle_mute)

        self._interrupt_btn = HeaderIconButton("✋", w, accent="danger")
        self._interrupt_btn.setFont(QFont("Segoe UI Emoji", 10))
        self._interrupt_btn.setToolTip("Interrompi Octavia  [ESC]")
        self._interrupt_btn.clicked.connect(self._do_interrupt)

        self._mini_hud_btn = HeaderIconButton("🗗", w, accent="cyan")
        self._mini_hud_btn.setFont(QFont("Segoe UI Emoji", 10))
        self._mini_hud_btn.setToolTip("Schermata Nucleo / Mini HUD  [F2]")
        self._mini_hud_btn.clicked.connect(self.switch_to_mini)

        self._bg_style_btn = HeaderIconButton("◽", w, accent="cyan")
        self._bg_style_btn.setFont(QFont("Segoe UI Emoji", 10))
        self._bg_style_btn.setToolTip("Stile Sfondo: Traslucido / Trasparente / Opaco  [F3]")
        self._bg_style_btn.clicked.connect(self._cycle_bg_style)

        self._chess_btn = HeaderIconButton("♟", w, accent="cyan")
        self._chess_btn.setFont(QFont("Segoe UI Symbol", 10))
        self._chess_btn.setToolTip("S.T.R.A.T.O.S.  [F6]")
        self._chess_btn.clicked.connect(self.toggle_chess)

        left_box = QWidget()
        left_box.setStyleSheet("background: transparent; border: none;")
        l_lay = QHBoxLayout(left_box)
        l_lay.setContentsMargins(0, 0, 0, 2)
        l_lay.setSpacing(4)
        l_lay.addWidget(_badge(APP_VERSION, C.CYAN_MUTED))
        l_lay.addSpacing(4)
        l_lay.addWidget(self._drawer_btn)
        l_lay.addWidget(self._ctrl_btn)
        l_lay.addWidget(self._header_mute_btn)
        l_lay.addWidget(self._interrupt_btn)
        l_lay.addWidget(self._mini_hud_btn)
        l_lay.addWidget(self._bg_style_btn)
        l_lay.addWidget(self._chess_btn)

        right_col = QVBoxLayout()
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(1)
        self._clock_lbl = QLabel("00:00:00")
        self._clock_lbl.setFont(QFont("Courier New", 13, QFont.Weight.Bold))
        self._clock_lbl.setStyleSheet(f"color: {C.CYAN_STRUCT}; background: transparent; border: none;")
        self._clock_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        right_col.addWidget(self._clock_lbl)
        self._date_lbl = QLabel("")
        self._date_lbl.setFont(QFont("Courier New", 7))
        self._date_lbl.setStyleSheet(f"color: {C.CYAN_MUTED}; background: transparent; border: none;")
        self._date_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        right_col.addWidget(self._date_lbl)

        # Pulsanti controllo finestra smussati a 45° (Minimizza, Massimizza, Chiudi)
        self._min_win_btn = HeaderIconButton("—", w, accent="cyan")
        self._min_win_btn.setFont(QFont("Courier New", 10, QFont.Weight.Bold))
        self._min_win_btn.setToolTip("Minimizza finestra")
        self._min_win_btn.clicked.connect(self.showMinimized)

        self._max_win_btn = HeaderIconButton("□", w, accent="cyan")
        self._max_win_btn.setFont(QFont("Courier New", 10, QFont.Weight.Bold))
        self._max_win_btn.setToolTip("Massimizza / Ripristina  [F11]")
        self._max_win_btn.clicked.connect(self._toggle_maximize_window)

        self._close_win_btn = HeaderIconButton("✕", w, accent="danger")
        self._close_win_btn.setFont(QFont("Courier New", 10, QFont.Weight.Bold))
        self._close_win_btn.setToolTip("Chiudi Octavia")
        self._close_win_btn.clicked.connect(self.close)

        right_box = QWidget()
        right_box.setStyleSheet("background: transparent; border: none;")
        r_box_lay = QHBoxLayout(right_box)
        r_box_lay.setContentsMargins(0, 0, 0, 2)
        r_box_lay.setSpacing(4)
        r_box_lay.addStretch()
        r_box_lay.addLayout(right_col)
        r_box_lay.addSpacing(8)

        # Tasto Olografico Protocollo Cenerentola (auguri di mezzanotte WhatsApp)
        self._cenerentola_btn = HeaderIconButton("🕛", w, accent="cyan")
        self._cenerentola_btn.setFont(QFont("Segoe UI Emoji", 10))
        self._cenerentola_btn.setToolTip("Protocollo Cenerentola — auguri di mezzanotte WhatsApp")
        self._cenerentola_btn.clicked.connect(self.show_cenerentola_widget)
        r_box_lay.addWidget(self._cenerentola_btn)

        # Tasto Olografico Archivio Schede Personali / Contatti Vault
        self._contacts_vault_btn = HeaderIconButton("📇", w, accent="cyan")
        self._contacts_vault_btn.setFont(QFont("Segoe UI Emoji", 10))
        self._contacts_vault_btn.setToolTip("Visualizza tutte le schede personali e i dati dei contatti a griglia (Vault)")
        self._contacts_vault_btn.clicked.connect(self.show_all_contact_huds)
        r_box_lay.addWidget(self._contacts_vault_btn)
        r_box_lay.addWidget(self._min_win_btn)
        r_box_lay.addWidget(self._max_win_btn)
        r_box_lay.addWidget(self._close_win_btn)

        mid_box = QWidget()
        mid_box.setStyleSheet("background: transparent; border: none;")
        mid = QVBoxLayout(mid_box)
        mid.setContentsMargins(10, 2, 10, 0)
        mid.setSpacing(1)
        _disp = self._assistant_name.upper()
        if _disp == "OCTAVIA":
            _title_text = "O.C.T.A.V.I.A."
            _sub_text = "Ovviamente Capace di Tollerare Anche le Vostre Idee Assurde"

        else:
            _title_text = _disp
            _sub_text = "Assistente Personale AI"

        self._title_lbl = QLabel(_title_text)
        self._title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._title_lbl.setFont(QFont("Courier New", 15, QFont.Weight.Bold))
        self._title_lbl.setStyleSheet(f"color: {C.CYAN_STRUCT}; background: transparent; border: none;")
        self._title_lbl.setToolTip(f"{_title_text}\n{_sub_text}")
        mid.addWidget(self._title_lbl)
        self._sub_lbl = QLabel(_sub_text)
        self._sub_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._sub_lbl.setFont(QFont("Courier New", 7))
        self._sub_lbl.setStyleSheet(f"color: {C.CYAN_MUTED}; background: transparent; border: none;")
        self._sub_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._sub_lbl.setMinimumWidth(0)
        self._sub_lbl.setToolTip(f"{_title_text}\n{_sub_text}")
        mid.addWidget(self._sub_lbl)

        side_w = min(max(left_box.sizeHint().width(), right_box.sizeHint().width(), 220), 260)
        left_box.setFixedWidth(side_w)
        right_box.setFixedWidth(side_w)
        lay.addWidget(left_box)
        lay.addStretch()
        lay.addWidget(mid_box)
        lay.addStretch()
        lay.addWidget(right_box)
        return w

    def _tick_clock(self):
        self._clock_lbl.setText(time.strftime("%H:%M:%S"))
        self._date_lbl.setText(time.strftime("%a %d %b %Y"))

    def _build_left_panel(self) -> QWidget:
        w = QWidget()
        w.setFixedWidth(_LEFT_W)
        w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        w.setAutoFillBackground(False)
        w.setStyleSheet("background: transparent; border: none;")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 10, 6, 10)
        lay.setSpacing(11)

        # ── Card 1: MONITOR SISTEMA (indipendente con cornice smussata a 45°) ──
        monitor_panel = ChamferedPanel(w, chamfer=9.0, active=True, bg_alpha=208, border_alpha=74)
        mon_lay = QVBoxLayout(monitor_panel)
        mon_lay.setContentsMargins(5, 6, 5, 6)
        mon_lay.setSpacing(4)

        hdr = QLabel(
            f"<span style='color:{C.AMBER_CORE};'>◈</span> "
            f"<span style='color:{C.CYAN_STRUCT};'>MONITOR SISTEMA</span>"
        )
        hdr.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        hdr.setStyleSheet(
            f"background: transparent; border: none; "
            f"border-bottom: 1px solid {C.CYAN_BORDER}; padding-bottom: 3px;"
        )
        mon_lay.addWidget(hdr)

        # Riga 1: Gauge ottagonali GPU e CPU
        self._gauge_gpu = OctagonGauge(
            label="GPU",
            unit="°C",
            min_value=25.0,
            max_value=95.0,
            size=84,
            parent=monitor_panel,
        )
        self._gauge_cpu = OctagonGauge(
            label="CPU",
            unit="°C",
            min_value=25.0,
            max_value=95.0,
            size=84,
            parent=monitor_panel,
        )
        row_top = QHBoxLayout()
        row_top.setContentsMargins(0, 0, 0, 0)
        row_top.setSpacing(4)
        row_top.addStretch(1)
        row_top.addWidget(self._gauge_gpu)
        row_top.addWidget(self._gauge_cpu)
        row_top.addStretch(1)
        mon_lay.addLayout(row_top)

        # Riga 2: Gauge ottagonale Sistema + scheda compatta smussata (grigio-ciano / ambra tenue)
        self._gauge_sys = OctagonGauge(
            label="Sistema",
            unit="%",
            min_value=0.0,
            max_value=100.0,
            size=84,
            parent=monitor_panel,
        )
        info_panel = ChamferedPanel(monitor_panel, chamfer=7.0, active=False, bg_alpha=185, border_alpha=60)
        info_panel.setFixedSize(84, 84)
        ip_lay = QVBoxLayout(info_panel)
        ip_lay.setContentsMargins(5, 5, 4, 5)
        ip_lay.setSpacing(2)
        init_up = "--:--"
        try:
            if _OS == "Windows":
                import ctypes
                s = ctypes.windll.kernel32.GetTickCount64() // 1000
                init_up = f"{int(s // 3600):02d}:{int((s % 3600) // 60):02d}"

            else:
                el = time.time() - psutil.boot_time()
                init_up = f"{int(el // 3600):02d}:{int((el % 3600) // 60):02d}"

        except Exception:
            pass

        init_proc = "--"
        try:
            init_proc = str(len(psutil.pids()))

        except Exception:
            pass

        self._uptime_lbl = QLabel(f"UP {init_up}")
        self._uptime_lbl.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        self._uptime_lbl.setStyleSheet(f"color: {C.AMBER_SOFT}; background: transparent; border: none;")
        ip_lay.addWidget(self._uptime_lbl)
        self._proc_lbl = QLabel(f"PR {init_proc}")
        self._proc_lbl.setFont(QFont("Courier New", 7))
        self._proc_lbl.setStyleSheet(f"color: {C.CYAN_MUTED}; background: transparent; border: none;")
        ip_lay.addWidget(self._proc_lbl)
        self._net_lbl = QLabel("NET 0KB")
        self._net_lbl.setFont(QFont("Courier New", 7))
        self._net_lbl.setStyleSheet(f"color: {C.CYAN_MUTED}; background: transparent; border: none;")
        ip_lay.addWidget(self._net_lbl)
        os_name = {"Windows": "WIN", "Darwin": "macOS", "Linux": "LINUX"}.get(_OS, _OS.upper())
        os_lbl = QLabel(f"SO {os_name}")
        os_lbl.setFont(QFont("Courier New", 7))
        os_lbl.setStyleSheet(f"color: {C.AMBER_SOFT}; background: transparent; border: none;")
        ip_lay.addWidget(os_lbl)

        row_mid = QHBoxLayout()
        row_mid.setContentsMargins(0, 0, 0, 0)
        row_mid.setSpacing(4)
        row_mid.addStretch(1)
        row_mid.addWidget(self._gauge_sys)
        row_mid.addWidget(info_panel)
        row_mid.addStretch(1)
        mon_lay.addLayout(row_mid)

        # Riga 3: Gauge ottagonale ampio "Frequenza" (GPU | CPU, MHz + carico %)
        self._gauge_freq = OctagonGauge(
            label="Frequenza",
            unit="MHz",
            min_value=0.0,
            max_value=100.0,
            wide_mode=True,
            header="GPU | CPU",
            active_source="CPU",
            clickable=True,
            size=108,
            parent=monitor_panel,
        )
        self._gauge_freq.setToolTip("Clicca per alternare frequenza GPU / CPU")
        self._gauge_freq.source_toggled.connect(lambda _src: self._update_metrics())
        row_freq = QHBoxLayout()
        row_freq.setContentsMargins(0, 0, 0, 0)
        row_freq.addStretch(1)
        row_freq.addWidget(self._gauge_freq)
        row_freq.addStretch(1)
        mon_lay.addLayout(row_freq)

        lay.addWidget(monitor_panel)

        # ── Card 2: Z.O.N.E. (indipendente e staccata) ───────────────────────
        self.pomodoro_sidebar = PomodoroSidebar(self)
        if hasattr(self, "pomodoro_engine"):
            self.pomodoro_sidebar.request_start.connect(self.pomodoro_engine.start)
            self.pomodoro_sidebar.request_stop.connect(self.pomodoro_engine.stop)
        lay.addWidget(self.pomodoro_sidebar)

        # Riquadro di Stato S.T.R.A.T.O.S. (visibile sotto Z.O.N.E. solo durante le partite attive)
        from ui_components.stratos_status_panel import StratosStatusPanel
        self.stratos_status_panel = StratosStatusPanel(self)
        self.stratos_status_panel.setVisible(False)
        lay.addWidget(self.stratos_status_panel)

        lay.addStretch(1)

        # ── Card 3: Vault & Telemetria di stato (card modulare in basso a sinistra) ──
        vault_card = ChamferedPanel(w, chamfer=9.0, active=False, bg_alpha=205, border_alpha=70)
        vc_lay = QVBoxLayout(vault_card)
        vc_lay.setContentsMargins(7, 7, 7, 6)
        vc_lay.setSpacing(5)

        self._btn_dashboard_contacts = ChamferedButton("📇  SCHEDE VAULT", vault_card, chamfer=5.0, accent="amber")
        self._btn_dashboard_contacts.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        self._btn_dashboard_contacts.setFixedHeight(24)
        self._btn_dashboard_contacts.setToolTip("Apre tutte le schede dei contatti del Vault disposte a griglia")
        self._btn_dashboard_contacts.clicked.connect(self.show_all_contact_huds)
        vc_lay.addWidget(self._btn_dashboard_contacts)

        v_sep = QFrame()
        v_sep.setFrameShape(QFrame.Shape.HLine)
        v_sep.setStyleSheet(f"background: {C.CYAN_BORDER}; max-height: 1px; border: none;")
        vc_lay.addWidget(v_sep)

        s_lay = QHBoxLayout()
        s_lay.setContentsMargins(2, 0, 2, 0)
        s_lay.setSpacing(2)
        for tag, tip, col in [
            ("● CORE", "Core AI: Attivo e operativo", C.AMBER_CORE),
            ("● SEC",  "Sicurezza: Gate di conferma attivo", C.CYAN_STRUCT),
            (f"● {APP_PROTOCOL}", f"Protocollo: Mark {APP_PROTOCOL}", C.CYAN_MUTED),
        ]:
            lbl = QLabel(tag)
            lbl.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setToolTip(tip)
            lbl.setStyleSheet(
                f"color: {col}; background: transparent; border: none; padding: 1px;"
            )
            s_lay.addWidget(lbl)
        vc_lay.addLayout(s_lay)

        lay.addWidget(vault_card)
        return w

    def _build_right_panel(self) -> QWidget:
        w = QWidget()
        w.setFixedWidth(_RIGHT_W)
        w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        w.setAutoFillBackground(False)
        w.setStyleSheet("background: transparent; border: none;")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(6, 10, 8, 10)
        lay.setSpacing(11)

        def _sec(txt):
            l = QLabel(
                f"<span style='color:{C.AMBER_CORE};'>◈</span> "
                f"<span style='color:{C.CYAN_STRUCT};'>{txt}</span>"
            )
            l.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
            l.setStyleSheet("background: transparent; border: none;")
            return l

        from memory.config_manager import get_chat_visible as _get_chat_visible
        chat_visible = _get_chat_visible()
        # Card indipendenti NOTIFICHE, CHAT DIALOGO e INSERIMENTO COMANDO (spaziate di 11px)
        self._channel_panel = DualChannelPanel(
            assistant_name=self._assistant_name,
            chat_visible=chat_visible,
        )
        self.notification_feed = self._channel_panel.notification_feed
        self.chat_dialog = self._channel_panel.chat_dialog
        self._channel_panel.chat_visibility_changed.connect(self._on_chat_visibility_persisted)
        self._log = self._channel_panel
        lay.addWidget(self._channel_panel, stretch=1)

        # S.T.R.A.T.O.S. (Sezioni Lezioni & Suggerimenti) - Sotto il registro attività
        self.stratos_side_widget = StratosSidebarWidget(w, hud_widget=getattr(self, "stratos_hud_widget", None))
        self.stratos_side_widget.setVisible(False)
        lay.addWidget(self.stratos_side_widget, stretch=0)
        self.stratos_widget = self.stratos_side_widget
        self.chess_widget = self.stratos_side_widget

        # ── Card indipendente: CARICAMENTO FILE (FileDropZone è direttamente una ChamferedPanel) ──
        self._drop_zone = FileDropZone(w, title="CARICAMENTO FILE")
        self._drop_zone.file_selected.connect(self._on_file_selected)
        self._drop_sec = self._drop_zone._title_lbl
        self._file_hint = self._drop_zone.hint_label
        lay.addWidget(self._drop_zone)
        return w

    def _build_quick_drawer(self) -> QWidget:
        """Pannello overlay fluttuante mostrato quando viene attivato il pulsante ⚙ dell'intestazione."""
        _BTN_STYLE_PRI = hud_btn_qss("amber", align_left=True)
        _BTN_STYLE_DIM = hud_btn_qss("cyan", align_left=True)
        self._BTN_PRI, self._BTN_DIM = _BTN_STYLE_PRI, _BTN_STYLE_DIM
        w = ChamferedPanel(self.centralWidget(), chamfer=9.0, active=True, bg_alpha=236, border_alpha=95)
        w.setObjectName("QuickDrawer")
        w.hide()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(11, 9, 11, 11)
        lay.setSpacing(5)
        hdr = QLabel(
            f"<span style='color:{C.AMBER_CORE};'>◈</span> "
            f"<span style='color:{C.CYAN_STRUCT};'>CONFIGURAZIONE</span>"
        )
        hdr.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        hdr.setStyleSheet(
            f"background: transparent; border: none; "
            f"border-bottom: 1px solid {C.CYAN_BORDER}; padding-bottom: 4px;"
        )

        lay.addWidget(hdr)
        remote_btn = QPushButton("◉  CONTROLLO REMOTO")
        remote_btn.setFixedHeight(30)
        remote_btn.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        remote_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        remote_btn.setStyleSheet(_BTN_STYLE_PRI)
        remote_btn.clicked.connect(self._open_remote)
        lay.addWidget(remote_btn)
        sc_btn = QPushButton("⊞  CREA COLLEGAMENTO DESKTOP")
        sc_btn.setFixedHeight(26)
        sc_btn.setFont(QFont("Courier New", 7))
        sc_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        sc_btn.setStyleSheet(_BTN_STYLE_DIM)
        sc_btn.clicked.connect(self._create_desktop_shortcut)
        lay.addWidget(sc_btn)
        self._autostart_btn = QPushButton("◉  AVVIO AUTOMATICO: OFF")
        self._autostart_btn.setFixedHeight(26)
        self._autostart_btn.setFont(QFont("Courier New", 7))
        self._autostart_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._autostart_btn.clicked.connect(self._toggle_autostart)
        lay.addWidget(self._autostart_btn)
        cust_btn = QPushButton("⚙  PERSONALIZZA ASSISTENTE")
        cust_btn.setFixedHeight(26)
        cust_btn.setFont(QFont("Courier New", 7))
        cust_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cust_btn.setStyleSheet(_BTN_STYLE_DIM)
        cust_btn.clicked.connect(self._open_customize)
        lay.addWidget(cust_btn)
        audio_btn = QPushButton("🎧  DISPOSITIVI AUDIO")
        audio_btn.setFixedHeight(26)
        audio_btn.setFont(QFont("Courier New", 7))
        audio_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        audio_btn.setStyleSheet(_BTN_STYLE_DIM)
        audio_btn.clicked.connect(self._open_audio_devices)
        lay.addWidget(audio_btn)
        mem_btn = QPushButton("🧠  MEMORIA")
        mem_btn.setFixedHeight(26)
        mem_btn.setFont(QFont("Courier New", 7))
        mem_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        mem_btn.setStyleSheet(_BTN_STYLE_DIM)
        mem_btn.clicked.connect(self._open_memory_panel)
        lay.addWidget(mem_btn)
        plugin_btn = QPushButton("🧩  PLUGIN")
        plugin_btn.setFixedHeight(26)
        plugin_btn.setFont(QFont("Courier New", 7))
        plugin_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        plugin_btn.setStyleSheet(_BTN_STYLE_DIM)
        plugin_btn.clicked.connect(self._open_plugin_manager)
        lay.addWidget(plugin_btn)
        settings_btn = QPushButton("⚙  IMPOSTAZIONI PLUGIN")
        settings_btn.setFixedHeight(26)
        settings_btn.setFont(QFont("Courier New", 7))
        settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        settings_btn.setStyleSheet(_BTN_STYLE_DIM)
        settings_btn.clicked.connect(self._open_plugin_settings)
        lay.addWidget(settings_btn)
        w.adjustSize()
        _apply_advanced_glassmorphism(w)
        return w

    def _build_controls_drawer(self) -> QWidget:
        """I comandi di uso quotidiano, raccolti in un proprio pannello."""
        w = ChamferedPanel(self.centralWidget(), chamfer=9.0, active=True, bg_alpha=236, border_alpha=95)
        w.setObjectName("QuickDrawer")
        w.hide()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(11, 9, 11, 11)
        lay.setSpacing(5)
        hdr = QLabel(
            f"<span style='color:{C.AMBER_CORE};'>◈</span> "
            f"<span style='color:{C.CYAN_STRUCT};'>CONTROLLI</span>"
        )
        hdr.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        hdr.setStyleSheet(
            f"background: transparent; border: none; "
            f"border-bottom: 1px solid {C.CYAN_BORDER}; padding-bottom: 4px;"
        )

        lay.addWidget(hdr)

        def _row(button, style=None, height=26):
            button.setFixedHeight(height)
            button.setFont(QFont("Courier New", 7))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            if style:
                button.setStyleSheet(style)

            lay.addWidget(button)
            return button

        fs_btn = _row(QPushButton("⛶  SCHERMO INTERO  [F11]"), self._BTN_DIM)
        fs_btn.clicked.connect(self._toggle_fullscreen)
        self._brief_btn = _row(QPushButton())
        self._brief_btn.clicked.connect(self._toggle_brief)
        self._wake_btn = _row(QPushButton())
        self._wake_btn.clicked.connect(self._toggle_wake_word)
        self._wake_sleep_btn = _row(QPushButton())
        self._wake_sleep_btn.clicked.connect(self._tap_wake_manual)
        # Neutro finché non perviene lo stato reale dal riscaldamento in background.
        self._wake_btn.setText("🎙  PAROLA CHIAVE")
        self._wake_btn.setStyleSheet(self._BTN_DIM)
        self._wake_sleep_btn.hide()
        self._ptt_btn = _row(QPushButton())
        self._ptt_btn.clicked.connect(self._toggle_ptt)
        self._refresh_talk_btns()
        # Pulsante rapido nel cassetto controlli per disporre le schede a griglia
        self._ctrl_all_huds_btn = _row(QPushButton("📇  SCHEDE CONTATTI (GRIGLIA)"), self._BTN_DIM)
        self._ctrl_all_huds_btn.setToolTip("Apre tutte le schede contatto del Vault disposte a griglia sullo schermo")
        self._ctrl_all_huds_btn.clicked.connect(self.show_all_contact_huds)

        # ── Sezione Moduli Avanzati (Personas, Ollama Offline, X-Ray, System Pulse) ──
        adv_hdr = QLabel(
            f"<span style='color:{C.AMBER_CORE};'>◈</span> "
            f"<span style='color:{C.CYAN_STRUCT};'>MODULI AVANZATI</span>"
        )
        adv_hdr.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        adv_hdr.setStyleSheet(
            f"background: transparent; border: none; "
            f"border-top: 1px solid {C.CYAN_BORDER}; padding-top: 5px; margin-top: 2px;"
        )
        lay.addWidget(adv_hdr)

        self._persona_btn = _row(QPushButton(), self._BTN_DIM)
        self._persona_btn.setToolTip("Cambia profilo personalità attivo (octavia / study / debug)")
        self._persona_btn.clicked.connect(self._cycle_persona)

        self._offline_btn = _row(QPushButton(), self._BTN_DIM)
        self._offline_btn.setToolTip("Forza routing locale su Ollama saltando Gemini cloud")
        self._offline_btn.clicked.connect(self._toggle_offline_mode)

        self._xray_btn = _row(QPushButton("◎  X-RAY / TRACES"), self._BTN_DIM)
        self._xray_btn.setToolTip("Mostra latenza media, quota Ollama, costi stimati e ultime tracce")
        self._xray_btn.clicked.connect(self._show_hud_xray_traces)

        self._pulse_btn = _row(QPushButton("◈  SYSTEM PULSE"), self._BTN_DIM)
        self._pulse_btn.setToolTip("Mostra lo stato live di LLM/Ollama, MCP, approvazioni, persona e tracce")
        self._pulse_btn.clicked.connect(self._show_hud_system_pulse)

        self._refresh_advanced_ctrl_btns()
        w.adjustSize()
        return w

    def _refresh_advanced_ctrl_btns(self) -> None:
        """Sincronizza etichette/stato dei pulsanti Persona e Ollama Offline nel cassetto Controlli."""
        if hasattr(self, "_persona_btn"):
            try:
                from core.persona_loader import persona_loader
                active = str(persona_loader.active_persona or "octavia").upper()
            except Exception:
                active = "OCTAVIA"
            self._persona_btn.setText(f"🎭  PERSONA: {active}")
            self._persona_btn.setStyleSheet(self._BTN_PRI if active != "OCTAVIA" else self._BTN_DIM)

        if hasattr(self, "_offline_btn"):
            try:
                from core.model_router import model_router
                from memory.config_manager import get_offline_mode
                is_off = bool(model_router.offline_mode or get_offline_mode())
            except Exception:
                is_off = False
            self._offline_btn.setText(f"🦙  OLLAMA OFFLINE: {'ON' if is_off else 'OFF'}")
            self._offline_btn.setStyleSheet(self._BTN_PRI if is_off else self._BTN_DIM)

    def _cycle_persona(self) -> None:
        """Cicla tra le personas disponibili in config/personas/*.md."""
        try:
            from core.persona_loader import persona_loader
            from memory.config_manager import save_active_persona

            avail = persona_loader.list_personas() or ["octavia"]
            cur = persona_loader.active_persona
            idx = (avail.index(cur) + 1) % len(avail) if cur in avail else 0
            nxt = avail[idx]
            if persona_loader.set_persona(nxt):
                save_active_persona(nxt)
                self._refresh_advanced_ctrl_btns()
                self.write_log(f"SYS: Persona attiva impostata su '{nxt.upper()}'.")
        except Exception as err:
            self.write_log(f"ERR: Cambio persona fallito — {err}")

    def _toggle_offline_mode(self) -> None:
        """Attiva o disattiva il routing offline locale su Ollama."""
        try:
            from core.model_router import model_router
            from memory.config_manager import save_offline_mode

            nxt = not bool(model_router.offline_mode)
            model_router.offline_mode = nxt
            save_offline_mode(nxt)
            self._refresh_advanced_ctrl_btns()
            state_lbl = "ATTIVA (solo Ollama locale)" if nxt else "DISATTIVA (Gemini + fallback Ollama)"
            self.write_log(f"SYS: Modalità Offline {state_lbl}.")
        except Exception as err:
            self.write_log(f"ERR: Cambio modalità offline fallito — {err}")

    def _show_hud_xray_traces(self) -> None:
        """Mostra il riepilogo X-Ray / Traces nel pannello contenuti centrale dell'HUD."""
        self._close_controls()
        try:
            from core.trace_recorder import build_trace_summary, trace_recorder

            recent = trace_recorder.get_recent(limit=25)
            s = build_trace_summary(recent)
            lines = [
                f"Richieste analizzate: {s['total_requests']}  |  Errori: {s['error_count']} ({s['error_rate_pct']}%)",
                f"Latenza media totale: {s['avg_total_ms']} ms  |  LLM medio: {s['avg_llm_ms']} ms",
                f"Quota locale (Ollama): {s['local_share_pct']}% ({s['local_count']}/{s['total_requests']})",
                f"Token: in {s['total_tokens_in']} / out {s['total_tokens_out']}  |  Costo stimato: ${s['total_cost_usd']:.4f}",
            ]
            if s.get("top_tools"):
                top_str = ", ".join(f"{t['name']} ({t['count']})" for t in s["top_tools"][:5])
                lines.append(f"Top tool: {top_str}")
            lines.append("")
            if not recent:
                lines.append("Nessuna traccia registrata nella sessione corrente.")
            else:
                lines.append("Ultime tracce:")
                for t in recent[:10]:
                    tools = ", ".join(t.get("tools_called") or []) or "-"
                    lines.append(
                        f"• [{t.get('trace_id', '-')}] {t.get('model', '-')} | "
                        f"{t.get('total_ms', 0)} ms | {str(t.get('status', 'ok')).upper()} | "
                        f"tool: {tools} | {str(t.get('prompt_preview', ''))[:60]}"
                    )
            self.show_content("X-RAY / TRACES", "\n".join(lines))
        except Exception as err:
            self.write_log(f"ERR: Impossibile caricare X-Ray/Traces — {err}")

    def _show_hud_system_pulse(self) -> None:
        """Raccoglie System Pulse in background e lo mostra nel pannello contenuti centrale."""
        self._close_controls()

        def _worker():
            try:
                from core.system_pulse import build_system_pulse

                p = build_system_pulse(check_ollama=True)
                llm = p.get("llm") or {}
                mcp = p.get("mcp") or {}
                tr = p.get("traces") or {}
                ollama_lbl = (
                    f"ONLINE ({llm.get('ollama_model', 'llama3.2')})"
                    if llm.get("ollama_available")
                    else f"OFFLINE ({llm.get('ollama_model', 'llama3.2')})"
                )
                lines = [
                    f"Stato generale:       {str(p.get('status', 'ok')).upper()}",
                    f"Modalità Offline:     {'ON (solo Ollama)' if p.get('offline_mode') else 'OFF (Gemini + fallback)'}",
                    f"Ollama locale:        {ollama_lbl}",
                    f"Persona attiva:       {str(p.get('active_persona', 'octavia')).upper()}",
                    f"Server MCP:           {mcp.get('active_servers', 0)} attivi / {mcp.get('configured_servers', 0)} configurati ({mcp.get('active_tools', 0)} tool)",
                    f"Approvazioni pendenti:{p.get('pending_approvals', 0)}",
                    f"Tracce recenti:       {tr.get('recent_count', 0)} ({tr.get('recent_errors', 0)} errori) | Ultimo modello: {tr.get('last_model', '-')}",
                ]
                self.show_content("SYSTEM PULSE", "\n".join(lines))
            except Exception as err:
                self.write_log(f"ERR: System Pulse fallito — {err}")

        threading.Thread(target=_worker, daemon=True, name="hud-system-pulse").start()

    def _warm_wake_state(self) -> None:
        """Determina lo stato del wake-word fuori dal thread UI, una volta sola.



        In precedenza veniva risolto all'apertura del cassetto, e ciò faceva durare l'apertura

        del cassetto due secondi la prima volta — misurato a 2,10 s, dovuto interamente

        a `import openwakeword` che trascinava onnxruntime con sé. Il conteggio dei pulsanti

        non c'entrava nulla; il thread Qt stava semplicemente attendendo un

        import. Successivamente lo stesso controllo costa circa un millisecondo, quindi era solo

        necessario eseguirlo altrove e non sotto gli occhi dell'utente.

        """

        def work():
            try:
                self._wake_state()
                self._wake_btns_sig.emit()

            except Exception:
                pass

        threading.Thread(target=work, daemon=True, name="wake-state-warm").start()

    def _toggle_drawer(self, checked: bool):
        if checked:
            _apply_advanced_glassmorphism(self._quick_drawer)
            self._close_controls()
            self._position_quick_drawer()
            self._quick_drawer.show()
            self._quick_drawer.raise_()

        else:
            self._quick_drawer.hide()

    def _toggle_controls(self, checked: bool):
        if checked:
            _apply_advanced_glassmorphism(self._ctrl_drawer)
            self._close_setup()
            self._refresh_wake_btns()   # operazione rapida: lo stato è stato pre-caricato all'avvio
            self._refresh_advanced_ctrl_btns()
            self._position_ctrl_drawer()
            self._ctrl_drawer.show()
            self._ctrl_drawer.raise_()

        else:
            self._ctrl_drawer.hide()

    def _close_setup(self):
        if hasattr(self, "_quick_drawer"):
            self._quick_drawer.hide()

        if hasattr(self, "_drawer_btn"):
            self._drawer_btn.setChecked(False)

    def _close_controls(self):
        if hasattr(self, "_ctrl_drawer"):
            self._ctrl_drawer.hide()

        if hasattr(self, "_ctrl_btn"):
            self._ctrl_btn.setChecked(False)

    def _place_drawer(self, drawer, left: int):
        _W = 220
        drawer.setFixedWidth(_W)
        drawer.adjustSize()
        drawer.setGeometry(left, 54, _W, drawer.sizeHint().height())

    def _position_quick_drawer(self):
        if hasattr(self, "_quick_drawer"):
            self._place_drawer(self._quick_drawer, 12)

    def _position_ctrl_drawer(self):
        # Sotto il proprio pulsante di intestazione anziché sotto quello dell'altro.
        if hasattr(self, "_ctrl_drawer"):
            left = 12
            try:
                left = max(12, self._ctrl_btn.mapTo(self.centralWidget(),
                                                    QPoint(0, 0)).x() - 8)

            except Exception:
                pass

            self._place_drawer(self._ctrl_drawer, left)

    def _build_command_card(self, parent: QWidget | None = None) -> QWidget:
        """Card indipendente INSERIMENTO COMANDO centrata nella colonna centrale sotto la linea della voce."""
        card = ChamferedPanel(parent, chamfer=9.0, active=False, bg_alpha=215, border_alpha=76)
        card.setObjectName("CommandInputCard")
        card.setMaximumWidth(560)
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 7, 10, 8)
        lay.setSpacing(4)
        lbl = QLabel(
            f"<span style='color:{C.AMBER_CORE};'>◈</span> "
            f"<span style='color:{C.CYAN_STRUCT};'>INSERIMENTO COMANDO</span>"
        )
        lbl.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        lbl.setStyleSheet("background: transparent; border: none;")
        lay.addWidget(lbl)
        lay.addLayout(self._build_input_row())
        return card

    def _build_input_row(self) -> QHBoxLayout:
        row = QHBoxLayout(); row.setSpacing(5)
        self._input = QLineEdit()
        self._input.setPlaceholderText("Scrivi un comando o una domanda…")
        self._input.setFont(QFont("Courier New", 9))
        self._input.setFixedHeight(28)
        self._input.setStyleSheet(f"""
            QLineEdit {{
                background: rgba(4, 11, 18, 215); color: {C.WHITE};
                border: 1px solid {C.CYAN_BORDER}; border-radius: 2px; padding: 2px 7px;
            }}
            QLineEdit:focus {{ border: 1px solid {C.AMBER_CORE}; background: rgba(12, 20, 28, 235); }}
        """)
        self._input.returnPressed.connect(self._send)
        row.addWidget(self._input)
        send = ChamferedButton("▸", None, chamfer=4.0, accent="amber")
        send.setFixedSize(28, 28)
        send.setFont(QFont("Courier New", 11, QFont.Weight.Bold))
        send.clicked.connect(self._send)
        row.addWidget(send)
        return row

    def _build_content_panel(self) -> QWidget:
        """

        Pannello comprimibile sotto l'HUD — mostra risultati di ricerca, notizie, briefing.

        Nascosto come impostazione predefinita; appare quando viene chiamato show_content().

        """
        w = ChamferedPanel(chamfer=9.0, active=True, bg_alpha=225, border_alpha=82)
        w.setObjectName("ContentPanel")
        w.hide()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 8, 12, 9)
        lay.setSpacing(5)

        # ── riga di intestazione ──────────────────────────────────────────
        hdr = QHBoxLayout(); hdr.setSpacing(6)
        dot = QLabel("◈")
        dot.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        dot.setStyleSheet(f"color: {C.AMBER_CORE}; background: transparent; border: none;")
        hdr.addWidget(dot)
        self._content_title_lbl = QLabel("BRIEFING")
        self._content_title_lbl.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        self._content_title_lbl.setStyleSheet(
            f"color: {C.CYAN_STRUCT}; background: transparent; border: none; letter-spacing: 1px;"
        )
        hdr.addWidget(self._content_title_lbl)
        hdr.addStretch()
        self._content_ts_lbl = QLabel("")
        self._content_ts_lbl.setFont(QFont("Courier New", 7))
        self._content_ts_lbl.setStyleSheet(f"color: {C.CYAN_MUTED}; background: transparent; border: none;")
        hdr.addWidget(self._content_ts_lbl)
        dismiss = ChamferedButton("CHIUDI ✕", w, chamfer=4.0, accent="danger")
        dismiss.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        dismiss.setFixedSize(76, 22)
        dismiss.clicked.connect(w.hide)
        hdr.addWidget(dismiss)
        lay.addLayout(hdr)

        # ── separatore ────────────────────────────────────────────────────
        sep = QFrame(); sep.setFixedHeight(1)
        sep.setStyleSheet(f"background: {C.CYAN_BORDER}; border: none;"); lay.addWidget(sep)

        # ── visualizzazione testo ─────────────────────────────────────────
        self._content_display = QTextEdit()
        self._content_display.setReadOnly(True)
        self._content_display.setFont(QFont("Courier New", 8))
        self._content_display.setMinimumHeight(60)
        self._content_display.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self._content_display.setStyleSheet(f"""
            QTextEdit {{
                background: rgba(4, 11, 18, 220);
                color: {C.WHITE};
                border: 1px solid {C.CYAN_BORDER};
                border-radius: 0px;
                padding: 6px 8px;
                selection-background-color: rgba(255, 140, 0, 80);
            }}
            QScrollBar:vertical {{
                background: rgba(4, 10, 17, 190); width: 6px; border: none;
            }}

            QScrollBar::handle:vertical {{

                background: {C.BORDER_B}; border-radius: 3px; min-height: 16px;

            }}

            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{

                height: 0; border: none;

            }}

        """)
        lay.addWidget(self._content_display)
        return w

    def _show_content(self, title: str, text: str):
        """Slot — eseguito sul thread principale Qt. Aggiorna e mostra il pannello dei contenuti."""
        import time as _time
        self._content_title_lbl.setText(title.upper()[:48])
        self._content_ts_lbl.setText(_time.strftime("%H:%M:%S"))
        stripped = (text or "").strip()
        if stripped.startswith("<") or "<html" in stripped or "<h3>" in stripped or "<div" in stripped or "<pre" in stripped:
            self._content_display.setHtml(text)

        else:
            self._content_display.setPlainText(text)

        self._content_display.moveCursor(
            self._content_display.textCursor().MoveOperation.Start

        )
        first_show = not self._content_panel.isVisible()
        self._content_panel.show()
        if first_show:
            total = self._center_split.height()
            self._center_split.setSizes([max(total - 220, 120), 220])

    @staticmethod

    def _esc(s) -> str:
        return (str(s or "").replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;").replace("\n", "<br>"))

    def _show_review(self, title: str, summary: str, findings, unclear):
        """Slot — thread principale Qt. Dispone una revisione del documento nel pannello dei contenuti."""
        e = self._esc
        parts = [f'<div style="color:{C.TEXT}; font-family:Courier New;">']
        if summary:
            parts.append(
                f'<div style="color:{C.WHITE}; border-left:2px solid {C.PRI};'
                f' padding-left:8px; margin-bottom:10px;">{e(summary)}</div>')

        for f in (findings or []):
            key, mark = self._REVIEW_MARKS.get(f.get("severity"), ("PRI_DIM", "·"))
            colour = getattr(C, key)
            parts.append(f'<div style="margin-bottom:11px;">')
            parts.append(
                f'<span style="color:{colour}; font-weight:bold;">{mark}</span> '
                f'<span style="color:{C.WHITE}; font-weight:bold;">'
                f'{e(f.get("heading"))}</span>')

            if f.get("detail"):
                parts.append(f'<div style="margin-left:12px;">{e(f["detail"])}</div>')

            if f.get("quote"):
                # Il testo originale del documento, separato visivamente dalla
                # spiegazione affinché i due non vengano mai confusi.
                parts.append(
                    f'<div style="margin-left:12px; color:{C.TEXT_DIM};'
                    f' border-left:1px solid {C.BORDER}; padding-left:7px;">'
                    f'&ldquo;{e(f["quote"])}&rdquo;</div>')

            if f.get("suggestion"):
                parts.append(
                    f'<div style="margin-left:12px; color:{C.PRI};">'
                    f'&rarr; {e(f["suggestion"])}</div>')

            parts.append('</div>')

        if unclear:
            parts.append(
                f'<div style="margin-top:6px; border-top:1px solid {C.BORDER};'
                f' padding-top:7px; color:{C.TEXT_MED};">'
                'The document does not settle:</div>')

            for u in unclear:
                parts.append(
                    f'<div style="margin-left:12px; color:{C.TEXT_MED};">'
                    f'&middot; {e(u)}</div>')

        parts.append('</div>')
        import time as _time
        # Lasciato così come scritto, non convertito in maiuscolo. Gli altri titoli del pannello contenuti
        # sono etichette interne dell'applicazione, ma questo è il nome del documento nella lingua
        # dell'utente, e str.upper() vi applicherebbe le regole maiuscole inglesi:
        # ad esempio il turco "Sözleşmesi" diventerebbe "SÖZLEŞMESI", perdendo la
        # İ maiuscola col punto. Python non ha una funzione upper sensibile al locale a cui attingere,
        # e imporre le regole di una sola lingua a tutte rappresenta un difetto, non una soluzione.
        self._content_title_lbl.setText((title or "Document")[:48])
        self._content_ts_lbl.setText(_time.strftime("%H:%M:%S"))
        self._content_display.setHtml("".join(parts))
        self._content_display.moveCursor(
            self._content_display.textCursor().MoveOperation.Start)

        first_show = not self._content_panel.isVisible()
        self._content_panel.show()
        if first_show:
            total = self._center_split.height()
            self._center_split.setSizes([max(total - 260, 120), 260, 0])

    def _quiz_btn(self, text: str, primary: bool = False) -> QPushButton:
        b = QPushButton(text)
        b.setFont(QFont("Courier New", 8, QFont.Weight.Bold if primary else QFont.Weight.Normal))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setMinimumHeight(26)
        b.setStyleSheet(hud_btn_qss("amber" if primary else "cyan", align_left=True))
        return b

    def _build_quiz_panel(self) -> QWidget:
        w = ChamferedPanel(chamfer=9.0, active=True, bg_alpha=225, border_alpha=82)
        w.setObjectName("QuizPanel")
        w.hide()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 8, 12, 9)
        lay.setSpacing(6)
        hdr = QHBoxLayout(); hdr.setSpacing(6)
        dot = QLabel("◈")
        dot.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        dot.setStyleSheet(f"color: {C.AMBER_CORE}; background: transparent; border: none;")
        hdr.addWidget(dot)
        self._quiz_title_lbl = QLabel("QUIZ")
        self._quiz_title_lbl.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        self._quiz_title_lbl.setStyleSheet(
            f"color: {C.CYAN_STRUCT}; background: transparent; border: none; letter-spacing: 1px;")

        hdr.addWidget(self._quiz_title_lbl)
        hdr.addStretch()
        self._quiz_count_lbl = QLabel("")
        self._quiz_count_lbl.setFont(QFont("Courier New", 7))
        self._quiz_count_lbl.setStyleSheet(f"color: {C.CYAN_MUTED}; background: transparent; border: none;")
        hdr.addWidget(self._quiz_count_lbl)
        quit_btn = ChamferedButton("CHIUDI ✕", w, chamfer=4.0, accent="danger")
        quit_btn.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        quit_btn.setFixedSize(76, 22)
        quit_btn.clicked.connect(self._hide_quiz)
        hdr.addWidget(quit_btn)
        lay.addLayout(hdr)
        rule = QFrame(); rule.setFixedHeight(1)
        rule.setStyleSheet(f"background: {C.CYAN_BORDER}; border: none;")
        lay.addWidget(rule)
        self._quiz_q_lbl = QLabel("")
        self._quiz_q_lbl.setWordWrap(True)
        self._quiz_q_lbl.setFont(QFont("Courier New", 9))
        self._quiz_q_lbl.setStyleSheet(f"color: {C.WHITE}; background: transparent;")
        lay.addWidget(self._quiz_q_lbl)
        self._quiz_answers = QWidget()
        self._quiz_answers.setStyleSheet("background: transparent;")
        self._quiz_answers_lay = QVBoxLayout(self._quiz_answers)
        self._quiz_answers_lay.setContentsMargins(0, 2, 0, 0)
        self._quiz_answers_lay.setSpacing(4)
        lay.addWidget(self._quiz_answers)
        self._quiz_note_lbl = QLabel("")
        self._quiz_note_lbl.setWordWrap(True)
        self._quiz_note_lbl.setFont(QFont("Courier New", 8))
        self._quiz_note_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
        self._quiz_note_lbl.hide()
        lay.addWidget(self._quiz_note_lbl)
        foot = QHBoxLayout()
        foot.addStretch()
        self._quiz_next_btn = self._quiz_btn("AVANTI  →", primary=True)
        self._quiz_next_btn.setFixedWidth(110)
        self._quiz_next_btn.clicked.connect(self._quiz_next)
        self._quiz_next_btn.hide()
        foot.addWidget(self._quiz_next_btn)
        lay.addLayout(foot)
        self._quiz = None
        return w

    def _show_quiz(self, topic: str, questions, grader=None):
        """Slot — thread principale Qt. Posiziona un nuovo quiz sulla lavagna."""
        if not questions:
            return

        self._quiz = {
            "topic": topic or "",
            "questions": list(questions),
            "grader": grader,
            "i": 0,
            "results": [],
            "answered": False,

        }
        self._quiz_title_lbl.setText((topic or "quiz").upper()[:48])
        first_show = not self._quiz_panel.isVisible()
        self._quiz_panel.show()
        if first_show:
            total = self._center_split.height()
            self._center_split.setSizes([max(total - 250, 120), 0, 250])

        self._quiz_render()

    def _hide_quiz(self):
        self._quiz = None
        self._quiz_panel.hide()

    def _quiz_clear_answers(self):
        while self._quiz_answers_lay.count():
            item = self._quiz_answers_lay.takeAt(0)
            child = item.widget()
            if child is not None:
                child.setParent(None)
                child.deleteLater()

    def _quiz_render(self):
        q = self._quiz["questions"][self._quiz["i"]]
        n, total = self._quiz["i"] + 1, len(self._quiz["questions"])
        self._quiz_count_lbl.setText(f"{n} / {total}")
        self._quiz_q_lbl.setText(q.get("question", ""))
        self._quiz_note_lbl.hide()
        self._quiz_next_btn.hide()
        self._quiz["answered"] = False
        self._quiz_clear_answers()
        opts = q.get("options") or []
        if opts:
            for text in opts:
                b = self._quiz_btn("   " + text)
                b.clicked.connect(lambda _=False, t=text: self._quiz_submit(t))
                self._quiz_answers_lay.addWidget(b)

        else:
            row = QWidget(); row.setStyleSheet("background: transparent;")
            h = QHBoxLayout(row); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(6)
            field = QLineEdit()
            field.setFont(QFont("Courier New", 9))
            field.setPlaceholderText("your answer")
            field.setStyleSheet(f"""

                QLineEdit {{

                    background: {C.PANEL2}; color: {C.WHITE};

                    border: 1px solid {C.BORDER}; border-radius: 2px; padding: 4px 7px;

                }}

                QLineEdit:focus {{ border-color: {C.PRI_DIM}; }}

            """)
            send = self._quiz_btn("ANSWER", primary=True)
            send.setFixedWidth(90)
            field.returnPressed.connect(lambda: self._quiz_submit(field.text()))
            send.clicked.connect(lambda: self._quiz_submit(field.text()))
            h.addWidget(field, stretch=1)
            h.addWidget(send)
            self._quiz_answers_lay.addWidget(row)
            field.setFocus()

    def _quiz_submit(self, given: str):
        if self._quiz is None or self._quiz["answered"]:
            return

        self._quiz["answered"] = True
        q = self._quiz["questions"][self._quiz["i"]]
        grader = self._quiz.get("grader")
        verdict = None
        if callable(grader):
            try:
                verdict = grader(q, given)

            except Exception:
                verdict = None

        self._quiz["results"].append({
            "question": q.get("question", ""),
            "type": q.get("type", ""),
            "given": str(given or "").strip(),
            "answer": q.get("answer", ""),
            "correct": verdict,

        })
        for i in range(self._quiz_answers_lay.count()):
            wdg = self._quiz_answers_lay.itemAt(i).widget()
            if wdg is not None:
                wdg.setEnabled(False)

        if verdict is True:
            mark, colour = "✓  correct", C.GREEN

        elif verdict is False:
            mark, colour = "✕  " + str(q.get("answer", "")), C.RED

        else:
            # Le risposte aperte e i completamenti approssimati spettano a Octavia per la valutazione. Riconoscerlo
            # è trasparente; contrassegnarli come errati qui sarebbe un azzardo.
            mark, colour = "…  noted — I'll go over this one with you", C.ACC2

        note = q.get("note") or ""
        self._quiz_note_lbl.setText(mark + (("\n" + note) if note else ""))
        self._quiz_note_lbl.setStyleSheet(f"color: {colour}; background: transparent;")
        self._quiz_note_lbl.show()
        last = self._quiz["i"] >= len(self._quiz["questions"]) - 1
        self._quiz_next_btn.setText("FINISH  →" if last else "NEXT  →")
        self._quiz_next_btn.show()
        self._quiz_next_btn.setFocus()

    def _quiz_next(self):
        if self._quiz is None:
            return

        if self._quiz["i"] >= len(self._quiz["questions"]) - 1:
            self._quiz_finish()

        else:
            self._quiz["i"] += 1
            self._quiz_render()

    def _quiz_finish(self):
        if self._quiz is None:
            return

        topic = self._quiz["topic"]
        results = self._quiz["results"]
        right = sum(1 for r in results if r["correct"] is True)
        unsure = sum(1 for r in results if r["correct"] is None)
        total = len(results)
        self._quiz_panel.hide()
        self._quiz = None
        self.write_log(f"QUIZ: {topic or 'quiz'} — {right}/{total} correct")
        # Restituisce il risultato a Octavia come messaggio, non come ritorno di un tool: la chiamata
        # al tool si è conclusa minuti fa. Questo è lo stesso canale usato da un file trascinato.
        lines = [f"[QUIZ_DONE] topic={topic or 'general'} | "
                 f"auto-marked {right}/{total} correct"
                 + (f", {unsure} still need your marking" if unsure else "")]

        for i, r in enumerate(results, 1):
            state = ("correct" if r["correct"] is True
                     else "wrong" if r["correct"] is False else "NEEDS MARKING")

            lines.append(
                f"{i}. [{r['type']}] {r['question']} | they answered: "
                f"{r['given'] or '(blank)'} | expected: {r['answer']} | {state}")

        lines.append(
            "Mark every question flagged NEEDS MARKING yourself — accept an answer "
            "that means the same thing. Then tell them how they did in their own "
            "language: the score, what they got wrong and why, in a couple of "
            "sentences. Offer another round only if it fits. "
            "Remember something only if it would still matter next week — that they "
            "are working through a subject, or keep missing the same thing. A score "
            "from one session is not worth a memory, and a memory per quiz would "
            "bury the things that are.")

        msg = "\n".join(lines)
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(msg,), daemon=True).start()

    def _build_footer(self) -> QWidget:
        w = HudFooterBar(self)
        lay = QHBoxLayout(w)
        lay.setContentsMargins(14, 1, 4, 0)
        lay.setSpacing(8)

        def _fl(txt, color=C.CYAN_MUTED):
            l = QLabel(txt)
            l.setFont(QFont("Courier New", 7))
            l.setStyleSheet(f"color: {color}; background: transparent; border: none;")
            return l

        lay.addWidget(_fl(
            "[F2] Mini HUD  ·  [F4 / Ctrl+M] Muta  ·  [ESC] Interrompi  ·  [F11] Schermo intero",
            C.CYAN_MUTED,
        ))
        lay.addStretch()
        lay.addWidget(_fl("By Romka", C.CYAN_MUTED))
        # Maniglia di ridimensionamento per finestra Frameless
        self._size_grip = QSizeGrip(w)
        self._size_grip.setFixedSize(16, 16)
        self._size_grip.setStyleSheet("background: transparent;")
        lay.addWidget(self._size_grip, 0, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight)
        return w

    def _on_file_selected(self, path: str):
        self._current_file = path
        p    = Path(path)
        cat  = _file_category(p)
        icon, _ = _FILE_ICONS.get(cat, _FILE_ICONS["unknown"])
        size = _fmt_size(p.stat().st_size)
        self._file_hint.setText(f"{icon}  {p.name}  ·  {size}  ·  Di' a {self._assistant_name} cosa fare con questo file")
        self.write_log(f"FILE: {p.name} ({size}) loaded")
        if self.on_text_command:
            wa_hint = ""
            if p.suffix.lower() in (".zip", ".txt"):
                try:
                    from actions.whatsapp_links import is_whatsapp_export
                    if is_whatsapp_export(p):
                        wa_hint = (
                            " [WHATSAPP_CHAT_DETECTED] This file looks like an exported WhatsApp chat. "
                            "Mention that you can extract, categorize and archive all links inside it "
                            "using the whatsapp_link_archiver tool if the user wants."
                        )
                except Exception:
                    pass

            msg = (
                f"[FILE_UPLOADED] path={path} | name={p.name} | "
                f"type={p.suffix.lstrip('.')} | size={size} | "
                f"Briefly tell the user you can see the file '{p.name}' "
                f"({size}) has been uploaded and ask what they'd like to do with it.{wa_hint}"

            )
            threading.Thread(target=self.on_text_command, args=(msg,), daemon=True).start()


    def _check_autostart(self) -> bool:
        """Restituisce True se l'avvio automatico è attualmente registrato su questo sistema operativo."""
        try:
            if _OS == "Windows":
                import winreg
                key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_READ)

                try:
                    winreg.QueryValueEx(key, "OCTAVIA_AI")
                    return True

                except FileNotFoundError:
                    return False

                finally:
                    winreg.CloseKey(key)

            elif _OS == "Darwin":
                return (Path.home() / "Library" / "LaunchAgents" / "com.octavia.assistant.plist").exists()

            else:
                return (Path.home() / ".config" / "autostart" / "octavia.desktop").exists()

        except Exception:
            return False

    def _toggle_autostart(self):
        currently_on = self._check_autostart()
        try:
            script = str(BASE_DIR / "main.py")
            if _OS == "Windows":
                import winreg
                reg = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_ALL_ACCESS)

                if currently_on:
                    try:
                        winreg.DeleteValue(reg, "OCTAVIA_AI")

                    except FileNotFoundError:
                        pass

                else:
                    pythonw = Path(sys.executable).parent / "pythonw.exe"
                    exe = str(pythonw if pythonw.exists() else sys.executable)
                    winreg.SetValueEx(reg, "OCTAVIA_AI", 0, winreg.REG_SZ,
                                      f'"{exe}" "{script}"')

                winreg.CloseKey(reg)

            elif _OS == "Darwin":
                plist_dir = Path.home() / "Library" / "LaunchAgents"
                plist_dir.mkdir(parents=True, exist_ok=True)
                plist = plist_dir / "com.octavia.assistant.plist"
                if currently_on:
                    plist.unlink(missing_ok=True)

                else:
                    plist.write_text(
                        '<?xml version="1.0" encoding="UTF-8"?>\n'
                        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
                        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                        '<plist version="1.0"><dict>\n'
                        f'  <key>Label</key><string>com.{self._assistant_name.lower()}.assistant</string>\n'
                        '  <key>ProgramArguments</key><array>\n'
                        f'    <string>{sys.executable}</string>\n'
                        f'    <string>{script}</string>\n'
                        '  </array>\n'
                        '  <key>RunAtLoad</key><true/>\n'
                        '</dict></plist>\n'

                    )

            else:
                desk_dir = Path.home() / ".config" / "autostart"
                desk_dir.mkdir(parents=True, exist_ok=True)
                desk = desk_dir / f"{self._assistant_name.lower()}.desktop"
                if currently_on:
                    desk.unlink(missing_ok=True)

                else:
                    desk.write_text(
                        "[Desktop Entry]\n"
                        f"Name={self._assistant_name}\n"
                        f"Exec={sys.executable} {script}\n"
                        "Type=Application\nTerminal=false\n"
                        "X-GNOME-Autostart-enabled=true\n"

                    )

            enabled = not currently_on
            self._update_autostart_btn(enabled)
            self.write_log(
                f"SYS: Avvio automatico {'attivato' if enabled else 'disattivato'}.")

        except Exception as e:
            self.write_log(f"ERR: Avvio automatico fallito — {e}")

    def _update_autostart_btn(self, enabled: bool):
        if not hasattr(self, '_autostart_btn'):
            return

        if enabled:
            self._autostart_btn.setText("◉  AVVIO AUTOMATICO: ON")
            self._autostart_btn.setStyleSheet(f"""

                QPushButton {{

                    background: #001a08; color: {C.GREEN};

                    border: 1px solid {C.GREEN_D}; border-radius: 3px;

                }}

                QPushButton:hover {{ background: #002010; }}

            """)

        else:
            self._autostart_btn.setText("◉  AVVIO AUTOMATICO: OFF")
            self._autostart_btn.setStyleSheet(f"""

                QPushButton {{

                    background: transparent; color: {C.TEXT_DIM};

                    border: 1px solid {C.BORDER}; border-radius: 3px;

                }}

                QPushButton:hover {{ color: {C.TEXT}; border: 1px solid {C.BORDER_B}; }}

            """)

    def _toggle_brief(self):
        from memory.config_manager import get_brief_enabled, save_brief_enabled
        new_val = not get_brief_enabled()
        save_brief_enabled(new_val)
        self._update_brief_btn(new_val)

    def _wake_state(self) -> dict:
        """Stato combinato per i due pulsanti del wake-word. La disponibilità è ora un rapido

        controllo deterministico su disco (vedi core.wake_word.is_ready), quindi non c'è

        nulla da mettere in cache — il pulsante non lampeggia mai su un valore obsoleto."""
        if self.wake_get_state:
            try:
                s = self.wake_get_state()
                return {"ready": bool(s.get("ready") or s.get("installed")),
                        "enabled": bool(s.get("enabled")),
                        "awake": bool(s.get("awake"))}

            except Exception:
                pass

        # Prima che OctaviaEngine abbia collegato il proprio callback (cassetto costruito all'avvio).
        ready, enabled = False, False
        try:
            if callable(self.wake_is_ready):
                ready = self.wake_is_ready()

            else:
                from core.wake_word import is_ready
                ready = is_ready()

            from memory.config_manager import get_wake_word_enabled
            enabled = get_wake_word_enabled()

        except Exception:
            pass

        return {"ready": ready, "enabled": enabled, "awake": True}

    def _refresh_wake_btns(self):
        if not hasattr(self, '_wake_btn'):
            return

        st = self._wake_state()
        _on = f"""

            QPushButton {{ background: #001a08; color: {C.GREEN};

                border: 1px solid {C.GREEN_D}; border-radius: 3px;

                text-align: left; padding: 0 8px; }}

            QPushButton:hover {{ background: #002010; }}"""

        _off = f"""

            QPushButton {{ background: transparent; color: {C.TEXT_DIM};

                border: 1px solid {C.BORDER}; border-radius: 3px;

                text-align: left; padding: 0 8px; }}

            QPushButton:hover {{ color: {C.TEXT}; border: 1px solid {C.BORDER_B}; }}"""

        self._wake_btn.setEnabled(True)
        if not st["ready"]:
            self._wake_btn.setText("⬇  PAROLA CHIAVE: SCARICA")
            self._wake_btn.setStyleSheet(_off)
            self._wake_sleep_btn.hide()

        elif st["enabled"]:
            self._wake_btn.setText("🎙  PAROLA CHIAVE: ATTIVA")
            self._wake_btn.setStyleSheet(_on)
            self._wake_sleep_btn.show()
            self._wake_sleep_btn.setText("😴  STANDBY" if st["awake"] else "🔔  RISVEGLIA")
            self._wake_sleep_btn.setStyleSheet(_off)

        else:
            self._wake_btn.setText("🎙  PAROLA CHIAVE: OFF")
            self._wake_btn.setStyleSheet(_off)
            self._wake_sleep_btn.hide()

    def _refresh_talk_btns(self):
        """Ridisegna la riga push-to-talk in base all'impostazione salvata."""
        if not hasattr(self, "_ptt_btn"):
            return

        from core.hotkey import chord_label
        from memory.config_manager import get_push_to_talk_enabled
        _on = f"""

            QPushButton {{ background: #001a08; color: {C.GREEN};

                border: 1px solid {C.GREEN_D}; border-radius: 3px;

                text-align: left; padding: 0 8px; }}

            QPushButton:hover {{ background: #002010; }}"""

        _off = f"""

            QPushButton {{ background: transparent; color: {C.TEXT_DIM};

                border: 1px solid {C.BORDER}; border-radius: 3px;

                text-align: left; padding: 0 8px; }}

            QPushButton:hover {{ color: {C.TEXT}; border: 1px solid {C.BORDER_B}; }}"""

        ptt = get_push_to_talk_enabled()
        self._ptt_btn.setText(f"🎚  PREMI PER PARLARE: {chord_label()}" if ptt
                              else "🎚  PREMI PER PARLARE: OFF")

        self._ptt_btn.setStyleSheet(_on if ptt else _off)
        self._ptt_btn.setToolTip(
            "Il microfono rimane chiuso finché non tieni premuto il tasto." if ptt
            else "Tieni premuto un tasto per parlare invece di lasciare il microfono sempre aperto.")

    def _toggle_wake_word(self):
        st = self._wake_state()
        if not st["ready"]:
            # Prima volta: scarica openwakeword + modello in un thread worker.
            self._wake_btn.setText("⬇  DOWNLOADING… (one-time)")
            self._wake_btn.setEnabled(False)

            def _work():
                try:
                    if callable(self.on_wake_install):
                        ok, msg = self.on_wake_install()

                    else:
                        from core.wake_word import install_and_download
                        ok, msg = install_and_download(
                            logger=lambda m: self._log_sig.emit(f"SYS: {m}"))

                except Exception as e:
                    ok, msg = False, str(e)

                if ok and self.on_wake_toggle:
                    try:
                        self.on_wake_toggle(True)   # abilita automaticamente dopo un download completato con successo

                    except Exception:
                        pass

                self._wake_dl_sig.emit(ok, msg)

            threading.Thread(target=_work, daemon=True, name="wake-install").start()
            return

        # Già scaricato → commuta semplicemente abilitato/disabilitato tramite OctaviaEngine.
        if self.on_wake_toggle:
            try:
                self.on_wake_toggle(not st["enabled"])

            except Exception:
                pass

        self._refresh_wake_btns()

    def _on_wake_install_done(self, ok: bool, msg: str):
        self._log_sig.emit(f"SYS: {'Wake word ready.' if ok else 'Wake word setup failed: ' + msg}")
        self._refresh_wake_btns()

    def _tap_wake_manual(self):
        if self.on_wake_manual:
            try:
                self.on_wake_manual()

            except Exception:
                pass

        self._refresh_wake_btns()

    def _update_brief_btn(self, enabled: bool):
        if not hasattr(self, '_brief_btn'):
            return

        if enabled:
            self._brief_btn.setText("☀  SALUTO ALL'AVVIO: ON")
            self._brief_btn.setStyleSheet(f"""

                QPushButton {{

                    background: #001a08; color: {C.GREEN};

                    border: 1px solid {C.GREEN_D}; border-radius: 3px;

                    text-align: left; padding: 0 8px;

                }}

                QPushButton:hover {{ background: #002010; }}

            """)

        else:
            self._brief_btn.setText("☀  SALUTO ALL'AVVIO: OFF")
            self._brief_btn.setStyleSheet(f"""

                QPushButton {{

                    background: transparent; color: {C.TEXT_DIM};

                    border: 1px solid {C.BORDER}; border-radius: 3px;

                    text-align: left; padding: 0 8px;

                }}

                QPushButton:hover {{ color: {C.TEXT}; border: 1px solid {C.BORDER_B}; }}

            """)












    def _send(self):
        if getattr(self, "_sending_lock", False):
            return

        txt = self._input.text().strip()
        if not txt: return
        # Controllo richiesta esplicita su S.T.R.A.T.O.S.
        from memory.stratos_tracker import is_asking_about_stratos, get_stratos_explanation
        if is_asking_about_stratos(txt):
            self._input.clear()
            self.write_log(f"You: {txt}")
            expl = get_stratos_explanation()
            self.write_log(f"Octavia [S.T.R.A.T.O.S.]: {expl}")
            from edge_voice_manager import OctaviaVoice
            OctaviaVoice.speak(expl)
            return

        cmd_l = txt.lower().strip()
        chess_triggers = (
            "stratos", "s.t.r.a.t.o.s.", "/stratos", "scacchi", "/scacchi", "scacchiera",
            "apri scacchi", "gioca a scacchi", "avvia scacchi", "mostra scacchi",
            "attiva stratos", "apri stratos", "avvia stratos", "modalità stratos",
            "modalita stratos", "chess", "/chess", "zone chess", "gioca", "partita a scacchi"
        )
        if any(cmd_l == trig for trig in chess_triggers) or (
            ("scacchi" in cmd_l or "stratos" in cmd_l or "scacchiera" in cmd_l)
            and any(v in cmd_l for v in ("apri", "avvia", "gioca", "attiva", "mostra", "inizia"))
        ):
            self._input.clear()
            self.show_chess()
            return

        if any(cmd_l == trig for trig in ("chiudi scacchi", "chiudi stratos", "esci da stratos", "stop scacchi", "nascondi scacchi")):
            self._input.clear()
            self.hide_chess()
            return

        if any(cmd_l == trig for trig in ("chiudi schede", "chiudi contatti", "nascondi schede", "nascondi contatti", "/chiudi_schede", "/chiudi_contatti")):
            self._input.clear()
            self.write_log(f"Tu: {txt}")
            if getattr(self, "_contact_hud_window", None) is not None:
                try:
                    self._contact_hud_window.close()
                except Exception:
                    pass
            self.write_log("SYS: Pannello schede contatto chiuso.")
            return

        if any(cmd_l == trig for trig in ("/cenerentola", "apri cenerentola", "mostra cenerentola", "apri protocollo cenerentola", "mostra protocollo cenerentola")):
            self._input.clear()
            self.write_log(f"Tu: {txt}")
            self.show_cenerentola_widget()
            return

        if any(cmd_l == trig for trig in ("chiudi cenerentola", "nascondi cenerentola", "/chiudi_cenerentola")):
            self._input.clear()
            self.write_log(f"Tu: {txt}")
            self.hide_cenerentola_widget()
            return

        # Intercetta tutti i comandi di visualizzazione, elenco e creazione schede del Vault
        if self.process_vault_command(txt):
            self._input.clear()
            self.write_log(f"Tu: {txt}")
            return

        if not txt: return
        self._sending_lock = True
        self._input.clear()
        self.write_log(f"You: {txt}")
        if self.on_text_command:

            def _worker():
                try:
                    self.on_text_command(txt)

                finally:
                    self._sending_lock = False

            threading.Thread(target=_worker, daemon=True).start()

        else:
            self._sending_lock = False

    def show_cenerentola_widget(self) -> None:
        """Apre o porta in primo piano il pannello HUD del Protocollo Cenerentola (thread-safe)."""
        if threading.current_thread() is not threading.main_thread():
            QTimer.singleShot(0, self.show_cenerentola_widget)
            return
        from ui_components.cenerentola_widget import CenerentolaWidget

        win = getattr(self, "_cenerentola_window", None)
        if win is None:
            win = CenerentolaWidget(on_log=self.write_log)
            self._cenerentola_window = win
        else:
            win.reload_config()
        win.show()
        win.raise_()
        win.activateWindow()

    def hide_cenerentola_widget(self) -> None:
        """Chiude il pannello HUD del Protocollo Cenerentola se aperto (thread-safe)."""
        if threading.current_thread() is not threading.main_thread():
            QTimer.singleShot(0, self.hide_cenerentola_widget)
            return
        win = getattr(self, "_cenerentola_window", None)
        if win is not None:
            try:
                win.close()
            except Exception:
                pass
            self.write_log("SYS: Pannello Protocollo Cenerentola chiuso.")


















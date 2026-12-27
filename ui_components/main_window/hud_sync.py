"""
ui_components/main_window/hud_sync.py — Mixin di sincronizzazione tra i segnali del core
e l'interfaccia HUD (Quantum Core, audio, temi dinamici, Pomodoro, Music HUD, S.T.R.A.T.O.S.).
"""
from __future__ import annotations
from ui_components.main_window._shared import *  # noqa: F401, F403

class HudSyncMixin:
    """Sincronizzazione thread-safe di stato, audio, temi, Pomodoro, Music e S.T.R.A.T.O.S."""

    def write_log(self, text: str, channel: str | None = None, category: str | None = None) -> None:
        """Smista un messaggio nel canale Dialogo o Notifiche in modo thread-safe tramite segnali Qt."""
        if channel == "notification" and hasattr(self, "_notif_sig"):
            self._notif_sig.emit(str(text), str(category or "SYSTEM"))
            return
        self._log_sig.emit(str(text))

    def push_notification(self, text: str, category: str = "SYSTEM") -> None:
        """Invia esplicitamente una card al feed Notifiche senza toccare il Dialogo."""
        if hasattr(self, "_notif_sig"):
            self._notif_sig.emit(str(text), str(category or "SYSTEM"))
        else:
            self._log_sig.emit(f"SYS: {text}")

    def _on_chat_visibility_persisted(self, visible: bool) -> None:
        """Salva nelle preferenze UI lo stato di visibilità della chat di dialogo."""
        try:
            from memory.config_manager import save_chat_visible
            save_chat_visible(bool(visible))
        except Exception as e:
            logger.debug("Salvataggio preferenza chat_visible saltato: %s", e)

    def _apply_toggle_chat_visibility(self, visible: object = None, animate: bool = True) -> bool:
        panel = getattr(self, "_channel_panel", None)
        if panel is None:
            return True
        if visible is None:
            return panel.toggle_chat_visibility(animate=animate)
        panel.set_chat_visible(bool(visible), animate=animate)
        return panel.is_chat_visible

    def toggle_chat_visibility(self, visible: bool | None = None, animate: bool = True) -> bool:
        """Mostra o nasconde la cronologia della chat di dialogo in modo thread-safe salvando la preferenza."""
        if threading.current_thread() is not threading.main_thread() and hasattr(self, "_toggle_chat_sig"):
            self._toggle_chat_sig.emit(visible)
            panel = getattr(self, "_channel_panel", None)
            if visible is not None:
                return bool(visible)
            return not bool(getattr(panel, "is_chat_visible", True))
        return self._apply_toggle_chat_visibility(visible=visible, animate=animate)

    def _update_metrics(self):
        if not self.isVisible() or self.isMinimized():
            return

        cpu = 0.0
        mem = 0.0
        try:
            snap = _metrics.snapshot()

        except Exception:
            snap = {}

        cpu = float(snap.get("cpu", 0.0) or 0.0)
        mem = float(snap.get("mem", 0.0) or 0.0)
        gpu = float(snap.get("gpu", -1.0) if snap.get("gpu") is not None else -1.0)
        gpu_temp = float(snap.get("gpu_temp", -1.0) if snap.get("gpu_temp") is not None else -1.0)
        gpu_freq = float(snap.get("gpu_freq", -1.0) if snap.get("gpu_freq") is not None else -1.0)
        gpu_freq_max = float(snap.get("gpu_freq_max", -1.0) if snap.get("gpu_freq_max") is not None else -1.0)
        cpu_freq = float(snap.get("cpu_freq", -1.0) if snap.get("cpu_freq") is not None else -1.0)
        cpu_freq_max = float(snap.get("cpu_freq_max", -1.0) if snap.get("cpu_freq_max") is not None else -1.0)
        tmp = float(snap.get("tmp", -1.0) if snap.get("tmp") is not None else -1.0)

        # Gauge GPU (temperatura °C prioritaria via NVML, fallback carico %)
        try:
            if gpu_temp >= 0:
                self._gauge_gpu.set_range(25.0, 95.0)
                self._gauge_gpu.set_value(gpu_temp, unit="°C")
                tip_gpu = f"GPU: {gpu_temp:.0f}°C"
                if gpu >= 0:
                    tip_gpu += f" · Carico {gpu:.0f}%"
                if gpu_freq > 0:
                    tip_gpu += f" · {gpu_freq:.0f} MHz"
                self._gauge_gpu.setToolTip(tip_gpu)
            elif gpu >= 0:
                self._gauge_gpu.set_range(0.0, 100.0)
                self._gauge_gpu.set_value(gpu, unit="%")
                self._gauge_gpu.setToolTip(f"GPU: Carico {gpu:.0f}%")
            else:
                self._gauge_gpu.set_value(None, unit="°C")
                self._gauge_gpu.setToolTip("GPU: sensore non disponibile")
        except Exception:
            pass

        # Gauge CPU (temperatura °C se esposta dal sensore, fallback carico %)
        try:
            if tmp >= 0:
                self._gauge_cpu.set_range(25.0, 95.0)
                self._gauge_cpu.set_value(tmp, unit="°C")
                tip_cpu = f"CPU: {tmp:.0f}°C · Carico {cpu:.0f}%"
                if cpu_freq > 0:
                    tip_cpu += f" · {cpu_freq:.0f} MHz"
                self._gauge_cpu.setToolTip(tip_cpu)
            else:
                self._gauge_cpu.set_range(0.0, 100.0)
                self._gauge_cpu.set_value(cpu, unit="%")
                tip_cpu = f"CPU: Carico {cpu:.0f}%"
                if cpu_freq > 0:
                    tip_cpu += f" · {cpu_freq:.0f} MHz"
                self._gauge_cpu.setToolTip(tip_cpu)
        except Exception:
            pass

        # Gauge Sistema (utilizzo RAM / risorse di sistema in %)
        try:
            self._gauge_sys.set_range(0.0, 100.0)
            self._gauge_sys.set_value(mem, unit="%")
            self._gauge_sys.setToolTip(f"Sistema (RAM): {mem:.0f}%")
        except Exception:
            pass

        # Gauge Frequenza (variante ampia GPU | CPU in MHz + percentuale carico)
        try:
            src = self._gauge_freq.active_source
            if src == "GPU" and (gpu_freq > 0 or gpu >= 0):
                val_mhz = gpu_freq if gpu_freq > 0 else None
                pct_str = f"{gpu:.0f}%" if gpu >= 0 else "--%"
                if gpu >= 0 and gpu_freq > 0 and gpu_freq_max > 0:
                    prog = max(gpu / 100.0, min(1.0, gpu_freq / gpu_freq_max))
                elif gpu >= 0:
                    prog = gpu / 100.0
                elif gpu_freq > 0 and gpu_freq_max > 0:
                    prog = gpu_freq / gpu_freq_max
                else:
                    prog = 0.0
                self._gauge_freq.set_value(
                    val_mhz,
                    unit="MHz",
                    secondary_text=pct_str,
                    progress=prog,
                )
                self._gauge_freq.setToolTip(
                    f"Frequenza GPU: {gpu_freq:.0f} MHz · Carico {pct_str}\nClicca per passare a CPU"
                    if gpu_freq > 0 else "Frequenza GPU non disponibile\nClicca per passare a CPU"
                )
            else:
                if src == "GPU" and gpu_freq <= 0 and gpu < 0:
                    self._gauge_freq.set_active_source("CPU")
                val_mhz = cpu_freq if cpu_freq > 0 else None
                pct_str = f"{cpu:.0f}%"
                prog = max(0.0, min(1.0, cpu / 100.0))
                self._gauge_freq.set_value(
                    val_mhz,
                    unit="MHz",
                    secondary_text=pct_str,
                    progress=prog,
                )
                max_note = f" / {cpu_freq_max:.0f} MHz" if cpu_freq_max > 0 else ""
                self._gauge_freq.setToolTip(
                    f"Frequenza CPU: {cpu_freq:.0f}{max_note} · Carico {pct_str}\nClicca per passare a GPU"
                    if cpu_freq > 0 else f"CPU: Carico {pct_str}\nClicca per passare a GPU"
                )
        except Exception:
            pass

        # RETE (scheda compatta)
        try:
            net = float(snap.get("net", 0.0) or 0.0)
            if net < 1.0:
                net_str = f"NET {net*1024:.0f}KB"
            else:
                net_str = f"NET {net:.1f}MB"
            if hasattr(self, "_net_lbl"):
                self._net_lbl.setText(net_str)
        except Exception:
            pass

        # TEMPO DI ATTIVITÀ
        try:
            up = snap.get("uptime")
            if not up or up == "--:--":
                if _OS == "Windows":
                    import ctypes
                    s = ctypes.windll.kernel32.GetTickCount64() // 1000
                    up = f"{int(s // 3600):02d}:{int((s % 3600) // 60):02d}"

                else:
                    el = time.time() - psutil.boot_time()
                    up = f"{int(el // 3600):02d}:{int((el % 3600) // 60):02d}"

            self._uptime_lbl.setText(f"UP {up}")

        except Exception:
            pass

        # PROCESSI
        try:
            p_cnt = snap.get("procs")
            if not p_cnt:
                p_cnt = len(psutil.pids())

            self._proc_lbl.setText(f"PR {p_cnt}")

        except Exception:
            pass

        # Temi dinamici: Allarmi di sistema (CPU/RAM critica) e Modalità Oraria (Stile JARVIS)
        try:
            self._handle_dynamic_theme(cpu, mem)
        except Exception:
            pass

    def _handle_dynamic_theme(self, cpu: float, mem: float):
        """Gestisce i cambi di tema dinamici per allarmi hardware e ciclo orario giorno/notte (JARVIS)."""
        from memory.config_manager import get_visual_settings
        fx_cfg = get_visual_settings()
        sys_alerts_on = fx_cfg.get("theme_sys_alerts", True)
        time_mode_on = fx_cfg.get("theme_time_mode", False)
        user_color = getattr(self, "_user_ui_color", None)
        if not user_color:
            from memory.config_manager import load_api_keys
            user_color = (load_api_keys().get("ui_color") or DEFAULT_UI_COLOR).strip().lower()
            self._user_ui_color = user_color

        hour = time.localtime().tm_hour
        is_night = (hour >= 18 or hour < 6)
        if time_mode_on:
            normal_target = "#ff7700" if is_night else "#00d4ff"
        else:
            normal_target = user_color

        # CPU > 85% o RAM critica (>= 90%)
        is_critical = sys_alerts_on and (cpu > 85.0 or mem >= 90.0)
        target_color = "#ff3300" if is_critical else normal_target
        current_applied = getattr(self, "_active_theme_color", None)
        if current_applied != target_color:
            old_palette = current_palette()
            if apply_ui_accent(target_color):
                self._active_theme_color = target_color
                retheme_all_widgets(old_palette, current_palette())
                if hasattr(self, "hud"):
                    self.hud.update()
                if hasattr(self, "_compact_hud") and self._compact_hud:
                    self._compact_hud.update()

    def show_timer_widget(self, hours: int = 0, minutes: int = 0, seconds: int = 0, stopwatch: bool = False) -> None:
        """Mostra il widget timer JARVIS al centro dell'HUD (indice 4 dello stack)."""
        if hasattr(self, "core_widget"):
            if stopwatch:
                self.core_widget.start_stopwatch()
            else:
                self.core_widget.start_countdown(hours, minutes, seconds)
        if hasattr(self, "_hud_cam_stack"):
            self._hud_cam_stack.setCurrentIndex(4)

    def hide_timer_widget(self) -> None:
        """Arresta il timer e restituisce il centro dell'HUD al Quantum Core."""
        if hasattr(self, "core_widget"):
            self.core_widget.stop_timer()
        if hasattr(self, "_hud_cam_stack"):
            self._hud_cam_stack.setCurrentIndex(0)

    def _on_timer_widget_expired(self) -> None:
        """Callback invocato alla scadenza del timer."""
        self.write_log("SYS: Timer di studio terminato!")
        if not getattr(self.core_widget, "voice_enabled", False):
            if hasattr(self, "request_say") and callable(self.request_say):
                self.request_say("Romano, il conteggio del timer è terminato.")

    def toggle_study_visual(self, active: bool, mode: str = "light"):
        """Attiva o disattiva la visualizzazione della modalità studio e del Pomodoro Ottagonale."""
        self.is_study_mode = active
        if active:
            self._pre_study_bg_style = getattr(self, "_bg_style", "transparent")
            # Avvia l'engine di studio Pomodoro se non è già attivo
            if hasattr(self, "pomodoro_engine") and getattr(self.pomodoro_engine, "state", "IDLE") == "IDLE":
                self.pomodoro_engine.start(mode)
            else:
                if hasattr(self, "core_visualizer") and hasattr(self.core_visualizer, "set_active_display"):
                    self.core_visualizer.set_active_display("timer")
            if hasattr(self, "pomodoro_sidebar"):
                self.pomodoro_sidebar.show()
            if hasattr(self, "_hud_cam_stack"):
                self._hud_cam_stack.setCurrentIndex(0)
        else:
            # Ripristina il nucleo energetico standard
            if hasattr(self, "pomodoro_engine") and getattr(self.pomodoro_engine, "state", "IDLE") != "IDLE":
                self.pomodoro_engine.stop()
            else:
                if hasattr(self, "core_visualizer") and hasattr(self.core_visualizer, "set_active_display"):
                    self.core_visualizer.set_active_display("core")
            if hasattr(self, "pomodoro_sidebar"):
                self.pomodoro_sidebar.update_info("IDLE", "light", getattr(getattr(self, "pomodoro_engine", None), "cycles_completed", 0))
                self.pomodoro_sidebar.show()
            if hasattr(self, "_hud_cam_stack"):
                self._hud_cam_stack.setCurrentIndex(0)
            orig_style = getattr(self, "_pre_study_bg_style", getattr(self, "_bg_style", "transparent"))
            if hasattr(self, "_apply_bg_style"):
                self._apply_bg_style(orig_style)

        # Forza il refresh immediato del widget grafico
        self.update()

    def exit_study_mode(self):
        """Arresta la modalità studio, spegne il timer e ripristina fedelmente lo stile di sfondo originale dell'HUD."""
        if hasattr(self, "pomodoro_engine"):
            self.pomodoro_engine.stop()
        if hasattr(self, "core_widget"):
            self.core_widget.stop_timer()

        self.is_study_mode = False
        # Ripristina il nucleo energetico e nasconde la barra laterale
        self.toggle_study_visual(False)
        # Chiude eventuali pannelli di briefing/quiz aperti dallo studio
        if hasattr(self, "_content_panel"):
            self._content_panel.hide()
        if hasattr(self, "_hide_quiz"):
            self._hide_quiz()
        elif hasattr(self, "_quiz_panel"):
            self._quiz_panel.hide()
        if hasattr(self, "_center_split"):
            self._center_split.setSizes([self._center_split.height(), 0, 0])

        if hasattr(self, "_hud_cam_stack"):
            self._hud_cam_stack.setCurrentIndex(0)

        # Ripristina fedelmente lo stile di sfondo originale pre-attivazione
        from memory.config_manager import get_bg_style
        orig_style = getattr(self, "_pre_study_bg_style", getattr(self, "_bg_style", get_bg_style()))
        if hasattr(self, "_apply_bg_style"):
            self._apply_bg_style(orig_style)
        elif hasattr(self, "hud") and self.hud:
            self.hud.update()

        self.update()
        self.write_log("SYS: Modalità studio disattivata. HUD ripristinato allo stato nominale.")

    def show_pomodoro(self, mode: str = "light", duration_minutes: int | None = None) -> None:
        """Mostra il widget Pomodoro al centro dell'HUD (thread-safe) e avvia la sessione."""
        if threading.current_thread() is not threading.main_thread():
            QTimer.singleShot(0, lambda m=mode, d=duration_minutes: self.show_pomodoro(m, d))
            return
        from ui_components.pomodoro_widget import PomodoroPhase
        self._pre_study_bg_style = getattr(self, "_bg_style", "transparent")
        # 1. Mantiene l'HUD principale (Indice 0) per mostrare la trasformazione nativa del Quantum Core
        if hasattr(self, "_hud_cam_stack"):
            self._hud_cam_stack.setCurrentIndex(0)

        if duration_minutes is not None:
            mins = max(1, min(180, int(duration_minutes)))
        else:
            mins = 25 if mode == "light" else 45
        tot = mins * 60
        if hasattr(self, "hud") and hasattr(self.hud, "set_pomodoro_data"):
            self.hud.set_pomodoro_data(True, "FOCUS", mode, tot, tot)

        if hasattr(self, "pomodoro_widget") and hasattr(self.pomodoro_widget, "start_session"):
            self.pomodoro_widget.start_session(PomodoroPhase.FOCUS, custom_minutes=mins)

        if hasattr(self, "pomodoro_engine"):
            try:
                self.pomodoro_engine.start(mode, duration_minutes=duration_minutes)
            except TypeError:
                self.pomodoro_engine.start(mode)

        if hasattr(self, "pomodoro_sidebar"):
            self.pomodoro_sidebar.update_info("FOCUS", mode, getattr(getattr(self, "pomodoro_widget", None), "cycle_count", 0))

        self.is_study_mode = True
        self.write_log(f"SYS: Sessione di studio ({mode.upper()}) avviata: nucleo centrale -> timer ottagonale.")

    def hide_pomodoro(self) -> None:
        """Arresta il Pomodoro (thread-safe) e restituisce il centro dell'HUD all'avatar ripristinando il nucleo normale."""
        if threading.current_thread() is not threading.main_thread():
            QTimer.singleShot(0, self.hide_pomodoro)
            return
        if hasattr(self, "pomodoro_widget") and hasattr(self.pomodoro_widget, "reset_current"):
            self.pomodoro_widget.reset_current()
        if hasattr(self, "pomodoro_engine"):
            self.pomodoro_engine.stop()
        if hasattr(self, "_content_panel"):
            self._content_panel.hide()
        if hasattr(self, "_hide_quiz"):
            self._hide_quiz()
        elif hasattr(self, "_quiz_panel"):
            self._quiz_panel.hide()

        # Resetta lo stato del Pomodoro sul canvas dell'HUD
        if hasattr(self, "hud") and hasattr(self.hud, "set_pomodoro_data"):
            self.hud.set_pomodoro_data(False, "IDLE", "light", 0, 1)

        # Torna al nucleo normale (Indice 0 dello stack centrale)
        if hasattr(self, "_hud_cam_stack"):
            self._hud_cam_stack.setCurrentIndex(0)

        if hasattr(self, "pomodoro_sidebar"):
            self.pomodoro_sidebar.update_info("IDLE", "light", getattr(getattr(self, "pomodoro_engine", None), "cycles_completed", 0))
            self.pomodoro_sidebar.show()

        self.is_study_mode = False
        from memory.config_manager import get_bg_style
        orig_style = getattr(self, "_pre_study_bg_style", getattr(self, "_bg_style", get_bg_style()))
        if hasattr(self, "_apply_bg_style"):
            self._apply_bg_style(orig_style)
        elif hasattr(self, "hud") and self.hud:
            self.hud.update()
        self.update()
        self.write_log("SYS: Sessione Z.O.N.E. terminata. Ritorno al nucleo principale.")

    def show_chess(self, voice_announce: bool = True) -> None:
        """
        Attiva la modalità S.T.R.A.T.O.S. in modo thread-safe e reattivo.
        Apre immediatamente la visuale HUD, la scacchiera e i pannelli laterali,
        riproducendo l'annuncio vocale in background senza bloccare l'interfaccia.
        """
        if threading.current_thread() is not threading.main_thread():
            self._stratos_show_sig.emit(voice_announce)
            return

        if self.is_stratos_active():
            return

        chosen_phrase = None
        if voice_announce:
            try:
                from ui_components.stratos_chess import get_stratos_opening_phrase
                user_name = getattr(self, "user_name", "Romano")
                chosen_phrase = get_stratos_opening_phrase(user_name=user_name, silence_prob=0.45)
            except Exception:
                chosen_phrase = None

        self._opening_phrase = chosen_phrase
        self._opening_chess = False
        if chosen_phrase:
            self.write_log(f"SYS: Avvio protocollo S.T.R.A.T.O.S. con commento iniziale...")
        else:
            self.write_log("SYS: Avvio protocollo S.T.R.A.T.O.S. (silenzio operativo attivo)...")

        # Apertura immediata della grafica e interattività per l'utente
        self._do_open_chess_visuals()
        # Riproduzione vocale asincrona in background
        if chosen_phrase:
            try:
                from edge_voice_manager import OctaviaVoice
                vm = OctaviaVoice.get_instance()
                vm.stop()
                vm.speak(chosen_phrase)
            except Exception:
                pass

    def _do_open_chess_visuals(self) -> None:
        """Esegue l'effettiva apertura visiva e il caricamento del modulo scacchistico nell'HUD."""
        self._opening_chess = False
        opening_phrase = getattr(self, "_opening_phrase", None)
        self._opening_phrase = None
        # 0. Abbassa e nasconde il widget musicale per evitare sovrapposizioni z-order
        if hasattr(self, "music_widget") and self.music_widget:
            self.music_widget.hide()
            self.music_widget.lower()
            try:
                self.music_widget.clearMask()
            except Exception:
                pass

        # 1. Switch HUD centrale su S.T.R.A.T.O.S. con elevazione z-order e refresh geometria
        if hasattr(self, "_hud_cam_stack") and hasattr(self, "stratos_hud_widget") and self.stratos_hud_widget:
            idx = self._hud_cam_stack.indexOf(self.stratos_hud_widget)
            if idx >= 0:
                self._hud_cam_stack.setCurrentIndex(idx)
            self.stratos_hud_widget.clearMask()
            self.stratos_hud_widget.show()
            self.stratos_hud_widget.raise_()
            self.stratos_hud_widget.setGeometry(self._hud_cam_stack.rect())
            self.stratos_hud_widget.update()
            if hasattr(self.stratos_hud_widget, "board_widget") and self.stratos_hud_widget.board_widget:
                self.stratos_hud_widget.board_widget.show()
                self.stratos_hud_widget.board_widget.raise_()
                self.stratos_hud_widget.board_widget.setGeometry(self.stratos_hud_widget.rect())
                self.stratos_hud_widget.board_widget.update()
                self.stratos_hud_widget.board_widget.interactive = True

        # 2. Mostra riquadro Regole & Suggerimenti sotto il registro attività
        if hasattr(self, "stratos_side_widget") and self.stratos_side_widget:
            self.stratos_side_widget.setVisible(True)
            self.stratos_side_widget.show()
            self.stratos_side_widget.raise_()
            self.stratos_side_widget.refresh_stats()
            self.stratos_side_widget.update()

        # 3. Avvia o sincronizza la partita e il pannello di stato sotto Z.O.N.E.
        if hasattr(self, "stratos_hud_widget") and self.stratos_hud_widget:
            if not getattr(self.stratos_hud_widget, "_game_active", False):
                self.stratos_hud_widget.new_game(speak_intro=False, opening_phrase=opening_phrase)
            elif opening_phrase:
                self.stratos_hud_widget.lbl_comment.setText(f"« {opening_phrase} »")
            elif hasattr(self, "stratos_status_panel") and self.stratos_status_panel:
                board = getattr(self.stratos_hud_widget.board_widget, "board", None)
                if board:
                    import chess
                    is_user = (board.turn == chess.WHITE)
                    self.stratos_status_panel.update_game_state(board, True, is_user, False, board.is_check(), "")

        if hasattr(self, "stratos_status_panel") and self.stratos_status_panel:
            self.stratos_status_panel.set_game_active(True)
            self.stratos_status_panel.setVisible(True)
            self.stratos_status_panel.show()
            self.stratos_status_panel.raise_()
            self.stratos_status_panel.update()

        # 4. Assicura che _center_split assegni spazio all'HUD se parzialmente compresso
        if hasattr(self, "_center_split") and self._center_split:
            total_h = self._center_split.height()
            if total_h > 200:
                sizes = self._center_split.sizes()
                if len(sizes) >= 3 and sizes[0] < 120:
                    self._center_split.setSizes([max(total_h - 220, 150), 0, 0])

        if hasattr(self, "_chess_btn") and self._chess_btn:
            self._chess_btn.setStyleSheet(f"""
                QPushButton {{
                    background: {C.PRI_GHO}; color: {C.PRI};
                    border: 1px solid {C.PRI}; border-radius: 4px;
                }}
            """)

        self.write_log("SYS: Modalità S.T.R.A.T.O.S. attivata nell'HUD centrale.")

    def hide_chess(self) -> None:
        """Disattiva la modalità S.T.R.A.T.O.S. e ripristina la visualizzazione standard dell'HUD."""
        if threading.current_thread() is not threading.main_thread():
            self._stratos_hide_sig.emit()
            return

        self._opening_chess = False
        self._was_stratos_active = False
        # 1. Ripristina l'HUD principale (Indice 0)
        if hasattr(self, "_hud_cam_stack"):
            self._hud_cam_stack.setCurrentIndex(0)
            if hasattr(self, "hud") and self.hud:
                self.hud.show()
                self.hud.raise_()
                self.hud.update()

        # 2. Nasconde le schede Regole & Suggerimenti
        if hasattr(self, "stratos_side_widget") and self.stratos_side_widget:
            self.stratos_side_widget.setVisible(False)
            self.stratos_side_widget.hide()

        # 3. Nasconde il riquadro di stato sotto Z.O.N.E.
        if hasattr(self, "stratos_status_panel") and self.stratos_status_panel:
            self.stratos_status_panel.set_game_active(False)
            self.stratos_status_panel.setVisible(False)
            self.stratos_status_panel.hide()

        if hasattr(self, "_chess_btn") and self._chess_btn:
            self._chess_btn.setStyleSheet(f"""
                QPushButton {{
                    background: transparent; color: {C.TEXT_DIM};
                    border: 1px solid {C.BORDER}; border-radius: 4px;
                }}
                QPushButton:hover {{ color: {C.PRI}; border-color: {C.PRI_DIM}; background: {C.PRI_GHO}; }}
            """)

    def _on_music_track_signal(self, track: dict) -> None:
        self.show_music_hud(track)

    def _on_music_state_signal(self, state: str, track: object) -> None:
        if hasattr(self, "music_widget") and self.music_widget:
            self.music_widget.set_playback_state(state)
            if state == "PLAYING" and track and isinstance(track, dict):
                self.show_music_hud(track)

    def _on_music_pos_signal(self, pos: float, dur: float) -> None:
        if hasattr(self, "music_widget") and self.music_widget and self.music_widget.isVisible():
            self.music_widget.update_position(pos, dur)

    def show_music_hud(self, track: dict = None) -> None:
        """Mostra il widget musicale centrale nell'HUD sul thread principale della GUI in modo thread-safe."""
        if threading.current_thread() is not threading.main_thread():
            self._music_show_hud_sig.emit(track or {})
            return
        self._do_show_music_hud(track)

    def _do_show_music_hud(self, track: dict = None) -> None:
        if not hasattr(self, "music_widget") or not self.music_widget:
            return
        if track:
            self.music_widget.update_track(track)
        self.music_widget.show()
        self.music_widget.raise_()
        self.music_widget.update()
        if track:
            t = track.get("title", "")
            a = track.get("artist", "")
            if hasattr(self, "write_log"):
                self.write_log(f"MUSIC: Mini-widget HUD attivo per '{t}' - {a}")

    def hide_music_hud(self) -> None:
        """Nasconde il mini-widget musicale senza interrompere la riproduzione in modo thread-safe."""
        if threading.current_thread() is not threading.main_thread():
            self._music_hide_hud_sig.emit()
            return
        self._do_hide_music_hud()

    def _do_hide_music_hud(self) -> None:
        if hasattr(self, "music_widget") and self.music_widget:
            self.music_widget.hide()
        if hasattr(self, "write_log"):
            self.write_log("SYS: Mini-widget HUD musicale nascosto.")

    def toggle_chess(self) -> None:
        """Alterna la visibilità della modalità S.T.R.A.T.O.S."""
        if threading.current_thread() is not threading.main_thread():
            self._stratos_toggle_sig.emit()
            return

        if self.is_stratos_active():
            self.hide_chess()
        else:
            self.show_chess()

    def analyze_last_chess_game(self) -> None:
        """Apre S.T.R.A.T.O.S. (se chiuso) e avvia la revisione post-partita dell'ultimo PGN."""
        if threading.current_thread() is not threading.main_thread():
            self._stratos_analyze_sig.emit()
            return

        if not self.is_stratos_active():
            self.show_chess(voice_announce=False)
        if hasattr(self, "stratos_hud_widget") and self.stratos_hud_widget:
            self.stratos_hud_widget.analyze_last_game(speak=True, auto_step_ms=7500)

    def start_chess_blunder_puzzle(self) -> None:
        """Apre S.T.R.A.T.O.S. (se chiuso) e avvia un 'Puzzle dai tuoi errori'."""
        if threading.current_thread() is not threading.main_thread():
            self._stratos_puzzle_sig.emit()
            return

        if not self.is_stratos_active():
            self.show_chess(voice_announce=False)
        if hasattr(self, "stratos_hud_widget") and self.stratos_hud_widget:
            self.stratos_hud_widget.start_blunder_puzzle(speak=True)

    def is_stratos_active(self) -> bool:
        """Verifica se la modalità S.T.R.A.T.O.S. è attualmente visualizzata nell'HUD centrale."""
        if hasattr(self, "_hud_cam_stack") and hasattr(self, "stratos_hud_widget"):
            return self._hud_cam_stack.currentWidget() == self.stratos_hud_widget
        return False

    def is_stratos_game_active(self) -> bool:
        """Verifica se una partita a scacchi S.T.R.A.T.O.S. è in corso."""
        if hasattr(self, "stratos_hud_widget"):
            return getattr(self.stratos_hud_widget, "_game_active", False)
        return False

    def is_chess_active(self) -> bool:
        """Verifica se la modalità scacchi o una partita S.T.R.A.T.O.S. è attiva."""
        return self.is_stratos_game_active() or self.is_stratos_active()

    def _on_pomodoro_phase_started(self, phase_name: str, total_seconds: int):
        if hasattr(self, "pomodoro_sidebar"):
            mode = "intense" if total_seconds > 30 * 60 else "light"
            cycles = getattr(self.pomodoro_widget, "cycle_count", 0)
            self.pomodoro_sidebar.update_info(phase_name.upper(), mode, cycles)
        if hasattr(self, "_hud_cam_stack"):
            self._hud_cam_stack.setCurrentIndex(0)

    def _on_pomodoro_phase_completed(self, phase_name: str):
        self.write_log(f"SYS: Fase Z.O.N.E. '{phase_name}' completata!")
        if hasattr(self, "request_say") and callable(self.request_say):
            if "Break" in phase_name:
                self.request_say("Pausa terminata, Romano. Si riprende la sessione di studio.")
            else:
                self.request_say("Fase di focus completata. Inizia la pausa, ottimo lavoro Romano.")

    def _on_pomodoro_octagon_tick(self, remaining: int, total: int):
        if hasattr(self, "pomodoro_sidebar") and hasattr(self, "pomodoro_widget"):
            mode = "intense" if total > 30 * 60 else "light"
            self.pomodoro_sidebar.update_info(
                self.pomodoro_widget.current_phase.value.upper(),
                mode,
                self.pomodoro_widget.cycle_count
            )

    def _on_pomodoro_state_changed(self, state: str, mode: str, time_left: int):
        tot = (25 * 60 if mode == "light" else 45 * 60) if state == "FOCUS" else (5 * 60 if mode == "light" else 10 * 60)
        active = (state != "IDLE")
        self.is_study_mode = active
        # Aggiorna il canvas dell'HUD
        self.hud.set_pomodoro_data(active, state, mode, time_left, tot)
        # Mostra o nasconde il riquadro nel pannello di sinistra sotto l'uptime
        if active:
            self.pomodoro_sidebar.update_info(state, mode, self.pomodoro_engine.cycles_completed)
            self.pomodoro_sidebar.show()
            if hasattr(self, "_hud_cam_stack"):
                self._hud_cam_stack.setCurrentIndex(0)
            if state == "FOCUS":
                self.write_log(f"SYS: Sessione di studio ({mode}) avviata per biochimica/biologia.")
            elif "BREAK" in state:
                self.write_log(f"SYS: Tempo scaduto! Inizio pausa ({state}).")
        else:
            if hasattr(self, "pomodoro_sidebar"):
                self.pomodoro_sidebar.update_info("IDLE", mode, getattr(getattr(self, "pomodoro_engine", None), "cycles_completed", 0))
                self.pomodoro_sidebar.show()
            if hasattr(self, "_content_panel"):
                self._content_panel.hide()
            if hasattr(self, "_hide_quiz"):
                self._hide_quiz()
            elif hasattr(self, "_quiz_panel"):
                self._quiz_panel.hide()
            if hasattr(self, "_hud_cam_stack"):
                self._hud_cam_stack.setCurrentIndex(0)
            # Ripristino forzato dei parametri di trasparenza dell'HUD alla chiusura dello studio
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            if self.centralWidget():
                self.centralWidget().setStyleSheet("background: transparent;")
            self.update()
            self.repaint()
            self.write_log("SYS: Sessione Z.O.N.E. terminata. Ritorno al nucleo principale.")

        if hasattr(self, "pomodoro_widget") and hasattr(self.pomodoro_widget, "update_data"):
            self.pomodoro_widget.update_data(state, mode, time_left, tot, self.pomodoro_engine.cycles_completed)

        if hasattr(self, "request_say") and callable(self.request_say):
            if state == "SHORT_BREAK":
                self.request_say("Sessione di focus completata. Inizia la pausa breve di 5 minuti, Romano.")
            elif state == "LONG_BREAK":
                self.request_say("Quattro cicli completati. Inizia la pausa lunga, ottimo lavoro Romano.")
            elif state == "FOCUS" and getattr(self.pomodoro_engine, "cycles_completed", 0) > 0:
                self.request_say("Pausa terminata. Riprendiamo la sessione di studio.")

    def _on_pomodoro_tick(self, time_left: int, total_duration: int):
        if hasattr(self, "hud") and hasattr(self.hud, "set_pomodoro_data"):
            self.hud.set_pomodoro_data(
                True,
                self.pomodoro_engine.state,
                self.pomodoro_engine.mode,
                time_left,
                total_duration
            )
        if hasattr(self, "pomodoro_sidebar"):
            self.pomodoro_sidebar.update_info(
                self.pomodoro_engine.state,
                self.pomodoro_engine.mode,
                self.pomodoro_engine.cycles_completed
            )
        if hasattr(self, "pomodoro_widget") and hasattr(self.pomodoro_widget, "update_data"):
            self.pomodoro_widget.update_data(
                self.pomodoro_engine.state,
                self.pomodoro_engine.mode,
                time_left,
                total_duration,
                self.pomodoro_engine.cycles_completed
            )

    def _on_phone_connected(self) -> None:
        if self._remote_overlay and self._remote_overlay.isVisible():
            self._remote_overlay.mark_connected()

    def notify_phone_connected(self) -> None:
        """Notifica thread-safe che una dashboard mobile si è connessa."""
        self._phone_conn_sig.emit()

    def _preview_ui_color(self, hex_color: str):
        """Anteprima dal vivo — colora l'intera interfaccia con il nuovo colore (NON scrive nella configurazione)."""
        old = current_palette()
        if apply_ui_accent(hex_color):
            retheme_all_widgets(old, current_palette())

    @property

    def request_say(self):
        return self._request_say

    @request_say.setter

    def request_say(self, cb):
        self._request_say = cb

    def _on_compact_hud_mode_changed(self, mode: str):
        self.write_log(f"SYS: Mini HUD impostato su {'BARRA VOCALE' if mode == 'bar' else 'MINI NUCLEO'}")

    def _on_compact_bg_style_changed(self, style: str):
        self._bg_style = style
        self._apply_bg_style(style, notify_compact=False)

    def _cycle_bg_style(self):
        from memory.config_manager import (
            BG_STYLE_OPAQUE, BG_STYLE_TRANSLUCENT, BG_STYLE_TRANSPARENT, save_bg_style

        )
        if self._bg_style == BG_STYLE_OPAQUE:
            nxt = BG_STYLE_TRANSLUCENT

        elif self._bg_style == BG_STYLE_TRANSLUCENT:
            nxt = BG_STYLE_TRANSPARENT

        else:
            nxt = BG_STYLE_OPAQUE

        self._apply_bg_style(nxt)
        save_bg_style(nxt)
        self.write_log(f"SYS: Stile sfondo impostato su {nxt.upper()}")

    def _apply_bg_style(self, style: str, notify_compact: bool = True):
        from memory.config_manager import (
            BG_STYLE_OPAQUE, BG_STYLE_TRANSLUCENT, BG_STYLE_TRANSPARENT

        )
        if style not in (BG_STYLE_OPAQUE, BG_STYLE_TRANSLUCENT, BG_STYLE_TRANSPARENT):
            style = BG_STYLE_TRANSPARENT

        self._bg_style = style
        # Non chiamare self.setWindowOpacity(1.0): su Windows disabilita il canale alfa
        # per-pixel di WA_TranslucentBackground rendendo bianco lo sfondo.
        if hasattr(self, "_bg_root") and self._bg_root is not None:
            self._bg_root.set_bg_style(style)
        elif hasattr(self, "centralWidget") and self.centralWidget():
            cw = self.centralWidget()
            if hasattr(cw, "set_bg_style"):
                cw.set_bg_style(style)
            elif style == BG_STYLE_OPAQUE:
                cw.setStyleSheet(f"background: {C.BG};")
            else:
                cw.setStyleSheet("background: transparent;")

        # Sync HudCanvas (mantiene lo stato per il layout badge/equalizzatore senza doppia cornice)
        if hasattr(self, "hud") and self.hud:
            self.hud.bg_style = style
            self.hud.update()

        # Sync CompactHudWidget
        if notify_compact and hasattr(self, "_compact_hud") and self._compact_hud:
            self._compact_hud.set_bg_style(style)

        # Forza il ridisegno dell'intera finestra principale
        self.update()

        # Aggiornamento icona pulsante e tooltip
        if style == BG_STYLE_OPAQUE:
            if hasattr(self, "_bg_style_btn"):
                self._bg_style_btn.setText("⬛")
                self._bg_style_btn.setToolTip("Sfondo Schermata: Opaco  [F3 per Traslucido]")

        elif style == BG_STYLE_TRANSLUCENT:
            if hasattr(self, "_bg_style_btn"):
                self._bg_style_btn.setText("◽")
                self._bg_style_btn.setToolTip("Sfondo Schermata: Traslucido  [F3 per Trasparente]")

        else:
            if hasattr(self, "_bg_style_btn"):
                self._bg_style_btn.setText("◌")
                self._bg_style_btn.setToolTip("Sfondo Schermata: Trasparente  [F3 per Opaco]")

    def _apply_name_update(self, name: str, user_name: str, ui_color: str = "",
                           bg_style: str = ""):

        """Aggiorna tutti gli elementi dell'interfaccia dipendenti da nome/tema e persiste nella configurazione."""
        self._assistant_name = name.strip() or "Octavia"
        display = self._assistant_name.upper()
        self.setWindowTitle(f"{display} — {APP_VERSION}")
        if display == "OCTAVIA":
            self._title_lbl.setText("O.C.T.A.V.I.A.")
            self._sub_lbl.setText("Ovviamente Capace di Tollerare Anche le Vostre Idee Assurde")
            self._title_lbl.setToolTip("O.C.T.A.V.I.A.\nOvviamente Capace di Tollerare Anche le Vostre Idee Assurde")
            self._sub_lbl.setToolTip("O.C.T.A.V.I.A.\nOvviamente Capace di Tollerare Anche le Vostre Idee Assurde")

        else:
            self._title_lbl.setText(display)
            self._sub_lbl.setText("Assistente Personale AI")
            self._title_lbl.setToolTip("")
            self._sub_lbl.setToolTip("")

        ai_lc = self._assistant_name.lower()
        self._log._ai_name_lc = ai_lc
        if hasattr(self._log, "chat_log") and self._log.chat_log is not None:
            self._log.chat_log._ai_name_lc = ai_lc

        self.hud._assistant_name = display
        color_changed = False
        if ui_color:
            self._user_ui_color = ui_color.strip().lower()
            self._active_theme_color = self._user_ui_color
            old = current_palette()
            if apply_ui_accent(ui_color):
                # Ridisegna dal vivo l'intera interfaccia (pannelli, pulsanti, bordi, HUD)
                retheme_all_widgets(old, current_palette())
                color_changed = old["PRI"] != C.PRI

        if bg_style:
            self._apply_bg_style(bg_style)

        try:
            data = _read_full_config()
            data["assistant_name"] = self._assistant_name
            data["user_name"] = user_name.strip()
            if ui_color:
                data["ui_color"] = ui_color.strip().lower()

            if bg_style:
                data["bg_style"] = bg_style

            save_json_atomic(API_FILE, data)
            self.write_log(f"SYS: Identity updated — {display}")
            if color_changed:
                self.write_log(f"SYS: UI colour applied — {ui_color}")

            if bg_style:
                self.write_log(f"SYS: Stile sfondo applicato — {bg_style.upper()}")

            if hasattr(self, "hud"):
                self.hud.update()

            if hasattr(self, "_compact_hud") and self._compact_hud:
                self._compact_hud.update()

        except Exception as e:
            self.write_log(f"ERR: Config save failed — {e}")

    def _do_interrupt(self):
        """
        Interruzione globale di Octavia attivata dal pulsante della mano o da ESC.
        Ferma la voce neurale Edge TTS, arresta eventuali task in esecuzione,
        e gestisce l'interruzione specifica all'interno della modalità S.T.R.A.T.O.S.
        """
        # 1. Stop immediato del motore vocale neurale globale
        try:
            from edge_voice_manager import OctaviaVoice
            OctaviaVoice.stop()
        except Exception:
            pass

        # 2. Stop della transizione di apertura scacchiera se in corso
        if getattr(self, "_opening_chess", False):
            self._opening_chess = False
            self._do_open_chess_visuals()

        # 3. Interruzione dedicata del modulo S.T.R.A.T.O.S. se attivo
        if hasattr(self, "stratos_hud_widget") and self.stratos_hud_widget:
            try:
                self.stratos_hud_widget.interrupt()
            except Exception:
                pass

        # 4. Callback generale del motore audio/assistente
        if self.on_interrupt:
            try:
                self.on_interrupt()
            except Exception:
                pass

        # 5. Ripristino stato visivo HUD centrale e arresto immediato dei visemi
        self.stop_visemes()
        if hasattr(self, "hud") and self.hud:
            try:
                self.hud.speaking = False
                self.hud.state = "LISTENING"
                self.hud.update()
            except Exception:
                pass

        self.write_log("SYS: Interruzione universale eseguita.")

    def stop_visemes(self) -> None:
        """Arresta istantaneamente l'animazione dei visemi su HUD centrale e compatto (thread-safe)."""
        if threading.current_thread() is not threading.main_thread() and hasattr(self, "_stop_visemes_sig"):
            self._stop_visemes_sig.emit()
            return
        self._apply_stop_visemes()

    def _apply_stop_visemes(self) -> None:
        if hasattr(self, "hud") and self.hud:
            try:
                if hasattr(self.hud, "stop_visemes"):
                    self.hud.stop_visemes()
                else:
                    self.hud._visemes = None
                    self.hud._vis_i = None
                    self.hud.speaking = False
                    self.hud.update()
            except Exception:
                pass
        if hasattr(self, "_compact_hud") and self._compact_hud:
            try:
                self._compact_hud.set_audio_level(0.0)
                self._compact_hud.set_state("LISTENING")
            except Exception:
                pass

    def set_followup_window(self, active: bool, remaining_s: float = 0.0) -> None:
        """Segnala all'HUD lo stato della finestra di ascolto diretto post-risposta (thread-safe)."""
        if threading.current_thread() is not threading.main_thread() and hasattr(self, "_followup_sig"):
            self._followup_sig.emit(bool(active), float(remaining_s))
            return
        self._apply_followup_window(bool(active), float(remaining_s))

    def _apply_followup_window(self, active: bool, remaining_s: float = 0.0) -> None:
        self._followup_window_active = bool(active)
        if hasattr(self, "hud") and self.hud and hasattr(self.hud, "set_followup_active"):
            try:
                self.hud.set_followup_active(active, remaining_s)
            except Exception:
                pass
        if hasattr(self, "_compact_hud") and self._compact_hud:
            try:
                if active and not getattr(self, "_muted", False):
                    self._compact_hud.set_state("LISTENING")
            except Exception:
                pass

    def _apply_error_indicator(self, source: str, level: str, message: str) -> None:
        """Mostra il badge discreto di errore nell'HUD quando core/logger.py intercetta un ERROR."""
        if hasattr(self, "_diag_badge") and self._diag_badge is not None:
            try:
                self._diag_badge.record_error(source, level, message)
            except Exception:
                pass

    def clear_diagnostic_alert(self) -> None:
        """Nasconde l'indicatore diagnostico dell'HUD."""
        if hasattr(self, "_diag_badge") and self._diag_badge is not None:
            try:
                self._diag_badge.clear_alert()
            except Exception:
                pass

    def _run_hud_diagnostics(self) -> None:
        """Avvia `diagnose_last_error()` su richiesta dal badge HUD senza bloccare la UI."""
        if callable(getattr(self, "on_diagnose_error", None)):
            self.on_diagnose_error()
            return

        def _worker() -> None:
            try:
                from core.diagnostics import diagnose_last_error, format_diagnosis_report
                res = diagnose_last_error()
                report = format_diagnosis_report(res)
                if hasattr(self, "_content_sig"):
                    self._content_sig.emit("AUTO-DIAGNOSI SISTEMA", report[:4000])
            except Exception as exc:
                self.write_log(f"ERR: Auto-diagnosi fallita — {exc}")

        threading.Thread(target=_worker, daemon=True, name="hud-diagnostics").start()

    def _show_hud_health(self) -> None:
        """Mostra lo stato di salute del sistema nel pannello contenuti dell'HUD."""
        def _worker() -> None:
            try:
                from core.diagnostics import format_health_report, get_system_health
                report = format_health_report(get_system_health())
                if hasattr(self, "_content_sig"):
                    self._content_sig.emit("STATO SISTEMA (HEALTH)", report[:4000])
            except Exception as exc:
                self.write_log(f"ERR: Lettura stato sistema fallita — {exc}")

        threading.Thread(target=_worker, daemon=True, name="hud-health").start()

    def _run_hud_hot_reload(self) -> None:
        """Avvia il ricaricamento a caldo dei moduli dal menu diagnostico dell'HUD."""
        if callable(getattr(self, "on_reload_modules", None)):
            self.on_reload_modules()

    def _toggle_mute(self):
        # Una pressione intenzionale risolve la questione: indipendentemente da cosa il video abbia fatto o stia
        # per fare, l'utente ha ora espresso la propria volontà.
        self._video_auto_muted = False
        new_muted = not self._muted
        if new_muted and self.on_interrupt:
            try:
                self.on_interrupt()

            except Exception:
                pass

        self._set_muted(new_muted)

    def _set_muted(self, muted: bool, note: str = ""):
        muted = bool(muted)
        if muted == self._muted:
            return

        self._muted = muted
        self.hud.muted = muted
        if hasattr(self, "_compact_hud") and self._compact_hud:
            self._compact_hud.set_muted(muted)

        self._style_mute_btn()
        if muted:
            self._apply_state("MUTED")
            self.write_log("SYS: Octavia mutata." + (f" {note}" if note else ""))

        else:
            self._apply_state("LISTENING")
            self.write_log("SYS: Octavia attiva." + (f" {note}" if note else ""))

        if self.on_mute_change:
            try:
                self.on_mute_change(muted)

            except Exception as e:
                print(f"[UI] ⚠️ on_mute_change failed: {e}")

    def _style_mute_btn(self):
        btn = getattr(self, "_header_mute_btn", None)
        if btn is not None:
            if self._muted:
                btn.setText("🔇")
                btn.setToolTip("Octavia è MUTATA — Clicca o premi F4 / Ctrl+M per riattivare")
                if hasattr(btn, "set_accent"):
                    btn.set_accent("danger", active=False)
            else:
                btn.setText("🎙")
                btn.setToolTip("Muta Octavia  [F4 / Ctrl+M]")
                if hasattr(btn, "set_accent"):
                    btn.set_accent("amber", active=True)

    def _apply_state(self, state: str):
        st = str(state).upper()
        self.hud.state    = st
        self.hud.speaking = (st == "SPEAKING")
        if hasattr(self, "_compact_hud") and self._compact_hud:
            self._compact_hud.set_state(st)
        if hasattr(self, "stratos_hud_widget") and self.stratos_hud_widget:
            if hasattr(self.stratos_hud_widget, "corner_core") and self.stratos_hud_widget.corner_core:
                self.stratos_hud_widget.corner_core.set_state(st)

    def _on_voice_status_changed(self, status: str):
        st = str(status).lower()
        if st == "synthesizing":
            self._apply_state("THINKING")
        elif st == "speaking":
            self._apply_state("SPEAKING")
        elif st in ("idle", "ready"):
            self._apply_state("MUTED" if getattr(self, "_muted", False) else "LISTENING")

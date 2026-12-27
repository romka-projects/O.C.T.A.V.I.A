"""
ui_components/main_window/events.py — Mixin eventi finestra, drag frameless,
resize, scorciatoie/hotkey, clipboard e system tray per MainWindow.
"""
from __future__ import annotations
from ui_components.main_window._shared import *  # noqa: F401, F403

class WindowEventsMixin:
    """Gestione eventi finestra frameless, resize, scorciatoie, mini-mode e system tray."""

    @staticmethod

    def _build_octavia_icon(out_path: Path) -> bool:
        """

        Renderizza un'icona di Octavia a risoluzione 4× ed esegue il downsampling

        per risultati nitidi a qualsiasi dimensione. Salva un file .ico multi-risoluzione in out_path.

        Restituisce True in caso di successo.

        """
        try:
            import math
            import PIL.Image
            import PIL.ImageDraw
            import PIL.ImageFilter

        except ImportError:
            return False

        CYAN   = (0, 212, 255)
        DIM    = (0, 100, 140)
        DARK   = (0, 6, 10)
        GLOW   = (0, 160, 200)
        WHITE  = (220, 240, 255)

        def _render(sz: int) -> PIL.Image.Image:
            S  = sz * 4                     # disegna a 4× e poi scala verso il basso
            img = PIL.Image.new("RGBA", (S, S), (0, 0, 0, 0))
            d   = PIL.ImageDraw.Draw(img)
            cx = cy = S // 2

            # ── cerchio di sfondo riempito ──────────────────────────────
            R = S // 2 - 2
            d.ellipse([cx-R, cy-R, cx+R, cy+R], fill=(*DARK, 255))

            # ── anello di bordo esterno ──────────────────────────────────
            lw = max(2, S // 40)
            d.ellipse([cx-R, cy-R, cx+R, cy+R],
                      outline=(*CYAN, 220), width=lw)

            # ── anello decorativo intermedio ─────────────────────────────
            R2 = int(R * 0.72)
            d.ellipse([cx-R2, cy-R2, cx+R2, cy+R2],
                      outline=(*DIM, 180), width=max(1, lw // 2))

            # ── 6 raggi radiali (bullone esagonale) ─────────────────────
            R_inner = int(R * 0.30)
            R_outer = int(R * 0.62)
            spoke_w = max(1, S // 80)
            for i in range(6):
                angle = math.radians(i * 60 - 30)
                x1 = cx + int(R_inner * math.cos(angle))
                y1 = cy + int(R_inner * math.sin(angle))
                x2 = cx + int(R_outer * math.cos(angle))
                y2 = cy + int(R_outer * math.sin(angle))
                d.line([x1, y1, x2, y2], fill=(*GLOW, 200), width=spoke_w)

            # ── 6 tacche sull'anello esterno ────────────────────────────
            for i in range(6):
                angle = math.radians(i * 60)
                for dr in range(lw * 2):
                    rx = (R - lw - dr)
                    d.point(
                        [cx + int(rx * math.cos(angle)),
                         cy + int(rx * math.sin(angle))],

                        fill=(*WHITE, 220),

                    )

            # ── anello luminoso interno ──────────────────────────────────
            Ri = int(R * 0.26)
            d.ellipse([cx-Ri, cy-Ri, cx+Ri, cy+Ri],
                      outline=(*CYAN, 255), width=max(2, lw))

            # ── bagliore luminoso morbido applicato prima del nucleo ───────
            # (disegna un cerchio ciano leggermente più grande su un livello separato)
            glow_layer = PIL.Image.new("RGBA", (S, S), (0, 0, 0, 0))
            gd = PIL.ImageDraw.Draw(glow_layer)
            Rc = int(R * 0.13)
            gd.ellipse([cx-Rc*2, cy-Rc*2, cx+Rc*2, cy+Rc*2],
                       fill=(*CYAN, 110))

            glow_layer = glow_layer.filter(PIL.ImageFilter.GaussianBlur(S // 14))
            img = PIL.Image.alpha_composite(img, glow_layer)
            d   = PIL.ImageDraw.Draw(img)

            # ── punto centrale del nucleo ────────────────────────────────
            d.ellipse([cx-Rc, cy-Rc, cx+Rc, cy+Rc], fill=(*WHITE, 255))

            # ── riduzione alla dimensione target ──────────────────────────
            return img.resize((sz, sz), PIL.Image.LANCZOS)

        try:
            sizes  = [256, 128, 64, 48, 32, 16]
            frames = [_render(s) for s in sizes]
            frames[0].save(
                out_path,
                format="ICO",
                append_images=frames[1:],
                sizes=[(s, s) for s in sizes],

            )
            return True

        except Exception as e:
            print(f"[Shortcut] ⚠️  Icon generation failed: {e}")
            return False

    @staticmethod

    def _create_lnk_windows(lnk: str, target: str, args: str,
                             work_dir: str, icon_loc: str) -> None:

        """

        Crea un collegamento .lnk di Windows SENZA avviare PowerShell o cmd.

        Tenta prima win32com (pywin32); ricorre come fallback a wscript.exe + VBScript.

        wscript.exe è un host in modalità GUI — non apre mai una finestra di console.

        """

        # ── Opzione 1: pywin32 (COM Python puro, zero sottoprocessi) ──
        try:
            from win32com.client import Dispatch   # type: ignore
            sh = Dispatch("WScript.Shell")
            sc = sh.CreateShortCut(lnk)
            sc.TargetPath       = target
            sc.Arguments        = f'"{args}"'
            sc.WorkingDirectory = work_dir
            sc.Description      = "Octavia AI Assistant"
            sc.IconLocation     = icon_loc
            sc.save()
            return

        except ImportError:
            pass

        # ── Opzione 2: wscript.exe + VBScript (sempre disponibile su Windows,
        #    eseguibile in modalità GUI — non apre mai finestre di console) ──
        vbs = "\n".join([
            'Set ws = CreateObject("WScript.Shell")',
            f'Set sc = ws.CreateShortcut("{lnk}")',
            f'sc.TargetPath = "{target}"',
            f'sc.Arguments = Chr(34) & "{args}" & Chr(34)',
            f'sc.WorkingDirectory = "{work_dir}"',
            'sc.Description = "Octavia AI Assistant"',
            f'sc.IconLocation = "{icon_loc}"',
            'sc.Save',

        ])
        import tempfile
        fd, tmp = tempfile.mkstemp(suffix=".vbs")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(vbs)

            proc = subprocess.Popen(
                ["wscript.exe", "/nologo", tmp],
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW,

            )
            proc.wait(timeout=10)

        finally:
            try:
                os.unlink(tmp)

            except Exception:
                pass

    @staticmethod

    def _get_desktop_dir() -> Path:
        """

        Risolve la directory REALE del desktop dell'utente anziché assumere

        ~/Desktop, che fallisce quando:

          • "Known Folder Move" di OneDrive sposta il desktop

            (C:/Users/x/OneDrive/Desktop) — molto comune su Win 10/11;

          • il desktop XDG è localizzato su Linux (~/Masaüstü,

            ~/Schreibtisch, ~/Bureau, …).

        Ricorre a ~/Desktop solo come ultima risorsa.

        """
        home = Path.home()
        _os = platform.system()
        if _os == "Windows":

            # ── 1) SHGetKnownFolderPath(FOLDERID_Desktop) — la soluzione canonica;
            #       segue il reindirizzamento di OneDrive. Senza dipendenze. ──
            try:
                import ctypes
                from ctypes import wintypes

                class _GUID(ctypes.Structure):
                    _fields_ = [("Data1", wintypes.DWORD),
                                ("Data2", wintypes.WORD),
                                ("Data3", wintypes.WORD),
                                ("Data4", ctypes.c_ubyte * 8)]

                # FOLDERID_Desktop {B4BFCC3A-DB2C-424C-B029-7FE99A87C641}
                fid = _GUID(0xB4BFCC3A, 0xDB2C, 0x424C,
                            (ctypes.c_ubyte * 8)(0xB0, 0x29, 0x7F, 0xE9,
                                                 0x9A, 0x87, 0xC6, 0x41))

                buf = ctypes.c_wchar_p()
                if ctypes.windll.shell32.SHGetKnownFolderPath(
                        ctypes.byref(fid), 0, None, ctypes.byref(buf)) == 0:

                    p = Path(buf.value)
                    ctypes.windll.ole32.CoTaskMemFree(buf)
                    if p.is_dir():
                        return p

            except Exception:
                pass

            # ── 2) Registro di sistema: User Shell Folders (può contenere %VARS%) ──
            try:
                import winreg
                with winreg.OpenKey(
                        winreg.HKEY_CURRENT_USER,
                        r"Software\Microsoft\Windows\CurrentVersion"
                        r"\Explorer\User Shell Folders") as key:

                    val, _t = winreg.QueryValueEx(key, "Desktop")

                p = Path(os.path.expandvars(val))
                if p.is_dir():
                    return p

            except Exception:
                pass

        elif _os == "Linux":

            # ── xdg-user-dir rispetta i nomi localizzati (~/Scrivania, …) ──
            try:
                out = subprocess.run(["xdg-user-dir", "DESKTOP"],
                                     capture_output=True, text=True, timeout=5)

                p = Path(out.stdout.strip())
                if out.stdout.strip() and p != home and p.is_dir():
                    return p

            except Exception:
                pass

            try:
                cfg = home / ".config" / "user-dirs.dirs"
                for line in cfg.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if line.startswith("XDG_DESKTOP_DIR"):
                        val = line.split("=", 1)[1].strip().strip('"')
                        p = Path(val.replace("$HOME", str(home)))
                        if p != home and p.is_dir():
                            return p

            except Exception:
                pass

        # macOS: ~/Desktop è sempre il percorso reale (la localizzazione è
        # solo a livello di visualizzazione). Tutto il resto confluisce qui come ultima risorsa.
        return home / "Desktop"

    def _create_desktop_shortcut(self):
        """

        Crea un collegamento sul desktop su Windows / macOS / Linux.

        Non apre mai una finestra di terminale, console o PowerShell su alcuna piattaforma.

        """
        import stat as _stat
        script  = BASE_DIR / "main.py"
        python  = Path(sys.executable)
        desktop = self._get_desktop_dir()
        # Icona (.ico — esportata anche come .png per Linux/macOS)
        ico_path = BASE_DIR / "config" / "octavia.ico"
        if not ico_path.exists():
            self._build_octavia_icon(ico_path)

        try:
            _os = platform.system()

            # ── Windows ───────────────────────────────────────────────────────
            if _os == "Windows":
                pythonw  = python.parent / "pythonw.exe"
                target   = str(pythonw if pythonw.exists() else python)
                lnk      = str(desktop / f"{self._assistant_name.upper()}.lnk")
                icon_loc = str(ico_path) if ico_path.exists() else f"{target},0"
                self._create_lnk_windows(lnk, target, str(script),
                                         str(script.parent), icon_loc)

            # ── macOS — bundle .app nativo (nessuna finestra di Terminale) ──
            elif _os == "Darwin":
                app     = desktop / f"{self._assistant_name}.app"
                mac_dir = app / "Contents" / "MacOS"
                res_dir = app / "Contents" / "Resources"
                mac_dir.mkdir(parents=True, exist_ok=True)
                res_dir.mkdir(exist_ok=True)
                # Eseguibile di avvio (bash — eseguito come processo in background,
                # macOS NON apre il Terminale per gli eseguibili all'interno dei bundle .app)
                launcher = mac_dir / self._assistant_name
                launcher.write_text(
                    "#!/usr/bin/env bash\n"
                    f'cd "{script.parent}"\n'
                    f'exec "{python}" "{script}"\n'

                )
                launcher.chmod(launcher.stat().st_mode | _stat.S_IEXEC | _stat.S_IXGRP | _stat.S_IXOTH)
                # Info.plist minimale (necessario per il riconoscimento del bundle .app)
                (app / "Contents" / "Info.plist").write_text(
                    '<?xml version="1.0" encoding="UTF-8"?>\n'
                    '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
                    '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                    '<plist version="1.0"><dict>\n'
                    f'  <key>CFBundleExecutable</key><string>{self._assistant_name.upper()}</string>\n'
                    f'  <key>CFBundleIdentifier</key><string>com.{self._assistant_name.lower()}.assistant</string>\n'
                    f'  <key>CFBundleName</key><string>{self._assistant_name}</string>\n'
                    '  <key>CFBundlePackageType</key><string>APPL</string>\n'
                    '  <key>CFBundleVersion</key><string>1.0</string>\n'
                    '</dict></plist>\n'

                )
                # Opzionale: copia l'icona come .icns (ignora silenziosamente se Pillow è assente)
                try:
                    import PIL.Image
                    icns = res_dir / "AppIcon.icns"
                    PIL.Image.open(ico_path).save(icns, format="ICNS")
                    # Inserisce il riferimento all'icona nel plist
                    plist = app / "Contents" / "Info.plist"
                    txt = plist.read_text()
                    plist.write_text(
                        txt.replace(
                            '</dict></plist>',
                            '  <key>CFBundleIconFile</key>'
                            '<string>AppIcon</string>\n</dict></plist>\n',

                        )

                    )

                except Exception:
                    pass  # l'icona è opzionale

            # ── Linux — file .desktop (Terminal=false, nessuna console) ───────
            else:
                # Esporta .ico → .png per una migliore integrazione col desktop
                png_path = ico_path.with_suffix(".png")
                if not png_path.exists() and ico_path.exists():
                    try:
                        import PIL.Image
                        PIL.Image.open(ico_path).resize(
                            (256, 256), PIL.Image.LANCZOS

                        ).save(png_path, format="PNG")

                    except Exception:
                        png_path = ico_path  # fallback su .ico

                icon_line = f"Icon={png_path}\n" if png_path.exists() else ""
                desk = desktop / f"{self._assistant_name.upper()}.desktop"
                desk.write_text(
                    "[Desktop Entry]\n"
                    f"Name={self._assistant_name}\n"
                    f"Exec={python} {script}\n"
                    f"Path={script.parent}\n"
                    "Type=Application\n"
                    "Terminal=false\n"
                    "Categories=Utility;\n"
                    + icon_line

                )
                desk.chmod(desk.stat().st_mode | 0o755)

            self.write_log("SYS: Collegamento desktop creato.")

        except Exception as e:
            self.write_log(f"ERR: Creazione collegamento fallita — {e}")

    def _toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()

        else:
            self.showFullScreen()

    def _toggle_maximize_window(self):
        if self.isMaximized() or self.isFullScreen():
            self.showNormal()
            if hasattr(self, "_max_win_btn"):
                self._max_win_btn.setText("□")

        else:
            self.showMaximized()
            if hasattr(self, "_max_win_btn"):
                self._max_win_btn.setText("❐")

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() <= 54:
            self._toggle_maximize_window()
            event.accept()

        else:
            super().mouseDoubleClickEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        try:
            if not self.isMaximized() and not self.isFullScreen() and not getattr(self, "_in_screen_transition", False):
                scr = self.screen()
                scr_name = scr.name() if scr is not None else ""
                cur_dpr = float(self.devicePixelRatioF()) if hasattr(self, "devicePixelRatioF") else 1.0
                last_name = getattr(self, "_last_screen_name", "")
                last_dpr = float(getattr(self, "_last_dpr", 0.0) or 0.0)
                if not last_name or (scr_name == last_name and abs(cur_dpr - last_dpr) < 0.01):
                    self._preferred_size = QSize(event.size().width(), event.size().height())
                    self._last_screen_name = scr_name
                    self._last_dpr = cur_dpr
        except Exception:
            pass
        cw = self.centralWidget()
        if self._overlay and self._overlay.isVisible():
            ow, oh = 460, 390
            self._overlay.setGeometry(
                (cw.width()  - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,

            )

        if self._remote_overlay and self._remote_overlay.isVisible():
            ow, oh = RemoteKeyOverlay._OW, RemoteKeyOverlay._OH
            self._remote_overlay.setGeometry(
                (cw.width()  - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,

            )

        if self._customize_overlay and self._customize_overlay.isVisible():
            ow, oh = CustomizeOverlay._OW, CustomizeOverlay._OH
            oh = min(oh, cw.height() - 16)
            self._customize_overlay.setGeometry(
                (cw.width()  - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,
            )

        # Overlay centrati aggiuntivi (Audio, Memoria, Conferma, Plugin)
        for attr in (
            "_audio_overlay",
            "_memory_overlay",
            "_confirm_overlay",
            "_plugin_manager_overlay",
            "_plugin_settings_overlay",
        ):
            ov = getattr(self, attr, None)
            if ov is not None and ov.isVisible():
                ov.setGeometry(
                    max(0, (cw.width()  - ov.width())  // 2),
                    max(0, (cw.height() - ov.height()) // 2),
                    ov.width(),
                    ov.height(),
                )

        # Badge di auto-diagnosi — ancorato in alto a destra
        diag = getattr(self, "_diag_badge", None)
        if diag is not None and diag.isVisible():
            diag.move(max(12, cw.width() - diag.width() - 16), 12)

        # Anteprima fotocamera — angolo in basso a destra dell'area centrale/HUD
        pw = _CameraPreview._W
        ph = self._cam_preview.height() or _CameraPreview._H
        self._cam_preview.setGeometry(
            cw.width() - _RIGHT_W - pw - 12,
            cw.height() - ph - 28,
            pw, ph,

        )
        # Pannello appunti — in basso al centro
        if hasattr(self, '_clipboard_panel') and self._clipboard_panel.isVisible():
            self._position_clipboard_panel()

        # Cassetto rapido — riposiziona se aperto
        if hasattr(self, '_quick_drawer') and self._quick_drawer.isVisible():
            self._position_quick_drawer()

        if hasattr(self, '_ctrl_drawer') and self._ctrl_drawer.isVisible():
            self._position_ctrl_drawer()

        self._fit_video()

    def _toggle_ptt(self):
        from memory.config_manager import (get_push_to_talk_enabled,
                                           save_push_to_talk_enabled)

        want = not get_push_to_talk_enabled()
        save_push_to_talk_enabled(want)
        scope = None
        if self.on_push_to_talk:
            try:
                scope = self.on_push_to_talk(want)

            except Exception as e:
                self.write_log(f"ERR: Push-to-talk failed — {e}")
                save_push_to_talk_enabled(False)
                want = False

        self._apply_ptt_shortcut(want and scope != "global")
        self._refresh_talk_btns()

    def _apply_ptt_shortcut(self, needed: bool):
        """Associa la combinazione di tasti all'interno della finestra quando non è disponibile alcun hook globale.



        Su macOS e Linux non esiste un modo privo di dipendenze per leggere lo stato globale

        dei tasti, quindi la combinazione è attiva almeno ogni volta che questa finestra ha il focus.

        Qt non fornisce il rilascio del tasto per un QShortcut, quindi una pressione mantiene aperto il microfono

        e un breve timer lo chiude; tenendo premuto, l'auto-repeat continua a posticipare quel

        timer, comportandosi come la pressione prolungata di un tasto.

        """
        from PyQt6.QtGui import QKeySequence, QShortcut
        from core.hotkey import qt_sequence
        if not needed:
            sc = getattr(self, "_ptt_sc", None)
            if sc is not None:
                sc.setEnabled(False)
                self._ptt_sc = None

            self._ptt_hold(False)
            return

        if getattr(self, "_ptt_sc", None) is not None:
            return

        self._ptt_release = QTimer(self)
        self._ptt_release.setSingleShot(True)
        self._ptt_release.setInterval(420)
        self._ptt_release.timeout.connect(lambda: self._ptt_hold(False))

        def _press():
            self._ptt_hold(True)
            self._ptt_release.start()

        self._ptt_sc = QShortcut(QKeySequence(qt_sequence()), self)
        self._ptt_sc.setAutoRepeat(True)
        self._ptt_sc.activated.connect(_press)

    def _ptt_hold(self, held: bool):
        """Segnala la pressione/rilascio all'interno della finestra a chi gestisce il microfono."""
        cb = getattr(self, "ptt_hold", None)
        if cb:
            try:
                cb(bool(held))

            except Exception:
                pass

    def _on_clipboard_changed(self):
        try:
            text = QApplication.clipboard().text().strip()
            if len(text) >= 10:
                self._clipboard_sig.emit(text)

        except Exception:
            pass

    def _show_clipboard_panel(self, text: str):
        self._clipboard_panel.show_clipboard(text)
        self._position_clipboard_panel()

    def _position_clipboard_panel(self):
        cw = self.centralWidget()
        pw = ClipboardPanel._W
        ph = self._clipboard_panel.sizeHint().height() or ClipboardPanel._H
        cmd_card = getattr(self, "_command_card", None)
        bottom_pad = (cmd_card.height() + 18) if (cmd_card is not None and cmd_card.isVisible()) else 6
        x = (cw.width() - pw) // 2
        y = max(56, cw.height() - ph - bottom_pad)
        self._clipboard_panel.setGeometry(x, y, pw, ph)
        self._clipboard_panel.raise_()

    def _on_clipboard_action(self, cmd: str):
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(cmd,), daemon=True).start()

    def _setup_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self._tray = None
            return

        ico_path = BASE_DIR / "config" / "octavia.ico"
        icon = QIcon(str(ico_path)) if ico_path.exists() else self.windowIcon()
        self._tray = QSystemTrayIcon(icon, self)
        self._tray.setToolTip(f"{self._assistant_name} AI — {APP_VERSION}")
        menu = QMenu(self)
        menu.setStyleSheet(f"""

            QMenu {{

                background-color: {C.PANEL};

                color: {C.TEXT};

                border: 1px solid {C.BORDER};

                font-family: 'Courier New', monospace;

                font-size: 11px;

                padding: 4px;

            }}

            QMenu::item {{

                padding: 6px 16px;

                background-color: transparent;

            }}

            QMenu::item:selected {{

                background-color: {C.PRI_GHO};

                color: {C.PRI};

            }}

            QMenu::separator {{

                height: 1px;

                background-color: {C.BORDER};

                margin: 4px 0;

            }}

        """)
        act_toggle = QAction("▸  Mostra / Riduci a icona", self)
        act_toggle.triggered.connect(self._toggle_tray_visibility)
        menu.addAction(act_toggle)
        act_mini = QAction("🗗  Modalità Compatta (Mini HUD)  [F2]", self)
        act_mini.triggered.connect(self.switch_to_mini)
        menu.addAction(act_mini)
        act_mute = QAction("🎙  Muta / Smuta Microfono  [F4]", self)
        act_mute.triggered.connect(self._toggle_mute)
        menu.addAction(act_mute)
        menu.addSeparator()
        act_quit = QAction("✕  Esci da Octavia", self)
        act_quit.triggered.connect(QApplication.instance().quit)
        menu.addAction(act_quit)
        self._tray.setContextMenu(menu)
        self._tray.activated.connect(self._on_tray_activated)
        self._tray.show()

    def _toggle_tray_visibility(self):
        if hasattr(self, "_compact_hud") and self._compact_hud and self._compact_hud.isVisible():
            self._compact_hud.hide()
            self.showNormal()
            self.activateWindow()
            self.raise_()

        elif self.isVisible() and not self.isMinimized():
            self.hide()

        else:
            self.showNormal()
            self.activateWindow()
            self.raise_()

    def _on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self._toggle_tray_visibility()

    def switch_to_mini(self):
        """Passa dalla dashboard completa al mini HUD compatto fluttuante."""
        self._saved_geometry = self.saveGeometry()
        self.hide()
        if hasattr(self, "_compact_hud") and self._compact_hud:
            from memory.config_manager import get_compact_hud_mode
            cur_mode = getattr(self._compact_hud, "mode", None) or get_compact_hud_mode()
            self._compact_hud.set_mode(cur_mode)
            self._compact_hud.set_muted(self._muted)
            self._compact_hud.set_state(self.hud.state)
            self._compact_hud.show_at_default_pos()

    def restore_from_mini(self):
        """Ripristina la finestra completa della dashboard dal mini HUD compatto."""
        if hasattr(self, "_compact_hud") and self._compact_hud:
            self._compact_hud.hide()

        if hasattr(self, "_saved_geometry") and self._saved_geometry:
            self.restoreGeometry(self._saved_geometry)

        self.showNormal()
        self.activateWindow()
        self.raise_()

    def toggle_mini_mode(self):
        """Alterna tra la dashboard completa e l'HUD compatto fluttuante."""
        if hasattr(self, "_compact_hud") and self._compact_hud and self._compact_hud.isVisible():
            if self._compact_hud.mode == MODE_BAR:
                self._compact_hud.set_mode(MODE_CORE)

            else:
                self.restore_from_mini()

        else:
            self.switch_to_mini()

    def closeEvent(self, event):
        # Pulizia completa risorse Qt, thread, timer, webcam, video, audio e tray
        try:
            if hasattr(self, "_cam_stop") and self._cam_stop is not None:
                self._cam_stop.set()
        except Exception:
            pass
        for tmr_name in ("_clock_tmr", "_metric_tmr", "_video_sync"):
            tmr = getattr(self, tmr_name, None)
            if tmr is not None:
                try:
                    tmr.stop()
                except Exception:
                    pass
        for player_attr in ("_video_player", "_video_sound"):
            pl = getattr(self, player_attr, None)
            if pl is not None:
                try:
                    pl.stop()
                except Exception:
                    pass
        if hasattr(self, "pomodoro_engine") and self.pomodoro_engine:
            try:
                self.pomodoro_engine.stop()
            except Exception:
                pass
        for sub_attr in ("_compact_hud", "music_widget", "_contact_hud_window", "contact_window"):
            sub = getattr(self, sub_attr, None)
            if sub is not None:
                try:
                    sub.close()
                except Exception:
                    pass
        for hud in list(getattr(self, "_active_huds", []) or []):
            try:
                hud.close()
            except Exception:
                pass
        if hasattr(self, "_tray") and self._tray:
            try:
                self._tray.hide()
            except Exception:
                pass
        try:
            from music_engine.player import player_instance
            if hasattr(player_instance, "shutdown"):
                player_instance.shutdown()
        except Exception:
            pass
        try:
            from ui_components.widgets import _metrics
            if hasattr(_metrics, "stop"):
                _metrics.stop()
        except Exception:
            pass
        try:
            from core.logger import unregister_error_callback
            cb = getattr(self, "_diag_err_cb", None)
            if cb is not None:
                unregister_error_callback(cb)
        except Exception:
            pass

        super().closeEvent(event)

    def changeEvent(self, event):
        if event.type() == QEvent.Type.WindowStateChange:
            if self.isMinimized() and hasattr(self, "_tray") and self._tray:
                QTimer.singleShot(0, self.hide)
                if not getattr(self, "_tray_notified", False):
                    self._tray_notified = True
                    self._tray.showMessage(
                        self._assistant_name,
                        "Octavia è attiva in background nella barra delle applicazioni.",
                        QSystemTrayIcon.MessageIcon.Information,
                        2000,

                    )

        super().changeEvent(event)

    def _hook_screen_changes(self):
        """Collega una sola volta `windowHandle().screenChanged` per prevenire allargamenti su cambio monitor/DPI."""
        if getattr(self, "_screen_hooked", False):
            return
        wh = self.windowHandle()
        if wh is None:
            return
        try:
            wh.screenChanged.connect(self._on_screen_changed)
            self._screen_hooked = True
            scr = self.screen()
            self._last_screen_name = scr.name() if scr is not None else ""
            self._last_dpr = float(self.devicePixelRatioF()) if hasattr(self, "devicePixelRatioF") else 1.0
        except Exception:
            pass

    def _on_screen_changed(self, screen):
        """Ripristina/clampa le dimensioni logiche della finestra alla `availableGeometry()` del nuovo monitor."""
        if screen is None or self.isMaximized() or self.isFullScreen():
            return
        self._in_screen_transition = True
        QTimer.singleShot(0, lambda s=screen: self._clamp_to_screen(s))

    def _clamp_to_screen(self, screen=None):
        """Adatta la finestra alla geometria disponibile del monitor attivo evitando espansioni da cambio DPI."""
        try:
            scr = screen or self.screen() or QApplication.primaryScreen()
            if scr is None or self.isMaximized() or self.isFullScreen():
                return
            avail = scr.availableGeometry()
            if avail.width() <= 0 or avail.height() <= 0:
                return

            max_w = max(640, avail.width() - 16)
            max_h = max(440, avail.height() - 16)
            eff_min_w = min(_MIN_W, max_w)
            eff_min_h = min(_MIN_H, max_h)
            if self.minimumWidth() != eff_min_w or self.minimumHeight() != eff_min_h:
                self.setMinimumSize(eff_min_w, eff_min_h)

            pref = getattr(self, "_preferred_size", None)
            pref_w = pref.width() if isinstance(pref, QSize) and pref.width() > 0 else _DEFAULT_W
            pref_h = pref.height() if isinstance(pref, QSize) and pref.height() > 0 else _DEFAULT_H

            target_w = max(eff_min_w, min(pref_w, max_w))
            target_h = max(eff_min_h, min(pref_h, max_h))

            if self.width() != target_w or self.height() != target_h:
                self.resize(target_w, target_h)

            # Mantiene la finestra visibile dentro i margini del nuovo schermo
            x = min(max(self.x(), avail.x()), avail.x() + max(0, avail.width() - target_w))
            y = min(max(self.y(), avail.y()), avail.y() + max(0, avail.height() - target_h))
            if x != self.x() or y != self.y():
                self.move(x, y)

            self._last_screen_name = scr.name()
            self._last_dpr = float(self.devicePixelRatioF()) if hasattr(self, "devicePixelRatioF") else 1.0
        finally:
            self._in_screen_transition = False

    def showEvent(self, event):
        super().showEvent(event)
        self._hook_screen_changes()
        self._update_metrics()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() <= 54:
            self._drag_press_global = event.globalPosition().toPoint()
            self._drag_pos = self._drag_press_global - self.frameGeometry().topLeft()
            event.accept()

        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if event.buttons() == Qt.MouseButton.LeftButton and getattr(self, "_drag_pos", None) is not None:
            cur_global = event.globalPosition().toPoint()
            press_pt = getattr(self, "_drag_press_global", None)
            if press_pt is not None and (cur_global - press_pt).manhattanLength() >= QApplication.startDragDistance():
                wh = self.windowHandle()
                if wh is not None and wh.startSystemMove():
                    self._drag_pos = None
                    self._drag_press_global = None
                    event.accept()
                    return
            self.move(cur_global - self._drag_pos)
            event.accept()

        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_pos = None
        self._drag_press_global = None
        super().mouseReleaseEvent(event)

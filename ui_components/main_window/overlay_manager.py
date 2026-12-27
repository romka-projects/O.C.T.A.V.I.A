"""
ui_components/main_window/overlay_manager.py — Gestore centralizzato degli overlay modali/fluttuanti dell'HUD (Setup, Remote, Customize, Audio, Memoria, Plugin, Conferma).
"""
from __future__ import annotations

from ui_components.main_window._shared import *  # noqa: F401, F403


class OverlayManagerMixin:
    """Gestore centralizzato degli overlay modali/fluttuanti dell'HUD (Setup, Remote, Customize, Audio, Memoria, Plugin, Conferma)."""

    def _open_remote(self):
        if not self.on_remote_clicked:
            self.write_log("SYS: Dashboard not running — remote unavailable.")
            return

        result = self.on_remote_clicked()
        if not result:
            self.write_log("SYS: Could not generate remote key.")
            return

        url    = result[0]
        key    = result[1]
        auto   = result[2] if len(result) >= 3 else ""
        manual = result[3] if len(result) >= 4 else url
        info_provider = result[4] if len(result) >= 5 and callable(result[4]) else None
        if self._remote_overlay:
            self._remote_overlay._do_close()

        cw  = self.centralWidget()
        ow, oh = RemoteKeyOverlay._OW, RemoteKeyOverlay._OH
        ov  = RemoteKeyOverlay(url, key, auto_login_url=auto, manual_url=manual,
                               expiry_secs=600, parent=cw,
                               remote_info_provider=info_provider)

        ov.set_new_key_callback(self.on_remote_clicked)
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,

        )
        ov.closed.connect(lambda: setattr(self, '_remote_overlay', None))
        ov.show()
        self._replace_overlay("_remote_overlay", ov)
        self.write_log(f"SYS: Remote key generated — manual: {manual or url}")

    def _open_customize(self):
        cfg = _read_full_config()
        if self._customize_overlay:
            self._customize_overlay.hide()

        cw = self.centralWidget()
        ov = CustomizeOverlay(
            cfg.get("assistant_name", "Octavia") or "Octavia",
            cfg.get("user_name", ""),
            cfg.get("ui_color", "") or DEFAULT_UI_COLOR,
            bg_style=cfg.get("bg_style", "") or self._bg_style,
            parent=cw,

        )
        ow, oh = CustomizeOverlay._OW, CustomizeOverlay._OH
        oh = min(oh, cw.height() - 16)
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,

        )
        ov.on_preview = self._preview_ui_color
        ov.saved.connect(self._apply_name_update)
        ov.show()
        self._replace_overlay("_customize_overlay", ov)

    def _replace_overlay(self, attr_name: str, new_ov) -> None:
        """Chiude e distrugge (deleteLater) il vecchio overlay prima di sostituirlo, evitando memory leak Qt."""
        old = getattr(self, attr_name, None)
        if old is not None and old is not new_ov:
            try:
                old.hide()
                old.deleteLater()
            except Exception:
                pass
        setattr(self, attr_name, new_ov)

    def _centre_overlay(self, ov) -> None:
        """Posiziona un overlay fluttuante al centro dell'HUD e lo mostra."""
        cw = self.centralWidget()
        ov.adjustSize()
        ov.setGeometry(
            max(0, (cw.width()  - ov.width())  // 2),
            max(0, (cw.height() - ov.height()) // 2),
            ov.width(), ov.height(),

        )
        ov.show()
        ov.raise_()

    def _open_audio_devices(self):
        ov = AudioDeviceOverlay(parent=self.centralWidget())
        ov.picked.connect(self._on_audio_devices_applied)
        self._centre_overlay(ov)
        self._replace_overlay("_audio_overlay", ov)            # mantiene un riferimento per evitarne la garbage collection

    def _on_audio_devices_applied(self):
        self.write_log("SYS: Audio devices updated.")
        if self.on_audio_device_change:
            self.on_audio_device_change()

    def _open_memory_panel(self):
        ov = MemoryOverlay(parent=self.centralWidget())
        self._centre_overlay(ov)
        self._replace_overlay("_memory_overlay", ov)

    def _show_confirm_banner(self, title: str, detail: str):
        self._hide_confirm_banner()
        ov = ConfirmBanner(title, detail, parent=self.centralWidget())
        ov.answered.connect(self._on_confirm_answered)
        self._centre_overlay(ov)
        self._confirm_overlay = ov

    def _hide_confirm_banner(self):
        ov = getattr(self, "_confirm_overlay", None)
        if ov is not None:
            ov.hide()
            ov.deleteLater()
            self._confirm_overlay = None

    def _on_confirm_answered(self, accepted: bool):
        # Rimuove prima il banner: core.confirm.resolve() potrebbe stare per
        # arrestare il sistema, e un widget attivo a metà di un callback non è la condizione
        # ideale quando ciò avviene.
        self._hide_confirm_banner()
        try:
            from core.confirm import resolve
            resolve(bool(accepted))

        except Exception as e:
            self.write_log(f"ERR: Confirmation failed — {e}")

    def _open_plugin_manager(self):
        plugins = self.get_plugins() if self.get_plugins else []
        cw = self.centralWidget()
        ov = PluginManagerOverlay(plugins, parent=cw)
        if hasattr(self, "_run_hud_hot_reload"):
            ov.reload_requested.connect(self._run_hud_hot_reload)
            ov.plugin_toggled.connect(lambda _n, _en: self._run_hud_hot_reload())
        ov.adjustSize()
        ov.setGeometry(
            (cw.width()  - ov.width())  // 2,
            (cw.height() - ov.height()) // 2,
            ov.width(), ov.height(),
        )
        ov.show()
        ov.raise_()
        self._replace_overlay("_plugin_manager_overlay", ov)   # mantiene un riferimento per evitarne la garbage collection

    def _open_plugin_settings(self):
        sections = self.get_plugin_settings() if self.get_plugin_settings else []
        cw = self.centralWidget()
        ov = PluginSettingsOverlay(sections, parent=cw)
        ow = PluginSettingsOverlay._OW
        oh = min(560, cw.height() - 16)
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,

        )
        ov.show()
        ov.raise_()
        self._replace_overlay("_plugin_settings_overlay", ov)   # mantiene un riferimento per evitarne la garbage collection

    def _check_config(self) -> bool:
        from memory.config_manager import config_exists, load_api_keys
        if not config_exists():
            return False
        try:
            d = load_api_keys()
            return bool(d.get("gemini_api_key")) and bool(d.get("os_system"))
        except Exception:
            return False

    def _show_setup(self):
        ov = SetupOverlay(self.centralWidget())
        cw = self.centralWidget()
        ow, oh = 460, 390
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,

        )
        ov.done.connect(self._on_setup_done)
        ov.show()
        self._replace_overlay("_overlay", ov)

    def _on_setup_done(self, key: str, os_name: str):
        from memory.config_manager import update_config_atomic
        update_config_atomic({"gemini_api_key": key, "os_system": os_name})
        self._ready = True
        if self._overlay:
            self._overlay.hide()
            self._overlay.deleteLater()
            self._overlay = None

        self._apply_state("LISTENING")
        self._assistant_name = _read_full_config().get("assistant_name", "Octavia") or "Octavia"
        self.write_log(f"SYS: Initialised. OS={os_name.upper()}. {self._assistant_name} online.")

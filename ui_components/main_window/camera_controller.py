"""
ui_components/main_window/camera_controller.py — Controller dedicato per lo streaming webcam e anteprima fotocamera sull'HUD.
"""
from __future__ import annotations

from ui_components.main_window._shared import *  # noqa: F401, F403


class CameraControllerMixin:
    """Controller dedicato per lo streaming webcam e anteprima fotocamera sull'HUD."""

    def _show_camera_frame(self, img_bytes: bytes):
        """Slot — visualizza l'overlay di anteprima della fotocamera (thread principale)."""
        self._cam_preview.show_frame(img_bytes)
        cw = self.centralWidget()
        pw = _CameraPreview._W
        ph = self._cam_preview.height()
        self._cam_preview.setGeometry(
            cw.width() - _RIGHT_W - pw - 12,
            cw.height() - ph - 28,
            pw, ph,

        )

    def _on_cam_stream(self, start: bool) -> None:
        if start:
            self._hud_cam_stack.setCurrentIndex(1)

        else:
            self._hud_cam_stack.setCurrentIndex(0)
            self._cam_live_lbl.clear()

    def _on_cam_frame(self, data: bytes) -> None:
        px = QPixmap()
        px.loadFromData(data)
        if not px.isNull():
            w, h = self._cam_live_lbl.width(), self._cam_live_lbl.height()
            if w > 1 and h > 1:
                self._cam_live_lbl.setPixmap(
                    px.scaled(w, h,
                              Qt.AspectRatioMode.KeepAspectRatio,
                              Qt.TransformationMode.SmoothTransformation)

                )

    def start_camera_stream(self) -> None:
        self._cam_stop.clear()
        self._cam_stream_sig.emit(True)
        t = threading.Thread(target=self._cam_loop, daemon=True, name="cam-stream")
        t.start()

    def _cam_loop(self) -> None:
        cap = None
        try:
            import cv2
            # Riutilizza l'indice della fotocamera rilevato da screen_processor (in cache in api_keys.json)
            cam_idx = 0
            try:
                import json as _j
                from memory.config_manager import load_api_keys
                cfg = load_api_keys()
                cam_idx = int(cfg.get("camera_index", 0))

            except Exception:
                pass

            try:
                backend = cv2.CAP_DSHOW if _OS == "Windows" else cv2.CAP_ANY

            except AttributeError:
                backend = 0

            cap = cv2.VideoCapture(cam_idx, backend)
            if not cap.isOpened():
                cap.release()
                cap = cv2.VideoCapture(0)

            if not cap.isOpened():
                return

            # frame di riscaldamento/inizializzazione
            for _ in range(5):
                cap.read()

            while not self._cam_stop.wait(0.033) and cap.isOpened():
                ret, frame = cap.read()
                if ret and frame is not None:
                    _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 65])
                    self._cam_frame_sig.emit(buf.tobytes())

        except Exception as e:
            print(f"[Camera] Stream error: {e}")

        finally:
            if cap is not None:
                try:
                    cap.release()

                except Exception:
                    pass

            self._cam_stream_sig.emit(False)

    def stop_camera_stream(self) -> None:
        self._cam_stop.set()

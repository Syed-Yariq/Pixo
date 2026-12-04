"""Screen capture utilities: Snip, Full Screenshot, MP4 Screen Recording, and Color Picker."""

from __future__ import annotations

import io
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtGui import QCursor, QImage
from PyQt6.QtWidgets import QApplication

from pixo.config import get_shelf_dir

if TYPE_CHECKING:
    from PIL import Image


def _capture_dir(kind: str = "Screenshots") -> Path:
    base = Path.home() / ("Videos" if kind == "Recordings" else "Pictures") / "Pixo"
    try:
        base.mkdir(parents=True, exist_ok=True)
        return base
    except OSError:
        d = get_shelf_dir()
        d.mkdir(parents=True, exist_ok=True)
        return d


class CaptureService(QObject):
    screenshot_saved = pyqtSignal(str)  # path
    screenshot_image = pyqtSignal(QImage, str)  # image, label
    recording_started = pyqtSignal()
    recording_tick = pyqtSignal(int)  # elapsed seconds
    recording_saved = pyqtSignal(str)  # path
    color_picked = pyqtSignal(str)  # #RRGGBB
    error_occurred = pyqtSignal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._rec_running = False
        self._rec_thread: Optional[threading.Thread] = None

    @property
    def is_recording(self) -> bool:
        return self._rec_running

    def launch_snip(self) -> None:
        """Open native Windows Snipping Tool area selector."""
        try:
            os.startfile("ms-screenclip:")
        except Exception:
            try:
                subprocess.Popen(["snippingtool", "/clip"])
            except Exception as exc:
                self.error_occurred.emit(f"Could not open Snipping Tool: {exc}")

    def capture_fullscreen(self, monitor_index: int = 0) -> None:
        try:
            import mss
            from PIL import Image

            with mss.mss() as sct:
                mons = sct.monitors
                idx = monitor_index + 1 if 1 <= monitor_index + 1 < len(mons) else 1
                raw = sct.grab(mons[idx])
                img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

            out_dir = _capture_dir("Screenshots")
            fname = f"Pixo_{time.strftime('%Y%m%d_%H%M%S')}.png"
            out_path = out_dir / fname
            img.save(str(out_path), "PNG")

            qimg = self._copy_pil_to_clipboard(img)
            self.screenshot_image.emit(qimg, fname)
            self.screenshot_saved.emit(str(out_path))
        except Exception as exc:
            self.error_occurred.emit(f"Screenshot failed: {exc}")

    @staticmethod
    def _copy_pil_to_clipboard(img: "Image.Image") -> QImage:
        import win32clipboard

        qimg = QImage(
            img.tobytes("raw", "RGB"),
            img.width,
            img.height,
            img.width * 3,
            QImage.Format.Format_RGB888,
        ).copy()

        # 1) Native Windows CF_DIB via win32clipboard (persists even when tool window hides/shows)
        wrote_win32 = False
        try:
            bmp_buf = io.BytesIO()
            img.convert("RGB").save(bmp_buf, "BMP")
            dib_data = bmp_buf.getvalue()[14:]  # strip 14-byte BMP file header
            for _ in range(4):
                try:
                    win32clipboard.OpenClipboard()
                    win32clipboard.EmptyClipboard()
                    win32clipboard.SetClipboardData(win32clipboard.CF_DIB, dib_data)
                    win32clipboard.CloseClipboard()
                    wrote_win32 = True
                    break
                except Exception:
                    try:
                        win32clipboard.CloseClipboard()
                    except Exception:
                        pass
                    time.sleep(0.03)
        except Exception:
            pass

        # 2) Qt fallback if win32clipboard wasn't available
        if not wrote_win32:
            cb = QApplication.clipboard()
            if cb is not None:
                cb.setImage(qimg)
        return qimg

    def toggle_recording(self, monitor_index: int = 0) -> None:
        if self._rec_running:
            self.stop_recording()
        else:
            self.start_recording(monitor_index)

    def start_recording(self, monitor_index: int = 0) -> None:
        if self._rec_running:
            return
        self._rec_running = True
        self.recording_started.emit()
        self._rec_thread = threading.Thread(
            target=self._record_worker, args=(monitor_index,), daemon=True
        )
        self._rec_thread.start()

    def stop_recording(self) -> None:
        self._rec_running = False

    def _record_worker(self, monitor_index: int) -> None:
        out_dir = _capture_dir("Recordings")
        out_path = out_dir / f"Recording_{time.strftime('%Y%m%d_%H%M%S')}.mp4"
        container = None
        try:
            import av
            import mss
            import numpy as np

            with mss.mss() as sct:
                mons = sct.monitors
                idx = monitor_index + 1 if 1 <= monitor_index + 1 < len(mons) else 1
                mon = mons[idx]
                w = mon["width"] - (mon["width"] % 2)
                h = mon["height"] - (mon["height"] % 2)
                fps = 20

                container = av.open(str(out_path), mode="w", format="mp4")
                stream = container.add_stream("libx264", rate=fps)
                stream.width = w
                stream.height = h
                stream.pix_fmt = "yuv420p"
                stream.options = {"preset": "ultrafast", "crf": "23"}

                t0 = time.monotonic()
                last_sec = -1
                frame_interval = 1.0 / fps
                next_t = t0

                while self._rec_running:
                    now = time.monotonic()
                    elapsed = int(now - t0)
                    if elapsed != last_sec:
                        last_sec = elapsed
                        self.recording_tick.emit(elapsed)

                    raw = sct.grab(mon)
                    arr = np.asarray(raw, dtype=np.uint8)[:h, :w, :3]  # BGR
                    frame = av.VideoFrame.from_ndarray(arr, format="bgr24")
                    for pkt in stream.encode(frame):
                        container.mux(pkt)

                    next_t += frame_interval
                    sleep_for = next_t - time.monotonic()
                    if sleep_for > 0:
                        time.sleep(sleep_for)
                    else:
                        next_t = time.monotonic()

                for pkt in stream.encode():
                    container.mux(pkt)
                container.close()
                container = None
            self.recording_saved.emit(str(out_path))
        except Exception as exc:
            if container is not None:
                try:
                    container.close()
                except Exception:
                    pass
            self._rec_running = False
            self.error_occurred.emit(f"Recording failed: {exc}")

    def pick_cursor_color(self) -> None:
        """Grab color under cursor and copy #RRGGBB to clipboard."""
        try:
            import mss

            pos = QCursor.pos()
            with mss.mss() as sct:
                raw = sct.grab({"left": pos.x(), "top": pos.y(), "width": 1, "height": 1})
                b, g, r = raw.bgra[0], raw.bgra[1], raw.bgra[2]
            hex_color = f"#{r:02X}{g:02X}{b:02X}"
            cb = QApplication.clipboard()
            if cb is not None:
                cb.setText(hex_color)
            self.color_picked.emit(hex_color)
        except Exception as exc:
            self.error_occurred.emit(f"Color pick failed: {exc}")

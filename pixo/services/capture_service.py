"""Screen capture utilities: Snip, Full Screenshot, MP4 Screen Recording, and Color Picker."""

from __future__ import annotations

import ctypes
import os
import subprocess
import threading
import time
from ctypes import wintypes
from pathlib import Path
from typing import Optional

from PyQt6.QtCore import QBuffer, QIODevice, QObject, pyqtSignal
from PyQt6.QtGui import QCursor, QGuiApplication, QImage
from PyQt6.QtWidgets import QApplication

from pixo.config import get_shelf_dir


def _grab_win32_bgra(x: int, y: int, w: int, h: int) -> bytes:
    """Capture desktop rectangle (physical pixels) as tightly-packed BGRX bytes via GDI BitBlt."""
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    hdc_screen = user32.GetDC(0)
    hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
    hbmp = gdi32.CreateCompatibleBitmap(hdc_screen, w, h)
    old_obj = gdi32.SelectObject(hdc_mem, hbmp)
    try:
        # SRCCOPY (0x00CC0020) | CAPTUREBLT (0x40000000)
        gdi32.BitBlt(hdc_mem, 0, 0, w, h, hdc_screen, x, y, 0x40CC0020)

        class _BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD),
                ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        bmi = _BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.biWidth = w
        bmi.biHeight = -h  # top-down DIB
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = 0  # BI_RGB
        buf = (ctypes.c_ubyte * (w * h * 4))()
        gdi32.GetDIBits(hdc_mem, hbmp, 0, h, buf, ctypes.byref(bmi), 0)
        return bytes(buf)
    finally:
        gdi32.SelectObject(hdc_mem, old_obj)
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(0, hdc_screen)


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
            screens = QGuiApplication.screens()
            if not screens:
                raise RuntimeError("No display screen found")
            scr = screens[monitor_index] if 0 <= monitor_index < len(screens) else screens[0]
            qimg = scr.grabWindow(0).toImage()
            if qimg.isNull():
                raise RuntimeError("Empty screen capture")

            out_dir = _capture_dir("Screenshots")
            fname = f"Pixo_{time.strftime('%Y%m%d_%H%M%S')}.png"
            out_path = out_dir / fname
            qimg.save(str(out_path), "PNG")

            self._copy_qimage_to_clipboard(qimg)
            self.screenshot_image.emit(qimg, fname)
            self.screenshot_saved.emit(str(out_path))
        except Exception as exc:
            self.error_occurred.emit(f"Screenshot failed: {exc}")

    @staticmethod
    def _copy_qimage_to_clipboard(qimg: QImage) -> None:
        # 1) Native Windows CF_DIB via ctypes (persists even when tool window hides/shows)
        wrote_win32 = False
        try:
            buf = QBuffer()
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            qimg.convertToFormat(QImage.Format.Format_RGB888).save(buf, "BMP")
            dib_data = bytes(buf.data())[14:]
            if dib_data:
                user32 = ctypes.windll.user32
                k32 = ctypes.windll.kernel32
                k32.GlobalAlloc.restype = wintypes.HGLOBAL
                k32.GlobalLock.restype = ctypes.c_void_p
                for _ in range(4):
                    if user32.OpenClipboard(0):
                        try:
                            user32.EmptyClipboard()
                            hmem = k32.GlobalAlloc(0x0042, len(dib_data))
                            if hmem:
                                ptr = k32.GlobalLock(hmem)
                                if ptr:
                                    ctypes.memmove(ptr, dib_data, len(dib_data))
                                    k32.GlobalUnlock(hmem)
                                    user32.SetClipboardData(8, hmem)  # CF_DIB = 8
                                    wrote_win32 = True
                        finally:
                            user32.CloseClipboard()
                        if wrote_win32:
                            break
                    time.sleep(0.03)
        except Exception:
            pass

        # 2) Qt fallback
        if not wrote_win32:
            cb = QApplication.clipboard()
            if cb is not None:
                cb.setImage(qimg)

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
            try:
                import av
                import numpy as np
            except ImportError:
                self._rec_running = False
                self.error_occurred.emit("Install optional PyAV ('pip install av numpy') for MP4 recording")
                return

            screens = QGuiApplication.screens()
            if not screens:
                raise RuntimeError("No display screen found")
            scr = screens[monitor_index] if 0 <= monitor_index < len(screens) else screens[0]
            geo = scr.geometry()
            dpr = scr.devicePixelRatio()
            rx = int(round(geo.x() * dpr))
            ry = int(round(geo.y() * dpr))
            rw = int(round(geo.width() * dpr))
            rh = int(round(geo.height() * dpr))
            w = rw - (rw % 2)
            h = rh - (rh % 2)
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

                raw = _grab_win32_bgra(rx, ry, rw, rh)
                arr = np.frombuffer(raw, dtype=np.uint8).reshape((rh, rw, 4))[:h, :w, :3]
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
            pos = QCursor.pos()
            scr = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
            if scr is None:
                raise RuntimeError("No screen available")
            geo = scr.geometry()
            c = scr.grabWindow(0, pos.x() - geo.x(), pos.y() - geo.y(), 1, 1).toImage().pixelColor(0, 0)
            hex_color = f"#{c.red():02X}{c.green():02X}{c.blue():02X}"
            cb = QApplication.clipboard()
            if cb is not None:
                cb.setText(hex_color)
            self.color_picked.emit(hex_color)
        except Exception as exc:
            self.error_occurred.emit(f"Color pick failed: {exc}")

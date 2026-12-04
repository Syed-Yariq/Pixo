"""Windows Global System Media Transport Controls (GSMTC) service."""

from __future__ import annotations

import base64
import json
import queue
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtGui import QImage, QPixmap


_BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent.parent))
_BUNDLED_HELPER = _BASE_DIR / "pixo" / "services" / "media_helper.ps1"
HELPER_PATH = _BUNDLED_HELPER if _BUNDLED_HELPER.exists() else Path(__file__).with_name("media_helper.ps1")


@dataclass
class MediaInfo:
    active: bool = False
    title: str = ""
    artist: str = ""
    album: str = ""
    app: str = ""
    status: str = "Stopped"
    position: int = 0
    duration: int = 0
    thumbnail_b64: str = ""

    @property
    def is_playing(self) -> bool:
        return self.status == "Playing"

    @property
    def app_display(self) -> str:
        raw = self.app or ""
        if "Spotify" in raw:
            return "Spotify"
        if "chrome" in raw.lower():
            return "Chrome"
        if "brave" in raw.lower():
            return "Brave"
        if "msedge" in raw.lower():
            return "Edge"
        if "firefox" in raw.lower():
            return "Firefox"
        if "vlc" in raw.lower():
            return "VLC"
        if "foobar" in raw.lower():
            return "foobar2000"
        if "AppleMusic" in raw or "iTunes" in raw:
            return "Apple Music"
        if "!" in raw:
            raw = raw.split("!")[0]
        return raw.replace(".exe", "").strip() or "Media"

    def to_pixmap(self) -> Optional[QPixmap]:
        if not self.thumbnail_b64:
            return None
        try:
            raw = base64.b64decode(self.thumbnail_b64)
            img = QImage.fromData(raw)
            if img.isNull():
                import io
                from PIL import Image

                pil_img = Image.open(io.BytesIO(raw)).convert("RGBA")
                w, h = pil_img.size
                img = QImage(
                    pil_img.tobytes("raw", "RGBA"),
                    w,
                    h,
                    w * 4,
                    QImage.Format.Format_RGBA8888,
                ).copy()
            if img.isNull():
                return None
            return QPixmap.fromImage(img)
        except Exception:
            return None


class MediaService(QThread):
    media_updated = pyqtSignal(object)  # emits MediaInfo

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._cmd_queue: "queue.Queue[str]" = queue.Queue()
        self._running = True
        self._proc: Optional[subprocess.Popen] = None

    def send_command(self, cmd: str) -> None:
        self._cmd_queue.put(cmd)

    def play_pause(self) -> None:
        self.send_command("playpause")

    def next_track(self) -> None:
        self.send_command("next")

    def prev_track(self) -> None:
        self.send_command("prev")

    def seek(self, seconds: int) -> None:
        self.send_command(f"seek:{max(0, int(seconds))}")

    def stop(self) -> None:
        self._running = False
        self._cmd_queue.put("quit")
        self.wait(2000)

    def _start_proc(self) -> Optional[subprocess.Popen]:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        try:
            return subprocess.Popen(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(HELPER_PATH),
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=creationflags,
            )
        except Exception:
            return None

    def run(self) -> None:
        self._proc = self._start_proc()
        while self._running:
            if self._proc is None or self._proc.poll() is not None:
                self.msleep(1500)
                if not self._running:
                    break
                self._proc = self._start_proc()
                continue

            try:
                cmd = self._cmd_queue.get(timeout=1.0)
            except queue.Empty:
                cmd = "poll"

            if cmd == "quit" or not self._running:
                try:
                    if self._proc.stdin:
                        self._proc.stdin.write("quit\n")
                        self._proc.stdin.flush()
                except Exception:
                    pass
                break

            try:
                assert self._proc.stdin is not None and self._proc.stdout is not None
                self._proc.stdin.write(cmd + "\n")
                self._proc.stdin.flush()
                line = self._proc.stdout.readline()
                if not line:
                    continue
                data = json.loads(line.strip())
                info = MediaInfo(
                    active=bool(data.get("active", False)),
                    title=data.get("title", "") or "",
                    artist=data.get("artist", "") or "",
                    album=data.get("album", "") or "",
                    app=data.get("app", "") or "",
                    status=data.get("status", "Stopped") or "Stopped",
                    position=int(data.get("position", 0) or 0),
                    duration=int(data.get("duration", 0) or 0),
                    thumbnail_b64=data.get("thumbnail", "") or "",
                )
                self.media_updated.emit(info)
            except Exception:
                self.msleep(500)

        if self._proc is not None:
            try:
                self._proc.terminate()
            except Exception:
                pass

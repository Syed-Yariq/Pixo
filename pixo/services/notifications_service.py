"""Notifications aggregator: Windows Toast history + live Pixo system events."""

from __future__ import annotations

import ctypes
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Set

from PyQt6.QtCore import QObject, pyqtSignal


_KNOWN_APP_NAMES: Dict[str, str] = {
    "whatsapp": "WhatsApp",
    "whatsappdesktop": "WhatsApp",
    "msteams": "Microsoft Teams",
    "teams": "Microsoft Teams",
    "discord": "Discord",
    "telegram": "Telegram",
    "telegramdesktop": "Telegram",
    "chrome": "Google Chrome",
    "msedge": "Microsoft Edge",
    "firefox": "Firefox",
    "spotifymusic": "Spotify",
    "spotify": "Spotify",
    "outlook": "Outlook",
    "slack": "Slack",
    "windows.defender": "Windows Security",
    "secHealthUI": "Windows Security",
    "explorer": "File Explorer",
    "snippingtool": "Snipping Tool",
    "screenSketch": "Snipping Tool",
}

_APP_BRAND_COLORS: Dict[str, str] = {
    "whatsapp": "#22C55E",
    "microsoft teams": "#6366F1",
    "discord": "#5865F2",
    "telegram": "#38BDF8",
    "spotify": "#1DB954",
    "google chrome": "#F59E0B",
    "microsoft edge": "#0EA5E9",
    "outlook": "#3B82F6",
    "slack": "#EC4899",
    "microphone": "#F59E0B",
    "capture": "#818CF8",
    "recorder": "#FB7185",
    "focus timer": "#34D399",
    "phone transfer": "#38BDF8",
}


_APP_LAUNCH_PROTOCOLS: Dict[str, str] = {
    "whatsapp": "whatsapp:",
    "discord": "discord:",
    "telegram": "tg:",
    "spotify": "spotify:",
    "microsoft teams": "msteams:",
    "teams": "msteams:",
    "slack": "slack:",
    "google chrome": "chrome",
    "chrome": "chrome",
    "microsoft edge": "msedge",
    "edge": "msedge",
    "firefox": "firefox",
    "outlook": "outlook:",
    "file explorer": "explorer",
    "explorer": "explorer",
    "windows security": "windowsdefender:",
    "snipping tool": "ms-screenclip:",
}


def _focus_app_window(tokens: List[str]) -> bool:
    """Find a top-level window matching any token and bring it to foreground."""
    if os.name != "nt" or not tokens:
        return False
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    own_pid = os.getpid()
    matches: List[int] = []

    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

    def _exe_stem_for_pid(pid: int) -> str:
        h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(512)
            sz = ctypes.c_uint(512)
            if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(sz)):
                return Path(buf.value).stem.lower()
        finally:
            kernel32.CloseHandle(h)
        return ""

    @WNDENUMPROC
    def _cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        tbuf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, tbuf, length + 1)
        title = tbuf.value.strip()
        if not title or title == "Pixo":
            return True
        pid = ctypes.c_uint(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == own_pid or pid.value == 0:
            return True
        title_l = title.lower()
        exe_l = _exe_stem_for_pid(pid.value)
        if exe_l in ("applicationframehost", "explorer"):
            hay = title_l
        else:
            hay = f"{exe_l} {title_l}"
        if any(tok in hay for tok in tokens):
            matches.append(hwnd)
            return False
        return True

    user32.EnumWindows(_cb, 0)
    if not matches:
        return False

    hwnd = matches[0]
    try:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        else:
            user32.ShowWindow(hwnd, 5)  # SW_SHOW
        fg = user32.GetForegroundWindow()
        cur_tid = kernel32.GetCurrentThreadId()
        fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        attached = False
        if fg_tid and fg_tid != cur_tid:
            attached = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
        try:
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(cur_tid, fg_tid, False)
        return True
    except Exception:
        return False


def open_notification_app(app_name: str, handler_id: str = "") -> bool:
    """Activate or launch the Windows application associated with a notification."""
    if os.name != "nt":
        return False
    hid = (handler_id or "").strip()
    app_l = (app_name or "").strip().lower()

    tokens: List[str] = []
    if app_l and len(app_l) >= 3 and app_l not in ("windows", "system"):
        tokens.append(app_l)
        for part in re.split(r"[\s._\-]+", app_l):
            if len(part) >= 4 and part not in ("microsoft", "windows", "desktop", "apps", "app"):
                if part not in tokens:
                    tokens.append(part)

    # 1) Bring an already-running visible window for this app to the foreground
    if _focus_app_window(tokens):
        return True

    # 2) Direct UWP / Start Menu AUMID via shell:AppsFolder
    if hid and ("!" in hid or "." in hid) and not hid.lower().endswith(".exe"):
        try:
            os.startfile(f"shell:AppsFolder\\{hid}")
            return True
        except OSError:
            pass

    # 3) Direct executable path in handler_id
    if hid and (":" in hid or "\\" in hid) and os.path.exists(hid):
        try:
            os.startfile(hid)
            return True
        except OSError:
            pass

    # 4) Discord Squirrel updater or known URI protocol / app executable
    if "discord" in app_l or "discord" in hid.lower():
        disc_upd = Path(os.environ.get("LOCALAPPDATA", "")) / "Discord" / "Update.exe"
        if disc_upd.exists():
            try:
                subprocess.Popen(
                    [str(disc_upd), "--processStart", "Discord.exe"],
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
                )
                return True
            except OSError:
                pass

    proto = _APP_LAUNCH_PROTOCOLS.get(app_l)
    if proto:
        try:
            os.startfile(proto)
            return True
        except OSError:
            pass

    # 5) Query Start Menu AppsFolder by display name as last resort
    if app_l and app_l not in ("windows", "system"):
        try:
            safe = app_l.replace("'", "''")
            ps = (
                f"$m = Get-StartApps | Where-Object {{ $_.Name -like '*{safe}*' }} | Select-Object -First 1 -ExpandProperty AppID; "
                "if ($m) { $m }"
            )
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                capture_output=True,
                text=True,
                timeout=3,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            )
            appid = (res.stdout or "").strip()
            if appid:
                os.startfile(f"shell:AppsFolder\\{appid}")
                return True
        except Exception:
            pass
    return False


def format_relative_time(epoch_ts: float) -> str:
    diff = max(0, int(time.time() - epoch_ts))
    if diff < 60:
        return "now"
    if diff < 3600:
        return f"{diff // 60}m"
    if diff < 86400:
        return f"{diff // 3600}h"
    return f"{diff // 86400}d"


def app_brand_color(app_name: str) -> str:
    return _APP_BRAND_COLORS.get(app_name.lower().strip(), "#64748B")


@dataclass
class NotchNotification:
    uid: str
    app: str
    title: str
    body: str
    arrival_epoch: float
    source: str = "system"  # "windows" or "system"
    unread: bool = True
    handler_id: str = ""

    @property
    def rel_time(self) -> str:
        return format_relative_time(self.arrival_epoch)

    @property
    def timestamp_str(self) -> str:
        return self.rel_time


class NotificationsService(QObject):
    notifications_changed = pyqtSignal()
    toast_pushed = pyqtSignal(object)  # NotchNotification
    _win_rows_ready = pyqtSignal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.items: List[NotchNotification] = []
        self._seen_win_ids: Set[str] = set()
        self.dnd_enabled = False
        self._wpn_db = (
            Path(os.environ.get("LOCALAPPDATA", ""))
            / "Microsoft"
            / "Windows"
            / "Notifications"
            / "wpndatabase.db"
        )
        self._initial_sync_done = False
        self._polling_win = False
        self._last_wpn_sig = None
        self._win_rows_ready.connect(self._on_win_rows_ready)

    def push(self, app: str, title: str, body: str = "", show_toast: bool = True) -> None:
        uid = f"sys_{time.time_ns()}"
        item = NotchNotification(
            uid=uid,
            app=app,
            title=title,
            body=body,
            arrival_epoch=time.time(),
            source="system",
            unread=True,
        )
        self.items.insert(0, item)
        self.items = self.items[:40]
        self.notifications_changed.emit()
        if show_toast and not self.dnd_enabled:
            self.toast_pushed.emit(item)

    def mark_all_read(self) -> None:
        changed = False
        for it in self.items:
            if it.unread:
                it.unread = False
                changed = True
        if changed:
            self.notifications_changed.emit()

    def clear_all(self) -> None:
        self.items.clear()
        self.notifications_changed.emit()

    @property
    def unread_count(self) -> int:
        return sum(1 for it in self.items if it.unread)

    def poll_windows_notifications(self) -> None:
        """Read recent Windows toast notifications from wpndatabase.db asynchronously."""
        if self._polling_win:
            return
        self._polling_win = True
        threading.Thread(target=self._poll_windows_worker, daemon=True).start()

    def _poll_windows_worker(self) -> None:
        try:
            if not self._wpn_db.exists():
                self._win_rows_ready.emit(None)
                return
            wal = Path(str(self._wpn_db) + "-wal")
            sig = (
                self._wpn_db.stat().st_mtime_ns,
                wal.stat().st_mtime_ns if wal.exists() else 0,
            )
            if self._initial_sync_done and sig == self._last_wpn_sig:
                self._win_rows_ready.emit(None)
                return
            self._last_wpn_sig = sig

            with tempfile.TemporaryDirectory() as tmpdir:
                copy_db = Path(tmpdir) / "wpn.db"
                shutil.copy2(self._wpn_db, copy_db)
                for ext in ("-wal", "-shm"):
                    side = Path(str(self._wpn_db) + ext)
                    if side.exists():
                        try:
                            shutil.copy2(side, Path(str(copy_db) + ext))
                        except OSError:
                            pass

                conn = sqlite3.connect(str(copy_db))
                cur = conn.cursor()

                # Try reading Windows-registered DisplayName per HandlerId from HandlerAssets
                display_map: Dict[int, str] = {}
                try:
                    cur.execute(
                        "SELECT HandlerId, AssetValue FROM HandlerAssets WHERE AssetKey = 'DisplayName'"
                    )
                    for hid, val in cur.fetchall():
                        if val and not str(val).startswith("ms-resource:"):
                            display_map[int(hid)] = str(val).strip()
                except sqlite3.Error:
                    pass

                cur.execute(
                    """
                    SELECT n.Id, n.HandlerId, COALESCE(h.PrimaryId, 'Windows'), n.Payload, n.ArrivalTime
                    FROM Notification n
                    LEFT JOIN NotificationHandler h ON n.HandlerId = h.RecordId
                    WHERE n.Type = 'toast'
                    ORDER BY n.ArrivalTime DESC
                    LIMIT 15
                    """
                )
                rows = cur.fetchall()
                conn.close()
            self._win_rows_ready.emit((rows, display_map))
        except Exception:
            self._win_rows_ready.emit(None)

    def _on_win_rows_ready(self, data) -> None:
        self._polling_win = False
        if not data:
            return
        rows, display_map = data

        new_items: List[NotchNotification] = []
        for nid, hid, handler, payload, arrival in rows:
            uid = f"win_{nid}"
            if uid in self._seen_win_ids:
                continue
            self._seen_win_ids.add(uid)
            title, body = self._parse_toast_xml(payload)
            if not title and not body:
                continue
            friendly = display_map.get(int(hid), "") if hid is not None else ""
            app_name = friendly or self._clean_handler(str(handler))
            epoch_ts = self._filetime_to_epoch(arrival)
            item = NotchNotification(
                uid=uid,
                app=app_name,
                title=title or app_name,
                body=body,
                arrival_epoch=epoch_ts,
                source="windows",
                unread=self._initial_sync_done,
                handler_id=str(handler or ""),
            )
            new_items.append(item)

        if new_items:
            for item in reversed(new_items):
                self.items.insert(0, item)
            self.items = self.items[:40]
            self.notifications_changed.emit()
            if self._initial_sync_done and not self.dnd_enabled:
                self.toast_pushed.emit(new_items[0])

        self._initial_sync_done = True

    @staticmethod
    def _parse_toast_xml(payload) -> tuple[str, str]:
        if not payload:
            return "", ""
        try:
            raw = (
                payload.decode("utf-8", errors="ignore")
                if isinstance(payload, (bytes, bytearray))
                else str(payload)
            )
            root = ET.fromstring(raw)
            texts = [
                "".join(el.itertext()).strip()
                for el in root.findall(".//text")
                if "".join(el.itertext()).strip()
            ]
            if not texts:
                return "", ""
            title = texts[0]
            body = " · ".join(texts[1:3]) if len(texts) > 1 else ""
            return title, body
        except Exception:
            return "", ""

    @staticmethod
    def _clean_handler(raw: str) -> str:
        s = raw.split("!")[0].split("\\")[-1]
        if s.lower().endswith(".exe"):
            s = s[:-4]
        # Strip UWP family suffix e.g. _cv1g1gvanyjgm
        if "_" in s:
            s = s.split("_")[0]
        # Strip leading Store publisher hex ID e.g. 5319275A.WhatsAppDesktop
        s = re.sub(r"^[0-9A-Fa-f]{6,}\.", "", s)
        # Strip common vendor prefixes e.g. SpotifyAB.SpotifyMusic, TelegramMessengerLLP.TelegramDesktop
        if "." in s:
            tail = s.split(".")[-1]
        else:
            tail = s

        key = tail.lower().strip()
        if key in _KNOWN_APP_NAMES:
            return _KNOWN_APP_NAMES[key]
        # Strip trailing 'Desktop' and split CamelCase nicely
        cleaned = re.sub(r"Desktop$", "", tail, flags=re.IGNORECASE).strip()
        if cleaned.lower() in _KNOWN_APP_NAMES:
            return _KNOWN_APP_NAMES[cleaned.lower()]
        # Convert ALLCAPS or CamelCase
        if cleaned.isupper():
            cleaned = cleaned.title()
        else:
            cleaned = re.sub(r"(?<!^)(?=[A-Z])", " ", cleaned)
        return cleaned.strip() or "Windows"

    @staticmethod
    def _filetime_to_epoch(ft) -> float:
        try:
            ft_int = int(ft)
            if ft_int > 116444736000000000:
                return (ft_int - 116444736000000000) / 10_000_000
        except Exception:
            pass
        return time.time()

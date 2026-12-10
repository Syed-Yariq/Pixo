"""Windows Taskbar / Dock app enumeration, icon extraction, Start menu & AppBar helpers."""

from __future__ import annotations

import ctypes
import os
import subprocess
import time
from ctypes import POINTER, Structure, byref, sizeof, wintypes
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QIcon, QImage, QPixmap


_SKIP_CLASSES = {
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "Progman",
    "WorkerW",
    "Windows.UI.Core.CoreWindow",
    "DummyDWMListenerWindow",
    "EdgeUiInputTopWndClass",
    "NarratorHelperWindow",
}

_SKIP_EXES = {
    "textinputhost.exe",
    "searchhost.exe",
    "startmenuexperiencehost.exe",
    "shellexperiencehost.exe",
    "lockapp.exe",
}


class _SHFILEINFOW(Structure):
    _fields_ = [
        ("hIcon", wintypes.HANDLE),
        ("iIcon", ctypes.c_int),
        ("dwAttributes", wintypes.DWORD),
        ("szDisplayName", wintypes.WCHAR * 260),
        ("szTypeName", wintypes.WCHAR * 80),
    ]


class _ICONINFO(Structure):
    _fields_ = [
        ("fIcon", wintypes.BOOL),
        ("xHotspot", wintypes.DWORD),
        ("yHotspot", wintypes.DWORD),
        ("hbmMask", wintypes.HBITMAP),
        ("hbmColor", wintypes.HBITMAP),
    ]


class _BITMAP(Structure):
    _fields_ = [
        ("bmType", wintypes.LONG),
        ("bmWidth", wintypes.LONG),
        ("bmHeight", wintypes.LONG),
        ("bmWidthBytes", wintypes.LONG),
        ("bmPlanes", wintypes.WORD),
        ("bmBitsPixel", wintypes.WORD),
        ("bmBits", ctypes.c_void_p),
    ]


class _BITMAPINFOHEADER(Structure):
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


class _APPBARDATA(Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uCallbackMessage", wintypes.UINT),
        ("uEdge", wintypes.UINT),
        ("rc", wintypes.RECT),
        ("lParam", ctypes.c_ssize_t),
    ]


@dataclass
class DockAppItem:
    key: str
    name: str
    launch_path: str
    icon_path: str
    is_pinned: bool = False
    is_running: bool = False
    is_active: bool = False
    hwnds: List[int] = field(default_factory=list)
    title: str = ""


def _hicon_to_pixmap(hicon: int, target_size: int) -> Optional[QPixmap]:
    if not hicon:
        return None
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    user32.GetIconInfo.argtypes = [wintypes.HICON, POINTER(_ICONINFO)]
    user32.GetIconInfo.restype = wintypes.BOOL
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    gdi32.GetObjectW.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p]
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.GetDIBits.argtypes = [
        wintypes.HDC,
        wintypes.HBITMAP,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.c_void_p,
        POINTER(_BITMAPINFOHEADER),
        wintypes.UINT,
    ]
    ii = _ICONINFO()
    if not user32.GetIconInfo(wintypes.HICON(hicon), byref(ii)):
        return None
    try:
        hbmp = ii.hbmColor or ii.hbmMask
        if not hbmp:
            return None
        bmp = _BITMAP()
        if not gdi32.GetObjectW(hbmp, sizeof(_BITMAP), byref(bmp)):
            return None
        w = int(bmp.bmWidth)
        h = abs(int(bmp.bmHeight))
        if not ii.hbmColor and h >= 2:
            h //= 2
        if w <= 0 or h <= 0:
            return None

        bmi = _BITMAPINFOHEADER()
        bmi.biSize = sizeof(_BITMAPINFOHEADER)
        bmi.biWidth = w
        bmi.biHeight = -h  # top-down ARGB
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = 0

        buf = (ctypes.c_ubyte * (w * h * 4))()
        hdc = user32.GetDC(0)
        try:
            if ii.hbmColor:
                gdi32.GetDIBits(hdc, ii.hbmColor, 0, h, buf, byref(bmi), 0)
            else:
                gdi32.GetDIBits(hdc, ii.hbmMask, 0, h, buf, byref(bmi), 0)
        finally:
            user32.ReleaseDC(0, hdc)

        raw = bytearray(buf)
        # Legacy icons sometimes leave alpha zeroed; inspect mask if needed
        has_alpha = any(raw[i] != 0 for i in range(3, len(raw), 4))
        if not has_alpha and ii.hbmMask:
            mbuf = (ctypes.c_ubyte * (w * h * 4))()
            mbmi = _BITMAPINFOHEADER()
            mbmi.biSize = sizeof(_BITMAPINFOHEADER)
            mbmi.biWidth = w
            mbmi.biHeight = -h
            mbmi.biPlanes = 1
            mbmi.biBitCount = 32
            hdc2 = user32.GetDC(0)
            try:
                gdi32.GetDIBits(hdc2, ii.hbmMask, 0, h, mbuf, byref(mbmi), 0)
            finally:
                user32.ReleaseDC(0, hdc2)
            for px in range(0, len(raw), 4):
                raw[px + 3] = 0 if mbuf[px] > 127 else 255

        img = QImage(bytes(raw), w, h, w * 4, QImage.Format.Format_ARGB32).copy()
        pix = QPixmap.fromImage(img)
        if pix.isNull():
            return None
        if w != target_size or h != target_size:
            pix = pix.scaled(
                target_size,
                target_size,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        return pix
    finally:
        if ii.hbmColor:
            gdi32.DeleteObject(ii.hbmColor)
        if ii.hbmMask:
            gdi32.DeleteObject(ii.hbmMask)


@lru_cache(maxsize=128)
def extract_app_icon(path: str, size: int = 32, icon_index: int = 0) -> QPixmap:
    """Extract a sharp Windows shell icon without shortcut arrow overlays."""
    if not path:
        return QPixmap()
    low = path.lower()
    if low.endswith(".ico") and os.path.exists(path):
        pix = QIcon(path).pixmap(size, size)
        if not pix.isNull():
            return pix
    try:
        shell32 = ctypes.windll.shell32
        user32 = ctypes.windll.user32
        user32.DestroyIcon.argtypes = [wintypes.HICON]
        shell32.ExtractIconExW.argtypes = [
            wintypes.LPCWSTR,
            ctypes.c_int,
            POINTER(wintypes.HICON),
            POINTER(wintypes.HICON),
            wintypes.UINT,
        ]
        shell32.ExtractIconExW.restype = wintypes.UINT

        # 1) Direct EXE/DLL/ICO icon extraction (clean, zero shortcut overlay arrow)
        if os.path.exists(path) and not low.endswith(".lnk"):
            h_large = wintypes.HICON()
            cnt = shell32.ExtractIconExW(path, icon_index, byref(h_large), None, 1)
            if cnt > 0 and h_large.value:
                try:
                    pix = _hicon_to_pixmap(h_large.value, size)
                    if pix is not None and not pix.isNull():
                        return pix
                finally:
                    user32.DestroyIcon(h_large.value)

        # 2) Shell fallback
        shfi = _SHFILEINFOW()
        flags = 0x00000100 | 0x00000000  # SHGFI_ICON | SHGFI_LARGEICON
        ok = shell32.SHGetFileInfoW(path, 0, byref(shfi), sizeof(shfi), flags)
        if ok and shfi.hIcon:
            try:
                pix = _hicon_to_pixmap(shfi.hIcon, size)
                if pix is not None and not pix.isNull():
                    return pix
            finally:
                user32.DestroyIcon(shfi.hIcon)
    except Exception:
        pass
    return QPixmap()


@lru_cache(maxsize=128)
def resolve_shortcut_info(path: str) -> Tuple[str, str, str, int]:
    """Return (target_exe, match_key, icon_path, icon_index) for a .lnk or .exe."""
    p = Path(path)
    default_key = os.path.basename(path).lower()
    if p.suffix.lower() != ".lnk" or not p.exists():
        return str(p), default_key, str(p), 0
    try:
        import comtypes
        from comtypes import GUID, HRESULT, IUnknown, COMMETHOD

        CLSID_ShellLink = GUID("{00021401-0000-0000-C000-000000000046}")
        IID_IShellLinkW = GUID("{000214F9-0000-0000-C000-000000000046}")
        IID_IPersist = GUID("{0000010C-0000-0000-C000-000000000046}")
        IID_IPersistFile = GUID("{0000010B-0000-0000-C000-000000000046}")

        class IPersist(IUnknown):
            _iid_ = IID_IPersist
            _methods_ = [
                COMMETHOD([], HRESULT, "GetClassID", (["out"], POINTER(GUID), "pClassID")),
            ]

        class IPersistFile(IPersist):
            _iid_ = IID_IPersistFile
            _methods_ = [
                COMMETHOD([], HRESULT, "IsDirty"),
                COMMETHOD([], HRESULT, "Load", (["in"], wintypes.LPCOLESTR, "pszFileName"), (["in"], wintypes.DWORD, "dwMode")),
            ]

        def _stub(name: str):
            return COMMETHOD([], HRESULT, name)

        class IShellLinkW(IUnknown):
            _iid_ = IID_IShellLinkW
            _methods_ = [
                COMMETHOD([], HRESULT, "GetPath", (["in"], wintypes.LPWSTR, "pszFile"), (["in"], ctypes.c_int, "cch"), (["in"], ctypes.c_void_p, "pfd"), (["in"], wintypes.DWORD, "fFlags")),
                _stub("GetIDList"),
                _stub("SetIDList"),
                _stub("GetDescription"),
                _stub("SetDescription"),
                _stub("GetWorkingDirectory"),
                _stub("SetWorkingDirectory"),
                COMMETHOD([], HRESULT, "GetArguments", (["in"], wintypes.LPWSTR, "pszArgs"), (["in"], ctypes.c_int, "cch")),
                _stub("SetArguments"),
                _stub("GetHotkey"),
                _stub("SetHotkey"),
                _stub("GetShowCmd"),
                _stub("SetShowCmd"),
                COMMETHOD([], HRESULT, "GetIconLocation", (["in"], wintypes.LPWSTR, "pszIconPath"), (["in"], ctypes.c_int, "cch"), (["out"], POINTER(ctypes.c_int), "piIcon")),
            ]

        comtypes.CoInitialize()
        sl = comtypes.CoCreateInstance(CLSID_ShellLink, interface=IShellLinkW)
        pf = sl.QueryInterface(IPersistFile)
        pf.Load(str(p), 0)

        gp = ctypes.create_unicode_buffer(520)
        ga = ctypes.create_unicode_buffer(520)
        gi = ctypes.create_unicode_buffer(520)
        sl.GetPath(gp, 520, None, 0)
        sl.GetArguments(ga, 520)
        icon_idx = sl.GetIconLocation(gi, 520)

        target = gp.value.strip()
        args = ga.value.strip()
        icon_loc = gi.value.strip()

        resolved_target = target if (target and os.path.exists(target)) else str(p)
        resolved_icon = (
            icon_loc
            if (icon_loc and os.path.exists(icon_loc))
            else (resolved_target if resolved_target != str(p) else str(p))
        )
        i_idx = int(icon_idx) if icon_loc and os.path.exists(icon_loc) else 0

        # Match Squirrel apps (Update.exe --processStart Discord.exe) and PWAs cleanly
        t_low = os.path.basename(resolved_target).lower()
        if t_low == "update.exe" and "--processstart" in args.lower():
            parts = args.split()
            for j, tok in enumerate(parts):
                if tok.lower() == "--processstart" and j + 1 < len(parts):
                    t_low = os.path.basename(parts[j + 1].strip('"')).lower()
                    break
        elif t_low in ("chrome_proxy.exe", "msedge_proxy.exe"):
            t_low = f"pwa:{p.stem.lower()}"

        return resolved_target, (t_low or default_key), resolved_icon, i_idx
    except Exception:
        return str(p), default_key, str(p), 0


def resolve_shortcut_target(path: str) -> str:
    return resolve_shortcut_info(path)[0]


def discover_windows_pinned_apps() -> List[str]:
    """Read current user's Windows pinned taskbar shortcuts cleanly as initial dock pins."""
    pins: List[str] = []
    seen = set()
    explorer = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "explorer.exe")
    if os.path.exists(explorer):
        pins.append(explorer)
        seen.add(explorer.lower())

    pinned_dir = (
        Path(os.environ.get("APPDATA", ""))
        / "Microsoft"
        / "Internet Explorer"
        / "Quick Launch"
        / "User Pinned"
        / "TaskBar"
    )
    if pinned_dir.is_dir():
        try:
            items = sorted(pinned_dir.glob("*.lnk"), key=lambda x: x.stat().st_mtime)
            for lnk in items:
                s = str(lnk)
                tgt = resolve_shortcut_target(s).lower()
                if tgt in seen or "file explorer" in lnk.stem.lower():
                    continue
                seen.add(tgt)
                seen.add(s.lower())
                pins.append(s)
        except OSError:
            pass
    return pins


def _match_key_for_path(path: str) -> str:
    return resolve_shortcut_info(path)[1]


def _friendly_name(path: str, title: str = "") -> str:
    stem = Path(path).stem
    if stem.lower() == "explorer":
        return "File Explorer"
    if title and stem.lower() in ("applicationframehost", "javaw", "electron"):
        return title.split(" - ")[-1][:28]
    return stem.replace("_", " ").title() if stem.islower() else stem


def enumerate_dock_apps(pinned_paths: List[str], own_pid: Optional[int] = None) -> List[DockAppItem]:
    """Combine pinned apps and live running taskbar windows in Windows Z/group order."""
    user32 = ctypes.windll.user32
    k32 = ctypes.windll.kernel32
    try:
        dwmapi = ctypes.windll.dwmapi
    except Exception:
        dwmapi = None

    my_pid = own_pid if own_pid is not None else os.getpid()
    fg_hwnd = int(user32.GetForegroundWindow() or 0)

    # 1. Enumerate live taskbar-eligible HWNDs grouped by exe key
    running_groups: Dict[str, Dict[str, object]] = {}
    running_order: List[str] = []

    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    cls_buf = ctypes.create_unicode_buffer(64)
    txt_buf = ctypes.create_unicode_buffer(160)
    exe_buf = ctypes.create_unicode_buffer(520)
    cloaked = ctypes.c_int(0)
    pid = ctypes.c_uint(0)

    @WNDENUMPROC
    def _cb(hwnd, _lp):
        if not user32.IsWindowVisible(hwnd):
            return True
        user32.GetWindowThreadProcessId(hwnd, byref(pid))
        if int(pid.value) == my_pid:
            return True

        if dwmapi is not None:
            cloaked.value = 0
            if dwmapi.DwmGetWindowAttribute(hwnd, 14, byref(cloaked), sizeof(cloaked)) == 0 and cloaked.value != 0:
                return True

        ex_style = user32.GetWindowLongW(hwnd, -20)
        if ex_style & 0x00000080:  # WS_EX_TOOLWINDOW
            return True
        is_appwin = bool(ex_style & 0x00040000)  # WS_EX_APPWINDOW
        if (ex_style & 0x08000000) and not is_appwin:  # WS_EX_NOACTIVATE
            return True
        owner = user32.GetWindow(hwnd, 4)  # GW_OWNER
        if owner and not is_appwin:
            return True

        user32.GetClassNameW(hwnd, cls_buf, 64)
        if cls_buf.value in _SKIP_CLASSES:
            return True

        tlen = user32.GetWindowTextLengthW(hwnd)
        if tlen <= 0:
            return True
        user32.GetWindowTextW(hwnd, txt_buf, 160)
        title = txt_buf.value.strip()
        if not title:
            return True

        hp = k32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not hp:
            return True
        exe_path = ""
        try:
            sz = wintypes.DWORD(520)
            if k32.QueryFullProcessImageNameW(hp, 0, exe_buf, byref(sz)):
                exe_path = exe_buf.value
        finally:
            k32.CloseHandle(hp)

        if not exe_path:
            return True
        exe_name = os.path.basename(exe_path).lower()
        if exe_name in _SKIP_EXES:
            return True

        # Separate UWP host windows by app title instead of grouping all under ApplicationFrameHost
        g_key = f"uwp:{title.split(' - ')[-1].lower()}" if exe_name == "applicationframehost.exe" else exe_name
        grp = running_groups.get(g_key)
        if grp is None:
            grp = {
                "exe_path": exe_path,
                "hwnds": [],
                "is_active": False,
                "title": title,
            }
            running_groups[g_key] = grp
            running_order.append(g_key)
        grp["hwnds"].append(int(hwnd))
        if int(hwnd) == fg_hwnd:
            grp["is_active"] = True
            grp["title"] = title
        return True

    user32.EnumWindows(_cb, 0)

    # 2. Emit pinned items first (merged with running state), then unpinned running apps
    result: List[DockAppItem] = []
    consumed_keys = set()

    for p in pinned_paths:
        if not p or not os.path.exists(p):
            continue
        _tgt, key, icon_path, _i_idx = resolve_shortcut_info(p)
        grp = running_groups.get(key)
        consumed_keys.add(key)
        result.append(
            DockAppItem(
                key=key,
                name=_friendly_name(p),
                launch_path=p,
                icon_path=icon_path,
                is_pinned=True,
                is_running=grp is not None,
                is_active=bool(grp and grp["is_active"]),
                hwnds=list(grp["hwnds"]) if grp else [],
                title=str(grp["title"]) if grp else _friendly_name(p),
            )
        )

    for g_key in running_order:
        if g_key in consumed_keys:
            continue
        grp = running_groups[g_key]
        exe_path = str(grp["exe_path"])
        title = str(grp["title"])
        result.append(
            DockAppItem(
                key=g_key,
                name=_friendly_name(exe_path, title),
                launch_path=exe_path,
                icon_path=exe_path,
                is_pinned=False,
                is_running=True,
                is_active=bool(grp["is_active"]),
                hwnds=list(grp["hwnds"]),
                title=title,
            )
        )
    return result


def activate_or_launch_app(item: DockAppItem) -> None:
    """Focus/cycle/minimize running app window, or launch if not running."""
    if not item.is_running or not item.hwnds:
        launch_new_instance(item)
        return

    user32 = ctypes.windll.user32
    k32 = ctypes.windll.kernel32
    fg = int(user32.GetForegroundWindow() or 0)
    hwnds = [h for h in item.hwnds if user32.IsWindow(h)]
    if not hwnds:
        launch_new_instance(item)
        return

    if fg in hwnds:
        if len(hwnds) == 1:
            user32.ShowWindow(fg, 6)  # SW_MINIMIZE
            return
        idx = (hwnds.index(fg) + 1) % len(hwnds)
        target = hwnds[idx]
    else:
        target = hwnds[0]

    if user32.IsIconic(target):
        user32.ShowWindow(target, 9)  # SW_RESTORE

    fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    cur_tid = k32.GetCurrentThreadId()
    attached = False
    if fg_tid and fg_tid != cur_tid:
        attached = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
    try:
        user32.BringWindowToTop(target)
        user32.SetForegroundWindow(target)
    finally:
        if attached:
            user32.AttachThreadInput(cur_tid, fg_tid, False)


def launch_new_instance(item: DockAppItem) -> None:
    try:
        if item.launch_path.lower().endswith("explorer.exe"):
            subprocess.Popen([item.launch_path])
        else:
            os.startfile(item.launch_path)
    except Exception:
        pass


def close_app_windows(item: DockAppItem) -> None:
    user32 = ctypes.windll.user32
    for hwnd in item.hwnds:
        try:
            user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
        except Exception:
            pass


def trigger_start_menu() -> None:
    """Open the native Windows Start Menu via Left-Win key synthesis."""
    user32 = ctypes.windll.user32
    VK_LWIN = 0x5B
    KEYEVENTF_KEYUP = 0x0002
    user32.keybd_event(VK_LWIN, 0, 0, 0)
    user32.keybd_event(VK_LWIN, 0, KEYEVENTF_KEYUP, 0)


def is_network_connected() -> bool:
    """Fast local check for active IPv4/LAN network adapter via iphlpapi."""
    try:
        from pixo.services.system_stats import MIB_IFROW

        iphlpapi = ctypes.windll.iphlpapi
        size = wintypes.DWORD(0)
        iphlpapi.GetIfTable(None, byref(size), False)
        if size.value <= 0:
            return False
        buf = (ctypes.c_ubyte * size.value)()
        if iphlpapi.GetIfTable(buf, byref(size), False) != 0:
            return False
        num = ctypes.cast(buf, POINTER(wintypes.DWORD)).contents.value
        row_sz = sizeof(MIB_IFROW)
        offset = sizeof(wintypes.DWORD)
        for i in range(min(num, 64)):
            row_ptr = ctypes.cast(
                ctypes.addressof(buf) + offset + i * row_sz, POINTER(MIB_IFROW)
            )
            row = row_ptr.contents
            if row.dwType != 24 and row.dwOperStatus == 5:
                return True
    except Exception:
        pass
    return False


class WindowsTaskbarController:
    """Safely hides native Windows taskbar (ABS_AUTOHIDE + empty HRGN + SW_HIDE) and restores on exit."""

    ABM_GETSTATE = 0x00000004
    ABM_SETSTATE = 0x0000000A
    ABS_AUTOHIDE = 0x00000001
    SW_HIDE = 0
    SW_SHOW = 5
    SW_SHOWNA = 8
    SWP_NOSIZE = 0x0001
    SWP_NOMOVE = 0x0002
    SWP_NOZORDER = 0x0004
    SWP_NOACTIVATE = 0x0010
    SWP_FRAMECHANGED = 0x0020
    SWP_SHOWWINDOW = 0x0040

    def __init__(self) -> None:
        self._shell32 = ctypes.windll.shell32
        self._user32 = ctypes.windll.user32
        self._gdi32 = ctypes.windll.gdi32
        self._user32.SetWindowRgn.argtypes = [wintypes.HWND, wintypes.HRGN, wintypes.BOOL]
        self._gdi32.CreateRectRgn.restype = wintypes.HRGN
        self._saved_state: Optional[int] = None
        self._hidden_hwnds: List[int] = []
        self._applied: bool = False
        self._flag_path = Path.cwd() / ".pixo_data" / "taskbar_hidden.flag"

    def _write_flag(self, orig_state: int) -> None:
        try:
            self._flag_path.parent.mkdir(parents=True, exist_ok=True)
            self._flag_path.write_text(str(orig_state), encoding="utf-8")
        except Exception:
            pass

    def _read_and_clear_flag(self) -> Optional[int]:
        try:
            if self._flag_path.exists():
                raw = self._flag_path.read_text(encoding="utf-8").strip()
                self._flag_path.unlink(missing_ok=True)
                return int(raw)
        except Exception:
            pass
        return None

    def _tray_hwnd(self) -> int:
        return int(self._user32.FindWindowW("Shell_TrayWnd", None) or 0)

    def _all_tray_hwnds(self) -> List[int]:
        hwnds: List[int] = []
        primary = self._tray_hwnd()
        if primary:
            hwnds.append(primary)
        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        cls_buf = ctypes.create_unicode_buffer(64)

        @WNDENUMPROC
        def _cb(hwnd, _lp):
            self._user32.GetClassNameW(hwnd, cls_buf, 64)
            if cls_buf.value == "Shell_SecondaryTrayWnd" and int(hwnd) not in hwnds:
                hwnds.append(int(hwnd))
            return True

        try:
            self._user32.EnumWindows(_cb, 0)
        except Exception:
            pass
        return hwnds

    def _get_state(self) -> Optional[int]:
        hwnd = self._tray_hwnd()
        if not hwnd:
            return None
        abd = _APPBARDATA()
        abd.cbSize = sizeof(_APPBARDATA)
        abd.hWnd = hwnd
        return int(self._shell32.SHAppBarMessage(self.ABM_GETSTATE, byref(abd)))

    def _set_state(self, state: int) -> None:
        hwnd = self._tray_hwnd()
        if not hwnd:
            return
        abd = _APPBARDATA()
        abd.cbSize = sizeof(_APPBARDATA)
        abd.hWnd = hwnd
        abd.lParam = int(state)
        self._shell32.SHAppBarMessage(self.ABM_SETSTATE, byref(abd))

    def _suppress_hwnd(self, thwnd: int) -> None:
        # Empty 0x0 region prevents Explorer from painting or intercepting clicks even on edge hover
        rgn = self._gdi32.CreateRectRgn(0, 0, 0, 0)
        if rgn:
            self._user32.SetWindowRgn(thwnd, rgn, True)
        self._user32.ShowWindow(thwnd, self.SW_HIDE)

    def enforce_hidden(self) -> None:
        if not self._applied:
            return
        try:
            for thwnd in self._hidden_hwnds or self._all_tray_hwnds():
                if self._user32.IsWindow(thwnd) and self._user32.IsWindowVisible(thwnd):
                    self._suppress_hwnd(thwnd)
        except Exception:
            pass

    def set_autohide(self, enable: bool) -> None:
        try:
            curr = self._get_state()
            if curr is None:
                return
            if enable:
                if self._saved_state is None:
                    prev_flag = self._read_and_clear_flag()
                    self._saved_state = prev_flag if prev_flag is not None else curr
                self._write_flag(self._saved_state)
                if not (curr & self.ABS_AUTOHIDE):
                    self._set_state(curr | self.ABS_AUTOHIDE)
                self._hidden_hwnds = self._all_tray_hwnds()
                for thwnd in self._hidden_hwnds:
                    self._suppress_hwnd(thwnd)
                self._applied = True
            else:
                self.restore()
        except Exception:
            pass

    def open_tray_overflow(self) -> bool:
        """Try opening Windows hidden-icons tray overflow flyout (Win 11 XAML / Win 10)."""
        try:
            ov = 0
            for cls in ("TopLevelWindowForOverflowXamlIsland", "NotifyIconOverflowWindow"):
                ov = int(self._user32.FindWindowW(cls, None) or 0)
                if ov:
                    break
            if ov and self._user32.IsWindowVisible(ov):
                self._user32.ShowWindow(ov, self.SW_HIDE)
                return True

            tray = self._tray_hwnd()
            if tray and self._applied:
                # Briefly make Shell_TrayWnd logically visible (0x0 HRGN keeps it 100% invisible) so Win+B works
                self._user32.ShowWindow(tray, self.SW_SHOWNA)

            VK_LWIN = 0x5B
            VK_B = 0x42
            VK_RETURN = 0x0D
            KEYEVENTF_KEYUP = 0x0002
            self._user32.keybd_event(VK_LWIN, 0, 0, 0)
            self._user32.keybd_event(VK_B, 0, 0, 0)
            self._user32.keybd_event(VK_B, 0, KEYEVENTF_KEYUP, 0)
            self._user32.keybd_event(VK_LWIN, 0, KEYEVENTF_KEYUP, 0)
            time.sleep(0.06)
            self._user32.keybd_event(VK_RETURN, 0, 0, 0)
            self._user32.keybd_event(VK_RETURN, 0, KEYEVENTF_KEYUP, 0)
            time.sleep(0.06)

            if tray and self._applied:
                self._suppress_hwnd(tray)

            for cls in ("TopLevelWindowForOverflowXamlIsland", "NotifyIconOverflowWindow"):
                ov2 = int(self._user32.FindWindowW(cls, None) or 0)
                if ov2 and self._user32.IsWindowVisible(ov2):
                    return True
        except Exception:
            pass
        return False

    def restore(self) -> None:
        prev_flag = self._read_and_clear_flag()
        if not self._applied and prev_flag is None:
            return
        try:
            targets = self._hidden_hwnds or self._all_tray_hwnds()
            flags = (
                self.SWP_NOMOVE
                | self.SWP_NOSIZE
                | self.SWP_NOZORDER
                | self.SWP_NOACTIVATE
                | self.SWP_FRAMECHANGED
                | self.SWP_SHOWWINDOW
            )
            for thwnd in targets:
                if self._user32.IsWindow(thwnd):
                    self._user32.SetWindowRgn(thwnd, None, True)
                    self._user32.ShowWindow(thwnd, self.SW_SHOW)
                    self._user32.SetWindowPos(thwnd, 0, 0, 0, 0, 0, flags)
            target_state = self._saved_state if self._saved_state is not None else prev_flag
            if target_state is not None:
                self._set_state(target_state)
        except Exception:
            pass
        self._hidden_hwnds = []
        self._saved_state = None
        self._applied = False

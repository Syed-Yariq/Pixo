"""Pure Win32 + CoreAudio system monitor, PC-wide mic mute, mic-usage detector, and quick controls."""

from __future__ import annotations

import ctypes
import os
import subprocess
import threading
import time
import winreg
from ctypes import POINTER, Structure, byref, c_ulonglong, sizeof, wintypes
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import comtypes
from comtypes import CLSCTX_ALL, GUID, HRESULT, IUnknown, COMMETHOD
from PyQt6.QtCore import QThread, pyqtSignal


# ---------------- Win32 Structures ----------------

class FILETIME(Structure):
    _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]


class MEMORYSTATUSEX(Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


class SYSTEM_POWER_STATUS(Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_byte),
        ("BatteryFlag", ctypes.c_byte),
        ("BatteryLifePercent", ctypes.c_byte),
        ("SystemStatusFlag", ctypes.c_byte),
        ("BatteryLifeTime", wintypes.DWORD),
        ("BatteryFullLifeTime", wintypes.DWORD),
    ]


class MONITORINFO(Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


MAXLEN_PHYSADDR = 8
MAXLEN_IFDESCR = 256
MAX_INTERFACE_NAME_LEN = 256


class MIB_IFROW(Structure):
    _fields_ = [
        ("wszName", wintypes.WCHAR * MAX_INTERFACE_NAME_LEN),
        ("dwIndex", wintypes.DWORD),
        ("dwType", wintypes.DWORD),
        ("dwMtu", wintypes.DWORD),
        ("dwSpeed", wintypes.DWORD),
        ("dwPhysAddrLen", wintypes.DWORD),
        ("bPhysAddr", ctypes.c_ubyte * MAXLEN_PHYSADDR),
        ("dwAdminStatus", wintypes.DWORD),
        ("dwOperStatus", wintypes.DWORD),
        ("dwLastChange", wintypes.DWORD),
        ("dwInOctets", wintypes.DWORD),
        ("dwInUcastPkts", wintypes.DWORD),
        ("dwInNUcastPkts", wintypes.DWORD),
        ("dwInDiscards", wintypes.DWORD),
        ("dwInErrors", wintypes.DWORD),
        ("dwInUnknownProtos", wintypes.DWORD),
        ("dwOutOctets", wintypes.DWORD),
        ("dwOutUcastPkts", wintypes.DWORD),
        ("dwOutNUcastPkts", wintypes.DWORD),
        ("dwOutDiscards", wintypes.DWORD),
        ("dwOutErrors", wintypes.DWORD),
        ("dwOutQLen", wintypes.DWORD),
        ("dwDescrLen", wintypes.DWORD),
        ("bDescr", ctypes.c_ubyte * MAXLEN_IFDESCR),
    ]


# ---------------- CoreAudio COM Interfaces ----------------

CLSID_MMDeviceEnumerator = GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
IID_IMMDeviceEnumerator = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
IID_IAudioEndpointVolume = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
IID_IAudioSessionManager2 = GUID("{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}")
IID_IAudioSessionControl2 = GUID("{BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D}")
IID_ISimpleAudioVolume = GUID("{87CE5498-68D6-44E5-9215-6DA47EF883D8}")

eRender = 0
eCapture = 1
eConsole = 0
DEVICE_STATE_ACTIVE = 1


class IAudioEndpointVolume(IUnknown):
    _iid_ = IID_IAudioEndpointVolume
    _methods_ = [
        COMMETHOD([], HRESULT, "RegisterControlChangeNotify", (["in"], ctypes.c_void_p, "pNotify")),
        COMMETHOD([], HRESULT, "UnregisterControlChangeNotify", (["in"], ctypes.c_void_p, "pNotify")),
        COMMETHOD([], HRESULT, "GetChannelCount", (["out"], POINTER(ctypes.c_uint), "pnChannelCount")),
        COMMETHOD([], HRESULT, "SetMasterVolumeLevel", (["in"], ctypes.c_float, "fLevelDB"), (["in"], POINTER(GUID), "pguidEventContext")),
        COMMETHOD([], HRESULT, "SetMasterVolumeLevelScalar", (["in"], ctypes.c_float, "fLevel"), (["in"], POINTER(GUID), "pguidEventContext")),
        COMMETHOD([], HRESULT, "GetMasterVolumeLevel", (["out"], POINTER(ctypes.c_float), "pfLevelDB")),
        COMMETHOD([], HRESULT, "GetMasterVolumeLevelScalar", (["out"], POINTER(ctypes.c_float), "pfLevel")),
        COMMETHOD([], HRESULT, "SetChannelVolumeLevel", (["in"], ctypes.c_uint, "nChannel"), (["in"], ctypes.c_float, "fLevelDB"), (["in"], POINTER(GUID), "pguidEventContext")),
        COMMETHOD([], HRESULT, "SetChannelVolumeLevelScalar", (["in"], ctypes.c_uint, "nChannel"), (["in"], ctypes.c_float, "fLevel"), (["in"], POINTER(GUID), "pguidEventContext")),
        COMMETHOD([], HRESULT, "GetChannelVolumeLevel", (["in"], ctypes.c_uint, "nChannel"), (["out"], POINTER(ctypes.c_float), "pfLevelDB")),
        COMMETHOD([], HRESULT, "GetChannelVolumeLevelScalar", (["in"], ctypes.c_uint, "nChannel"), (["out"], POINTER(ctypes.c_float), "pfLevel")),
        COMMETHOD([], HRESULT, "SetMute", (["in"], wintypes.BOOL, "bMute"), (["in"], POINTER(GUID), "pguidEventContext")),
        COMMETHOD([], HRESULT, "GetMute", (["out"], POINTER(wintypes.BOOL), "pbMute")),
    ]


class ISimpleAudioVolume(IUnknown):
    _iid_ = IID_ISimpleAudioVolume
    _methods_ = [
        COMMETHOD([], HRESULT, "SetMasterVolume", (["in"], ctypes.c_float, "fLevel"), (["in"], POINTER(GUID), "EventContext")),
        COMMETHOD([], HRESULT, "GetMasterVolume", (["out"], POINTER(ctypes.c_float), "pfLevel")),
        COMMETHOD([], HRESULT, "SetMute", (["in"], wintypes.BOOL, "bMute"), (["in"], POINTER(GUID), "EventContext")),
        COMMETHOD([], HRESULT, "GetMute", (["out"], POINTER(wintypes.BOOL), "pbMute")),
    ]


class IAudioSessionControl(IUnknown):
    _iid_ = GUID("{F4B1A599-7266-4319-A2CA-E70A75208475}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetState", (["out"], POINTER(ctypes.c_int), "pRetVal")),
        COMMETHOD([], HRESULT, "GetDisplayName", (["out"], POINTER(wintypes.LPWSTR), "pRetVal")),
        COMMETHOD([], HRESULT, "SetDisplayName", (["in"], wintypes.LPCWSTR, "Value"), (["in"], POINTER(GUID), "EventContext")),
        COMMETHOD([], HRESULT, "GetIconPath", (["out"], POINTER(wintypes.LPWSTR), "pRetVal")),
        COMMETHOD([], HRESULT, "SetIconPath", (["in"], wintypes.LPCWSTR, "Value"), (["in"], POINTER(GUID), "EventContext")),
        COMMETHOD([], HRESULT, "GetGroupingParam", (["out"], POINTER(GUID), "pRetVal")),
        COMMETHOD([], HRESULT, "SetGroupingParam", (["in"], POINTER(GUID), "Override"), (["in"], POINTER(GUID), "EventContext")),
        COMMETHOD([], HRESULT, "RegisterAudioSessionNotification", (["in"], ctypes.c_void_p, "NewNotifications")),
        COMMETHOD([], HRESULT, "UnregisterAudioSessionNotification", (["in"], ctypes.c_void_p, "NewNotifications")),
    ]


class IAudioSessionControl2(IAudioSessionControl):
    _iid_ = IID_IAudioSessionControl2
    _methods_ = [
        COMMETHOD([], HRESULT, "GetSessionIdentifier", (["out"], POINTER(wintypes.LPWSTR), "pRetVal")),
        COMMETHOD([], HRESULT, "GetSessionInstanceIdentifier", (["out"], POINTER(wintypes.LPWSTR), "pRetVal")),
        COMMETHOD([], HRESULT, "GetProcessId", (["out"], POINTER(wintypes.DWORD), "pRetVal")),
        COMMETHOD([], HRESULT, "IsSystemSoundsSession"),
        COMMETHOD([], HRESULT, "SetDuckingPreference", (["in"], wintypes.BOOL, "optOut")),
    ]


class IAudioSessionEnumerator(IUnknown):
    _iid_ = GUID("{E2F5BB11-0570-40CA-ACDD-3AA01277DEE8}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(ctypes.c_int), "SessionCount")),
        COMMETHOD([], HRESULT, "GetSession", (["in"], ctypes.c_int, "SessionCount"), (["out"], POINTER(POINTER(IAudioSessionControl)), "Session")),
    ]


class IAudioSessionManager2(IUnknown):
    _iid_ = IID_IAudioSessionManager2
    _methods_ = [
        COMMETHOD([], HRESULT, "GetAudioSessionControl", (["in"], ctypes.c_void_p, "AudioSessionGuid"), (["in"], wintypes.DWORD, "StreamFlags"), (["out"], POINTER(ctypes.c_void_p), "SessionControl")),
        COMMETHOD([], HRESULT, "GetSimpleAudioVolume", (["in"], ctypes.c_void_p, "AudioSessionGuid"), (["in"], wintypes.DWORD, "StreamFlags"), (["out"], POINTER(ctypes.c_void_p), "AudioVolume")),
        COMMETHOD([], HRESULT, "GetSessionEnumerator", (["out"], POINTER(POINTER(IAudioSessionEnumerator)), "SessionEnum")),
    ]


class IMMDevice(IUnknown):
    _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
    _methods_ = [
        COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], wintypes.DWORD, "dwClsCtx"), (["in"], ctypes.c_void_p, "pActivationParams"), (["out"], POINTER(POINTER(IUnknown)), "ppInterface")),
        COMMETHOD([], HRESULT, "OpenPropertyStore", (["in"], wintypes.DWORD, "stgmAccess"), (["out"], POINTER(ctypes.c_void_p), "ppProperties")),
        COMMETHOD([], HRESULT, "GetId", (["out"], POINTER(wintypes.LPWSTR), "ppstrId")),
        COMMETHOD([], HRESULT, "GetState", (["out"], POINTER(wintypes.DWORD), "pdwState")),
    ]


class IMMDeviceCollection(IUnknown):
    _iid_ = GUID("{0BD7A1BE-7A1A-44DB-8397-CC5392387B5E}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(wintypes.UINT), "pcDevices")),
        COMMETHOD([], HRESULT, "Item", (["in"], wintypes.UINT, "nDevice"), (["out"], POINTER(POINTER(IMMDevice)), "ppDevice")),
    ]


class IMMDeviceEnumerator(IUnknown):
    _iid_ = IID_IMMDeviceEnumerator
    _methods_ = [
        COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], ctypes.c_int, "dataFlow"), (["in"], wintypes.DWORD, "dwStateMask"), (["out"], POINTER(POINTER(IMMDeviceCollection)), "ppDevices")),
        COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], ctypes.c_int, "dataFlow"), (["in"], ctypes.c_int, "role"), (["out"], POINTER(POINTER(IMMDevice)), "ppEndpoint")),
    ]


_FRIENDLY_APP_MAP = {
    "teams": "Microsoft Teams",
    "ms-teams": "Microsoft Teams",
    "discord": "Discord",
    "zoom": "Zoom",
    "chrome": "Google Chrome",
    "msedge": "Microsoft Edge",
    "firefox": "Firefox",
    "obs64": "OBS Studio",
    "obs32": "OBS Studio",
    "slack": "Slack",
    "skype": "Skype",
    "whatsapp": "WhatsApp",
    "telegram": "Telegram",
    "audacity": "Audacity",
    "python": "Python / Pixo",
    "pythonw": "Python / Pixo",
}


def _prettify_app_name(raw: str) -> str:
    base = os.path.basename(raw.replace("#", "\\")).strip()
    if base.lower().endswith(".exe"):
        base = base[:-4]
    if "_" in base and "." in base:
        base = base.split("_")[0]
    key = base.lower()
    if key in _FRIENDLY_APP_MAP:
        return _FRIENDLY_APP_MAP[key]
    return base or raw


@dataclass
class AudioAppSession:
    pid: int
    name: str
    volume_pct: int
    muted: bool
    active: bool


@dataclass
class SystemStats:
    cpu_pct: float = 0.0
    ram_pct: float = 0.0
    ram_used_gb: float = 0.0
    ram_total_gb: float = 0.0
    disk_pct: float = 0.0
    battery_pct: Optional[int] = None
    on_ac: bool = True
    net_down_kbps: float = 0.0
    net_up_kbps: float = 0.0
    volume_pct: int = 50
    speaker_muted: bool = False
    mic_muted: Optional[bool] = None
    mic_count: int = 0
    fullscreen_active: bool = False
    mic_active_apps: List[str] = field(default_factory=list)


_SHELL_WINDOW_CLASSES = frozenset({
    "Progman",
    "WorkerW",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "Windows.UI.Core.CoreWindow",
    "MultitaskingViewFrame",
    "ForegroundStaging",
    "ApplicationManager_DesktopShellWindow",
    "TopLevelWindowForOverflowXamlIsland",
    "Xaml_WindowedPopupClass",
    "LivePreview",
    "EdgeUiInputTopWndClass",
    "DummyDWMListenerWindow",
})


def _is_window_rect_fullscreen(
    rect_ltrb: Tuple[int, int, int, int],
    is_zoomed: bool,
    mon_ltrb: Tuple[int, int, int, int],
    work_ltrb: Tuple[int, int, int, int],
) -> bool:
    """Return True if a single window is fullscreen or maximized on its monitor."""
    rl, rt, rr, rb = rect_ltrb
    ml, mt, mr, mb = mon_ltrb
    wl, wt, wr, wb = work_ltrb
    rw, rh = rr - rl, rb - rt
    ww, wh = wr - wl, wb - wt
    if rw < 480 or rh < 320 or ww <= 0 or wh <= 0:
        return False
    # 1) Exclusive / borderless fullscreen (F11, games, video players)
    if rl <= ml + 2 and rt <= mt + 2 and rr >= mr - 2 and rb >= mb - 2:
        return True
    # 2) Standard maximized window filling the work area
    if is_zoomed and rw >= int(ww * 0.90) and rh >= int(wh * 0.90):
        return True
    # 3) Single un-zoomed borderless window spanning essentially the entire work area
    if rw >= (ww - 12) and rh >= (wh - 12):
        return True
    return False


def _is_desktop_covered(
    rects_ltrb: List[Tuple[int, int, int, int]],
    work_ltrb: Tuple[int, int, int, int],
    threshold: float = 0.90,
) -> bool:
    """Return True if the union of visible windows covers >= threshold of the work area."""
    wl, wt, wr, wb = work_ltrb
    work_area = max(0, wr - wl) * max(0, wb - wt)
    if work_area <= 0 or not rects_ltrb:
        return False

    clamped: List[Tuple[int, int, int, int]] = []
    xs_set = set()
    ys_set = set()
    for rl, rt, rr, rb in rects_ltrb[:24]:
        cl = max(wl, rl)
        ct = max(wt, rt)
        cr = min(wr, rr)
        cb = min(wb, rb)
        if cr - cl >= 100 and cb - ct >= 100:
            clamped.append((cl, ct, cr, cb))
            xs_set.add(cl)
            xs_set.add(cr)
            ys_set.add(ct)
            ys_set.add(cb)
    if not clamped:
        return False

    xs = sorted(xs_set)
    ys = sorted(ys_set)
    covered = 0
    for i in range(len(xs) - 1):
        x0, x1 = xs[i], xs[i + 1]
        dx = x1 - x0
        if dx <= 0:
            continue
        mx = (x0 + x1) * 0.5
        for j in range(len(ys) - 1):
            y0, y1 = ys[j], ys[j + 1]
            dy = y1 - y0
            if dy <= 0:
                continue
            my = (y0 + y1) * 0.5
            for cl, ct, cr, cb in clamped:
                if cl < mx < cr and ct < my < cb:
                    covered += dx * dy
                    break

    return (covered / work_area) >= threshold


class SystemMonitor:
    def __init__(self) -> None:
        self._kernel32 = ctypes.windll.kernel32
        self._user32 = ctypes.windll.user32
        self._iphlpapi = ctypes.windll.iphlpapi
        try:
            self._dwmapi = ctypes.windll.dwmapi
        except Exception:
            self._dwmapi = None
        self._prev_cpu: Optional[Tuple[int, int, int]] = None
        self._prev_net: Optional[Tuple[int, int, float]] = None
        self._com_init = False

    def _ensure_com(self) -> None:
        if not self._com_init:
            try:
                comtypes.CoInitialize()
            except Exception:
                pass
            self._com_init = True

    def _get_enumerator(self):
        self._ensure_com()
        try:
            return comtypes.CoCreateInstance(
                CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, CLSCTX_ALL
            )
        except Exception:
            return None

    def _get_default_endpoint(self, flow: int):
        enum = self._get_enumerator()
        if enum is None:
            return None
        try:
            device = enum.GetDefaultAudioEndpoint(flow, eConsole)
            unk = device.Activate(byref(IID_IAudioEndpointVolume), CLSCTX_ALL, None)
            return unk.QueryInterface(IAudioEndpointVolume)
        except Exception:
            return None

    def _get_all_capture_endpoints(self) -> List[IAudioEndpointVolume]:
        enum = self._get_enumerator()
        if enum is None:
            return []
        eps: List[IAudioEndpointVolume] = []
        try:
            col = enum.EnumAudioEndpoints(eCapture, DEVICE_STATE_ACTIVE)
            cnt = col.GetCount()
            for i in range(cnt):
                try:
                    dev = col.Item(i)
                    unk = dev.Activate(byref(IID_IAudioEndpointVolume), CLSCTX_ALL, None)
                    eps.append(unk.QueryInterface(IAudioEndpointVolume))
                except Exception:
                    continue
        except Exception:
            pass
        return eps

    def get_audio_state(self) -> Tuple[int, bool, Optional[bool], int]:
        vol_pct = 50
        spk_mute = False
        mic_mute: Optional[bool] = None
        spk = self._get_default_endpoint(eRender)
        if spk is not None:
            try:
                vol_pct = int(round(spk.GetMasterVolumeLevelScalar() * 100))
                spk_mute = bool(spk.GetMute())
            except Exception:
                pass
        mics = self._get_all_capture_endpoints()
        if mics:
            states = []
            for m in mics:
                try:
                    states.append(bool(m.GetMute()))
                except Exception:
                    pass
            if states:
                mic_mute = all(states)
        return vol_pct, spk_mute, mic_mute, len(mics)

    def set_master_volume(self, pct: int) -> None:
        spk = self._get_default_endpoint(eRender)
        if spk is not None:
            try:
                scalar = max(0.0, min(1.0, pct / 100.0))
                spk.SetMasterVolumeLevelScalar(scalar, None)
            except Exception:
                pass

    def toggle_speaker_mute(self) -> Optional[bool]:
        spk = self._get_default_endpoint(eRender)
        if spk is not None:
            try:
                new_state = not bool(spk.GetMute())
                spk.SetMute(new_state, None)
                return new_state
            except Exception:
                pass
        return None

    def set_mic_mute_all(self, mute: bool) -> Optional[bool]:
        """Mute or unmute ALL active microphones throughout the PC."""
        mics = self._get_all_capture_endpoints()
        if not mics:
            return None
        changed = False
        for m in mics:
            try:
                m.SetMute(bool(mute), None)
                changed = True
            except Exception:
                pass
        return bool(mute) if changed else None

    def toggle_mic_mute(self) -> Optional[bool]:
        """Toggle mute across ALL active microphones on the PC."""
        mics = self._get_all_capture_endpoints()
        if not mics:
            return None
        any_unmuted = False
        for m in mics:
            try:
                if not bool(m.GetMute()):
                    any_unmuted = True
                    break
            except Exception:
                pass
        # If any mic is unmuted, mute ALL mics; otherwise unmute all.
        target = True if any_unmuted else False
        return self.set_mic_mute_all(target)

    def _pid_to_exe(self, pid: int) -> str:
        if pid <= 0:
            return ""
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = self._kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(512)
            sz = wintypes.DWORD(512)
            if self._kernel32.QueryFullProcessImageNameW(handle, 0, buf, byref(sz)):
                return buf.value
        finally:
            self._kernel32.CloseHandle(handle)
        return ""

    def get_mic_apps(self) -> Tuple[List[str], List[str]]:
        """Return (currently_active_apps, recently_used_apps) using any microphone."""
        active: List[str] = []
        recent: List[Tuple[int, str]] = []
        seen_active = set()

        # 1) CoreAudio active capture sessions across all microphones
        enum = self._get_enumerator()
        if enum is not None:
            try:
                col = enum.EnumAudioEndpoints(eCapture, DEVICE_STATE_ACTIVE)
                for i in range(col.GetCount()):
                    try:
                        dev = col.Item(i)
                        unk = dev.Activate(byref(IID_IAudioSessionManager2), CLSCTX_ALL, None)
                        mgr = unk.QueryInterface(IAudioSessionManager2)
                        senum = mgr.GetSessionEnumerator()
                        for j in range(senum.GetCount()):
                            try:
                                ctrl = senum.GetSession(j)
                                state = ctrl.GetState()
                                if state == 1:  # AudioSessionStateActive
                                    c2 = ctrl.QueryInterface(IAudioSessionControl2)
                                    pid = c2.GetProcessId()
                                    exe = self._pid_to_exe(int(pid))
                                    if exe:
                                        label = _prettify_app_name(exe)
                                        if label not in seen_active:
                                            seen_active.add(label)
                                            active.append(label)
                            except Exception:
                                continue
                    except Exception:
                        continue
            except Exception:
                pass

        # 2) Windows Privacy ConsentStore\microphone (Desktop & UWP apps)
        base = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"

        def _scan_reg(subkey: str) -> None:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey) as k:
                    idx = 0
                    while True:
                        try:
                            name = winreg.EnumKey(k, idx)
                            idx += 1
                        except OSError:
                            break
                        if name == "NonPackaged":
                            _scan_reg(subkey + r"\NonPackaged")
                            continue
                        try:
                            with winreg.OpenKey(k, name) as ak:
                                start, _ = winreg.QueryValueEx(ak, "LastUsedTimeStart")
                                stop, _ = winreg.QueryValueEx(ak, "LastUsedTimeStop")
                                label = _prettify_app_name(name)
                                if stop == 0 and start > 0:
                                    if label not in seen_active:
                                        seen_active.add(label)
                                        active.append(label)
                                elif start > 0:
                                    recent.append((int(stop), label))
                        except OSError:
                            continue
            except OSError:
                pass

        _scan_reg(base)
        recent_clean: List[str] = []
        seen_rec = set(seen_active)
        for _, lbl in sorted(recent, reverse=True):
            if lbl not in seen_rec:
                seen_rec.add(lbl)
                recent_clean.append(lbl)
                if len(recent_clean) >= 6:
                    break
        return active, recent_clean

    def _read_cpu(self) -> float:
        idle, kernel, user = FILETIME(), FILETIME(), FILETIME()
        if not self._kernel32.GetSystemTimes(byref(idle), byref(kernel), byref(user)):
            return 0.0
        i = (idle.dwHighDateTime << 32) | idle.dwLowDateTime
        k = (kernel.dwHighDateTime << 32) | kernel.dwLowDateTime
        u = (user.dwHighDateTime << 32) | user.dwLowDateTime
        if self._prev_cpu is None:
            self._prev_cpu = (i, k, u)
            return 0.0
        pi, pk, pu = self._prev_cpu
        self._prev_cpu = (i, k, u)
        di, dk, du = i - pi, k - pk, u - pu
        total = dk + du
        if total <= 0:
            return 0.0
        busy = max(0, total - di)
        return round(min(100.0, (busy / total) * 100.0), 1)

    def _read_net(self, now: float) -> Tuple[float, float]:
        size = wintypes.DWORD(0)
        self._iphlpapi.GetIfTable(None, byref(size), False)
        if size.value <= 0:
            return 0.0, 0.0
        buf = (ctypes.c_ubyte * size.value)()
        if self._iphlpapi.GetIfTable(buf, byref(size), False) != 0:
            return 0.0, 0.0
        num = ctypes.cast(buf, POINTER(wintypes.DWORD)).contents.value
        row_size = sizeof(MIB_IFROW)
        offset = sizeof(wintypes.DWORD)
        rx_total = 0
        tx_total = 0
        for idx in range(num):
            row_ptr = ctypes.cast(
                ctypes.addressof(buf) + offset + idx * row_size, POINTER(MIB_IFROW)
            )
            row = row_ptr.contents
            if row.dwType != 24 and row.dwOperStatus == 5:
                rx_total += row.dwInOctets
                tx_total += row.dwOutOctets

        if self._prev_net is None:
            self._prev_net = (rx_total, tx_total, now)
            return 0.0, 0.0
        prx, ptx, pt = self._prev_net
        dt = max(0.2, now - pt)
        self._prev_net = (rx_total, tx_total, now)
        down_kbps = max(0.0, (rx_total - prx) / 1024.0 / dt)
        up_kbps = max(0.0, (tx_total - ptx) / 1024.0 / dt)
        return round(down_kbps, 1), round(up_kbps, 1)

    def has_fullscreen_window(self, own_hwnd: int = 0) -> bool:
        """Return True if any window is fullscreen/maximized or multitasking tiles cover the screen."""
        own_pid = os.getpid()
        if own_hwnd:
            target_mon = self._user32.MonitorFromWindow(own_hwnd, 2)
        else:
            target_mon = self._user32.MonitorFromPoint(wintypes.POINT(0, 0), 1)

        found = [False]
        rects: List[Tuple[int, int, int, int]] = []
        work_box: List[Optional[Tuple[int, int, int, int]]] = [None]
        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        cls_buf = ctypes.create_unicode_buffer(64)
        cloaked = ctypes.c_int(0)
        pid = ctypes.c_uint(0)
        rect = wintypes.RECT()
        mi = MONITORINFO()
        mi.cbSize = sizeof(MONITORINFO)

        @WNDENUMPROC
        def _cb(hwnd, _lparam):
            if own_hwnd and hwnd == own_hwnd:
                return True
            if not self._user32.IsWindowVisible(hwnd) or self._user32.IsIconic(hwnd):
                return True

            self._user32.GetWindowThreadProcessId(hwnd, byref(pid))
            if pid.value == own_pid:
                return True

            if self._dwmapi is not None:
                cloaked.value = 0
                hr = self._dwmapi.DwmGetWindowAttribute(hwnd, 14, byref(cloaked), sizeof(cloaked))
                if hr == 0 and cloaked.value != 0:
                    return True

            ex_style = self._user32.GetWindowLongW(hwnd, -20)
            if ex_style & 0x00000080:  # WS_EX_TOOLWINDOW
                return True
            if (ex_style & 0x00080020) == 0x00080020:  # WS_EX_LAYERED | WS_EX_TRANSPARENT
                return True

            self._user32.GetClassNameW(hwnd, cls_buf, 64)
            if cls_buf.value in _SHELL_WINDOW_CLASSES:
                return True

            win_mon = self._user32.MonitorFromWindow(hwnd, 0)
            if not win_mon or (target_mon and win_mon != target_mon):
                return True

            is_zoomed = bool(self._user32.IsZoomed(hwnd))
            if not is_zoomed and self._user32.GetWindowTextLengthW(hwnd) <= 0:
                return True

            got_rect = False
            if self._dwmapi is not None:
                hr = self._dwmapi.DwmGetWindowAttribute(hwnd, 9, byref(rect), sizeof(rect))
                if hr == 0:
                    got_rect = True
            if not got_rect and not self._user32.GetWindowRect(hwnd, byref(rect)):
                return True

            if not self._user32.GetMonitorInfoW(win_mon, byref(mi)):
                return True

            mr, wr = mi.rcMonitor, mi.rcWork
            work_ltrb = (wr.left, wr.top, wr.right, wr.bottom)
            if work_box[0] is None:
                work_box[0] = work_ltrb

            rl, rt, rr, rb = rect.left, rect.top, rect.right, rect.bottom
            if _is_window_rect_fullscreen(
                (rl, rt, rr, rb),
                is_zoomed,
                (mr.left, mr.top, mr.right, mr.bottom),
                work_ltrb,
            ):
                found[0] = True
                return False
            if (rr - rl) >= 200 and (rb - rt) >= 150:
                rects.append((rl, rt, rr, rb))
            return True

        try:
            self._user32.EnumWindows(_cb, 0)
        except Exception:
            pass
        if found[0]:
            return True
        if work_box[0] is not None and _is_desktop_covered(rects, work_box[0]):
            return True
        return False

    def is_fullscreen_foreground(self, own_hwnd: int = 0) -> bool:
        return self.has_fullscreen_window(own_hwnd)

    def sample(self, now: float, own_hwnd: int = 0, include_mic_apps: bool = False) -> SystemStats:
        stats = SystemStats()
        stats.cpu_pct = self._read_cpu()

        mem = MEMORYSTATUSEX()
        mem.dwLength = sizeof(MEMORYSTATUSEX)
        if self._kernel32.GlobalMemoryStatusEx(byref(mem)):
            stats.ram_pct = float(mem.dwMemoryLoad)
            total_gb = mem.ullTotalPhys / (1024 ** 3)
            avail_gb = mem.ullAvailPhys / (1024 ** 3)
            stats.ram_total_gb = round(total_gb, 1)
            stats.ram_used_gb = round(max(0.0, total_gb - avail_gb), 1)

        free_bytes = c_ulonglong(0)
        total_bytes = c_ulonglong(0)
        avail_bytes = c_ulonglong(0)
        if self._kernel32.GetDiskFreeSpaceExW(
            "C:\\", byref(avail_bytes), byref(total_bytes), byref(free_bytes)
        ):
            if total_bytes.value > 0:
                used = total_bytes.value - free_bytes.value
                stats.disk_pct = round((used / total_bytes.value) * 100.0, 1)

        pwr = SYSTEM_POWER_STATUS()
        if self._kernel32.GetSystemPowerStatus(byref(pwr)):
            stats.on_ac = pwr.ACLineStatus == 1
            if 0 <= pwr.BatteryLifePercent <= 100 and (pwr.BatteryFlag & 128) == 0:
                stats.battery_pct = int(pwr.BatteryLifePercent)

        stats.net_down_kbps, stats.net_up_kbps = self._read_net(now)
        (
            stats.volume_pct,
            stats.speaker_muted,
            stats.mic_muted,
            stats.mic_count,
        ) = self.get_audio_state()
        stats.fullscreen_active = self.is_fullscreen_foreground(own_hwnd)
        if include_mic_apps:
            stats.mic_active_apps, _ = self.get_mic_apps()
        return stats

    def get_speaker_state(self) -> Tuple[int, bool]:
        """Lightweight read of default output volume & mute."""
        spk = self._get_default_endpoint(eRender)
        if spk is not None:
            try:
                return int(round(spk.GetMasterVolumeLevelScalar() * 100)), bool(spk.GetMute())
            except Exception:
                pass
        return 50, False

    def get_render_sessions(self) -> List[AudioAppSession]:
        """Enumerate per-app audio output sessions for the Volume Mixer."""
        enum = self._get_enumerator()
        if enum is None:
            return []
        sessions: List[AudioAppSession] = []
        seen_pids: set[int] = set()
        try:
            dev = enum.GetDefaultAudioEndpoint(eRender, eConsole)
            mgr = dev.Activate(byref(IID_IAudioSessionManager2), CLSCTX_ALL, None).QueryInterface(
                IAudioSessionManager2
            )
            senum = mgr.GetSessionEnumerator()
            for i in range(senum.GetCount()):
                try:
                    ctrl = senum.GetSession(i)
                    state = ctrl.GetState()
                    if state == 2:  # AudioSessionStateExpired
                        continue
                    c2 = ctrl.QueryInterface(IAudioSessionControl2)
                    pid = int(c2.GetProcessId())
                    is_sys = False
                    try:
                        # IsSystemSoundsSession returns S_OK (0) for system sounds
                        is_sys = c2.IsSystemSoundsSession() == 0
                    except Exception:
                        pass
                    if is_sys:
                        name = "System Sounds"
                    elif pid > 0:
                        exe = self._pid_to_exe(pid)
                        name = _prettify_app_name(exe) if exe else f"App ({pid})"
                    else:
                        continue
                    if pid in seen_pids and not is_sys:
                        continue
                    seen_pids.add(pid)
                    sv = ctrl.QueryInterface(ISimpleAudioVolume)
                    vol_pct = int(round(sv.GetMasterVolume() * 100))
                    muted = bool(sv.GetMute())
                    sessions.append(
                        AudioAppSession(
                            pid=pid,
                            name=name,
                            volume_pct=vol_pct,
                            muted=muted,
                            active=(state == 1),
                        )
                    )
                except Exception:
                    continue
        except Exception:
            pass
        sessions.sort(key=lambda s: (not s.active, s.name.lower()))
        return sessions

    def set_app_volume(self, pid: int, pct: int) -> None:
        enum = self._get_enumerator()
        if enum is None:
            return
        scalar = max(0.0, min(1.0, pct / 100.0))
        try:
            dev = enum.GetDefaultAudioEndpoint(eRender, eConsole)
            mgr = dev.Activate(byref(IID_IAudioSessionManager2), CLSCTX_ALL, None).QueryInterface(
                IAudioSessionManager2
            )
            senum = mgr.GetSessionEnumerator()
            for i in range(senum.GetCount()):
                try:
                    ctrl = senum.GetSession(i)
                    c2 = ctrl.QueryInterface(IAudioSessionControl2)
                    if int(c2.GetProcessId()) == pid:
                        sv = ctrl.QueryInterface(ISimpleAudioVolume)
                        sv.SetMasterVolume(scalar, None)
                except Exception:
                    continue
        except Exception:
            pass

    def toggle_app_mute(self, pid: int) -> Optional[bool]:
        enum = self._get_enumerator()
        if enum is None:
            return None
        new_mute: Optional[bool] = None
        try:
            dev = enum.GetDefaultAudioEndpoint(eRender, eConsole)
            mgr = dev.Activate(byref(IID_IAudioSessionManager2), CLSCTX_ALL, None).QueryInterface(
                IAudioSessionManager2
            )
            senum = mgr.GetSessionEnumerator()
            for i in range(senum.GetCount()):
                try:
                    ctrl = senum.GetSession(i)
                    c2 = ctrl.QueryInterface(IAudioSessionControl2)
                    if int(c2.GetProcessId()) == pid:
                        sv = ctrl.QueryInterface(ISimpleAudioVolume)
                        if new_mute is None:
                            new_mute = not bool(sv.GetMute())
                        sv.SetMute(new_mute, None)
                except Exception:
                    continue
        except Exception:
            pass
        return new_mute


# ---------------- Brightness (DDC/CI + WMI), Process RAM & Power Profile Helpers ----------------

_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

_POWER_SCHEMES = {
    "battery": "a1841308-3541-4fab-bc81-f71556f20b4a",
    "balanced": "381b4222-f694-41f0-9685-ff5bb260df2e",
    "performance": "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c",
}


class _PHYSICAL_MONITOR(Structure):
    _fields_ = [
        ("hPhysicalMonitor", wintypes.HANDLE),
        ("szPhysicalMonitorDescription", wintypes.WCHAR * 128),
    ]


class _PROCESS_MEMORY_COUNTERS(Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def get_own_ram_mb() -> float:
    """Return Pixo's own current working set memory usage in MB."""
    try:
        k32 = ctypes.windll.kernel32
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi = ctypes.windll.psapi
        psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE,
            POINTER(_PROCESS_MEMORY_COUNTERS),
            wintypes.DWORD,
        ]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL

        pmc = _PROCESS_MEMORY_COUNTERS()
        pmc.cb = sizeof(_PROCESS_MEMORY_COUNTERS)
        if psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), byref(pmc), pmc.cb):
            return round(pmc.WorkingSetSize / (1024 * 1024), 1)
    except Exception:
        pass
    return 0.0


def _ddc_get_brightness(monitor_index: int = 0) -> Optional[int]:
    try:
        user32 = ctypes.windll.user32
        dxva2 = ctypes.windll.dxva2
        hmon = user32.MonitorFromPoint(wintypes.POINT(100, 100), 2)
        cnt = wintypes.DWORD(0)
        if not dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR(hmon, byref(cnt)) or cnt.value == 0:
            return None
        arr = (_PHYSICAL_MONITOR * cnt.value)()
        if not dxva2.GetPhysicalMonitorsFromHMONITOR(hmon, cnt.value, arr):
            return None
        try:
            mn, cur, mx = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
            if dxva2.GetMonitorBrightness(arr[0].hPhysicalMonitor, byref(mn), byref(cur), byref(mx)):
                span = max(1, mx.value - mn.value)
                return int(round(((cur.value - mn.value) / span) * 100))
        finally:
            dxva2.DestroyPhysicalMonitors(cnt.value, arr)
    except Exception:
        pass
    return None


def _ddc_set_brightness(pct: int) -> bool:
    try:
        user32 = ctypes.windll.user32
        dxva2 = ctypes.windll.dxva2
        hmon = user32.MonitorFromPoint(wintypes.POINT(100, 100), 2)
        cnt = wintypes.DWORD(0)
        if not dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR(hmon, byref(cnt)) or cnt.value == 0:
            return False
        arr = (_PHYSICAL_MONITOR * cnt.value)()
        if not dxva2.GetPhysicalMonitorsFromHMONITOR(hmon, cnt.value, arr):
            return False
        try:
            mn, cur, mx = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
            if dxva2.GetMonitorBrightness(arr[0].hPhysicalMonitor, byref(mn), byref(cur), byref(mx)):
                target = int(round(mn.value + (max(0, min(100, pct)) / 100.0) * (mx.value - mn.value)))
                return bool(dxva2.SetMonitorBrightness(arr[0].hPhysicalMonitor, target))
        finally:
            dxva2.DestroyPhysicalMonitors(cnt.value, arr)
    except Exception:
        pass
    return False


_brightness_lock = threading.Lock()
_pending_brightness: Optional[int] = None
_brightness_worker_running = False


def get_brightness_pct() -> Optional[int]:
    val = _ddc_get_brightness()
    if val is not None:
        return val
    try:
        out = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness).CurrentBrightness",
            ],
            capture_output=True,
            text=True,
            timeout=1.5,
            creationflags=_NO_WIN,
        )
        s = out.stdout.strip()
        if s.isdigit():
            return max(0, min(100, int(s)))
    except Exception:
        pass
    return None


def _brightness_flush_loop() -> None:
    global _pending_brightness, _brightness_worker_running
    while True:
        with _brightness_lock:
            target = _pending_brightness
            _pending_brightness = None
            if target is None:
                _brightness_worker_running = False
                return
        if not _ddc_set_brightness(target):
            try:
                subprocess.run(
                    [
                        "powershell",
                        "-NoProfile",
                        "-Command",
                        f"(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods).WmiSetBrightness(1, {target})",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=1.5,
                    creationflags=_NO_WIN,
                )
            except Exception:
                pass
        time.sleep(0.04)


def set_brightness_pct(pct: int) -> None:
    """Coalesce slider drags and apply DDC/CI (desktop) or WMI (laptop) brightness asynchronously."""
    global _pending_brightness, _brightness_worker_running
    pct = max(0, min(100, int(pct)))
    with _brightness_lock:
        _pending_brightness = pct
        if not _brightness_worker_running:
            _brightness_worker_running = True
            threading.Thread(target=_brightness_flush_loop, daemon=True).start()


def get_power_profile() -> str:
    try:
        out = subprocess.run(
            ["powercfg", "/getactivescheme"],
            capture_output=True,
            text=True,
            timeout=1.5,
            creationflags=_NO_WIN,
        ).stdout.lower()
        for name, guid in _POWER_SCHEMES.items():
            if guid in out:
                return name
    except Exception:
        pass
    return "balanced"


def set_power_profile(mode: str) -> None:
    guid = _POWER_SCHEMES.get(mode)
    if not guid:
        return
    try:
        subprocess.Popen(
            ["powercfg", "/setactive", guid],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=_NO_WIN,
        )
    except Exception:
        pass


class StatsWorker(QThread):
    """Background worker sampling Win32/CoreAudio stats & fast volume changes off the GUI thread."""

    stats_ready = pyqtSignal(object, float)  # SystemStats, own_ram_mb
    audio_changed = pyqtSignal(int, bool)  # volume_pct, speaker_muted
    fullscreen_changed = pyqtSignal(bool)

    def __init__(self, own_hwnd_fn, parent=None) -> None:
        super().__init__(parent)
        self._own_hwnd_fn = own_hwnd_fn
        self._running = True
        self._monitor: Optional[SystemMonitor] = None

    def stop(self) -> None:
        self._running = False
        self.wait(1500)

    def run(self) -> None:
        self._monitor = SystemMonitor()
        last_mic = 0.0
        last_full = 0.0
        last_fs = 0.0
        prev_fs: Optional[bool] = None
        prev_vol: Optional[int] = None
        prev_mute: Optional[bool] = None
        while self._running:
            now_m = time.monotonic()
            try:
                vol, muted = self._monitor.get_speaker_state()
                if prev_vol is not None and (vol != prev_vol or muted != prev_mute):
                    self.audio_changed.emit(vol, muted)
                prev_vol, prev_mute = vol, muted

                hwnd = self._own_hwnd_fn()
                if (now_m - last_fs) >= 0.28:
                    last_fs = now_m
                    fs_now = self._monitor.has_fullscreen_window(hwnd)
                    if prev_fs is None or fs_now != prev_fs:
                        prev_fs = fs_now
                        self.fullscreen_changed.emit(fs_now)

                if (now_m - last_full) >= 0.9:
                    last_full = now_m
                    scan_mic = (now_m - last_mic) >= 2.0
                    if scan_mic:
                        last_mic = now_m
                    stats = self._monitor.sample(now_m, hwnd, include_mic_apps=scan_mic)
                    ram_mb = get_own_ram_mb()
                    self.stats_ready.emit(stats, ram_mb)
            except Exception:
                pass
            self.msleep(140)

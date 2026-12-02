"""Pure Win32 + CoreAudio system monitor, PC-wide mic mute, mic-usage detector, and quick controls."""

from __future__ import annotations

import ctypes
import os
import subprocess
import winreg
from ctypes import POINTER, Structure, byref, c_ulonglong, sizeof, wintypes
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import comtypes
from comtypes import CLSCTX_ALL, GUID, HRESULT, IUnknown, COMMETHOD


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


class SystemMonitor:
    def __init__(self) -> None:
        self._kernel32 = ctypes.windll.kernel32
        self._user32 = ctypes.windll.user32
        self._iphlpapi = ctypes.windll.iphlpapi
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

    def is_fullscreen_foreground(self, own_hwnd: int = 0) -> bool:
        hwnd = self._user32.GetForegroundWindow()
        if not hwnd or hwnd == own_hwnd:
            return False
        cls_buf = ctypes.create_unicode_buffer(64)
        self._user32.GetClassNameW(hwnd, cls_buf, 64)
        cls_name = cls_buf.value
        if cls_name in ("Progman", "WorkerW", "Shell_TrayWnd", "Windows.UI.Core.CoreWindow"):
            return False

        rect = wintypes.RECT()
        if not self._user32.GetWindowRect(hwnd, byref(rect)):
            return False
        mon = self._user32.MonitorFromWindow(hwnd, 2)
        mi = MONITORINFO()
        mi.cbSize = sizeof(MONITORINFO)
        if not self._user32.GetMonitorInfoW(mon, byref(mi)):
            return False
        mr = mi.rcMonitor
        covers = (
            rect.left <= mr.left
            and rect.top <= mr.top
            and rect.right >= mr.right
            and rect.bottom >= mr.bottom
        )
        return covers and (rect.right - rect.left) >= 640 and (rect.bottom - rect.top) >= 480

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


# ---------------- Brightness & Power Profile Helpers ----------------

_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

_POWER_SCHEMES = {
    "battery": "a1841308-3541-4fab-bc81-f71556f20b4a",
    "balanced": "381b4222-f694-41f0-9685-ff5bb260df2e",
    "performance": "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c",
}


def get_brightness_pct() -> Optional[int]:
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
        val = out.stdout.strip()
        if val.isdigit():
            return max(0, min(100, int(val)))
    except Exception:
        pass
    return None


def set_brightness_pct(pct: int) -> None:
    pct = max(5, min(100, int(pct)))
    try:
        subprocess.Popen(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                f"(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods).WmiSetBrightness(1, {pct})",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=_NO_WIN,
        )
    except Exception:
        pass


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

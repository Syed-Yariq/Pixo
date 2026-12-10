"""Pure Win32 + CoreAudio system monitor, PC-wide mic mute, mic-usage detector, and quick controls."""

from __future__ import annotations

import ctypes
import mmap
import os
import struct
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
    game_fullscreen_active: bool = False
    gpu_pct: Optional[int] = None
    gpu_temp_c: Optional[int] = None
    cpu_temp_c: Optional[int] = None
    fps: Optional[float] = None
    frametime_ms: Optional[float] = None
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


class _AdlAdapterInfo(Structure):
    _fields_ = [
        ("iSize", ctypes.c_int),
        ("iAdapterIndex", ctypes.c_int),
        ("strUDID", ctypes.c_char * 256),
        ("iBusNumber", ctypes.c_int),
        ("iDeviceNumber", ctypes.c_int),
        ("iFunctionNumber", ctypes.c_int),
        ("iVendorID", ctypes.c_int),
        ("strAdapterName", ctypes.c_char * 256),
        ("strDisplayName", ctypes.c_char * 256),
        ("iPresent", ctypes.c_int),
        ("iExist", ctypes.c_int),
        ("strDriverPath", ctypes.c_char * 256),
        ("strDriverPathExt", ctypes.c_char * 256),
        ("strPNPString", ctypes.c_char * 256),
        ("iOSDisplayIndex", ctypes.c_int),
    ]


class _AdlSingleSensor(Structure):
    _fields_ = [("supported", ctypes.c_int), ("value", ctypes.c_int)]


class _AdlPmLogOutput(Structure):
    _fields_ = [("size", ctypes.c_int), ("sensors", _AdlSingleSensor * 256)]


class _AdlTemperature(Structure):
    _fields_ = [("iSize", ctypes.c_int), ("iTemperature", ctypes.c_int)]


class _AdlActivity(Structure):
    _fields_ = [
        ("iSize", ctypes.c_int),
        ("iEngineClock", ctypes.c_int),
        ("iMemoryClock", ctypes.c_int),
        ("iVddc", ctypes.c_int),
        ("iActivityPercent", ctypes.c_int),
        ("iCurrentPerformanceLevel", ctypes.c_int),
        ("iCurrentBusSpeed", ctypes.c_int),
        ("iCurrentBusLanes", ctypes.c_int),
        ("iMaximumBusLanes", ctypes.c_int),
        ("iReserved", ctypes.c_int),
    ]


class _DwmTimingInfo(Structure):
    _pack_ = 1
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("rateRefreshNum", wintypes.UINT),
        ("rateRefreshDen", wintypes.UINT),
        ("qpcRefreshPeriod", ctypes.c_uint64),
        ("rateComposeNum", wintypes.UINT),
        ("rateComposeDen", wintypes.UINT),
        ("qpcVBlank", ctypes.c_uint64),
        ("cRefresh", ctypes.c_uint64),
        ("cDXRefresh", ctypes.c_uint),
        ("qpcCompose", ctypes.c_uint64),
        ("cFrame", ctypes.c_uint64),
        ("cDXPresent", ctypes.c_uint),
        ("cRefreshFrame", ctypes.c_uint64),
        ("cFrameSubmitted", ctypes.c_uint64),
        ("cDXPresentSubmitted", ctypes.c_uint),
        ("cFrameConfirmed", ctypes.c_uint64),
        ("cDXPresentConfirmed", ctypes.c_uint),
        ("cRefreshConfirmed", ctypes.c_uint64),
        ("cDXRefreshConfirmed", ctypes.c_uint),
        ("cFramesLate", ctypes.c_uint64),
        ("cFramesOutstanding", ctypes.c_uint),
        ("cFrameDisplayed", ctypes.c_uint64),
        ("qpcFrameDisplayed", ctypes.c_uint64),
        ("cRefreshFrameDisplayed", ctypes.c_uint64),
        ("cFrameComplete", ctypes.c_uint64),
        ("qpcFrameComplete", ctypes.c_uint64),
        ("cFramePending", ctypes.c_uint64),
        ("qpcFramePending", ctypes.c_uint64),
        ("cFramesDisplayed", ctypes.c_uint64),
        ("cFramesComplete", ctypes.c_uint64),
        ("cFramesPending", ctypes.c_uint64),
        ("cFramesAvailable", ctypes.c_uint64),
        ("cFramesDropped", ctypes.c_uint64),
        ("cFramesMissed", ctypes.c_uint64),
        ("cRefreshNextDisplayed", ctypes.c_uint64),
        ("cRefreshNextPresented", ctypes.c_uint64),
        ("cRefreshesDisplayed", ctypes.c_uint64),
        ("cRefreshesPresented", ctypes.c_uint64),
        ("cRefreshStarted", ctypes.c_uint64),
        ("cPixelsReceived", ctypes.c_uint64),
        ("cPixelsDrawn", ctypes.c_uint64),
        ("cBuffersEmpty", ctypes.c_uint64),
    ]


class _AmdAdlReader:
    """User-mode GPU & APU sensor reader via AMD atiadlxx.dll (PMLog + Overdrive5)."""

    def __init__(self) -> None:
        self._adl = None
        self._ctx = None
        self._adapters: List[int] = []
        self._alloc_cb = None
        self._alloc_bufs: List[object] = []
        self._fm_adapter: Optional[int] = None
        self._fm_vidpn: int = 0
        self._fm_probed: bool = False
        self._failed = False

    def _ensure(self) -> bool:
        if self._ctx is not None:
            return True
        if self._failed:
            return False
        try:
            adl = ctypes.WinDLL("atiadlxx.dll")
            ALLOC = ctypes.WINFUNCTYPE(ctypes.c_void_p, ctypes.c_int)

            def _malloc(sz: int):
                buf = (ctypes.c_ubyte * max(1, int(sz)))()
                self._alloc_bufs.append(buf)
                return ctypes.addressof(buf)

            cb = ALLOC(_malloc)
            self._alloc_cb = cb
            ctx = ctypes.c_void_p()
            if adl.ADL2_Main_Control_Create(cb, 1, byref(ctx)) != 0 or not ctx.value:
                self._failed = True
                return False

            cnt = ctypes.c_int(0)
            if adl.ADL2_Adapter_NumberOfAdapters_Get(ctx, byref(cnt)) != 0 or cnt.value <= 0:
                adl.ADL2_Main_Control_Destroy(ctx)
                self._failed = True
                return False

            arr = (_AdlAdapterInfo * cnt.value)()
            for item in arr:
                item.iSize = sizeof(_AdlAdapterInfo)
            adl.ADL2_Adapter_AdapterInfo_Get(ctx, arr, sizeof(arr))

            seen_bus = set()
            idxs: List[int] = []
            for item in arr:
                if not item.iPresent or item.iBusNumber in seen_bus:
                    continue
                seen_bus.add(item.iBusNumber)
                idxs.append(int(item.iAdapterIndex))

            self._adl = adl
            self._ctx = ctx
            self._adapters = idxs
            return bool(self._adapters)
        except Exception:
            self._failed = True
            return False

    def sample(self) -> Tuple[Optional[int], Optional[int], Optional[int]]:
        """Return (gpu_pct, gpu_temp_c, cpu_temp_c)."""
        if not self._ensure():
            return None, None, None
        gpu_pct: Optional[int] = None
        gpu_temp: Optional[int] = None
        cpu_temp: Optional[int] = None
        soc_temp: Optional[int] = None

        pm = _AdlPmLogOutput()
        has_pmlog = hasattr(self._adl, "ADL2_New_QueryPMLogData_Get")
        best_score = -1

        for idx in self._adapters:
            if has_pmlog:
                pm.size = sizeof(_AdlPmLogOutput)
                try:
                    if self._adl.ADL2_New_QueryPMLogData_Get(self._ctx, idx, byref(pm)) == 0:
                        # 8=EDGE temp, 19=GFX activity, 29=SOC temp, 32=CPU temp
                        s_edge = pm.sensors[8]
                        s_act = pm.sensors[19]
                        s_soc = pm.sensors[29]
                        s_cpu = pm.sensors[32]
                        if s_cpu.supported and 10 <= s_cpu.value <= 120:
                            cpu_temp = int(s_cpu.value)
                        if s_soc.supported and 10 <= s_soc.value <= 120:
                            soc_temp = int(s_soc.value)

                        # Prefer discrete GPU (supports EDGE sensor 8 and/or higher GFX usage)
                        score = (200 if s_edge.supported else 0) + (int(s_act.value) if s_act.supported else 0)
                        if (s_edge.supported or s_act.supported) and score > best_score:
                            best_score = score
                            if s_act.supported and 0 <= s_act.value <= 100:
                                gpu_pct = int(s_act.value)
                            if s_edge.supported and 10 <= s_edge.value <= 120:
                                gpu_temp = int(s_edge.value)
                except Exception:
                    pass

            if gpu_temp is None and hasattr(self._adl, "ADL2_Overdrive5_Temperature_Get"):
                try:
                    t = _AdlTemperature(iSize=sizeof(_AdlTemperature))
                    if self._adl.ADL2_Overdrive5_Temperature_Get(self._ctx, idx, 0, byref(t)) == 0:
                        c = int(round(t.iTemperature / 1000.0))
                        if 10 <= c <= 120:
                            gpu_temp = c
                except Exception:
                    pass

            if gpu_pct is None and hasattr(self._adl, "ADL2_Overdrive5_CurrentActivity_Get"):
                try:
                    act = _AdlActivity(iSize=sizeof(_AdlActivity))
                    if self._adl.ADL2_Overdrive5_CurrentActivity_Get(self._ctx, idx, byref(act)) == 0:
                        if 0 <= act.iActivityPercent <= 100:
                            gpu_pct = int(act.iActivityPercent)
                except Exception:
                    pass

        return gpu_pct, gpu_temp, (cpu_temp if cpu_temp is not None else soc_temp)

    def _init_frame_metrics(self) -> None:
        if self._fm_probed or not self._ensure():
            return
        self._fm_probed = True
        required = (
            "ADL2_Adapter_FrameMetrics_Caps",
            "ADL2_Adapter_FrameMetrics_Start",
            "ADL2_Adapter_FrameMetrics_Get",
        )
        if not all(hasattr(self._adl, fn) for fn in required):
            return

        # Order discrete GPU (EDGE temp sensor 8 supported) ahead of iGPU
        discrete: List[int] = []
        other: List[int] = []
        pm = _AdlPmLogOutput()
        has_pm = hasattr(self._adl, "ADL2_New_QueryPMLogData_Get")
        for idx in self._adapters:
            is_dgpu = False
            if has_pm:
                pm.size = sizeof(_AdlPmLogOutput)
                try:
                    if self._adl.ADL2_New_QueryPMLogData_Get(self._ctx, idx, byref(pm)) == 0:
                        is_dgpu = bool(pm.sensors[8].supported)
                except Exception:
                    pass
            (discrete if is_dgpu else other).append(idx)
        candidates = discrete + list(reversed(other))

        for idx in candidates:
            try:
                sup = ctypes.c_int(0)
                if self._adl.ADL2_Adapter_FrameMetrics_Caps(self._ctx, idx, byref(sup)) != 0 or not sup.value:
                    continue
                if self._adl.ADL2_Adapter_FrameMetrics_Start(self._ctx, idx, 0) != 0:
                    continue
                fps_f = ctypes.c_float(-1.0)
                rc = self._adl.ADL2_Adapter_FrameMetrics_Get(self._ctx, idx, 0, byref(fps_f))
                if rc == 0 and fps_f.value >= 0.0:
                    self._fm_adapter = idx
                    self._fm_vidpn = 0
                    return
                if hasattr(self._adl, "ADL2_Adapter_FrameMetrics_Stop"):
                    self._adl.ADL2_Adapter_FrameMetrics_Stop(self._ctx, idx, 0)
            except Exception:
                pass

    def sample_fps(self) -> Optional[float]:
        """Return live GPU driver FPS via AMD ADL FrameMetrics, or None if unavailable."""
        if not self._ensure():
            return None
        if not self._fm_probed:
            self._init_frame_metrics()
        if self._fm_adapter is None:
            return None
        try:
            fps_f = ctypes.c_float(-1.0)
            rc = self._adl.ADL2_Adapter_FrameMetrics_Get(
                self._ctx, self._fm_adapter, self._fm_vidpn, byref(fps_f)
            )
            if rc != 0:
                sup = ctypes.c_int(0)
                self._adl.ADL2_Adapter_FrameMetrics_Caps(self._ctx, self._fm_adapter, byref(sup))
                self._adl.ADL2_Adapter_FrameMetrics_Start(self._ctx, self._fm_adapter, self._fm_vidpn)
                return None
            return float(fps_f.value) if fps_f.value >= 0.0 else None
        except Exception:
            return None

    def close(self) -> None:
        if self._adl is not None and self._ctx is not None:
            if self._fm_adapter is not None and hasattr(self._adl, "ADL2_Adapter_FrameMetrics_Stop"):
                try:
                    self._adl.ADL2_Adapter_FrameMetrics_Stop(self._ctx, self._fm_adapter, self._fm_vidpn)
                except Exception:
                    pass
            try:
                self._adl.ADL2_Main_Control_Destroy(self._ctx)
            except Exception:
                pass
        self._fm_adapter = None
        self._fm_probed = False
        self._ctx = None
        self._alloc_cb = None
        self._alloc_bufs.clear()


class _PdhCounterReader:
    """Lightweight user-mode PDH query for GPU utilization (any vendor) & ACPI thermal zones."""

    def __init__(self) -> None:
        self._pdh = None
        self._query = None
        self._gpu_c = None
        self._thm_c = None
        self._primed = False
        self._failed = False

    def _ensure(self) -> bool:
        if self._query is not None:
            return True
        if self._failed:
            return False
        try:
            pdh = ctypes.WinDLL("pdh.dll")
            q = ctypes.c_void_p()
            if pdh.PdhOpenQueryW(None, 0, byref(q)) != 0 or not q.value:
                self._failed = True
                return False
            gpu_c = ctypes.c_void_p()
            thm_c = ctypes.c_void_p()
            if pdh.PdhAddEnglishCounterW(q, r"\GPU Engine(*)\Utilization Percentage", 0, byref(gpu_c)) != 0:
                gpu_c = ctypes.c_void_p()
            if pdh.PdhAddEnglishCounterW(q, r"\Thermal Zone Information(*)\Temperature", 0, byref(thm_c)) != 0:
                thm_c = ctypes.c_void_p()
            if not gpu_c.value and not thm_c.value:
                pdh.PdhCloseQuery(q)
                self._failed = True
                return False
            pdh.PdhCollectQueryData(q)
            self._pdh = pdh
            self._query = q
            self._gpu_c = gpu_c
            self._thm_c = thm_c
            return True
        except Exception:
            self._failed = True
            return False

    def _read_double_array(self, counter_handle) -> List[Tuple[str, float]]:
        if not counter_handle or not counter_handle.value:
            return []
        PDH_FMT_DOUBLE = 0x00000200
        PDH_MORE_DATA = 0x800007D2

        class _Item(Structure):
            _fields_ = [
                ("szName", ctypes.c_wchar_p),
                ("CStatus", wintypes.DWORD),
                ("reserved", wintypes.DWORD),
                ("doubleValue", ctypes.c_double),
            ]

        buf_sz = wintypes.DWORD(0)
        count = wintypes.DWORD(0)
        rc = self._pdh.PdhGetFormattedCounterArrayW(counter_handle, PDH_FMT_DOUBLE, byref(buf_sz), byref(count), None)
        if (rc & 0xFFFFFFFF) != PDH_MORE_DATA or buf_sz.value == 0:
            return []
        buf = (ctypes.c_ubyte * buf_sz.value)()
        rc = self._pdh.PdhGetFormattedCounterArrayW(counter_handle, PDH_FMT_DOUBLE, byref(buf_sz), byref(count), buf)
        if rc != 0 or count.value == 0:
            return []
        items = ctypes.cast(buf, POINTER(_Item))
        out: List[Tuple[str, float]] = []
        for i in range(count.value):
            it = items[i]
            if it.CStatus == 0:
                out.append((it.szName or "", float(it.doubleValue)))
        return out

    def sample(self) -> Tuple[Optional[int], Optional[int]]:
        """Return (gpu_pct, thermal_c)."""
        if not self._ensure():
            return None, None
        try:
            if self._pdh.PdhCollectQueryData(self._query) != 0:
                return None, None
            if not self._primed:
                self._primed = True
                return None, None
            gpu_pct: Optional[int] = None
            gpu_vals = self._read_double_array(self._gpu_c)
            if gpu_vals:
                eng_totals: dict[str, float] = {}
                for name, val in gpu_vals:
                    key = name.split("engtype_")[-1] if "engtype_" in name else "0"
                    eng_totals[key] = eng_totals.get(key, 0.0) + max(0.0, val)
                if eng_totals:
                    gpu_pct = max(0, min(100, int(round(max(eng_totals.values())))))

            thm_c: Optional[int] = None
            thm_vals = self._read_double_array(self._thm_c)
            temps: List[int] = []
            for _n, val in thm_vals:
                c = int(round(val - 273.15)) if val > 200.0 else int(round(val))
                if 15 <= c <= 120:
                    temps.append(c)
            if temps:
                thm_c = max(temps)
            return gpu_pct, thm_c
        except Exception:
            return None, None

    def close(self) -> None:
        if self._pdh is not None and self._query is not None:
            try:
                self._pdh.PdhCloseQuery(self._query)
            except Exception:
                pass
        self._query = None


def _read_nvml_stats() -> Tuple[Optional[int], Optional[int]]:
    """Optional NVIDIA GPU utilization & temperature via nvml.dll."""
    if not os.path.exists(r"C:\Windows\System32\nvml.dll"):
        return None, None
    try:
        nvml = ctypes.WinDLL("nvml.dll")

        class _Util(Structure):
            _fields_ = [("gpu", wintypes.UINT), ("memory", wintypes.UINT)]

        if nvml.nvmlInit_v2() != 0:
            return None, None
        try:
            dev = ctypes.c_void_p()
            if nvml.nvmlDeviceGetHandleByIndex_v2(0, byref(dev)) != 0:
                return None, None
            u = _Util()
            pct = int(u.gpu) if nvml.nvmlDeviceGetUtilizationRates(dev, byref(u)) == 0 else None
            t = wintypes.UINT(0)
            temp = int(t.value) if nvml.nvmlDeviceGetTemperature(dev, 0, byref(t)) == 0 else None
            return pct, temp
        finally:
            try:
                nvml.nvmlShutdown()
            except Exception:
                pass
    except Exception:
        return None, None


class _FpsSampler:
    """Read live FPS & frametime via RTSS shared memory, AMD ADL FrameMetrics, or DWM timing."""

    def __init__(self, adl: Optional[_AmdAdlReader] = None) -> None:
        self._adl = adl
        self._kernel32 = ctypes.windll.kernel32
        self._kernel32.OpenFileMappingW.restype = wintypes.HANDLE
        self._dwmapi = None
        try:
            self._dwmapi = ctypes.WinDLL("dwmapi.dll")
        except Exception:
            pass
        self._prev_frames: Optional[int] = None
        self._prev_t: float = 0.0

    def sample(self, fg_pid: int) -> Tuple[Optional[float], Optional[float]]:
        # 1) RTSS Shared Memory (exact per-game FPS & frametime when Afterburner/RTSS is running)
        h_map = None
        try:
            h_map = self._kernel32.OpenFileMappingW(0x0004, False, "RTSSSharedMemoryV2")
            if h_map:
                mm = mmap.mmap(-1, 65536, tagname="RTSSSharedMemoryV2", access=mmap.ACCESS_READ)
                try:
                    sig, ver, entry_sz, entry_off, entry_cnt = struct.unpack_from("<4sIIII", mm, 0)
                    if sig == b"RTSS" and entry_sz >= 300 and entry_cnt <= 256:
                        best_fps: Optional[float] = None
                        best_ft: Optional[float] = None
                        for i in range(entry_cnt):
                            base = entry_off + i * entry_sz
                            if base + 304 > len(mm):
                                break
                            pid = struct.unpack_from("<I", mm, base)[0]
                            if pid == 0:
                                continue
                            # dwTime0, dwTime1, dwFrames, dwFrameTime sit right after dwProcessID(4)+szName(260)+dwFlags(4)
                            t0, t1, frames, ft_us = struct.unpack_from("<IIII", mm, base + 268)
                            dt_ms = t1 - t0
                            if dt_ms > 0 and frames > 0:
                                fps = (frames * 1000.0) / dt_ms
                                ft_ms = (ft_us / 1000.0) if ft_us > 0 else (1000.0 / max(1.0, fps))
                                if pid == fg_pid:
                                    return round(fps, 1), round(ft_ms, 1)
                                if best_fps is None:
                                    best_fps, best_ft = round(fps, 1), round(ft_ms, 1)
                        if best_fps is not None:
                            return best_fps, best_ft
                finally:
                    mm.close()
        except Exception:
            pass
        finally:
            if h_map:
                try:
                    self._kernel32.CloseHandle(h_map)
                except Exception:
                    pass

        # 2) AMD Driver FrameMetrics (real kernel-measured FPS without RTSS/admin)
        if self._adl is not None:
            adl_fps = self._adl.sample_fps()
            if adl_fps is not None and 1.0 <= adl_fps <= 2000.0:
                return round(adl_fps, 1), max(0.1, round(1000.0 / adl_fps, 1))

        # 3) DWM composition frame timing delta (windowed / borderless compose cadence)
        if self._dwmapi is not None:
            try:
                ti = _DwmTimingInfo()
                ti.cbSize = sizeof(_DwmTimingInfo)
                if self._dwmapi.DwmGetCompositionTimingInfo(None, byref(ti)) == 0:
                    now = time.monotonic()
                    frames = int(ti.cFrame)
                    if self._prev_frames is not None and (now - self._prev_t) > 0.2:
                        df = frames - self._prev_frames
                        dt = now - self._prev_t
                        self._prev_frames = frames
                        self._prev_t = now
                        if 0 < df < 2000:
                            fps = df / dt
                            return round(fps, 1), round(1000.0 / max(1.0, fps), 1)
                    else:
                        self._prev_frames = frames
                        self._prev_t = now
            except Exception:
                pass
        return None, None


class SystemMonitor:
    def __init__(self) -> None:
        self._kernel32 = ctypes.windll.kernel32
        self._user32 = ctypes.windll.user32
        self._iphlpapi = ctypes.windll.iphlpapi
        try:
            self._dwmapi = ctypes.windll.dwmapi
        except Exception:
            self._dwmapi = None
        try:
            self._shell32 = ctypes.windll.shell32
        except Exception:
            self._shell32 = None
        self._adl = _AmdAdlReader()
        self._pdh = _PdhCounterReader()
        self._fps = _FpsSampler(self._adl)
        self._prev_cpu: Optional[Tuple[int, int, int]] = None
        self._prev_net: Optional[Tuple[int, int, float]] = None
        self._com_init = False

    def close(self) -> None:
        self._adl.close()
        self._pdh.close()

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
                                    pid = int(c2.GetProcessId())
                                    if pid == os.getpid():
                                        continue
                                    exe = self._pid_to_exe(pid)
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

    def is_foreground_fullscreen_game(self, own_hwnd: int = 0) -> bool:
        """Return True if the active foreground window covers the full monitor (borderless/exclusive game)."""
        hwnd = self._user32.GetForegroundWindow()
        if not hwnd or (own_hwnd and hwnd == own_hwnd):
            return False
        if not self._user32.IsWindowVisible(hwnd) or self._user32.IsIconic(hwnd):
            return False
        pid = ctypes.c_uint(0)
        self._user32.GetWindowThreadProcessId(hwnd, byref(pid))
        if pid.value == os.getpid():
            return False

        if self._dwmapi is not None:
            cloaked = ctypes.c_int(0)
            if self._dwmapi.DwmGetWindowAttribute(hwnd, 14, byref(cloaked), sizeof(cloaked)) == 0 and cloaked.value != 0:
                return False

        ex_style = self._user32.GetWindowLongW(hwnd, -20)
        if (ex_style & 0x00000080) or (ex_style & 0x00080020) == 0x00080020:
            return False

        cls_buf = ctypes.create_unicode_buffer(64)
        self._user32.GetClassNameW(hwnd, cls_buf, 64)
        if cls_buf.value in _SHELL_WINDOW_CLASSES:
            return False

        win_mon = self._user32.MonitorFromWindow(hwnd, 2)
        if own_hwnd:
            own_mon = self._user32.MonitorFromWindow(own_hwnd, 2)
            if own_mon and win_mon != own_mon:
                return False
        if not win_mon:
            return False

        # Exclusive Direct3D fullscreen (including stretched non-native resolutions)
        if self._shell32 is not None:
            try:
                quns = ctypes.c_int(0)
                if self._shell32.SHQueryUserNotificationState(byref(quns)) == 0 and quns.value == 3:
                    return True
            except Exception:
                pass

        rect = wintypes.RECT()
        if not self._user32.GetWindowRect(hwnd, byref(rect)):
            return False
        mi = MONITORINFO()
        mi.cbSize = sizeof(MONITORINFO)
        if not self._user32.GetMonitorInfoW(win_mon, byref(mi)):
            return False
        mr = mi.rcMonitor
        return (
            rect.left <= mr.left + 4
            and rect.top <= mr.top + 4
            and rect.right >= mr.right - 4
            and rect.bottom >= mr.bottom - 4
            and (rect.right - rect.left) >= 640
            and (rect.bottom - rect.top) >= 480
        )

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
        stats.game_fullscreen_active = self.is_foreground_fullscreen_game(own_hwnd)

        # GPU %, GPU/CPU temps, and FPS/Frametime
        gpu_pct, gpu_temp, cpu_temp = self._adl.sample()
        if gpu_pct is None or gpu_temp is None:
            nv_pct, nv_temp = _read_nvml_stats()
            if gpu_pct is None:
                gpu_pct = nv_pct
            if gpu_temp is None:
                gpu_temp = nv_temp
        if gpu_pct is None or cpu_temp is None:
            pdh_gpu, pdh_thm = self._pdh.sample()
            if gpu_pct is None:
                gpu_pct = pdh_gpu
            if cpu_temp is None:
                cpu_temp = pdh_thm

        fg_pid = 0
        try:
            fg_hwnd = self._user32.GetForegroundWindow()
            if fg_hwnd:
                p = ctypes.c_uint(0)
                self._user32.GetWindowThreadProcessId(fg_hwnd, byref(p))
                fg_pid = int(p.value)
        except Exception:
            pass
        fps, ft_ms = self._fps.sample(fg_pid)

        stats.gpu_pct = gpu_pct
        stats.gpu_temp_c = gpu_temp
        stats.cpu_temp_c = cpu_temp
        stats.fps = fps
        stats.frametime_ms = ft_ms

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
    game_fullscreen_changed = pyqtSignal(bool)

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
        self._monitor._adl._init_frame_metrics()
        last_mic = 0.0
        last_full = 0.0
        last_fs = 0.0
        prev_fs: Optional[bool] = None
        prev_gfs: Optional[bool] = None
        prev_vol: Optional[int] = None
        prev_mute: Optional[bool] = None
        try:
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
                        gfs_now = self._monitor.is_foreground_fullscreen_game(hwnd)
                        if prev_gfs is None or gfs_now != prev_gfs:
                            prev_gfs = gfs_now
                            self.game_fullscreen_changed.emit(gfs_now)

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
        finally:
            self._monitor.close()

"""Wireless peripheral battery monitoring via Windows SetupAPI, XInput, and power status."""

from __future__ import annotations

import ctypes
import re
import threading
from ctypes import wintypes
from dataclasses import dataclass
from typing import List, Tuple

from PyQt6.QtCore import QObject, QTimer, pyqtSignal


@dataclass
class PeripheralBattery:
    id: str
    name: str
    kind: str  # earbuds | headphones | mouse | keyboard | controller | pc | bluetooth
    category_label: str
    battery_pct: int
    charging: bool = False


# --- Win32 SetupAPI structures for DEVPKEY_Bluetooth_Battery / HID Battery ---

class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _DEVPROPKEY(ctypes.Structure):
    _fields_ = [
        ("fmtid", _GUID),
        ("pid", wintypes.ULONG),
    ]


class _SP_DEVINFO_DATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("ClassGuid", _GUID),
        ("DevInst", wintypes.DWORD),
        ("Reserved", ctypes.c_void_p),
    ]


def _make_guid(d1: int, d2: int, d3: int, d4: List[int]) -> _GUID:
    g = _GUID()
    g.Data1 = d1
    g.Data2 = d2
    g.Data3 = d3
    for i, b in enumerate(d4):
        g.Data4[i] = b
    return g


_PKEY_BATTERY = _DEVPROPKEY(
    _make_guid(0x104EA319, 0x6EE2, 0x4701, [0xBD, 0x47, 0x8D, 0xDB, 0xF4, 0x25, 0xBB, 0xE5]), 2
)
_PKEY_FRIENDLY_NAME = _DEVPROPKEY(
    _make_guid(0xA45C254E, 0xDF1C, 0x4EFD, [0x80, 0x20, 0x67, 0xD1, 0x46, 0xA8, 0x50, 0xE0]), 14
)
_PKEY_DEVICE_DESC = _DEVPROPKEY(
    _make_guid(0xA45C254E, 0xDF1C, 0x4EFD, [0x80, 0x20, 0x67, 0xD1, 0x46, 0xA8, 0x50, 0xE0]), 2
)
_PKEY_CLASS = _DEVPROPKEY(
    _make_guid(0xA45C254E, 0xDF1C, 0x4EFD, [0x80, 0x20, 0x67, 0xD1, 0x46, 0xA8, 0x50, 0xE0]), 9
)

_DIGCF_PRESENT = 0x02
_DIGCF_ALLCLASSES = 0x04
_INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value


class _XINPUT_BATTERY_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BatteryType", ctypes.c_ubyte),
        ("BatteryLevel", ctypes.c_ubyte),
    ]


class _SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_byte),
        ("BatteryFlag", ctypes.c_byte),
        ("BatteryLifePercent", ctypes.c_byte),
        ("SystemStatusFlag", ctypes.c_byte),
        ("BatteryLifeTime", wintypes.DWORD),
        ("BatteryFullLifeTime", wintypes.DWORD),
    ]


_CLEAN_SUFFIX_RE = re.compile(
    r"\s*(?:\(?\s*(?:Hands-Free(?:\s+AG\s+Audio)?|Stereo|Avrcp\s+Transport|AVRCP|LE|BLE)\s*\)?)$",
    re.IGNORECASE,
)


def _clean_device_name(raw: str) -> str:
    name = (raw or "").strip()
    for _ in range(2):
        name = _CLEAN_SUFFIX_RE.sub("", name).strip()
    return name or "Wireless Device"


def _classify_device(name: str, dev_class: str, inst_id: str) -> Tuple[str, str]:
    text = f"{name} {dev_class} {inst_id}".lower()
    if any(k in text for k in ("airpod", "earbud", "buds", "wf-", "linkbuds", "jabra elite", "tws", "earfun")):
        return "earbuds", "Earbuds"
    if any(
        k in text
        for k in (
            "headphone", "headset", "wh-", "bose", "arctis", "hyperx", "kraken",
            "blackshark", "barracuda", "sennheiser", "momentum", "sony", "beats",
            "hands-free", "audio", "hfp",
        )
    ):
        return "headphones", "Headphones"
    if any(
        k in text
        for k in (
            "mouse", "g pro", "superlight", "viper", "deathadder", "basilisk",
            "mx master", "mx anywhere", "aerox", "model o", "orochi", "g305", "g502",
        )
    ):
        return "mouse", "Mouse"
    if any(
        k in text
        for k in (
            "keyboard", "keychron", "k380", "mx keys", "g915", "blackwidow",
            "huntsman", "wooting", "nuphy", "anne pro", "rk61",
        )
    ):
        return "keyboard", "Keyboard"
    if any(
        k in text
        for k in ("xbox", "controller", "gamepad", "dualsense", "dualshock", "joy-con", "8bitdo")
    ):
        return "controller", "Controller"
    return "bluetooth", "Wireless"


def query_peripheral_batteries() -> List[PeripheralBattery]:
    """Read connected wireless peripheral battery percentages via Windows SetupAPI & XInput."""
    results: List[PeripheralBattery] = []
    seen_names: dict[str, int] = {}

    # 1. Windows PnP SetupAPI (Bluetooth HFP, BLE GATT Battery Service, HID++ / Wireless)
    try:
        sa = ctypes.windll.setupapi
        sa.SetupDiGetClassDevsW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, wintypes.HWND, wintypes.DWORD]
        sa.SetupDiGetClassDevsW.restype = wintypes.HANDLE
        sa.SetupDiEnumDeviceInfo.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(_SP_DEVINFO_DATA)]
        sa.SetupDiEnumDeviceInfo.restype = wintypes.BOOL
        sa.SetupDiGetDevicePropertyW.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_SP_DEVINFO_DATA),
            ctypes.POINTER(_DEVPROPKEY),
            ctypes.POINTER(wintypes.ULONG),
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
            wintypes.DWORD,
        ]
        sa.SetupDiGetDevicePropertyW.restype = wintypes.BOOL
        sa.SetupDiGetDeviceInstanceIdW.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_SP_DEVINFO_DATA),
            wintypes.LPWSTR,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        sa.SetupDiGetDeviceInstanceIdW.restype = wintypes.BOOL
        sa.SetupDiDestroyDeviceInfoList.argtypes = [wintypes.HANDLE]

        h_devs = sa.SetupDiGetClassDevsW(None, None, None, _DIGCF_ALLCLASSES | _DIGCF_PRESENT)
        if h_devs and h_devs != _INVALID_HANDLE_VALUE:
            try:
                dev = _SP_DEVINFO_DATA()
                dev.cbSize = ctypes.sizeof(dev)
                idx = 0
                prop_type = wintypes.ULONG()
                req_sz = wintypes.DWORD()
                batt_buf = (ctypes.c_ubyte * 16)()
                str_buf = (ctypes.c_wchar * 260)()
                id_buf = (ctypes.c_wchar * 260)()

                def _read_prop_str(pk: _DEVPROPKEY) -> str:
                    pt = wintypes.ULONG()
                    rq = wintypes.DWORD()
                    if sa.SetupDiGetDevicePropertyW(
                        h_devs, ctypes.byref(dev), ctypes.byref(pk), ctypes.byref(pt), str_buf, 520, ctypes.byref(rq), 0
                    ):
                        return str_buf.value
                    return ""

                while sa.SetupDiEnumDeviceInfo(h_devs, idx, ctypes.byref(dev)):
                    idx += 1
                    if not sa.SetupDiGetDevicePropertyW(
                        h_devs,
                        ctypes.byref(dev),
                        ctypes.byref(_PKEY_BATTERY),
                        ctypes.byref(prop_type),
                        batt_buf,
                        16,
                        ctypes.byref(req_sz),
                        0,
                    ):
                        continue

                    pct = int(batt_buf[0])
                    if not (0 <= pct <= 100):
                        continue

                    raw_name = _read_prop_str(_PKEY_FRIENDLY_NAME) or _read_prop_str(_PKEY_DEVICE_DESC)
                    dev_cls = _read_prop_str(_PKEY_CLASS)
                    inst_id = ""
                    if sa.SetupDiGetDeviceInstanceIdW(h_devs, ctypes.byref(dev), id_buf, 260, ctypes.byref(req_sz)):
                        inst_id = id_buf.value

                    name = _clean_device_name(raw_name)
                    kind, cat = _classify_device(raw_name, dev_cls, inst_id)
                    norm_key = name.lower()
                    if norm_key in seen_names:
                        existing_idx = seen_names[norm_key]
                        if results[existing_idx].kind == "bluetooth" and kind != "bluetooth":
                            results[existing_idx].kind = kind
                            results[existing_idx].category_label = cat
                        continue

                    seen_names[norm_key] = len(results)
                    results.append(
                        PeripheralBattery(
                            id=inst_id or norm_key,
                            name=name,
                            kind=kind,
                            category_label=cat,
                            battery_pct=pct,
                        )
                    )
            finally:
                sa.SetupDiDestroyDeviceInfoList(h_devs)
    except Exception:
        pass

    # 2. XInput Wireless Controllers (Xbox / XInput gamepads)
    try:
        xinput = None
        for dll_name in ("xinput1_4", "xinput9_1_0"):
            try:
                xinput = ctypes.WinDLL(dll_name)
                if hasattr(xinput, "XInputGetBatteryInformation"):
                    break
                xinput = None
            except Exception:
                xinput = None

        if xinput is not None:
            fn = xinput.XInputGetBatteryInformation
            fn.argtypes = [wintypes.DWORD, ctypes.c_ubyte, ctypes.POINTER(_XINPUT_BATTERY_INFORMATION)]
            fn.restype = wintypes.DWORD
            level_map = {0: 10, 1: 30, 2: 65, 3: 95}
            for slot in range(4):
                binfo = _XINPUT_BATTERY_INFORMATION()
                if fn(slot, 0, ctypes.byref(binfo)) == 0:
                    # 2 = Alkaline, 3 = NiMH (skip 0=Disconnected, 1=Wired)
                    if binfo.BatteryType in (2, 3):
                        pct = level_map.get(int(binfo.BatteryLevel), 50)
                        cname = f"Xbox Controller #{slot + 1}"
                        norm = cname.lower()
                        if norm not in seen_names:
                            seen_names[norm] = len(results)
                            results.append(
                                PeripheralBattery(
                                    id=f"xinput:{slot}",
                                    name=cname,
                                    kind="controller",
                                    category_label="Controller",
                                    battery_pct=pct,
                                )
                            )
    except Exception:
        pass

    # 3. System / Laptop Battery (only if machine actually has a battery)
    try:
        pwr = _SYSTEM_POWER_STATUS()
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(pwr)):
            if 0 <= pwr.BatteryLifePercent <= 100 and (pwr.BatteryFlag & 128) == 0:
                results.append(
                    PeripheralBattery(
                        id="system:pc",
                        name="This PC",
                        kind="pc",
                        category_label="Laptop Battery",
                        battery_pct=int(pwr.BatteryLifePercent),
                        charging=(pwr.ACLineStatus == 1),
                    )
                )
    except Exception:
        pass

    return results


class PeripheralBatteryMonitor(QObject):
    """Background poller for wireless peripheral battery levels."""

    batteries_updated = pyqtSignal(list)

    def __init__(self, interval_ms: int = 15000, parent=None) -> None:
        super().__init__(parent)
        self._busy = False
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self.refresh_now)
        self._timer.start()
        QTimer.singleShot(800, self.refresh_now)

    def refresh_now(self) -> None:
        if self._busy:
            return
        self._busy = True

        def _run() -> None:
            try:
                items = query_peripheral_batteries()
                self.batteries_updated.emit(items)
            except Exception:
                pass
            finally:
                self._busy = False

        threading.Thread(target=_run, daemon=True).start()

    def stop(self) -> None:
        self._timer.stop()

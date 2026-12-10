"""Wireless peripheral battery monitoring via Windows SetupAPI, XInput, and power status."""

from __future__ import annotations

import ctypes
import re
import threading
from ctypes import wintypes
from dataclasses import dataclass
from typing import List, Optional, Tuple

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
            "mouse", "g pro", "pro x", "superlight", "viper", "deathadder", "basilisk",
            "mx master", "mx anywhere", "aerox", "model o", "orochi", "g305", "g502",
        )
    ):
        return "mouse", "Mouse"
    if any(
        k in text
        for k in (
            "keyboard", "keychron", "aula", "k380", "mx keys", "g915", "blackwidow",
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


class _SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("InterfaceClassGuid", _GUID),
        ("Flags", wintypes.DWORD),
        ("Reserved", ctypes.c_void_p),
    ]


class _HIDP_CAPS(ctypes.Structure):
    _fields_ = [
        ("Usage", wintypes.WORD),
        ("UsagePage", wintypes.WORD),
        ("InputReportByteLength", wintypes.WORD),
        ("OutputReportByteLength", wintypes.WORD),
        ("FeatureReportByteLength", wintypes.WORD),
        ("Reserved", wintypes.WORD * 17),
        ("NumberLinkCollectionNodes", wintypes.WORD),
        ("NumberInputButtonCaps", wintypes.WORD),
        ("NumberInputValueCaps", wintypes.WORD),
        ("NumberInputDataIndices", wintypes.WORD),
        ("NumberOutputButtonCaps", wintypes.WORD),
        ("NumberOutputValueCaps", wintypes.WORD),
        ("NumberOutputDataIndices", wintypes.WORD),
        ("NumberFeatureButtonCaps", wintypes.WORD),
        ("NumberFeatureValueCaps", wintypes.WORD),
        ("NumberFeatureDataIndices", wintypes.WORD),
    ]


class _OVERLAPPED(ctypes.Structure):
    _fields_ = [
        ("Internal", ctypes.c_void_p),
        ("InternalHigh", ctypes.c_void_p),
        ("Offset", wintypes.DWORD),
        ("OffsetHigh", wintypes.DWORD),
        ("hEvent", wintypes.HANDLE),
    ]


def _query_logitech_hidpp() -> List[PeripheralBattery]:
    """Query Logitech LIGHTSPEED / Unifying / Bolt 2.4GHz wireless peripherals via HID++ 2.0."""
    out: List[PeripheralBattery] = []
    try:
        k32 = ctypes.windll.kernel32
        hid = ctypes.windll.hid
        sa = ctypes.windll.setupapi

        k32.CreateFileW.restype = wintypes.HANDLE
        k32.CreateFileW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
        ]
        k32.CreateEventW.restype = wintypes.HANDLE
        k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k32.GetOverlappedResult.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(_OVERLAPPED), ctypes.POINTER(wintypes.DWORD), wintypes.BOOL
        ]
        k32.CancelIoEx.argtypes = [wintypes.HANDLE, ctypes.POINTER(_OVERLAPPED)]
        k32.WriteFile.argtypes = [
            wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(_OVERLAPPED),
        ]
        k32.ReadFile.argtypes = [
            wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(_OVERLAPPED),
        ]
        hid.HidD_GetPreparsedData.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
        hid.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.POINTER(_HIDP_CAPS)]
        hid.HidD_FreePreparsedData.argtypes = [ctypes.c_void_p]

        hid_guid = _GUID()
        hid.HidD_GetHidGuid(ctypes.byref(hid_guid))
        sa.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(_GUID), wintypes.LPCWSTR, wintypes.HWND, wintypes.DWORD]
        sa.SetupDiGetClassDevsW.restype = wintypes.HANDLE
        sa.SetupDiEnumDeviceInterfaces.argtypes = [
            wintypes.HANDLE, ctypes.c_void_p, ctypes.POINTER(_GUID),
            wintypes.DWORD, ctypes.POINTER(_SP_DEVICE_INTERFACE_DATA),
        ]
        sa.SetupDiGetDeviceInterfaceDetailW.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(_SP_DEVICE_INTERFACE_DATA),
            ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
        ]
        sa.SetupDiDestroyDeviceInfoList.argtypes = [wintypes.HANDLE]

        h_devs = sa.SetupDiGetClassDevsW(ctypes.byref(hid_guid), None, None, 0x12)
        if not h_devs or h_devs == _INVALID_HANDLE_VALUE:
            return out

        hidpp_paths: List[str] = []
        try:
            ifd = _SP_DEVICE_INTERFACE_DATA()
            ifd.cbSize = ctypes.sizeof(ifd)
            idx = 0
            ptr_hdr = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
            while sa.SetupDiEnumDeviceInterfaces(h_devs, None, ctypes.byref(hid_guid), idx, ctypes.byref(ifd)):
                idx += 1
                req = wintypes.DWORD()
                sa.SetupDiGetDeviceInterfaceDetailW(h_devs, ctypes.byref(ifd), None, 0, ctypes.byref(req), None)
                if req.value < 8:
                    continue
                buf = ctypes.create_string_buffer(req.value)
                ctypes.cast(buf, ctypes.POINTER(wintypes.DWORD))[0] = ptr_hdr
                if sa.SetupDiGetDeviceInterfaceDetailW(h_devs, ctypes.byref(ifd), buf, req.value, None, None):
                    dp = ctypes.wstring_at(ctypes.addressof(buf) + 4)
                    if "vid_046d" in dp.lower():
                        hidpp_paths.append(dp)
        finally:
            sa.SetupDiDestroyDeviceInfoList(h_devs)

        seen_names: set[str] = set()
        for dp in hidpp_paths:
            fh = k32.CreateFileW(dp, 0xC0000000, 3, None, 3, 0x40000000, None)
            if fh == _INVALID_HANDLE_VALUE:
                continue
            ev = k32.CreateEventW(None, True, False, None)
            try:
                pp = ctypes.c_void_p()
                if not hid.HidD_GetPreparsedData(fh, ctypes.byref(pp)):
                    continue
                caps = _HIDP_CAPS()
                hid.HidP_GetCaps(pp, ctypes.byref(caps))
                hid.HidD_FreePreparsedData(pp)
                if caps.UsagePage != 0xFF00 or caps.OutputReportByteLength < 20 or caps.InputReportByteLength < 20:
                    continue

                def _xfer(pkt: List[int]) -> Optional[List[int]]:
                    ov_w = _OVERLAPPED(hEvent=ev)
                    b = (ctypes.c_ubyte * 20)(*pkt)
                    wr = wintypes.DWORD()
                    k32.ResetEvent(ev)
                    k32.WriteFile(fh, b, 20, ctypes.byref(wr), ctypes.byref(ov_w))
                    k32.WaitForSingleObject(ev, 200)
                    for _ in range(4):
                        ov_r = _OVERLAPPED(hEvent=ev)
                        rb = (ctypes.c_ubyte * 20)()
                        rd = wintypes.DWORD()
                        k32.ResetEvent(ev)
                        ok = k32.ReadFile(fh, rb, 20, ctypes.byref(rd), ctypes.byref(ov_r))
                        if not ok:
                            if k32.WaitForSingleObject(ev, 200) != 0:
                                k32.CancelIoEx(fh, ctypes.byref(ov_r))
                                return None
                            k32.GetOverlappedResult(fh, ctypes.byref(ov_r), ctypes.byref(rd), False)
                        if rd.value >= 7 and rb[0] in (0x10, 0x11) and rb[1] == pkt[1]:
                            return list(rb)
                    return None

                for dev_idx in (0x01, 0x02, 0x03, 0x04):
                    # Feature 0x1004 = UnifiedBattery, fallback 0x1000 = BatteryLevelStatus
                    r = _xfer([0x11, dev_idx, 0x00, 0x0F, 0x10, 0x04] + [0] * 14)
                    pct: Optional[int] = None
                    charging = False
                    if r and r[2] == 0x00 and r[4] != 0:
                        st = _xfer([0x11, dev_idx, r[4], 0x1F] + [0] * 16)
                        if st and st[2] == r[4] and 0 <= st[4] <= 100:
                            pct = int(st[4])
                            charging = st[6] in (1, 2, 3)
                    else:
                        r2 = _xfer([0x11, dev_idx, 0x00, 0x0F, 0x10, 0x00] + [0] * 14)
                        if r2 and r2[2] == 0x00 and r2[4] != 0:
                            st2 = _xfer([0x11, dev_idx, r2[4], 0x0F] + [0] * 16)
                            if st2 and st2[2] == r2[4] and 0 <= st2[4] <= 100:
                                pct = int(st2[4])
                                charging = st2[6] in (1, 2, 3)

                    if pct is None:
                        continue

                    # Query device name via feature 0x0005 (DeviceNameType)
                    dev_name = "Logitech Wireless"
                    rn = _xfer([0x11, dev_idx, 0x00, 0x0F, 0x00, 0x05] + [0] * 14)
                    if rn and rn[2] == 0x00 and rn[4] != 0:
                        f_name = rn[4]
                        rc = _xfer([0x11, dev_idx, f_name, 0x0F] + [0] * 16)
                        if rc and rc[2] == f_name:
                            nlen = min(48, int(rc[4]))
                            chunks = bytearray()
                            off = 0
                            while off < nlen:
                                rp = _xfer([0x11, dev_idx, f_name, 0x1F, off] + [0] * 15)
                                if not rp or rp[2] != f_name:
                                    break
                                chunks.extend(rp[4:20])
                                off += 16
                            raw_nm = chunks[:nlen].decode("utf-8", "ignore").strip("\x00 ").strip()
                            if raw_nm:
                                dev_name = raw_nm

                    if dev_name.lower() in seen_names:
                        continue
                    seen_names.add(dev_name.lower())
                    kind, cat = _classify_device(dev_name, "", dp)
                    if kind == "bluetooth":
                        kind, cat = "mouse", "Mouse"
                    out.append(
                        PeripheralBattery(
                            id=f"hidpp:{dp}:{dev_idx}",
                            name=dev_name,
                            kind=kind,
                            category_label=cat,
                            battery_pct=pct,
                            charging=charging,
                        )
                    )
            finally:
                if ev:
                    k32.CloseHandle(ev)
                k32.CloseHandle(fh)
    except Exception:
        pass
    return out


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

    # 2. Logitech 2.4GHz LIGHTSPEED / Unifying / Bolt HID++ 2.0 devices
    for item in _query_logitech_hidpp():
        norm = item.name.lower()
        if norm not in seen_names:
            seen_names[norm] = len(results)
            results.append(item)

    # 3. XInput Wireless Controllers (Xbox / XInput gamepads)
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

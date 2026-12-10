"""Crisp vector-drawn QIcons via QPainter for Pixo navigation and quick tiles."""

from __future__ import annotations

import ctypes
import math
from ctypes import wintypes
from functools import lru_cache
from pathlib import Path
from typing import Optional

from PyQt6.QtCore import QFileInfo, QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import QFileIconProvider


def draw_icon(kind: str, color: str = "#CBD5E1", size: int = 20) -> QIcon:
    scale = 2
    s = size * scale
    pix = QPixmap(s, s)
    pix.fill(Qt.GlobalColor.transparent)

    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color), 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    m = 7.0
    w = float(s)

    if kind == "media":
        p.drawEllipse(QRectF(m, m, w - 2 * m, w - 2 * m))
        p.drawLine(QPointF(w * 0.43, w * 0.34), QPointF(w * 0.43, w * 0.66))
        p.drawLine(QPointF(w * 0.43, w * 0.34), QPointF(w * 0.66, w * 0.50))
        p.drawLine(QPointF(w * 0.43, w * 0.66), QPointF(w * 0.66, w * 0.50))
    elif kind == "bell":
        path = QPainterPath()
        path.moveTo(w * 0.25, w * 0.68)
        path.lineTo(w * 0.75, w * 0.68)
        path.cubicTo(w * 0.70, w * 0.55, w * 0.70, w * 0.30, w * 0.50, w * 0.24)
        path.cubicTo(w * 0.30, w * 0.30, w * 0.30, w * 0.55, w * 0.25, w * 0.68)
        p.drawPath(path)
        p.drawArc(QRectF(w * 0.41, w * 0.66, w * 0.18, w * 0.15), 180 * 16, 180 * 16)
    elif kind == "shelf":
        path = QPainterPath()
        path.moveTo(m, w * 0.28)
        path.lineTo(w * 0.42, w * 0.28)
        path.lineTo(w * 0.48, w * 0.36)
        path.lineTo(w - m, w * 0.36)
        path.lineTo(w - m, w * 0.76)
        path.lineTo(m, w * 0.76)
        path.closeSubpath()
        p.drawPath(path)
    elif kind == "clipboard":
        p.drawRoundedRect(QRectF(w * 0.24, w * 0.24, w * 0.52, w * 0.58), 4, 4)
        p.drawRoundedRect(QRectF(w * 0.37, w * 0.17, w * 0.26, w * 0.12), 3, 3)
        p.drawLine(QPointF(w * 0.35, w * 0.48), QPointF(w * 0.65, w * 0.48))
        p.drawLine(QPointF(w * 0.35, w * 0.62), QPointF(w * 0.56, w * 0.62))
    elif kind == "widgets":
        g = 4.0
        box = (w - 2 * m - g) / 2.0
        p.drawRoundedRect(QRectF(m, m, box, box), 3.5, 3.5)
        p.drawRoundedRect(QRectF(m + box + g, m, box, box), 3.5, 3.5)
        p.drawRoundedRect(QRectF(m, m + box + g, box, box), 3.5, 3.5)
        p.drawRoundedRect(QRectF(m + box + g, m + box + g, box, box), 3.5, 3.5)
    elif kind == "controls":
        for yy, cx in ((0.30, 0.36), (0.50, 0.64), (0.70, 0.44)):
            y = w * yy
            p.drawLine(QPointF(m, y), QPointF(w - m, y))
            p.setBrush(QColor(color))
            p.drawEllipse(QPointF(w * cx, y), 3.5, 3.5)
            p.setBrush(Qt.BrushStyle.NoBrush)
    elif kind == "capture":
        # Crop/snip frame
        p.drawLine(QPointF(w * 0.30, m), QPointF(w * 0.30, w * 0.70))
        p.drawLine(QPointF(w * 0.30, w * 0.70), QPointF(w - m, w * 0.70))
        p.drawLine(QPointF(m, w * 0.30), QPointF(w * 0.70, w * 0.30))
        p.drawLine(QPointF(w * 0.70, w * 0.30), QPointF(w * 0.70, w - m))
    elif kind == "test":
        # Headphones icon
        p.drawArc(QRectF(w * 0.22, w * 0.22, w * 0.56, w * 0.54), 0, 180 * 16)
        p.drawRoundedRect(QRectF(w * 0.18, w * 0.50, w * 0.14, w * 0.26), 4, 4)
        p.drawRoundedRect(QRectF(w * 0.68, w * 0.50, w * 0.14, w * 0.26), 4, 4)
    elif kind == "volume":
        sp = QPainterPath()
        sp.moveTo(w * 0.22, w * 0.40)
        sp.lineTo(w * 0.36, w * 0.40)
        sp.lineTo(w * 0.54, w * 0.24)
        sp.lineTo(w * 0.54, w * 0.76)
        sp.lineTo(w * 0.36, w * 0.60)
        sp.lineTo(w * 0.22, w * 0.60)
        sp.closeSubpath()
        p.drawPath(sp)
        p.drawArc(QRectF(w * 0.54, w * 0.35, w * 0.16, w * 0.30), -50 * 16, 100 * 16)
        p.drawArc(QRectF(w * 0.54, w * 0.25, w * 0.28, w * 0.50), -50 * 16, 100 * 16)
    elif kind == "prev":
        p.setBrush(QColor(color))
        p.setPen(Qt.PenStyle.NoPen)
        t1 = QPainterPath()
        t1.moveTo(w * 0.26, w * 0.50)
        t1.lineTo(w * 0.52, w * 0.28)
        t1.lineTo(w * 0.52, w * 0.72)
        t1.closeSubpath()
        t2 = QPainterPath()
        t2.moveTo(w * 0.48, w * 0.50)
        t2.lineTo(w * 0.74, w * 0.28)
        t2.lineTo(w * 0.74, w * 0.72)
        t2.closeSubpath()
        p.drawPath(t1)
        p.drawPath(t2)
    elif kind == "next":
        p.setBrush(QColor(color))
        p.setPen(Qt.PenStyle.NoPen)
        t1 = QPainterPath()
        t1.moveTo(w * 0.74, w * 0.50)
        t1.lineTo(w * 0.48, w * 0.28)
        t1.lineTo(w * 0.48, w * 0.72)
        t1.closeSubpath()
        t2 = QPainterPath()
        t2.moveTo(w * 0.52, w * 0.50)
        t2.lineTo(w * 0.26, w * 0.28)
        t2.lineTo(w * 0.26, w * 0.72)
        t2.closeSubpath()
        p.drawPath(t1)
        p.drawPath(t2)
    elif kind == "play":
        p.setBrush(QColor(color))
        p.setPen(Qt.PenStyle.NoPen)
        tr = QPainterPath()
        tr.moveTo(w * 0.34, w * 0.24)
        tr.lineTo(w * 0.76, w * 0.50)
        tr.lineTo(w * 0.34, w * 0.76)
        tr.closeSubpath()
        p.drawPath(tr)
    elif kind == "pause":
        p.setBrush(QColor(color))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(w * 0.30, w * 0.24, w * 0.14, w * 0.52), 2.5, 2.5)
        p.drawRoundedRect(QRectF(w * 0.56, w * 0.24, w * 0.14, w * 0.52), 2.5, 2.5)
    elif kind == "ai":
        # Four-point AI sparkle + small secondary star
        cx, cy = w * 0.46, w * 0.52
        r_out, r_in = w * 0.27, w * 0.08
        sp = QPainterPath()
        sp.moveTo(cx, cy - r_out)
        sp.quadTo(cx + r_in * 0.4, cy - r_in * 0.4, cx + r_out, cy)
        sp.quadTo(cx + r_in * 0.4, cy + r_in * 0.4, cx, cy + r_out)
        sp.quadTo(cx - r_in * 0.4, cy + r_in * 0.4, cx - r_out, cy)
        sp.quadTo(cx - r_in * 0.4, cy - r_in * 0.4, cx, cy - r_out)
        p.drawPath(sp)
        # Small top-right star
        sx, sy, sr = w * 0.74, w * 0.27, w * 0.10
        p.drawLine(QPointF(sx, sy - sr), QPointF(sx, sy + sr))
        p.drawLine(QPointF(sx - sr, sy), QPointF(sx + sr, sy))
    elif kind == "battery":
        p.drawRoundedRect(QRectF(w * 0.16, w * 0.30, w * 0.58, w * 0.40), 4.0, 4.0)
        p.setBrush(QColor(color))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(w * 0.77, w * 0.41, w * 0.08, w * 0.18), 1.5, 1.5)
        p.drawRoundedRect(QRectF(w * 0.23, w * 0.37, w * 0.36, w * 0.26), 2.0, 2.0)
    elif kind == "headphones":
        p.drawArc(QRectF(w * 0.22, w * 0.20, w * 0.56, w * 0.54), 0 * 16, 180 * 16)
        p.drawRoundedRect(QRectF(w * 0.18, w * 0.48, w * 0.14, w * 0.28), 3.0, 3.0)
        p.drawRoundedRect(QRectF(w * 0.68, w * 0.48, w * 0.14, w * 0.28), 3.0, 3.0)
    elif kind == "earbuds":
        p.drawEllipse(QRectF(w * 0.20, w * 0.26, w * 0.22, w * 0.22))
        p.drawLine(QPointF(w * 0.33, w * 0.48), QPointF(w * 0.33, w * 0.74))
        p.drawEllipse(QRectF(w * 0.58, w * 0.26, w * 0.22, w * 0.22))
        p.drawLine(QPointF(w * 0.67, w * 0.48), QPointF(w * 0.67, w * 0.74))
    elif kind == "mouse":
        p.drawRoundedRect(QRectF(w * 0.30, w * 0.18, w * 0.40, w * 0.64), 8.0, 8.0)
        p.drawLine(QPointF(w * 0.50, w * 0.28), QPointF(w * 0.50, w * 0.42))
    elif kind == "keyboard":
        p.drawRoundedRect(QRectF(w * 0.14, w * 0.28, w * 0.72, w * 0.44), 4.0, 4.0)
        p.drawLine(QPointF(w * 0.26, w * 0.42), QPointF(w * 0.74, w * 0.42))
        p.drawLine(QPointF(w * 0.30, w * 0.58), QPointF(w * 0.70, w * 0.58))
    elif kind == "controller":
        p.drawRoundedRect(QRectF(w * 0.16, w * 0.30, w * 0.68, w * 0.40), 8.0, 8.0)
        p.drawLine(QPointF(w * 0.28, w * 0.50), QPointF(w * 0.40, w * 0.50))
        p.drawLine(QPointF(w * 0.34, w * 0.44), QPointF(w * 0.34, w * 0.56))
        p.drawPoint(QPointF(w * 0.66, w * 0.46))
        p.drawPoint(QPointF(w * 0.72, w * 0.54))
    elif kind in ("bluetooth", "pc"):
        p.drawLine(QPointF(w * 0.48, w * 0.18), QPointF(w * 0.48, w * 0.82))
        p.drawLine(QPointF(w * 0.48, w * 0.18), QPointF(w * 0.68, w * 0.34))
        p.drawLine(QPointF(w * 0.68, w * 0.34), QPointF(w * 0.32, w * 0.64))
        p.drawLine(QPointF(w * 0.48, w * 0.82), QPointF(w * 0.68, w * 0.66))
        p.drawLine(QPointF(w * 0.68, w * 0.66), QPointF(w * 0.32, w * 0.36))
    elif kind == "settings":
        p.drawEllipse(QPointF(w * 0.5, w * 0.5), w * 0.16, w * 0.16)
        import math
        for deg in range(0, 360, 45):
            rad = math.radians(deg)
            x1 = w * 0.5 + math.cos(rad) * (w * 0.24)
            y1 = w * 0.5 + math.sin(rad) * (w * 0.24)
            x2 = w * 0.5 + math.cos(rad) * (w * 0.33)
            y2 = w * 0.5 + math.sin(rad) * (w * 0.33)
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

    p.end()
    return QIcon(pix)


def _exe_icon_pixmap(app_raw: str, target_px: int) -> Optional[QPixmap]:
    """Best-effort extract real Windows executable icon when source matches a running process."""
    if not app_raw:
        return None
    stem = app_raw.split("!")[0].strip().lower()
    if stem.endswith(".exe"):
        stem = stem[:-4]
    if not stem:
        return None
    try:
        k32 = ctypes.windll.kernel32
        snap = k32.CreateToolhelp32Snapshot(0x00000002, 0)
        if not snap or snap == ctypes.c_void_p(-1).value:
            return None

        class _PE32(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_void_p),
                ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", wintypes.LONG),
                ("dwFlags", wintypes.DWORD),
                ("szExeFile", wintypes.WCHAR * 260),
            ]

        pe = _PE32()
        pe.dwSize = ctypes.sizeof(_PE32)
        exe_path = ""
        try:
            ok = k32.Process32FirstW(snap, ctypes.byref(pe))
            while ok:
                pname = (pe.szExeFile or "").lower()
                if pname == f"{stem}.exe" or pname == stem or stem in pname:
                    hp = k32.OpenProcess(0x1000, False, pe.th32ProcessID)  # PROCESS_QUERY_LIMITED_INFORMATION
                    if hp:
                        try:
                            buf = ctypes.create_unicode_buffer(520)
                            sz = wintypes.DWORD(520)
                            if k32.QueryFullProcessImageNameW(hp, 0, buf, ctypes.byref(sz)):
                                exe_path = buf.value
                                break
                        finally:
                            k32.CloseHandle(hp)
                ok = k32.Process32NextW(snap, ctypes.byref(pe))
        finally:
            k32.CloseHandle(snap)

        if exe_path and Path(exe_path).exists():
            icon = QFileIconProvider().icon(QFileInfo(exe_path))
            if not icon.isNull():
                pix = icon.pixmap(target_px, target_px)
                if not pix.isNull():
                    return pix
    except Exception:
        pass
    return None


@lru_cache(maxsize=32)
def draw_app_badge(
    app_name: str,
    app_raw: str = "",
    size: int = 22,
    border_color: str = "#0B0C10",
) -> QPixmap:
    """Render a crisp HiDPI circular app logo badge for media source overlay."""
    scale = 4
    s = size * scale
    pix = QPixmap(s, s)
    pix.fill(Qt.GlobalColor.transparent)

    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    pad = 1.6 * scale
    rect = QRectF(pad, pad, s - 2 * pad, s - 2 * pad)
    cx = s / 2.0
    cy = s / 2.0
    r = (s - 2 * pad) / 2.0

    key = f"{app_name} {app_raw}".lower()

    def _clip_circle() -> None:
        clip = QPainterPath()
        clip.addEllipse(rect)
        p.setClipPath(clip)

    def _paint_bg(color: str) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        p.drawEllipse(rect)

    if "spotify" in key:
        _paint_bg("#1DB954")
        p.save()
        p.translate(cx, cy)
        p.rotate(-10.0)
        pen = QPen(QColor("#0A0D0B"), s * 0.088, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for y_off, span, bend in (
            (-r * 0.22, r * 0.56, r * 0.28),
            (r * 0.06, r * 0.45, r * 0.22),
            (r * 0.32, r * 0.34, r * 0.16),
        ):
            arc = QPainterPath()
            arc.moveTo(-span, y_off)
            arc.quadTo(0.0, y_off - bend, span, y_off)
            p.drawPath(arc)
        p.restore()
    elif "apple" in key or "itunes" in key:
        grad = QLinearGradient(0, 0, 0, s)
        grad.setColorAt(0.0, QColor("#FA576C"))
        grad.setColorAt(1.0, QColor("#E61938"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad)
        p.drawEllipse(rect)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QPointF(cx - r * 0.28, cy + r * 0.32), r * 0.18, r * 0.13)
        p.drawEllipse(QPointF(cx + r * 0.24, cy + r * 0.22), r * 0.18, r * 0.13)
        p.setPen(QPen(QColor("#FFFFFF"), s * 0.075, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(cx - r * 0.14, cy + r * 0.28), QPointF(cx - r * 0.14, cy - r * 0.30))
        p.drawLine(QPointF(cx + r * 0.38, cy + r * 0.18), QPointF(cx + r * 0.38, cy - r * 0.40))
        p.setPen(QPen(QColor("#FFFFFF"), s * 0.11, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(cx - r * 0.14, cy - r * 0.30), QPointF(cx + r * 0.38, cy - r * 0.40))
    elif "youtube" in key or "ytmusic" in key:
        _paint_bg("#FF0033")
        tri = QPainterPath()
        tri.moveTo(cx - r * 0.24, cy - r * 0.36)
        tri.lineTo(cx + r * 0.42, cy)
        tri.lineTo(cx - r * 0.24, cy + r * 0.36)
        tri.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        p.drawPath(tri)
    elif "chrome" in key:
        p.save()
        _clip_circle()
        p.setPen(Qt.PenStyle.NoPen)
        for start_deg, col in ((30, "#EA4335"), (150, "#34A853"), (270, "#FBBC05")):
            wedge = QPainterPath()
            wedge.moveTo(cx, cy)
            wedge.arcTo(rect, start_deg, 120)
            wedge.closeSubpath()
            p.setBrush(QColor(col))
            p.drawPath(wedge)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QPointF(cx, cy), r * 0.46, r * 0.46)
        p.setBrush(QColor("#1A73E8"))
        p.drawEllipse(QPointF(cx, cy), r * 0.34, r * 0.34)
        p.restore()
    elif "brave" in key:
        grad = QLinearGradient(0, 0, s, s)
        grad.setColorAt(0.0, QColor("#FF5500"))
        grad.setColorAt(1.0, QColor("#E0204E"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad)
        p.drawEllipse(rect)
        shield = QPainterPath()
        shield.moveTo(cx - r * 0.44, cy - r * 0.34)
        shield.lineTo(cx, cy - r * 0.50)
        shield.lineTo(cx + r * 0.44, cy - r * 0.34)
        shield.lineTo(cx + r * 0.34, cy + r * 0.18)
        shield.lineTo(cx, cy + r * 0.50)
        shield.lineTo(cx - r * 0.34, cy + r * 0.18)
        shield.closeSubpath()
        p.setBrush(QColor("#FFFFFF"))
        p.drawPath(shield)
        inner = QPainterPath()
        inner.moveTo(cx - r * 0.18, cy - r * 0.14)
        inner.lineTo(cx + r * 0.18, cy - r * 0.14)
        inner.lineTo(cx, cy + r * 0.20)
        inner.closeSubpath()
        p.setBrush(QColor("#FB542B"))
        p.drawPath(inner)
    elif "edge" in key or "msedge" in key:
        grad = QLinearGradient(0, 0, s, s)
        grad.setColorAt(0.0, QColor("#0C59A4"))
        grad.setColorAt(0.55, QColor("#1E9CE6"))
        grad.setColorAt(1.0, QColor("#38D69B"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad)
        p.drawEllipse(rect)
        swirl = QPainterPath()
        swirl.moveTo(cx + r * 0.46, cy - r * 0.08)
        swirl.cubicTo(cx + r * 0.36, cy - r * 0.62, cx - r * 0.46, cy - r * 0.54, cx - r * 0.52, cy + r * 0.06)
        swirl.cubicTo(cx - r * 0.54, cy + r * 0.52, cx + r * 0.18, cy + r * 0.60, cx + r * 0.44, cy + r * 0.24)
        p.setPen(QPen(QColor("#FFFFFF"), s * 0.10, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(swirl)
    elif "firefox" in key:
        grad = QLinearGradient(0, 0, s, s)
        grad.setColorAt(0.0, QColor("#FF9436"))
        grad.setColorAt(0.55, QColor("#FF4A4A"))
        grad.setColorAt(1.0, QColor("#9059FF"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad)
        p.drawEllipse(rect)
        p.setBrush(QColor("#3B1F8E"))
        p.drawEllipse(QPointF(cx + r * 0.05, cy + r * 0.06), r * 0.44, r * 0.44)
        flame = QPainterPath()
        flame.moveTo(cx - r * 0.46, cy + r * 0.04)
        flame.cubicTo(cx - r * 0.48, cy - r * 0.52, cx + r * 0.08, cy - r * 0.62, cx + r * 0.36, cy - r * 0.28)
        flame.cubicTo(cx + r * 0.06, cy - r * 0.34, cx - r * 0.22, cy - r * 0.14, cx - r * 0.22, cy + r * 0.14)
        flame.closeSubpath()
        p.setBrush(QColor("#FFC845"))
        p.drawPath(flame)
    elif "vlc" in key:
        _paint_bg("#FF7A00")
        cone = QPainterPath()
        cone.moveTo(cx - r * 0.12, cy - r * 0.48)
        cone.lineTo(cx + r * 0.12, cy - r * 0.48)
        cone.lineTo(cx + r * 0.44, cy + r * 0.42)
        cone.lineTo(cx - r * 0.44, cy + r * 0.42)
        cone.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        p.drawPath(cone)
        p.setBrush(QColor("#FF7A00"))
        p.drawRect(QRectF(cx - r * 0.24, cy - r * 0.16, r * 0.48, r * 0.18))
        p.drawRect(QRectF(cx - r * 0.36, cy + r * 0.18, r * 0.72, r * 0.16))
    elif "discord" in key:
        _paint_bg("#5865F2")
        visor = QPainterPath()
        visor.addRoundedRect(QRectF(cx - r * 0.48, cy - r * 0.30, r * 0.96, r * 0.60), r * 0.26, r * 0.26)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        p.drawPath(visor)
        p.setBrush(QColor("#5865F2"))
        p.drawEllipse(QPointF(cx - r * 0.20, cy), r * 0.12, r * 0.14)
        p.drawEllipse(QPointF(cx + r * 0.20, cy), r * 0.12, r * 0.14)
    elif "tidal" in key:
        _paint_bg("#0D1017")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        d = r * 0.18
        for dx, dy in ((-d * 1.45, -d * 0.55), (0.0, -d * 0.55), (d * 1.45, -d * 0.55), (0.0, d * 0.90)):
            diamond = QPainterPath()
            diamond.moveTo(cx + dx, cy + dy - d * 0.75)
            diamond.lineTo(cx + dx + d * 0.75, cy + dy)
            diamond.lineTo(cx + dx, cy + dy + d * 0.75)
            diamond.lineTo(cx + dx - d * 0.75, cy + dy)
            diamond.closeSubpath()
            p.drawPath(diamond)
    elif "soundcloud" in key:
        _paint_bg("#FF5500")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(cx - r * 0.48, cy - r * 0.02, r * 0.96, r * 0.34), r * 0.17, r * 0.17)
        p.drawEllipse(QPointF(cx + r * 0.08, cy - r * 0.10), r * 0.28, r * 0.28)
        p.drawEllipse(QPointF(cx - r * 0.20, cy - r * 0.02), r * 0.20, r * 0.20)
    else:
        exe_pix = _exe_icon_pixmap(app_raw, s)
        if exe_pix is not None:
            _paint_bg("#11151F")
            p.save()
            _clip_circle()
            inset = int(pad + s * 0.08)
            inner_rect = QRectF(inset, inset, s - 2 * inset, s - 2 * inset).toRect()
            p.drawPixmap(inner_rect, exe_pix)
            p.restore()
        else:
            _paint_bg("#1E293B")
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#FFFFFF"))
            p.drawEllipse(QPointF(cx - r * 0.14, cy + r * 0.24), r * 0.20, r * 0.15)
            p.setPen(QPen(QColor("#FFFFFF"), s * 0.085, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(cx + r * 0.02, cy + r * 0.20), QPointF(cx + r * 0.02, cy - r * 0.36))
            p.drawLine(QPointF(cx + r * 0.02, cy - r * 0.36), QPointF(cx + r * 0.34, cy - r * 0.20))

    # Crisp circular outer ring separating badge from album artwork
    p.setClipping(False)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(border_color), 1.6 * scale))
    p.drawEllipse(rect)
    p.end()

    pix.setDevicePixelRatio(float(scale))
    return pix

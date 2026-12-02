"""Crisp vector-drawn QIcons via QPainter for Pixo navigation and quick tiles."""

from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap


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

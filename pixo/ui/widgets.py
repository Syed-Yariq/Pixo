"""Custom reusable UI widgets for Pixo."""

from __future__ import annotations

import datetime
from typing import List

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget


class SpectrumWidget(QWidget):
    """Animated audio frequency spectrum bars."""

    def __init__(self, num_bars: int = 8, compact: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.num_bars = num_bars
        self.compact = compact
        self._levels: List[float] = [0.15] * num_bars
        self._accent = QColor("#818CF8")
        self._playing = False
        if compact:
            self.setFixedSize(num_bars * 4 + 2, 16)
        else:
            self.setFixedHeight(26)

    def set_accent(self, hex_color: str) -> None:
        self._accent = QColor(hex_color)
        self.update()

    def set_playing(self, playing: bool) -> None:
        self._playing = playing
        if not playing:
            self._levels = [0.12] * self.num_bars
        self.update()

    def set_levels(self, levels: List[float]) -> None:
        if not levels:
            return
        if len(levels) >= self.num_bars:
            self._levels = levels[: self.num_bars]
        else:
            self._levels = levels + [0.1] * (self.num_bars - len(levels))
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)

        w = self.width()
        h = self.height()
        gap = 2 if self.compact else 3
        bar_w = max(2, (w - gap * (self.num_bars - 1)) // self.num_bars)
        total_w = self.num_bars * bar_w + (self.num_bars - 1) * gap
        ox = max(0, (w - total_w) // 2)

        for i, lvl in enumerate(self._levels):
            v = max(0.14 if self._playing else 0.1, min(1.0, float(lvl)))
            bh = max(3, int(v * (h - 2)))
            x = ox + i * (bar_w + gap)
            y = (h - bh) // 2 if self.compact else (h - bh)
            c = QColor(self._accent)
            c.setAlpha(235 if self._playing else 110)
            p.setBrush(c)
            p.drawRoundedRect(x, y, bar_w, bh, bar_w / 2, bar_w / 2)
        p.end()


class SeekBar(QWidget):
    """Clickable rounded media progress bar."""

    seek_requested = pyqtSignal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._pos = 0
        self._dur = 0
        self._accent = QColor("#818CF8")
        self._track = QColor(255, 255, 255, 36)
        self.setFixedHeight(12)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_colors(self, accent: str, is_light: bool = False) -> None:
        self._accent = QColor(accent)
        self._track = QColor(15, 23, 42, 35) if is_light else QColor(255, 255, 255, 36)
        self.update()

    def set_progress(self, pos: int, dur: int) -> None:
        self._pos = max(0, pos)
        self._dur = max(0, dur)
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self._dur > 0 and self.width() > 0:
            ratio = max(0.0, min(1.0, event.position().x() / self.width()))
            self.seek_requested.emit(int(ratio * self._dur))

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)

        h = 5
        y = (self.height() - h) // 2
        w = self.width()

        p.setBrush(self._track)
        p.drawRoundedRect(0, y, w, h, 2.5, 2.5)

        if self._dur > 0:
            frac = max(0.0, min(1.0, self._pos / self._dur))
            fw = max(6 if frac > 0 else 0, int(w * frac))
            p.setBrush(self._accent)
            p.drawRoundedRect(0, y, fw, h, 2.5, 2.5)
        p.end()


class VerticalCapsuleSlider(QWidget):
    """Tall vertical rounded slider capsule inspired by Control Center / NotchPixel."""

    value_changed = pyqtSignal(int)

    def __init__(self, icon_glyph: str = "☀", initial: int = 75, parent=None) -> None:
        super().__init__(parent)
        self._icon = icon_glyph
        self._val = max(0, min(100, initial))
        self._enabled = True
        self._dragging = False
        self._light_mode = False
        self.setFixedSize(62, 134)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_value(self, val: int) -> None:
        self._val = max(0, min(100, int(val)))
        self.update()

    def set_light_mode(self, light: bool) -> None:
        self._light_mode = light
        self.update()

    def set_available(self, avail: bool) -> None:
        self._enabled = avail
        self.update()

    def _update_from_y(self, y: float) -> None:
        if not self._enabled or self.height() <= 0:
            return
        ratio = 1.0 - max(0.0, min(1.0, y / self.height()))
        nv = int(round(ratio * 100))
        if nv != self._val:
            self._val = nv
            self.value_changed.emit(nv)
            self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._update_from_y(event.position().y())

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging:
            self._update_from_y(event.position().y())

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._dragging = False

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w, h = self.width(), self.height()
        r = 16.0
        clip = QPainterPath()
        clip.addRoundedRect(0.0, 0.0, float(w), float(h), r, r)
        p.setClipPath(clip)

        track_bg = QColor(15, 23, 42, 22) if self._light_mode else QColor(255, 255, 255, 16)
        p.fillRect(0, 0, w, h, track_bg)

        fill_h = int((self._val / 100.0) * h)
        if self._enabled and fill_h > 0:
            fill_col = QColor("#1E293B") if self._light_mode else QColor("#F1F0EA")
            p.fillRect(0, h - fill_h, w, fill_h, fill_col)

        # Top percentage label
        p.setPen(QColor("#64748B") if self._light_mode else QColor(255, 255, 255, 130))
        p.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        txt = f"{self._val}%" if self._enabled else "N/A"
        p.drawText(QRectF(0, 8, w, 18), Qt.AlignmentFlag.AlignCenter, txt)

        # Bottom glyph
        glyph_col = QColor("#FFFFFF") if (self._light_mode and fill_h > 28) else (
            QColor("#111318") if (not self._light_mode and fill_h > 28) else QColor("#94A3B8")
        )
        p.setPen(glyph_col)
        p.setFont(QFont("Segoe UI Symbol", 14))
        p.drawText(QRectF(0, h - 32, w, 24), Qt.AlignmentFlag.AlignCenter, self._icon)
        p.end()


class CircularTimerRing(QWidget):
    """Circular countdown progress ring."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._progress = 1.0
        self._text = "25:00"
        self._accent = QColor("#818CF8")
        self._text_color = QColor("#F8FAFC")
        self.setFixedSize(64, 64)

    def set_state(self, progress: float, text: str, accent: str, text_color: str) -> None:
        self._progress = max(0.0, min(1.0, progress))
        self._text = text
        self._accent = QColor(accent)
        self._text_color = QColor(text_color)
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = QRectF(5, 5, self.width() - 10, self.height() - 10)
        p.setPen(QPen(QColor(148, 163, 184, 48), 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawEllipse(rect)

        if self._progress > 0:
            p.setPen(QPen(self._accent, 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(rect, 90 * 16, int(-self._progress * 360 * 16))

        p.setPen(self._text_color)
        p.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._text)
        p.end()


class ThinMetricLine(QWidget):
    """Sleek horizontal line with dot tip: Label ──────● 10%."""

    def __init__(self, label: str, color: str, parent=None) -> None:
        super().__init__(parent)
        self._label = label
        self._color = QColor(color)
        self._pct = 0.0
        self._val_text = "0%"
        self._text_col = "#F8FAFC"
        self.setFixedHeight(20)

    def set_metric(self, pct: float, val_text: str, text_col: str = "#F8FAFC") -> None:
        self._pct = max(0.0, min(100.0, pct))
        self._val_text = val_text
        self._text_col = text_col
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        p.setPen(QColor("#94A3B8"))
        p.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        p.drawText(QRectF(0, 0, 34, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._label)

        bar_x = 38
        bar_w = max(20, self.width() - 82)
        cy = self.height() / 2.0

        p.setPen(QPen(QColor(148, 163, 184, 42), 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(bar_x, cy), QPointF(bar_x + bar_w, cy))

        fill_w = max(4.0, bar_w * (self._pct / 100.0))
        p.setPen(QPen(self._color, 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(bar_x, cy), QPointF(bar_x + fill_w, cy))

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._color)
        p.drawEllipse(QPointF(bar_x + fill_w, cy), 3.2, 3.2)

        p.setPen(QColor(self._text_col))
        p.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        p.drawText(
            QRectF(self.width() - 40, 0, 40, self.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
            self._val_text,
        )
        p.end()


class CalendarCard(QFrame):
    """Bento Calendar card showing today's date, week number, and 7-day strip."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(11, 9, 11, 9)
        lay.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(6)
        self._lbl_day_num = QLabel("2")
        self._lbl_day_num.setStyleSheet("font-size: 24px; font-weight: 700; line-height: 1;")
        meta = QVBoxLayout()
        meta.setSpacing(0)
        self._lbl_dow = QLabel("WED")
        self._lbl_dow.setStyleSheet("font-size: 10px; font-weight: 700;")
        self._lbl_mon = QLabel("DEC")
        self._lbl_mon.setObjectName("muted")
        self._lbl_mon.setStyleSheet("font-size: 10px; font-weight: 600;")
        meta.addWidget(self._lbl_dow)
        meta.addWidget(self._lbl_mon)

        self._lbl_week = QLabel("Week 49")
        self._lbl_week.setObjectName("muted")
        self._lbl_week.setStyleSheet("font-size: 10px; font-weight: 600;")

        top.addWidget(self._lbl_day_num)
        top.addLayout(meta)
        top.addStretch()
        top.addWidget(self._lbl_week, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(top)

        self._strip_row = QHBoxLayout()
        self._strip_row.setSpacing(3)
        self._day_cols: List[tuple[QLabel, QLabel, QFrame]] = []
        for _ in range(7):
            col = QFrame()
            col.setStyleSheet("border-radius: 7px;")
            cl = QVBoxLayout(col)
            cl.setContentsMargins(2, 2, 2, 2)
            cl.setSpacing(1)
            ld = QLabel("S")
            ld.setAlignment(Qt.AlignmentFlag.AlignCenter)
            ld.setObjectName("muted")
            ld.setStyleSheet("font-size: 9px; font-weight: 600;")
            ln = QLabel("1")
            ln.setAlignment(Qt.AlignmentFlag.AlignCenter)
            ln.setStyleSheet("font-size: 10px; font-weight: 700;")
            cl.addWidget(ld)
            cl.addWidget(ln)
            self._day_cols.append((ld, ln, col))
            self._strip_row.addWidget(col, 1)
        lay.addLayout(self._strip_row)
        self.refresh_date()

    def refresh_date(self, accent: str = "#818CF8") -> None:
        today = datetime.date.today()
        self._lbl_day_num.setText(str(today.day))
        self._lbl_dow.setText(today.strftime("%a").upper())
        self._lbl_mon.setText(today.strftime("%b").upper())
        self._lbl_week.setText(f"Week {today.isocalendar().week}")

        # Start strip on Sunday
        days_since_sun = (today.weekday() + 1) % 7
        sunday = today - datetime.timedelta(days=days_since_sun)
        letters = ["S", "M", "T", "W", "T", "F", "S"]
        for i in range(7):
            d = sunday + datetime.timedelta(days=i)
            ld, ln, col = self._day_cols[i]
            ld.setText(letters[i])
            ln.setText(str(d.day))
            if d == today:
                col.setStyleSheet(f"background: {accent}; border-radius: 7px;")
                ld.setStyleSheet("font-size: 9px; font-weight: 700; color: #FFFFFF;")
                ln.setStyleSheet("font-size: 10px; font-weight: 700; color: #FFFFFF;")
            else:
                col.setStyleSheet("background: transparent; border-radius: 7px;")
                ld.setStyleSheet("font-size: 9px; font-weight: 600; color: #94A3B8;")
                ln.setStyleSheet("font-size: 10px; font-weight: 600;")


class MicVuMeter(QWidget):
    """Smooth live audio input VU bar for Mic Test."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._level = 0.0
        self.setFixedHeight(10)

    def set_level(self, lvl: float) -> None:
        self._level = max(0.0, min(1.0, float(lvl)))
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(148, 163, 184, 42))
        p.drawRoundedRect(0, 0, self.width(), self.height(), 5, 5)
        fw = int(self.width() * self._level)
        if fw > 0:
            col = QColor("#34D399") if self._level < 0.72 else (QColor("#FBBF24") if self._level < 0.9 else QColor("#FB7185"))
            p.setBrush(col)
            p.drawRoundedRect(0, 0, fw, self.height(), 5, 5)
        p.end()


def rounded_pixmap(pix, size: int, radius: int = 10):
    """Clip a QPixmap to a rounded square."""
    from PyQt6.QtGui import QPixmap

    if pix is None or pix.isNull():
        return None
    scaled = pix.scaled(
        size,
        size,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    x = max(0, (scaled.width() - size) // 2)
    y = max(0, (scaled.height() - size) // 2)
    cropped = scaled.copy(x, y, size, size)

    out = QPixmap(size, size)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(0, 0, size, size, radius, radius)
    p.setClipPath(path)
    p.drawPixmap(0, 0, cropped)
    p.end()
    return out

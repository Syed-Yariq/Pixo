"""Custom reusable UI widgets for Pixo."""

from __future__ import annotations

import datetime
import math
from typing import List

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget


def extract_dominant_color(pix: QPixmap | None, fallback: str = "#818CF8") -> QColor:
    """Extract a rich dominant accent color from album art QPixmap."""
    if pix is None or pix.isNull():
        return QColor(fallback)
    small = pix.scaled(16, 16, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation).toImage()
    best_r = best_g = best_b = 0.0
    total_w = 0.0
    all_r = all_g = all_b = 0.0
    all_w = 0.0
    for y in range(small.height()):
        for x in range(small.width()):
            c = small.pixelColor(x, y)
            h, s, v, _ = c.getHsvF()
            all_w += 0.25 + s * 2.0
            all_r += c.red() * (0.25 + s * 2.0)
            all_g += c.green() * (0.25 + s * 2.0)
            all_b += c.blue() * (0.25 + s * 2.0)
            if v < 0.14 or v > 0.95:
                continue
            weight = 0.25 + (s * s) * 2.5
            best_r += c.red() * weight
            best_g += c.green() * weight
            best_b += c.blue() * weight
            total_w += weight
    if total_w <= 0.0:
        if all_w > 0.0:
            col = QColor(int(all_r / all_w), int(all_g / all_w), int(all_b / all_w))
        else:
            return QColor(fallback)
    else:
        col = QColor(int(best_r / total_w), int(best_g / total_w), int(best_b / total_w))
    h, s, v, a = col.getHsvF()
    # Keep rich moody depth while preserving clear hue
    s = max(0.36, min(0.84, s))
    v = max(0.30, min(0.68, v))
    col.setHsvF(max(0.0, h), s, v, 1.0)
    return col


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
            self.setFixedSize(num_bars * 4 + 2, 14)
        else:
            self.setFixedHeight(22)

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


class WavySeekBar(QWidget):
    """Animated wavy media progress bar matching modern Dynamic Island players."""

    seek_requested = pyqtSignal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._pos = 0
        self._dur = 0
        self._phase = 0.0
        self._playing = False
        self._accent = QColor("#F5B041")
        self._track = QColor(255, 255, 255, 55)
        self.setFixedHeight(16)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._wave_timer = QTimer(self)
        self._wave_timer.timeout.connect(self._step_wave)
        self._wave_timer.setInterval(45)

    def set_colors(self, accent: str | QColor, is_light: bool = False) -> None:
        self._accent = QColor(accent)
        self._track = QColor(15, 23, 42, 42) if is_light else QColor(255, 255, 255, 55)
        self.update()

    def set_playing(self, playing: bool) -> None:
        self._playing = playing
        if playing and not self._wave_timer.isActive():
            self._wave_timer.start()
        elif not playing and self._wave_timer.isActive():
            self._wave_timer.stop()
        self.update()

    def set_progress(self, pos: int, dur: int) -> None:
        self._pos = max(0, pos)
        self._dur = max(0, dur)
        self.update()

    def _step_wave(self) -> None:
        if self._playing and self.isVisible():
            self._phase = (self._phase + 0.25) % (2.0 * math.pi)
            self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self._dur > 0 and self.width() > 0:
            ratio = max(0.0, min(1.0, event.position().x() / self.width()))
            self.seek_requested.emit(int(ratio * self._dur))

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = float(self.width())
        cy = self.height() / 2.0
        frac = max(0.0, min(1.0, self._pos / self._dur)) if self._dur > 0 else 0.0
        thumb_x = max(4.0, min(w - 4.0, w * frac)) if self._dur > 0 else 4.0

        # Unplayed straight line on right
        p.setPen(QPen(self._track, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(thumb_x, cy), QPointF(w - 2.0, cy))

        # Played wavy path on left
        if thumb_x > 4.0:
            amp = 2.6 if self._playing else 1.4
            freq = 0.28
            path = QPainterPath()
            x = 2.0
            y0 = cy + amp * math.sin(x * freq - self._phase)
            path.moveTo(x, y0)
            step = 2.5
            while x < thumb_x - 2.0:
                x = min(thumb_x - 2.0, x + step)
                y = cy + amp * math.sin(x * freq - self._phase)
                path.lineTo(x, y)
            p.setPen(QPen(self._accent, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPath(path)

        # Crisp vertical pill thumb
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(thumb_x - 1.5, cy - 6.0, 3.0, 12.0), 1.5, 1.5)
        p.end()


SeekBar = WavySeekBar


class SlimVolumeBar(QWidget):
    """Clean, knobless horizontal white capsule volume bar (like Dynamic Island)."""

    value_changed = pyqtSignal(int)

    def __init__(self, initial: int = 50, height_px: int = 16, bar_h: float = 4.5, parent=None) -> None:
        super().__init__(parent)
        self._val = max(0, min(100, initial))
        self._muted = False
        self._dragging = False
        self._bar_h = bar_h
        self._fill_col = QColor("#FFFFFF")
        self._track_col = QColor(255, 255, 255, 48)
        self.setFixedHeight(height_px)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    @property
    def is_dragging(self) -> bool:
        return self._dragging

    def set_value(self, val: int, muted: bool = False) -> None:
        if self._dragging:
            return
        self._val = max(0, min(100, int(val)))
        self._muted = muted
        self.update()

    def set_colors(self, fill: str | QColor = "#FFFFFF", is_light: bool = False) -> None:
        self._fill_col = QColor("#1E293B") if is_light else QColor(fill)
        self._track_col = QColor(15, 23, 42, 42) if is_light else QColor(255, 255, 255, 48)
        self.update()

    def _update_from_x(self, x: float) -> None:
        if self.width() <= 0:
            return
        ratio = max(0.0, min(1.0, x / self.width()))
        nv = int(round(ratio * 100))
        if nv != self._val:
            self._val = nv
            self._muted = False
            self.value_changed.emit(nv)
            self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._update_from_x(event.position().x())

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging:
            self._update_from_x(event.position().x())

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._dragging = False

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)

        w = float(self.width())
        bh = self._bar_h
        y = (self.height() - bh) / 2.0
        r = bh / 2.0

        p.setBrush(self._track_col)
        p.drawRoundedRect(QRectF(0.0, y, w, bh), r, r)

        if not self._muted and self._val > 0:
            fw = max(bh, w * (self._val / 100.0))
            p.setBrush(self._fill_col)
            p.drawRoundedRect(QRectF(0.0, y, fw, bh), r, r)
        p.end()


class VerticalCapsuleSlider(QWidget):
    """Tall vertical rounded slider capsule."""

    value_changed = pyqtSignal(int)

    def __init__(self, icon_glyph: str = "☀", initial: int = 75, parent=None) -> None:
        super().__init__(parent)
        self._icon = icon_glyph
        self._val = max(0, min(100, initial))
        self._enabled = True
        self._dragging = False
        self._light_mode = False
        self.setFixedSize(50, 108)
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
        r = 14.0
        clip = QPainterPath()
        clip.addRoundedRect(0.0, 0.0, float(w), float(h), r, r)
        p.setClipPath(clip)

        track_bg = QColor(15, 23, 42, 22) if self._light_mode else QColor(255, 255, 255, 16)
        p.fillRect(0, 0, w, h, track_bg)

        fill_h = int((self._val / 100.0) * h)
        if self._enabled and fill_h > 0:
            fill_col = QColor("#1E293B") if self._light_mode else QColor("#F1F0EA")
            p.fillRect(0, h - fill_h, w, fill_h, fill_col)

        p.setPen(QColor("#64748B") if self._light_mode else QColor(255, 255, 255, 165))
        vf = QFont("Segoe UI", 8, QFont.Weight.Bold)
        vf.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        p.setFont(vf)
        txt = f"{self._val}%" if self._enabled else "N/A"
        p.drawText(QRectF(0, 6, w, 16), Qt.AlignmentFlag.AlignCenter, txt)

        glyph_col = QColor("#FFFFFF") if (self._light_mode and fill_h > 24) else (
            QColor("#111318") if (not self._light_mode and fill_h > 24) else QColor("#94A3B8")
        )
        p.setPen(glyph_col)
        p.setFont(QFont("Segoe UI Symbol", 12))
        p.drawText(QRectF(0, h - 26, w, 20), Qt.AlignmentFlag.AlignCenter, self._icon)
        p.end()


class CircularTimerRing(QWidget):
    """Compact circular countdown progress ring."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._progress = 1.0
        self._text = "25:00"
        self._accent = QColor("#818CF8")
        self._text_color = QColor("#F8FAFC")
        self.setFixedSize(50, 50)

    def set_state(self, progress: float, text: str, accent: str, text_color: str) -> None:
        self._progress = max(0.0, min(1.0, progress))
        self._text = text
        self._accent = QColor(accent)
        self._text_color = QColor(text_color)
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = QRectF(4, 4, self.width() - 8, self.height() - 8)
        p.setPen(QPen(QColor(148, 163, 184, 48), 3.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawEllipse(rect)

        if self._progress > 0:
            p.setPen(QPen(self._accent, 3.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(rect, 90 * 16, int(-self._progress * 360 * 16))

        p.setPen(self._text_color)
        tf = QFont("Segoe UI", 9, QFont.Weight.Bold)
        tf.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        p.setFont(tf)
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
        self.setFixedHeight(16)

    def set_metric(self, pct: float, val_text: str, text_col: str = "#F8FAFC") -> None:
        self._pct = max(0.0, min(100.0, pct))
        self._val_text = val_text
        self._text_col = text_col
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        p.setPen(QColor("#94A3B8"))
        lf = QFont("Segoe UI", 8, QFont.Weight.Bold)
        lf.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        p.setFont(lf)
        p.drawText(QRectF(0, 0, 32, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._label)

        bar_x = 34
        bar_w = max(16, self.width() - 74)
        cy = self.height() / 2.0

        p.setPen(QPen(QColor(148, 163, 184, 42), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(bar_x, cy), QPointF(bar_x + bar_w, cy))

        fill_w = max(4.0, bar_w * (self._pct / 100.0))
        p.setPen(QPen(self._color, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(bar_x, cy), QPointF(bar_x + fill_w, cy))

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._color)
        p.drawEllipse(QPointF(bar_x + fill_w, cy), 2.6, 2.6)

        p.setPen(QColor(self._text_col))
        rf = QFont("Segoe UI", 8, QFont.Weight.Bold)
        rf.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        p.setFont(rf)
        p.drawText(
            QRectF(self.width() - 36, 0, 36, self.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
            self._val_text,
        )
        p.end()


class CalendarCard(QFrame):
    """Compact Bento Calendar card showing today's date, week number, and 7-day strip."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(9, 6, 9, 6)
        lay.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(5)
        self._lbl_day_num = QLabel("2")
        self._lbl_day_num.setStyleSheet("font-size: 20px; font-weight: 700; line-height: 1;")
        meta = QVBoxLayout()
        meta.setSpacing(0)
        self._lbl_dow = QLabel("WED")
        self._lbl_dow.setStyleSheet("font-size: 9px; font-weight: 700;")
        self._lbl_mon = QLabel("DEC")
        self._lbl_mon.setObjectName("muted")
        self._lbl_mon.setStyleSheet("font-size: 9px; font-weight: 700;")
        meta.addWidget(self._lbl_dow)
        meta.addWidget(self._lbl_mon)

        self._lbl_week = QLabel("Week 49")
        self._lbl_week.setObjectName("muted")
        self._lbl_week.setStyleSheet("font-size: 9px; font-weight: 700;")

        top.addWidget(self._lbl_day_num)
        top.addLayout(meta)
        top.addStretch()
        top.addWidget(self._lbl_week, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(top)

        self._strip_row = QHBoxLayout()
        self._strip_row.setSpacing(2)
        self._day_cols: List[tuple[QLabel, QLabel, QFrame]] = []
        for _ in range(7):
            col = QFrame()
            col.setStyleSheet("border-radius: 6px;")
            cl = QVBoxLayout(col)
            cl.setContentsMargins(1, 1, 1, 1)
            cl.setSpacing(0)
            ld = QLabel("S")
            ld.setAlignment(Qt.AlignmentFlag.AlignCenter)
            ld.setObjectName("muted")
            ld.setStyleSheet("font-size: 8px; font-weight: 600;")
            ln = QLabel("1")
            ln.setAlignment(Qt.AlignmentFlag.AlignCenter)
            ln.setStyleSheet("font-size: 9px; font-weight: 700;")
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

        days_since_sun = (today.weekday() + 1) % 7
        sunday = today - datetime.timedelta(days=days_since_sun)
        letters = ["S", "M", "T", "W", "T", "F", "S"]
        for i in range(7):
            d = sunday + datetime.timedelta(days=i)
            ld, ln, col = self._day_cols[i]
            ld.setText(letters[i])
            ln.setText(str(d.day))
            if d == today:
                col.setStyleSheet(f"background: {accent}; border-radius: 6px;")
                ld.setStyleSheet("font-size: 8px; font-weight: 700; color: #FFFFFF;")
                ln.setStyleSheet("font-size: 9px; font-weight: 700; color: #FFFFFF;")
            else:
                col.setStyleSheet("background: transparent; border-radius: 6px;")
                ld.setStyleSheet("font-size: 8px; font-weight: 700; color: #94A3B8;")
                ln.setStyleSheet("font-size: 9px; font-weight: 700;")


class MicVuMeter(QWidget):
    """Smooth live audio input VU bar for Mic Test."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._level = 0.0
        self.setFixedHeight(8)

    def set_level(self, lvl: float) -> None:
        self._level = max(0.0, min(1.0, float(lvl)))
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(148, 163, 184, 42))
        p.drawRoundedRect(0, 0, self.width(), self.height(), 4, 4)
        fw = int(self.width() * self._level)
        if fw > 0:
            col = (
                QColor("#34D399")
                if self._level < 0.72
                else (QColor("#FBBF24") if self._level < 0.9 else QColor("#FB7185"))
            )
            p.setBrush(col)
            p.drawRoundedRect(0, 0, fw, self.height(), 4, 4)
        p.end()


def rounded_pixmap(pix, size: int, radius: int = 10):
    """Clip a QPixmap to a rounded square."""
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


class CircularArtProgress(QWidget):
    """Circular album art thumbnail surrounded by a crisp white song progress ring."""

    def __init__(self, size: int = 24, parent=None) -> None:
        super().__init__(parent)
        self._size = size
        self.setFixedSize(size, size)
        self._art_pix: QPixmap | None = None
        self._progress: float = 0.0

    def set_art(self, pix: QPixmap | None) -> None:
        if pix is None or pix.isNull():
            if self._art_pix is not None:
                self._art_pix = None
                self.update()
            return
        dpr = 2
        inner_d = max(10, self._size - 6)
        s = inner_d * dpr
        scaled = pix.scaled(
            s,
            s,
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        cx = max(0, (scaled.width() - s) // 2)
        cy = max(0, (scaled.height() - s) // 2)
        cropped = scaled.copy(cx, cy, s, s)

        out = QPixmap(s, s)
        out.fill(Qt.GlobalColor.transparent)
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        path = QPainterPath()
        path.addEllipse(0.0, 0.0, float(s), float(s))
        p.setClipPath(path)
        p.drawPixmap(0, 0, cropped)
        p.end()
        out.setDevicePixelRatio(float(dpr))
        self._art_pix = out
        self.update()

    def set_progress(self, position: float, duration: float) -> None:
        prog = max(0.0, min(1.0, float(position) / float(duration))) if duration > 0 else 0.0
        if abs(prog - self._progress) >= 0.002:
            self._progress = prog
            self.update()

    def clear(self) -> None:
        self._art_pix = None
        self._progress = 0.0
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        w = float(self.width())
        h = float(self.height())

        pad = 3.0
        inner_rect = QRectF(pad, pad, max(4.0, w - 2.0 * pad), max(4.0, h - 2.0 * pad))
        if self._art_pix is not None:
            p.drawPixmap(inner_rect.topLeft(), self._art_pix)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 28))
            p.drawEllipse(inner_rect)
            p.setPen(QColor(255, 255, 255, 230))
            f = QFont("Segoe UI", 8, QFont.Weight.ExtraBold)
            p.setFont(f)
            p.drawText(inner_rect, Qt.AlignmentFlag.AlignCenter, "♪")

        ring_pad = 1.25
        ring_rect = QRectF(ring_pad, ring_pad, max(6.0, w - 2.0 * ring_pad), max(6.0, h - 2.0 * ring_pad))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 48), 1.65))
        p.drawEllipse(ring_rect)

        if self._progress > 0.001:
            span = -int(round(self._progress * 360.0 * 16.0))
            p.setPen(QPen(QColor(255, 255, 255, 245), 1.85, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(ring_rect, 90 * 16, span)
        p.end()

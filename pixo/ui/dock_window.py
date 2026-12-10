"""Customizable floating rounded-pill Taskbar Dock & Live Customizer for Pixo."""

from __future__ import annotations

import ctypes
import os
import time
from typing import Callable, List, Optional, Tuple

from PyQt6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QGuiApplication,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QWheelEvent,
)
from PyQt6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from pixo.config import NotchConfig, save_config
from pixo.services.media_service import MediaInfo
from pixo.services.taskbar_service import (
    DockAppItem,
    activate_or_launch_app,
    close_app_windows,
    discover_windows_pinned_apps,
    enumerate_dock_apps,
    extract_app_icon,
    is_network_connected,
    launch_new_instance,
    trigger_start_menu,
)
from pixo.ui.icons import draw_icon
from pixo.ui.themes import build_stylesheet, get_theme
from pixo.ui.widgets import rounded_pixmap


def _draw_start_pixmap(color: str, size: int = 20) -> QPixmap:
    """Crisp Windows 11 4-pane logo rendered at 4x HiDPI."""
    scale = 4
    s = size * scale
    pix = QPixmap(s, s)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    gap = s * 0.075
    pad = s * 0.06
    cell = (s - 2.0 * pad - gap) / 2.0
    grad = QLinearGradient(pad, pad, s - pad, s - pad)
    grad.setColorAt(0.0, QColor("#60CDFF"))
    grad.setColorAt(0.55, QColor("#2899F5"))
    grad.setColorAt(1.0, QColor("#0078D4"))
    p.setBrush(QBrush(grad))
    for row in range(2):
        for col in range(2):
            p.drawRoundedRect(
                QRectF(pad + col * (cell + gap), pad + row * (cell + gap), cell, cell),
                1.2 * scale,
                1.2 * scale,
            )
    p.end()
    pix.setDevicePixelRatio(float(scale))
    return pix


def _draw_chevron_pixmap(color: str, size: int = 16) -> QPixmap:
    """Crisp 4x HiDPI up-chevron icon for hidden system tray icons / app drawer."""
    scale = 4
    s = size * scale
    pix = QPixmap(s, s)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(
        QPen(
            QColor(color),
            2.2 * scale,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
    )
    path = QPainterPath()
    path.moveTo(s * 0.24, s * 0.62)
    path.lineTo(s * 0.50, s * 0.36)
    path.lineTo(s * 0.76, s * 0.62)
    p.drawPath(path)
    p.end()
    pix.setDevicePixelRatio(float(scale))
    return pix


def _draw_wifi_pixmap(connected: bool, color: str, size: int = 16) -> QPixmap:
    scale = 2
    s = size * scale
    pix = QPixmap(s, s)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color), 1.7 * scale, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    cx, cy = s * 0.5, s * 0.72
    for frac in (0.46, 0.30):
        r = s * frac
        p.drawArc(QRectF(cx - r, cy - r, r * 2, r * 2), 45 * 16, 90 * 16)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QPointF(cx, cy), 1.6 * scale, 1.6 * scale)
    if not connected:
        p.setPen(QPen(QColor("#FB7185"), 1.8 * scale, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(s * 0.22, s * 0.22), QPointF(s * 0.78, s * 0.78))
    p.end()
    pix.setDevicePixelRatio(float(scale))
    return pix


class _DockAppButton(QWidget):
    """Single pinned or running application button on the floating dock."""

    clicked_item = pyqtSignal(object)
    middle_clicked_item = pyqtSignal(object)
    context_requested = pyqtSignal(object, QPoint)

    def __init__(self, item: DockAppItem, icon_px: int, hover_zoom: bool, accent: str, light: bool, parent=None) -> None:
        super().__init__(parent)
        self.item = item
        self._icon_px = icon_px
        self._hover_zoom = hover_zoom
        self._accent = accent
        self._light = light
        self._hovered = False
        self._vertical = False
        self._pix = QPixmap()
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.update_item(item, icon_px, hover_zoom, accent, light, False)

    def update_item(
        self,
        item: DockAppItem,
        icon_px: int,
        hover_zoom: bool,
        accent: str,
        light: bool,
        vertical: bool,
    ) -> None:
        self.item = item
        self._icon_px = icon_px
        self._hover_zoom = hover_zoom
        self._accent = accent
        self._light = light
        self._vertical = vertical
        box = icon_px + 12
        self.setFixedSize(box, box)
        tip = item.title if (item.is_running and item.title and item.title != item.name) else item.name
        if len(item.hwnds) > 1:
            tip = f"{tip} ({len(item.hwnds)} windows)"
        self.setToolTip(tip)
        self._pix = extract_app_icon(item.icon_path, max(32, icon_px + 8))
        self.update()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked_item.emit(self.item)
        elif event.button() == Qt.MouseButton.MiddleButton:
            self.middle_clicked_item.emit(self.item)
        elif event.button() == Qt.MouseButton.RightButton:
            self.context_requested.emit(self.item, event.globalPosition().toPoint())
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = QRectF(self.rect())

        # Subtle hover / active highlight capsule
        if self._hovered or self.item.is_active:
            bg = (
                QColor(15, 23, 42, 34 if self._hovered else 22)
                if self._light
                else QColor(255, 255, 255, 36 if self._hovered else 20)
            )
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bg)
            p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 9, 9)

        draw_sz = float(self._icon_px + (3 if (self._hovered and self._hover_zoom) else 0))
        cx = r.center().x()
        cy = r.center().y() - (1.5 if not self._vertical else 0.0) - (1.0 if (self._hovered and self._hover_zoom) else 0.0)
        icon_rect = QRectF(cx - draw_sz / 2.0, cy - draw_sz / 2.0, draw_sz, draw_sz)

        if not self._pix.isNull():
            p.drawPixmap(icon_rect.toRect(), self._pix)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#334155"))
            p.drawRoundedRect(icon_rect, 7, 7)
            p.setPen(QColor("#FFFFFF"))
            p.drawText(icon_rect, Qt.AlignmentFlag.AlignCenter, (self.item.name[:2] or "?").upper())

        # Running / active indicator dot or bar
        if self.item.is_running:
            dot_col = QColor(self._accent if self.item.is_active else ("#64748B" if self._light else "#CBD5E1"))
            if not self.item.is_active:
                dot_col.setAlpha(170)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(dot_col)
            if self._vertical:
                bar_h = 11.0 if self.item.is_active else (7.0 if len(self.item.hwnds) > 1 else 4.0)
                p.drawRoundedRect(QRectF(2.0, r.center().y() - bar_h / 2.0, 2.6, bar_h), 1.3, 1.3)
            else:
                bar_w = 12.0 if self.item.is_active else (8.0 if len(self.item.hwnds) > 1 else 5.0)
                p.drawRoundedRect(QRectF(r.center().x() - bar_w / 2.0, r.height() - 4.2, bar_w, 2.6), 1.3, 1.3)
        p.end()


class _DockIconButton(QWidget):
    """Compact vector button for Start, Media Play, Volume, Network, and Notification Bell."""

    clicked = pyqtSignal()
    right_clicked = pyqtSignal(QPoint)
    wheeled = pyqtSignal(int)

    def __init__(self, size: int = 30, parent=None) -> None:
        super().__init__(parent)
        self._pix = QPixmap()
        self._hovered = False
        self._badge = False
        self._light = False
        self._accent = "#818CF8"
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_visual(self, pix: QPixmap, accent: str, light: bool, badge: bool = False) -> None:
        self._pix = pix
        self._accent = accent
        self._light = light
        self._badge = badge
        self.update()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        elif event.button() == Qt.MouseButton.RightButton:
            self.right_clicked.emit(event.globalPosition().toPoint())
        super().mousePressEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta:
            self.wheeled.emit(1 if delta > 0 else -1)
        event.accept()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        if self._hovered:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(15, 23, 42, 28) if self._light else QColor(255, 255, 255, 32))
            p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 8, 8)
        if not self._pix.isNull():
            sz = self._pix.deviceIndependentSize()
            x = (r.width() - sz.width()) / 2.0
            y = (r.height() - sz.height()) / 2.0
            p.drawPixmap(QPointF(x, y), self._pix)
        if self._badge:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(self._accent))
            p.drawEllipse(QPointF(r.width() - 6.0, 6.0), 3.0, 3.0)
        p.end()


class _DockSeparator(QFrame):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedSize(1, 20)

    def set_orientation(self, vertical_dock: bool, light: bool) -> None:
        if vertical_dock:
            self.setFixedSize(22, 1)
        else:
            self.setFixedSize(1, 20)
        col = "rgba(15,23,42,40)" if light else "rgba(255,255,255,42)"
        self.setStyleSheet(f"background: {col}; border: none;")


class DockWindow(QWidget):
    """Floating customizable Windows taskbar dock synced with Pixo."""

    open_tab_requested = pyqtSignal(int)
    open_customizer_requested = pyqtSignal()
    media_play_pause_requested = pyqtSignal()
    volume_step_requested = pyqtSignal(int)
    volume_mute_requested = pyqtSignal()
    tray_overflow_requested = pyqtSignal()

    def __init__(self, cfg: NotchConfig, parent=None) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self._theme = get_theme(cfg.theme)
        self._media = MediaInfo()
        self._media_art: Optional[QPixmap] = None
        self._media_accent = QColor(self._theme.accent)
        self._unread_count = 0
        self._volume_pct = 50
        self._speaker_muted = False
        self._net_ok = True
        self._fullscreen_blocked = False
        self._app_btns: List[_DockAppButton] = []
        self._last_apps_sig: Tuple[Tuple[str, str, bool], ...] = ()
        self._bg_cache_key: Optional[tuple] = None
        self._bg_cache_pix: Optional[QPixmap] = None

        if not self.cfg.dock_pinned_apps:
            self.cfg.dock_pinned_apps = discover_windows_pinned_apps()
            save_config(self.cfg)

        self._setup_window()
        self._build_ui()
        self._apply_visual_settings()

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(450)
        self._poll_timer.timeout.connect(self.refresh_apps)
        if self.cfg.dock_enabled:
            self._poll_timer.start()

        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(1000)
        self._clock_timer.timeout.connect(self._refresh_clock_and_net)
        self._clock_timer.start()

        self._refresh_clock_and_net()
        self.refresh_apps()

    def _setup_window(self) -> None:
        self.setWindowTitle("Pixo Dock")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAcceptDrops(True)
        font = QFont("Segoe UI", 9, QFont.Weight.ExtraBold)
        font.setStyleStrategy(
            QFont.StyleStrategy.PreferAntialias | QFont.StyleStrategy.NoSubpixelAntialias
        )
        font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        self.setFont(font)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._apply_noactivate()
        QTimer.singleShot(0, self._reposition)

    def _apply_noactivate(self) -> None:
        if os.name != "nt":
            return
        try:
            hwnd = int(self.winId())
            if not hwnd:
                return
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            style = user32.GetWindowLongW(hwnd, -20)
            if not (style & 0x08000000):  # WS_EX_NOACTIVATE
                user32.SetWindowLongW(hwnd, -20, style | 0x08000000)
        except Exception:
            pass

    def _build_ui(self) -> None:
        self._root = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self._root.setContentsMargins(16, 7, 16, 7)
        self._root.setSpacing(10)

        self._btn_start = _DockIconButton(34)
        self._btn_start.setToolTip("Start")
        self._btn_start.clicked.connect(trigger_start_menu)
        self._btn_start.right_clicked.connect(self._show_dock_menu)
        self._root.addWidget(self._btn_start)

        self._apps_host = QWidget()
        self._apps_lay = QBoxLayout(QBoxLayout.Direction.LeftToRight, self._apps_host)
        self._apps_lay.setContentsMargins(0, 0, 0, 0)
        self._apps_lay.setSpacing(self.cfg.dock_spacing)
        self._root.addWidget(self._apps_host)

        self._sep_media = _DockSeparator()
        self._root.addWidget(self._sep_media)

        self._media_box = QWidget()
        self._media_lay = QBoxLayout(QBoxLayout.Direction.LeftToRight, self._media_box)
        self._media_lay.setContentsMargins(0, 0, 0, 0)
        self._media_lay.setSpacing(7)

        self._m_art_lbl = QLabel("♪")
        self._m_art_lbl.setFixedSize(26, 26)
        self._m_art_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._m_art_lbl.setCursor(Qt.CursorShape.PointingHandCursor)
        self._m_art_lbl.setStyleSheet("background: rgba(255,255,255,0.10); border-radius: 7px; font-size: 12px; font-weight: 700;")
        self._m_art_lbl.mousePressEvent = lambda e: self.open_tab_requested.emit(0)
        self._media_lay.addWidget(self._m_art_lbl)

        self._m_play_btn = _DockIconButton(28)
        self._m_play_btn.setToolTip("Play / Pause")
        self._m_play_btn.clicked.connect(self.media_play_pause_requested.emit)
        self._media_lay.addWidget(self._m_play_btn)
        self._root.addWidget(self._media_box)

        self._sep_tray = _DockSeparator()
        self._root.addWidget(self._sep_tray)

        self._tray_box = QWidget()
        self._tray_lay = QBoxLayout(QBoxLayout.Direction.LeftToRight, self._tray_box)
        self._tray_lay.setContentsMargins(0, 0, 0, 0)
        self._tray_lay.setSpacing(5)

        self._btn_overflow = _DockIconButton(26)
        self._btn_overflow.setToolTip("Show hidden icons & app drawer (Right-click for Quick Manager)")
        self._btn_overflow.clicked.connect(self.tray_overflow_requested.emit)
        self._btn_overflow.right_clicked.connect(lambda _p: self.show_app_drawer_menu())
        self._tray_lay.addWidget(self._btn_overflow)

        self._btn_net = _DockIconButton(28)
        self._btn_net.setToolTip("Network Status")
        self._btn_net.clicked.connect(lambda: self.open_tab_requested.emit(4))
        self._tray_lay.addWidget(self._btn_net)

        self._btn_vol = _DockIconButton(28)
        self._btn_vol.setToolTip("Volume (Scroll to adjust, Right-click to mute)")
        self._btn_vol.clicked.connect(lambda: self.open_tab_requested.emit(9))
        self._btn_vol.right_clicked.connect(lambda _p: self.volume_mute_requested.emit())
        self._btn_vol.wheeled.connect(self.volume_step_requested.emit)
        self._tray_lay.addWidget(self._btn_vol)
        self._root.addWidget(self._tray_box)

        self._clock_btn = QPushButton("12:00 PM\n12/7/2026")
        self._clock_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clock_btn.clicked.connect(lambda: self.open_tab_requested.emit(4))
        self._clock_btn.setToolTip("Open Calendar & Widgets")
        self._root.addWidget(self._clock_btn)

        self._btn_bell = _DockIconButton(28)
        self._btn_bell.setToolTip("Notifications")
        self._btn_bell.clicked.connect(lambda: self.open_tab_requested.emit(1))
        self._root.addWidget(self._btn_bell)

    def _is_vertical(self) -> bool:
        return self.cfg.dock_position in ("left", "right")

    def apply_theme(self, theme_id: str) -> None:
        self._theme = get_theme(theme_id)
        self._apply_visual_settings()

    def _apply_visual_settings(self) -> None:
        vert = self._is_vertical()
        dir_ = QBoxLayout.Direction.TopToBottom if vert else QBoxLayout.Direction.LeftToRight
        for lay in (self._root, self._apps_lay, self._media_lay, self._tray_lay):
            lay.setDirection(dir_)

        if vert:
            self._root.setContentsMargins(7, 16, 7, 16)
        else:
            self._root.setContentsMargins(16, 7, 16, 7)
        self._apps_lay.setSpacing(self.cfg.dock_spacing)

        self._btn_start.setVisible(self.cfg.dock_show_start)
        self._apps_host.setVisible(self.cfg.dock_show_apps)
        self._media_box.setVisible(self.cfg.dock_show_media)
        self._sep_media.setVisible(
            self.cfg.dock_show_media and (self.cfg.dock_show_apps or self.cfg.dock_show_start)
        )
        self._tray_box.setVisible(self.cfg.dock_show_tray)
        has_right = self.cfg.dock_show_tray or self.cfg.dock_show_clock or self.cfg.dock_show_bell
        has_left = self.cfg.dock_show_media or self.cfg.dock_show_apps or self.cfg.dock_show_start
        self._sep_tray.setVisible(has_right and has_left)
        self._clock_btn.setVisible(self.cfg.dock_show_clock)
        self._btn_bell.setVisible(self.cfg.dock_show_bell)

        self._sep_media.set_orientation(vert, self._theme.is_light)
        self._sep_tray.set_orientation(vert, self._theme.is_light)

        icon_col = self._theme.text_primary
        start_btn_sz = max(34, self.cfg.dock_icon_size + 8)
        start_icon_sz = max(24, int(self.cfg.dock_icon_size * 0.88))
        self._btn_start.setFixedSize(start_btn_sz, start_btn_sz)
        self._btn_start.set_visual(
            _draw_start_pixmap(icon_col, start_icon_sz), self._theme.accent, self._theme.is_light
        )
        self._btn_overflow.set_visual(
            _draw_chevron_pixmap(icon_col, 14), self._theme.accent, self._theme.is_light
        )
        self._btn_net.set_visual(
            _draw_wifi_pixmap(self._net_ok, icon_col, 16), self._theme.accent, self._theme.is_light
        )
        self._refresh_volume_icon()
        self._btn_bell.set_visual(
            draw_icon("bell", icon_col, 16).pixmap(16, 16),
            self._theme.accent,
            self._theme.is_light,
            badge=self._unread_count > 0,
        )
        self._m_play_btn.set_visual(
            draw_icon("pause" if self._media.is_playing else "play", icon_col, 16).pixmap(16, 16),
            self._theme.accent,
            self._theme.is_light,
        )
        self._clock_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; color: {self._theme.text_primary}; "
            f"font-family: 'Segoe UI', sans-serif; font-size: 10.5px; font-weight: 800; padding: 2px 6px; border-radius: 7px; }}"
            f"QPushButton:hover {{ background: {'rgba(15,23,42,0.08)' if self._theme.is_light else 'rgba(255,255,255,0.12)'}; }}"
        )

        # Refresh existing app button visuals & sizes cleanly
        for btn in self._app_btns:
            btn.update_item(
                btn.item,
                self.cfg.dock_icon_size,
                self.cfg.dock_hover_zoom,
                self._theme.accent,
                self._theme.is_light,
                vert,
            )

        self._sync_visibility_and_geometry()
        self.update()

    def _refresh_volume_icon(self) -> None:
        if self._speaker_muted:
            col = "#FB7185"
        else:
            col = self._theme.text_primary
        self._btn_vol.set_visual(
            draw_icon("volume", col, 16).pixmap(16, 16),
            self._theme.accent,
            self._theme.is_light,
        )
        self._btn_vol.setToolTip(
            f"Volume: {'Muted' if self._speaker_muted else f'{self._volume_pct}%'} (Scroll to adjust, Right-click to mute)"
        )

    def _refresh_clock_and_net(self) -> None:
        t_str = time.strftime("%I:%M %p").lstrip("0")
        d_str = f"{time.localtime().tm_mon}/{time.localtime().tm_mday}/{time.localtime().tm_year}"
        if self._is_vertical():
            self._clock_btn.setText(t_str.replace(" ", "\n"))
        else:
            self._clock_btn.setText(f"{t_str}\n{d_str}")
        net = is_network_connected()
        if net != self._net_ok:
            self._net_ok = net
            self._btn_net.set_visual(
                _draw_wifi_pixmap(net, self._theme.text_primary, 16),
                self._theme.accent,
                self._theme.is_light,
            )

    def update_media(self, info: MediaInfo, art_pix: Optional[QPixmap], accent: QColor) -> None:
        self._media = info
        self._media_accent = accent
        if info.active and info.title:
            self._media_art = rounded_pixmap(art_pix, 26, 7) if art_pix is not None else None
            if self._media_art is not None:
                self._m_art_lbl.setPixmap(self._media_art)
            else:
                self._m_art_lbl.clear()
                self._m_art_lbl.setText("♪")
            self._m_art_lbl.setToolTip(f"{info.title} — {info.artist or info.app_display}")
        else:
            self._media_art = None
            self._m_art_lbl.clear()
            self._m_art_lbl.setText("♪")
            self._m_art_lbl.setToolTip("Nothing Playing")
        self._m_play_btn.set_visual(
            draw_icon("pause" if info.is_playing else "play", self._theme.text_primary, 16).pixmap(16, 16),
            self._theme.accent,
            self._theme.is_light,
        )
        self.update()

    def update_system_state(
        self,
        volume_pct: int,
        speaker_muted: bool,
        unread_count: int,
        fullscreen_active: bool,
        game_fullscreen_active: bool,
    ) -> None:
        changed = (volume_pct != self._volume_pct) or (speaker_muted != self._speaker_muted)
        self._volume_pct = volume_pct
        self._speaker_muted = speaker_muted
        if changed:
            self._refresh_volume_icon()

        if unread_count != self._unread_count:
            self._unread_count = unread_count
            self._btn_bell.set_visual(
                draw_icon("bell", self._theme.text_primary, 16).pixmap(16, 16),
                self._theme.accent,
                self._theme.is_light,
                badge=unread_count > 0,
            )

        blocked = self.cfg.dock_hide_fullscreen and (fullscreen_active or game_fullscreen_active)
        if blocked != self._fullscreen_blocked:
            self._fullscreen_blocked = blocked
            self._sync_visibility_and_geometry()

    def set_enabled(self, enabled: bool) -> None:
        self.cfg.dock_enabled = enabled
        if enabled:
            self._poll_timer.start()
            self.refresh_apps()
        else:
            self._poll_timer.stop()
        self._sync_visibility_and_geometry()

    def refresh_apps(self) -> None:
        if not self.cfg.dock_enabled:
            return
        items = enumerate_dock_apps(self.cfg.dock_pinned_apps)
        sig = tuple((it.key, it.icon_path, it.is_pinned) for it in items)
        vert = self._is_vertical()

        if sig != self._last_apps_sig:
            self._last_apps_sig = sig
            while self._apps_lay.count():
                w = self._apps_lay.takeAt(0).widget()
                if w is not None:
                    w.deleteLater()
            self._app_btns.clear()
            for it in items:
                btn = _DockAppButton(
                    it,
                    self.cfg.dock_icon_size,
                    self.cfg.dock_hover_zoom,
                    self._theme.accent,
                    self._theme.is_light,
                    self._apps_host,
                )
                btn.clicked_item.connect(activate_or_launch_app)
                btn.middle_clicked_item.connect(launch_new_instance)
                btn.context_requested.connect(self._show_app_menu)
                self._apps_lay.addWidget(btn)
                self._app_btns.append(btn)
            self._sync_visibility_and_geometry()
            QTimer.singleShot(0, self._reposition)
        else:
            for btn, it in zip(self._app_btns, items):
                if (
                    btn.item.is_active != it.is_active
                    or btn.item.is_running != it.is_running
                    or btn.item.hwnds != it.hwnds
                    or btn.item.title != it.title
                ):
                    btn.update_item(
                        it,
                        self.cfg.dock_icon_size,
                        self.cfg.dock_hover_zoom,
                        self._theme.accent,
                        self._theme.is_light,
                        vert,
                    )

    def _sync_visibility_and_geometry(self) -> None:
        should_show = self.cfg.dock_enabled and not self._fullscreen_blocked
        if not should_show:
            if self.isVisible():
                self.hide()
            return
        self._reposition()
        if not self.isVisible():
            self.show()
            self._apply_noactivate()

    def _reposition(self) -> None:
        self._root.invalidate()
        self._root.activate()
        hint = self._root.totalSizeHint()
        w = max(80, hint.width())
        h = max(40, hint.height())
        screens = QGuiApplication.screens()
        idx = self.cfg.monitor_index if 0 <= self.cfg.monitor_index < len(screens) else 0
        geo = screens[idx].geometry()
        m = self.cfg.dock_margin
        pos = self.cfg.dock_position

        if pos == "top":
            x = geo.x() + (geo.width() - w) // 2
            y = geo.y() + m
        elif pos == "left":
            x = geo.x() + m
            y = geo.y() + (geo.height() - h) // 2
        elif pos == "right":
            x = geo.x() + geo.width() - w - m
            y = geo.y() + (geo.height() - h) // 2
        else:
            x = geo.x() + (geo.width() - w) // 2
            y = geo.y() + geo.height() - h - m
        self.setFixedSize(w, h)
        self.move(x, y)

    def _show_app_menu(self, item: DockAppItem, pos: QPoint) -> None:
        menu = QMenu(self)
        if item.is_running:
            menu.addAction("Focus / Switch", lambda: activate_or_launch_app(item))
        menu.addAction("Open New Window", lambda: launch_new_instance(item))

        if item.is_pinned:
            menu.addAction("Unpin from Dock", lambda: self._unpin_app(item))
            idx = self._find_pinned_index(item)
            if idx > 0:
                menu.addAction("Move Left / Up", lambda: self._move_pinned(idx, -1))
            if 0 <= idx < len(self.cfg.dock_pinned_apps) - 1:
                menu.addAction("Move Right / Down", lambda: self._move_pinned(idx, 1))
        else:
            menu.addAction("Pin to Dock", lambda: self._pin_app_path(item.launch_path))

        if item.is_running:
            menu.addAction("Close Window(s)", lambda: close_app_windows(item))
        menu.addSeparator()
        menu.addAction("Customize Dock...", self.open_customizer_requested.emit)
        menu.exec(pos)

    def _show_dock_menu(self, pos: QPoint) -> None:
        menu = QMenu(self)
        menu.addAction("Customize Dock...", self.open_customizer_requested.emit)
        menu.addAction("Pin App to Dock...", self.pick_and_pin_app)
        menu.exec(pos)

    def show_app_drawer_menu(self) -> None:
        """Quick app manager / hidden-icons drawer anchored to the chevron button."""
        try:
            from pixo.services.taskbar_service import close_app_windows, focus_app_window, launch_target

            menu = QMenu(self)
            running = [b.item for b in self._app_btns if b.item.running]
            if running:
                hdr = menu.addAction("Running Apps")
                hdr.setEnabled(False)
                for item in running:
                    sub = menu.addMenu(item.icon, item.title)
                    sub.addAction("Switch / Focus", lambda _=False, it=item: focus_app_window(it))
                    sub.addAction("Close Window(s)", lambda _=False, it=item: close_app_windows(it))
                menu.addSeparator()
            menu.addAction("Pin App to Dock...", self.pick_and_pin_app)
            menu.addAction("Task Manager", lambda _=False: launch_target("taskmgr.exe"))
            menu.addAction("Customize Dock...", self.open_customizer_requested.emit)
            pos = self._btn_overflow.mapToGlobal(QPoint(0, -8))
            self.activateWindow()
            menu.exec(pos)
        except Exception:
            pass

    def contextMenuEvent(self, event) -> None:
        self._show_dock_menu(event.globalPos())

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for u in event.mimeData().urls():
                if u.toLocalFile().lower().endswith((".exe", ".lnk")):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        added = False
        for u in event.mimeData().urls():
            p = u.toLocalFile()
            if p and os.path.exists(p) and p.lower().endswith((".exe", ".lnk")):
                if p not in self.cfg.dock_pinned_apps:
                    self.cfg.dock_pinned_apps.append(p)
                    added = True
        if added:
            save_config(self.cfg)
            self.refresh_apps()

    def _find_pinned_index(self, item: DockAppItem) -> int:
        for i, p in enumerate(self.cfg.dock_pinned_apps):
            if p == item.launch_path or os.path.basename(p).lower() == item.key:
                return i
        return -1

    def _pin_app_path(self, path: str) -> None:
        if path and os.path.exists(path) and path not in self.cfg.dock_pinned_apps:
            self.cfg.dock_pinned_apps.append(path)
            save_config(self.cfg)
            self.refresh_apps()

    def _unpin_app(self, item: DockAppItem) -> None:
        idx = self._find_pinned_index(item)
        if idx >= 0:
            self.cfg.dock_pinned_apps.pop(idx)
            save_config(self.cfg)
            self.refresh_apps()

    def _move_pinned(self, idx: int, delta: int) -> None:
        ni = idx + delta
        pins = self.cfg.dock_pinned_apps
        if 0 <= idx < len(pins) and 0 <= ni < len(pins):
            pins[idx], pins[ni] = pins[ni], pins[idx]
            save_config(self.cfg)
            self.refresh_apps()

    def pick_and_pin_app(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Pin Application to Dock",
            "",
            "Applications & Shortcuts (*.exe *.lnk)",
        )
        if path:
            self._pin_app_path(path)

    def _get_pill_bg(self, w: int, h: int) -> QPixmap:
        tint_active = (
            self._theme.id in ("liquid_glass", "acrylic_frost")
            and self._media.active
            and self._media.is_playing
        )
        ac_rgb = self._media_accent.rgb() if tint_active else 0
        key = (w, h, self.cfg.dock_corner_radius, self._theme.id, self.cfg.dock_opacity, ac_rgb)
        if key == self._bg_cache_key and self._bg_cache_pix is not None:
            return self._bg_cache_pix

        scale = 4
        out_dpr = 2
        img = QImage(w * scale, h * scale, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        bp = QPainter(img)
        bp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bp.scale(float(scale), float(scale))

        rect = QRectF(2.0, 2.0, max(4.0, w - 4.0), max(4.0, h - 4.0))
        rad = min(float(self.cfg.dock_corner_radius), rect.height() / 2.0, rect.width() / 2.0)
        path = QPainterPath()
        path.addRoundedRect(rect, rad, rad)

        alpha_scale = max(0.30, min(1.0, self.cfg.dock_opacity / 100.0))
        base = self._theme.bg_rgba
        bot = self._theme.bg_secondary_rgba
        c_top = QColor(base[0], base[1], base[2], int(max(65, base[3]) * alpha_scale))
        c_bot = QColor(bot[0], bot[1], bot[2], int(max(75, bot[3]) * alpha_scale))

        if tint_active:
            ac = self._media_accent
            c_bot = QColor(
                int(c_bot.red() * 0.78 + ac.red() * 0.22),
                int(c_bot.green() * 0.78 + ac.green() * 0.22),
                int(c_bot.blue() * 0.78 + ac.blue() * 0.22),
                c_bot.alpha(),
            )

        grad = QLinearGradient(0, rect.top(), 0, rect.bottom())
        grad.setColorAt(0.0, c_top)
        grad.setColorAt(1.0, c_bot)
        bp.fillPath(path, QBrush(grad))

        b_col = QColor(15, 23, 42, 46) if self._theme.is_light else QColor(255, 255, 255, 58)
        bp.setPen(QPen(b_col, 1.25))
        bp.drawPath(path)
        bp.end()

        down = img.scaled(
            w * out_dpr,
            h * out_dpr,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        pix = QPixmap.fromImage(down)
        pix.setDevicePixelRatio(float(out_dpr))
        self._bg_cache_key = key
        self._bg_cache_pix = pix
        return pix

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        p.drawPixmap(0, 0, self._get_pill_bg(max(1, self.width()), max(1, self.height())))
        p.end()

    def shutdown(self) -> None:
        self._poll_timer.stop()
        self._clock_timer.stop()
        self.hide()


class DockCustomizerDialog(QDialog):
    """Interactive live customizer for Pixo's floating Taskbar Dock."""

    settings_changed = pyqtSignal()

    def __init__(self, cfg: NotchConfig, dock: DockWindow, on_taskbar_toggle: Callable[[bool], None], parent=None) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self._dock = dock
        self._on_taskbar_toggle = on_taskbar_toggle
        self.setWindowTitle("Pixo Dock Customizer")
        self.setFixedWidth(380)
        self.apply_theme(cfg.theme)
        self._build_ui()

    def apply_theme(self, theme_id: str) -> None:
        th = get_theme(theme_id)
        self.setStyleSheet(
            build_stylesheet(th)
            + f"QDialog {{ background: rgba({th.bg_rgba[0]},{th.bg_rgba[1]},{th.bg_rgba[2]},245); color: {th.text_primary}; }}"
        )

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        hdr = QLabel("Taskbar Dock Customizer")
        hdr.setObjectName("title")
        hdr.setStyleSheet("font-size: 13px; font-weight: 700;")
        lay.addWidget(hdr)

        grid = QGridLayout()
        grid.setSpacing(6)

        self._chk_enabled = QCheckBox("Enable Floating Taskbar Dock")
        self._chk_enabled.setChecked(self.cfg.dock_enabled)
        self._chk_enabled.stateChanged.connect(self._on_changed)
        grid.addWidget(self._chk_enabled, 0, 0, 1, 2)

        self._chk_autohide_tb = QCheckBox("Replace Windows taskbar (hide native taskbar)")
        self._chk_autohide_tb.setChecked(self.cfg.dock_auto_hide_taskbar)
        self._chk_autohide_tb.stateChanged.connect(self._on_tb_toggled)
        grid.addWidget(self._chk_autohide_tb, 1, 0, 1, 2)

        self._chk_hide_fs = QCheckBox("Auto-hide Dock in fullscreen / games")
        self._chk_hide_fs.setChecked(self.cfg.dock_hide_fullscreen)
        self._chk_hide_fs.stateChanged.connect(self._on_changed)
        grid.addWidget(self._chk_hide_fs, 2, 0, 1, 2)

        self._chk_zoom = QCheckBox("Hover icon magnification")
        self._chk_zoom.setChecked(self.cfg.dock_hover_zoom)
        self._chk_zoom.stateChanged.connect(self._on_changed)
        grid.addWidget(self._chk_zoom, 3, 0, 1, 2)

        grid.addWidget(QLabel("Position"), 4, 0)
        self._cmb_pos = QComboBox()
        for label, key in (("Bottom", "bottom"), ("Top", "top"), ("Left", "left"), ("Right", "right")):
            self._cmb_pos.addItem(label, key)
        idx = self._cmb_pos.findData(self.cfg.dock_position)
        if idx >= 0:
            self._cmb_pos.setCurrentIndex(idx)
        self._cmb_pos.currentIndexChanged.connect(self._on_changed)
        grid.addWidget(self._cmb_pos, 4, 1)

        def _add_slider(row: int, title: str, lo: int, hi: int, val: int, suffix: str) -> Tuple[QSlider, QLabel]:
            grid.addWidget(QLabel(title), row, 0)
            box = QHBoxLayout()
            sl = QSlider(Qt.Orientation.Horizontal)
            sl.setRange(lo, hi)
            sl.setValue(val)
            lbl = QLabel(f"{val}{suffix}")
            lbl.setFixedWidth(36)
            lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            sl.valueChanged.connect(lambda v, l=lbl, s=suffix: (l.setText(f"{v}{s}"), self._on_changed()))
            box.addWidget(sl, 1)
            box.addWidget(lbl)
            grid.addLayout(box, row, 1)
            return sl, lbl

        self._sl_icon, _ = _add_slider(5, "Icon Size", 20, 40, self.cfg.dock_icon_size, "px")
        self._sl_rad, _ = _add_slider(6, "Roundness", 0, 28, self.cfg.dock_corner_radius, "px")
        self._sl_margin, _ = _add_slider(7, "Edge Offset", 2, 32, self.cfg.dock_margin, "px")
        self._sl_spacing, _ = _add_slider(8, "Icon Spacing", 2, 16, self.cfg.dock_spacing, "px")
        self._sl_opacity, _ = _add_slider(9, "Opacity", 35, 100, self.cfg.dock_opacity, "%")

        lay.addLayout(grid)

        sec_hdr = QLabel("Visible Sections")
        sec_hdr.setObjectName("muted")
        sec_hdr.setStyleSheet("font-size: 10px; font-weight: 700; padding-top: 2px;")
        lay.addWidget(sec_hdr)

        sec_grid = QGridLayout()
        sec_grid.setSpacing(4)
        self._chk_start = QCheckBox("Start Button")
        self._chk_start.setChecked(self.cfg.dock_show_start)
        self._chk_apps = QCheckBox("App Icons")
        self._chk_apps.setChecked(self.cfg.dock_show_apps)
        self._chk_media = QCheckBox("Mini Media")
        self._chk_media.setChecked(self.cfg.dock_show_media)
        self._chk_tray = QCheckBox("Network && Vol")
        self._chk_tray.setChecked(self.cfg.dock_show_tray)
        self._chk_clock = QCheckBox("Clock && Date")
        self._chk_clock.setChecked(self.cfg.dock_show_clock)
        self._chk_bell = QCheckBox("Notif Bell")
        self._chk_bell.setChecked(self.cfg.dock_show_bell)
        for i, chk in enumerate(
            (self._chk_start, self._chk_apps, self._chk_media, self._chk_tray, self._chk_clock, self._chk_bell)
        ):
            chk.stateChanged.connect(self._on_changed)
            sec_grid.addWidget(chk, i // 3, i % 3)
        lay.addLayout(sec_grid)

        act_row = QHBoxLayout()
        b_pin = QPushButton("+ Pin App")
        b_pin.clicked.connect(self._dock.pick_and_pin_app)
        b_sync = QPushButton("Sync Windows Pins")
        b_sync.clicked.connect(self._reset_windows_pins)
        b_close = QPushButton("Done")
        b_close.setObjectName("accent")
        b_close.clicked.connect(self.accept)
        act_row.addWidget(b_pin)
        act_row.addWidget(b_sync)
        act_row.addStretch()
        act_row.addWidget(b_close)
        lay.addLayout(act_row)

    def _on_tb_toggled(self) -> None:
        on = self._chk_autohide_tb.isChecked()
        self.cfg.dock_auto_hide_taskbar = on
        save_config(self.cfg)
        self._on_taskbar_toggle(on)

    def _reset_windows_pins(self) -> None:
        self.cfg.dock_pinned_apps = discover_windows_pinned_apps()
        save_config(self.cfg)
        self._dock.refresh_apps()

    def _on_changed(self) -> None:
        self.cfg.dock_enabled = self._chk_enabled.isChecked()
        self.cfg.dock_hide_fullscreen = self._chk_hide_fs.isChecked()
        self.cfg.dock_hover_zoom = self._chk_zoom.isChecked()
        self.cfg.dock_position = self._cmb_pos.currentData() or "bottom"
        self.cfg.dock_icon_size = int(self._sl_icon.value())
        self.cfg.dock_corner_radius = int(self._sl_rad.value())
        self.cfg.dock_margin = int(self._sl_margin.value())
        self.cfg.dock_spacing = int(self._sl_spacing.value())
        self.cfg.dock_opacity = int(self._sl_opacity.value())
        self.cfg.dock_show_start = self._chk_start.isChecked()
        self.cfg.dock_show_apps = self._chk_apps.isChecked()
        self.cfg.dock_show_media = self._chk_media.isChecked()
        self.cfg.dock_show_tray = self._chk_tray.isChecked()
        self.cfg.dock_show_clock = self._chk_clock.isChecked()
        self.cfg.dock_show_bell = self._chk_bell.isChecked()
        save_config(self.cfg)
        self._dock.set_enabled(self.cfg.dock_enabled)
        self._dock._apply_visual_settings()
        self.settings_changed.emit()

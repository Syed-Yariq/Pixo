"""Main floating Dynamic Island / Notch window for Pixo."""

from __future__ import annotations

import atexit
import ctypes
import math
import os
import threading
import time
import zlib
from typing import List, Optional, Tuple

from PyQt6.QtCore import (
    QEasingCurve,
    QMimeData,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QUrl,
    QVariantAnimation,
    pyqtSignal,
)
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
    QRadialGradient,
)
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGraphicsOpacityEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from pixo.config import NotchConfig, save_config, set_startup_enabled
from pixo.services.ai_usage_service import AIUsageService, AIUsageSnapshot, fmt_tokens
from pixo.services.audio_viz import AudioSpectrumMonitor
from pixo.services.battery_service import PeripheralBattery, PeripheralBatteryMonitor
from pixo.services.capture_service import CaptureService
from pixo.services.device_test_service import DeviceTestService
from pixo.services.media_service import MediaInfo, MediaService
from pixo.services.notifications_service import (
    NotchNotification,
    NotificationsService,
    app_brand_color,
    open_notification_app,
)
from pixo.services.online_info import OnlineInfoService
from pixo.services.system_stats import (
    StatsWorker,
    SystemMonitor,
    SystemStats,
    get_brightness_pct,
    get_power_profile,
    set_brightness_pct,
    set_power_profile,
)
from pixo.services.wifi_share import WifiShareServer
from pixo.services.taskbar_service import WindowsTaskbarController
from pixo.ui.dock_window import DockCustomizerDialog, DockWindow
from pixo.ui.icons import draw_app_badge, draw_icon
from pixo.ui.pixel_pets import PET_LABELS, PixelPetWidget
from pixo.ui.themes import THEMES, build_stylesheet, get_theme
from pixo.ui.widgets import (
    CalendarCard,
    CircularArtProgress,
    CircularTimerRing,
    MicVuMeter,
    SlimVolumeBar,
    SpectrumWidget,
    ThinMetricLine,
    VerticalCapsuleSlider,
    WavySeekBar,
    extract_dominant_color,
    rounded_pixmap,
)
from pixo.utils.qr import render_qr_pixmap


def _fmt_time(sec: int) -> str:
    sec = max(0, int(sec))
    m, s = divmod(sec, 60)
    h, m = divmod(m, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def _fmt_size(path: str) -> str:
    try:
        sz = os.path.getsize(path)
    except OSError:
        return ""
    if sz < 1024:
        return f"{sz} B"
    if sz < 1024 * 1024:
        return f"{sz / 1024:.1f} KB"
    return f"{sz / (1024 * 1024):.1f} MB"


class _NavIconButton(QWidget):
    """Crisp icon tab button with active dot underneath."""

    clicked = pyqtSignal()

    def __init__(self, icon_kind: str, tooltip: str, parent=None) -> None:
        super().__init__(parent)
        self._kind = icon_kind
        self._active = False
        self._badge = False
        self._hovered = False
        self.setToolTip(tooltip)
        self.setFixedSize(28, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 1)
        lay.setSpacing(2)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._icon_lbl = QLabel()
        self._icon_lbl.setFixedSize(16, 16)
        self._icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self._icon_lbl, 0, Qt.AlignmentFlag.AlignCenter)

        self._dot = QLabel()
        self._dot.setFixedSize(3, 3)
        self._dot.setStyleSheet("border-radius: 1.5px; background: transparent;")
        lay.addWidget(self._dot, 0, Qt.AlignmentFlag.AlignCenter)

        self.refresh_colors("#94A3B8", "#F8FAFC")

    def set_active(self, active: bool, inactive_col: str, active_col: str) -> None:
        self._active = active
        self.refresh_colors(inactive_col, active_col)

    def set_badge(self, show: bool) -> None:
        self._badge = show
        self.update()

    def refresh_colors(self, inactive_col: str, active_col: str) -> None:
        col = active_col if self._active else inactive_col
        self._icon_lbl.setPixmap(draw_icon(self._kind, col, 16).pixmap(16, 16))
        self._dot.setStyleSheet(
            f"border-radius: 1.5px; background: {active_col if self._active else 'transparent'};"
        )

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

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._hovered or self._active:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 18 if self._active else 10))
            p.drawRoundedRect(1, 0, self.width() - 2, self.height() - 3, 7, 7)
        if self._badge:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#FB7185"))
            p.drawEllipse(self.width() - 8, 2, 4, 4)
        p.end()


class _ClickableCard(QFrame):
    clicked = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(
            event.position().toPoint()
        ):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class NotchWindow(QWidget):
    mic_toggled = pyqtSignal(bool)
    own_ram_updated = pyqtSignal(float)
    config_changed = pyqtSignal()
    _hw_controls_ready = pyqtSignal(object, str)

    MODE_HIDDEN = "hidden"
    MODE_COMPACT = "compact"
    MODE_TOAST = "toast"
    MODE_SLIM = "slim"
    MODE_EXPANDED = "expanded"

    TAB_MEDIA = 0
    TAB_NOTIF = 1
    TAB_SHELF = 2
    TAB_CLIP = 3
    TAB_WIDGETS = 4
    TAB_CONTROLS = 5
    TAB_CAPTURE = 6
    TAB_TEST = 7
    TAB_AI = 8
    TAB_VOLUME = 9
    TAB_BATTERY = 10
    TAB_SETTINGS = 11

    def __init__(self, cfg: NotchConfig, project_root) -> None:
        super().__init__()
        self.cfg = cfg
        self.project_root = project_root
        self._theme = get_theme(cfg.theme)

        self._mode = self.MODE_COMPACT
        self._current_tab = self.TAB_WIDGETS
        self._pinned = False
        self._manual_slim = False
        self._drag_hover = False
        self._hover_active = False
        self._click_through_active = False

        self._media = MediaInfo()
        self._batteries: List[PeripheralBattery] = []
        self._media_art_pix: Optional[QPixmap] = None
        self._media_art_card_pix: Optional[QPixmap] = None
        self._media_art_pill_pix: Optional[QPixmap] = None
        self._last_art_key = ""
        self._media_accent = QColor("#F5B041")
        self._bg_tint_strength = 0.0
        self._tint_target = -1.0
        self._wave_phase = 0.0

        self._stats = SystemStats()
        self._prev_mic_apps: set[str] = set()
        self._last_mic_scan = 0.0
        self._power_mode = "balanced"
        self._brightness_pct: Optional[int] = None

        self._timer_total_sec = 25 * 60
        self._timer_left_sec = 25 * 60
        self._timer_running = False

        self._clip_items: List[dict] = []
        self._ignore_next_clip = False
        self._test_devices_loaded = False
        self._vol_dev_loaded = False

        self._weather_temp = "--°"
        self._weather_desc = "Loading..."
        self._rec_elapsed = 0
        self._vol_hud_active = False
        self._toast_pill_active = False
        self._toast_progress = 1.0
        self._active_toast_item: Optional[NotchNotification] = None
        self._ai_snap = AIUsageSnapshot()

        # 120-FPS morph animation state
        self._animating = False
        self._anim_timer_active = False
        self._anim_t0 = 0.0
        self._anim_dur_s = 0.76
        self._anim_progress = 1.0
        self._anim_curve = QEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim_global_start = QRectF()
        self._anim_global_end = QRectF()
        self._anim_global_cur = QRectF()
        self._anim_r_start = 15.0
        self._anim_r_end = 20.0
        self._anim_r_cur = 15.0
        self._anim_from_snap: Optional[QPixmap] = None
        self._anim_to_snap: Optional[QPixmap] = None
        self._pill_bg_key: Optional[tuple] = None
        self._pill_bg_pix: Optional[QPixmap] = None

        # Services
        self._sys_mon = SystemMonitor()
        self._stats_worker: Optional[StatsWorker] = None
        self._own_ram_mb: float = 0.0
        self._media_svc = MediaService(self)
        self._battery_mon = PeripheralBatteryMonitor(interval_ms=15000, parent=self)
        self._audio_viz = AudioSpectrumMonitor(num_bars=10, parent=self)
        self._online = OnlineInfoService(self)
        self._notifs = NotificationsService(self)
        self._capture = CaptureService(self)
        self._dev_test = DeviceTestService(self)
        self._ai_svc = AIUsageService(self)
        self._wifi_share = WifiShareServer(
            get_files=lambda: list(self.cfg.shelf_files),
            on_file_uploaded=self._on_phone_upload,
        )
        self._taskbar_ctrl = WindowsTaskbarController()
        atexit.register(self._taskbar_ctrl.restore)
        self._dock = DockWindow(self.cfg)
        self._dock_customizer: Optional[DockCustomizerDialog] = None

        self._setup_window()
        self._build_ui()
        self._apply_perf_visibility()
        self._apply_theme()
        self._connect_signals()
        self._start_services()
        self._switch_tab(self.TAB_WIDGETS)
        self._stats.fullscreen_active = self._sys_mon.has_fullscreen_window(0)
        self._stats.game_fullscreen_active = self._sys_mon.is_foreground_fullscreen_game(0)
        if self.cfg.dock_enabled and self.cfg.dock_auto_hide_taskbar:
            self._taskbar_ctrl.set_autohide(True)
        self._sync_dock_state()
        self._sync_click_through()
        self._set_mode(self._rest_mode(), animate=False)

    # ---------------- Window & Painting ----------------

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._set_win32_click_through(self._click_through_active)

    def _should_lock_click_through(self) -> bool:
        return bool(
            self.cfg.game_click_through
            and self._stats.game_fullscreen_active
            and self._mode != self.MODE_EXPANDED
        )

    def _ensure_topmost(self) -> None:
        if os.name != "nt":
            return
        if not self.testAttribute(Qt.WidgetAttribute.WA_WState_Created) and not self.isVisible():
            return
        try:
            hwnd = int(self.winId())
            if not hwnd:
                return
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0002 | 0x0001 | 0x0010)
        except Exception:
            pass

    def _set_win32_click_through(self, enabled: bool) -> None:
        if os.name != "nt":
            return
        if not self.testAttribute(Qt.WidgetAttribute.WA_WState_Created) and not self.isVisible():
            return
        try:
            hwnd = int(self.winId())
            if not hwnd:
                return
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            GWL_EXSTYLE = -20
            WS_EX_TRANSPARENT = 0x00000020
            WS_EX_NOACTIVATE = 0x08000000
            SWP_NOMOVE = 0x0002
            SWP_NOSIZE = 0x0001
            SWP_NOZORDER = 0x0004
            SWP_NOACTIVATE = 0x0010
            SWP_FRAMECHANGED = 0x0020
            lock_flags = WS_EX_TRANSPARENT | WS_EX_NOACTIVATE
            style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            new_style = (style | lock_flags) if enabled else (style & ~lock_flags)
            if new_style != style:
                user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_style)
                z_insert = -1 if enabled else 0
                flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED
                if not enabled:
                    flags |= SWP_NOZORDER
                user32.SetWindowPos(hwnd, z_insert, 0, 0, 0, 0, flags)
            elif enabled:
                self._ensure_topmost()
        except Exception:
            pass

    def _sync_click_through(self) -> None:
        want = self._should_lock_click_through()
        if want == self._click_through_active:
            return
        self._click_through_active = want
        self._set_win32_click_through(want)

    def _setup_window(self) -> None:
        self.setWindowTitle("Pixo")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAcceptDrops(True)
        font = QFont("Segoe UI", 9, QFont.Weight.ExtraBold)
        font.setStyleStrategy(
            QFont.StyleStrategy.PreferAntialias | QFont.StyleStrategy.NoSubpixelAntialias
        )
        font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        self.setFont(font)
        if app := QApplication.instance():
            app.setFont(font)

        self._anim_timer = QTimer(self)
        self._anim_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._anim_timer.setInterval(8)
        self._anim_timer.timeout.connect(self._on_anim_tick)

        self._tint_anim = QVariantAnimation(self)
        self._tint_anim.setDuration(380)
        self._tint_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._tint_anim.valueChanged.connect(self._on_tint_step)

        self._wave_timer = QTimer(self)
        self._wave_timer.setInterval(33)
        self._wave_timer.timeout.connect(self._on_wave_tick)

        self._collapse_timer = QTimer(self)
        self._collapse_timer.setSingleShot(True)
        self._collapse_timer.timeout.connect(self._maybe_collapse)

        self._expand_delay_timer = QTimer(self)
        self._expand_delay_timer.setSingleShot(True)
        self._expand_delay_timer.timeout.connect(self._on_hover_expand)

        self._hover_watchdog = QTimer(self)
        self._hover_watchdog.setInterval(80)
        self._hover_watchdog.timeout.connect(self._check_cursor_outside)

        self._edge_sensor = QTimer(self)
        self._edge_sensor.setInterval(65)
        self._edge_sensor.timeout.connect(self._check_top_edge_hover)

        self._toast_clear_timer = QTimer(self)
        self._toast_clear_timer.setSingleShot(True)
        self._toast_clear_timer.timeout.connect(self._clear_toast_banner)

        self._toast_pill_timer = QTimer(self)
        self._toast_pill_timer.setSingleShot(True)
        self._toast_pill_timer.timeout.connect(self._hide_toast_pill)

        self._toast_prog_anim = QVariantAnimation(self)
        self._toast_prog_anim.setDuration(4500)
        self._toast_prog_anim.setStartValue(1.0)
        self._toast_prog_anim.setEndValue(0.0)
        self._toast_prog_anim.valueChanged.connect(self._on_toast_prog_step)

        self._vol_hud_timer = QTimer(self)
        self._vol_hud_timer.setSingleShot(True)
        self._vol_hud_timer.timeout.connect(self._hide_vol_hud)

    def _on_toast_prog_step(self, val) -> None:
        self._toast_progress = float(val)
        if self._mode == self.MODE_TOAST:
            self.update()

    def _on_tint_step(self, val) -> None:
        self._bg_tint_strength = float(val)
        self.update()

    def _on_wave_tick(self) -> None:
        if not (self._is_glass_theme() and self._media.active and self._media.is_playing and self._mode != self.MODE_HIDDEN):
            self._wave_timer.stop()
            return
        self._wave_phase = (self._wave_phase + 0.018) % (math.tau * 8.0)
        if not self._animating:
            self.update()

    def _sync_wave_timer(self) -> None:
        should_run = (
            self._is_glass_theme()
            and self._media.active
            and self._media.is_playing
            and self._mode != self.MODE_HIDDEN
        )
        if should_run:
            if not self._wave_timer.isActive():
                self._wave_timer.start()
        elif self._wave_timer.isActive():
            self._wave_timer.stop()

    def _glass_wave_color(self) -> QColor:
        """Return a deeper, richer version of the extracted album accent for glass waves."""
        h, s, v, _ = self._media_accent.getHsvF()
        h = max(0.0, h)
        s = max(0.36, min(0.84, s))
        if self._theme.is_light:
            v = max(0.24, min(0.56, v * 0.78))
        else:
            v = max(0.18, min(0.46, v * 0.68))
        return QColor.fromHsvF(h, s, v, 1.0)

    def _draw_glass_waves(self, p: QPainter, rect: QRectF, strength: float) -> None:
        """Paint smooth full-resolution antialiased wave contours with feathered borders."""
        p.setPen(Qt.PenStyle.NoPen)
        col = self._glass_wave_color()
        r, g, b = col.red(), col.green(), col.blue()
        dark = not self._theme.is_light
        ph = self._wave_phase
        x0, y0, w, h = rect.left(), rect.top(), rect.width(), rect.height()
        bot_y = rect.bottom()

        waves = [
            # (base_frac, amp1_frac, amp2_frac, f1, f2, phase_off, peak_alpha, bot_alpha)
            (0.44, 0.065, 0.030, 1.15, 1.9, ph, 26 if dark else 16, 42 if dark else 26),
            (0.58, 0.055, 0.028, 1.45, 2.2, -ph * 1.25 + 1.8, 30 if dark else 18, 48 if dark else 30),
        ]
        offsets = (-0.11, -0.075, -0.045, -0.02, 0.01, 0.045, 0.085)
        steps = 24

        for base_f, a1_f, a2_f, f1, f2, p_off, top_a, bot_a in waves:
            base_y = y0 + h * base_f
            a1 = max(2.0, h * a1_f)
            a2 = max(1.0, h * a2_f)
            for off_idx, off_f in enumerate(offsets):
                dy = h * off_f
                weight = (0.45 + 0.55 * (off_idx / max(1, len(offsets) - 1))) * strength
                path = QPainterPath()
                path.moveTo(x0, bot_y)
                for s_i in range(steps + 1):
                    nx = s_i / steps
                    x = x0 + nx * w
                    ang = nx * math.tau
                    y = (
                        base_y
                        + dy
                        + a1 * math.sin(ang * f1 + p_off)
                        + a2 * math.cos(ang * f2 - p_off * 0.7)
                    )
                    path.lineTo(x, y)
                path.lineTo(x0 + w, bot_y)
                path.closeSubpath()

                grad = QLinearGradient(0.0, max(y0, base_y + dy - a1 - a2), 0.0, bot_y)
                grad.setColorAt(0.0, QColor(r, g, b, 0))
                grad.setColorAt(0.28, QColor(r, g, b, int(top_a * weight)))
                grad.setColorAt(1.0, QColor(r, g, b, int(bot_a * weight)))
                p.fillPath(path, QBrush(grad))

    def _is_glass_theme(self) -> bool:
        return self._theme.id in ("liquid_glass", "acrylic_frost")

    @staticmethod
    def _blend_rgba(
        base: Tuple[int, int, int, int], tint: QColor, ratio: float
    ) -> QColor:
        k = max(0.0, min(1.0, ratio))
        r = int(base[0] * (1.0 - k) + tint.red() * k)
        g = int(base[1] * (1.0 - k) + tint.green() * k)
        b = int(base[2] * (1.0 - k) + tint.blue() * k)
        return QColor(r, g, b, base[3])

    def _update_tint_target(self) -> None:
        has_art = self._media.active and self._media_art_pix is not None
        if self._is_glass_theme() and self._media.active:
            if self._media.is_playing:
                want = 1.0 if (self._mode == self.MODE_EXPANDED and self._current_tab == self.TAB_MEDIA) else 0.85
            elif has_art:
                want = 0.35
            else:
                want = 0.0
        elif (
            has_art
            and self._mode == self.MODE_EXPANDED
            and self._current_tab == self.TAB_MEDIA
        ):
            want = 1.0
        else:
            want = 0.0
        self._sync_wave_timer()
        if abs(want - self._tint_target) < 0.001:
            return
        self._tint_target = want
        self._tint_anim.stop()
        self._tint_anim.setStartValue(self._bg_tint_strength)
        self._tint_anim.setEndValue(want)
        self._tint_anim.start()

    def _get_notch_pill_bg(self, w: int, h: int, radius: float, drag_hover: bool) -> QPixmap:
        key = (w, h, round(radius, 2), self._theme.id, drag_hover)
        if key == self._pill_bg_key and self._pill_bg_pix is not None:
            return self._pill_bg_pix
        scale = 4
        out_dpr = 2
        img = QImage(w * scale, h * scale, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        bp = QPainter(img)
        bp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bp.scale(float(scale), float(scale))
        rect = QRectF(2.0, 2.0, max(4.0, w - 4.0), max(4.0, h - 4.0))
        path = QPainterPath()
        path.addRoundedRect(rect.x(), rect.y(), rect.width(), rect.height(), radius, radius)
        grad = QLinearGradient(0, rect.top(), 0, rect.bottom())
        grad.setColorAt(0.0, QColor(*self._theme.bg_rgba))
        grad.setColorAt(1.0, QColor(*self._theme.bg_secondary_rgba))
        bp.fillPath(path, QBrush(grad))
        if drag_hover:
            pen = QPen(QColor(self._theme.accent), 2.0)
        else:
            br, bg, bb, ba = self._theme.border_rgba
            pen = QPen(QColor(br, bg, bb, ba), 1.25)
        bp.setPen(pen)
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
        self._pill_bg_key = key
        self._pill_bg_pix = pix
        return pix

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        if self._animating:
            local = self._anim_global_cur.translated(-self.x(), -self.y())
            rect = local.adjusted(2.0, 2.0, -2.0, -2.0)
            radius = max(3.0, min(self._anim_r_cur, rect.height() / 2.0))
        elif self._mode == self.MODE_HIDDEN:
            rect = QRectF(self.rect().adjusted(1, 0, -1, -1))
            path = QPainterPath()
            path.addRoundedRect(rect.x(), rect.y(), rect.width(), rect.height(), 3.0, 3.0)
            p.setBrush(QColor(8, 9, 12, 215))
            p.setPen(QPen(QColor(255, 255, 255, 34), 1.0))
            p.drawPath(path)
            p.end()
            return
        else:
            dot_pad = self._dot_reserve()
            pill_w = max(8, self.width() - 2 * dot_pad)
            rect = QRectF(dot_pad + 2, 2, max(4, pill_w - 4), max(4, self.height() - 4))
            radius = self._pill_radius(self._mode, rect.height())

        t = self._bg_tint_strength
        glass_tint = t > 0.01 and self._is_glass_theme()

        # Steady-state non-wave pills use 4x->2x supersampled MSAA background for zero corner pixelation
        if not self._animating and not glass_tint and not (self._media_art_pix is not None and self._mode == self.MODE_EXPANDED and self._current_tab == self.TAB_MEDIA and t > 0.01):
            dot_pad = self._dot_reserve()
            bg_w = max(1, self.width() - 2 * dot_pad)
            p.drawPixmap(dot_pad, 0, self._get_notch_pill_bg(bg_w, max(1, self.height()), radius, self._drag_hover))
            if self._mode == self.MODE_TOAST and self._toast_progress > 0.01:
                pw = max(0.0, (rect.width() - 36.0) * self._toast_progress)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(self._theme.accent))
                p.drawRoundedRect(QRectF(rect.x() + 18.0, rect.bottom() - 4.0, pw, 2.2), 1.1, 1.1)
            self._paint_external_mic_dot(p)
            p.end()
            return

        path = QPainterPath()
        path.addRoundedRect(
            rect.x(),
            rect.y(),
            rect.width(),
            rect.height(),
            radius,
            radius,
        )

        grad = QLinearGradient(0, rect.top(), 0, rect.bottom())
        if glass_tint:
            wave_col = self._glass_wave_color()
            mid_mix = (0.06 if self._theme.is_light else 0.10) * t
            bot_mix = (0.22 if self._theme.is_light else 0.34) * t
            grad.setColorAt(0.0, QColor(*self._theme.bg_rgba))
            grad.setColorAt(0.45, self._blend_rgba(self._theme.bg_rgba, wave_col, mid_mix))
            grad.setColorAt(1.0, self._blend_rgba(self._theme.bg_secondary_rgba, wave_col, bot_mix))
        else:
            grad.setColorAt(0.0, QColor(*self._theme.bg_rgba))
            grad.setColorAt(1.0, QColor(*self._theme.bg_secondary_rgba))

        p.setBrush(QBrush(grad))
        if self._drag_hover:
            pen = QPen(QColor(self._theme.accent), 2.0)
        elif glass_tint:
            rim_col = self._blend_rgba(self._theme.border_rgba, self._glass_wave_color(), 0.48 * t)
            pen = QPen(rim_col, 1.15)
        else:
            br, bg, bb, ba = self._theme.border_rgba
            pen = QPen(QColor(br, bg, bb, ba), 1.15)
        p.setPen(pen)
        p.drawPath(path)

        # Soft-bordered liquid glass wave + diffused cover glow
        if glass_tint:
            p.save()
            p.setClipPath(path)
            cx = rect.left() + rect.width() * 0.24
            cy = rect.top() + rect.height() * 0.48
            rad = rect.width() * 0.68
            rg = QRadialGradient(QPointF(cx, cy), rad)
            gcol = self._glass_wave_color()
            c0 = QColor(gcol)
            c0.setAlpha(int((55 if self._theme.is_light else 95) * t))
            c1 = QColor(gcol)
            c1.setAlpha(int((18 if self._theme.is_light else 32) * t))
            c2 = QColor(0, 0, 0, 0)
            rg.setColorAt(0.0, c0)
            rg.setColorAt(0.55, c1)
            rg.setColorAt(1.0, c2)
            p.fillRect(rect, rg)
            self._draw_glass_waves(p, rect, min(1.0, t))
            p.restore()
        elif t > 0.01 and not self._theme.is_light:
            p.save()
            p.setClipPath(path)
            cx = rect.left() + rect.width() * 0.24
            cy = rect.top() + rect.height() * 0.54
            rad = rect.width() * 0.72
            rg = QRadialGradient(QPointF(cx, cy), rad)
            c0 = QColor(self._media_accent)
            c0.setAlpha(int(142 * t))
            c1 = QColor(self._media_accent)
            c1.setAlpha(int(56 * t))
            c2 = QColor(0, 0, 0, 0)
            rg.setColorAt(0.0, c0)
            rg.setColorAt(0.48, c1)
            rg.setColorAt(1.0, c2)
            p.fillRect(rect, rg)
            p.restore()

        # Crossfade cached snapshots inside clipped rounded pill during 120-FPS morph
        if self._animating:
            p.save()
            p.setClipPath(path)
            prog = self._anim_progress
            if self._anim_from_snap is not None and not self._anim_from_snap.isNull() and prog < 0.42:
                op = max(0.0, 1.0 - (prog / 0.42))
                p.setOpacity(op)
                fx = rect.center().x() - self._anim_from_snap.width() / 2.0
                fy = rect.top() + max(0.0, (min(rect.height(), float(self._anim_from_snap.height())) - self._anim_from_snap.height()) / 2.0)
                p.drawPixmap(QPointF(fx, fy), self._anim_from_snap)
            if self._anim_to_snap is not None and not self._anim_to_snap.isNull() and prog > 0.25:
                op = min(1.0, (prog - 0.25) / 0.55)
                p.setOpacity(op)
                tx = rect.center().x() - self._anim_to_snap.width() / 2.0
                ty = rect.top() + 3.0
                p.drawPixmap(QPointF(tx, ty), self._anim_to_snap)
            p.restore()

        if not self._theme.is_light:
            p.setPen(QPen(QColor(255, 255, 255, 18), 1.0))
            p.drawLine(
                int(rect.left() + radius),
                int(rect.top() + 1),
                int(rect.right() - radius),
                int(rect.top() + 1),
            )

        # Bottom countdown bar on Notification Toast Pill
        if not self._animating and self._mode == self.MODE_TOAST and self._toast_progress > 0.0:
            p.save()
            p.setClipPath(path)
            bar_w = max(8.0, (rect.width() - 48.0) * self._toast_progress)
            bx = rect.left() + (rect.width() - bar_w) / 2.0
            by = rect.bottom() - 3.0
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 45))
            p.drawRoundedRect(int(rect.left() + 24), int(by), int(rect.width() - 48), 2, 1, 1)
            p.setBrush(QColor(255, 255, 255, 130))
            p.drawRoundedRect(int(bx), int(by), int(bar_w), 2, 1, 1)
            p.restore()
        self._paint_external_mic_dot(p)
        p.end()

    def _mic_dot_color(self) -> Optional[QColor]:
        if self._stats.mic_muted:
            return QColor("#FB7185")
        if self._stats.mic_active_apps:
            return QColor("#F59E0B")
        return None

    def _dot_reserve(self) -> int:
        return 14 if self._mode == self.MODE_COMPACT else 0

    def _paint_external_mic_dot(self, p: QPainter) -> None:
        if self._animating or self._mode != self.MODE_COMPACT:
            return
        col = self._mic_dot_color()
        if col is None:
            return
        cx = self.width() - 7.0
        cy = self.height() / 2.0
        p.save()
        p.setPen(QPen(QColor(0, 0, 0, 95), 1.0))
        p.setBrush(col)
        p.drawEllipse(QPointF(cx, cy), 3.6, 3.6)
        p.restore()

    # ---------------- UI Construction ----------------

    def _build_ui(self) -> None:
        self._root = QVBoxLayout(self)
        self._root.setContentsMargins(8, 3, 8, 5)
        self._root.setSpacing(0)

        # 1. Compact Pill Widget (Idle -> ONLY Cat + Time)
        self._compact_w = QWidget()
        c_lay = QHBoxLayout(self._compact_w)
        c_lay.setContentsMargins(6, 0, 6, 0)
        c_lay.setSpacing(6)

        self._pill_dot = QLabel()
        self._pill_dot.setFixedSize(6, 6)
        self._pill_dot.setVisible(False)
        c_lay.addWidget(self._pill_dot)

        self._pill_pet = PixelPetWidget(self.cfg.pet, px_size=18)
        c_lay.addWidget(self._pill_pet)

        self._pill_art = CircularArtProgress(size=24)
        self._pill_art.setVisible(False)
        c_lay.addWidget(self._pill_art)

        self._pill_title = QLabel("12:00")
        self._pill_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._pill_title.setStyleSheet("font-family: 'Segoe UI', sans-serif; font-weight: 800; font-size: 11px;")
        c_lay.addWidget(self._pill_title, 1)

        self._pill_rec_lbl = QLabel("")
        self._pill_rec_lbl.setVisible(False)
        self._pill_rec_lbl.setStyleSheet(
            "font-size: 10px; font-weight: 700; color: #FFFFFF; background: #E11D48; padding: 1px 6px; border-radius: 6px;"
        )
        c_lay.addWidget(self._pill_rec_lbl)

        self._pill_spec = SpectrumWidget(num_bars=5, compact=True)
        self._pill_spec.setVisible(False)
        c_lay.addWidget(self._pill_spec)

        self._pill_vol_bar = SlimVolumeBar(50, height_px=14, bar_h=4.0)
        self._pill_vol_bar.setFixedWidth(74)
        self._pill_vol_bar.setVisible(False)
        self._pill_vol_bar.value_changed.connect(self._on_media_vol_changed)
        self._pill_vol_pct = QLabel("50%")
        self._pill_vol_pct.setStyleSheet("font-size: 10px; font-weight: 700;")
        self._pill_vol_pct.setVisible(False)
        c_lay.addWidget(self._pill_vol_bar)
        c_lay.addWidget(self._pill_vol_pct)

        self._pill_batt = QLabel("")
        self._pill_batt.setVisible(False)
        self._pill_batt.setStyleSheet(
            "font-family: 'Segoe UI', sans-serif; font-size: 10px; font-weight: 800; padding: 0 2px;"
        )
        c_lay.addWidget(self._pill_batt)

        self._root.addWidget(self._compact_w)

        # 2. Customizable Performance Overlay Strip (MODE_SLIM)
        self._slim_w = QWidget()
        self._slim_w.setVisible(False)
        s_lay = QHBoxLayout(self._slim_w)
        s_lay.setContentsMargins(4, 0, 4, 0)
        s_lay.setSpacing(6)

        self._slim_cpu = QLabel("CPU --%")
        self._slim_ram = QLabel("RAM --%")
        self._slim_gpu = QLabel("GPU --%")
        self._slim_fps = QLabel("FPS -- · --ms")
        self._slim_cpu_temp = QLabel("CPU --°C")
        self._slim_gpu_temp = QLabel("GPU --°C")
        self._slim_clock = QLabel("12:00")
        self._slim_empty = QLabel("PERF")
        for lbl in (
            self._slim_cpu,
            self._slim_ram,
            self._slim_gpu,
            self._slim_fps,
            self._slim_cpu_temp,
            self._slim_gpu_temp,
            self._slim_clock,
            self._slim_empty,
        ):
            lbl.setStyleSheet("font-family: 'Segoe UI', sans-serif; font-size: 10px; font-weight: 800;")
        s_lay.addStretch(1)
        s_lay.addWidget(self._slim_cpu)
        s_lay.addWidget(self._slim_ram)
        s_lay.addWidget(self._slim_gpu)
        s_lay.addWidget(self._slim_fps)
        s_lay.addWidget(self._slim_cpu_temp)
        s_lay.addWidget(self._slim_gpu_temp)
        s_lay.addWidget(self._slim_empty)
        s_lay.addWidget(self._slim_clock)
        s_lay.addStretch(1)
        self._root.addWidget(self._slim_w)

        # 2b. Notification Toast Pill Widget (Image 2 style)
        self._toast_pill_w = QWidget()
        self._toast_pill_w.setVisible(False)
        self._toast_pill_w.setCursor(Qt.CursorShape.PointingHandCursor)
        tp_lay = QHBoxLayout(self._toast_pill_w)
        tp_lay.setContentsMargins(10, 4, 10, 6)
        tp_lay.setSpacing(10)

        self._tp_badge = QLabel("W")
        self._tp_badge.setFixedSize(28, 28)
        self._tp_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._tp_badge.setStyleSheet(
            "background: #22C55E; color: #FFFFFF; border-radius: 9px; font-size: 13px; font-weight: 800;"
        )
        tp_lay.addWidget(self._tp_badge)

        tp_mid = QVBoxLayout()
        tp_mid.setSpacing(1)
        tp_mid.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self._tp_title = QLabel("Notification")
        self._tp_title.setStyleSheet("font-size: 12px; font-weight: 700; color: #F8FAFC;")
        self._tp_body = QLabel("")
        self._tp_body.setObjectName("muted")
        self._tp_body.setStyleSheet("font-size: 10px;")
        tp_mid.addWidget(self._tp_title)
        tp_mid.addWidget(self._tp_body)
        tp_lay.addLayout(tp_mid, 1)

        tp_dots = QVBoxLayout()
        tp_dots.setSpacing(3)
        tp_dots.setAlignment(Qt.AlignmentFlag.AlignCenter)
        d_top = QLabel()
        d_top.setFixedSize(3, 8)
        d_top.setStyleSheet("background: #F8FAFC; border-radius: 1.5px;")
        d_bot = QLabel()
        d_bot.setFixedSize(3, 3)
        d_bot.setStyleSheet("background: rgba(148,163,184,0.55); border-radius: 1.5px;")
        tp_dots.addWidget(d_top)
        tp_dots.addWidget(d_bot)
        tp_lay.addLayout(tp_dots)

        self._root.addWidget(self._toast_pill_w)

        # 3. Expanded Hub Widget (fixed per-mode size prevents layout reflow stutter)
        self._exp_w = QWidget()
        self._exp_w.setFixedSize(self.cfg.expanded_width - 16, self.cfg.expanded_height - 8)
        self._exp_w.setVisible(False)
        e_lay = QVBoxLayout(self._exp_w)
        e_lay.setContentsMargins(4, 2, 4, 3)
        e_lay.setSpacing(4)

        # Clean Icon Navigation Header
        nav = QHBoxLayout()
        nav.setContentsMargins(6, 0, 6, 0)
        nav.setSpacing(1)

        self._hdr_dot = QLabel()
        self._hdr_dot.setFixedSize(6, 6)
        self._hdr_dot.setStyleSheet("border-radius: 3px; background: #F59E0B;")
        nav.addWidget(self._hdr_dot)
        nav.addSpacing(3)
        self._hdr_pet = PixelPetWidget(self.cfg.pet, px_size=15)
        nav.addWidget(self._hdr_pet)

        nav.addStretch()

        tab_specs = [
            ("media", "Now Playing"),
            ("bell", "Notifications"),
            ("shelf", "File Shelf & Phone QR"),
            ("clipboard", "Clipboard"),
            ("widgets", "Widgets"),
            ("controls", "Quick Controls"),
            ("capture", "Capture & Record"),
            ("test", "Mic, Audio & Camera Test"),
            ("ai", "AI Usage (Claude / Codex / Gemini)"),
            ("volume", "Volume Mixer"),
            ("battery", "Peripheral Batteries"),
        ]
        self._nav_btns: List[_NavIconButton] = []
        for idx, (kind, tip) in enumerate(tab_specs):
            b = _NavIconButton(kind, tip)
            b.clicked.connect(lambda i=idx: self._switch_tab(i))
            nav.addWidget(b)
            self._nav_btns.append(b)

        sep = QFrame()
        sep.setFixedSize(1, 12)
        sep.setStyleSheet("background: rgba(148, 163, 184, 0.28); margin: 0 2px;")
        nav.addWidget(sep)

        b_set = _NavIconButton("settings", "Settings")
        b_set.clicked.connect(lambda: self._switch_tab(self.TAB_SETTINGS))
        nav.addWidget(b_set)
        self._nav_btns.append(b_set)

        nav.addStretch()

        self._btn_pin = QPushButton("Pin")
        self._btn_pin.setFixedHeight(20)
        self._btn_pin.setStyleSheet("font-size: 9px; padding: 1px 6px; border-radius: 6px;")
        self._btn_pin.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_pin.clicked.connect(self._toggle_pin)
        nav.addWidget(self._btn_pin)

        e_lay.addLayout(nav)

        # Compact Toast Banner
        self._toast_banner = _ClickableCard()
        self._toast_banner.clicked.connect(self._on_toast_banner_clicked)
        self._toast_banner.setVisible(False)
        self._toast_banner.setStyleSheet(
            "background: rgba(255,255,255,0.08); border: 1px solid rgba(255,255,255,0.12); border-radius: 9px;"
        )
        tb_lay = QHBoxLayout(self._toast_banner)
        tb_lay.setContentsMargins(8, 3, 8, 3)
        self._toast_lbl = QLabel("")
        self._toast_lbl.setStyleSheet("font-size: 10px; font-weight: 600;")
        tb_lay.addWidget(self._toast_lbl)
        e_lay.addWidget(self._toast_banner)

        # Stacked Tab Pages
        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_media_tab())       # 0
        self._stack.addWidget(self._build_notif_tab())       # 1
        self._stack.addWidget(self._build_shelf_tab())       # 2
        self._stack.addWidget(self._build_clipboard_tab())   # 3
        self._stack.addWidget(self._build_widgets_tab())     # 4
        self._stack.addWidget(self._build_controls_tab())    # 5
        self._stack.addWidget(self._build_capture_tab())     # 6
        self._stack.addWidget(self._build_test_tab())        # 7
        self._stack.addWidget(self._build_ai_tab())          # 8
        self._stack.addWidget(self._build_volume_tab())      # 9
        self._stack.addWidget(self._build_battery_tab())     # 10
        self._stack.addWidget(self._build_settings_tab())    # 11
        e_lay.addWidget(self._stack, 1)

        self._root.addWidget(self._exp_w)

    # ---------------- Tab 0: Album-Adaptive Media Player ----------------

    def _build_media_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 2, 8, 2)
        lay.setSpacing(6)

        # Top row: Art (+ source badge) | Title & Artist | Prev/Play/Next
        top = QHBoxLayout()
        top.setSpacing(11)

        art_wrap = QWidget()
        art_wrap.setFixedSize(62, 62)
        self._m_art = QLabel("♪", art_wrap)
        self._m_art.setGeometry(0, 0, 58, 58)
        self._m_art.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._m_art.setStyleSheet(
            "background: rgba(255,255,255,0.10); border-radius: 14px; font-size: 24px;"
        )
        self._m_app_badge = QLabel(art_wrap)
        self._m_app_badge.setGeometry(39, 39, 22, 22)
        self._m_app_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._m_app_badge.setStyleSheet("background: transparent; border: none; padding: 0;")
        self._m_app_badge.setVisible(False)
        top.addWidget(art_wrap)

        meta = QVBoxLayout()
        meta.setSpacing(2)
        meta.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self._m_title = QLabel("Nothing Playing")
        self._m_title.setStyleSheet("font-size: 14px; font-weight: 700;")
        self._m_artist = QLabel("Play music in Spotify or browser")
        self._m_artist.setObjectName("muted")
        self._m_artist.setStyleSheet("font-size: 11px; font-weight: 700;")
        meta.addWidget(self._m_title)
        meta.addWidget(self._m_artist)
        top.addLayout(meta, 1)

        ctrls = QHBoxLayout()
        ctrls.setSpacing(4)
        self._btn_prev = QPushButton()
        self._btn_play = QPushButton()
        self._btn_next = QPushButton()
        for b in (self._btn_prev, self._btn_play, self._btn_next):
            b.setFixedSize(30, 30)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet("background: transparent; border: none; border-radius: 15px;")
        self._btn_prev.setIcon(draw_icon("prev", "#E2E8F0", 20))
        self._btn_prev.setIconSize(QSize(20, 20))
        self._btn_play.setIcon(draw_icon("play", "#FFFFFF", 22))
        self._btn_play.setIconSize(QSize(22, 22))
        self._btn_next.setIcon(draw_icon("next", "#E2E8F0", 20))
        self._btn_next.setIconSize(QSize(20, 20))
        self._btn_prev.clicked.connect(self._media_svc.prev_track)
        self._btn_play.clicked.connect(self._media_svc.play_pause)
        self._btn_next.clicked.connect(self._media_svc.next_track)
        ctrls.addWidget(self._btn_prev)
        ctrls.addWidget(self._btn_play)
        ctrls.addWidget(self._btn_next)
        top.addLayout(ctrls)
        lay.addLayout(top)

        # Wavy Seekbar
        self._m_seek = WavySeekBar()
        self._m_seek.seek_requested.connect(self._media_svc.seek)
        lay.addWidget(self._m_seek)

        # Bottom row: Elapsed | Speaker button + SlimVolumeBar | Remaining
        bot = QHBoxLayout()
        bot.setSpacing(8)
        self._m_pos = QLabel("0:00")
        self._m_pos.setObjectName("muted")
        self._m_pos.setStyleSheet("font-size: 10px; font-weight: 600;")

        self._btn_m_vol = QPushButton()
        self._btn_m_vol.setFixedSize(22, 20)
        self._btn_m_vol.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_m_vol.setToolTip("Open Volume Mixer")
        self._btn_m_vol.setStyleSheet("background: transparent; border: none; padding: 0;")
        self._btn_m_vol.setIcon(draw_icon("volume", "#CBD5E1", 15))
        self._btn_m_vol.setIconSize(QSize(15, 15))
        self._btn_m_vol.clicked.connect(lambda: self._switch_tab(self.TAB_VOLUME))

        self._m_vol_bar = SlimVolumeBar(50, height_px=16, bar_h=4.5)
        self._m_vol_bar.setFixedWidth(104)
        self._m_vol_bar.value_changed.connect(self._on_media_vol_changed)

        self._m_dur = QLabel("-0:00")
        self._m_dur.setObjectName("muted")
        self._m_dur.setStyleSheet("font-size: 10px; font-weight: 600;")

        bot.addWidget(self._m_pos)
        bot.addStretch()
        bot.addWidget(self._btn_m_vol)
        bot.addWidget(self._m_vol_bar)
        bot.addStretch()
        bot.addWidget(self._m_dur)
        lay.addLayout(bot)

        # Hidden compact spectrum reference (compact pill uses _pill_spec)
        self._m_spec = SpectrumWidget(num_bars=10, compact=False)
        self._m_spec.setVisible(False)
        return w

    # ---------------- Tab 1: Notifications (Image 3 Style) ----------------

    def _build_notif_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(2, 1, 2, 1)
        lay.setSpacing(5)

        bar = QHBoxLayout()
        lbl = QLabel("Notifications")
        lbl.setStyleSheet("font-size: 12px; font-weight: 700;")
        self._btn_dnd = QPushButton("DND: Off")
        self._btn_dnd.setFixedHeight(22)
        self._btn_dnd.setStyleSheet("font-size: 10px; padding: 2px 8px;")
        self._btn_dnd.clicked.connect(self._toggle_dnd)
        btn_clr = QPushButton("Clear")
        btn_clr.setFixedHeight(22)
        btn_clr.setStyleSheet("font-size: 10px; padding: 2px 8px;")
        btn_clr.clicked.connect(self._notifs.clear_all)
        bar.addWidget(lbl)
        bar.addStretch()
        bar.addWidget(self._btn_dnd)
        bar.addWidget(btn_clr)
        lay.addLayout(bar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self._notif_host = QWidget()
        self._notif_lay = QVBoxLayout(self._notif_host)
        self._notif_lay.setContentsMargins(0, 0, 3, 0)
        self._notif_lay.setSpacing(5)
        self._notif_lay.addStretch()
        scroll.setWidget(self._notif_host)
        lay.addWidget(scroll, 1)

        self._refresh_notifications_ui()
        return w

    # ---------------- Tab 2: File Shelf & QR ----------------

    def _build_shelf_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(2, 1, 2, 1)
        lay.setSpacing(5)

        top = QHBoxLayout()
        top.setSpacing(5)
        btn_add = QPushButton("+ Add")
        btn_add.setFixedHeight(22)
        btn_add.clicked.connect(self._pick_shelf_files)
        btn_clear = QPushButton("Clear")
        btn_clear.setFixedHeight(22)
        btn_clear.clicked.connect(self._clear_shelf)
        self._btn_qr = QPushButton("Phone QR")
        self._btn_qr.setObjectName("accent")
        self._btn_qr.setFixedHeight(22)
        self._btn_qr.clicked.connect(self._toggle_wifi_qr)
        top.addWidget(btn_add)
        top.addWidget(btn_clear)
        top.addStretch()
        top.addWidget(self._btn_qr)
        lay.addLayout(top)

        self._shelf_stack = QStackedWidget()

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self._shelf_list_host = QWidget()
        self._shelf_list_lay = QVBoxLayout(self._shelf_list_host)
        self._shelf_list_lay.setContentsMargins(0, 0, 3, 0)
        self._shelf_list_lay.setSpacing(4)
        self._shelf_list_lay.addStretch()
        scroll.setWidget(self._shelf_list_host)
        self._shelf_stack.addWidget(scroll)

        qr_card = QFrame()
        qr_card.setObjectName("card")
        ql = QHBoxLayout(qr_card)
        ql.setContentsMargins(10, 8, 10, 8)
        ql.setSpacing(10)

        self._qr_img = QLabel()
        self._qr_img.setFixedSize(124, 124)
        self._qr_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._qr_img.setStyleSheet("background: #FFFFFF; border-radius: 8px; padding: 3px;")
        ql.addWidget(self._qr_img)

        qinfo = QVBoxLayout()
        qinfo.setSpacing(4)
        qtitle = QLabel("Phone Wi-Fi Transfer")
        qtitle.setObjectName("title")
        qdesc = QLabel("Scan on same Wi-Fi to send/receive files.")
        qdesc.setObjectName("muted")
        qdesc.setWordWrap(True)
        qdesc.setStyleSheet("font-size: 11px;")
        self._qr_url_lbl = QLabel("")
        self._qr_url_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._qr_url_lbl.setStyleSheet("font-size: 10px;")
        btn_back = QPushButton("Back")
        btn_back.setFixedHeight(22)
        btn_back.clicked.connect(lambda: self._shelf_stack.setCurrentIndex(0))
        qinfo.addWidget(qtitle)
        qinfo.addWidget(qdesc)
        qinfo.addWidget(self._qr_url_lbl)
        qinfo.addStretch()
        qinfo.addWidget(btn_back)
        ql.addLayout(qinfo, 1)
        self._shelf_stack.addWidget(qr_card)

        lay.addWidget(self._shelf_stack, 1)
        self._refresh_shelf_ui()
        return w

    # ---------------- Tab 3: Clipboard ----------------

    def _build_clipboard_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(2, 1, 2, 1)
        lay.setSpacing(5)

        top = QHBoxLayout()
        top.setSpacing(5)
        self._clip_search = QLineEdit()
        self._clip_search.setFixedHeight(24)
        self._clip_search.setPlaceholderText("Search clipboard...")
        self._clip_search.textChanged.connect(lambda _: self._refresh_clipboard_ui())
        btn_clr = QPushButton("Clear")
        btn_clr.setFixedHeight(24)
        btn_clr.clicked.connect(self._clear_clipboard_history)
        top.addWidget(self._clip_search, 1)
        top.addWidget(btn_clr)
        lay.addLayout(top)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self._clip_host = QWidget()
        self._clip_lay = QVBoxLayout(self._clip_host)
        self._clip_lay.setContentsMargins(0, 0, 3, 0)
        self._clip_lay.setSpacing(4)
        self._clip_lay.addStretch()
        scroll.setWidget(self._clip_host)
        lay.addWidget(scroll, 1)
        self._refresh_clipboard_ui()
        return w

    # ---------------- Tab 4: Widgets Dashboard (Compact Bento 2x2) ----------------

    def _build_widgets_tab(self) -> QWidget:
        w = QWidget()
        grid = QGridLayout(w)
        grid.setContentsMargins(2, 1, 2, 1)
        grid.setSpacing(6)

        self._cal_card = CalendarCard()
        grid.addWidget(self._cal_card, 0, 0)

        tcard = QFrame()
        tcard.setObjectName("card")
        tl = QHBoxLayout(tcard)
        tl.setContentsMargins(9, 6, 9, 6)
        tl.setSpacing(8)

        self._timer_ring = CircularTimerRing()
        tl.addWidget(self._timer_ring)

        tr = QVBoxLayout()
        tr.setSpacing(2)
        lbl_ft = QLabel("Focus timer")
        lbl_ft.setStyleSheet("font-size: 11px; font-weight: 700;")
        self._lbl_ft_sub = QLabel("25 min")
        self._lbl_ft_sub.setObjectName("muted")
        self._lbl_ft_sub.setStyleSheet("font-size: 10px;")

        tbtns = QHBoxLayout()
        tbtns.setSpacing(4)
        self._btn_timer_play = QPushButton("▶")
        self._btn_timer_play.setFixedSize(22, 22)
        self._btn_timer_play.setStyleSheet(
            "background: #F8FAFC; color: #0F172A; border-radius: 11px; font-weight: 700; font-size: 10px; padding: 0;"
        )
        self._btn_timer_play.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_timer_play.clicked.connect(self._toggle_focus_timer)

        btn_minus = QPushButton("−")
        btn_minus.setFixedSize(22, 22)
        btn_minus.setStyleSheet("border-radius: 11px; padding: 0; font-size: 11px;")
        btn_minus.clicked.connect(lambda: self._adjust_focus_minutes(-5))

        btn_plus = QPushButton("+")
        btn_plus.setFixedSize(22, 22)
        btn_plus.setStyleSheet("border-radius: 11px; padding: 0; font-size: 11px;")
        btn_plus.clicked.connect(lambda: self._adjust_focus_minutes(5))

        tbtns.addWidget(self._btn_timer_play)
        tbtns.addWidget(btn_minus)
        tbtns.addWidget(btn_plus)
        tbtns.addStretch()

        tr.addWidget(lbl_ft)
        tr.addWidget(self._lbl_ft_sub)
        tr.addLayout(tbtns)
        tl.addLayout(tr, 1)
        grid.addWidget(tcard, 0, 1)

        wcard = QFrame()
        wcard.setObjectName("card")
        wl = QVBoxLayout(wcard)
        wl.setContentsMargins(10, 6, 10, 6)
        wl.setSpacing(4)

        wtop = QHBoxLayout()
        self._w_temp_lbl = QLabel("--°")
        self._w_temp_lbl.setStyleSheet("font-size: 22px; font-weight: 700;")
        self._w_glyph = QLabel("☀")
        self._w_glyph.setStyleSheet("font-size: 18px;")
        wtop.addWidget(self._w_temp_lbl)
        wtop.addStretch()
        wtop.addWidget(self._w_glyph)
        wl.addLayout(wtop)

        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet("background: rgba(148, 163, 184, 0.22);")
        wl.addWidget(line)

        self._w_desc_lbl = QLabel("Fetching weather...")
        self._w_desc_lbl.setObjectName("muted")
        self._w_desc_lbl.setStyleSheet("font-size: 10px;")
        wl.addWidget(self._w_desc_lbl)
        grid.addWidget(wcard, 1, 0)

        scard = QFrame()
        scard.setObjectName("card")
        sl = QVBoxLayout(scard)
        sl.setContentsMargins(9, 6, 9, 6)
        sl.setSpacing(2)

        self._line_cpu = ThinMetricLine("CPU", "#F8FAFC")
        self._line_dsk = ThinMetricLine("DISK", "#C084FC")
        self._line_ram = ThinMetricLine("RAM", "#F59E0B")
        self._lbl_net_row = QLabel("↓ 0 KB/s   ↑ 0 KB/s")
        self._lbl_net_row.setObjectName("muted")
        self._lbl_net_row.setStyleSheet("font-size: 10px; font-weight: 600;")

        sl.addWidget(self._line_cpu)
        sl.addWidget(self._line_dsk)
        sl.addWidget(self._line_ram)
        sl.addWidget(self._lbl_net_row)
        grid.addWidget(scard, 1, 1)

        grid.setRowStretch(0, 1)
        grid.setRowStretch(1, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        return w

    # ---------------- Tab 5: Quick Controls (Compact Bento) ----------------

    def _build_controls_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(2, 1, 2, 1)
        lay.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(6)

        self._cap_bright = VerticalCapsuleSlider("☀", 75)
        self._cap_bright.value_changed.connect(self._on_brightness_changed)
        self._cap_vol = VerticalCapsuleSlider("🔊", 60)
        self._cap_vol.value_changed.connect(self._sys_mon.set_master_volume)
        top.addWidget(self._cap_bright)
        top.addWidget(self._cap_vol)

        tgrid = QGridLayout()
        tgrid.setSpacing(5)

        self._tile_mic = self._make_tile("Mic (All)", "Active", self.toggle_mic_mute)
        self._tile_spk = self._make_tile("Sound", "On", self._toggle_spk_mute)
        self._tile_dnd = self._make_tile("Focus", "Off", self._toggle_dnd)
        self._tile_slim = self._make_tile("Perf Overlay", "Off", self.toggle_slim_mode)
        self._tile_theme = self._make_tile("Theme", self._theme.name, self._cycle_theme)
        self._tile_mic_apps = self._make_tile("Mic Apps", "0 active", lambda: self._switch_tab(self.TAB_TEST))

        tgrid.addWidget(self._tile_mic, 0, 0)
        tgrid.addWidget(self._tile_spk, 0, 1)
        tgrid.addWidget(self._tile_dnd, 0, 2)
        tgrid.addWidget(self._tile_slim, 1, 0)
        tgrid.addWidget(self._tile_theme, 1, 1)
        tgrid.addWidget(self._tile_mic_apps, 1, 2)

        top.addLayout(tgrid, 1)
        lay.addLayout(top, 1)

        pbar = QFrame()
        pbar.setObjectName("card")
        pbar.setFixedHeight(30)
        pl = QHBoxLayout(pbar)
        pl.setContentsMargins(3, 3, 3, 3)
        pl.setSpacing(3)
        self._pwr_btns: dict[str, QPushButton] = {}
        for key, label in (("battery", "Battery"), ("balanced", "Balanced"), ("performance", "Performance")):
            b = QPushButton(label)
            b.setFixedHeight(24)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, m=key: self._on_power_mode_clicked(m))
            pl.addWidget(b, 1)
            self._pwr_btns[key] = b
        lay.addWidget(pbar)
        self._refresh_power_buttons()
        return w

    def _make_tile(self, title: str, sub: str, on_click) -> QPushButton:
        b = QPushButton(f"{title}\n{sub}")
        b.setObjectName("tileBtn")
        b.setFixedHeight(51)
        b.setStyleSheet("font-size: 10px; padding: 5px 8px;")
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(on_click)
        return b

    # ---------------- Tab 6: Capture ----------------

    def _build_capture_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(2, 1, 2, 1)
        lay.setSpacing(6)

        row = QHBoxLayout()
        row.setSpacing(5)

        b_snip = self._make_tile("✂ Snip", "Area Select", self._do_snip)
        b_shot = self._make_tile("🖼 Shot", "Full + Copy", self._do_fullscreen_shot)
        self._btn_rec_tile = self._make_tile("⏺ Record", "MP4 20fps", self._do_toggle_record)
        b_color = self._make_tile("🎨 Color", "Grab #HEX", self._do_color_pick)

        for b in (b_snip, b_shot, self._btn_rec_tile, b_color):
            b.setFixedHeight(48)
            row.addWidget(b, 1)
        lay.addLayout(row)

        ncard = QFrame()
        ncard.setObjectName("card")
        nl = QVBoxLayout(ncard)
        nl.setContentsMargins(8, 6, 8, 6)
        nl.setSpacing(3)
        nh = QLabel("Quick Scratchpad")
        nh.setObjectName("muted")
        nh.setStyleSheet("font-size: 10px; font-weight: 700;")
        self._notes_edit = QTextEdit()
        self._notes_edit.setPlaceholderText("Quick notes...")
        self._notes_edit.setPlainText(self.cfg.notes)
        self._notes_edit.textChanged.connect(self._on_notes_changed)
        nl.addWidget(nh)
        nl.addWidget(self._notes_edit, 1)
        lay.addWidget(ncard, 1)
        return w

    # ---------------- Tab 7: Device Test + Apps Using Mic ----------------

    def _build_test_tab(self) -> QWidget:
        w = QWidget()
        root = QHBoxLayout(w)
        root.setContentsMargins(2, 1, 2, 1)
        root.setSpacing(6)

        left = QVBoxLayout()
        left.setSpacing(5)

        acard = QFrame()
        acard.setObjectName("card")
        al = QVBoxLayout(acard)
        al.setContentsMargins(8, 5, 8, 5)
        al.setSpacing(4)
        ah = QHBoxLayout()
        at = QLabel("Audio & Mic")
        at.setStyleSheet("font-size: 11px; font-weight: 700;")
        self._test_status_lbl = QLabel("Ready")
        self._test_status_lbl.setObjectName("muted")
        self._test_status_lbl.setStyleSheet("font-size: 9px;")
        ah.addWidget(at)
        ah.addStretch()
        ah.addWidget(self._test_status_lbl)
        al.addLayout(ah)

        srow = QHBoxLayout()
        srow.setSpacing(4)
        for ch, lbl in (("left", "L"), ("right", "R"), ("stereo", "Stereo")):
            b = QPushButton(lbl)
            b.setFixedHeight(21)
            b.setStyleSheet("font-size: 10px; padding: 1px 6px;")
            b.clicked.connect(lambda _=False, c=ch: self._dev_test.play_speaker_test(c))
            srow.addWidget(b)
        self._btn_test_mic_mute = QPushButton("Mute Mics")
        self._btn_test_mic_mute.setFixedHeight(21)
        self._btn_test_mic_mute.setStyleSheet("font-size: 10px; padding: 1px 6px;")
        self._btn_test_mic_mute.clicked.connect(self.toggle_mic_mute)
        srow.addWidget(self._btn_test_mic_mute, 1)
        al.addLayout(srow)

        mrow = QHBoxLayout()
        mrow.setSpacing(4)
        self._cmb_mic_dev = QComboBox()
        self._cmb_mic_dev.setFixedHeight(21)
        self._cmb_mic_dev.setStyleSheet("font-size: 10px;")
        self._cmb_mic_dev.currentIndexChanged.connect(self._on_mic_test_device_changed)
        self._btn_mic_echo = QPushButton("3s Echo")
        self._btn_mic_echo.setFixedHeight(21)
        self._btn_mic_echo.setObjectName("accent")
        self._btn_mic_echo.setStyleSheet("font-size: 10px; padding: 1px 6px;")
        self._btn_mic_echo.clicked.connect(self._on_mic_echo_clicked)
        mrow.addWidget(self._cmb_mic_dev, 1)
        mrow.addWidget(self._btn_mic_echo)
        al.addLayout(mrow)

        self._mic_vu = MicVuMeter()
        al.addWidget(self._mic_vu)
        left.addWidget(acard)

        ccard = QFrame()
        ccard.setObjectName("card")
        cl = QHBoxLayout(ccard)
        cl.setContentsMargins(8, 5, 8, 5)
        cl.setSpacing(7)

        self._cam_preview = QLabel("Cam Off")
        self._cam_preview.setFixedSize(88, 56)
        self._cam_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._cam_preview.setStyleSheet(
            "background: rgba(0,0,0,0.45); border-radius: 7px; font-size: 10px; color: #94A3B8;"
        )
        cl.addWidget(self._cam_preview)

        cr = QVBoxLayout()
        cr.setSpacing(3)
        self._cmb_cam_dev = QComboBox()
        self._cmb_cam_dev.setFixedHeight(21)
        self._cmb_cam_dev.setStyleSheet("font-size: 10px;")
        self._cam_status_lbl = QLabel("Click Start Cam")
        self._cam_status_lbl.setObjectName("muted")
        self._cam_status_lbl.setStyleSheet("font-size: 9px;")

        cbtns = QHBoxLayout()
        cbtns.setSpacing(4)
        self._btn_cam_toggle = QPushButton("Start Cam")
        self._btn_cam_toggle.setFixedHeight(21)
        self._btn_cam_toggle.setStyleSheet("font-size: 10px;")
        self._btn_cam_toggle.clicked.connect(self._toggle_camera_test)
        btn_cam_ref = QPushButton("↻")
        btn_cam_ref.setFixedSize(22, 21)
        btn_cam_ref.clicked.connect(self._refresh_test_devices)
        cbtns.addWidget(self._btn_cam_toggle, 1)
        cbtns.addWidget(btn_cam_ref)

        cr.addWidget(self._cmb_cam_dev)
        cr.addWidget(self._cam_status_lbl)
        cr.addLayout(cbtns)
        cl.addLayout(cr, 1)
        left.addWidget(ccard, 1)

        root.addLayout(left, 3)

        # Right column: Apps Using Mic Menu
        rcard = QFrame()
        rcard.setObjectName("card")
        rl = QVBoxLayout(rcard)
        rl.setContentsMargins(8, 6, 8, 6)
        rl.setSpacing(4)

        rh = QHBoxLayout()
        rt = QLabel("Apps Using Mic")
        rt.setStyleSheet("font-size: 11px; font-weight: 700;")
        b_ref = QPushButton("↻")
        b_ref.setFixedSize(21, 20)
        b_ref.clicked.connect(self._refresh_mic_apps_ui)
        rh.addWidget(rt, 1)
        rh.addWidget(b_ref)
        rl.addLayout(rh)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self._mic_apps_host = QWidget()
        self._mic_apps_lay = QVBoxLayout(self._mic_apps_host)
        self._mic_apps_lay.setContentsMargins(0, 0, 2, 0)
        self._mic_apps_lay.setSpacing(3)
        self._mic_apps_lay.addStretch()
        scroll.setWidget(self._mic_apps_host)
        rl.addWidget(scroll, 1)

        root.addWidget(rcard, 2)
        self._refresh_mic_apps_ui()
        return w

    # ---------------- Tab 8: AI Usage Panel (Claude / Codex / Gemini / Ollama) ----------------

    def _build_ai_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(2, 1, 2, 1)
        lay.setSpacing(5)

        top = QHBoxLayout()
        lbl = QLabel("AI Usage")
        lbl.setStyleSheet("font-size: 12px; font-weight: 700;")
        self._ai_updated_lbl = QLabel("Scanning...")
        self._ai_updated_lbl.setObjectName("muted")
        self._ai_updated_lbl.setStyleSheet("font-size: 10px;")
        b_ref = QPushButton("↻ Refresh")
        b_ref.setFixedHeight(21)
        b_ref.setStyleSheet("font-size: 10px; padding: 1px 7px;")
        b_ref.clicked.connect(self._ai_svc.refresh_async)
        top.addWidget(lbl)
        top.addWidget(self._ai_updated_lbl)
        top.addStretch()
        top.addWidget(b_ref)
        lay.addLayout(top)

        # Primary Card: Claude Usage
        ccard = QFrame()
        ccard.setObjectName("card")
        cl = QVBoxLayout(ccard)
        cl.setContentsMargins(10, 7, 10, 7)
        cl.setSpacing(4)

        ch = QHBoxLayout()
        ct = QLabel("Claude")
        ct.setStyleSheet("font-size: 12px; font-weight: 700; color: #F59E0B;")
        self._ai_claude_model = QLabel("Local logs")
        self._ai_claude_model.setObjectName("muted")
        self._ai_claude_model.setStyleSheet("font-size: 10px;")
        self._ai_claude_cost = QLabel("$0.00 est")
        self._ai_claude_cost.setStyleSheet("font-size: 10px; font-weight: 700;")
        ch.addWidget(ct)
        ch.addWidget(self._ai_claude_model)
        ch.addStretch()
        ch.addWidget(self._ai_claude_cost)
        cl.addLayout(ch)

        self._ai_claude_line = ThinMetricLine("TODAY", "#F59E0B")
        cl.addWidget(self._ai_claude_line)

        self._ai_claude_sub = QLabel("0 tokens today · 0 tokens (7d) · 0 sessions")
        self._ai_claude_sub.setObjectName("muted")
        self._ai_claude_sub.setStyleSheet("font-size: 10px;")
        cl.addWidget(self._ai_claude_sub)
        lay.addWidget(ccard)

        # Secondary Row: Codex & Gemini / Ollama
        brow = QHBoxLayout()
        brow.setSpacing(6)

        xc = QFrame()
        xc.setObjectName("card")
        xl = QVBoxLayout(xc)
        xl.setContentsMargins(9, 6, 9, 6)
        xl.setSpacing(2)
        xt = QLabel("Codex CLI")
        xt.setStyleSheet("font-size: 11px; font-weight: 700; color: #34D399;")
        self._ai_codex_val = QLabel("0 tokens")
        self._ai_codex_val.setStyleSheet("font-size: 12px; font-weight: 700;")
        self._ai_codex_sub = QLabel("Not detected")
        self._ai_codex_sub.setObjectName("muted")
        self._ai_codex_sub.setStyleSheet("font-size: 10px;")
        xl.addWidget(xt)
        xl.addWidget(self._ai_codex_val)
        xl.addWidget(self._ai_codex_sub)

        gc = QFrame()
        gc.setObjectName("card")
        gl = QVBoxLayout(gc)
        gl.setContentsMargins(9, 6, 9, 6)
        gl.setSpacing(2)
        gt = QLabel("Gemini & Ollama")
        gt.setStyleSheet("font-size: 11px; font-weight: 700; color: #38BDF8;")
        self._ai_gem_val = QLabel("0 active")
        self._ai_gem_val.setStyleSheet("font-size: 12px; font-weight: 700;")
        self._ai_gem_sub = QLabel("Ollama: idle")
        self._ai_gem_sub.setObjectName("muted")
        self._ai_gem_sub.setStyleSheet("font-size: 10px;")
        gl.addWidget(gt)
        gl.addWidget(self._ai_gem_val)
        gl.addWidget(self._ai_gem_sub)

        brow.addWidget(xc, 1)
        brow.addWidget(gc, 1)
        lay.addLayout(brow, 1)
        return w

    # ---------------- Tab 9: Volume Menu & App Mixer ----------------

    def _build_volume_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(2, 1, 2, 1)
        lay.setSpacing(5)

        # Master Output Card
        mcard = QFrame()
        mcard.setObjectName("card")
        ml = QVBoxLayout(mcard)
        ml.setContentsMargins(9, 6, 9, 6)
        ml.setSpacing(4)

        mh = QHBoxLayout()
        mh.setSpacing(6)
        self._vol_dev_lbl = QLabel("Default Speakers")
        self._vol_dev_lbl.setStyleSheet("font-size: 11px; font-weight: 700;")
        self._vol_master_pct = QLabel("50%")
        self._vol_master_pct.setStyleSheet("font-size: 11px; font-weight: 700;")
        self._btn_vol_mute = QPushButton("Mute")
        self._btn_vol_mute.setFixedHeight(20)
        self._btn_vol_mute.setStyleSheet("font-size: 10px; padding: 1px 8px;")
        self._btn_vol_mute.clicked.connect(self._toggle_spk_mute)
        mh.addWidget(self._vol_dev_lbl, 1)
        mh.addWidget(self._vol_master_pct)
        mh.addWidget(self._btn_vol_mute)
        ml.addLayout(mh)

        self._vol_master_bar = SlimVolumeBar(50, height_px=14, bar_h=5.0)
        self._vol_master_bar.value_changed.connect(self._on_media_vol_changed)
        ml.addWidget(self._vol_master_bar)

        prow = QHBoxLayout()
        prow.setSpacing(4)
        for pct in (25, 50, 75, 100):
            pb = QPushButton(f"{pct}%")
            pb.setFixedHeight(19)
            pb.setStyleSheet("font-size: 9px; padding: 1px 6px;")
            pb.clicked.connect(lambda _=False, v=pct: self._on_media_vol_changed(v))
            prow.addWidget(pb)
        prow.addStretch()
        b_ref = QPushButton("↻ Mixer")
        b_ref.setFixedHeight(19)
        b_ref.setStyleSheet("font-size: 9px; padding: 1px 7px;")
        b_ref.clicked.connect(self._refresh_volume_mixer)
        prow.addWidget(b_ref)
        ml.addLayout(prow)
        lay.addWidget(mcard)

        # Per-App Volume Mixer Scroll List
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self._mixer_host = QWidget()
        self._mixer_lay = QVBoxLayout(self._mixer_host)
        self._mixer_lay.setContentsMargins(0, 0, 3, 0)
        self._mixer_lay.setSpacing(4)
        self._mixer_lay.addStretch()
        scroll.setWidget(self._mixer_host)
        lay.addWidget(scroll, 1)
        return w

    # ---------------- Tab 10: Wireless Peripheral Batteries ----------------

    def _build_battery_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(2, 1, 2, 1)
        lay.setSpacing(5)

        top = QHBoxLayout()
        top.setSpacing(6)
        lbl = QLabel("Wireless Peripherals")
        lbl.setStyleSheet("font-size: 11px; font-weight: 800;")
        self._batt_count_lbl = QLabel("0 connected")
        self._batt_count_lbl.setObjectName("muted")
        self._batt_count_lbl.setStyleSheet("font-size: 10px;")
        btn_ref = QPushButton("Refresh")
        btn_ref.setFixedHeight(20)
        btn_ref.setStyleSheet("font-size: 10px; padding: 1px 8px;")
        btn_ref.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_ref.clicked.connect(self._battery_mon.refresh_now)
        top.addWidget(lbl)
        top.addWidget(self._batt_count_lbl, 1)
        top.addWidget(btn_ref)
        lay.addLayout(top)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self._batt_host = QWidget()
        self._batt_lay = QVBoxLayout(self._batt_host)
        self._batt_lay.setContentsMargins(0, 0, 3, 0)
        self._batt_lay.setSpacing(4)
        self._batt_lay.addStretch()
        scroll.setWidget(self._batt_host)
        lay.addWidget(scroll, 1)
        self._refresh_battery_tab()
        return w

    # ---------------- Tab 11: Settings ----------------

    def _build_settings_tab(self) -> QWidget:
        w = QWidget()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        form = QGridLayout(inner)
        form.setContentsMargins(4, 2, 6, 2)
        form.setSpacing(5)

        form.addWidget(QLabel("Theme"), 0, 0)
        self._cmb_theme = QComboBox()
        for tid, th in THEMES.items():
            self._cmb_theme.addItem(th.name, tid)
        idx = self._cmb_theme.findData(self.cfg.theme)
        if idx >= 0:
            self._cmb_theme.setCurrentIndex(idx)
        self._cmb_theme.currentIndexChanged.connect(self._on_theme_changed)
        form.addWidget(self._cmb_theme, 0, 1)

        form.addWidget(QLabel("Companion"), 1, 0)
        self._cmb_pet = QComboBox()
        for pid, pname in PET_LABELS.items():
            self._cmb_pet.addItem(pname, pid)
        pidx = self._cmb_pet.findData(self.cfg.pet)
        if pidx >= 0:
            self._cmb_pet.setCurrentIndex(pidx)
        self._cmb_pet.currentIndexChanged.connect(self._on_pet_changed)
        form.addWidget(self._cmb_pet, 1, 1)

        form.addWidget(QLabel("Monitor"), 2, 0)
        pos_row = QHBoxLayout()
        self._cmb_mon = QComboBox()
        for i, scr in enumerate(QGuiApplication.screens()):
            g = scr.geometry()
            self._cmb_mon.addItem(f"Display {i + 1} ({g.width()}x{g.height()})", i)
        if 0 <= self.cfg.monitor_index < self._cmb_mon.count():
            self._cmb_mon.setCurrentIndex(self.cfg.monitor_index)
        self._cmb_mon.currentIndexChanged.connect(self._on_pos_changed)
        self._spn_offset = QSpinBox()
        self._spn_offset.setRange(0, 30)
        self._spn_offset.setSuffix(" px")
        self._spn_offset.setValue(self.cfg.top_offset)
        self._spn_offset.valueChanged.connect(self._on_pos_changed)
        pos_row.addWidget(self._cmb_mon, 1)
        self._cmb_notch_pos = QComboBox()
        for label, key in (("Top", "top"), ("Bottom", "bottom"), ("Left", "left"), ("Right", "right")):
            self._cmb_notch_pos.addItem(label, key)
        np_idx = self._cmb_notch_pos.findData(getattr(self.cfg, "notch_position", "top"))
        if np_idx >= 0:
            self._cmb_notch_pos.setCurrentIndex(np_idx)
        self._cmb_notch_pos.currentIndexChanged.connect(self._on_pos_changed)
        pos_row.addWidget(self._cmb_notch_pos)
        pos_row.addWidget(self._spn_offset)
        form.addLayout(pos_row, 2, 1)

        form.addWidget(QLabel("Weather City"), 3, 0)
        city_row = QHBoxLayout()
        self._edt_city = QLineEdit(self.cfg.weather_city)
        self._edt_city.setPlaceholderText("Auto via IP")
        b_city = QPushButton("Apply")
        b_city.clicked.connect(self._on_city_apply)
        city_row.addWidget(self._edt_city, 1)
        city_row.addWidget(b_city)
        form.addLayout(city_row, 3, 1)

        form.addWidget(QLabel("Claude Daily Goal"), 4, 0)
        self._spn_ai_goal = QSpinBox()
        self._spn_ai_goal.setRange(50000, 10000000)
        self._spn_ai_goal.setSingleStep(50000)
        self._spn_ai_goal.setSuffix(" tok")
        self._spn_ai_goal.setValue(self.cfg.ai_daily_token_limit)
        self._spn_ai_goal.valueChanged.connect(self._on_ai_goal_changed)
        form.addWidget(self._spn_ai_goal, 4, 1)

        self._chk_autohide = QCheckBox("Auto-hide to top lip when an app is fullscreen")
        self._chk_autohide.setChecked(self.cfg.auto_hide_idle)
        self._chk_autohide.stateChanged.connect(self._on_toggles_changed)
        form.addWidget(self._chk_autohide, 5, 0, 1, 2)

        self._chk_gaming = QCheckBox("Auto Performance Overlay in fullscreen games")
        self._chk_gaming.setChecked(self.cfg.auto_gaming_strip)
        self._chk_gaming.stateChanged.connect(self._on_toggles_changed)
        form.addWidget(self._chk_gaming, 6, 0, 1, 2)

        self._chk_game_lock = QCheckBox("Click-through lock in fullscreen windowed games")
        self._chk_game_lock.setChecked(self.cfg.game_click_through)
        self._chk_game_lock.stateChanged.connect(self._on_toggles_changed)
        form.addWidget(self._chk_game_lock, 7, 0, 1, 2)

        perf_hdr = QLabel("Performance Overlay Metrics")
        perf_hdr.setObjectName("muted")
        perf_hdr.setStyleSheet("font-size: 10px; font-weight: 700; padding-top: 2px;")
        form.addWidget(perf_hdr, 8, 0, 1, 2)

        perf_grid = QGridLayout()
        perf_grid.setContentsMargins(0, 0, 0, 2)
        perf_grid.setHorizontalSpacing(8)
        perf_grid.setVerticalSpacing(2)

        self._chk_perf_cpu = QCheckBox("CPU %")
        self._chk_perf_cpu.setChecked(self.cfg.perf_show_cpu)
        self._chk_perf_ram = QCheckBox("RAM %")
        self._chk_perf_ram.setChecked(self.cfg.perf_show_ram)
        self._chk_perf_gpu = QCheckBox("GPU %")
        self._chk_perf_gpu.setChecked(self.cfg.perf_show_gpu)
        self._chk_perf_fps = QCheckBox("FPS / ms")
        self._chk_perf_fps.setChecked(self.cfg.perf_show_fps)
        self._chk_perf_cput = QCheckBox("CPU °C")
        self._chk_perf_cput.setChecked(self.cfg.perf_show_cpu_temp)
        self._chk_perf_gput = QCheckBox("GPU °C")
        self._chk_perf_gput.setChecked(self.cfg.perf_show_gpu_temp)
        self._chk_perf_clock = QCheckBox("Clock")
        self._chk_perf_clock.setChecked(self.cfg.perf_show_clock)

        for col_idx, chk in enumerate(
            (
                self._chk_perf_cpu,
                self._chk_perf_ram,
                self._chk_perf_gpu,
                self._chk_perf_fps,
                self._chk_perf_cput,
                self._chk_perf_gput,
                self._chk_perf_clock,
            )
        ):
            chk.stateChanged.connect(self._on_toggles_changed)
            perf_grid.addWidget(chk, col_idx // 4, col_idx % 4)
        form.addLayout(perf_grid, 9, 0, 1, 2)

        self._chk_viz = QCheckBox("Live WASAPI audio visualizer bars")
        self._chk_viz.setChecked(self.cfg.enable_audio_visualizer)
        self._chk_viz.stateChanged.connect(self._on_toggles_changed)
        form.addWidget(self._chk_viz, 10, 0, 1, 2)

        dock_hdr = QLabel("Floating Taskbar Dock")
        dock_hdr.setObjectName("muted")
        dock_hdr.setStyleSheet("font-size: 10px; font-weight: 700; padding-top: 2px;")
        form.addWidget(dock_hdr, 11, 0, 1, 2)

        dock_row = QHBoxLayout()
        dock_row.setSpacing(6)
        self._chk_dock_enabled = QCheckBox("Show Dock")
        self._chk_dock_enabled.setChecked(self.cfg.dock_enabled)
        self._chk_dock_enabled.stateChanged.connect(self._on_dock_toggles_changed)
        self._chk_dock_tb = QCheckBox("Hide Win Taskbar")
        self._chk_dock_tb.setChecked(self.cfg.dock_auto_hide_taskbar)
        self._chk_dock_tb.stateChanged.connect(self._on_dock_toggles_changed)
        btn_dock_cfg = QPushButton("Customize...")
        btn_dock_cfg.setObjectName("accent")
        btn_dock_cfg.clicked.connect(self.open_dock_customizer)
        dock_row.addWidget(self._chk_dock_enabled)
        dock_row.addWidget(self._chk_dock_tb)
        dock_row.addStretch()
        dock_row.addWidget(btn_dock_cfg)
        form.addLayout(dock_row, 12, 0, 1, 2)

        self._chk_startup = QCheckBox("Launch Pixo when Windows starts")
        self._chk_startup.setChecked(self.cfg.launch_at_startup)
        self._chk_startup.toggled.connect(self._on_startup_toggled)
        form.addWidget(self._chk_startup, 13, 0, 1, 2)

        self._lbl_own_ram = QLabel("Pixo RAM: -- MB (Task Manager: pythonw.exe)")
        self._lbl_own_ram.setObjectName("muted")
        self._lbl_own_ram.setStyleSheet("font-size: 10px; padding-top: 2px;")
        form.addWidget(self._lbl_own_ram, 14, 0, 1, 2)

        scroll.setWidget(inner)
        outer = QVBoxLayout(w)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        return w

    # ---------------- Signal Wiring & Services ----------------

    def _connect_signals(self) -> None:
        self._media_svc.media_updated.connect(self._on_media_updated)
        self._battery_mon.batteries_updated.connect(self._on_batteries_updated)
        self._audio_viz.levels_updated.connect(self._on_audio_levels)
        self._online.weather_updated.connect(self._on_weather_updated)

        self._notifs.notifications_changed.connect(self._refresh_notifications_ui)
        self._notifs.toast_pushed.connect(self._on_toast_pushed)

        self._capture.screenshot_saved.connect(self._on_capture_saved)
        self._capture.screenshot_image.connect(self._on_screenshot_image)
        self._capture.recording_started.connect(self._on_rec_started)
        self._capture.recording_tick.connect(self._on_rec_tick)
        self._capture.recording_saved.connect(self._on_recording_saved)
        self._capture.color_picked.connect(self._on_color_picked)
        self._capture.error_occurred.connect(lambda m: self._notifs.push("Capture", m))

        self._dev_test.mic_level_updated.connect(self._mic_vu.set_level)
        self._dev_test.test_status.connect(self._test_status_lbl.setText)
        self._dev_test.camera_frame.connect(self._on_camera_frame)
        self._dev_test.camera_status.connect(self._cam_status_lbl.setText)

        self._ai_svc.usage_updated.connect(self._on_ai_usage_updated)
        self._hw_controls_ready.connect(self._on_hw_controls_ready)

        cb = QApplication.clipboard()
        if cb is not None:
            cb.dataChanged.connect(self._on_clipboard_changed)

        self._dock.open_tab_requested.connect(self._open_from_dock)
        self._dock.open_customizer_requested.connect(self.open_dock_customizer)
        self._dock.media_play_pause_requested.connect(self._media_svc.play_pause)
        self._dock.volume_step_requested.connect(self._step_master_volume)
        self._dock.volume_mute_requested.connect(self._toggle_spk_mute)
        self._dock.tray_overflow_requested.connect(self._on_dock_tray_overflow)

    def _start_services(self) -> None:
        self._media_svc.start()
        self._audio_viz.set_enabled(self.cfg.enable_audio_visualizer)
        if self.cfg.enable_audio_visualizer:
            self._audio_viz.start()

        self._online.fetch_weather(self.cfg.weather_city)
        self._notifs.poll_windows_notifications()
        self._ai_svc.refresh_async()

        self._stats_worker = StatsWorker(
            lambda: int(self.winId()) if self.isVisible() else 0, self
        )
        self._stats_worker.stats_ready.connect(self._on_stats_ready)
        self._stats_worker.audio_changed.connect(self._on_audio_changed)
        self._stats_worker.fullscreen_changed.connect(self._on_fullscreen_changed)
        self._stats_worker.game_fullscreen_changed.connect(self._on_game_fullscreen_changed)
        self._stats_worker.start()

        self._tick_timer = QTimer(self)
        self._tick_timer.timeout.connect(self._on_second_tick)
        self._tick_timer.start(1000)

        self._notif_timer = QTimer(self)
        self._notif_timer.timeout.connect(self._notifs.poll_windows_notifications)
        self._notif_timer.start(1500)

        self._ai_timer = QTimer(self)
        self._ai_timer.timeout.connect(self._ai_svc.refresh_async)
        self._ai_timer.start(60_000)

        self._weather_timer = QTimer(self)
        self._weather_timer.timeout.connect(
            lambda: self._online.fetch_weather(self.cfg.weather_city)
        )
        self._weather_timer.start(20 * 60 * 1000)

        QTimer.singleShot(8000, self._retry_weather_if_needed)
        QTimer.singleShot(250, self._refresh_hw_controls)
        QTimer.singleShot(500, self._trim_working_set)
        self._on_second_tick()

    def _retry_weather_if_needed(self) -> None:
        if self._weather_temp == "--°":
            self._online.fetch_weather(self.cfg.weather_city)

    def _refresh_hw_controls(self) -> None:
        def _worker() -> None:
            br = get_brightness_pct()
            power = get_power_profile()
            self._hw_controls_ready.emit(br, power)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_hw_controls_ready(self, br, power: str) -> None:
        if br is None:
            self._cap_bright.set_available(False)
        else:
            self._brightness_pct = int(br)
            self._cap_bright.set_available(True)
            self._cap_bright.set_value(int(br))
        self._power_mode = power
        self._refresh_power_buttons()

    def closeEvent(self, event) -> None:
        self.shutdown()
        super().closeEvent(event)

    def shutdown(self) -> None:
        self._wave_timer.stop()
        self._end_high_res_timer()
        save_config(self.cfg)
        self._taskbar_ctrl.restore()
        if self._dock_customizer is not None:
            self._dock_customizer.close()
        self._dock.shutdown()
        self._capture.stop_recording()
        self._stats_worker.stop()
        self._dev_test.shutdown()
        self._wifi_share.stop()
        self._audio_viz.stop()
        self._battery_mon.stop()
        self._media_svc.stop()

    # ---------------- Modes, Hover & Geometry ----------------

    def _is_truly_idle(self) -> bool:
        return (
            self.cfg.auto_hide_idle
            and self._stats.fullscreen_active
            and not self._timer_running
            and not self._capture.is_recording
            and not self._vol_hud_active
            and not self._toast_pill_active
            and not self._drag_hover
            and not self._manual_slim
        )

    def _rest_mode(self) -> str:
        if self._manual_slim:
            return self.MODE_SLIM
        if self._toast_pill_active:
            return self.MODE_TOAST
        if self._timer_running or self._capture.is_recording or self._vol_hud_active or self._drag_hover:
            return self.MODE_COMPACT
        if self._stats.game_fullscreen_active and self.cfg.auto_gaming_strip:
            return self.MODE_SLIM
        if self._stats.fullscreen_active:
            if self.cfg.auto_hide_idle:
                return self.MODE_HIDDEN
            if self.cfg.auto_gaming_strip:
                return self.MODE_SLIM
        return self.MODE_COMPACT

    def _apply_perf_visibility(self) -> None:
        self._slim_cpu.setVisible(self.cfg.perf_show_cpu)
        self._slim_ram.setVisible(self.cfg.perf_show_ram)
        self._slim_gpu.setVisible(self.cfg.perf_show_gpu)
        self._slim_fps.setVisible(self.cfg.perf_show_fps)
        self._slim_cpu_temp.setVisible(self.cfg.perf_show_cpu_temp)
        self._slim_gpu_temp.setVisible(self.cfg.perf_show_gpu_temp)
        self._slim_clock.setVisible(self.cfg.perf_show_clock)
        any_on = any(
            (
                self.cfg.perf_show_cpu,
                self.cfg.perf_show_ram,
                self.cfg.perf_show_gpu,
                self.cfg.perf_show_fps,
                self.cfg.perf_show_cpu_temp,
                self.cfg.perf_show_gpu_temp,
                self.cfg.perf_show_clock,
            )
        )
        self._slim_empty.setVisible(not any_on)

    def _perf_overlay_width(self) -> int:
        pairs = [
            (self.cfg.perf_show_cpu, self._slim_cpu),
            (self.cfg.perf_show_ram, self._slim_ram),
            (self.cfg.perf_show_gpu, self._slim_gpu),
            (self.cfg.perf_show_fps, self._slim_fps),
            (self.cfg.perf_show_cpu_temp, self._slim_cpu_temp),
            (self.cfg.perf_show_gpu_temp, self._slim_gpu_temp),
            (self.cfg.perf_show_clock, self._slim_clock),
        ]
        active = [lbl for on, lbl in pairs if on]
        if not active:
            active = [self._slim_empty]
        content_w = sum(max(12, lbl.sizeHint().width()) for lbl in active)
        spacing_w = 6 * max(0, len(active) - 1)
        return max(74, content_w + spacing_w + 32)

    def _media_pill_width(self) -> int:
        """Fit compact pill horizontally to only what album art, title, and playing bars require."""
        self._pill_title.ensurePolished()
        title_w = max(22, self._pill_title.sizeHint().width())
        parts = [self._pill_art.width(), title_w + 4]
        if self._media.is_playing:
            parts.append(self._pill_spec.width())
        spacing_w = 6 * max(0, len(parts) - 1)
        total = 28 + sum(parts) + spacing_w
        return max(92, min(236, total))

    def _target_rect(self, mode: str) -> QRect:
        screens = QGuiApplication.screens()
        idx = self.cfg.monitor_index if 0 <= self.cfg.monitor_index < len(screens) else 0
        geo = screens[idx].geometry()
        np = getattr(self.cfg, "notch_position", "top")
        off = self.cfg.top_offset

        if mode == self.MODE_HIDDEN:
            if np in ("left", "right"):
                w, h = 6, 104
                x = (geo.x() + 1) if np == "left" else (geo.x() + geo.width() - w - 1)
                y = geo.y() + (geo.height() - h) // 2
            else:
                w, h = 104, 6
                x = geo.x() + (geo.width() - w) // 2
                y = (geo.y() + 1) if np == "top" else (geo.y() + geo.height() - h - 1)
            return QRect(x, y, w, h)
        elif mode == self.MODE_TOAST:
            w, h = 310, 54
        elif mode == self.MODE_EXPANDED:
            w = self.cfg.expanded_width
            h = 166 if self._current_tab == self.TAB_MEDIA else self.cfg.expanded_height
        elif mode == self.MODE_SLIM:
            w, h = self._perf_overlay_width(), 24
        else:
            if self._vol_hud_active:
                w = 216
                h = self.cfg.compact_height
            elif self._capture.is_recording:
                w = 196
                h = self.cfg.compact_height
            elif self._media.active and self._media.is_playing and self._media.title:
                w = self._media_pill_width() + 28
                h = 34
            elif self._timer_running:
                w = 190 + 28
                h = self.cfg.compact_height
            else:
                w = self.cfg.compact_width + 28
                if self._batteries:
                    self._pill_batt.ensurePolished()
                    w += max(42, self._pill_batt.sizeHint().width() + 6)
                h = self.cfg.compact_height
            if self._drag_hover:
                w = max(w, 230 + 28)

        if np == "bottom":
            x = geo.x() + (geo.width() - w) // 2
            y = geo.y() + geo.height() - h - off
        elif np == "left":
            x = geo.x() + off
            y = geo.y() + (geo.height() - h) // 2
        elif np == "right":
            x = geo.x() + geo.width() - w - off
            y = geo.y() + (geo.height() - h) // 2
        else:
            x = geo.x() + (geo.width() - w) // 2
            y = geo.y() + off
        return QRect(x, y, w, h)

    @staticmethod
    def _pill_radius(mode: str, h: float) -> float:
        if mode == NotchWindow.MODE_HIDDEN:
            return 3.0
        if mode == NotchWindow.MODE_TOAST:
            return min(h / 2.0, 26.0)
        if mode == NotchWindow.MODE_EXPANDED:
            return min(h / 2.0, 28.0)
        return h / 2.0

    def _sync_expanded_size(self, target: Optional[QRect] = None) -> None:
        r = target if target is not None else self._target_rect(self.MODE_EXPANDED)
        self._exp_w.setFixedSize(max(120, r.width() - 16), max(80, r.height() - 8))

    def _begin_high_res_timer(self) -> None:
        if not self._anim_timer_active:
            try:
                ctypes.windll.winmm.timeBeginPeriod(1)
            except Exception:
                pass
            self._anim_timer_active = True

    def _end_high_res_timer(self) -> None:
        if self._anim_timer_active:
            try:
                ctypes.windll.winmm.timeEndPeriod(1)
            except Exception:
                pass
            self._anim_timer_active = False

    def _show_live_mode_widgets(self, mode: str) -> None:
        self._compact_w.setVisible(mode == self.MODE_COMPACT)
        self._slim_w.setVisible(mode == self.MODE_SLIM)
        self._toast_pill_w.setVisible(mode == self.MODE_TOAST)
        self._exp_w.setVisible(mode == self.MODE_EXPANDED)
        if mode == self.MODE_HIDDEN:
            self._root.setContentsMargins(0, 0, 0, 0)
        elif mode == self.MODE_SLIM:
            self._root.setContentsMargins(7, 2, 7, 2)
        else:
            self._root.setContentsMargins(8, 3, 8, 5)
        self._root.activate()

    def _start_morph_to(self, mode: str, dur_s: float) -> None:
        target = self._target_rect(mode)
        if not self.isVisible():
            self._animating = False
            self._anim_timer.stop()
            self._end_high_res_timer()
            self.setGeometry(target)
            self._show_live_mode_widgets(mode)
            return

        # Capture current surface before hiding child widgets
        if self._animating:
            start_g = QRectF(self._anim_global_cur)
            r_start = self._anim_r_cur
            from_snap = None
        else:
            start_g = QRectF(self.geometry())
            r_start = self._pill_radius(self._mode, start_g.height())
            from_snap = None
            if self._mode not in (self.MODE_HIDDEN,) and start_g.width() > 20 and start_g.height() > 10:
                from_snap = self.grab()

        to_snap = None
        cw = max(80, target.width() - 16)
        ch = max(20, target.height() - 8)
        if mode == self.MODE_EXPANDED:
            self._sync_expanded_size(target)
            self._exp_w.ensurePolished()
            to_snap = self._exp_w.grab()
        elif mode == self.MODE_TOAST:
            self._toast_pill_w.resize(cw, ch)
            self._toast_pill_w.ensurePolished()
            to_snap = self._toast_pill_w.grab()
        elif mode == self.MODE_COMPACT:
            self._compact_w.resize(cw, ch)
            self._compact_w.ensurePolished()
            to_snap = self._compact_w.grab()

        self._anim_global_start = start_g
        self._anim_global_cur = QRectF(start_g)
        self._anim_global_end = QRectF(target)
        self._anim_r_start = r_start
        self._anim_r_end = self._pill_radius(mode, float(target.height()))
        self._anim_r_cur = r_start
        self._anim_dur_s = max(0.20, dur_s)
        self._anim_t0 = time.perf_counter()
        self._anim_progress = 0.0
        self._anim_from_snap = from_snap
        self._anim_to_snap = to_snap
        self._animating = True

        # Hide live children and resize outer transparent canvas ONCE to union rect
        for child in (self._compact_w, self._slim_w, self._toast_pill_w, self._exp_w):
            child.setVisible(False)
        union_r = start_g.toRect().united(target)
        self.setGeometry(union_r)
        self._begin_high_res_timer()
        self._anim_timer.start()
        self.update()

    def _on_anim_tick(self) -> None:
        if not self._animating:
            self._anim_timer.stop()
            return
        raw_p = min(1.0, (time.perf_counter() - self._anim_t0) / self._anim_dur_s)
        e = self._anim_curve.valueForProgress(raw_p)
        sr, er = self._anim_global_start, self._anim_global_end
        self._anim_global_cur = QRectF(
            sr.x() + (er.x() - sr.x()) * e,
            sr.y() + (er.y() - sr.y()) * e,
            sr.width() + (er.width() - sr.width()) * e,
            sr.height() + (er.height() - sr.height()) * e,
        )
        self._anim_r_cur = self._anim_r_start + (self._anim_r_end - self._anim_r_start) * e
        self._anim_progress = raw_p
        self.update()
        if raw_p >= 1.0:
            self._finish_anim()

    def _finish_anim(self) -> None:
        self._animating = False
        self._anim_timer.stop()
        self._end_high_res_timer()
        self._anim_from_snap = None
        self._anim_to_snap = None
        target = self._anim_global_end.toRect()
        self._show_live_mode_widgets(self._mode)
        self.setMinimumSize(0, 0)
        if target.isValid():
            self.setGeometry(target)
        if self._mode == self.MODE_SLIM or self._stats.game_fullscreen_active:
            self._ensure_topmost()
        self.update()
        if self._mode in (self.MODE_HIDDEN, self.MODE_COMPACT, self.MODE_SLIM):
            self._trim_working_set()

    @staticmethod
    def _trim_working_set() -> None:
        if os.name != "nt":
            return
        try:
            k32 = ctypes.WinDLL("kernel32")
            psapi = ctypes.WinDLL("psapi")
            k32.GetCurrentProcess.restype = ctypes.c_void_p
            psapi.EmptyWorkingSet.argtypes = [ctypes.c_void_p]
            psapi.EmptyWorkingSet(k32.GetCurrentProcess())
        except Exception:
            pass

    def _reposition(self, animate: bool = True) -> None:
        target = self._target_rect(self._mode)
        if not animate:
            self._animating = False
            self._anim_timer.stop()
            self._end_high_res_timer()
            self.setGeometry(target)
            self._show_live_mode_widgets(self._mode)
            return
        if self._animating and self._anim_global_end.toRect() == target:
            return
        self._start_morph_to(self._mode, 0.36)

    def _set_mode(self, mode: str, animate: bool = True) -> None:
        if self._mode == mode:
            self._reposition(animate=animate)
            return
        prev = self._mode
        self._mode = mode
        dot_pad = self._dot_reserve()
        self._root.setContentsMargins(8 + dot_pad, 3, 8 + dot_pad, 5)
        is_exp = mode == self.MODE_EXPANDED

        if mode == self.MODE_HIDDEN:
            self._edge_sensor.start()
        else:
            self._edge_sensor.stop()

        if is_exp and not self._pinned:
            self._hover_watchdog.start()
        else:
            self._hover_watchdog.stop()

        if not is_exp:
            self._dev_test.stop_mic_monitor()
        elif self._current_tab == self.TAB_TEST:
            self._dev_test.start_mic_monitor(self._cmb_mic_dev.currentData())
        elif self._current_tab == self.TAB_AI:
            self._ai_svc.refresh_async()
        self._update_tint_target()
        self._sync_click_through()

        if not animate:
            self._reposition(animate=False)
        else:
            if mode in (self.MODE_EXPANDED, self.MODE_TOAST):
                dur_s = 0.76
            elif prev in (self.MODE_EXPANDED, self.MODE_TOAST):
                dur_s = 0.62
            else:
                dur_s = 0.48
            self._start_morph_to(mode, dur_s)

    def _check_top_edge_hover(self) -> None:
        if self._click_through_active:
            return
        if self._mode != self.MODE_HIDDEN:
            self._edge_sensor.stop()
            return
        screens = QGuiApplication.screens()
        idx = self.cfg.monitor_index if 0 <= self.cfg.monitor_index < len(screens) else 0
        geo = screens[idx].geometry()
        cx = geo.x() + geo.width() // 2
        cy = geo.y() + geo.height() // 2
        pos = QCursor.pos()
        np = getattr(self.cfg, "notch_position", "top")
        if np == "bottom":
            hit = geo.bottom() - 8 <= pos.y() <= geo.bottom() and abs(pos.x() - cx) <= 84
        elif np == "left":
            hit = geo.left() <= pos.x() <= geo.left() + 8 and abs(pos.y() - cy) <= 84
        elif np == "right":
            hit = geo.right() - 8 <= pos.x() <= geo.right() and abs(pos.y() - cy) <= 84
        else:
            hit = geo.top() <= pos.y() <= geo.top() + 8 and abs(pos.x() - cx) <= 84
        if hit:
            self._hover_active = True
            self._set_mode(self.MODE_EXPANDED)

    def enterEvent(self, event) -> None:
        if self._click_through_active:
            event.ignore()
            return
        self._hover_active = True
        self._collapse_timer.stop()
        if self._mode == self.MODE_HIDDEN:
            self._set_mode(self.MODE_EXPANDED)
        elif self._mode == self.MODE_COMPACT:
            self._expand_delay_timer.start(55)
        elif self._mode == self.MODE_TOAST:
            self._toast_pill_timer.stop()
            self._toast_prog_anim.pause()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover_active = False
        self._expand_delay_timer.stop()
        if self._mode == self.MODE_TOAST:
            self._toast_prog_anim.resume()
            self._toast_pill_timer.start(1600)
        elif self._mode == self.MODE_EXPANDED and not self._pinned:
            if QApplication.activePopupWidget() is None:
                self._collapse_timer.start(self.cfg.auto_collapse_ms)
        super().leaveEvent(event)

    def _check_cursor_outside(self) -> None:
        if self._mode != self.MODE_EXPANDED or self._pinned or self._drag_hover:
            self._hover_watchdog.stop()
            return
        if QApplication.activePopupWidget() is not None:
            return
        pos = QCursor.pos()
        bound = (self._anim_global_cur.toRect() if self._animating else self.geometry()).adjusted(-8, -8, 8, 10)
        if not bound.contains(pos):
            self._hover_active = False
            if not self._collapse_timer.isActive():
                self._collapse_timer.start(self.cfg.auto_collapse_ms)
        else:
            self._hover_active = True
            self._collapse_timer.stop()

    def mousePressEvent(self, event) -> None:
        if self._click_through_active:
            event.ignore()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            if self._mode == self.MODE_TOAST:
                item = self._active_toast_item
                self._active_toast_item = None
                self._toast_pill_active = False
                self._toast_pill_timer.stop()
                self._toast_prog_anim.stop()
                if item is not None:
                    self._open_notification_target(item)
                else:
                    self._switch_tab(self.TAB_NOTIF)
                    self._set_mode(self.MODE_EXPANDED)
            elif self._mode != self.MODE_EXPANDED:
                self._set_mode(self.MODE_EXPANDED)
        super().mousePressEvent(event)

    def _on_hover_expand(self) -> None:
        if self._click_through_active:
            return
        if self._hover_active and self._mode in (self.MODE_COMPACT, self.MODE_HIDDEN):
            self._set_mode(self.MODE_EXPANDED)

    def _maybe_collapse(self) -> None:
        if self._pinned or self._hover_active or self._drag_hover:
            return
        if QApplication.activePopupWidget() is not None:
            self._collapse_timer.start(400)
            return
        self._set_mode(self._rest_mode())

    def toggle_expand(self) -> None:
        if self._mode == self.MODE_EXPANDED:
            self._pinned = False
            self._btn_pin.setText("Pin")
            self._maybe_collapse()
        else:
            self._set_mode(self.MODE_EXPANDED)

    def toggle_slim_mode(self) -> None:
        self._manual_slim = not self._manual_slim
        self._pinned = False
        self._btn_pin.setText("Pin")
        self._tile_slim.setProperty("active", "true" if self._manual_slim else "false")
        self._tile_slim.setText(f"Perf Overlay\n{'On' if self._manual_slim else 'Off'}")
        self._apply_theme()
        self._set_mode(self.MODE_SLIM if self._manual_slim else self.MODE_COMPACT)

    def _toggle_pin(self) -> None:
        self._pinned = not self._pinned
        self._btn_pin.setText("Pinned" if self._pinned else "Pin")
        self._btn_pin.setObjectName("accent" if self._pinned else "")
        if self._pinned:
            self._hover_watchdog.stop()
        elif self._mode == self.MODE_EXPANDED:
            self._hover_watchdog.start()
        self._apply_theme()

    def _switch_tab(self, index: int) -> None:
        self._current_tab = index
        self._stack.setCurrentIndex(index)
        self._sync_expanded_size()
        for i, btn in enumerate(self._nav_btns):
            btn.set_active(i == index, self._theme.text_secondary, self._theme.text_primary)
        if self._mode == self.MODE_EXPANDED:
            self._reposition(animate=True)
        if index == self.TAB_NOTIF:
            self._notifs.mark_all_read()
        if index == self.TAB_AI:
            self._ai_svc.refresh_async()
        if index == self.TAB_VOLUME:
            self._refresh_volume_mixer()
        if index == self.TAB_TEST:
            if not self._test_devices_loaded:
                self._test_devices_loaded = True
                self._refresh_test_devices()
            if self._mode == self.MODE_EXPANDED:
                self._dev_test.start_mic_monitor(self._cmb_mic_dev.currentData())
                self._refresh_mic_apps_ui()
            else:
                self._dev_test.stop_mic_monitor()
        else:
            self._dev_test.stop_mic_monitor()
            self._dev_test.stop_camera()
            self._btn_cam_toggle.setText("Start Cam")
        self._update_tint_target()

    # ---------------- Drag & Drop Files ----------------

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._drag_hover = True
            if self._mode == self.MODE_HIDDEN:
                self._set_mode(self.MODE_COMPACT)
            self._pill_title.setText("Drop to Shelf")
            self._reposition(animate=True)
            self.update()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self._drag_hover = False
        self._refresh_pill()
        want = self._rest_mode()
        if self._mode != self.MODE_EXPANDED and want != self._mode:
            self._set_mode(want)
        else:
            self._reposition(animate=True)
        self.update()

    def dropEvent(self, event: QDropEvent) -> None:
        self._drag_hover = False
        added = 0
        for url in event.mimeData().urls():
            local = url.toLocalFile()
            if local and os.path.exists(local) and local not in self.cfg.shelf_files:
                self.cfg.shelf_files.insert(0, local)
                added += 1
        if added:
            save_config(self.cfg)
            self._refresh_shelf_ui()
            self._switch_tab(self.TAB_SHELF)
            self._set_mode(self.MODE_EXPANDED)
        self._refresh_pill()
        self.update()

    # ---------------- Album-Adaptive Media Player ----------------

    def _on_media_updated(self, info: MediaInfo) -> None:
        was_playing = self._media.active and self._media.is_playing and bool(self._media.title)
        self._media = info

        self._pill_pet.set_music_mode(info.is_playing)
        self._pill_spec.set_playing(info.is_playing)
        self._m_spec.set_playing(info.is_playing)
        self._m_seek.set_playing(info.is_playing)

        if info.active and info.title:
            self._m_title.setText(info.title)
            self._m_artist.setText(info.artist or info.album or info.app_display)
            self._btn_play.setIcon(draw_icon("pause" if info.is_playing else "play", self._theme.text_primary, 22))
            self._m_seek.set_progress(info.position, info.duration)
            self._m_pos.setText(_fmt_time(info.position))
            rem = max(0, info.duration - info.position)
            self._m_dur.setText(f"-{_fmt_time(rem)}" if info.duration > 0 else "0:00")

            # Source app logo badge on album art corner
            badge_border = "#F4F6FA" if self._theme.is_light else "#0B0C10"
            self._m_app_badge.setPixmap(
                draw_app_badge(info.app_display, info.app, size=22, border_color=badge_border)
            )
            self._m_app_badge.setToolTip(info.app_display)
            self._m_app_badge.setVisible(True)

            self._pill_art.set_progress(info.position, info.duration)

            thumb_sig = zlib.crc32(info.thumbnail_b64.encode("ascii", "ignore")) if info.thumbnail_b64 else 0
            art_key = f"{info.title}|{info.artist}|{thumb_sig}"
            if art_key != self._last_art_key:
                self._last_art_key = art_key
                self._media_art_pix = info.to_pixmap()
                self._media_art_card_pix = rounded_pixmap(self._media_art_pix, 58, 14) if self._media_art_pix is not None else None
                self._media_art_pill_pix = None
                self._pill_art.set_art(self._media_art_pix)
                self._media_accent = extract_dominant_color(self._media_art_pix, self._theme.accent)
                self._m_seek.set_colors(self._media_accent, self._theme.is_light)
                self._m_spec.set_accent(self._media_accent.name())
                self._pill_spec.set_accent(self._media_accent.name())
                self._update_tint_target()

            if self._media_art_card_pix is not None:
                self._m_art.setPixmap(self._media_art_card_pix)
            else:
                self._m_art.clear()
                self._m_art.setText("♪")
        else:
            self._m_title.setText("Nothing Playing")
            self._m_artist.setText("Play music in Spotify or browser")
            self._btn_play.setIcon(draw_icon("play", self._theme.text_primary, 22))
            self._m_seek.set_progress(0, 0)
            self._m_pos.setText("0:00")
            self._m_dur.setText("-0:00")
            self._m_art.clear()
            self._m_art.setText("♪")
            self._m_app_badge.clear()
            self._m_app_badge.setVisible(False)
            self._pill_art.clear()
            self._media_art_pix = None
            self._media_art_card_pix = None
            self._media_art_pill_pix = None
            self._last_art_key = ""
            self._update_tint_target()

        now_playing = info.active and info.is_playing and bool(info.title)
        self._refresh_pill()
        self._update_tint_target()
        if now_playing != was_playing and self._mode in (self.MODE_COMPACT, self.MODE_HIDDEN):
            want = self._rest_mode()
            if want != self._mode:
                self._set_mode(want)
            elif self._mode == self.MODE_COMPACT:
                self._reposition(animate=True)
        elif now_playing and self._mode == self.MODE_COMPACT and abs(self.width() - (self._media_pill_width() + 28)) > 2:
            self._reposition(animate=True)
        self._dock.update_media(info, self._media_art_pix, self._media_accent)

    def _on_audio_levels(self, levels: list) -> None:
        if self._media.is_playing:
            self._pill_spec.set_levels(levels)
            self._m_spec.set_levels(levels)

    # ---------------- 1-Second Timer & Off-Thread Telemetry ----------------

    def _on_second_tick(self) -> None:
        if self._timer_running:
            if self._timer_left_sec > 0:
                self._timer_left_sec -= 1
            else:
                self._timer_running = False
                self._btn_timer_play.setText("▶")
                self._notifs.push("Focus Timer", "Focus session complete!", "Time for a short break.")
                self._reposition(animate=True)

        left_str = _fmt_time(self._timer_left_sec)
        prog = (self._timer_left_sec / self._timer_total_sec) if self._timer_total_sec > 0 else 0.0
        self._timer_ring.set_state(prog, left_str, self._theme.accent, self._theme.text_primary)
        now_str = time.strftime("%I:%M %p").lstrip("0")
        self._slim_clock.setText(now_str)
        if self._media.active and self._media.is_playing and self._media.duration > 0:
            if self._media.position < self._media.duration:
                self._media.position += 1
            self._pill_art.set_progress(self._media.position, self._media.duration)
            self._m_seek.set_progress(self._media.position, self._media.duration)
            self._m_pos.setText(_fmt_time(self._media.position))
            rem = max(0, self._media.duration - self._media.position)
            self._m_dur.setText(f"-{_fmt_time(rem)}")
        self._refresh_pill(now_str)

    def _on_fullscreen_changed(self, active: bool) -> None:
        self._stats.fullscreen_active = active
        self._sync_dock_state()
        if self._mode in (self.MODE_EXPANDED, self.MODE_TOAST) or self._manual_slim:
            return
        want = self._rest_mode()
        if want != self._mode:
            self._set_mode(want)

    def _on_game_fullscreen_changed(self, active: bool) -> None:
        self._stats.game_fullscreen_active = active
        self._sync_dock_state()
        if active and self.cfg.game_click_through:
            self._hover_active = False
            self._expand_delay_timer.stop()
            self._collapse_timer.stop()
            if self._mode == self.MODE_EXPANDED:
                self._pinned = False
                self._btn_pin.setText("Pin")
                self._set_mode(self._rest_mode())
        if not self._manual_slim and self._mode not in (self.MODE_EXPANDED, self.MODE_TOAST):
            want = self._rest_mode()
            if want != self._mode:
                self._set_mode(want)
        self._sync_click_through()
        if active:
            self._ensure_topmost()

    def _on_stats_ready(self, stats: SystemStats, own_ram_mb: float) -> None:
        self._stats = stats
        if own_ram_mb > 0:
            self._lbl_own_ram.setText(f"Pixo Memory: {own_ram_mb:.1f} MB (Task Manager: pythonw.exe)")
            self.own_ram_updated.emit(own_ram_mb)

        curr_apps = set(self._stats.mic_active_apps)
        if curr_apps != self._prev_mic_apps:
            self._prev_mic_apps = curr_apps
            n_apps = len(curr_apps)
            self._tile_mic_apps.setText(f"Mic Apps\n{n_apps} active" if n_apps else "Mic Apps\nNone")
            self._tile_mic_apps.setProperty("active", "true" if n_apps > 0 else "false")
            self._tile_mic_apps.style().unpolish(self._tile_mic_apps)
            self._tile_mic_apps.style().polish(self._tile_mic_apps)
            if self._current_tab == self.TAB_TEST:
                self._refresh_mic_apps_ui()

        self._line_cpu.set_metric(self._stats.cpu_pct, f"{self._stats.cpu_pct:.0f}%", self._theme.text_primary)
        self._line_dsk.set_metric(self._stats.disk_pct, f"{self._stats.disk_pct:.0f}%", self._theme.text_primary)
        self._line_ram.set_metric(self._stats.ram_pct, f"{self._stats.ram_pct:.0f}%", self._theme.text_primary)
        self._lbl_net_row.setText(
            f"↓ {self._stats.net_down_kbps:.0f} KB/s   ↑ {self._stats.net_up_kbps:.0f} KB/s"
        )

        if not self._cap_vol._dragging:
            self._cap_vol.set_value(self._stats.volume_pct)
        self._m_vol_bar.set_value(self._stats.volume_pct, self._stats.speaker_muted)
        self._vol_master_bar.set_value(self._stats.volume_pct, self._stats.speaker_muted)
        self._vol_master_pct.setText("Muted" if self._stats.speaker_muted else f"{self._stats.volume_pct}%")
        self._btn_vol_mute.setText("Unmute" if self._stats.speaker_muted else "Mute")

        self._tile_spk.setText("Sound\nMuted" if self._stats.speaker_muted else "Sound\nOn")
        self._tile_spk.setProperty("active", "true" if self._stats.speaker_muted else "false")
        self._tile_spk.style().unpolish(self._tile_spk)
        self._tile_spk.style().polish(self._tile_spk)

        if self._stats.mic_muted is not None:
            m_txt = f"Muted ({self._stats.mic_count})" if self._stats.mic_muted else f"On ({self._stats.mic_count})"
            self._tile_mic.setText(f"Mic (All)\n{m_txt}")
            self._tile_mic.setProperty("active", "true" if self._stats.mic_muted else "false")
            self._tile_mic.style().unpolish(self._tile_mic)
            self._tile_mic.style().polish(self._tile_mic)
            self._btn_test_mic_mute.setText("Unmute Mics" if self._stats.mic_muted else "Mute Mics")

        self._slim_cpu.setText(f"CPU {self._stats.cpu_pct:.0f}%")
        self._slim_ram.setText(f"RAM {self._stats.ram_pct:.0f}%")
        self._slim_gpu.setText(
            f"GPU {self._stats.gpu_pct:.0f}%" if self._stats.gpu_pct is not None else "GPU --%"
        )
        if self._stats.fps is not None and self._stats.fps > 0:
            ft = (
                self._stats.frametime_ms
                if (self._stats.frametime_ms is not None and self._stats.frametime_ms > 0)
                else (1000.0 / self._stats.fps)
            )
            self._slim_fps.setText(f"{self._stats.fps:.0f} FPS · {ft:.1f}ms")
        else:
            self._slim_fps.setText("FPS -- · --ms")
        self._slim_cpu_temp.setText(
            f"CPU {self._stats.cpu_temp_c:.0f}°C" if self._stats.cpu_temp_c is not None else "CPU --°C"
        )
        self._slim_gpu_temp.setText(
            f"GPU {self._stats.gpu_temp_c:.0f}°C" if self._stats.gpu_temp_c is not None else "GPU --°C"
        )
        self._sync_click_through()
        if (self._stats.game_fullscreen_active or self._mode == self.MODE_SLIM) and self._mode != self.MODE_EXPANDED:
            self._ensure_topmost()

        if self._mode not in (self.MODE_EXPANDED, self.MODE_TOAST) and not self._manual_slim:
            want = self._rest_mode()
            if want != self._mode:
                self._set_mode(want)
        if self._mode == self.MODE_SLIM and not self._animating:
            if abs(self._perf_overlay_width() - self.width()) > 6:
                self._reposition(animate=False)
        self._sync_dock_state()

    def _refresh_pill(self, now_str: Optional[str] = None) -> None:
        if self._drag_hover:
            return
        if now_str is None:
            now_str = time.strftime("%I:%M %p").lstrip("0")

        self._pill_dot.setVisible(False)
        if self._stats.mic_muted:
            self._hdr_dot.setStyleSheet("border-radius: 3px; background: #FB7185;")
        elif self._stats.mic_active_apps:
            self._hdr_dot.setStyleSheet("border-radius: 3px; background: #F59E0B;")
        else:
            self._hdr_dot.setStyleSheet("border-radius: 3px; background: #34D399;")
        dot_pad = self._dot_reserve()
        self._root.setContentsMargins(8 + dot_pad, 3, 8 + dot_pad, 5)
        self.update()

        if self._vol_hud_active:
            self._pill_pet.setVisible(False)
            self._pill_art.setVisible(False)
            self._pill_spec.setVisible(False)
            self._pill_rec_lbl.setVisible(False)
            self._pill_batt.setVisible(False)
            self._pill_title.setText("🔇" if self._stats.speaker_muted else "🔊")
            self._pill_vol_bar.set_value(self._stats.volume_pct, self._stats.speaker_muted)
            self._pill_vol_bar.setVisible(True)
            self._pill_vol_pct.setText("Mute" if self._stats.speaker_muted else f"{self._stats.volume_pct}%")
            self._pill_vol_pct.setVisible(True)
            return
        self._pill_vol_bar.setVisible(False)
        self._pill_vol_pct.setVisible(False)

        if self._capture.is_recording:
            self._pill_pet.setVisible(False)
            self._pill_art.setVisible(False)
            self._pill_spec.setVisible(False)
            self._pill_batt.setVisible(False)
            self._pill_title.setText("Recording")
            self._pill_rec_lbl.setText(f"● REC {_fmt_time(self._rec_elapsed)}")
            self._pill_rec_lbl.setVisible(True)
            return
        self._pill_rec_lbl.setVisible(False)

        if self._media.active and self._media.is_playing and self._media.title:
            self._pill_pet.setVisible(False)
            self._pill_art.setVisible(True)
            self._pill_spec.setVisible(True)
            self._pill_batt.setVisible(False)
            label = self._media.title.strip()
            if len(label) > 20:
                label = label[:18] + "…"
            self._pill_title.setText(label)
            return

        # Idle -> Cat + Time (+ Wireless Battery if connected)
        self._pill_art.setVisible(False)
        self._pill_spec.setVisible(False)
        self._pill_pet.setVisible(self.cfg.pet != "none")
        if self._batteries:
            low = min(self._batteries, key=lambda b: b.battery_pct)
            col = "#34D399" if low.battery_pct >= 50 else ("#FBBF24" if low.battery_pct >= 20 else "#FB7185")
            bolt = "⚡" if low.charging else ""
            self._pill_batt.setText(f"🔋 {low.battery_pct}%{bolt}")
            self._pill_batt.setStyleSheet(
                f"font-family: 'Segoe UI', sans-serif; font-size: 10px; font-weight: 800; color: {col}; padding: 0 2px;"
            )
            self._pill_batt.setToolTip("\n".join(f"{b.name} ({b.category_label}): {b.battery_pct}%" for b in self._batteries))
            self._pill_batt.setVisible(True)
        else:
            self._pill_batt.setVisible(False)
        if self._timer_running:
            self._pill_title.setText(f"{now_str} · ⏱ {_fmt_time(self._timer_left_sec)}")
        else:
            self._pill_title.setText(now_str)

    def _on_batteries_updated(self, items: List[PeripheralBattery]) -> None:
        had_batt = bool(self._batteries)
        self._batteries = list(items)
        self._refresh_battery_tab()
        self._refresh_pill()
        if (had_batt != bool(self._batteries) or self._batteries) and self._mode == self.MODE_COMPACT and not (self._media.active and self._media.is_playing and self._media.title):
            self._reposition(animate=False)

    def _refresh_battery_tab(self) -> None:
        if not hasattr(self, "_batt_lay"):
            return
        while self._batt_lay.count() > 1:
            it = self._batt_lay.takeAt(0)
            if it and it.widget():
                w_old = it.widget()
                w_old.hide()
                w_old.setParent(None)
                w_old.deleteLater()

        n = len(self._batteries)
        self._batt_count_lbl.setText(f"{n} connected" if n != 1 else "1 connected")
        if not self._batteries:
            empty = QFrame()
            empty.setObjectName("card")
            el = QVBoxLayout(empty)
            el.setContentsMargins(10, 10, 10, 10)
            el.setSpacing(3)
            t1 = QLabel("No wireless peripherals reporting battery")
            t1.setStyleSheet("font-size: 11px; font-weight: 800;")
            t2 = QLabel("Connect Bluetooth headphones, earbuds, mouse, keyboard, or controller.")
            t2.setObjectName("muted")
            t2.setWordWrap(True)
            t2.setStyleSheet("font-size: 10px;")
            el.addWidget(t1)
            el.addWidget(t2)
            self._batt_lay.insertWidget(0, empty)
            return

        for idx, b in enumerate(self._batteries):
            card = QFrame()
            card.setObjectName("card")
            row = QHBoxLayout(card)
            row.setContentsMargins(9, 6, 9, 6)
            row.setSpacing(8)

            ico = QLabel()
            ico.setFixedSize(20, 20)
            ico.setAlignment(Qt.AlignmentFlag.AlignCenter)
            ico.setPixmap(draw_icon(b.kind, self._theme.text_primary, 18).pixmap(18, 18))
            row.addWidget(ico)

            mid = QVBoxLayout()
            mid.setSpacing(2)
            nl = QLabel(b.name)
            nl.setStyleSheet("font-size: 11px; font-weight: 800;")
            cl = QLabel(b.category_label)
            cl.setObjectName("muted")
            cl.setStyleSheet("font-size: 9px;")
            mid.addWidget(nl)
            mid.addWidget(cl)
            row.addLayout(mid, 1)

            col = "#34D399" if b.battery_pct >= 50 else ("#FBBF24" if b.battery_pct >= 20 else "#FB7185")
            bar_bg = QFrame()
            bar_bg.setFixedSize(56, 6)
            bar_bg.setStyleSheet("background: rgba(148, 163, 184, 0.22); border-radius: 3px;")
            bar_fill = QFrame(bar_bg)
            fill_w = max(4, int(56 * max(0, min(100, b.battery_pct)) / 100.0))
            bar_fill.setGeometry(0, 0, fill_w, 6)
            bar_fill.setStyleSheet(f"background: {col}; border-radius: 3px;")
            row.addWidget(bar_bg)

            pct_lbl = QLabel(f"{b.battery_pct}%{' ⚡' if b.charging else ''}")
            pct_lbl.setFixedWidth(40)
            pct_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            pct_lbl.setStyleSheet(f"font-size: 11px; font-weight: 800; color: {col};")
            row.addWidget(pct_lbl)

            self._batt_lay.insertWidget(idx, card)

    # ---------------- Notifications UI (App Icon + Rel Time) ----------------

    def _toggle_dnd(self) -> None:
        self._notifs.dnd_enabled = not self._notifs.dnd_enabled
        dnd = self._notifs.dnd_enabled
        self._btn_dnd.setText("DND: On" if dnd else "DND: Off")
        self._tile_dnd.setText(f"Focus\n{'On' if dnd else 'Off'}")
        self._tile_dnd.setProperty("active", "true" if dnd else "false")
        self._tile_dnd.style().unpolish(self._tile_dnd)
        self._tile_dnd.style().polish(self._tile_dnd)

    def _on_toast_pushed(self, item: NotchNotification) -> None:
        self._active_toast_item = item
        if self._mode == self.MODE_EXPANDED:
            self._toast_lbl.setText(f"{item.app} · {item.title}")
            self._toast_banner.setVisible(True)
            self._toast_clear_timer.start(3500)
            return

        brand = app_brand_color(item.app)
        self._tp_badge.setText(item.app[:1].upper() if item.app else "N")
        self._tp_badge.setStyleSheet(
            f"background: {brand}; color: #FFFFFF; border-radius: 9px; font-size: 13px; font-weight: 800;"
        )
        self._tp_title.setText(item.title or item.app)
        body_txt = item.body if item.body else item.app
        if len(body_txt) > 46:
            body_txt = body_txt[:44] + "…"
        self._tp_body.setText(body_txt)

        self._active_toast_item = item
        self._toast_pill_active = True
        self._toast_progress = 1.0
        self._toast_prog_anim.stop()
        self._toast_prog_anim.start()
        self._toast_pill_timer.start(4500)
        self._set_mode(self.MODE_TOAST)

    def _hide_toast_pill(self) -> None:
        if self._toast_pill_active:
            self._active_toast_item = None
            self._toast_pill_active = False
            self._toast_prog_anim.stop()
            if self._mode == self.MODE_TOAST:
                self._set_mode(self._rest_mode())

    def _on_toast_banner_clicked(self) -> None:
        item = self._active_toast_item
        self._toast_banner.setVisible(False)
        if item is not None:
            self._open_notification_target(item)

    def _open_notification_target(self, item: NotchNotification) -> None:
        if item.unread:
            item.unread = False
            self._notifs.notifications_changed.emit()

        if item.source == "system":
            app_l = (item.app or "").lower()
            if "capture" in app_l or "recorder" in app_l:
                self._switch_tab(self.TAB_CAPTURE)
            elif "phone" in app_l or "shelf" in app_l:
                self._switch_tab(self.TAB_SHELF)
            else:
                self._switch_tab(self.TAB_WIDGETS)
            self._set_mode(self.MODE_EXPANDED)
            return

        app_name = item.app
        handler_id = item.handler_id
        threading.Thread(
            target=open_notification_app,
            args=(app_name, handler_id),
            daemon=True,
        ).start()
        if self._pinned:
            self._pinned = False
            self._btn_pin.setText("Pin")
            self._btn_pin.setObjectName("")
            self._btn_pin.style().unpolish(self._btn_pin)
            self._btn_pin.style().polish(self._btn_pin)
        rest = self._rest_mode()
        if self._mode != rest:
            self._set_mode(rest)

    def _clear_toast_banner(self) -> None:
        self._toast_banner.setVisible(False)

    def _refresh_notifications_ui(self) -> None:
        if len(self._nav_btns) > self.TAB_NOTIF:
            self._nav_btns[self.TAB_NOTIF].set_badge(self._notifs.unread_count > 0)
        self._sync_dock_state()

        while self._notif_lay.count() > 1:
            it = self._notif_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        if not self._notifs.items:
            empty = QLabel("No notifications yet.")
            empty.setObjectName("muted")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setContentsMargins(10, 32, 10, 32)
            self._notif_lay.insertWidget(0, empty)
            return

        for n in self._notifs.items:
            card = _ClickableCard()
            card.clicked.connect(lambda item=n: self._open_notification_target(item))
            cl = QHBoxLayout(card)
            cl.setContentsMargins(8, 6, 8, 6)
            cl.setSpacing(8)

            # Rounded colored app icon badge
            brand = app_brand_color(n.app)
            badge = QLabel(n.app[:1].upper() if n.app else "N")
            badge.setFixedSize(26, 26)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setStyleSheet(
                f"background: {brand}; color: #FFFFFF; border-radius: 8px; font-size: 12px; font-weight: 800;"
            )
            cl.addWidget(badge)

            mid = QVBoxLayout()
            mid.setSpacing(1)
            t_lbl = QLabel(n.title)
            t_lbl.setStyleSheet("font-weight: 600; font-size: 11px;")
            mid.addWidget(t_lbl)
            sub_txt = f"{n.app} · {n.body}" if n.body else n.app
            b_lbl = QLabel(sub_txt)
            b_lbl.setObjectName("muted")
            b_lbl.setStyleSheet("font-size: 10px;")
            mid.addWidget(b_lbl)
            cl.addLayout(mid, 1)

            ts_lbl = QLabel(n.rel_time)
            ts_lbl.setObjectName("muted")
            ts_lbl.setStyleSheet("font-size: 10px; font-weight: 600;")
            cl.addWidget(ts_lbl, 0, Qt.AlignmentFlag.AlignTop)

            self._notif_lay.insertWidget(self._notif_lay.count() - 1, card)

    # ---------------- AI Usage Handlers ----------------

    def _on_ai_usage_updated(self, snap: AIUsageSnapshot) -> None:
        self._ai_snap = snap
        self._ai_updated_lbl.setText(f"· {snap.updated_str}")

        c = snap.claude
        goal = max(1, self.cfg.ai_daily_token_limit)
        pct = min(100.0, (c.today_tokens / goal) * 100.0)
        self._ai_claude_line.set_metric(pct, f"{fmt_tokens(c.today_tokens)}", self._theme.text_primary)
        self._ai_claude_model.setText(f"· {c.top_model}" if c.top_model else f"· {c.status_note}")
        self._ai_claude_cost.setText(f"${c.est_cost_usd:.2f} est")
        self._ai_claude_sub.setText(
            f"Today: {fmt_tokens(c.today_tokens)} ({c.today_msgs} msgs)  ·  7d: {fmt_tokens(c.week_tokens)}"
        )

        x = snap.codex
        self._ai_codex_val.setText(f"{fmt_tokens(x.today_tokens)} today")
        self._ai_codex_sub.setText(
            f"7d: {fmt_tokens(x.week_tokens)} · {x.sessions_today} today" if x.installed else "No ~/.codex logs"
        )

        g = snap.gemini
        ol = f"Ollama: {', '.join(snap.ollama_models[:2])}" if snap.ollama_models else "Ollama: idle"
        self._ai_gem_val.setText(f"{g.sessions_today} active today" if g.installed else "Idle")
        self._ai_gem_sub.setText(f"AGY 7d: {g.week_msgs} · {ol}")

    # ---------------- Shelf & QR Handlers ----------------

    def _pick_shelf_files(self) -> None:
        was_pinned = self._pinned
        self._pinned = True
        files, _ = QFileDialog.getOpenFileNames(self, "Add Files to Pixo Shelf")
        self._pinned = was_pinned
        for f in files:
            if f and f not in self.cfg.shelf_files:
                self.cfg.shelf_files.insert(0, f)
        if files:
            save_config(self.cfg)
            self._refresh_shelf_ui()

    def _clear_shelf(self) -> None:
        self.cfg.shelf_files.clear()
        save_config(self.cfg)
        self._refresh_shelf_ui()

    def _remove_shelf_file(self, path: str) -> None:
        self.cfg.shelf_files = [p for p in self.cfg.shelf_files if p != path]
        save_config(self.cfg)
        self._refresh_shelf_ui()

    def _copy_file_to_clipboard(self, path: str) -> None:
        self._ignore_next_clip = True
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(path)])
        mime.setText(path)
        QApplication.clipboard().setMimeData(mime)

    def _open_shelf_file(self, path: str) -> None:
        try:
            os.startfile(path)
        except Exception:
            pass

    def _on_phone_upload(self, saved_path: str) -> None:
        QTimer.singleShot(0, lambda: self._add_uploaded_file(saved_path))

    def _add_uploaded_file(self, path: str) -> None:
        if path not in self.cfg.shelf_files:
            self.cfg.shelf_files.insert(0, path)
            save_config(self.cfg)
            self._refresh_shelf_ui()
        self._notifs.push("Phone Transfer", f"Received {os.path.basename(path)}", "Saved to Shelf")

    def _toggle_wifi_qr(self) -> None:
        if self._shelf_stack.currentIndex() == 1:
            self._shelf_stack.setCurrentIndex(0)
            return
        url = self._wifi_share.start()
        self._qr_url_lbl.setText(url)
        try:
            self._qr_img.setPixmap(render_qr_pixmap(url, pixel_size=116))
        except Exception as exc:
            self._qr_img.setText(f"QR Error:\n{exc}")
        self._shelf_stack.setCurrentIndex(1)

    def _refresh_shelf_ui(self) -> None:
        while self._shelf_list_lay.count() > 1:
            item = self._shelf_list_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if not self.cfg.shelf_files:
            empty = QLabel("Drag & drop files onto Pixo, or click + Add.")
            empty.setObjectName("muted")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setWordWrap(True)
            empty.setContentsMargins(10, 28, 10, 28)
            self._shelf_list_lay.insertWidget(0, empty)
            return

        for path in self.cfg.shelf_files:
            row = QFrame()
            row.setObjectName("card")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(8, 4, 8, 4)
            rl.setSpacing(5)
            name = os.path.basename(path) or path
            sz = _fmt_size(path)
            lbl = QLabel(f"{name}" + (f" ({sz})" if sz else ""))
            lbl.setStyleSheet("font-size: 11px;")
            lbl.setToolTip(path)
            rl.addWidget(lbl, 1)

            b_copy = QPushButton("Copy")
            b_copy.setFixedHeight(20)
            b_copy.setStyleSheet("font-size: 10px; padding: 1px 6px;")
            b_copy.clicked.connect(lambda _=False, p=path: self._copy_file_to_clipboard(p))
            b_open = QPushButton("Open")
            b_open.setFixedHeight(20)
            b_open.setStyleSheet("font-size: 10px; padding: 1px 6px;")
            b_open.clicked.connect(lambda _=False, p=path: self._open_shelf_file(p))
            b_del = QPushButton("×")
            b_del.setFixedSize(20, 20)
            b_del.clicked.connect(lambda _=False, p=path: self._remove_shelf_file(p))
            rl.addWidget(b_copy)
            rl.addWidget(b_open)
            rl.addWidget(b_del)
            self._shelf_list_lay.insertWidget(self._shelf_list_lay.count() - 1, row)

    # ---------------- Clipboard Handlers (Text & Screenshots) ----------------

    def _on_screenshot_image(self, qimg: QImage, label: str) -> None:
        if qimg.isNull():
            return
        self._add_image_clip(qimg, label)

    def _add_image_clip(self, qimg: QImage, label: str = "Screenshot") -> None:
        thumb = QPixmap.fromImage(qimg).scaled(
            32, 22, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation
        )
        self._clip_items.insert(
            0,
            {
                "kind": "image",
                "text": f"🖼 {label} ({qimg.width()}×{qimg.height()})",
                "image": qimg,
                "thumb": thumb,
                "time": time.strftime("%I:%M %p").lstrip("0"),
                "pinned": False,
            },
        )
        self._clip_items = sorted(self._clip_items, key=lambda x: not x["pinned"])[:15]
        # Keep full-resolution QImage payloads only for the 4 most recent image clips
        img_kept = 0
        for it in self._clip_items:
            if it.get("kind") == "image":
                if img_kept < 4:
                    img_kept += 1
                else:
                    it["image"] = None
        self._refresh_clipboard_ui()

    def _on_clipboard_changed(self) -> None:
        if self._ignore_next_clip:
            self._ignore_next_clip = False
            return
        cb = QApplication.clipboard()
        if cb is None:
            return
        mime = cb.mimeData()
        if mime is not None and mime.hasImage():
            qimg = cb.image()
            if not qimg.isNull():
                # Avoid duplicating if identical dimensions & top item is already just captured
                if self._clip_items and self._clip_items[0].get("kind") == "image":
                    top_img = self._clip_items[0].get("image")
                    if top_img is not None and top_img.size() == qimg.size():
                        return
                self._add_image_clip(qimg, "Clipboard Image")
                return
        txt = cb.text().strip()
        if not txt:
            return
        if self._clip_items and self._clip_items[0].get("kind", "text") == "text" and self._clip_items[0]["text"] == txt:
            return
        pinned = False
        for it in list(self._clip_items):
            if it.get("kind", "text") == "text" and it["text"] == txt:
                pinned = it["pinned"]
                self._clip_items.remove(it)
        self._clip_items.insert(
            0,
            {
                "kind": "text",
                "text": txt,
                "time": time.strftime("%I:%M %p").lstrip("0"),
                "pinned": pinned,
            },
        )
        self._clip_items = sorted(self._clip_items, key=lambda x: not x["pinned"])[:15]
        # Keep full-resolution QImage payloads only for the 4 most recent image clips
        img_kept = 0
        for it in self._clip_items:
            if it.get("kind") == "image":
                if img_kept < 4:
                    img_kept += 1
                else:
                    it["image"] = None
        self._refresh_clipboard_ui()

    def _copy_clip_item(self, item: dict) -> None:
        cb = QApplication.clipboard()
        if cb is None:
            return
        self._ignore_next_clip = True
        if item.get("kind") == "image" and item.get("image") is not None:
            cb.setImage(item["image"])
        else:
            cb.setText(item["text"])

    def _toggle_clip_pin(self, idx: int) -> None:
        if 0 <= idx < len(self._clip_items):
            self._clip_items[idx]["pinned"] = not self._clip_items[idx]["pinned"]
            self._clip_items = sorted(self._clip_items, key=lambda x: not x["pinned"])
            self._refresh_clipboard_ui()

    def _delete_clip_item(self, idx: int) -> None:
        if 0 <= idx < len(self._clip_items):
            self._clip_items.pop(idx)
            self._refresh_clipboard_ui()

    def _clear_clipboard_history(self) -> None:
        self._clip_items = [it for it in self._clip_items if it["pinned"]]
        self._refresh_clipboard_ui()

    def _refresh_clipboard_ui(self) -> None:
        while self._clip_lay.count() > 1:
            it = self._clip_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        query = self._clip_search.text().strip().lower() if hasattr(self, "_clip_search") else ""
        filtered = [
            (idx, item)
            for idx, item in enumerate(self._clip_items)
            if not query or query in item["text"].lower()
        ]
        if not filtered:
            empty = QLabel("Copy text or take a screenshot — clips appear here.")
            empty.setObjectName("muted")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setContentsMargins(10, 28, 10, 28)
            self._clip_lay.insertWidget(0, empty)
            return

        for idx, item in filtered:
            row = QFrame()
            row.setObjectName("card")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(8, 4, 8, 4)
            rl.setSpacing(5)

            if item.get("kind") == "image" and item.get("thumb") is not None:
                thumb_lbl = QLabel()
                thumb_lbl.setFixedSize(32, 22)
                thumb_lbl.setPixmap(item["thumb"])
                thumb_lbl.setStyleSheet("border-radius: 4px;")
                rl.addWidget(thumb_lbl)

            preview = " ".join(item["text"].split())
            if len(preview) > 36:
                preview = preview[:34] + "…"
            lbl = QLabel(preview)
            lbl.setStyleSheet("font-size: 11px;")
            lbl.setToolTip(item["text"][:600])
            ts = QLabel(item["time"])
            ts.setObjectName("muted")
            ts.setStyleSheet("font-size: 9px;")

            b_pin = QPushButton("★" if item["pinned"] else "☆")
            b_pin.setFixedSize(20, 20)
            b_pin.clicked.connect(lambda _=False, i=idx: self._toggle_clip_pin(i))

            b_copy = QPushButton("Copy")
            b_copy.setFixedHeight(20)
            b_copy.setStyleSheet("font-size: 10px; padding: 1px 6px;")
            b_copy.clicked.connect(lambda _=False, it=item: self._copy_clip_item(it))

            b_del = QPushButton("×")
            b_del.setFixedSize(20, 20)
            b_del.clicked.connect(lambda _=False, i=idx: self._delete_clip_item(i))

            rl.addWidget(lbl, 1)
            rl.addWidget(ts)
            rl.addWidget(b_pin)
            rl.addWidget(b_copy)
            rl.addWidget(b_del)
            self._clip_lay.insertWidget(self._clip_lay.count() - 1, row)

    # ---------------- Volume HUD & App Volume Mixer ----------------

    def _on_audio_changed(self, vol_pct: int, muted: bool) -> None:
        self._stats.volume_pct = vol_pct
        self._stats.speaker_muted = muted
        self._sync_dock_state()
        if not self._cap_vol._dragging:
            self._cap_vol.set_value(vol_pct)
        self._m_vol_bar.set_value(vol_pct, muted)
        self._vol_master_bar.set_value(vol_pct, muted)
        self._vol_master_pct.setText("Muted" if muted else f"{vol_pct}%")
        self._btn_vol_mute.setText("Unmute" if muted else "Mute")

        if self._mode in (self.MODE_COMPACT, self.MODE_HIDDEN):
            was_hud = self._vol_hud_active
            self._vol_hud_active = True
            self._vol_hud_timer.start(1600)
            if self._mode == self.MODE_HIDDEN:
                self._set_mode(self.MODE_COMPACT)
            elif not was_hud:
                self._reposition(animate=True)
            self._refresh_pill()

    def _hide_vol_hud(self) -> None:
        if self._vol_hud_active:
            self._vol_hud_active = False
            self._refresh_pill()
            if self._mode == self.MODE_COMPACT:
                want = self._rest_mode()
                if want != self._mode:
                    self._set_mode(want)
                else:
                    self._reposition(animate=True)

    def _on_media_vol_changed(self, pct: int) -> None:
        self._stats.volume_pct = pct
        self._stats.speaker_muted = False
        self._sys_mon.set_master_volume(pct)
        self._m_vol_bar.set_value(pct, False)
        self._vol_master_bar.set_value(pct, False)
        self._vol_master_pct.setText(f"{pct}%")
        if not self._cap_vol._dragging:
            self._cap_vol.set_value(pct)

    def _refresh_volume_mixer(self) -> None:
        if not self._vol_dev_loaded:
            self._vol_dev_loaded = True
            try:
                from PyQt6.QtMultimedia import QMediaDevices

                out_dev = QMediaDevices.defaultAudioOutput()
                if not out_dev.isNull():
                    self._vol_dev_lbl.setText(out_dev.description())
            except Exception:
                pass
        while self._mixer_lay.count() > 1:
            it = self._mixer_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        sessions = self._sys_mon.get_render_sessions()
        if not sessions:
            empty = QLabel("No active per-app audio streams right now.")
            empty.setObjectName("muted")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setContentsMargins(10, 20, 10, 20)
            self._mixer_lay.insertWidget(0, empty)
            return

        for s in sessions:
            row = QFrame()
            row.setObjectName("card")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(8, 5, 8, 5)
            rl.setSpacing(6)

            lbl = QLabel(s.name)
            lbl.setFixedWidth(92)
            lbl.setStyleSheet("font-size: 11px; font-weight: 600;")

            bar = SlimVolumeBar(s.volume_pct, height_px=14, bar_h=4.5)
            bar.set_value(s.volume_pct, s.muted)
            bar.set_colors("#FFFFFF" if not self._theme.is_light else "#1E293B", self._theme.is_light)

            pct_lbl = QLabel("Muted" if s.muted else f"{s.volume_pct}%")
            pct_lbl.setFixedWidth(36)
            pct_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            pct_lbl.setObjectName("muted")
            pct_lbl.setStyleSheet("font-size: 10px; font-weight: 600;")

            def _on_app_vol(val: int, pid=s.pid, plbl=pct_lbl) -> None:
                self._sys_mon.set_app_volume(pid, val)
                plbl.setText(f"{val}%")

            bar.value_changed.connect(_on_app_vol)

            b_m = QPushButton("Unmute" if s.muted else "Mute")
            b_m.setFixedHeight(20)
            b_m.setStyleSheet("font-size: 9px; padding: 1px 6px;")

            def _on_app_mute(_=False, pid=s.pid, btn=b_m, b=bar, plbl=pct_lbl) -> None:
                m = self._sys_mon.toggle_app_mute(pid)
                if m is not None:
                    btn.setText("Unmute" if m else "Mute")
                    b.set_value(b._val, m)
                    plbl.setText("Muted" if m else f"{b._val}%")

            b_m.clicked.connect(_on_app_mute)

            rl.addWidget(lbl)
            rl.addWidget(bar, 1)
            rl.addWidget(pct_lbl)
            rl.addWidget(b_m)
            self._mixer_lay.insertWidget(self._mixer_lay.count() - 1, row)

    # ---------------- Controls, Timer, Weather & Capture ----------------

    def _toggle_spk_mute(self) -> None:
        self._sys_mon.toggle_speaker_mute()

    def toggle_mic_mute(self) -> None:
        muted = self._sys_mon.toggle_mic_mute()
        if muted is not None:
            self.mic_toggled.emit(muted)
            self._notifs.push(
                "Microphone",
                "All microphones muted" if muted else "Microphones unmuted",
                f"{max(1, self._stats.mic_count)} device(s)",
            )
            self._reposition(animate=True)
            self._refresh_pill()

    def _on_brightness_changed(self, pct: int) -> None:
        self._brightness_pct = pct
        set_brightness_pct(pct)

    def _on_power_mode_clicked(self, mode: str) -> None:
        self._power_mode = mode
        set_power_profile(mode)
        self._refresh_power_buttons()

    def _refresh_power_buttons(self) -> None:
        for mode, btn in self._pwr_btns.items():
            if mode == self._power_mode:
                btn.setStyleSheet(
                    "background: #F8FAFC; color: #0F172A; border-radius: 9px; font-weight: 700; font-size: 10px; border: none;"
                )
            else:
                btn.setStyleSheet(
                    "background: transparent; border: none; border-radius: 9px; font-weight: 600; font-size: 10px;"
                )

    def _adjust_focus_minutes(self, delta: int) -> None:
        self._timer_running = False
        mins = max(5, min(90, (self._timer_total_sec // 60) + delta))
        self._timer_total_sec = mins * 60
        self._timer_left_sec = self._timer_total_sec
        self._lbl_ft_sub.setText(f"{mins} min")
        self._btn_timer_play.setText("▶")
        self._timer_ring.set_state(1.0, _fmt_time(self._timer_left_sec), self._theme.accent, self._theme.text_primary)
        self._reposition(animate=True)

    def _toggle_focus_timer(self) -> None:
        if not self._timer_running and self._timer_left_sec <= 0:
            self._timer_left_sec = self._timer_total_sec
        self._timer_running = not self._timer_running
        self._btn_timer_play.setText("⏸" if self._timer_running else "▶")
        self._reposition(animate=True)

    def _on_weather_updated(self, temp: str, summary: str) -> None:
        self._weather_temp = temp
        self._weather_desc = summary
        self._w_temp_lbl.setText(temp.replace("C", ""))
        self._w_desc_lbl.setText(summary)

    def _do_snip(self) -> None:
        self.hide()
        QTimer.singleShot(280, self._capture.launch_snip)
        QTimer.singleShot(1400, self.show)

    def _do_fullscreen_shot(self) -> None:
        self.hide()
        QTimer.singleShot(200, self._finish_fullscreen_shot)

    def _finish_fullscreen_shot(self) -> None:
        self._capture.capture_fullscreen(self.cfg.monitor_index)
        self.show()

    def _on_capture_saved(self, path: str) -> None:
        if path not in self.cfg.shelf_files:
            self.cfg.shelf_files.insert(0, path)
            save_config(self.cfg)
            self._refresh_shelf_ui()
        self._notifs.push("Capture", "Screenshot copied & saved", os.path.basename(path))

    def _do_toggle_record(self) -> None:
        if not self._capture.is_recording:
            self._pinned = False
            self._set_mode(self.MODE_COMPACT)
        self._capture.toggle_recording(self.cfg.monitor_index)

    def _on_rec_started(self) -> None:
        self._rec_elapsed = 0
        self._btn_rec_tile.setText("⏹ Stop\nRecording")
        self._btn_rec_tile.setProperty("active", "true")
        self._btn_rec_tile.style().unpolish(self._btn_rec_tile)
        self._btn_rec_tile.style().polish(self._btn_rec_tile)
        self._reposition(animate=True)
        self._refresh_pill()

    def _on_rec_tick(self, sec: int) -> None:
        self._rec_elapsed = sec
        QTimer.singleShot(0, self._refresh_pill)

    def _on_recording_saved(self, path: str) -> None:
        self._btn_rec_tile.setText("⏺ Record\nMP4 20fps")
        self._btn_rec_tile.setProperty("active", "false")
        self._btn_rec_tile.style().unpolish(self._btn_rec_tile)
        self._btn_rec_tile.style().polish(self._btn_rec_tile)
        if path not in self.cfg.shelf_files:
            self.cfg.shelf_files.insert(0, path)
            save_config(self.cfg)
            self._refresh_shelf_ui()
        self._notifs.push("Recorder", "Screen recording saved", os.path.basename(path))
        self._reposition(animate=True)
        self._refresh_pill()

    def _do_color_pick(self) -> None:
        self._notifs.push("Capture", "Hover target pixel...", "Sampling in 1.5s")
        QTimer.singleShot(1500, self._capture.pick_cursor_color)

    def _on_color_picked(self, hex_code: str) -> None:
        self._notifs.push("Capture", f"Copied {hex_code}", "Copied to clipboard")

    def _on_notes_changed(self) -> None:
        self.cfg.notes = self._notes_edit.toPlainText()
        save_config(self.cfg)

    # ---------------- Device Test & Apps Using Mic Handlers ----------------

    def _refresh_test_devices(self) -> None:
        self._cmb_mic_dev.blockSignals(True)
        self._cmb_mic_dev.clear()
        for idx, name in self._dev_test.list_input_devices():
            self._cmb_mic_dev.addItem(name, idx)
        self._cmb_mic_dev.blockSignals(False)

        self._cmb_cam_dev.blockSignals(True)
        self._cmb_cam_dev.clear()
        cams = self._dev_test.list_cameras()
        if cams:
            for i, cname in enumerate(cams):
                self._cmb_cam_dev.addItem(cname, i)
            self._cam_status_lbl.setText(f"{len(cams)} cam(s)")
        else:
            self._cmb_cam_dev.addItem("No camera detected", -1)
            self._cam_status_lbl.setText("No webcam")
        self._cmb_cam_dev.blockSignals(False)

    def _on_mic_test_device_changed(self) -> None:
        if self._mode == self.MODE_EXPANDED and self._current_tab == self.TAB_TEST:
            self._dev_test.start_mic_monitor(self._cmb_mic_dev.currentData())

    def _on_mic_echo_clicked(self) -> None:
        self._dev_test.record_and_playback_mic(self._cmb_mic_dev.currentData())

    def _toggle_camera_test(self) -> None:
        if self._btn_cam_toggle.text().startswith("Start"):
            cam_idx = self._cmb_cam_dev.currentData()
            if cam_idx is None or cam_idx < 0:
                self._cam_status_lbl.setText("No webcam")
                return
            self._dev_test.start_camera(int(cam_idx))
            self._btn_cam_toggle.setText("Stop Cam")
        else:
            self._dev_test.stop_camera()
            self._cam_preview.clear()
            self._cam_preview.setText("Cam Off")
            self._cam_status_lbl.setText("Stopped")
            self._btn_cam_toggle.setText("Start Cam")

    def _on_camera_frame(self, img: QImage) -> None:
        pix = QPixmap.fromImage(img).scaled(
            self._cam_preview.size(),
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._cam_preview.setPixmap(pix)

    def _refresh_mic_apps_ui(self) -> None:
        active, recent = self._sys_mon.get_mic_apps()
        while self._mic_apps_lay.count() > 1:
            it = self._mic_apps_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        if active:
            hdr = QLabel("ACTIVE NOW")
            hdr.setStyleSheet("font-size: 9px; font-weight: 700; color: #34D399;")
            self._mic_apps_lay.insertWidget(self._mic_apps_lay.count() - 1, hdr)
            for app_name in active:
                row = QLabel(f"● {app_name}")
                row.setStyleSheet("font-size: 10px; font-weight: 600;")
                self._mic_apps_lay.insertWidget(self._mic_apps_lay.count() - 1, row)
        else:
            none_lbl = QLabel("No active mic apps")
            none_lbl.setObjectName("muted")
            none_lbl.setStyleSheet("font-size: 10px;")
            none_lbl.setWordWrap(True)
            self._mic_apps_lay.insertWidget(self._mic_apps_lay.count() - 1, none_lbl)

        if recent:
            rhdr = QLabel("RECENT")
            rhdr.setObjectName("muted")
            rhdr.setStyleSheet("font-size: 9px; font-weight: 700; margin-top: 4px;")
            self._mic_apps_lay.insertWidget(self._mic_apps_lay.count() - 1, rhdr)
            for app_name in recent:
                row = QLabel(f"○ {app_name}")
                row.setObjectName("muted")
                row.setStyleSheet("font-size: 10px;")
                self._mic_apps_lay.insertWidget(self._mic_apps_lay.count() - 1, row)

    # ---------------- Settings & Theme Handlers ----------------

    def _apply_theme(self) -> None:
        self._theme = get_theme(self.cfg.theme)
        self.setStyleSheet(build_stylesheet(self._theme))
        accent = self._media_accent if (self._media.active and self._media_art_pix is not None) else self._theme.accent
        self._pill_spec.set_accent(QColor(accent).name())
        self._m_spec.set_accent(QColor(accent).name())
        self._m_seek.set_colors(accent, self._theme.is_light)
        self._m_vol_bar.set_colors("#FFFFFF", self._theme.is_light)
        self._vol_master_bar.set_colors("#FFFFFF", self._theme.is_light)
        self._pill_vol_bar.set_colors("#FFFFFF", self._theme.is_light)
        self._cap_bright.set_light_mode(self._theme.is_light)
        self._cap_vol.set_light_mode(self._theme.is_light)
        self._cal_card.refresh_date(self._theme.accent)
        self._tile_theme.setText(f"Theme\n{self._theme.name}")
        self._btn_prev.setIcon(draw_icon("prev", self._theme.text_secondary, 20))
        self._btn_play.setIcon(draw_icon("pause" if self._media.is_playing else "play", self._theme.text_primary, 22))
        self._btn_next.setIcon(draw_icon("next", self._theme.text_secondary, 20))
        self._btn_m_vol.setIcon(draw_icon("volume", self._theme.text_secondary, 15))
        for i, btn in enumerate(self._nav_btns):
            btn.set_active(i == self._current_tab, self._theme.text_secondary, self._theme.text_primary)
        if self._media.active and self._media.title:
            badge_border = "#F4F6FA" if self._theme.is_light else "#0B0C10"
            self._m_app_badge.setPixmap(
                draw_app_badge(self._media.app_display, self._media.app, size=22, border_color=badge_border)
            )
        self._update_tint_target()
        self._dock.apply_theme(self.cfg.theme)
        if self._dock_customizer is not None:
            self._dock_customizer.apply_theme(self.cfg.theme)
        self.update()

    def _cycle_theme(self) -> None:
        keys = list(THEMES.keys())
        nxt = keys[(keys.index(self.cfg.theme) + 1) % len(keys)]
        self.cfg.theme = nxt
        idx = self._cmb_theme.findData(nxt)
        if idx >= 0:
            self._cmb_theme.blockSignals(True)
            self._cmb_theme.setCurrentIndex(idx)
            self._cmb_theme.blockSignals(False)
        save_config(self.cfg)
        self._apply_theme()

    def _on_theme_changed(self) -> None:
        self.cfg.theme = self._cmb_theme.currentData()
        save_config(self.cfg)
        self._apply_theme()

    def _on_pet_changed(self) -> None:
        self.cfg.pet = self._cmb_pet.currentData()
        self._pill_pet.set_pet(self.cfg.pet)
        self._hdr_pet.set_pet(self.cfg.pet)
        save_config(self.cfg)
        self._refresh_pill()

    def _on_pos_changed(self) -> None:
        self.cfg.monitor_index = int(self._cmb_mon.currentData() or 0)
        self.cfg.notch_position = self._cmb_notch_pos.currentData() or "top"
        self.cfg.top_offset = int(self._spn_offset.value())
        save_config(self.cfg)
        self._reposition(animate=True)
        self._dock._sync_visibility_and_geometry()

    def _on_city_apply(self) -> None:
        self.cfg.weather_city = self._edt_city.text().strip()
        save_config(self.cfg)
        self._online.fetch_weather(self.cfg.weather_city)

    def _on_ai_goal_changed(self, val: int) -> None:
        self.cfg.ai_daily_token_limit = int(val)
        save_config(self.cfg)
        self._on_ai_usage_updated(self._ai_snap)

    def _on_toggles_changed(self) -> None:
        self.cfg.auto_hide_idle = self._chk_autohide.isChecked()
        self.cfg.auto_gaming_strip = self._chk_gaming.isChecked()
        self.cfg.game_click_through = self._chk_game_lock.isChecked()
        self.cfg.perf_show_cpu = self._chk_perf_cpu.isChecked()
        self.cfg.perf_show_ram = self._chk_perf_ram.isChecked()
        self.cfg.perf_show_gpu = self._chk_perf_gpu.isChecked()
        self.cfg.perf_show_fps = self._chk_perf_fps.isChecked()
        self.cfg.perf_show_cpu_temp = self._chk_perf_cput.isChecked()
        self.cfg.perf_show_gpu_temp = self._chk_perf_gput.isChecked()
        self.cfg.perf_show_clock = self._chk_perf_clock.isChecked()
        self.cfg.enable_audio_visualizer = self._chk_viz.isChecked()
        self._audio_viz.set_enabled(self.cfg.enable_audio_visualizer)
        if self.cfg.enable_audio_visualizer:
            self._audio_viz.start()
        self._apply_perf_visibility()
        self._sync_click_through()
        if self._mode == self.MODE_SLIM:
            self._reposition(animate=True)
        save_config(self.cfg)

    def _on_startup_toggled(self, checked: bool) -> None:
        ok = set_startup_enabled(checked, self.project_root)
        if ok:
            self.cfg.launch_at_startup = checked
            save_config(self.cfg)

    def _sync_dock_state(self) -> None:
        if self.cfg.dock_enabled and self.cfg.dock_auto_hide_taskbar and hasattr(self, "_taskbar_ctrl"):
            self._taskbar_ctrl.enforce_hidden()
        self._dock.update_system_state(
            self._stats.volume_pct,
            self._stats.speaker_muted,
            self._notifs.unread_count,
            self._stats.fullscreen_active,
            self._stats.game_fullscreen_active,
        )

    def _open_from_dock(self, tab_index: int) -> None:
        self._pinned = True
        self._btn_pin.setText("Pinned")
        self._btn_pin.setObjectName("accent")
        self._apply_theme()
        self._switch_tab(tab_index)
        self._set_mode(self.MODE_EXPANDED)

    def _step_master_volume(self, step_dir: int) -> None:
        nxt = max(0, min(100, int(self._stats.volume_pct) + step_dir * 4))
        self._on_media_vol_changed(nxt)

    def _on_dock_tray_overflow(self) -> None:
        self._dock.show_app_drawer_menu()
        self._sync_dock_state()

    def _apply_taskbar_autohide(self, on: bool) -> None:
        self._taskbar_ctrl.set_autohide(bool(on and self.cfg.dock_enabled))

    def _on_dock_toggles_changed(self) -> None:
        self.cfg.dock_enabled = self._chk_dock_enabled.isChecked()
        self.cfg.dock_auto_hide_taskbar = self._chk_dock_tb.isChecked()
        save_config(self.cfg)
        self._dock.set_enabled(self.cfg.dock_enabled)
        self._apply_taskbar_autohide(self.cfg.dock_auto_hide_taskbar)

    def toggle_dock(self) -> None:
        self._chk_dock_enabled.setChecked(not self.cfg.dock_enabled)

    def open_dock_customizer(self) -> None:
        if self._dock_customizer is None:
            self._dock_customizer = DockCustomizerDialog(
                self.cfg,
                self._dock,
                on_taskbar_toggle=self._apply_taskbar_autohide,
                parent=None,
            )
            self._dock_customizer.settings_changed.connect(self._sync_dock_checkboxes)
        else:
            self._dock_customizer.apply_theme(self.cfg.theme)
        self._dock_customizer.show()
        self._dock_customizer.raise_()
        self._dock_customizer.activateWindow()

    def _sync_dock_checkboxes(self) -> None:
        for chk, val in (
            (self._chk_dock_enabled, self.cfg.dock_enabled),
            (self._chk_dock_tb, self.cfg.dock_auto_hide_taskbar),
        ):
            chk.blockSignals(True)
            chk.setChecked(val)
            chk.blockSignals(False)

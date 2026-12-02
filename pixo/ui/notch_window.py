"""Main floating Dynamic Island / Notch window for Pixo."""

from __future__ import annotations

import os
import time
from typing import List, Optional, Tuple

from PyQt6.QtCore import (
    QEasingCurve,
    QMimeData,
    QPropertyAnimation,
    QRect,
    QSize,
    Qt,
    QTimer,
    QUrl,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QGuiApplication,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from pixo.config import NotchConfig, save_config, set_startup_enabled
from pixo.services.audio_viz import AudioSpectrumMonitor
from pixo.services.capture_service import CaptureService
from pixo.services.device_test_service import DeviceTestService
from pixo.services.media_service import MediaInfo, MediaService
from pixo.services.notifications_service import NotchNotification, NotificationsService
from pixo.services.online_info import OnlineInfoService
from pixo.services.system_stats import (
    SystemMonitor,
    SystemStats,
    get_brightness_pct,
    get_power_profile,
    set_brightness_pct,
    set_power_profile,
)
from pixo.services.wifi_share import WifiShareServer
from pixo.ui.icons import draw_icon
from pixo.ui.pixel_pets import PET_LABELS, PixelPetWidget
from pixo.ui.themes import THEMES, build_stylesheet, get_theme
from pixo.ui.widgets import (
    CalendarCard,
    CircularTimerRing,
    MicVuMeter,
    SeekBar,
    SpectrumWidget,
    ThinMetricLine,
    VerticalCapsuleSlider,
    rounded_pixmap,
)
from pixo.utils.qr import render_qr_pixmap


def _fmt_time(sec: int) -> str:
    sec = max(0, int(sec))
    m, s = divmod(sec, 60)
    h, m = divmod(m, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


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
    """Crisp icon tab button with an active dot indicator underneath."""

    clicked = pyqtSignal()

    def __init__(self, icon_kind: str, tooltip: str, parent=None) -> None:
        super().__init__(parent)
        self._kind = icon_kind
        self._active = False
        self._badge = False
        self._hovered = False
        self.setToolTip(tooltip)
        self.setFixedSize(34, 30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(2)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._icon_lbl = QLabel()
        self._icon_lbl.setFixedSize(20, 20)
        self._icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self._icon_lbl, 0, Qt.AlignmentFlag.AlignCenter)

        self._dot = QLabel()
        self._dot.setFixedSize(4, 4)
        self._dot.setStyleSheet("border-radius: 2px; background: transparent;")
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
        self._icon_lbl.setPixmap(draw_icon(self._kind, col, 18).pixmap(18, 18))
        self._dot.setStyleSheet(
            f"border-radius: 2px; background: {active_col if self._active else 'transparent'};"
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
            p.drawRoundedRect(1, 0, self.width() - 2, self.height() - 4, 8, 8)
        if self._badge:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#FB7185"))
            p.drawEllipse(self.width() - 9, 3, 5, 5)
        p.end()


class NotchWindow(QWidget):
    mic_toggled = pyqtSignal(bool)
    config_changed = pyqtSignal()

    MODE_COMPACT = "compact"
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
    TAB_SETTINGS = 8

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

        self._media = MediaInfo()
        self._media_art_pix: Optional[QPixmap] = None
        self._last_art_key = ""
        self._stats = SystemStats()
        self._prev_mic_apps: set[str] = set()
        self._last_mic_scan = 0.0
        self._power_mode = "balanced"
        self._brightness_pct: Optional[int] = None

        self._lyrics_key = ""
        self._lyrics_lines: List[Tuple[int, str]] = []

        # Focus Timer state
        self._timer_total_sec = 25 * 60
        self._timer_left_sec = 25 * 60
        self._timer_running = False

        # Clipboard history: list of (text, timestamp_str, pinned)
        self._clip_items: List[dict] = []
        self._ignore_next_clip = False

        # Weather text
        self._weather_temp = "--°"
        self._weather_desc = "Loading..."

        # Recording pill state
        self._rec_elapsed = 0

        # Toast banner state
        self._toast_text = ""

        # Services
        self._sys_mon = SystemMonitor()
        self._media_svc = MediaService(self)
        self._audio_viz = AudioSpectrumMonitor(num_bars=12, parent=self)
        self._online = OnlineInfoService(self)
        self._notifs = NotificationsService(self)
        self._capture = CaptureService(self)
        self._dev_test = DeviceTestService(self)
        self._wifi_share = WifiShareServer(
            get_files=lambda: list(self.cfg.shelf_files),
            on_file_uploaded=self._on_phone_upload,
        )

        self._setup_window()
        self._build_ui()
        self._apply_theme()
        self._connect_signals()
        self._start_services()
        self._switch_tab(self.TAB_WIDGETS)
        self._reposition(animate=False)

    # ---------------- Window & Painting ----------------

    def _setup_window(self) -> None:
        self.setWindowTitle("Pixo")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAcceptDrops(True)

        self._anim = QPropertyAnimation(self, b"geometry", self)
        self._anim.setDuration(220)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._collapse_timer = QTimer(self)
        self._collapse_timer.setSingleShot(True)
        self._collapse_timer.timeout.connect(self._maybe_collapse)

        self._expand_delay_timer = QTimer(self)
        self._expand_delay_timer.setSingleShot(True)
        self._expand_delay_timer.timeout.connect(self._on_hover_expand)

        self._toast_clear_timer = QTimer(self)
        self._toast_clear_timer.setSingleShot(True)
        self._toast_clear_timer.timeout.connect(self._clear_toast_banner)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = self.rect().adjusted(2, 2, -2, -2)
        radius = (
            min(rect.height() / 2.0, 18.0)
            if self._mode != self.MODE_EXPANDED
            else 22.0
        )

        path = QPainterPath()
        path.addRoundedRect(
            float(rect.x()),
            float(rect.y()),
            float(rect.width()),
            float(rect.height()),
            radius,
            radius,
        )

        grad = QLinearGradient(0, rect.top(), 0, rect.bottom())
        r1, g1, b1, a1 = self._theme.bg_rgba
        r2, g2, b2, a2 = self._theme.bg_secondary_rgba
        grad.setColorAt(0.0, QColor(r1, g1, b1, a1))
        grad.setColorAt(1.0, QColor(r2, g2, b2, a2))

        p.setBrush(QBrush(grad))
        if self._drag_hover:
            pen = QPen(QColor(self._theme.accent), 2.0)
        else:
            br, bg, bb, ba = self._theme.border_rgba
            pen = QPen(QColor(br, bg, bb, ba), 1.0)
        p.setPen(pen)
        p.drawPath(path)

        if not self._theme.is_light:
            p.setPen(QPen(QColor(255, 255, 255, 22), 1.0))
            p.drawLine(
                int(rect.left() + radius),
                rect.top() + 1,
                int(rect.right() - radius),
                rect.top() + 1,
            )
        p.end()

    # ---------------- UI Construction ----------------

    def _build_ui(self) -> None:
        self._root = QVBoxLayout(self)
        self._root.setContentsMargins(10, 4, 10, 6)
        self._root.setSpacing(0)

        # 1. Compact Pill Widget
        # Idle -> ONLY Cat + Time (+ optional tiny dot if mic muted/in-use)
        # Media -> Album art + Track Title · Artist + Spectrum
        # Recording -> Red REC dot + Timer
        self._compact_w = QWidget()
        c_lay = QHBoxLayout(self._compact_w)
        c_lay.setContentsMargins(8, 0, 8, 0)
        c_lay.setSpacing(8)

        self._pill_dot = QLabel()
        self._pill_dot.setFixedSize(7, 7)
        self._pill_dot.setVisible(False)
        c_lay.addWidget(self._pill_dot)

        self._pill_pet = PixelPetWidget(self.cfg.pet, px_size=20)
        c_lay.addWidget(self._pill_pet)

        self._pill_art = QLabel()
        self._pill_art.setFixedSize(20, 20)
        self._pill_art.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._pill_art.setVisible(False)
        c_lay.addWidget(self._pill_art)

        self._pill_title = QLabel("12:00")
        self._pill_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._pill_title.setStyleSheet("font-weight: 600; font-size: 12px;")
        c_lay.addWidget(self._pill_title, 1)

        self._pill_rec_lbl = QLabel("")
        self._pill_rec_lbl.setVisible(False)
        self._pill_rec_lbl.setStyleSheet(
            "font-size: 11px; font-weight: 700; color: #FFFFFF; background: #E11D48; padding: 1px 7px; border-radius: 7px;"
        )
        c_lay.addWidget(self._pill_rec_lbl)

        self._pill_spec = SpectrumWidget(num_bars=6, compact=True)
        self._pill_spec.setVisible(False)
        c_lay.addWidget(self._pill_spec)

        self._root.addWidget(self._compact_w)

        # 2. Slim Gaming Strip Widget
        self._slim_w = QWidget()
        self._slim_w.setVisible(False)
        s_lay = QHBoxLayout(self._slim_w)
        s_lay.setContentsMargins(10, 0, 10, 0)
        s_lay.setSpacing(12)

        self._slim_cpu = QLabel("CPU 0%")
        self._slim_ram = QLabel("RAM 0%")
        self._slim_net = QLabel("↓ 0 KB/s")
        self._slim_media = QLabel("")
        self._slim_media.setMaximumWidth(120)
        self._slim_clock = QLabel("12:00")
        for lbl in (self._slim_cpu, self._slim_ram, self._slim_net, self._slim_clock):
            lbl.setStyleSheet("font-size: 11px; font-weight: 600;")
        self._slim_media.setObjectName("muted")
        s_lay.addWidget(self._slim_cpu)
        s_lay.addWidget(self._slim_ram)
        s_lay.addWidget(self._slim_net)
        s_lay.addStretch()
        s_lay.addWidget(self._slim_media)
        s_lay.addWidget(self._slim_clock)
        self._root.addWidget(self._slim_w)

        # 3. Expanded Hub Widget
        self._exp_w = QWidget()
        self._exp_w.setVisible(False)
        e_lay = QVBoxLayout(self._exp_w)
        e_lay.setContentsMargins(4, 3, 4, 4)
        e_lay.setSpacing(6)

        # Clean Icon Navigation Header
        nav = QHBoxLayout()
        nav.setContentsMargins(4, 0, 4, 0)
        nav.setSpacing(2)

        self._hdr_dot = QLabel()
        self._hdr_dot.setFixedSize(7, 7)
        self._hdr_dot.setStyleSheet("border-radius: 3.5px; background: #F59E0B;")
        nav.addWidget(self._hdr_dot)
        nav.addSpacing(4)
        self._hdr_pet = PixelPetWidget(self.cfg.pet, px_size=18)
        nav.addWidget(self._hdr_pet)

        nav.addStretch()

        tab_specs = [
            ("media", "Now Playing & Lyrics"),
            ("bell", "Notifications"),
            ("shelf", "File Shelf & Phone QR"),
            ("clipboard", "Clipboard History"),
            ("widgets", "Widgets Dashboard"),
            ("controls", "Quick Controls"),
            ("capture", "Screenshot, Snip & Record"),
            ("test", "Test Mic, Audio, Camera & Active Apps"),
        ]
        self._nav_btns: List[_NavIconButton] = []
        for idx, (kind, tip) in enumerate(tab_specs):
            b = _NavIconButton(kind, tip)
            b.clicked.connect(lambda i=idx: self._switch_tab(i))
            nav.addWidget(b)
            self._nav_btns.append(b)

        sep = QFrame()
        sep.setFixedSize(1, 14)
        sep.setStyleSheet("background: rgba(148, 163, 184, 0.3); margin: 0 3px;")
        nav.addWidget(sep)

        b_set = _NavIconButton("settings", "Settings")
        b_set.clicked.connect(lambda: self._switch_tab(self.TAB_SETTINGS))
        nav.addWidget(b_set)
        self._nav_btns.append(b_set)

        nav.addStretch()

        self._btn_pin = QPushButton("Pin")
        self._btn_pin.setFixedHeight(22)
        self._btn_pin.setStyleSheet("font-size: 10px; padding: 2px 7px; border-radius: 7px;")
        self._btn_pin.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_pin.clicked.connect(self._toggle_pin)
        nav.addWidget(self._btn_pin)

        e_lay.addLayout(nav)

        # Floating Toast Banner inside expanded header (auto-hides)
        self._toast_banner = QFrame()
        self._toast_banner.setVisible(False)
        self._toast_banner.setStyleSheet(
            "background: rgba(255,255,255,0.08); border: 1px solid rgba(255,255,255,0.12); border-radius: 10px;"
        )
        tb_lay = QHBoxLayout(self._toast_banner)
        tb_lay.setContentsMargins(10, 4, 10, 4)
        self._toast_lbl = QLabel("")
        self._toast_lbl.setStyleSheet("font-size: 11px; font-weight: 600;")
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
        self._stack.addWidget(self._build_settings_tab())    # 8
        e_lay.addWidget(self._stack, 1)

        self._root.addWidget(self._exp_w)

    # ---------------- Tab 0: Media ----------------

    def _build_media_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(8)

        card = QFrame()
        card.setObjectName("card")
        cl = QHBoxLayout(card)
        cl.setContentsMargins(12, 10, 12, 10)
        cl.setSpacing(12)

        self._m_art = QLabel("♪")
        self._m_art.setFixedSize(68, 68)
        self._m_art.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._m_art.setStyleSheet(
            "background: rgba(129,140,248,0.18); border-radius: 14px; font-size: 28px;"
        )
        cl.addWidget(self._m_art)

        meta = QVBoxLayout()
        meta.setSpacing(3)
        top_row = QHBoxLayout()
        self._m_title = QLabel("Nothing Playing")
        self._m_title.setObjectName("title")
        self._m_app = QLabel("Idle")
        self._m_app.setObjectName("muted")
        self._m_app.setStyleSheet("font-size: 10px; font-weight: 700;")
        top_row.addWidget(self._m_title, 1)
        top_row.addWidget(self._m_app)
        meta.addLayout(top_row)

        self._m_artist = QLabel("Play music in Spotify, Chrome, Edge, or VLC")
        self._m_artist.setObjectName("muted")
        meta.addWidget(self._m_artist)

        self._m_seek = SeekBar()
        self._m_seek.seek_requested.connect(self._media_svc.seek)
        meta.addWidget(self._m_seek)

        time_row = QHBoxLayout()
        self._m_pos = QLabel("00:00")
        self._m_pos.setObjectName("muted")
        self._m_pos.setStyleSheet("font-size: 10px;")
        self._m_dur = QLabel("00:00")
        self._m_dur.setObjectName("muted")
        self._m_dur.setStyleSheet("font-size: 10px;")
        time_row.addWidget(self._m_pos)
        time_row.addStretch()
        time_row.addWidget(self._m_dur)
        meta.addLayout(time_row)

        cl.addLayout(meta, 1)
        lay.addWidget(card)

        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(8)
        self._btn_prev = QPushButton("⏮")
        self._btn_play = QPushButton("▶  Play")
        self._btn_play.setObjectName("accent")
        self._btn_next = QPushButton("⏭")
        for b in (self._btn_prev, self._btn_play, self._btn_next):
            b.setFixedHeight(32)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_prev.setFixedWidth(42)
        self._btn_next.setFixedWidth(42)
        self._btn_play.setMinimumWidth(92)
        self._btn_prev.clicked.connect(self._media_svc.prev_track)
        self._btn_play.clicked.connect(self._media_svc.play_pause)
        self._btn_next.clicked.connect(self._media_svc.next_track)
        ctrl_row.addWidget(self._btn_prev)
        ctrl_row.addWidget(self._btn_play)
        ctrl_row.addWidget(self._btn_next)

        self._m_spec = SpectrumWidget(num_bars=12, compact=False)
        ctrl_row.addWidget(self._m_spec, 1)
        lay.addLayout(ctrl_row)

        lyr_card = QFrame()
        lyr_card.setObjectName("card")
        ll = QVBoxLayout(lyr_card)
        ll.setContentsMargins(10, 7, 10, 7)
        self._m_lyric = QLabel("Synced lyrics appear here while music plays.")
        self._m_lyric.setObjectName("muted")
        self._m_lyric.setWordWrap(True)
        self._m_lyric.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ll.addWidget(self._m_lyric)
        lay.addWidget(lyr_card, 1)
        return w

    # ---------------- Tab 1: Notifications ----------------

    def _build_notif_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(6)

        bar = QHBoxLayout()
        lbl = QLabel("Notifications")
        lbl.setObjectName("title")
        self._btn_dnd = QPushButton("DND: Off")
        self._btn_dnd.setFixedHeight(24)
        self._btn_dnd.clicked.connect(self._toggle_dnd)
        btn_clr = QPushButton("Clear All")
        btn_clr.setFixedHeight(24)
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
        self._notif_lay.setContentsMargins(0, 0, 4, 0)
        self._notif_lay.setSpacing(6)
        self._notif_lay.addStretch()
        scroll.setWidget(self._notif_host)
        lay.addWidget(scroll, 1)

        self._refresh_notifications_ui()
        return w

    # ---------------- Tab 2: File Shelf & QR ----------------

    def _build_shelf_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(6)
        btn_add = QPushButton("+ Add Files")
        btn_add.setFixedHeight(26)
        btn_add.clicked.connect(self._pick_shelf_files)
        btn_clear = QPushButton("Clear")
        btn_clear.setFixedHeight(26)
        btn_clear.clicked.connect(self._clear_shelf)
        self._btn_qr = QPushButton("Phone Transfer (QR)")
        self._btn_qr.setObjectName("accent")
        self._btn_qr.setFixedHeight(26)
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
        self._shelf_list_lay.setContentsMargins(0, 0, 4, 0)
        self._shelf_list_lay.setSpacing(5)
        self._shelf_list_lay.addStretch()
        scroll.setWidget(self._shelf_list_host)
        self._shelf_stack.addWidget(scroll)

        qr_card = QFrame()
        qr_card.setObjectName("card")
        ql = QHBoxLayout(qr_card)
        ql.setContentsMargins(12, 10, 12, 10)
        ql.setSpacing(12)

        self._qr_img = QLabel()
        self._qr_img.setFixedSize(148, 148)
        self._qr_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._qr_img.setStyleSheet("background: #FFFFFF; border-radius: 10px; padding: 4px;")
        ql.addWidget(self._qr_img)

        qinfo = QVBoxLayout()
        qinfo.setSpacing(6)
        qtitle = QLabel("Phone <-> PC Wi-Fi Transfer")
        qtitle.setObjectName("title")
        qdesc = QLabel(
            "Scan with your phone camera (same Wi-Fi) to download Shelf files or upload photos straight to your PC."
        )
        qdesc.setObjectName("muted")
        qdesc.setWordWrap(True)
        self._qr_url_lbl = QLabel("")
        self._qr_url_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._qr_url_lbl.setStyleSheet("font-size: 11px;")
        btn_back = QPushButton("Back to Files")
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
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(6)
        self._clip_search = QLineEdit()
        self._clip_search.setPlaceholderText("Search clipboard history...")
        self._clip_search.textChanged.connect(lambda _: self._refresh_clipboard_ui())
        btn_clr = QPushButton("Clear")
        btn_clr.setFixedHeight(26)
        btn_clr.clicked.connect(self._clear_clipboard_history)
        top.addWidget(self._clip_search, 1)
        top.addWidget(btn_clr)
        lay.addLayout(top)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self._clip_host = QWidget()
        self._clip_lay = QVBoxLayout(self._clip_host)
        self._clip_lay.setContentsMargins(0, 0, 4, 0)
        self._clip_lay.setSpacing(5)
        self._clip_lay.addStretch()
        scroll.setWidget(self._clip_host)
        lay.addWidget(scroll, 1)
        self._refresh_clipboard_ui()
        return w

    # ---------------- Tab 4: Widgets Dashboard (Bento 2x2) ----------------

    def _build_widgets_tab(self) -> QWidget:
        w = QWidget()
        grid = QGridLayout(w)
        grid.setContentsMargins(2, 2, 2, 2)
        grid.setSpacing(8)

        # Top-Left: Calendar Card
        self._cal_card = CalendarCard()
        grid.addWidget(self._cal_card, 0, 0)

        # Top-Right: Focus Timer Ring Card
        tcard = QFrame()
        tcard.setObjectName("card")
        tl = QHBoxLayout(tcard)
        tl.setContentsMargins(11, 9, 11, 9)
        tl.setSpacing(10)

        self._timer_ring = CircularTimerRing()
        tl.addWidget(self._timer_ring)

        tr = QVBoxLayout()
        tr.setSpacing(4)
        lbl_ft = QLabel("Focus timer")
        lbl_ft.setObjectName("title")
        self._lbl_ft_sub = QLabel("25 min session")
        self._lbl_ft_sub.setObjectName("muted")
        self._lbl_ft_sub.setStyleSheet("font-size: 11px;")

        tbtns = QHBoxLayout()
        tbtns.setSpacing(5)
        self._btn_timer_play = QPushButton("▶")
        self._btn_timer_play.setFixedSize(28, 28)
        self._btn_timer_play.setStyleSheet(
            "background: #F8FAFC; color: #0F172A; border-radius: 14px; font-weight: 700; padding: 0;"
        )
        self._btn_timer_play.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_timer_play.clicked.connect(self._toggle_focus_timer)

        btn_minus = QPushButton("−")
        btn_minus.setFixedSize(26, 26)
        btn_minus.setStyleSheet("border-radius: 13px; padding: 0;")
        btn_minus.clicked.connect(lambda: self._adjust_focus_minutes(-5))

        btn_plus = QPushButton("+")
        btn_plus.setFixedSize(26, 26)
        btn_plus.setStyleSheet("border-radius: 13px; padding: 0;")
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

        # Bottom-Left: Weather Card
        wcard = QFrame()
        wcard.setObjectName("card")
        wl = QVBoxLayout(wcard)
        wl.setContentsMargins(12, 9, 12, 9)
        wl.setSpacing(6)

        wtop = QHBoxLayout()
        self._w_temp_lbl = QLabel("--°")
        self._w_temp_lbl.setStyleSheet("font-size: 28px; font-weight: 700;")
        self._w_glyph = QLabel("☀")
        self._w_glyph.setStyleSheet("font-size: 22px;")
        wtop.addWidget(self._w_temp_lbl)
        wtop.addStretch()
        wtop.addWidget(self._w_glyph)
        wl.addLayout(wtop)

        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet("background: rgba(148, 163, 184, 0.22);")
        wl.addWidget(line)

        self._w_desc_lbl = QLabel("Fetching local weather...")
        self._w_desc_lbl.setObjectName("muted")
        self._w_desc_lbl.setStyleSheet("font-size: 11px;")
        wl.addWidget(self._w_desc_lbl)
        grid.addWidget(wcard, 1, 0)

        # Bottom-Right: System Telemetry Lines Card
        scard = QFrame()
        scard.setObjectName("card")
        sl = QVBoxLayout(scard)
        sl.setContentsMargins(12, 8, 12, 8)
        sl.setSpacing(3)

        self._line_cpu = ThinMetricLine("CPU", "#F8FAFC")
        self._line_dsk = ThinMetricLine("DISK", "#C084FC")
        self._line_ram = ThinMetricLine("RAM", "#F59E0B")
        self._lbl_net_row = QLabel("↓ 0 KB/s    ↑ 0 KB/s")
        self._lbl_net_row.setObjectName("muted")
        self._lbl_net_row.setStyleSheet("font-size: 11px; font-weight: 600;")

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

    # ---------------- Tab 5: Quick Controls (Screenshot 1 Bento) ----------------

    def _build_controls_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(8)

        # Left: Two tall vertical capsules (Brightness & Volume)
        self._cap_bright = VerticalCapsuleSlider("☀", 75)
        self._cap_bright.value_changed.connect(self._on_brightness_changed)
        self._cap_vol = VerticalCapsuleSlider("🔊", 60)
        self._cap_vol.value_changed.connect(self._sys_mon.set_master_volume)
        top.addWidget(self._cap_bright)
        top.addWidget(self._cap_vol)

        # Right: 2x3 Quick Toggle Bento Grid
        tgrid = QGridLayout()
        tgrid.setSpacing(7)

        self._tile_mic = self._make_tile("Mic (PC-Wide)", "All Active", self.toggle_mic_mute)
        self._tile_spk = self._make_tile("Sound", "On", self._toggle_spk_mute)
        self._tile_dnd = self._make_tile("Focus / DND", "Off", self._toggle_dnd)
        self._tile_slim = self._make_tile("Gaming Strip", "Off", self.toggle_slim_mode)
        self._tile_theme = self._make_tile("Theme", self._theme.name, self._cycle_theme)
        self._tile_mic_apps = self._make_tile("Mic Monitor", "0 apps", lambda: self._switch_tab(self.TAB_TEST))

        tgrid.addWidget(self._tile_mic, 0, 0)
        tgrid.addWidget(self._tile_spk, 0, 1)
        tgrid.addWidget(self._tile_dnd, 0, 2)
        tgrid.addWidget(self._tile_slim, 1, 0)
        tgrid.addWidget(self._tile_theme, 1, 1)
        tgrid.addWidget(self._tile_mic_apps, 1, 2)

        top.addLayout(tgrid, 1)
        lay.addLayout(top, 1)

        # Bottom: Power Mode Segmented Pill (Battery | Balanced | Performance)
        pbar = QFrame()
        pbar.setObjectName("card")
        pbar.setFixedHeight(36)
        pl = QHBoxLayout(pbar)
        pl.setContentsMargins(4, 4, 4, 4)
        pl.setSpacing(4)
        self._pwr_btns: dict[str, QPushButton] = {}
        for key, label in (("battery", "Battery"), ("balanced", "Balanced"), ("performance", "Performance")):
            b = QPushButton(label)
            b.setFixedHeight(28)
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
        b.setFixedHeight(63)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(on_click)
        return b

    # ---------------- Tab 6: Capture (Snip, Screenshot, Record, Color + Notes) ----------------

    def _build_capture_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(8)

        row = QHBoxLayout()
        row.setSpacing(7)

        b_snip = self._make_tile("✂  Snip Area", "Windows Snip", self._do_snip)
        b_shot = self._make_tile("🖼  Screenshot", "Full + Copy", self._do_fullscreen_shot)
        self._btn_rec_tile = self._make_tile("⏺  Record Screen", "MP4 (20 FPS)", self._do_toggle_record)
        b_color = self._make_tile("🎨  Color Picker", "1.5s Grab Hex", self._do_color_pick)

        for b in (b_snip, b_shot, self._btn_rec_tile, b_color):
            b.setFixedHeight(60)
            row.addWidget(b, 1)
        lay.addLayout(row)

        ncard = QFrame()
        ncard.setObjectName("card")
        nl = QVBoxLayout(ncard)
        nl.setContentsMargins(10, 8, 10, 8)
        nl.setSpacing(4)
        nh = QLabel("Quick Scratchpad")
        nh.setObjectName("muted")
        nh.setStyleSheet("font-size: 11px; font-weight: 700;")
        self._notes_edit = QTextEdit()
        self._notes_edit.setPlaceholderText("Jot down quick notes, links, or reminders...")
        self._notes_edit.setPlainText(self.cfg.notes)
        self._notes_edit.textChanged.connect(self._on_notes_changed)
        nl.addWidget(nh)
        nl.addWidget(self._notes_edit, 1)
        lay.addWidget(ncard, 1)
        return w

    # ---------------- Tab 7: Device Test (Audio, Mic, Cam) + Apps Using Mic ----------------

    def _build_test_tab(self) -> QWidget:
        w = QWidget()
        root = QHBoxLayout(w)
        root.setContentsMargins(2, 2, 2, 2)
        root.setSpacing(8)

        # Left column: Audio + Mic + Camera tests
        left = QVBoxLayout()
        left.setSpacing(6)

        # Speaker Test Card
        acard = QFrame()
        acard.setObjectName("card")
        al = QVBoxLayout(acard)
        al.setContentsMargins(9, 7, 9, 7)
        al.setSpacing(5)
        ah = QHBoxLayout()
        at = QLabel("Speaker & Mic Test")
        at.setObjectName("title")
        self._test_status_lbl = QLabel("Ready")
        self._test_status_lbl.setObjectName("muted")
        self._test_status_lbl.setStyleSheet("font-size: 10px;")
        ah.addWidget(at)
        ah.addStretch()
        ah.addWidget(self._test_status_lbl)
        al.addLayout(ah)

        srow = QHBoxLayout()
        srow.setSpacing(5)
        for ch, lbl in (("left", "Test L"), ("right", "Test R"), ("stereo", "Stereo Chime")):
            b = QPushButton(lbl)
            b.setFixedHeight(24)
            b.clicked.connect(lambda _=False, c=ch: self._dev_test.play_speaker_test(c))
            srow.addWidget(b)
        al.addLayout(srow)

        # Mic selector + live VU + 3s Echo + PC-Wide Mute
        mrow = QHBoxLayout()
        mrow.setSpacing(5)
        self._cmb_mic_dev = QComboBox()
        self._cmb_mic_dev.setFixedHeight(24)
        self._cmb_mic_dev.currentIndexChanged.connect(self._on_mic_test_device_changed)
        self._btn_mic_echo = QPushButton("3s Echo")
        self._btn_mic_echo.setFixedHeight(24)
        self._btn_mic_echo.setObjectName("accent")
        self._btn_mic_echo.clicked.connect(self._on_mic_echo_clicked)
        self._btn_test_mic_mute = QPushButton("Mute All Mics")
        self._btn_test_mic_mute.setFixedHeight(24)
        self._btn_test_mic_mute.clicked.connect(self.toggle_mic_mute)
        mrow.addWidget(self._cmb_mic_dev, 1)
        mrow.addWidget(self._btn_mic_echo)
        mrow.addWidget(self._btn_test_mic_mute)
        al.addLayout(mrow)

        self._mic_vu = MicVuMeter()
        al.addWidget(self._mic_vu)
        left.addWidget(acard)

        # Camera Preview Card
        ccard = QFrame()
        ccard.setObjectName("card")
        cl = QHBoxLayout(ccard)
        cl.setContentsMargins(9, 7, 9, 7)
        cl.setSpacing(8)

        self._cam_preview = QLabel("Camera Off")
        self._cam_preview.setFixedSize(112, 72)
        self._cam_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._cam_preview.setStyleSheet(
            "background: rgba(0,0,0,0.35); border-radius: 9px; font-size: 11px; color: #94A3B8;"
        )
        cl.addWidget(self._cam_preview)

        cr = QVBoxLayout()
        cr.setSpacing(4)
        self._cmb_cam_dev = QComboBox()
        self._cmb_cam_dev.setFixedHeight(24)
        self._cam_status_lbl = QLabel("Click Start to preview camera")
        self._cam_status_lbl.setObjectName("muted")
        self._cam_status_lbl.setStyleSheet("font-size: 10px;")
        self._cam_status_lbl.setWordWrap(True)

        cbtns = QHBoxLayout()
        cbtns.setSpacing(5)
        self._btn_cam_toggle = QPushButton("Start Cam")
        self._btn_cam_toggle.setFixedHeight(24)
        self._btn_cam_toggle.clicked.connect(self._toggle_camera_test)
        btn_cam_ref = QPushButton("↻")
        btn_cam_ref.setFixedSize(26, 24)
        btn_cam_ref.setToolTip("Refresh devices")
        btn_cam_ref.clicked.connect(self._refresh_test_devices)
        cbtns.addWidget(self._btn_cam_toggle, 1)
        cbtns.addWidget(btn_cam_ref)

        cr.addWidget(self._cmb_cam_dev)
        cr.addWidget(self._cam_status_lbl)
        cr.addLayout(cbtns)
        cl.addLayout(cr, 1)
        left.addWidget(ccard, 1)

        root.addLayout(left, 3)

        # Right column: Apps Currently Using Mic Menu
        rcard = QFrame()
        rcard.setObjectName("card")
        rl = QVBoxLayout(rcard)
        rl.setContentsMargins(10, 8, 10, 8)
        rl.setSpacing(6)

        rh = QHBoxLayout()
        rt = QLabel("Apps Using Mic")
        rt.setObjectName("title")
        b_ref = QPushButton("↻")
        b_ref.setFixedSize(24, 22)
        b_ref.clicked.connect(self._refresh_mic_apps_ui)
        rh.addWidget(rt, 1)
        rh.addWidget(b_ref)
        rl.addLayout(rh)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self._mic_apps_host = QWidget()
        self._mic_apps_lay = QVBoxLayout(self._mic_apps_host)
        self._mic_apps_lay.setContentsMargins(0, 0, 2, 0)
        self._mic_apps_lay.setSpacing(4)
        self._mic_apps_lay.addStretch()
        scroll.setWidget(self._mic_apps_host)
        rl.addWidget(scroll, 1)

        root.addWidget(rcard, 2)
        self._refresh_test_devices()
        self._refresh_mic_apps_ui()
        return w

    # ---------------- Tab 8: Settings ----------------

    def _build_settings_tab(self) -> QWidget:
        w = QWidget()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        form = QGridLayout(inner)
        form.setContentsMargins(4, 2, 6, 2)
        form.setSpacing(7)

        form.addWidget(QLabel("Theme"), 0, 0)
        self._cmb_theme = QComboBox()
        for tid, th in THEMES.items():
            self._cmb_theme.addItem(th.name, tid)
        idx = self._cmb_theme.findData(self.cfg.theme)
        if idx >= 0:
            self._cmb_theme.setCurrentIndex(idx)
        self._cmb_theme.currentIndexChanged.connect(self._on_theme_changed)
        form.addWidget(self._cmb_theme, 0, 1)

        form.addWidget(QLabel("Pixel Companion"), 1, 0)
        self._cmb_pet = QComboBox()
        for pid, pname in PET_LABELS.items():
            self._cmb_pet.addItem(pname, pid)
        pidx = self._cmb_pet.findData(self.cfg.pet)
        if pidx >= 0:
            self._cmb_pet.setCurrentIndex(pidx)
        self._cmb_pet.currentIndexChanged.connect(self._on_pet_changed)
        form.addWidget(self._cmb_pet, 1, 1)

        form.addWidget(QLabel("Monitor & Offset"), 2, 0)
        pos_row = QHBoxLayout()
        self._cmb_mon = QComboBox()
        for i, scr in enumerate(QGuiApplication.screens()):
            g = scr.geometry()
            self._cmb_mon.addItem(f"Display {i + 1} ({g.width()}x{g.height()})", i)
        if 0 <= self.cfg.monitor_index < self._cmb_mon.count():
            self._cmb_mon.setCurrentIndex(self.cfg.monitor_index)
        self._cmb_mon.currentIndexChanged.connect(self._on_pos_changed)
        self._spn_offset = QSpinBox()
        self._spn_offset.setRange(0, 40)
        self._spn_offset.setSuffix(" px")
        self._spn_offset.setValue(self.cfg.top_offset)
        self._spn_offset.valueChanged.connect(self._on_pos_changed)
        pos_row.addWidget(self._cmb_mon, 1)
        pos_row.addWidget(self._spn_offset)
        form.addLayout(pos_row, 2, 1)

        form.addWidget(QLabel("Weather City"), 3, 0)
        city_row = QHBoxLayout()
        self._edt_city = QLineEdit(self.cfg.weather_city)
        self._edt_city.setPlaceholderText("Auto-detect via IP")
        b_city = QPushButton("Apply")
        b_city.clicked.connect(self._on_city_apply)
        city_row.addWidget(self._edt_city, 1)
        city_row.addWidget(b_city)
        form.addLayout(city_row, 3, 1)

        self._chk_gaming = QCheckBox("Auto slim strip in fullscreen games")
        self._chk_gaming.setChecked(self.cfg.auto_gaming_strip)
        self._chk_gaming.stateChanged.connect(self._on_toggles_changed)
        form.addWidget(self._chk_gaming, 4, 0, 1, 2)

        self._chk_viz = QCheckBox("Live WASAPI audio visualizer bars")
        self._chk_viz.setChecked(self.cfg.enable_audio_visualizer)
        self._chk_viz.stateChanged.connect(self._on_toggles_changed)
        form.addWidget(self._chk_viz, 5, 0, 1, 2)

        self._chk_lyrics = QCheckBox("Auto-fetch synced lyrics (LRCLib)")
        self._chk_lyrics.setChecked(self.cfg.enable_lyrics)
        self._chk_lyrics.stateChanged.connect(self._on_toggles_changed)
        form.addWidget(self._chk_lyrics, 6, 0, 1, 2)

        self._chk_startup = QCheckBox("Launch Pixo when Windows starts")
        self._chk_startup.setChecked(self.cfg.launch_at_startup)
        self._chk_startup.toggled.connect(self._on_startup_toggled)
        form.addWidget(self._chk_startup, 7, 0, 1, 2)

        scroll.setWidget(inner)
        outer = QVBoxLayout(w)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        return w

    # ---------------- Signal Wiring & Services ----------------

    def _connect_signals(self) -> None:
        self._media_svc.media_updated.connect(self._on_media_updated)
        self._audio_viz.levels_updated.connect(self._on_audio_levels)
        self._online.weather_updated.connect(self._on_weather_updated)
        self._online.lyrics_updated.connect(self._on_lyrics_updated)

        self._notifs.notifications_changed.connect(self._refresh_notifications_ui)
        self._notifs.toast_pushed.connect(self._on_toast_pushed)

        self._capture.screenshot_saved.connect(self._on_capture_saved)
        self._capture.recording_started.connect(self._on_rec_started)
        self._capture.recording_tick.connect(self._on_rec_tick)
        self._capture.recording_saved.connect(self._on_recording_saved)
        self._capture.color_picked.connect(self._on_color_picked)
        self._capture.error_occurred.connect(lambda m: self._notifs.push("Capture", m))

        self._dev_test.mic_level_updated.connect(self._mic_vu.set_level)
        self._dev_test.test_status.connect(self._test_status_lbl.setText)
        self._dev_test.camera_frame.connect(self._on_camera_frame)
        self._dev_test.camera_status.connect(self._cam_status_lbl.setText)

        cb = QApplication.clipboard()
        if cb is not None:
            cb.dataChanged.connect(self._on_clipboard_changed)

    def _start_services(self) -> None:
        self._media_svc.start()
        self._audio_viz.set_enabled(self.cfg.enable_audio_visualizer)
        if self.cfg.enable_audio_visualizer:
            self._audio_viz.start()

        self._online.fetch_weather(self.cfg.weather_city)
        self._notifs.poll_windows_notifications()

        self._tick_timer = QTimer(self)
        self._tick_timer.timeout.connect(self._on_second_tick)
        self._tick_timer.start(1000)

        self._notif_timer = QTimer(self)
        self._notif_timer.timeout.connect(self._notifs.poll_windows_notifications)
        self._notif_timer.start(4000)

        self._weather_timer = QTimer(self)
        self._weather_timer.timeout.connect(
            lambda: self._online.fetch_weather(self.cfg.weather_city)
        )
        self._weather_timer.start(20 * 60 * 1000)

        # Initial brightness & power profile query
        QTimer.singleShot(300, self._refresh_hw_controls)
        self._on_second_tick()

    def _refresh_hw_controls(self) -> None:
        br = get_brightness_pct()
        if br is None:
            self._cap_bright.set_available(False)
        else:
            self._brightness_pct = br
            self._cap_bright.set_available(True)
            self._cap_bright.set_value(br)
        self._power_mode = get_power_profile()
        self._refresh_power_buttons()

    def shutdown(self) -> None:
        save_config(self.cfg)
        self._capture.stop_recording()
        self._dev_test.shutdown()
        self._wifi_share.stop()
        self._audio_viz.stop()
        self._media_svc.stop()

    # ---------------- Modes, Hover & Geometry ----------------

    def _target_rect(self, mode: str) -> QRect:
        screens = QGuiApplication.screens()
        idx = self.cfg.monitor_index if 0 <= self.cfg.monitor_index < len(screens) else 0
        geo = screens[idx].geometry()

        if mode == self.MODE_EXPANDED:
            w, h = self.cfg.expanded_width, self.cfg.expanded_height
        elif mode == self.MODE_SLIM:
            w, h = 380, 28
        else:
            if self._capture.is_recording:
                w = 220
            elif self._media.active and self._media.title:
                w = 286
            elif self._timer_running:
                w = 216
            else:
                # Idle: ONLY Cat + Time (compact & sleek)
                w = self.cfg.compact_width
                if self._stats.mic_muted or self._stats.mic_active_apps:
                    w += 14
            if self._drag_hover:
                w = max(w, 260)
            h = self.cfg.compact_height

        x = geo.x() + (geo.width() - w) // 2
        y = geo.y() + self.cfg.top_offset
        return QRect(x, y, w, h)

    def _reposition(self, animate: bool = True) -> None:
        target = self._target_rect(self._mode)
        if not animate:
            self.setGeometry(target)
            return
        self._anim.stop()
        self._anim.setStartValue(self.geometry())
        self._anim.setEndValue(target)
        self._anim.start()

    def _set_mode(self, mode: str) -> None:
        if self._mode == mode:
            self._reposition(animate=True)
            return
        self._mode = mode
        self._compact_w.setVisible(mode == self.MODE_COMPACT)
        self._slim_w.setVisible(mode == self.MODE_SLIM)
        self._exp_w.setVisible(mode == self.MODE_EXPANDED)
        if mode != self.MODE_EXPANDED:
            self._dev_test.stop_mic_monitor()
        elif self._current_tab == self.TAB_TEST:
            self._dev_test.start_mic_monitor(self._cmb_mic_dev.currentData())
        self._reposition(animate=True)
        self.update()

    def enterEvent(self, event) -> None:
        self._hover_active = True
        self._collapse_timer.stop()
        if self._mode == self.MODE_COMPACT:
            self._expand_delay_timer.start(140)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover_active = False
        self._expand_delay_timer.stop()
        if self._mode == self.MODE_EXPANDED and not self._pinned:
            if QApplication.activePopupWidget() is None:
                self._collapse_timer.start(self.cfg.auto_collapse_ms)
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            if self._mode != self.MODE_EXPANDED:
                self._set_mode(self.MODE_EXPANDED)
        super().mousePressEvent(event)

    def _on_hover_expand(self) -> None:
        if self._hover_active and self._mode == self.MODE_COMPACT:
            self._set_mode(self.MODE_EXPANDED)

    def _maybe_collapse(self) -> None:
        if self._pinned or self._hover_active or self._drag_hover:
            return
        if QApplication.activePopupWidget() is not None:
            self._collapse_timer.start(400)
            return
        desired = (
            self.MODE_SLIM
            if (self._manual_slim or (self.cfg.auto_gaming_strip and self._stats.fullscreen_active))
            else self.MODE_COMPACT
        )
        self._set_mode(desired)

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
        self._tile_slim.setText(f"Gaming Strip\n{'On' if self._manual_slim else 'Off'}")
        self._apply_theme()
        self._set_mode(self.MODE_SLIM if self._manual_slim else self.MODE_COMPACT)

    def _toggle_pin(self) -> None:
        self._pinned = not self._pinned
        self._btn_pin.setText("Pinned" if self._pinned else "Pin")
        self._btn_pin.setObjectName("accent" if self._pinned else "")
        self._apply_theme()

    def _switch_tab(self, index: int) -> None:
        self._current_tab = index
        self._stack.setCurrentIndex(index)
        for i, btn in enumerate(self._nav_btns):
            btn.set_active(i == index, self._theme.text_secondary, self._theme.text_primary)
        if index == self.TAB_NOTIF:
            self._notifs.mark_all_read()
        if index == self.TAB_TEST and self._mode == self.MODE_EXPANDED:
            self._dev_test.start_mic_monitor(self._cmb_mic_dev.currentData())
            self._refresh_mic_apps_ui()
        else:
            self._dev_test.stop_mic_monitor()
            if index != self.TAB_TEST:
                self._dev_test.stop_camera()
                self._btn_cam_toggle.setText("Start Cam")

    # ---------------- Drag & Drop Files ----------------

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._drag_hover = True
            self._pill_title.setText("Drop to Shelf")
            self._reposition(animate=True)
            self.update()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self._drag_hover = False
        self._refresh_pill()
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

    # ---------------- Media, Spectrum & Lyrics ----------------

    def _on_media_updated(self, info: MediaInfo) -> None:
        prev_key = f"{self._media.title}|{self._media.artist}"
        new_key = f"{info.title}|{info.artist}"
        was_active = self._media.active and bool(self._media.title)
        self._media = info

        self._pill_pet.set_music_mode(info.is_playing)
        self._pill_spec.set_playing(info.is_playing)
        self._m_spec.set_playing(info.is_playing)

        if info.active and info.title:
            self._m_title.setText(info.title)
            artist_line = info.artist or info.album or info.app_display
            self._m_artist.setText(artist_line)
            self._m_app.setText(info.app_display.upper())
            self._btn_play.setText("⏸  Pause" if info.is_playing else "▶  Play")
            self._m_seek.set_progress(info.position, info.duration)
            self._m_pos.setText(_fmt_time(info.position))
            self._m_dur.setText(_fmt_time(info.duration))

            art_key = f"{info.title}|{info.artist}|{len(info.thumbnail_b64)}"
            if art_key != self._last_art_key:
                self._last_art_key = art_key
                self._media_art_pix = info.to_pixmap()

            if self._media_art_pix is not None:
                self._m_art.setPixmap(rounded_pixmap(self._media_art_pix, 68, 14))
                self._pill_art.setPixmap(rounded_pixmap(self._media_art_pix, 20, 6))
            else:
                self._m_art.clear()
                self._m_art.setText("♪")
                self._pill_art.clear()
                self._pill_art.setText("♪")

            if new_key != prev_key:
                self._lyrics_key = new_key
                self._lyrics_lines = []
                if self.cfg.enable_lyrics:
                    self._m_lyric.setText("Searching synced lyrics...")
                    self._online.fetch_lyrics(info.title, info.artist)
                else:
                    self._m_lyric.setText("Lyrics disabled in Settings.")
            else:
                self._update_active_lyric(info.position)
        else:
            self._m_title.setText("Nothing Playing")
            self._m_artist.setText("Play music in Spotify, Chrome, Edge, or VLC")
            self._m_app.setText("IDLE")
            self._btn_play.setText("▶  Play")
            self._m_seek.set_progress(0, 0)
            self._m_pos.setText("00:00")
            self._m_dur.setText("00:00")
            self._m_art.clear()
            self._m_art.setText("♪")
            self._pill_art.clear()
            self._m_lyric.setText("Synced lyrics appear here while music plays.")

        now_active = info.active and bool(info.title)
        if now_active != was_active and self._mode == self.MODE_COMPACT:
            self._reposition(animate=True)
        self._refresh_pill()

    def _on_audio_levels(self, levels: list) -> None:
        if self._media.is_playing:
            self._pill_spec.set_levels(levels)
            self._m_spec.set_levels(levels)

    def _on_lyrics_updated(self, track_key: str, lines: list) -> None:
        if track_key != self._lyrics_key:
            return
        self._lyrics_lines = lines
        if not lines:
            self._m_lyric.setText("No synced lyrics found for this track.")
        else:
            self._update_active_lyric(self._media.position)

    def _update_active_lyric(self, pos_sec: int) -> None:
        if not self._lyrics_lines:
            return
        active_line = self._lyrics_lines[0][1]
        for sec, txt in self._lyrics_lines:
            if sec <= pos_sec + 1:
                active_line = txt
            else:
                break
        self._m_lyric.setText(active_line)

    # ---------------- 1-Second Telemetry, Timer & Pill Display ----------------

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

        # Sample system telemetry + mic apps every 2s
        now_m = time.monotonic()
        scan_mic_apps = (now_m - self._last_mic_scan) >= 2.0
        if scan_mic_apps:
            self._last_mic_scan = now_m
        self._stats = self._sys_mon.sample(now_m, int(self.winId()), include_mic_apps=scan_mic_apps)

        if scan_mic_apps:
            curr_apps = set(self._stats.mic_active_apps)
            newly_started = curr_apps - self._prev_mic_apps
            for app_name in newly_started:
                self._notifs.push("Microphone", f"Microphone: {app_name}", "Currently accessing your microphone")
            self._prev_mic_apps = curr_apps
            n_apps = len(curr_apps)
            self._tile_mic_apps.setText(
                f"Mic Monitor\n{n_apps} active" if n_apps else "Mic Monitor\nNo apps"
            )
            self._tile_mic_apps.setProperty("active", "true" if n_apps > 0 else "false")
            self._tile_mic_apps.style().unpolish(self._tile_mic_apps)
            self._tile_mic_apps.style().polish(self._tile_mic_apps)
            if self._current_tab == self.TAB_TEST:
                self._refresh_mic_apps_ui()

        # Update Widgets Telemetry lines
        self._line_cpu.set_metric(self._stats.cpu_pct, f"{self._stats.cpu_pct:.0f}%", self._theme.text_primary)
        self._line_dsk.set_metric(self._stats.disk_pct, f"{self._stats.disk_pct:.0f}%", self._theme.text_primary)
        self._line_ram.set_metric(self._stats.ram_pct, f"{self._stats.ram_pct:.0f}%", self._theme.text_primary)
        self._lbl_net_row.setText(
            f"↓ {self._stats.net_down_kbps:.0f} KB/s    ↑ {self._stats.net_up_kbps:.0f} KB/s"
        )

        # Update Controls Volume & Mic tiles
        if not self._cap_vol._dragging:
            self._cap_vol.set_value(self._stats.volume_pct)
        self._tile_spk.setText("Sound\nMuted" if self._stats.speaker_muted else "Sound\nOn")
        self._tile_spk.setProperty("active", "true" if self._stats.speaker_muted else "false")
        self._tile_spk.style().unpolish(self._tile_spk)
        self._tile_spk.style().polish(self._tile_spk)

        if self._stats.mic_muted is not None:
            m_txt = f"Muted ({self._stats.mic_count})" if self._stats.mic_muted else f"On ({self._stats.mic_count})"
            self._tile_mic.setText(f"Mic (PC-Wide)\n{m_txt}")
            self._tile_mic.setProperty("active", "true" if self._stats.mic_muted else "false")
            self._tile_mic.style().unpolish(self._tile_mic)
            self._tile_mic.style().polish(self._tile_mic)
            self._btn_test_mic_mute.setText("Unmute All Mics" if self._stats.mic_muted else "Mute All Mics")

        # Update Slim Gaming strip
        now_str = time.strftime("%I:%M %p").lstrip("0")
        self._slim_cpu.setText(f"CPU {self._stats.cpu_pct:.0f}%")
        self._slim_ram.setText(f"RAM {self._stats.ram_pct:.0f}%")
        self._slim_net.setText(f"↓ {self._stats.net_down_kbps:.0f} KB/s")
        self._slim_clock.setText(now_str)
        self._slim_media.setText(self._media.title[:20] if self._media.active else "")

        # Auto gaming slim strip switch
        if self._mode != self.MODE_EXPANDED and not self._manual_slim:
            want_slim = self.cfg.auto_gaming_strip and self._stats.fullscreen_active
            if want_slim and self._mode != self.MODE_SLIM:
                self._set_mode(self.MODE_SLIM)
            elif not want_slim and self._mode == self.MODE_SLIM:
                self._set_mode(self.MODE_COMPACT)

        self._refresh_pill(now_str)

    def _refresh_pill(self, now_str: Optional[str] = None) -> None:
        if self._drag_hover:
            return
        if now_str is None:
            now_str = time.strftime("%I:%M %p").lstrip("0")

        # Status dot: Red if mic muted, Orange if an app is actively using mic
        if self._stats.mic_muted:
            self._pill_dot.setStyleSheet("border-radius: 3.5px; background: #FB7185;")
            self._pill_dot.setVisible(True)
            self._hdr_dot.setStyleSheet("border-radius: 3.5px; background: #FB7185;")
        elif self._stats.mic_active_apps:
            self._pill_dot.setStyleSheet("border-radius: 3.5px; background: #F59E0B;")
            self._pill_dot.setVisible(True)
            self._hdr_dot.setStyleSheet("border-radius: 3.5px; background: #F59E0B;")
        else:
            self._pill_dot.setVisible(False)
            self._hdr_dot.setStyleSheet("border-radius: 3.5px; background: #34D399;")

        # 1) Recording active -> show recording indicator
        if self._capture.is_recording:
            self._pill_pet.setVisible(False)
            self._pill_art.setVisible(False)
            self._pill_spec.setVisible(False)
            self._pill_title.setText("Screen Recording")
            self._pill_rec_lbl.setText(f"● REC {_fmt_time(self._rec_elapsed)}")
            self._pill_rec_lbl.setVisible(True)
            return
        self._pill_rec_lbl.setVisible(False)

        # 2) Media active -> show album art + title · artist + spectrum
        if self._media.active and self._media.title:
            self._pill_pet.setVisible(False)
            self._pill_art.setVisible(True)
            self._pill_spec.setVisible(self._media.is_playing)
            label = self._media.title
            if self._media.artist:
                label = f"{self._media.title} · {self._media.artist}"
            if len(label) > 28:
                label = label[:26] + "…"
            self._pill_title.setText(label)
            return

        # 3) Idle -> ONLY Cat + Time (and optional timer if actively running)
        self._pill_art.setVisible(False)
        self._pill_spec.setVisible(False)
        self._pill_pet.setVisible(self.cfg.pet != "none")
        if self._timer_running:
            self._pill_title.setText(f"{now_str}  ·  ⏱ {_fmt_time(self._timer_left_sec)}")
        else:
            self._pill_title.setText(now_str)

    # ---------------- Notifications Handlers ----------------

    def _toggle_dnd(self) -> None:
        self._notifs.dnd_enabled = not self._notifs.dnd_enabled
        dnd = self._notifs.dnd_enabled
        self._btn_dnd.setText("DND: On" if dnd else "DND: Off")
        self._tile_dnd.setText(f"Focus / DND\n{'On' if dnd else 'Off'}")
        self._tile_dnd.setProperty("active", "true" if dnd else "false")
        self._tile_dnd.style().unpolish(self._tile_dnd)
        self._tile_dnd.style().polish(self._tile_dnd)

    def _on_toast_pushed(self, item: NotchNotification) -> None:
        self._toast_lbl.setText(f"{item.app}: {item.title}")
        self._toast_banner.setVisible(True)
        self._toast_clear_timer.start(3500)

    def _clear_toast_banner(self) -> None:
        self._toast_banner.setVisible(False)

    def _refresh_notifications_ui(self) -> None:
        if len(self._nav_btns) > self.TAB_NOTIF:
            self._nav_btns[self.TAB_NOTIF].set_badge(self._notifs.unread_count > 0)

        while self._notif_lay.count() > 1:
            it = self._notif_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        if not self._notifs.items:
            empty = QLabel("No notifications yet.\nWindows alerts & Pixo events appear here.")
            empty.setObjectName("muted")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setContentsMargins(12, 36, 12, 36)
            self._notif_lay.insertWidget(0, empty)
            return

        for n in self._notifs.items:
            card = QFrame()
            card.setObjectName("card")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(10, 7, 10, 7)
            cl.setSpacing(2)

            top = QHBoxLayout()
            app_lbl = QLabel(n.app.upper())
            app_lbl.setStyleSheet(f"font-size: 10px; font-weight: 700; color: {self._theme.accent};")
            ts_lbl = QLabel(n.timestamp_str)
            ts_lbl.setObjectName("muted")
            ts_lbl.setStyleSheet("font-size: 10px;")
            top.addWidget(app_lbl)
            top.addStretch()
            top.addWidget(ts_lbl)
            cl.addLayout(top)

            t_lbl = QLabel(n.title)
            t_lbl.setStyleSheet("font-weight: 600; font-size: 12px;")
            t_lbl.setWordWrap(True)
            cl.addWidget(t_lbl)
            if n.body:
                b_lbl = QLabel(n.body)
                b_lbl.setObjectName("muted")
                b_lbl.setWordWrap(True)
                b_lbl.setStyleSheet("font-size: 11px;")
                cl.addWidget(b_lbl)

            self._notif_lay.insertWidget(self._notif_lay.count() - 1, card)

    # ---------------- Shelf & QR Handlers ----------------

    def _pick_shelf_files(self) -> None:
        was_pinned = self._pinned
        self._pinned = True
        files, _ = QFileDialog.getOpenFileNames(self, "Add Files to Notch Shelf")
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
            self._qr_img.setPixmap(render_qr_pixmap(url, pixel_size=136))
        except Exception as exc:
            self._qr_img.setText(f"QR Error:\n{exc}")
        self._shelf_stack.setCurrentIndex(1)

    def _refresh_shelf_ui(self) -> None:
        while self._shelf_list_lay.count() > 1:
            item = self._shelf_list_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if not self.cfg.shelf_files:
            empty = QLabel("Drag & drop files onto the Notch pill, or click + Add Files.")
            empty.setObjectName("muted")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setWordWrap(True)
            empty.setContentsMargins(12, 36, 12, 36)
            self._shelf_list_lay.insertWidget(0, empty)
            return

        for path in self.cfg.shelf_files:
            row = QFrame()
            row.setObjectName("card")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(9, 6, 9, 6)
            rl.setSpacing(6)
            name = os.path.basename(path) or path
            sz = _fmt_size(path)
            lbl = QLabel(f"{name}" + (f"  ({sz})" if sz else ""))
            lbl.setToolTip(path)
            rl.addWidget(lbl, 1)

            b_copy = QPushButton("Copy")
            b_copy.setFixedHeight(24)
            b_copy.clicked.connect(lambda _=False, p=path: self._copy_file_to_clipboard(p))
            b_open = QPushButton("Open")
            b_open.setFixedHeight(24)
            b_open.clicked.connect(lambda _=False, p=path: self._open_shelf_file(p))
            b_del = QPushButton("×")
            b_del.setFixedSize(24, 24)
            b_del.clicked.connect(lambda _=False, p=path: self._remove_shelf_file(p))
            rl.addWidget(b_copy)
            rl.addWidget(b_open)
            rl.addWidget(b_del)
            self._shelf_list_lay.insertWidget(self._shelf_list_lay.count() - 1, row)

    # ---------------- Clipboard Handlers ----------------

    def _on_clipboard_changed(self) -> None:
        if self._ignore_next_clip:
            self._ignore_next_clip = False
            return
        cb = QApplication.clipboard()
        if cb is None:
            return
        txt = cb.text().strip()
        if not txt:
            return
        if self._clip_items and self._clip_items[0]["text"] == txt:
            return
        pinned = False
        for it in list(self._clip_items):
            if it["text"] == txt:
                pinned = it["pinned"]
                self._clip_items.remove(it)
        self._clip_items.insert(
            0, {"text": txt, "time": time.strftime("%I:%M %p").lstrip("0"), "pinned": pinned}
        )
        self._clip_items = sorted(self._clip_items, key=lambda x: not x["pinned"])[:25]
        self._refresh_clipboard_ui()

    def _copy_clip_item(self, txt: str) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            self._ignore_next_clip = True
            cb.setText(txt)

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
            empty = QLabel("Copy text anywhere on your PC — clips appear here.")
            empty.setObjectName("muted")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setContentsMargins(12, 36, 12, 36)
            self._clip_lay.insertWidget(0, empty)
            return

        for idx, item in filtered:
            row = QFrame()
            row.setObjectName("card")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(9, 6, 9, 6)
            rl.setSpacing(6)

            preview = " ".join(item["text"].split())
            if len(preview) > 46:
                preview = preview[:44] + "…"
            lbl = QLabel(preview)
            lbl.setToolTip(item["text"][:600])
            ts = QLabel(item["time"])
            ts.setObjectName("muted")
            ts.setStyleSheet("font-size: 10px;")

            b_pin = QPushButton("★" if item["pinned"] else "☆")
            b_pin.setFixedSize(24, 24)
            b_pin.clicked.connect(lambda _=False, i=idx: self._toggle_clip_pin(i))

            b_copy = QPushButton("Copy")
            b_copy.setFixedHeight(24)
            b_copy.clicked.connect(lambda _=False, s=item["text"]: self._copy_clip_item(s))

            b_del = QPushButton("×")
            b_del.setFixedSize(24, 24)
            b_del.clicked.connect(lambda _=False, i=idx: self._delete_clip_item(i))

            rl.addWidget(lbl, 1)
            rl.addWidget(ts)
            rl.addWidget(b_pin)
            rl.addWidget(b_copy)
            rl.addWidget(b_del)
            self._clip_lay.insertWidget(self._clip_lay.count() - 1, row)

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
                f"Applied across {max(1, self._stats.mic_count)} input device(s)",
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
                    "background: #F8FAFC; color: #0F172A; border-radius: 10px; font-weight: 700; border: none;"
                )
            else:
                btn.setStyleSheet(
                    "background: transparent; border: none; border-radius: 10px; font-weight: 600;"
                )

    def _adjust_focus_minutes(self, delta: int) -> None:
        self._timer_running = False
        mins = max(5, min(90, (self._timer_total_sec // 60) + delta))
        self._timer_total_sec = mins * 60
        self._timer_left_sec = self._timer_total_sec
        self._lbl_ft_sub.setText(f"{mins} min session")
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
        QTimer.singleShot(200, lambda: self._finish_fullscreen_shot())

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
        self._btn_rec_tile.setText("⏹  Stop Recording\nRecording active")
        self._btn_rec_tile.setProperty("active", "true")
        self._btn_rec_tile.style().unpolish(self._btn_rec_tile)
        self._btn_rec_tile.style().polish(self._btn_rec_tile)
        self._reposition(animate=True)
        self._refresh_pill()

    def _on_rec_tick(self, sec: int) -> None:
        self._rec_elapsed = sec
        QTimer.singleShot(0, self._refresh_pill)

    def _on_recording_saved(self, path: str) -> None:
        self._btn_rec_tile.setText("⏺  Record Screen\nMP4 (20 FPS)")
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
        self._notifs.push("Color Picker", "Hover target pixel...", "Sampling in 1.5s")
        QTimer.singleShot(1500, self._capture.pick_cursor_color)

    def _on_color_picked(self, hex_code: str) -> None:
        self._notifs.push("Color Picker", f"Copied {hex_code}", "Copied to clipboard")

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
            self._cam_status_lbl.setText(f"{len(cams)} camera(s) found")
        else:
            self._cmb_cam_dev.addItem("No camera detected", -1)
            self._cam_status_lbl.setText("No webcam detected")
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
                self._cam_status_lbl.setText("No webcam connected")
                return
            self._dev_test.start_camera(int(cam_idx))
            self._btn_cam_toggle.setText("Stop Cam")
        else:
            self._dev_test.stop_camera()
            self._cam_preview.clear()
            self._cam_preview.setText("Camera Off")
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
            hdr = QLabel("CURRENTLY ACTIVE")
            hdr.setStyleSheet("font-size: 9px; font-weight: 700; color: #34D399; letter-spacing: 0.5px;")
            self._mic_apps_lay.insertWidget(self._mic_apps_lay.count() - 1, hdr)
            for app_name in active:
                row = QLabel(f"●  {app_name}")
                row.setStyleSheet("font-size: 11px; font-weight: 600; padding: 2px 0;")
                self._mic_apps_lay.insertWidget(self._mic_apps_lay.count() - 1, row)
        else:
            none_lbl = QLabel("No app currently using mic")
            none_lbl.setObjectName("muted")
            none_lbl.setStyleSheet("font-size: 11px;")
            none_lbl.setWordWrap(True)
            self._mic_apps_lay.insertWidget(self._mic_apps_lay.count() - 1, none_lbl)

        if recent:
            rhdr = QLabel("RECENTLY USED")
            rhdr.setObjectName("muted")
            rhdr.setStyleSheet("font-size: 9px; font-weight: 700; margin-top: 6px; letter-spacing: 0.5px;")
            self._mic_apps_lay.insertWidget(self._mic_apps_lay.count() - 1, rhdr)
            for app_name in recent:
                row = QLabel(f"○  {app_name}")
                row.setObjectName("muted")
                row.setStyleSheet("font-size: 11px;")
                self._mic_apps_lay.insertWidget(self._mic_apps_lay.count() - 1, row)

    # ---------------- Settings & Theme Handlers ----------------

    def _apply_theme(self) -> None:
        self._theme = get_theme(self.cfg.theme)
        self.setStyleSheet(build_stylesheet(self._theme))
        self._pill_spec.set_accent(self._theme.accent)
        self._m_spec.set_accent(self._theme.accent)
        self._m_seek.set_colors(self._theme.accent, self._theme.is_light)
        self._cap_bright.set_light_mode(self._theme.is_light)
        self._cap_vol.set_light_mode(self._theme.is_light)
        self._cal_card.refresh_date(self._theme.accent)
        self._tile_theme.setText(f"Theme\n{self._theme.name}")
        for i, btn in enumerate(self._nav_btns):
            btn.set_active(i == self._current_tab, self._theme.text_secondary, self._theme.text_primary)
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
        self.cfg.top_offset = int(self._spn_offset.value())
        save_config(self.cfg)
        self._reposition(animate=True)

    def _on_city_apply(self) -> None:
        self.cfg.weather_city = self._edt_city.text().strip()
        save_config(self.cfg)
        self._online.fetch_weather(self.cfg.weather_city)

    def _on_toggles_changed(self) -> None:
        self.cfg.auto_gaming_strip = self._chk_gaming.isChecked()
        self.cfg.enable_audio_visualizer = self._chk_viz.isChecked()
        self.cfg.enable_lyrics = self._chk_lyrics.isChecked()
        self._audio_viz.set_enabled(self.cfg.enable_audio_visualizer)
        if self.cfg.enable_audio_visualizer:
            self._audio_viz.start()
        save_config(self.cfg)

    def _on_startup_toggled(self, checked: bool) -> None:
        ok = set_startup_enabled(checked, self.project_root)
        if ok:
            self.cfg.launch_at_startup = checked
            save_config(self.cfg)

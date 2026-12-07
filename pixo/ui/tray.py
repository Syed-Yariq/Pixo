"""System tray icon and Windows global hotkey integration."""

from __future__ import annotations

import ctypes
from ctypes import wintypes

from PyQt6.QtCore import QAbstractNativeEventFilter, Qt
from PyQt6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from pixo.config import get_shelf_dir


WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000

HOTKEY_MIC_MUTE = 1001
HOTKEY_TOGGLE_NOTCH = 1002

VK_M = 0x4D
VK_N = 0x4E


class _MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", wintypes.POINT),
    ]


class HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, on_mic_mute, on_toggle_notch) -> None:
        super().__init__()
        self._on_mic_mute = on_mic_mute
        self._on_toggle_notch = on_toggle_notch

    def nativeEventFilter(self, eventType, message):
        try:
            if eventType in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                msg = _MSG.from_address(int(message))
                if msg.message == WM_HOTKEY:
                    hk_id = int(msg.wParam)
                    if hk_id == HOTKEY_MIC_MUTE:
                        self._on_mic_mute()
                        return True, 0
                    if hk_id == HOTKEY_TOGGLE_NOTCH:
                        self._on_toggle_notch()
                        return True, 0
        except Exception:
            pass
        return False, 0


def create_tray_icon() -> QIcon:
    pix = QPixmap(32, 32)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#11131A"))
    p.drawRoundedRect(2, 7, 28, 18, 9, 9)
    p.setBrush(QColor("#818CF8"))
    p.drawEllipse(7, 12, 8, 8)
    p.setBrush(QColor("#34D399"))
    p.drawRoundedRect(18, 13, 8, 6, 3, 3)
    p.end()
    return QIcon(pix)


class NotchTrayController:
    def __init__(self, app: QApplication, window) -> None:
        self.app = app
        self.window = window
        self.user32 = ctypes.windll.user32

        self.tray = QSystemTrayIcon(create_tray_icon(), app)
        self.tray.setToolTip("Pixo — Dynamic Island for Windows")
        if hasattr(window, "own_ram_updated"):
            window.own_ram_updated.connect(
                lambda mb: self.tray.setToolTip(f"Pixo — {mb:.1f} MB RAM")
            )
        if hasattr(window, "own_ram_updated"):
            window.own_ram_updated.connect(self._on_ram_updated)
        if hasattr(window, "own_ram_updated"):
            window.own_ram_updated.connect(
                lambda mb: self.tray.setToolTip(f"Pixo — {mb:.1f} MB RAM")
            )

        menu = QMenu()
        act_toggle = QAction("Toggle Notch (Ctrl+Alt+N)", menu)
        act_toggle.triggered.connect(window.toggle_expand)
        menu.addAction(act_toggle)

        act_slim = QAction("Toggle Performance Overlay", menu)
        act_slim.triggered.connect(window.toggle_slim_mode)
        menu.addAction(act_slim)

        if hasattr(window, "toggle_dock"):
            act_dock = QAction("Toggle Taskbar Dock", menu)
            act_dock.triggered.connect(window.toggle_dock)
            menu.addAction(act_dock)

        if hasattr(window, "open_dock_customizer"):
            act_dock_cfg = QAction("Customize Taskbar Dock...", menu)
            act_dock_cfg.triggered.connect(window.open_dock_customizer)
            menu.addAction(act_dock_cfg)

        act_mic = QAction("Toggle Mic Mute (Ctrl+Alt+M)", menu)
        act_mic.triggered.connect(window.toggle_mic_mute)
        menu.addAction(act_mic)

        act_uploads = QAction("Open Phone Uploads Folder", menu)
        act_uploads.triggered.connect(self._open_uploads)
        menu.addAction(act_uploads)

        menu.addSeparator()

        act_quit = QAction("Quit Pixo", menu)
        act_quit.triggered.connect(self._quit)
        menu.addAction(act_quit)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_activated)
        self.tray.show()

        # Global hotkeys
        self._hk_filter = HotkeyFilter(window.toggle_mic_mute, window.toggle_expand)
        app.installNativeEventFilter(self._hk_filter)
        self.user32.RegisterHotKey(
            None, HOTKEY_MIC_MUTE, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_M
        )
        self.user32.RegisterHotKey(
            None, HOTKEY_TOGGLE_NOTCH, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_N
        )

    def _on_ram_updated(self, ram_mb: float) -> None:
        self.tray.setToolTip(f"Pixo — {ram_mb:.1f} MB RAM")

    def _on_activated(self, reason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.window.toggle_expand()

    def _open_uploads(self) -> None:
        import os

        os.startfile(str(get_shelf_dir()))

    def _quit(self) -> None:
        self.cleanup()
        self.window.shutdown()
        self.app.quit()

    def cleanup(self) -> None:
        try:
            self.user32.UnregisterHotKey(None, HOTKEY_MIC_MUTE)
            self.user32.UnregisterHotKey(None, HOTKEY_TOGGLE_NOTCH)
        except Exception:
            pass
        self.tray.hide()

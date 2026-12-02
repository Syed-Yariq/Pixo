"""Entry point for Pixo - Dynamic Island & Pixel Companion for Windows."""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from pixo.config import load_config
from pixo.ui.notch_window import NotchWindow
from pixo.ui.tray import NotchTrayController


ERROR_ALREADY_EXISTS = 183


def main() -> int:
    # Single-instance Windows mutex
    mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Global\\PixoSingleInstanceMutex")
    if ctypes.windll.kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        return 0

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("Pixo")

    project_root = Path(__file__).resolve().parent
    cfg = load_config()
    window = NotchWindow(cfg, project_root)
    tray = NotchTrayController(app, window)

    window.show()
    app.aboutToQuit.connect(tray.cleanup)
    app.aboutToQuit.connect(window.shutdown)

    code = app.exec()
    if mutex:
        ctypes.windll.kernel32.CloseHandle(mutex)
    return code


if __name__ == "__main__":
    raise SystemExit(main())

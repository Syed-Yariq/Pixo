"""Configuration, local state persistence, and Windows startup integration."""

from __future__ import annotations

import json
import os
import sys
import winreg
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import List


_PRIMARY_DIR = Path(os.environ.get("APPDATA", Path.home())) / "Pixo"
_FALLBACK_DIR = Path(__file__).resolve().parent.parent / ".pixo_data"
APP_DIR = _PRIMARY_DIR
CONFIG_PATH = APP_DIR / "config.json"
SHELF_DIR = APP_DIR / "uploads"

STARTUP_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_VALUE_NAME = "Pixo"


@dataclass
class NotchConfig:
    config_version: int = 9
    theme: str = "black"  # black, obsidian, liquid_glass, acrylic_frost, pastel_aurora
    pet: str = "cat"  # cat, robot, ghost, axolotl, none
    monitor_index: int = 0
    notch_position: str = "top"  # top, bottom, left, right
    top_offset: int = 4
    compact_width: int = 148
    compact_height: int = 32
    expanded_width: int = 400
    expanded_height: int = 220
    auto_hide_idle: bool = True
    auto_gaming_strip: bool = True
    game_click_through: bool = True
    perf_show_cpu: bool = True
    perf_show_ram: bool = True
    perf_show_gpu: bool = True
    perf_show_fps: bool = True
    perf_show_cpu_temp: bool = True
    perf_show_gpu_temp: bool = True
    perf_show_clock: bool = False
    dock_enabled: bool = True
    dock_auto_hide_taskbar: bool = True
    dock_position: str = "bottom"  # bottom, top, left, right
    dock_icon_size: int = 28
    dock_corner_radius: int = 22
    dock_margin: int = 8
    dock_spacing: int = 8
    dock_opacity: int = 86
    dock_hover_zoom: bool = True
    dock_hide_fullscreen: bool = True
    dock_show_start: bool = True
    dock_show_apps: bool = True
    dock_show_media: bool = True
    dock_show_tray: bool = True
    dock_show_clock: bool = True
    dock_show_bell: bool = True
    dock_pinned_apps: List[str] = field(default_factory=list)
    auto_collapse_ms: int = 110
    show_clock_in_pill: bool = True
    show_cpu_in_pill: bool = False
    enable_audio_visualizer: bool = True
    enable_lyrics: bool = True
    weather_city: str = ""
    launch_at_startup: bool = False
    ai_plan_name: str = "Claude Pro"
    ai_daily_token_limit: int = 500000
    notes: str = ""
    shelf_files: List[str] = field(default_factory=list)


def ensure_dirs() -> None:
    global APP_DIR, CONFIG_PATH, SHELF_DIR
    for candidate in (_PRIMARY_DIR, _FALLBACK_DIR):
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            (candidate / "uploads").mkdir(parents=True, exist_ok=True)
            APP_DIR = candidate
            CONFIG_PATH = APP_DIR / "config.json"
            SHELF_DIR = APP_DIR / "uploads"
            return
        except OSError:
            continue


def get_shelf_dir() -> Path:
    ensure_dirs()
    return SHELF_DIR


def load_config() -> NotchConfig:
    ensure_dirs()
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            defaults = asdict(NotchConfig())
            saved_ver = int(data.get("config_version", 1) or 1)
            defaults.update({k: v for k, v in data.items() if k in defaults})
            if saved_ver < 4:
                if defaults.get("theme") == "obsidian":
                    defaults["theme"] = "black"
                if defaults.get("compact_width") in (176, 250):
                    defaults["compact_width"] = 148
                if defaults.get("compact_height") in (34, 36):
                    defaults["compact_height"] = 30
                if defaults.get("expanded_width") in (476, 496):
                    defaults["expanded_width"] = 408
                if defaults.get("expanded_height") in (296, 298):
                    defaults["expanded_height"] = 232
                if defaults.get("auto_collapse_ms") == 550:
                    defaults["auto_collapse_ms"] = 110
                defaults["auto_hide_idle"] = True
            if saved_ver < 5:
                defaults["auto_hide_idle"] = True
                defaults["auto_gaming_strip"] = False
                defaults["config_version"] = 5
            if saved_ver < 6:
                if defaults.get("expanded_width") == 408:
                    defaults["expanded_width"] = 400
                if defaults.get("expanded_height") == 232:
                    defaults["expanded_height"] = 220
                if defaults.get("compact_height") == 30:
                    defaults["compact_height"] = 32
                defaults["config_version"] = 6
            if saved_ver < 7:
                defaults["auto_gaming_strip"] = True
                defaults["config_version"] = 7
            if saved_ver < 8:
                defaults["config_version"] = 8
            if saved_ver < 9:
                defaults["dock_auto_hide_taskbar"] = True
                defaults["config_version"] = 9
            # Filter out shelf files that no longer exist
            defaults["shelf_files"] = [
                p for p in defaults.get("shelf_files", []) if os.path.exists(p)
            ]
            cfg = NotchConfig(**defaults)
            if saved_ver < 9:
                save_config(cfg)
            return cfg
        except Exception:
            pass
    cfg = NotchConfig()
    cfg.launch_at_startup = is_startup_enabled()
    return cfg


def save_config(cfg: NotchConfig) -> None:
    ensure_dirs()
    try:
        CONFIG_PATH.write_text(
            json.dumps(asdict(cfg), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception:
        pass


def is_startup_enabled() -> bool:
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, STARTUP_REG_PATH, 0, winreg.KEY_READ
        ) as key:
            winreg.QueryValueEx(key, STARTUP_VALUE_NAME)
            return True
    except OSError:
        return False


def set_startup_enabled(enabled: bool, project_root: Path) -> bool:
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, STARTUP_REG_PATH, 0, winreg.KEY_SET_VALUE
        ) as key:
            if enabled:
                if getattr(sys, "frozen", False):
                    cmd = f'"{Path(sys.executable).resolve()}"'
                else:
                    python_exe = Path(sys.executable)
                    pythonw = python_exe.with_name("pythonw.exe")
                    exe = str(pythonw if pythonw.exists() else python_exe)
                    entry = str((project_root / "run.py").resolve())
                    cmd = f'"{exe}" "{entry}"'
                winreg.SetValueEx(
                    key, STARTUP_VALUE_NAME, 0, winreg.REG_SZ, cmd
                )
            else:
                try:
                    winreg.DeleteValue(key, STARTUP_VALUE_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False

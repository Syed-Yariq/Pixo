# Pixo

A lightweight, compact Dynamic Island and Pixel Companion desktop utility for Windows 10 and Windows 11, built with Python and PyQt6.

When idle, Pixo sits quietly at the top center of your screen as a `148x30` Pure Black pill displaying your animated pixel companion and the current time. Hovering, clicking, or pressing `Ctrl+Alt+N` smoothly expands it into a `408x232` multi-panel productivity hub.

## Preview

| Idle Pill, Volume HUD, and Media Player | Widgets, Controls, AI Usage, and Notifications |
|---|---|
| ![Pixo Pill and Media Player](assets/pixo-preview.gif) | ![Pixo Panels Overview](assets/pixo-panels.gif) |

---

## Features

### Idle Pill, Themes, and Pixel Companions
- **Minimal Idle State**: Displays only your pixel companion and clock when idle, with a subtle status dot when microphones are muted or actively in use.
- **Live Volume HUD**: Adjusting system volume via keyboard keys or hardware knobs briefly morphs the pill into an interactive volume bar.
- **Themes**: Pure Black (default), Obsidian, Liquid Glass, Acrylic Frost, and Pastel Aurora.
- **Pixel Companions**: Animated Pixel Cat, Byte Bot, Boo Pixel, Pink Axolotl, or None.
- **Slim Gaming Strip**: Automatically switches to a `340x26` top HUD strip (`CPU`, `RAM`, `Net`, `Clock`) when a fullscreen game or application is detected.

### Album-Adaptive Media Player
- Integrates with Windows Global System Media Transport Controls (Spotify, Chrome, Edge, VLC, etc.).
- Extracts the dominant color from album art for a radial ambient background glow and animated wavy seek bar.
- Displays track title, artist, source app badge, elapsed/remaining timestamps, transport controls, and an inline volume bar.

### Volume Mixer and Quick Controls
- **Volume Mixer Tab**: Displays your default output device, master volume bar, quick presets (`25%`, `50%`, `75%`, `100%`), and per-application volume sliders and mute toggles via Windows CoreAudio (`ISimpleAudioVolume`).
- **Quick Controls Tab**: Vertical Brightness slider (DDC/CI via `dxva2.dll` for desktop monitors with WMI fallback for laptops) and Master Volume slider, PC-wide Microphone Mute, Sound Mute, Do Not Disturb, Slim Strip toggle, Theme switcher, and Windows Power Mode selector (`Battery`, `Balanced`, `Performance`).

### Notifications and Clipboard
- **Notifications Center**: Aggregates Windows toast notifications (`wpndatabase.db`) and Pixo system events (microphone access alerts, captures, phone transfers, timer completion), resolving Store package IDs to readable app names with relative timestamps (`now`, `3m`, `1h`).
- **Clipboard History**: Automatically tracks copied text and images/screenshots (from Pixo Capture or `Win+Shift+S`), with live search, thumbnail previews, pin-to-top, and 1-click re-copy.

### Capture, Shelf, and Wi-Fi Phone Transfer
- **Capture Tools**: Area Snip (Windows Snipping Tool), Full Screenshot (saved to `Pictures\Pixo` and copied to the Windows clipboard and Pixo Clipboard panel), H.264 MP4 Screen Recorder (`20 FPS` via `mss` + `PyAV`, saved to `Videos\Pixo`), Screen Color Picker (`#HEX`), and a persistent Quick Scratchpad.
- **File Shelf and QR Transfer**: Drag and drop files onto the pill to stash, copy, or open them later, or start the built-in local Flask server to transfer files to and from your phone over Wi-Fi via QR code.

### Widgets, Device Testing, and AI Usage
- **Widgets Dashboard**: Compact bento grid with a 7-day Calendar card, circular Focus Timer, local Weather (`Open-Meteo`), and CPU, Disk, RAM, and network throughput meters.
- **Device Test and Active Mic Monitor**: Left/Right/Stereo speaker chime tests, live microphone input VU meter with 3-second echo playback, live webcam preview, PC-wide mute across all active microphones, and an **Apps Using Mic** list showing which applications are currently accessing your microphone.
- **AI Usage Panel**: Tracks local token and session activity for Claude (`~/.claude`), Codex CLI (`~/.codex`), Gemini / Antigravity (`~/.gemini`), and running Ollama models, with a configurable daily token goal.

---

## Requirements

- Windows 10 or Windows 11
- Python 3.10+ (tested on Python 3.14)
- Python packages:
  - `PyQt6` (including `PyQt6-Qt6` Multimedia)
  - `pywin32`, `comtypes`
  - `Pillow`, `numpy`
  - `PyAudioWPatch`
  - `mss`, `av`
  - `Flask`, `requests`

---

## Getting Started

### Run Directly
Double-click `Start-Pixo.bat`, or run from a terminal:

```cmd
pythonw run.py
```

To keep a console window open for logs:

```cmd
python run.py
```

### Build a Standalone Executable (Optional)
Because Pixo runs via `pythonw.exe` by default, Windows Task Manager lists it under Python (`pythonw.exe`). You can view Pixo's live RAM usage directly in the system tray tooltip and Settings tab, or build a standalone `dist\Pixo.exe` with PyInstaller:

```cmd
Build-Pixo-Exe.bat
```

---

## Global Hotkeys and Tray Menu

| Shortcut / Action | Behavior |
|---|---|
| `Ctrl + Alt + N` | Expand or collapse Pixo |
| `Ctrl + Alt + M` | Mute or unmute all active microphones PC-wide |
| Left-click tray icon | Toggle expanded hub |
| Right-click tray icon | Toggle Notch, Slim Gaming Strip, Mic Mute, Phone Uploads folder, or Quit |

---

## Project Structure

```text
run.py                              Application entry point and single-instance mutex
Start-Pixo.bat                      Silent background launcher (pythonw)
Build-Pixo-Exe.bat                  Optional PyInstaller one-file executable builder
pixo/
  config.py                         Configuration persistence and Windows startup registry helper
  services/
    ai_usage_service.py             Local Claude, Codex, Gemini/AGY, and Ollama usage scanner
    audio_viz.py                    WASAPI loopback FFT spectrum analyzer
    capture_service.py              Snip, screenshot, H.264 MP4 recorder, and color picker
    device_test_service.py          Speaker chime, mic VU/echo, and QtMultimedia webcam test
    media_helper.ps1                Persistent PowerShell WinRT GSMTC session reader/controller
    media_service.py                Python QThread bridge for media_helper.ps1
    notifications_service.py        Windows toast history and system event aggregator
    online_info.py                  Async weather and synced lyrics fetcher
    system_stats.py                 Win32 telemetry, CoreAudio volume/mixer, DDC/CI brightness, StatsWorker
    wifi_share.py                   Local Flask server for Phone <-> PC Wi-Fi file transfer
  ui/
    icons.py                        Vector QPainter icons for navigation and player controls
    notch_window.py                 Main floating Dynamic Island window and all 11 panels
    pixel_pets.py                   Animated pixel-art companions
    themes.py                       Theme palettes and QSS stylesheet generator
    tray.py                         System tray icon and Win32 global hotkey filter
    widgets.py                      WavySeekBar, SlimVolumeBar, VerticalCapsuleSlider, CalendarCard, etc.
  utils/
    qr.py                           Pure-Python ISO/IEC 18004 QR code generator
```

---

## Configuration

Settings, scratchpad notes, and shelf file paths are stored in `%APPDATA%\Pixo\config.json` (falling back to `.pixo_data\config.json` if `%APPDATA%` is not writable). Files uploaded from a phone via Wi-Fi transfer are saved in `%APPDATA%\Pixo\uploads`.

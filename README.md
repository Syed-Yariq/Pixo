# Pixo

A lightweight, compact **Dynamic Island & Pixel Companion** utility for Windows (`148×30` idle pill, `408×232` expanded hub).

## Features
- **Pure Black & Minimal Idle Pill**: Shows only your animated **Pixel Companion** (Cat, Robot, Ghost, or Axolotl) and the **Time** when idle, expanding smoothly (`OutExpo`) on hover or click (`Ctrl+Alt+N`).
- **Album-Adaptive Media Player**: Automatically extracts the dominant color from the current album art to tint the player and wavy animated seek bar (`WavySeekBar`), with source app badge, inline volume slider, playback controls, and WASAPI loopback spectrum bars.
- **Notifications Center**: Resolves Windows Store app display names (e.g. `WhatsApp`, `Microsoft Teams`, `Spotify`) with colored app badges, relative timestamps (`now`, `3m`, `1h`), live microphone/capture/transfer alerts, and Do Not Disturb mode.
- **AI Usage Panel**: Tracks local **Claude** (`~/.claude`), **Codex CLI** (`~/.codex`), **Gemini / Antigravity** (`~/.gemini`), and running **Ollama** models with daily/7-day token counts, estimated API cost, and configurable daily goal.
- **Clipboard Panel**: Searchable clipboard history with timestamps, pin-to-top, and 1-click copy.
- **Bento Widgets & Quick Controls**: Calendar strip, circular Focus Timer, Weather, CPU/Disk/RAM telemetry, Brightness & Volume vertical capsules, PC-wide Mic Mute (`Ctrl+Alt+M`), Sound Mute, Gaming Slim Strip, Theme selector, and Windows Power Mode switcher (`Battery | Balanced | Performance`).
- **File Shelf & Phone Wi-Fi QR Transfer**: Drag & drop files onto the pill or scan the built-in Wi-Fi QR code to transfer files between PC and phone.
- **Capture Tools**: Windows Snipping Tool, Full Screenshot (saved & copied to clipboard), H.264 MP4 Screen Recorder with live `● REC` pill indicator, Color Picker, and Scratchpad.
- **Device Test & Apps Using Mic**: Left/Right/Stereo speaker test, live mic VU meter + 3s echo playback, live webcam preview, and an **Apps Using Mic** monitor.

## Quick Start
Double-click `Start-Pixo.bat` or run:
```cmd
pythonw run.py
```
*(In Windows Task Manager, Pixo runs as `pythonw.exe`, and also shows its live MB usage in the tray tooltip and Settings. Run `Build-Pixo-Exe.bat` to package a standalone `dist\Pixo.exe`.)*

## Global Hotkeys
- `Ctrl + Alt + N` — Expand / Collapse Pixo
- `Ctrl + Alt + M` — Mute / Unmute ALL Microphones PC-Wide

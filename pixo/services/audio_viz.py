"""Real-time WASAPI loopback audio spectrum analyzer using PyAudioWPatch + pure Python Goertzel."""

from __future__ import annotations

import array
import math
import threading
from typing import List

from PyQt6.QtCore import QObject, pyqtSignal

try:
    import pyaudiowpatch as pyaudio
except Exception:
    pyaudio = None

# PortAudio's C initialization/termination is not thread-safe on Windows
PA_LOCK = threading.RLock()


class AudioSpectrumMonitor(QObject):
    levels_updated = pyqtSignal(list)  # List[float] in 0.0..1.0

    def __init__(self, num_bars: int = 10, parent=None) -> None:
        super().__init__(parent)
        self.num_bars = num_bars
        self._enabled = True
        self._running = False
        self._thread: threading.Thread | None = None
        self._smooth: List[float] = [0.0] * num_bars

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled

    def start(self) -> None:
        if pyaudio is None or self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None

    def _loop(self) -> None:
        pa = None
        stream = None
        try:
            with PA_LOCK:
                pa = pyaudio.PyAudio()
                wasapi_info = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
                default_speakers = pa.get_device_info_by_index(
                    wasapi_info["defaultOutputDevice"]
                )
                if not default_speakers.get("isLoopbackDevice", False):
                    for loopback in pa.get_loopback_device_info_generator():
                        if default_speakers["name"] in loopback["name"]:
                            default_speakers = loopback
                            break
                    else:
                        default_speakers = pa.get_default_wasapi_loopback()

                channels = max(1, int(default_speakers["maxInputChannels"]))
                rate = int(default_speakers["defaultSampleRate"])
                frames = 1024
                step = 4  # 256 samples/frame -> lightweight pure-Python Goertzel
                eff_rate = rate / step

                # Log-spaced center frequencies between 55 Hz and min(11 kHz, 0.42 * eff_rate)
                f_min = 55.0
                f_max = max(300.0, min(11000.0, eff_rate * 0.42))
                ratio = (f_max / f_min) ** (1.0 / max(1, self.num_bars - 1))
                coeffs = []
                for i in range(self.num_bars):
                    freq = f_min * (ratio ** i)
                    w = 2.0 * math.pi * freq / eff_rate
                    coeffs.append(2.0 * math.cos(w))

                stream = pa.open(
                    format=pyaudio.paInt16,
                    channels=channels,
                    rate=rate,
                    frames_per_buffer=frames,
                    input=True,
                    input_device_index=default_speakers["index"],
                )

            while self._running:
                if not self._enabled:
                    self._smooth = [round(v * 0.6, 3) for v in self._smooth]
                    self.levels_updated.emit(list(self._smooth))
                    threading.Event().wait(0.15)
                    continue

                raw = stream.read(frames, exception_on_overflow=False)
                pcm = array.array("h")
                pcm.frombytes(raw)
                n_total = len(pcm) // channels
                if n_total < 64:
                    continue

                # Downsampled mono float samples in -1.0..1.0
                inv = 1.0 / (32768.0 * channels)
                mono: List[float] = []
                sq_sum = 0.0
                for idx in range(0, n_total, step):
                    base = idx * channels
                    s = 0
                    for ch in range(channels):
                        s += pcm[base + ch]
                    v = s * inv
                    mono.append(v)
                    sq_sum += v * v

                n_mono = len(mono)
                rms = math.sqrt(sq_sum / max(1, n_mono))
                if rms < 0.0008:
                    self._smooth = [round(v * 0.72, 3) for v in self._smooth]
                    self.levels_updated.emit(list(self._smooth))
                    continue

                scale = 1.0 / max(1.0, n_mono * 0.18)
                out_bars: List[float] = []
                for i, coeff in enumerate(coeffs):
                    s1 = 0.0
                    s2 = 0.0
                    for x in mono:
                        s0 = x + coeff * s1 - s2
                        s2 = s1
                        s1 = s0
                    power = s1 * s1 + s2 * s2 - coeff * s1 * s2
                    mag = math.sqrt(max(0.0, power)) * scale
                    bar = min(1.0, max(0.0, math.log1p(mag * 3.5) / 2.2))
                    prev = self._smooth[i]
                    val = (prev * 0.35 + bar * 0.65) if bar > prev else (prev * 0.78 + bar * 0.22)
                    out_bars.append(round(val, 3))

                self._smooth = out_bars
                self.levels_updated.emit(list(self._smooth))
        except Exception:
            pass
        finally:
            with PA_LOCK:
                try:
                    if stream is not None:
                        stream.stop_stream()
                        stream.close()
                except Exception:
                    pass
                try:
                    if pa is not None:
                        pa.terminate()
                except Exception:
                    pass

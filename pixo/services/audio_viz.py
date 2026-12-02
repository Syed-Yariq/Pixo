"""Real-time WASAPI loopback audio spectrum analyzer using PyAudioWPatch + numpy."""

from __future__ import annotations

import threading
from typing import List

import numpy as np
from PyQt6.QtCore import QObject, pyqtSignal

try:
    import pyaudiowpatch as pyaudio
except Exception:
    pyaudio = None


class AudioSpectrumMonitor(QObject):
    levels_updated = pyqtSignal(list)  # List[float] in 0.0..1.0

    def __init__(self, num_bars: int = 10, parent=None) -> None:
        super().__init__(parent)
        self.num_bars = num_bars
        self._enabled = True
        self._running = False
        self._thread: threading.Thread | None = None
        self._smooth = np.zeros(num_bars, dtype=np.float32)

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

            stream = pa.open(
                format=pyaudio.paInt16,
                channels=channels,
                rate=rate,
                frames_per_buffer=frames,
                input=True,
                input_device_index=default_speakers["index"],
            )

            freqs = np.fft.rfftfreq(frames, d=1.0 / rate)
            # Log-spaced bands between 45 Hz and 12 kHz
            edges = np.geomspace(45, min(12000, rate * 0.45), self.num_bars + 1)
            band_masks = [
                (freqs >= edges[i]) & (freqs < edges[i + 1])
                for i in range(self.num_bars)
            ]
            window = np.hanning(frames).astype(np.float32)

            while self._running:
                if not self._enabled:
                    self._smooth *= 0.6
                    self.levels_updated.emit(self._smooth.tolist())
                    threading.Event().wait(0.15)
                    continue

                raw = stream.read(frames, exception_on_overflow=False)
                samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
                if channels > 1:
                    samples = samples.reshape(-1, channels).mean(axis=1)
                if len(samples) != frames:
                    continue

                rms = float(np.sqrt(np.mean(samples * samples))) / 32768.0
                if rms < 0.0008:
                    self._smooth *= 0.72
                    self.levels_updated.emit(self._smooth.tolist())
                    continue

                spec = np.abs(np.fft.rfft(samples * window)) / (frames * 1600.0)
                bars = np.zeros(self.num_bars, dtype=np.float32)
                for i, mask in enumerate(band_masks):
                    if np.any(mask):
                        val = float(np.mean(spec[mask]))
                        bars[i] = min(1.0, max(0.0, np.log1p(val * 3.5) / 2.2))

                # Fast attack, smooth decay
                self._smooth = np.where(
                    bars > self._smooth,
                    self._smooth * 0.35 + bars * 0.65,
                    self._smooth * 0.78 + bars * 0.22,
                )
                self.levels_updated.emit([round(float(x), 3) for x in self._smooth])
        except Exception:
            pass
        finally:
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

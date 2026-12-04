"""Audio speaker, microphone live VU/playback, and webcam preview test service."""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING, List, Optional, Tuple

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtGui import QImage

from pixo.services.audio_viz import PA_LOCK

if TYPE_CHECKING:
    from PyQt6.QtMultimedia import (
        QCamera,
        QMediaCaptureSession,
        QVideoFrame,
        QVideoSink,
    )

try:
    import pyaudiowpatch as pyaudio
except Exception:
    pyaudio = None


class DeviceTestService(QObject):
    mic_level_updated = pyqtSignal(float)  # 0.0 .. 1.0
    test_status = pyqtSignal(str)
    camera_frame = pyqtSignal(QImage)
    camera_status = pyqtSignal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._mic_running = False
        self._mic_thread: Optional[threading.Thread] = None
        self._mic_device_index: Optional[int] = None

        self._camera: Optional[QCamera] = None
        self._session: Optional[QMediaCaptureSession] = None
        self._sink: Optional[QVideoSink] = None

    # ---------------- Speaker / Audio Test ----------------

    def play_speaker_test(self, channel: str = "stereo") -> None:
        """channel: 'left', 'right', or 'stereo'."""
        threading.Thread(
            target=self._speaker_worker, args=(channel,), daemon=True
        ).start()

    def _speaker_worker(self, channel: str) -> None:
        if pyaudio is None:
            self.test_status.emit("PyAudio unavailable")
            return
        pa = None
        stream = None
        try:
            import numpy as np

            self.test_status.emit(f"Playing {channel} audio test...")
            with PA_LOCK:
                pa = pyaudio.PyAudio()
                rate = 44100
                dur = 0.75
                t = np.linspace(0, dur, int(rate * dur), endpoint=False, dtype=np.float32)
                env = np.sin(np.pi * t / dur) ** 0.7
                tone = (0.32 * np.sin(2 * np.pi * 523.25 * t) + 0.18 * np.sin(2 * np.pi * 783.99 * t)) * env

                left = tone if channel in ("left", "stereo") else np.zeros_like(tone)
                right = tone if channel in ("right", "stereo") else np.zeros_like(tone)
                stereo = np.column_stack((left, right)).astype(np.float32).tobytes()

                stream = pa.open(format=pyaudio.paFloat32, channels=2, rate=rate, output=True)
            stream.write(stereo)
            self.test_status.emit(f"{channel.title()} test complete")
        except Exception as exc:
            self.test_status.emit(f"Audio test error: {exc}")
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

    # ---------------- Microphone Live VU & 3s Echo Test ----------------

    def list_input_devices(self) -> List[Tuple[int, str]]:
        out: List[Tuple[int, str]] = []
        if pyaudio is None:
            return out
        pa = None
        with PA_LOCK:
            try:
                pa = pyaudio.PyAudio()
                seen = set()
                for idx in range(pa.get_device_count()):
                    info = pa.get_device_info_by_index(idx)
                    if (
                        info.get("maxInputChannels", 0) > 0
                        and not info.get("isLoopbackDevice", False)
                    ):
                        name = str(info.get("name", f"Mic {idx}"))
                        if name not in seen:
                            seen.add(name)
                            out.append((idx, name))
            except Exception:
                pass
            finally:
                try:
                    if pa is not None:
                        pa.terminate()
                except Exception:
                    pass
        return out

    def start_mic_monitor(self, device_index: Optional[int] = None) -> None:
        self.stop_mic_monitor()
        self._mic_device_index = device_index
        if pyaudio is None:
            return
        self._mic_running = True
        self._mic_thread = threading.Thread(target=self._mic_loop, daemon=True)
        self._mic_thread.start()

    def stop_mic_monitor(self) -> None:
        self._mic_running = False
        if self._mic_thread is not None:
            self._mic_thread.join(timeout=1.0)
            self._mic_thread = None
        self.mic_level_updated.emit(0.0)

    def _mic_loop(self) -> None:
        pa = None
        stream = None
        try:
            import numpy as np

            with PA_LOCK:
                pa = pyaudio.PyAudio()
                idx = self._mic_device_index
                if idx is None:
                    info = pa.get_default_input_device_info()
                    idx = int(info["index"])
                else:
                    info = pa.get_device_info_by_index(idx)
                rate = int(info.get("defaultSampleRate", 44100))
                ch = max(1, min(2, int(info.get("maxInputChannels", 1))))
                frames = 1024
                stream = pa.open(
                    format=pyaudio.paInt16,
                    channels=ch,
                    rate=rate,
                    input=True,
                    input_device_index=idx,
                    frames_per_buffer=frames,
                )
            smooth = 0.0
            while self._mic_running:
                raw = stream.read(frames, exception_on_overflow=False)
                samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                rms = float(np.sqrt(np.mean(samples * samples)))
                lvl = min(1.0, rms * 5.0)
                smooth = smooth * 0.55 + lvl * 0.45
                self.mic_level_updated.emit(round(smooth, 3))
        except Exception:
            self.mic_level_updated.emit(0.0)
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

    def record_and_playback_mic(self, device_index: Optional[int] = None) -> None:
        threading.Thread(
            target=self._mic_echo_worker, args=(device_index,), daemon=True
        ).start()

    def _mic_echo_worker(self, device_index: Optional[int]) -> None:
        if pyaudio is None:
            return
        was_monitoring = self._mic_running
        self.stop_mic_monitor()
        pa = None
        in_stream = None
        out_stream = None
        try:
            import numpy as np

            with PA_LOCK:
                pa = pyaudio.PyAudio()
                idx = device_index
                if idx is None:
                    info = pa.get_default_input_device_info()
                    idx = int(info["index"])
                else:
                    info = pa.get_device_info_by_index(idx)
                rate = int(info.get("defaultSampleRate", 44100))
                ch = 1
                frames = 1024
                chunks = []
                in_stream = pa.open(
                    format=pyaudio.paInt16,
                    channels=ch,
                    rate=rate,
                    input=True,
                    input_device_index=idx,
                    frames_per_buffer=frames,
                )
            self.test_status.emit("Recording mic (3s)... Speak now")
            total_chunks = int((rate * 3.0) / frames)
            for _ in range(total_chunks):
                raw = in_stream.read(frames, exception_on_overflow=False)
                chunks.append(raw)
                samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                self.mic_level_updated.emit(min(1.0, float(np.sqrt(np.mean(samples * samples))) * 5.0))
            in_stream.stop_stream()
            in_stream.close()
            in_stream = None

            self.test_status.emit("Playing back mic recording...")
            out_stream = pa.open(format=pyaudio.paInt16, channels=ch, rate=rate, output=True)
            for c in chunks:
                out_stream.write(c)
            self.test_status.emit("Mic playback complete")
        except Exception as exc:
            self.test_status.emit(f"Mic test error: {exc}")
        finally:
            with PA_LOCK:
                for s in (in_stream, out_stream):
                    try:
                        if s is not None:
                            s.stop_stream()
                            s.close()
                    except Exception:
                        pass
                try:
                    if pa is not None:
                        pa.terminate()
                except Exception:
                    pass
            if was_monitoring:
                self.start_mic_monitor(device_index)

    # ---------------- Camera Live Preview ----------------

    def list_cameras(self) -> List[str]:
        from PyQt6.QtMultimedia import QMediaDevices

        return [c.description() for c in QMediaDevices.videoInputs()]

    def start_camera(self, cam_index: int = 0) -> None:
        self.stop_camera()
        from PyQt6.QtMultimedia import (
            QCamera,
            QMediaCaptureSession,
            QMediaDevices,
            QVideoSink,
        )

        cams = QMediaDevices.videoInputs()
        if not cams:
            self.camera_status.emit("No camera detected")
            return
        dev = cams[cam_index] if 0 <= cam_index < len(cams) else cams[0]
        try:
            self._camera = QCamera(dev, self)
            self._sink = QVideoSink(self)
            self._sink.videoFrameChanged.connect(self._on_video_frame)
            self._session = QMediaCaptureSession(self)
            self._session.setCamera(self._camera)
            self._session.setVideoSink(self._sink)
            self._camera.start()
            self.camera_status.emit(f"Live: {dev.description()}")
        except Exception as exc:
            self.camera_status.emit(f"Camera error: {exc}")

    def stop_camera(self) -> None:
        if self._camera is not None:
            try:
                self._camera.stop()
            except Exception:
                pass
            self._camera.deleteLater()
            self._camera = None
        if self._session is not None:
            self._session.deleteLater()
            self._session = None
        if self._sink is not None:
            self._sink.deleteLater()
            self._sink = None

    def _on_video_frame(self, frame: QVideoFrame) -> None:
        if not frame.isValid():
            return
        img = frame.toImage()
        if not img.isNull():
            self.camera_frame.emit(img)

    def shutdown(self) -> None:
        self.stop_mic_monitor()
        self.stop_camera()

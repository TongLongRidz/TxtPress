"""Windows WASAPI per-application / system loopback and microphone audio capture."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, List, Optional

import numpy as np
import sounddevice as sd

from txtpress.audio.preprocessor import (
    TARGET_SAMPLE_RATE,
    AudioPacket,
    BoundedAudioQueue,
    compute_rms,
    pcm_bytes_to_float32_mono,
    resample_linear,
)
from txtpress.audio.windows_enum import is_process_alive
from txtpress.models import AudioStatus


def find_wasapi_helper() -> Optional[Path]:
    """Locate the compiled native WASAPI capture executable (source or frozen PyInstaller bundle)."""
    candidates: List[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        meipass = Path(getattr(sys, "_MEIPASS", exe_dir))
        candidates.extend(
            [
                meipass / "bin" / "wasapi_capture.exe",
                exe_dir / "bin" / "wasapi_capture.exe",
                exe_dir / "_internal" / "bin" / "wasapi_capture.exe",
            ]
        )
    repo_root = Path(__file__).resolve().parents[3]
    candidates.extend(
        [
            repo_root / "native" / "wasapi_capture" / "bin" / "release_out" / "wasapi_capture.exe",
            repo_root / "native" / "wasapi_capture" / "bin" / "Release" / "net11.0" / "wasapi_capture.exe",
            Path.cwd() / "native" / "wasapi_capture" / "bin" / "release_out" / "wasapi_capture.exe",
        ]
    )
    for c in candidates:
        if c.exists():
            return c
    return None


def list_microphone_devices() -> List[str]:
    """List available input (microphone) device names."""
    try:
        devices = sd.query_devices()
        names: List[str] = []
        seen: set[str] = set()
        for dev in devices:
            if dev.get("max_input_channels", 0) > 0:
                name = str(dev.get("name", "")).strip()
                if name and name not in seen:
                    seen.add(name)
                    names.append(name)
        return names
    except Exception:
        return []


class WasapiLoopbackCapture:
    """
    Captures audio from a specific application PID (Windows 10/11 WASAPI Process Loopback)
    or default system audio output (--system) via the native helper.
    Automatically recovers from temporary audio interruptions / device changes.
    """

    def __init__(
        self,
        output_queue: BoundedAudioQueue,
        target_pid: Optional[int] = None,
        source_label: str = "System Audio",
        allow_system_fallback: bool = True,
        on_status: Optional[Callable[[AudioStatus], None]] = None,
    ) -> None:
        self._queue = output_queue
        self._target_pid = target_pid
        self._source_label = source_label
        self._allow_system_fallback = allow_system_fallback
        self._on_status = on_status

        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._proc: Optional[subprocess.Popen] = None
        self._start_monotonic: float = 0.0
        self._paused_total: float = 0.0
        self._pause_started: Optional[float] = None
        self._active_mode: str = "idle"
        self._last_status_emit: float = 0.0

    def start(self) -> None:
        self._stop_event.clear()
        self._pause_event.clear()
        self._start_monotonic = time.monotonic()
        self._paused_total = 0.0
        self._pause_started = None
        self._thread = threading.Thread(target=self._run_loop, name="WasapiCaptureThread", daemon=True)
        self._thread.start()

    def pause(self) -> None:
        if not self._pause_event.is_set():
            self._pause_event.set()
            self._pause_started = time.monotonic()

    def resume(self) -> None:
        if self._pause_event.is_set():
            if self._pause_started is not None:
                self._paused_total += time.monotonic() - self._pause_started
                self._pause_started = None
            self._pause_event.clear()

    def stop(self) -> None:
        self._stop_event.set()
        self._terminate_proc()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        self._emit_status(AudioStatus(active=False, mode="idle", source_label=""))

    def elapsed_session_sec(self) -> float:
        if self._start_monotonic <= 0:
            return 0.0
        now = time.monotonic()
        paused = self._paused_total
        if self._pause_started is not None:
            paused += now - self._pause_started
        return max(0.0, now - self._start_monotonic - paused)

    def _terminate_proc(self) -> None:
        proc = self._proc
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            self._proc = None

    def _emit_status(self, status: AudioStatus, force: bool = False) -> None:
        if not self._on_status:
            return
        now = time.monotonic()
        if force or (now - self._last_status_emit) >= 0.08:
            self._last_status_emit = now
            try:
                self._on_status(status)
            except Exception:
                pass

    def _run_loop(self) -> None:
        helper = find_wasapi_helper()
        if helper is None:
            self._emit_status(
                AudioStatus(
                    active=False,
                    mode="idle",
                    error="Native WASAPI capture helper not found. Build native/wasapi_capture first.",
                ),
                force=True,
            )
            return

        use_pid = self._target_pid
        consecutive_failures = 0

        while not self._stop_event.is_set():
            if use_pid is not None and not is_process_alive(use_pid):
                if self._allow_system_fallback:
                    self._emit_status(
                        AudioStatus(
                            active=True,
                            mode="system_loopback",
                            source_label="All System Audio (fallback: target app closed)",
                            reconnecting=True,
                        ),
                        force=True,
                    )
                    use_pid = None
                else:
                    self._emit_status(
                        AudioStatus(
                            active=False,
                            mode="idle",
                            source_label=self._source_label,
                            error="Selected application closed.",
                        ),
                        force=True,
                    )
                    return

            args = [str(helper), "--rate", str(TARGET_SAMPLE_RATE), "--channels", "1"]
            if use_pid is not None:
                args.extend(["--pid", str(use_pid)])
            else:
                args.append("--system")

            creationflags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
            try:
                proc = subprocess.Popen(
                    args,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    bufsize=0,
                    creationflags=creationflags,
                )
                self._proc = proc
            except Exception as exc:
                self._emit_status(
                    AudioStatus(active=False, mode="idle", error=f"Failed to start capture: {exc}"),
                    force=True,
                )
                return

            # Read initial status header from stderr
            header_line = ""
            try:
                if proc.stderr is not None:
                    raw_line = proc.stderr.readline()
                    header_line = raw_line.decode("utf-8", errors="replace").strip()
            except Exception:
                header_line = ""

            header = {}
            if header_line:
                try:
                    header = json.loads(header_line)
                except json.JSONDecodeError:
                    header = {"status": "error", "message": header_line}

            if header.get("status") != "ready":
                err_msg = header.get("message", "Unknown WASAPI initialization error")
                self._terminate_proc()
                consecutive_failures += 1

                if use_pid is not None and self._allow_system_fallback:
                    # Fallback cleanly to system loopback and inform user explicitly
                    use_pid = None
                    self._source_label = f"All System Audio (fallback: {err_msg})"
                    self._emit_status(
                        AudioStatus(
                            active=True,
                            mode="system_loopback",
                            source_label=self._source_label,
                            reconnecting=True,
                        ),
                        force=True,
                    )
                    time.sleep(0.3)
                    continue

                if consecutive_failures <= 3 and not self._stop_event.is_set():
                    self._emit_status(
                        AudioStatus(
                            active=False,
                            mode="idle",
                            source_label=self._source_label,
                            reconnecting=True,
                            error=f"Audio interrupted ({err_msg}). Reconnecting...",
                        ),
                        force=True,
                    )
                    time.sleep(1.0)
                    continue

                self._emit_status(
                    AudioStatus(active=False, mode="idle", source_label=self._source_label, error=err_msg),
                    force=True,
                )
                return

            consecutive_failures = 0
            sample_rate = int(header.get("sample_rate", TARGET_SAMPLE_RATE))
            channels = int(header.get("channels", 1))
            bits = int(header.get("bits", 16))
            fmt = str(header.get("format", "s16le"))
            mode = str(header.get("mode", "system_loopback"))
            self._active_mode = mode

            self._emit_status(
                AudioStatus(
                    active=True,
                    mode=mode,
                    source_label=self._source_label,
                    sample_rate=sample_rate,
                    reconnecting=False,
                ),
                force=True,
            )

            bytes_per_frame = channels * (bits // 8)
            chunk_frames = max(1, int(sample_rate * 0.10))  # 100ms chunks
            read_size = chunk_frames * bytes_per_frame
            stdout = proc.stdout

            while not self._stop_event.is_set() and stdout is not None:
                data = stdout.read(read_size)
                if not data:
                    break
                if self._pause_event.is_set():
                    self._emit_status(
                        AudioStatus(
                            active=True,
                            mode=mode,
                            source_label=self._source_label,
                            rms_level=0.0,
                            sample_rate=sample_rate,
                            dropped_frames=self._queue.dropped_count,
                        )
                    )
                    continue

                samples = pcm_bytes_to_float32_mono(data, sample_rate, channels, fmt)
                if samples.size == 0:
                    continue

                ts = max(0.0, self.elapsed_session_sec() - (len(samples) / TARGET_SAMPLE_RATE))
                rms = compute_rms(samples)
                self._queue.put_nowait_drop_oldest(
                    AudioPacket(samples=samples, timestamp_sec=ts, source_tag="meeting")
                )
                self._emit_status(
                    AudioStatus(
                        active=True,
                        mode=mode,
                        source_label=self._source_label,
                        rms_level=min(1.0, rms * 6.0),
                        sample_rate=sample_rate,
                        dropped_frames=self._queue.dropped_count,
                    )
                )

            self._terminate_proc()
            if not self._stop_event.is_set():
                # Unexpected EOF (e.g. audio device switched) -> auto-reconnect
                self._emit_status(
                    AudioStatus(
                        active=True,
                        mode=self._active_mode,
                        source_label=self._source_label,
                        reconnecting=True,
                    ),
                    force=True,
                )
                time.sleep(0.8)


class MicrophoneCapture:
    """Optional independent microphone capture via sounddevice (PortAudio/WASAPI)."""

    def __init__(
        self,
        output_queue: BoundedAudioQueue,
        elapsed_fn: Callable[[], float],
        device_name: Optional[str] = None,
    ) -> None:
        self._queue = output_queue
        self._elapsed_fn = elapsed_fn
        self._device_name = device_name
        self._stream: Optional[sd.InputStream] = None
        self._paused = False
        self._src_rate = TARGET_SAMPLE_RATE

    def start(self) -> Optional[str]:
        """Start microphone stream. Returns error message if unavailable, else None."""
        try:
            dev_idx = None
            if self._device_name:
                for i, d in enumerate(sd.query_devices()):
                    if d.get("name") == self._device_name and d.get("max_input_channels", 0) > 0:
                        dev_idx = i
                        break

            dev_info = sd.query_devices(dev_idx, "input")
            self._src_rate = int(dev_info.get("default_samplerate", TARGET_SAMPLE_RATE))
            blocksize = int(self._src_rate * 0.10)

            def _cb(indata, _frames, _time_info, _status) -> None:
                if self._paused:
                    return
                mono = indata[:, 0].astype(np.float32, copy=True)
                if self._src_rate != TARGET_SAMPLE_RATE:
                    mono = resample_linear(mono, self._src_rate, TARGET_SAMPLE_RATE)
                ts = max(0.0, self._elapsed_fn() - (len(mono) / TARGET_SAMPLE_RATE))
                self._queue.put_nowait_drop_oldest(
                    AudioPacket(samples=mono, timestamp_sec=ts, source_tag="mic")
                )

            self._stream = sd.InputStream(
                device=dev_idx,
                channels=1,
                samplerate=self._src_rate,
                dtype="float32",
                blocksize=blocksize,
                callback=_cb,
            )
            self._stream.start()
            return None
        except Exception as exc:
            return f"Microphone unavailable: {exc}"

    def pause(self) -> None:
        self._paused = True

    def resume(self) -> None:
        self._paused = False

    def stop(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None

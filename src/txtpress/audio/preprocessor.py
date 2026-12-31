"""Audio preprocessing: PCM conversion, resampling to 16kHz mono float32, RMS metering, and bounded queue."""

from __future__ import annotations

import queue
from dataclasses import dataclass
from typing import Optional

import numpy as np

TARGET_SAMPLE_RATE = 16000


def pcm_bytes_to_float32_mono(
    raw: bytes,
    sample_rate: int,
    channels: int,
    fmt: str = "s16le",
) -> np.ndarray:
    """Convert raw interleaved PCM bytes into 16kHz mono float32 numpy array in [-1.0, 1.0]."""
    if not raw:
        return np.empty(0, dtype=np.float32)

    if fmt == "f32le":
        samples = np.frombuffer(raw, dtype=np.float32)
    else:
        samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0

    if channels > 1:
        usable = (len(samples) // channels) * channels
        if usable == 0:
            return np.empty(0, dtype=np.float32)
        samples = samples[:usable].reshape(-1, channels).mean(axis=1)

    if sample_rate != TARGET_SAMPLE_RATE and len(samples) > 1:
        samples = resample_linear(samples, sample_rate, TARGET_SAMPLE_RATE)

    return np.ascontiguousarray(samples, dtype=np.float32)


def resample_linear(samples: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
    """Fast, low-overhead linear resampling for real-time audio blocks."""
    if src_rate == dst_rate or len(samples) == 0:
        return samples.astype(np.float32, copy=False)
    dst_len = max(1, int(round(len(samples) * dst_rate / src_rate)))
    x_old = np.linspace(0.0, 1.0, num=len(samples), endpoint=False)
    x_new = np.linspace(0.0, 1.0, num=dst_len, endpoint=False)
    return np.interp(x_new, x_old, samples).astype(np.float32)


def compute_rms(samples: np.ndarray) -> float:
    if samples.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))


def normalize_for_asr(samples: np.ndarray, peak_target: float = 0.92) -> np.ndarray:
    """Gentle peak normalization only when audio is very quiet, avoiding noise amplification."""
    if samples.size == 0:
        return samples
    peak = float(np.max(np.abs(samples)))
    if peak < 1e-4:
        return samples
    if peak > 1.0:
        return (samples / peak * peak_target).astype(np.float32)
    if 0.015 < peak < 0.25:
        gain = min(peak_target / peak, 4.0)
        return np.clip(samples * gain, -1.0, 1.0).astype(np.float32)
    return samples


@dataclass
class AudioPacket:
    samples: np.ndarray  # 16kHz mono float32
    timestamp_sec: float  # monotonic session offset at start of packet
    source_tag: str = "meeting"  # "meeting" | "mic"


class BoundedAudioQueue:
    """Thread-safe bounded queue with drop-oldest backpressure to prevent unbounded RAM growth."""

    def __init__(self, maxsize: int = 200) -> None:
        self._queue: queue.Queue[Optional[AudioPacket]] = queue.Queue(maxsize=maxsize)
        self.dropped_count: int = 0

    def put_nowait_drop_oldest(self, item: AudioPacket) -> None:
        try:
            self._queue.put_nowait(item)
        except queue.Full:
            try:
                self._queue.get_nowait()
                self.dropped_count += 1
            except queue.Empty:
                pass
            try:
                self._queue.put_nowait(item)
            except queue.Full:
                self.dropped_count += 1

    def put_sentinel(self) -> None:
        while True:
            try:
                self._queue.put_nowait(None)
                return
            except queue.Full:
                try:
                    self._queue.get_nowait()
                except queue.Empty:
                    pass

    def get(self, timeout: float = 0.2) -> Optional[AudioPacket]:
        return self._queue.get(timeout=timeout)

    def clear(self) -> None:
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    @property
    def qsize(self) -> int:
        return self._queue.qsize()

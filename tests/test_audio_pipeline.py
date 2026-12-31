"""Unit and integration tests for audio preprocessing, VAD chunking, window enumeration, and WASAPI capture."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import tracemalloc

import numpy as np
import pytest

from txtpress.audio.capture import find_wasapi_helper
from txtpress.audio.preprocessor import (
    TARGET_SAMPLE_RATE,
    AudioPacket,
    BoundedAudioQueue,
    compute_rms,
    pcm_bytes_to_float32_mono,
    resample_linear,
)
from txtpress.audio.vad_chunker import VadUtteranceChunker
from txtpress.audio.windows_enum import list_capturable_windows


def _make_tone(duration_sec: float, amp: float = 0.2, freq: float = 440.0, sr: int = TARGET_SAMPLE_RATE) -> np.ndarray:
    t = np.arange(int(duration_sec * sr), dtype=np.float32) / sr
    return (amp * np.sin(2.0 * np.pi * freq * t)).astype(np.float32)


def _make_silence(duration_sec: float, sr: int = TARGET_SAMPLE_RATE) -> np.ndarray:
    return np.zeros(int(duration_sec * sr), dtype=np.float32)


def test_pcm_conversion_and_resampling() -> None:
    # Stereo 48kHz s16le -> Mono 16kHz float32
    sr = 48000
    n_frames = 4800  # 100ms
    mono_f = np.full(n_frames, 0.5, dtype=np.float32)
    stereo_i16 = np.column_stack([mono_f, mono_f]) * 32767.0
    raw = stereo_i16.astype(np.int16).tobytes()

    out = pcm_bytes_to_float32_mono(raw, sample_rate=sr, channels=2, fmt="s16le")
    assert out.dtype == np.float32
    assert abs(len(out) - 1600) <= 2
    assert np.isclose(np.mean(out), 0.5, atol=0.01)


def test_bounded_audio_queue_drops_oldest() -> None:
    q = BoundedAudioQueue(maxsize=3)
    for i in range(6):
        q.put_nowait_drop_oldest(AudioPacket(samples=np.zeros(10, dtype=np.float32), timestamp_sec=float(i)))
    assert q.qsize == 3
    assert q.dropped_count == 3
    timestamps = [q.get(timeout=0.1).timestamp_sec for _ in range(3)]
    assert timestamps == [3.0, 4.0, 5.0]


def test_vad_chunker_commits_on_silence_with_preroll() -> None:
    chunker = VadUtteranceChunker(
        rms_threshold=0.02,
        silence_commit_sec=0.5,
        max_chunk_sec=8.0,
        min_speech_sec=0.3,
        pre_roll_sec=0.2,
    )
    stream = np.concatenate([_make_silence(1.0), _make_tone(1.2, amp=0.2), _make_silence(0.8)])
    chunks = chunker.push(stream, timestamp_sec=0.0)
    assert len(chunks) == 1
    c = chunks[0]
    # Pre-roll pulls start slightly earlier than 1.0s
    assert 0.7 <= c.start_sec <= 1.05
    assert 2.1 <= c.end_sec <= 2.6
    assert compute_rms(c.samples) > 0.05


def test_vad_chunker_splits_long_speech_without_duplication() -> None:
    chunker = VadUtteranceChunker(
        rms_threshold=0.02,
        silence_commit_sec=0.6,
        max_chunk_sec=4.0,
        min_speech_sec=0.3,
    )
    # 9 seconds of continuous speech
    chunks = chunker.push(_make_tone(9.0, amp=0.2), timestamp_sec=0.0)
    tail = chunker.flush()
    if tail:
        chunks.append(tail)

    assert len(chunks) >= 2
    # Verify monotonic non-overlapping timestamps (no duplicated audio)
    for prev, curr in zip(chunks, chunks[1:]):
        assert curr.start_sec >= prev.end_sec - 1e-3


def test_vad_chunker_bounded_memory_long_running() -> None:
    """Simulate a 30-minute meeting stream and verify memory stays bounded."""
    chunker = VadUtteranceChunker(rms_threshold=0.02, silence_commit_sec=0.5, max_chunk_sec=8.0)
    tracemalloc.start()
    snap1 = tracemalloc.take_snapshot()

    speech_block = _make_tone(0.1, amp=0.15)
    silence_block = _make_silence(0.1)
    ts = 0.0
    # 18,000 blocks of 100ms = 30 minutes
    for i in range(18000):
        blk = speech_block if (i % 50) < 25 else silence_block
        chunker.push(blk, timestamp_sec=ts)
        ts += 0.1

    snap2 = tracemalloc.take_snapshot()
    tracemalloc.stop()
    diff_bytes = sum(stat.size_diff for stat in snap2.compare_to(snap1, "lineno") if stat.size_diff > 0)
    # Internal chunker memory growth must stay well under 2 MB
    assert diff_bytes < 2 * 1024 * 1024


@pytest.mark.skipif(sys.platform != "win32", reason="Windows-only test")
def test_windows_window_enumeration() -> None:
    windows = list_capturable_windows()
    assert isinstance(windows, list)
    for w in windows:
        assert w.pid > 0
        assert len(w.title) > 0
        assert len(w.process_name) > 0


@pytest.mark.skipif(sys.platform != "win32", reason="Windows-only test")
def test_wasapi_helper_system_and_process_loopback() -> None:
    helper = find_wasapi_helper()
    assert helper is not None and helper.exists()

    for args, expected_mode in (
        ([str(helper), "--system", "--rate", "16000", "--channels", "1"], "system_loopback"),
        ([str(helper), "--pid", str(os.getpid()), "--rate", "16000", "--channels", "1"], "process_loopback"),
    ):
        proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            header_raw = proc.stderr.readline().decode("utf-8", errors="replace").strip()
            header = json.loads(header_raw)
            assert header["status"] == "ready"
            assert header["mode"] == expected_mode
            assert header["sample_rate"] in (16000, 48000)
            time.sleep(0.25)
            pcm = proc.stdout.read(3200)
            assert len(pcm) > 0
        finally:
            proc.terminate()
            proc.wait(timeout=3)

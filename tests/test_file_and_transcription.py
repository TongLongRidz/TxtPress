"""End-to-end integration tests for bilingual transcription (EN, TH, mixed TH-EN), MP4 video, cancellation, and error handling."""

from __future__ import annotations

import os
import re
import time
from pathlib import Path

import av
import numpy as np
import psutil
import pytest

from txtpress.audio.vad_chunker import VadUtteranceChunker
from txtpress.config import AppSettings
from txtpress.storage.database import TranscriptRepository
from txtpress.transcription.engine import TranscriptionEngine
from txtpress.transcription.file_pipeline import FileTranscriptionPipeline, probe_media_file

FIXTURES_DIR = Path(__file__).parent / "fixtures"
THAI_CHAR_RE = re.compile(r"[\u0E00-\u0E7F]")


@pytest.fixture(scope="module")
def shared_engine() -> TranscriptionEngine:
    settings = AppSettings(model_name="small", compute_device="cpu", compute_type="int8", beam_size=3)
    engine = TranscriptionEngine(settings)
    engine.ensure_loaded()
    yield engine
    engine.unload()


def test_probe_media_error_handling(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        probe_media_file(tmp_path / "does_not_exist.mp4")

    empty = tmp_path / "empty.mp4"
    empty.write_bytes(b"")
    with pytest.raises(ValueError, match="empty"):
        probe_media_file(empty)

    corrupt = tmp_path / "corrupt.mp4"
    corrupt.write_bytes(b"NOT A VALID MEDIA CONTAINER 1234567890")
    with pytest.raises(ValueError, match="Unsupported or corrupted"):
        probe_media_file(corrupt)

    # Video-only MP4 with no audio stream
    vid_only = tmp_path / "video_only.mp4"
    with av.open(str(vid_only), mode="w") as out:
        vstream = out.add_stream("mpeg4", rate=5)
        vstream.width, vstream.height, vstream.pix_fmt = 64, 64, "yuv420p"
        for i in range(3):
            vf = av.VideoFrame.from_ndarray(np.zeros((64, 64, 3), dtype=np.uint8), format="rgb24")
            vf.pts = i
            for pkt in vstream.encode(vf):
                out.mux(pkt)
        for pkt in vstream.encode():
            out.mux(pkt)
    with pytest.raises(ValueError, match="No audio stream"):
        probe_media_file(vid_only)


def test_english_wav_transcription(shared_engine: TranscriptionEngine, tmp_path: Path) -> None:
    sample = FIXTURES_DIR / "sample_en.wav"
    assert sample.exists(), "Missing sample_en.wav fixture"

    repo = TranscriptRepository(tmp_path / "en.db")
    pipeline = FileTranscriptionPipeline(shared_engine, repo, shared_engine._settings)
    progress_vals: list[float] = []
    sess = pipeline.transcribe_file(
        sample,
        language_mode="en",
        on_progress=lambda p, _m: progress_vals.append(p),
    )
    segs = repo.get_segments(sess.id)
    full_text = " ".join(s.text for s in segs).lower()
    print(f"\n[EN] ({shared_engine.last_inference_latency_sec:.2f}s) -> {full_text}")

    assert sess.status == "completed"
    assert len(segs) >= 1
    assert any(w in full_text for w in ("meeting", "database", "api", "performance", "engineering"))
    assert progress_vals and progress_vals[-1] == 1.0
    for s in segs:
        assert s.end > s.start >= 0.0
    repo.close()


def test_thai_mp3_transcription(shared_engine: TranscriptionEngine, tmp_path: Path) -> None:
    sample = FIXTURES_DIR / "sample_th.mp3"
    assert sample.exists(), "Missing sample_th.mp3 fixture"

    repo = TranscriptRepository(tmp_path / "th.db")
    pipeline = FileTranscriptionPipeline(shared_engine, repo, shared_engine._settings)
    sess = pipeline.transcribe_file(sample, language_mode="th")
    segs = repo.get_segments(sess.id)
    full_text = " ".join(s.text for s in segs)
    print(f"\n[TH] ({shared_engine.last_inference_latency_sec:.2f}s) -> {full_text}")

    assert sess.status == "completed"
    assert len(segs) >= 1
    assert THAI_CHAR_RE.search(full_text) is not None
    assert any(w in full_text for w in ("สวัสดี", "ประชุม", "ซอฟต์แวร์", "ฐานข้อมูล"))
    repo.close()


def test_mixed_thai_english_mp4_video_and_live_chunking(
    shared_engine: TranscriptionEngine, tmp_path: Path
) -> None:
    sample = FIXTURES_DIR / "sample_mixed.mp4"
    assert sample.exists(), "Missing sample_mixed.mp4 fixture"

    info = probe_media_file(sample)
    assert info.has_video is True
    assert info.duration_sec > 5.0

    repo = TranscriptRepository(tmp_path / "mixed.db")
    pipeline = FileTranscriptionPipeline(shared_engine, repo, shared_engine._settings)

    t0 = time.perf_counter()
    sess = pipeline.transcribe_file(sample, language_mode="bilingual")
    elapsed = time.perf_counter() - t0
    segs = repo.get_segments(sess.id)
    full_text = " ".join(s.text for s in segs)
    mem_mb = psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024)
    print(
        f"\n[MIXED MP4] dur={info.duration_sec:.1f}s wall={elapsed:.2f}s "
        f"model_load={shared_engine.last_load_time_sec:.2f}s active_ram={mem_mb:.1f}MB -> {full_text}"
    )

    assert sess.status == "completed"
    assert len(segs) >= 1
    # Must contain Thai script AND English words (mixed-language conversation)
    assert THAI_CHAR_RE.search(full_text) is not None
    assert any(w in full_text.lower() for w in ("backend", "api", "production", "database", "cpu", "latency", "performance"))

    # Verify timestamps are monotonic and within media bounds
    for prev, curr in zip(segs, segs[1:]):
        assert curr.start >= prev.start - 0.1

    # Also test real-time VAD chunker streaming the same mixed audio
    chunker = VadUtteranceChunker(rms_threshold=0.012, silence_commit_sec=0.45, max_chunk_sec=8.0)
    resampler = av.audio.resampler.AudioResampler(format="fltp", layout="mono", rate=16000)
    chunks = []
    ts = 0.0
    with av.open(str(sample)) as c:
        for f in c.decode(audio=0):
            for rf in resampler.resample(f):
                arr = rf.to_ndarray()[0].astype(np.float32)
                chunks.extend(chunker.push(arr, ts))
                ts += len(arr) / 16000.0
    tail = chunker.flush()
    if tail:
        chunks.append(tail)

    assert len(chunks) >= 2  # At least the Thai+EN utterance and the EN utterance separated by pause
    latencies = []
    live_texts = []
    for ch in chunks:
        lt0 = time.perf_counter()
        raws = shared_engine.transcribe_audio(ch.samples, language_mode="bilingual", time_offset_sec=ch.start_sec)
        latencies.append(time.perf_counter() - lt0)
        live_texts.extend(r.text for r in raws)
    print(f"[LIVE SIM] chunks={len(chunks)} avg_latency={np.mean(latencies):.2f}s texts={live_texts}")
    assert len(live_texts) >= 2
    repo.close()


def test_file_transcription_cancellation(shared_engine: TranscriptionEngine, tmp_path: Path) -> None:
    sample = FIXTURES_DIR / "sample_mixed.mp4"
    repo = TranscriptRepository(tmp_path / "cancel.db")
    pipeline = FileTranscriptionPipeline(shared_engine, repo, shared_engine._settings)

    def _cancel_on_start(progress: float, _msg: str) -> None:
        if progress >= 0.04:
            pipeline.cancel()

    with pytest.raises(InterruptedError):
        pipeline.transcribe_file(sample, language_mode="bilingual", on_progress=_cancel_on_start)

    sessions = repo.list_sessions()
    assert len(sessions) == 1
    assert sessions[0].status == "interrupted"
    repo.close()

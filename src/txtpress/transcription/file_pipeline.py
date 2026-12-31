"""Streaming audio/video file transcription pipeline using PyAV (FFmpeg C API)."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional

import av
import numpy as np

from txtpress.audio.preprocessor import TARGET_SAMPLE_RATE
from txtpress.config import AppSettings
from txtpress.models import Segment, Session
from txtpress.storage.database import TranscriptRepository
from txtpress.transcription.engine import TranscriptionEngine

SUPPORTED_MEDIA_EXTENSIONS = {
    ".mp4",
    ".mkv",
    ".mov",
    ".avi",
    ".mp3",
    ".wav",
    ".m4a",
    ".aac",
    ".flac",
    ".webm",
    ".ogg",
    ".opus",
    ".wma",
}


@dataclass
class MediaFileInfo:
    path: str
    filename: str
    size_bytes: int
    duration_sec: float
    audio_codec: str
    sample_rate: int
    channels: int
    has_video: bool


def probe_media_file(file_path: str | Path) -> MediaFileInfo:
    """Inspect a local audio/video file without loading it into memory."""
    p = Path(file_path)
    if not p.exists() or not p.is_file():
        raise FileNotFoundError(f"File not found: {p}")

    size_bytes = p.stat().st_size
    if size_bytes == 0:
        raise ValueError("File is empty (0 bytes).")

    try:
        with av.open(str(p)) as container:
            audio_streams = [s for s in container.streams if s.type == "audio"]
            if not audio_streams:
                raise ValueError("No audio stream found in this media file.")
            audio_stream = audio_streams[0]
            has_video = any(s.type == "video" for s in container.streams)

            duration_sec = 0.0
            if container.duration is not None and container.duration > 0:
                duration_sec = float(container.duration / av.time_base)
            elif audio_stream.duration is not None and audio_stream.time_base is not None:
                duration_sec = float(audio_stream.duration * audio_stream.time_base)

            codec_name = audio_stream.codec_context.name or "unknown"
            sample_rate = int(audio_stream.rate or 0)
            channels = int(audio_stream.channels or 0)

            return MediaFileInfo(
                path=str(p),
                filename=p.name,
                size_bytes=size_bytes,
                duration_sec=max(0.0, duration_sec),
                audio_codec=codec_name,
                sample_rate=sample_rate,
                channels=channels,
                has_video=has_video,
            )
    except av.error.FFmpegError as exc:
        raise ValueError(f"Unsupported or corrupted media file: {exc}") from exc


class FileTranscriptionPipeline:
    """
    Streams decoded audio from local video/audio files in bounded 30-second windows,
    keeping RAM usage flat even for multi-gigabyte videos.
    """

    WINDOW_SEC = 18.0

    def __init__(
        self,
        engine: TranscriptionEngine,
        repo: TranscriptRepository,
        settings: AppSettings,
    ) -> None:
        self._engine = engine
        self._repo = repo
        self._settings = settings
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def transcribe_file(
        self,
        file_path: str | Path,
        language_mode: str = "auto",
        on_progress: Optional[Callable[[float, str], None]] = None,
        on_segment: Optional[Callable[[Segment], None]] = None,
    ) -> Session:
        """
        Synchronously transcribe a media file (call from a background worker thread).
        Returns the persisted Session.
        """
        self._cancel_event.clear()
        info = probe_media_file(file_path)

        session = self._repo.create_session(
            title=Path(info.filename).stem,
            source_type="file",
            source_name=info.filename,
            source_path=info.path,
            language_mode=language_mode,
            model_name=self._settings.model_name,
            status="processing",
        )

        if on_progress:
            on_progress(0.0, "Loading recognition model...")

        try:
            self._engine.ensure_loaded(
                on_status=(lambda msg: on_progress(0.02, msg)) if on_progress else None
            )

            window_samples = int(self.WINDOW_SEC * TARGET_SAMPLE_RATE)
            buffer_parts: List[np.ndarray] = []
            buffer_len = 0
            processed_samples = 0
            total_expected_samples = (
                int(info.duration_sec * TARGET_SAMPLE_RATE) if info.duration_sec > 0 else 0
            )

            resampler = av.audio.resampler.AudioResampler(
                format="fltp",
                layout="mono",
                rate=TARGET_SAMPLE_RATE,
            )

            with av.open(info.path) as container:
                audio_stream = next(s for s in container.streams if s.type == "audio")
                audio_stream.thread_type = "AUTO"

                if on_progress:
                    on_progress(0.05, f"Decoding and transcribing {info.filename}...")

                for frame in container.decode(audio_stream):
                    if self._cancel_event.is_set():
                        self._repo.update_session(
                            session.id,
                            status="interrupted",
                            duration_sec=processed_samples / TARGET_SAMPLE_RATE,
                        )
                        raise InterruptedError("Transcription cancelled by user.")

                    resampled_frames = resampler.resample(frame)
                    if not isinstance(resampled_frames, list):
                        resampled_frames = [resampled_frames] if resampled_frames is not None else []

                    for rframe in resampled_frames:
                        arr = rframe.to_ndarray()
                        if arr.ndim == 2:
                            arr = arr[0]
                        arr = np.ascontiguousarray(arr, dtype=np.float32)
                        if arr.size == 0:
                            continue

                        buffer_parts.append(arr)
                        buffer_len += arr.size

                        while buffer_len >= window_samples:
                            if self._cancel_event.is_set():
                                self._repo.update_session(
                                    session.id,
                                    status="interrupted",
                                    duration_sec=processed_samples / TARGET_SAMPLE_RATE,
                                )
                                raise InterruptedError("Transcription cancelled by user.")

                            combined = np.concatenate(buffer_parts)
                            window_audio = combined[:window_samples]
                            remainder = combined[window_samples:]
                            buffer_parts = [remainder] if remainder.size > 0 else []
                            buffer_len = remainder.size

                            offset_sec = processed_samples / TARGET_SAMPLE_RATE
                            self._transcribe_window(
                                session.id,
                                window_audio,
                                offset_sec,
                                language_mode,
                                on_segment,
                            )
                            processed_samples += window_audio.size

                            if on_progress:
                                if total_expected_samples > 0:
                                    pct = min(0.98, processed_samples / total_expected_samples)
                                else:
                                    pct = 0.5
                                elapsed_str = f"{processed_samples / TARGET_SAMPLE_RATE:.0f}s"
                                total_str = f" / {info.duration_sec:.0f}s" if info.duration_sec > 0 else ""
                                on_progress(pct, f"Transcribing ({elapsed_str}{total_str})...")

                # Flush resampler
                flushed = resampler.resample(None)
                if flushed:
                    if not isinstance(flushed, list):
                        flushed = [flushed]
                    for rframe in flushed:
                        arr = rframe.to_ndarray()
                        if arr.ndim == 2:
                            arr = arr[0]
                        if arr.size > 0:
                            buffer_parts.append(np.ascontiguousarray(arr, dtype=np.float32))
                            buffer_len += arr.size

                # Process final partial window
                if buffer_len > 0 and not self._cancel_event.is_set():
                    final_audio = np.concatenate(buffer_parts)
                    offset_sec = processed_samples / TARGET_SAMPLE_RATE
                    self._transcribe_window(
                        session.id,
                        final_audio,
                        offset_sec,
                        language_mode,
                        on_segment,
                    )
                    processed_samples += final_audio.size

            final_duration = max(info.duration_sec, processed_samples / TARGET_SAMPLE_RATE)
            self._repo.update_session(session.id, status="completed", duration_sec=final_duration)
            if on_progress:
                on_progress(1.0, "Completed")

            if self._settings.unload_model_when_idle:
                self._engine.unload()

            return self._repo.get_session(session.id) or session

        except InterruptedError:
            raise
        except Exception as exc:
            self._repo.update_session(session.id, status="error")
            raise ValueError(f"Failed to transcribe media file: {exc}") from exc

    def _transcribe_window(
        self,
        session_id: str,
        window_audio: np.ndarray,
        offset_sec: float,
        language_mode: str,
        on_segment: Optional[Callable[[Segment], None]],
    ) -> None:
        raw_segments = self._engine.transcribe_audio(
            window_audio,
            language_mode=language_mode,
            time_offset_sec=offset_sec,
            use_vad_filter=True,
        )
        for raw in raw_segments:
            seg = Segment(
                session_id=session_id,
                start=raw.start,
                end=raw.end,
                text=raw.text,
                language=raw.language,
                confidence=raw.confidence,
            )
            saved = self._repo.add_segment(seg)
            if on_segment:
                on_segment(saved)

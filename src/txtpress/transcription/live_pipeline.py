"""Real-time meeting transcription pipeline connecting audio capture, VAD chunking, ASR, and SQLite."""

from __future__ import annotations

import queue
import threading
import time
from datetime import datetime
from typing import Callable, Optional

from txtpress.audio.capture import MicrophoneCapture, WasapiLoopbackCapture
from txtpress.audio.preprocessor import BoundedAudioQueue
from txtpress.audio.vad_chunker import UtteranceChunk, VadUtteranceChunker
from txtpress.config import AppSettings
from txtpress.models import AudioStatus, Segment, Session
from txtpress.storage.database import TranscriptRepository
from txtpress.transcription.engine import TranscriptionEngine


class LiveTranscriptionPipeline:
    """
    Coordinates live meeting capture and real-time incremental transcription.
    Audio capture runs on its own thread decoupled from Whisper inference via a bounded queue.
    """

    def __init__(
        self,
        engine: TranscriptionEngine,
        repo: TranscriptRepository,
        settings: AppSettings,
        on_segment: Optional[Callable[[Segment], None]] = None,
        on_audio_status: Optional[Callable[[AudioStatus], None]] = None,
        on_status_text: Optional[Callable[[str], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._engine = engine
        self._repo = repo
        self._settings = settings
        self._on_segment = on_segment
        self._on_audio_status = on_audio_status
        self._on_status_text = on_status_text
        self._on_error = on_error

        self._audio_queue: Optional[BoundedAudioQueue] = None
        self._loopback: Optional[WasapiLoopbackCapture] = None
        self._mic: Optional[MicrophoneCapture] = None
        self._worker_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._paused = False
        self._session: Optional[Session] = None
        self._language_mode: str = settings.language_mode
        self._dual_source: bool = False

    @property
    def session(self) -> Optional[Session]:
        return self._session

    @property
    def is_running(self) -> bool:
        return self._worker_thread is not None and self._worker_thread.is_alive()

    @property
    def is_paused(self) -> bool:
        return self._paused

    def elapsed_sec(self) -> float:
        if self._loopback is not None:
            return self._loopback.elapsed_session_sec()
        return 0.0

    def set_language_mode(self, language_mode: str) -> None:
        self._language_mode = language_mode

    def start(
        self,
        target_pid: Optional[int],
        source_label: str,
        language_mode: str,
        include_mic: bool = False,
        mic_device: Optional[str] = None,
    ) -> Session:
        if self.is_running:
            raise RuntimeError("Live transcription is already running")

        self._language_mode = language_mode
        self._stop_event.clear()
        self._paused = False
        self._dual_source = False

        timestamp_label = datetime.now().strftime("%Y-%m-%d %H:%M")
        title = f"{source_label} — {timestamp_label}"
        self._session = self._repo.create_session(
            title=title,
            source_type="live",
            source_name=source_label,
            language_mode=language_mode,
            model_name=self._settings.model_name,
            status="recording",
        )

        # ~20 seconds max buffered audio packets (200 * 100ms) -> bounded memory
        self._audio_queue = BoundedAudioQueue(maxsize=200)

        self._loopback = WasapiLoopbackCapture(
            output_queue=self._audio_queue,
            target_pid=target_pid,
            source_label=source_label,
            allow_system_fallback=self._settings.allow_system_fallback,
            on_status=self._handle_audio_status,
        )
        self._loopback.start()

        if include_mic:
            self._mic = MicrophoneCapture(
                output_queue=self._audio_queue,
                elapsed_fn=self._loopback.elapsed_session_sec,
                device_name=mic_device,
            )
            mic_err = self._mic.start()
            if mic_err:
                self._mic = None
                if self._on_status_text:
                    self._on_status_text(f"Recording meeting audio ({mic_err})")
            else:
                self._dual_source = True

        self._worker_thread = threading.Thread(
            target=self._transcription_loop, name="LiveTranscriptionWorker", daemon=True
        )
        self._worker_thread.start()
        return self._session

    def pause(self) -> None:
        if not self.is_running or self._paused:
            return
        self._paused = True
        if self._loopback:
            self._loopback.pause()
        if self._mic:
            self._mic.pause()
        if self._session:
            self._repo.update_session(self._session.id, status="paused", duration_sec=self.elapsed_sec())
        if self._on_status_text:
            self._on_status_text("Paused")

    def resume(self) -> None:
        if not self.is_running or not self._paused:
            return
        self._paused = False
        if self._loopback:
            self._loopback.resume()
        if self._mic:
            self._mic.resume()
        if self._session:
            self._repo.update_session(self._session.id, status="recording")
        if self._on_status_text:
            self._on_status_text("Listening...")

    def stop(self) -> Optional[Session]:
        self._stop_event.set()
        duration = self.elapsed_sec()

        if self._mic:
            self._mic.stop()
            self._mic = None
        if self._loopback:
            self._loopback.stop()
            self._loopback = None
        if self._audio_queue:
            self._audio_queue.put_sentinel()

        if self._worker_thread and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=15.0)
        self._worker_thread = None

        if self._session:
            self._repo.update_session(self._session.id, status="completed", duration_sec=duration)
            self._session = self._repo.get_session(self._session.id)

        if self._settings.unload_model_when_idle:
            self._engine.unload()

        return self._session

    def _handle_audio_status(self, status: AudioStatus) -> None:
        if self._on_audio_status:
            self._on_audio_status(status)
        if status.error and self._on_error:
            self._on_error(status.error)

    def _transcription_loop(self) -> None:
        try:
            self._engine.ensure_loaded(on_status=self._on_status_text)
        except Exception as exc:
            if self._on_error:
                self._on_error(f"Failed to load speech model: {exc}")
            if self._session:
                self._repo.update_session(self._session.id, status="error")
            return

        if self._on_status_text:
            self._on_status_text("Listening...")

        chunkers = {
            "meeting": VadUtteranceChunker(
                rms_threshold=self._settings.vad_threshold,
                silence_commit_sec=self._settings.silence_commit_sec,
                max_chunk_sec=self._settings.max_chunk_sec,
                min_speech_sec=self._settings.min_speech_sec,
                source_tag="meeting",
            ),
            "mic": VadUtteranceChunker(
                rms_threshold=self._settings.vad_threshold,
                silence_commit_sec=self._settings.silence_commit_sec,
                max_chunk_sec=self._settings.max_chunk_sec,
                min_speech_sec=self._settings.min_speech_sec,
                source_tag="mic",
            ),
        }

        assert self._audio_queue is not None
        while not self._stop_event.is_set():
            try:
                pkt = self._audio_queue.get(timeout=0.2)
            except queue.Empty:
                continue
            if pkt is None:
                break

            chunker = chunkers.get(pkt.source_tag, chunkers["meeting"])
            ready_chunks = chunker.push(pkt.samples, pkt.timestamp_sec)
            for chunk in ready_chunks:
                self._process_chunk(chunk)

        # Flush any trailing speech when stopping
        for chunker in chunkers.values():
            final_chunk = chunker.flush()
            if final_chunk is not None:
                self._process_chunk(final_chunk)

        if self._on_status_text:
            self._on_status_text("Stopped")

    def _process_chunk(self, chunk: UtteranceChunk) -> None:
        if self._session is None:
            return
        try:
            if self._on_status_text:
                self._on_status_text("Transcribing...")
            raw_segments = self._engine.transcribe_audio(
                chunk.samples,
                language_mode=self._language_mode,
                time_offset_sec=chunk.start_sec,
                use_vad_filter=True,
            )
            speaker: Optional[str] = None
            if self._dual_source:
                speaker = "You (Mic)" if chunk.source_tag == "mic" else "Remote"

            for raw in raw_segments:
                seg = Segment(
                    session_id=self._session.id,
                    start=raw.start,
                    end=raw.end,
                    text=raw.text,
                    language=raw.language,
                    speaker=speaker,
                    confidence=raw.confidence,
                )
                saved = self._repo.add_segment(seg)
                if self._on_segment:
                    self._on_segment(saved)

            if self._on_status_text and not self._stop_event.is_set() and not self._paused:
                self._on_status_text("Listening...")
        except Exception as exc:
            if self._on_error:
                self._on_error(f"Transcription error: {exc}")

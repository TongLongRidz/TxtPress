"""Voice-activity-driven utterance chunker for low-latency real-time transcription."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import List, Optional

import numpy as np

from txtpress.audio.preprocessor import TARGET_SAMPLE_RATE, compute_rms


@dataclass
class UtteranceChunk:
    samples: np.ndarray  # 16kHz mono float32
    start_sec: float
    end_sec: float
    source_tag: str = "meeting"


class VadUtteranceChunker:
    """
    Segments a continuous 16kHz audio stream into speech utterances.

    Design properties:
    - Bounded internal memory: never buffers beyond `max_chunk_sec`.
    - Pre-roll buffer (`pre_roll_sec`) preserves word onsets before energy crosses threshold.
    - Commits once on trailing silence (`silence_commit_sec`) or when reaching `max_chunk_sec`.
    - When forced to split at `max_chunk_sec`, tries to split at the quietest 100ms frame
      near the end to avoid cutting mid-word, without duplicating already-committed audio.
    """

    def __init__(
        self,
        sample_rate: int = TARGET_SAMPLE_RATE,
        rms_threshold: float = 0.012,
        silence_commit_sec: float = 0.70,
        max_chunk_sec: float = 10.0,
        min_speech_sec: float = 0.35,
        pre_roll_sec: float = 0.25,
        source_tag: str = "meeting",
    ) -> None:
        self.sample_rate = sample_rate
        self.rms_threshold = rms_threshold
        self.silence_commit_sec = silence_commit_sec
        self.max_chunk_sec = max_chunk_sec
        self.min_speech_sec = min_speech_sec
        self.pre_roll_samples = int(pre_roll_sec * sample_rate)
        self.source_tag = source_tag

        self._pre_roll: deque[np.ndarray] = deque()
        self._pre_roll_len: int = 0
        self._pre_roll_start_sec: float = 0.0

        self._active_blocks: List[np.ndarray] = []
        self._active_samples: int = 0
        self._utterance_start_sec: float = 0.0
        self._in_speech: bool = False
        self._silence_samples: int = 0
        self._speech_samples: int = 0

    def reset(self) -> None:
        self._pre_roll.clear()
        self._pre_roll_len = 0
        self._active_blocks.clear()
        self._active_samples = 0
        self._in_speech = False
        self._silence_samples = 0
        self._speech_samples = 0

    def push(self, samples: np.ndarray, timestamp_sec: float) -> List[UtteranceChunk]:
        """Feed a block of 16kHz float32 audio; returns 0 or more completed UtteranceChunks."""
        if samples.size == 0:
            return []

        chunks: List[UtteranceChunk] = []
        # Process in 100ms sub-frames so VAD timing is crisp regardless of input packet size
        frame_len = max(1, int(self.sample_rate * 0.10))
        offset = 0
        total = len(samples)

        while offset < total:
            sub = samples[offset : offset + frame_len]
            sub_ts = timestamp_sec + (offset / self.sample_rate)
            offset += len(sub)

            rms = compute_rms(sub)
            is_voiced = rms >= self.rms_threshold

            if not self._in_speech:
                if is_voiced:
                    self._in_speech = True
                    self._silence_samples = 0
                    self._speech_samples = len(sub)
                    if self._pre_roll:
                        self._active_blocks = list(self._pre_roll)
                        self._active_samples = self._pre_roll_len
                        self._utterance_start_sec = max(
                            0.0, sub_ts - (self._pre_roll_len / self.sample_rate)
                        )
                        self._pre_roll.clear()
                        self._pre_roll_len = 0
                    else:
                        self._active_blocks = []
                        self._active_samples = 0
                        self._utterance_start_sec = sub_ts
                    self._active_blocks.append(sub)
                    self._active_samples += len(sub)
                else:
                    self._append_pre_roll(sub)
            else:
                self._active_blocks.append(sub)
                self._active_samples += len(sub)
                if is_voiced:
                    self._silence_samples = 0
                    self._speech_samples += len(sub)
                else:
                    self._silence_samples += len(sub)

                silence_sec = self._silence_samples / self.sample_rate
                active_sec = self._active_samples / self.sample_rate

                if silence_sec >= self.silence_commit_sec:
                    chunk = self._finalize_utterance(trim_trailing_silence=True)
                    if chunk is not None:
                        chunks.append(chunk)
                elif active_sec >= self.max_chunk_sec:
                    chunk = self._split_at_quietest_point()
                    if chunk is not None:
                        chunks.append(chunk)

        return chunks

    def flush(self) -> Optional[UtteranceChunk]:
        """Force-emit any buffered speech at session stop/pause."""
        if not self._in_speech or self._active_samples == 0:
            self.reset()
            return None
        chunk = self._finalize_utterance(trim_trailing_silence=False)
        self.reset()
        return chunk

    def _append_pre_roll(self, sub: np.ndarray) -> None:
        self._pre_roll.append(sub)
        self._pre_roll_len += len(sub)
        while self._pre_roll_len > self.pre_roll_samples and len(self._pre_roll) > 1:
            dropped = self._pre_roll.popleft()
            self._pre_roll_len -= len(dropped)

    def _finalize_utterance(self, trim_trailing_silence: bool) -> Optional[UtteranceChunk]:
        speech_sec = self._speech_samples / self.sample_rate
        if speech_sec < self.min_speech_sec or not self._active_blocks:
            self._active_blocks.clear()
            self._active_samples = 0
            self._in_speech = False
            self._silence_samples = 0
            self._speech_samples = 0
            return None

        audio = np.concatenate(self._active_blocks)
        if trim_trailing_silence and self._silence_samples > int(0.25 * self.sample_rate):
            keep_tail = int(0.20 * self.sample_rate)
            trim = max(0, self._silence_samples - keep_tail)
            if trim < len(audio):
                audio = audio[: len(audio) - trim]

        start_sec = self._utterance_start_sec
        end_sec = start_sec + (len(audio) / self.sample_rate)

        self._active_blocks.clear()
        self._active_samples = 0
        self._in_speech = False
        self._silence_samples = 0
        self._speech_samples = 0

        return UtteranceChunk(
            samples=np.ascontiguousarray(audio, dtype=np.float32),
            start_sec=start_sec,
            end_sec=end_sec,
            source_tag=self.source_tag,
        )

    def _split_at_quietest_point(self) -> Optional[UtteranceChunk]:
        """Split a long continuous utterance near the quietest frame in the last 25%."""
        audio = np.concatenate(self._active_blocks)
        total = len(audio)
        search_start = int(total * 0.72)
        win = max(1, int(0.10 * self.sample_rate))

        best_idx = total
        best_rms = float("inf")
        for idx in range(search_start, max(search_start + 1, total - win), win // 2):
            frame_rms = compute_rms(audio[idx : idx + win])
            if frame_rms < best_rms:
                best_rms = frame_rms
                best_idx = idx + win // 2

        emit_audio = audio[:best_idx]
        remainder = audio[best_idx:]

        start_sec = self._utterance_start_sec
        end_sec = start_sec + (len(emit_audio) / self.sample_rate)

        self._active_blocks = [remainder] if len(remainder) > 0 else []
        self._active_samples = len(remainder)
        self._utterance_start_sec = end_sec
        self._silence_samples = 0
        self._speech_samples = len(remainder)

        if len(emit_audio) / self.sample_rate < self.min_speech_sec:
            return None

        return UtteranceChunk(
            samples=np.ascontiguousarray(emit_audio, dtype=np.float32),
            start_sec=start_sec,
            end_sec=end_sec,
            source_tag=self.source_tag,
        )

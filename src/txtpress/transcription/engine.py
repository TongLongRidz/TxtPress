"""Lazy-loaded faster-whisper (CTranslate2) speech recognition engine with model management."""

from __future__ import annotations

import os
import re
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, List, Optional, Tuple

import numpy as np

from txtpress.audio.preprocessor import normalize_for_asr
from txtpress.config import AppSettings, SUPPORTED_MODELS

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")


@dataclass
class RawTranscriptSegment:
    start: float
    end: float
    text: str
    language: Optional[str] = None
    confidence: Optional[float] = None


# Common Whisper hallucination phrases produced on near-silent chunks
_HALLUCINATION_RE = re.compile(
    r"^(\s*[.\-_,!?\u2026]+\s*|thank you\.?|thanks for watching\.?|"
    r"subtitles by.*|mbc.*|amara\.org.*|ขอบคุณที่รับชม\.?|โปรดติดตามตอนต่อไป\.?)$",
    re.IGNORECASE,
)
_THAI_RE = re.compile(r"[\u0E00-\u0E7F]")
_LATIN_WORD_RE = re.compile(r"[A-Za-z]{2,}")


def infer_segment_language(text: str, detected_lang: Optional[str]) -> Optional[str]:
    """Refine per-segment language tag to accurately surface mixed Thai/English speech."""
    has_th = _THAI_RE.search(text) is not None
    has_en = _LATIN_WORD_RE.search(text) is not None
    if has_th and has_en:
        return "th/en"
    if has_th:
        return "th"
    if has_en and detected_lang in (None, "th", "en"):
        return "en"
    return detected_lang


def detect_available_devices() -> dict:
    cuda_count = 0
    try:
        import ctranslate2

        cuda_count = ctranslate2.get_cuda_device_count()
    except Exception:
        cuda_count = 0
    return {
        "cuda_available": cuda_count > 0,
        "cuda_count": cuda_count,
        "cpu_cores": os.cpu_count() or 4,
    }


def resolve_device_and_compute(device_pref: str, compute_pref: str) -> Tuple[str, str]:
    info = detect_available_devices()
    if device_pref == "cuda" and info["cuda_available"]:
        device = "cuda"
    elif device_pref == "auto" and info["cuda_available"]:
        device = "cuda"
    else:
        device = "cpu"

    if compute_pref != "auto":
        compute_type = compute_pref
    elif device == "cuda":
        compute_type = "float16"
    else:
        compute_type = "int8"

    return device, compute_type


def clean_transcript_text(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text


class TranscriptionEngine:
    """
    Single shared speech recognition engine.
    - Loads model lazily on first transcription.
    - Never runs multiple models concurrently.
    - Reloads automatically if model/device/compute settings change.
    """

    def __init__(self, settings: AppSettings) -> None:
        self._settings = settings
        self._lock = threading.RLock()
        self._model: Optional[Any] = None
        self._loaded_signature: Optional[Tuple[str, str, str, int]] = None
        self.last_load_time_sec: float = 0.0
        self.last_inference_latency_sec: float = 0.0

    def update_settings(self, settings: AppSettings) -> None:
        with self._lock:
            self._settings = settings
            if self._model is not None and self._loaded_signature != self._desired_signature():
                self.unload()

    def _desired_signature(self) -> Tuple[str, str, str, int]:
        device, compute_type = resolve_device_and_compute(
            self._settings.compute_device, self._settings.compute_type
        )
        threads = self._settings.cpu_threads
        if threads <= 0:
            threads = max(2, min(8, (os.cpu_count() or 4) // 2 + 2))
        return (self._settings.model_name, device, compute_type, threads)

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    @property
    def active_device(self) -> str:
        if self._loaded_signature:
            return f"{self._loaded_signature[1]} ({self._loaded_signature[2]})"
        return f"{self._settings.compute_device} ({self._settings.compute_type})"

    def ensure_loaded(self, on_status: Optional[Callable[[str], None]] = None) -> Any:
        with self._lock:
            sig = self._desired_signature()
            if self._model is not None and self._loaded_signature == sig:
                return self._model

            self.unload()
            model_name, device, compute_type, threads = sig
            models_dir = str(self._settings.resolved_models_dir())
            if on_status:
                on_status(f"Loading model '{model_name}' on {device} ({compute_type})...")

            from faster_whisper import WhisperModel

            t0 = time.perf_counter()
            self._model = WhisperModel(
                model_name,
                device=device,
                compute_type=compute_type,
                cpu_threads=threads,
                download_root=models_dir,
            )
            self._loaded_signature = sig
            self.last_load_time_sec = time.perf_counter() - t0
            if on_status:
                on_status(f"Model '{model_name}' ready ({self.last_load_time_sec:.1f}s)")
            return self._model

    def unload(self) -> None:
        with self._lock:
            self._model = None
            self._loaded_signature = None

    def transcribe_audio(
        self,
        audio_16k: np.ndarray,
        language_mode: str = "auto",
        time_offset_sec: float = 0.0,
        use_vad_filter: bool = True,
        on_status: Optional[Callable[[str], None]] = None,
    ) -> List[RawTranscriptSegment]:
        """Transcribe a 16kHz mono float32 numpy array and return timestamped segments."""
        if audio_16k.size < 1600:  # < 100ms
            return []

        model = self.ensure_loaded(on_status=on_status)
        prepared = normalize_for_asr(audio_16k)

        language: Optional[str] = None
        if language_mode == "th":
            language = "th"
        elif language_mode == "en":
            language = "en"
        else:
            # "bilingual" or "auto": let Whisper detect language per utterance/window
            # so mixed Thai/English conversations can switch freely.
            language = None

        t0 = time.perf_counter()
        with self._lock:
            segments_iter, info = model.transcribe(
                prepared,
                language=language,
                task="transcribe",
                beam_size=max(1, int(self._settings.beam_size)),
                best_of=max(1, int(self._settings.beam_size)),
                temperature=0.0,
                condition_on_previous_text=False,
                vad_filter=use_vad_filter,
                vad_parameters={"min_silence_duration_ms": 350, "speech_pad_ms": 200},
                no_speech_threshold=0.60,
                compression_ratio_threshold=2.4,
                log_prob_threshold=-1.0,
            )

            detected_lang = getattr(info, "language", None) or language
            results: List[RawTranscriptSegment] = []

            for seg in segments_iter:
                text = clean_transcript_text(seg.text)
                if not text:
                    continue
                no_speech_prob = float(getattr(seg, "no_speech_prob", 0.0) or 0.0)
                if no_speech_prob > 0.72 and _HALLUCINATION_RE.match(text):
                    continue
                if len(text) <= 2 and no_speech_prob > 0.65:
                    continue

                avg_logprob = getattr(seg, "avg_logprob", None)
                confidence = None
                if avg_logprob is not None:
                    confidence = round(float(np.exp(max(-5.0, min(0.0, avg_logprob)))), 3)

                start = max(0.0, float(seg.start) + time_offset_sec)
                end = max(start + 0.05, float(seg.end) + time_offset_sec)
                seg_lang = (
                    infer_segment_language(text, detected_lang)
                    if language_mode in ("auto", "bilingual")
                    else detected_lang
                )
                results.append(
                    RawTranscriptSegment(
                        start=start,
                        end=end,
                        text=text,
                        language=seg_lang,
                        confidence=confidence,
                    )
                )

        self.last_inference_latency_sec = time.perf_counter() - t0
        return results

    # --- Model Management ---

    def list_model_statuses(self) -> List[dict]:
        models_dir = self._settings.resolved_models_dir()
        statuses = []
        for model_id, description in SUPPORTED_MODELS:
            path = self._find_cached_model_dir(models_dir, model_id)
            size_bytes = self._dir_size(path) if path else 0
            statuses.append(
                {
                    "id": model_id,
                    "description": description,
                    "downloaded": path is not None and size_bytes > 0,
                    "size_bytes": size_bytes,
                    "path": str(path) if path else "",
                }
            )
        return statuses

    def download_model_by_name(self, model_name: str) -> str:
        from faster_whisper import download_model as fw_download_model

        models_dir = str(self._settings.resolved_models_dir())
        return fw_download_model(model_name, cache_dir=models_dir)

    def delete_model_by_name(self, model_name: str) -> bool:
        with self._lock:
            if self._loaded_signature and self._loaded_signature[0] == model_name:
                self.unload()
        models_dir = self._settings.resolved_models_dir()
        path = self._find_cached_model_dir(models_dir, model_name)
        if path and path.exists():
            shutil.rmtree(path, ignore_errors=True)
            return True
        return False

    @staticmethod
    def _find_cached_model_dir(models_dir: Path, model_id: str) -> Optional[Path]:
        if not models_dir.exists():
            return None
        # faster-whisper stores HF cache folders like models--Systran--faster-whisper-small
        # or models--mobiuslabsgmbh--faster-whisper-large-v3-turbo
        needle = model_id.lower()
        for child in models_dir.iterdir():
            if not child.is_dir():
                continue
            name_lower = child.name.lower()
            if name_lower.endswith(f"-{needle}") or name_lower == needle:
                return child
        return None

    @staticmethod
    def _dir_size(path: Optional[Path]) -> int:
        if path is None or not path.exists():
            return 0
        total = 0
        for f in path.rglob("*"):
            if f.is_file():
                try:
                    total += f.stat().st_size
                except OSError:
                    pass
        return total

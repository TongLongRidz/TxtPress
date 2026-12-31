"""Application configuration and persistent settings management."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


def get_app_data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    data_dir = Path(base) / "TxtPress"
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


def get_models_dir() -> Path:
    d = get_app_data_dir() / "models"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_db_path() -> Path:
    return get_app_data_dir() / "transcripts.db"


def get_settings_path() -> Path:
    return get_app_data_dir() / "settings.json"


SUPPORTED_MODELS = [
    ("tiny", "Tiny (~75 MB) — Fastest, basic accuracy"),
    ("base", "Base (~145 MB) — Fast, light English/Thai"),
    ("small", "Small (~480 MB) — Recommended balance for Thai/English on CPU"),
    ("medium", "Medium (~1.5 GB) — High Thai/English accuracy, slower on CPU"),
    ("large-v3-turbo", "Large-v3 Turbo (~1.6 GB) — Best Thai/English & code-switching"),
]

SUPPORTED_LANGUAGES = [
    ("auto", "Auto-detect (Recommended · Mixed Thai / English / Any)"),
    ("bilingual", "Thai + English (Code-switching)"),
    ("th", "Thai (ภาษาไทย)"),
    ("en", "English"),
]

SUPPORTED_DEVICES = [
    ("auto", "Auto (GPU if available, else CPU)"),
    ("cpu", "CPU (INT8 quantized)"),
    ("cuda", "NVIDIA CUDA GPU"),
]

SUPPORTED_UI_LANGUAGES = [
    ("th", "ภาษาไทย (Thai)"),
    ("en", "English"),
]

UI_SCALE_MIN = 0.70
UI_SCALE_MAX = 1.60
UI_SCALE_STEP = 0.10
UI_SCALE_PRESETS = [0.75, 0.85, 1.0, 1.15, 1.25, 1.50]


@dataclass
class AppSettings:
    # Recognition model & compute
    model_name: str = "small"
    compute_device: str = "auto"  # "auto" | "cpu" | "cuda"
    compute_type: str = "auto"  # "auto" | "int8" | "float16" | "float32"
    cpu_threads: int = 0  # 0 = auto (physical cores)
    beam_size: int = 3

    # Language
    language_mode: str = "auto"  # "auto" | "bilingual" | "th" | "en"

    # Audio capture
    include_microphone: bool = False
    microphone_device: Optional[str] = None
    allow_system_fallback: bool = True

    # Live transcription behavior
    vad_threshold: float = 0.012  # RMS energy threshold for speech activity
    silence_commit_sec: float = 0.70  # Silence duration before finalizing utterance
    max_chunk_sec: float = 10.0  # Max utterance length before forced commit
    min_speech_sec: float = 0.35  # Ignore micro-blips shorter than this
    auto_scroll: bool = True
    unload_model_when_idle: bool = False

    # Appearance
    ui_language: str = "th"  # "th" | "en"
    ui_scale: float = 1.0

    # Storage
    custom_models_dir: str = ""
    custom_db_path: str = ""

    def resolved_models_dir(self) -> Path:
        if self.custom_models_dir.strip():
            p = Path(self.custom_models_dir.strip())
            p.mkdir(parents=True, exist_ok=True)
            return p
        return get_models_dir()

    def resolved_db_path(self) -> Path:
        if self.custom_db_path.strip():
            p = Path(self.custom_db_path.strip())
            p.parent.mkdir(parents=True, exist_ok=True)
            return p
        return get_db_path()


class SettingsManager:
    def __init__(self, path: Optional[Path] = None) -> None:
        self._path = path or get_settings_path()
        self.settings = self.load()

    def load(self) -> AppSettings:
        if not self._path.exists():
            return AppSettings()
        try:
            raw: dict[str, Any] = json.loads(self._path.read_text(encoding="utf-8"))
            valid_fields = {f for f in AppSettings.__dataclass_fields__}
            filtered = {k: v for k, v in raw.items() if k in valid_fields}
            return AppSettings(**filtered)
        except Exception:
            return AppSettings()

    def save(self, settings: Optional[AppSettings] = None) -> None:
        if settings is not None:
            self.settings = settings
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self.settings), indent=2), encoding="utf-8")
        tmp.replace(self._path)

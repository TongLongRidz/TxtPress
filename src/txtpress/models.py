"""Core domain data models."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class WindowInfo:
    hwnd: int
    pid: int
    title: str
    process_name: str
    is_meeting_app: bool = False

    @property
    def display_label(self) -> str:
        clean_title = self.title.strip()
        if len(clean_title) > 58:
            clean_title = clean_title[:55] + "..."
        return f"{clean_title}  [{self.process_name} · PID {self.pid}]"


@dataclass
class Segment:
    id: Optional[int] = None
    session_id: str = ""
    start: float = 0.0
    end: float = 0.0
    text: str = ""
    language: Optional[str] = None
    speaker: Optional[str] = None
    confidence: Optional[float] = None
    is_edited: bool = False
    created_at: str = field(default_factory=utc_now_iso)


@dataclass
class Session:
    id: str
    title: str
    source_type: str  # "live" | "file"
    source_name: str  # window title / system audio / filename
    source_path: Optional[str] = None  # local media path if file
    language_mode: str = "auto"  # "auto" | "bilingual" | "th" | "en"
    model_name: str = "small"
    status: str = "completed"  # "recording" | "paused" | "processing" | "completed" | "interrupted" | "error"
    duration_sec: float = 0.0
    segment_count: int = 0
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    notes: str = ""


@dataclass
class AudioStatus:
    active: bool = False
    mode: str = "idle"  # "process_loopback" | "system_loopback" | "microphone" | "dual" | "idle"
    source_label: str = ""
    rms_level: float = 0.0  # 0.0 .. 1.0
    sample_rate: int = 16000
    dropped_frames: int = 0
    reconnecting: bool = False
    error: Optional[str] = None

"""SQLite persistence layer with WAL mode for crash-safe transcript storage."""

from __future__ import annotations

import sqlite3
import threading
import uuid
from pathlib import Path
from typing import List, Optional

from txtpress.models import Segment, Session, utc_now_iso


SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    source_type TEXT NOT NULL,
    source_name TEXT NOT NULL,
    source_path TEXT,
    language_mode TEXT NOT NULL DEFAULT 'auto',
    model_name TEXT NOT NULL DEFAULT 'small',
    status TEXT NOT NULL DEFAULT 'completed',
    duration_sec REAL NOT NULL DEFAULT 0.0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS segments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    start_sec REAL NOT NULL,
    end_sec REAL NOT NULL,
    text TEXT NOT NULL,
    language TEXT,
    speaker TEXT,
    confidence REAL,
    is_edited INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_segments_session_start
    ON segments(session_id, start_sec);
"""


class TranscriptRepository:
    """Thread-safe SQLite repository for sessions and transcription segments."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(SCHEMA_SQL)
            self._conn.commit()
            # Mark any previously open recording/processing sessions as interrupted (crash recovery)
            self._conn.execute(
                "UPDATE sessions SET status = 'interrupted', updated_at = ? "
                "WHERE status IN ('recording', 'paused', 'processing')",
                (utc_now_iso(),),
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def create_session(
        self,
        title: str,
        source_type: str,
        source_name: str,
        source_path: Optional[str] = None,
        language_mode: str = "auto",
        model_name: str = "small",
        status: str = "recording",
    ) -> Session:
        now = utc_now_iso()
        session = Session(
            id=uuid.uuid4().hex[:12],
            title=title,
            source_type=source_type,
            source_name=source_name,
            source_path=source_path,
            language_mode=language_mode,
            model_name=model_name,
            status=status,
            duration_sec=0.0,
            segment_count=0,
            created_at=now,
            updated_at=now,
        )
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO sessions
                (id, title, source_type, source_name, source_path, language_mode, model_name,
                 status, duration_sec, created_at, updated_at, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session.id,
                    session.title,
                    session.source_type,
                    session.source_name,
                    session.source_path,
                    session.language_mode,
                    session.model_name,
                    session.status,
                    session.duration_sec,
                    session.created_at,
                    session.updated_at,
                    session.notes,
                ),
            )
            self._conn.commit()
        return session

    def update_session(
        self,
        session_id: str,
        *,
        title: Optional[str] = None,
        status: Optional[str] = None,
        duration_sec: Optional[float] = None,
        notes: Optional[str] = None,
    ) -> None:
        fields = ["updated_at = ?"]
        params: list = [utc_now_iso()]
        if title is not None:
            fields.append("title = ?")
            params.append(title)
        if status is not None:
            fields.append("status = ?")
            params.append(status)
        if duration_sec is not None:
            fields.append("duration_sec = ?")
            params.append(float(duration_sec))
        if notes is not None:
            fields.append("notes = ?")
            params.append(notes)
        params.append(session_id)
        with self._lock:
            self._conn.execute(
                f"UPDATE sessions SET {', '.join(fields)} WHERE id = ?",
                params,
            )
            self._conn.commit()

    def add_segment(self, segment: Segment) -> Segment:
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO segments
                (session_id, start_sec, end_sec, text, language, speaker, confidence, is_edited, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    segment.session_id,
                    float(segment.start),
                    float(segment.end),
                    segment.text,
                    segment.language,
                    segment.speaker,
                    segment.confidence,
                    1 if segment.is_edited else 0,
                    segment.created_at,
                ),
            )
            segment.id = cur.lastrowid
            self._conn.execute(
                "UPDATE sessions SET updated_at = ?, duration_sec = MAX(duration_sec, ?) WHERE id = ?",
                (utc_now_iso(), float(segment.end), segment.session_id),
            )
            self._conn.commit()
        return segment

    def update_segment(
        self,
        segment_id: int,
        text: Optional[str] = None,
        speaker: Optional[str] = None,
    ) -> None:
        fields = []
        params: list = []
        if text is not None:
            fields.append("text = ?")
            params.append(text)
            fields.append("is_edited = 1")
        if speaker is not None:
            fields.append("speaker = ?")
            params.append(speaker if speaker.strip() else None)
        if not fields:
            return
        params.append(segment_id)
        with self._lock:
            self._conn.execute(
                f"UPDATE segments SET {', '.join(fields)} WHERE id = ?",
                params,
            )
            self._conn.commit()

    def delete_segment(self, segment_id: int) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM segments WHERE id = ?", (segment_id,))
            self._conn.commit()

    def get_session(self, session_id: str) -> Optional[Session]:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT s.*, COUNT(seg.id) AS segment_count
                FROM sessions s
                LEFT JOIN segments seg ON seg.session_id = s.id
                WHERE s.id = ?
                GROUP BY s.id
                """,
                (session_id,),
            ).fetchone()
        return self._row_to_session(row) if row else None

    def list_sessions(self, query: str = "", limit: int = 200) -> List[Session]:
        with self._lock:
            if query.strip():
                like = f"%{query.strip()}%"
                rows = self._conn.execute(
                    """
                    SELECT s.*, COUNT(DISTINCT seg.id) AS segment_count
                    FROM sessions s
                    LEFT JOIN segments seg ON seg.session_id = s.id
                    WHERE s.title LIKE ? OR s.source_name LIKE ? OR EXISTS (
                        SELECT 1 FROM segments seg2 WHERE seg2.session_id = s.id AND seg2.text LIKE ?
                    )
                    GROUP BY s.id
                    ORDER BY s.created_at DESC
                    LIMIT ?
                    """,
                    (like, like, like, limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT s.*, COUNT(seg.id) AS segment_count
                    FROM sessions s
                    LEFT JOIN segments seg ON seg.session_id = s.id
                    GROUP BY s.id
                    ORDER BY s.created_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        return [self._row_to_session(r) for r in rows]

    def get_segments(self, session_id: str) -> List[Segment]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM segments WHERE session_id = ? ORDER BY start_sec ASC, id ASC",
                (session_id,),
            ).fetchall()
        return [self._row_to_segment(r) for r in rows]

    def delete_session(self, session_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            self._conn.commit()

    def delete_all_sessions(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM segments")
            self._conn.execute("DELETE FROM sessions")
            self._conn.commit()
            self._conn.execute("VACUUM")

    def get_stats(self) -> dict:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT
                    COUNT(*) AS total_sessions,
                    SUM(CASE WHEN source_type = 'live' THEN 1 ELSE 0 END) AS live_sessions,
                    SUM(CASE WHEN source_type = 'file' THEN 1 ELSE 0 END) AS file_sessions,
                    COALESCE(SUM(duration_sec), 0.0) AS total_duration_sec
                FROM sessions
                """
            ).fetchone()
            seg_row = self._conn.execute("SELECT COUNT(*) AS total_segments FROM segments").fetchone()
        db_size = self._db_path.stat().st_size if self._db_path.exists() else 0
        return {
            "total_sessions": int(row["total_sessions"] or 0),
            "live_sessions": int(row["live_sessions"] or 0),
            "file_sessions": int(row["file_sessions"] or 0),
            "total_duration_sec": float(row["total_duration_sec"] or 0.0),
            "total_segments": int(seg_row["total_segments"] or 0),
            "db_size_bytes": db_size,
        }

    @staticmethod
    def _row_to_session(row: sqlite3.Row) -> Session:
        return Session(
            id=row["id"],
            title=row["title"],
            source_type=row["source_type"],
            source_name=row["source_name"],
            source_path=row["source_path"],
            language_mode=row["language_mode"],
            model_name=row["model_name"],
            status=row["status"],
            duration_sec=float(row["duration_sec"] or 0.0),
            segment_count=int(row["segment_count"] or 0),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            notes=row["notes"] or "",
        )

    @staticmethod
    def _row_to_segment(row: sqlite3.Row) -> Segment:
        return Segment(
            id=row["id"],
            session_id=row["session_id"],
            start=float(row["start_sec"]),
            end=float(row["end_sec"]),
            text=row["text"],
            language=row["language"],
            speaker=row["speaker"],
            confidence=row["confidence"],
            is_edited=bool(row["is_edited"]),
            created_at=row["created_at"],
        )

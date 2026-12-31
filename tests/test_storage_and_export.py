"""Tests for SQLite persistence, crash recovery, editing, search, and TXT/SRT/VTT exports."""

from __future__ import annotations

from pathlib import Path

from txtpress.models import Segment, Session
from txtpress.storage.database import TranscriptRepository
from txtpress.storage.exporter import (
    export_fcpxml,
    export_nle_srt,
    export_srt,
    export_txt,
    export_vtt,
    format_timestamp_srt,
    format_timestamp_vtt,
    save_export,
)


def test_sqlite_crud_search_and_crash_recovery(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    repo = TranscriptRepository(db_path)

    sess = repo.create_session(
        title="Weekly Sync",
        source_type="live",
        source_name="Zoom Meeting",
        language_mode="bilingual",
        model_name="small",
        status="recording",
    )
    seg1 = repo.add_segment(
        Segment(session_id=sess.id, start=0.5, end=3.2, text="สวัสดีครับ team, let's review the API.", language="th", speaker="Remote")
    )
    seg2 = repo.add_segment(
        Segment(session_id=sess.id, start=3.5, end=6.0, text="Deploying backend service to production.", language="en", speaker="You (Mic)")
    )

    # Inline edit
    repo.update_segment(seg1.id, text="สวัสดีครับทีม, let's review the REST API.", speaker="Host")
    segs = repo.get_segments(sess.id)
    assert len(segs) == 2
    assert segs[0].text == "สวัสดีครับทีม, let's review the REST API."
    assert segs[0].speaker == "Host"
    assert segs[0].is_edited is True

    # Full-text search across Thai & English
    found_th = repo.list_sessions(query="สวัสดี")
    assert len(found_th) == 1 and found_th[0].id == sess.id
    found_en = repo.list_sessions(query="backend service")
    assert len(found_en) == 1 and found_en[0].id == sess.id
    assert repo.list_sessions(query="nonexistent_xyz") == []

    # Simulate abrupt app crash while session status is still 'recording'
    repo.close()
    repo2 = TranscriptRepository(db_path)
    recovered = repo2.get_session(sess.id)
    assert recovered is not None
    assert recovered.status == "interrupted"
    assert recovered.segment_count == 2

    stats = repo2.get_stats()
    assert stats["total_sessions"] == 1
    assert stats["total_segments"] == 2

    repo2.delete_session(sess.id)
    assert repo2.get_session(sess.id) is None
    assert repo2.get_segments(sess.id) == []
    repo2.close()


def test_exporters_txt_srt_vtt(tmp_path: Path) -> None:
    assert format_timestamp_srt(3661.25) == "01:01:01,250"
    assert format_timestamp_vtt(3661.25) == "01:01:01.250"

    segs = [
        Segment(start=0.0, end=2.5, text="สวัสดีครับ", speaker="Speaker A"),
        Segment(start=2.75, end=5.125, text="Hello world"),
    ]

    txt = export_txt(segs)
    assert "[00:00 - 00:02] Speaker A: สวัสดีครับ" in txt
    assert "[00:02 - 00:05] Hello world" in txt

    srt = export_srt(segs)
    assert "1\n00:00:00,000 --> 00:00:02,500\nSpeaker A: สวัสดีครับ" in srt
    assert "2\n00:00:02,750 --> 00:00:05,125\nHello world" in srt

    vtt = export_vtt(segs)
    assert vtt.startswith("WEBVTT\n\n")
    assert "00:00:00.000 --> 00:00:02.500\n<v Speaker A>สวัสดีครับ" in vtt

    out = save_export(tmp_path / "out.srt", "srt", segs)
    assert out.exists() and "00:00:02,750" in out.read_text(encoding="utf-8-sig")

    # Verify NLE SRT (UTF-8 BOM + CRLF + non-overlapping) and FCPXML + recording start time in TXT
    sess = Session(
        id="abc123",
        title="Demo Video",
        source_type="file",
        source_name="demo.mp4",
        created_at="2026-12-31T10:48:33+00:00",
    )
    txt_with_session = export_txt(segs, session=sess)
    assert "Started:" in txt_with_session
    assert "demo.mp4" in txt_with_session

    nle_out = save_export(tmp_path / "nle.srt", "nle_srt", segs, session=sess)
    raw_bytes = nle_out.read_bytes()
    assert raw_bytes.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM for Premiere/CapCut/DaVinci/Filmcraft
    assert b"\r\n" in raw_bytes

    fcpxml_out = save_export(tmp_path / "sub.fcpxml", "fcpxml", segs, session=sess)
    xml_text = fcpxml_out.read_text(encoding="utf-8")
    assert "<fcpxml version=\"1.9\">" in xml_text
    assert "สวัสดีครับ" in xml_text

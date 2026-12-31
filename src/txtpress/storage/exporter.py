"""Transcript export utilities for TXT, SRT, NLE-ready SRT (UTF-8 BOM), WebVTT, and FCPXML."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Iterable, List, Optional
from xml.sax.saxutils import escape as xml_escape

from txtpress.models import Segment, Session


def format_local_datetime(iso_str: str) -> str:
    """Convert an ISO-8601 UTC timestamp string to local YYYY-MM-DD HH:MM:SS."""
    if not iso_str:
        return ""
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone()
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return iso_str.replace("T", " ")[:19]


def default_export_stem(session: Optional[Session]) -> str:
    """Generate a clean default filename stem including the recording start time."""
    if session is None:
        return "transcript"
    # If file session with existing source path, prefer source filename stem for NLE convenience
    if session.source_type == "file" and session.source_path:
        stem = Path(session.source_path).stem
        if stem:
            return stem
    start_str = format_local_datetime(session.created_at)
    prefix = start_str.replace(":", "-").replace(" ", "_") if start_str else ""
    safe = "".join(c if c.isalnum() or c in " -_" else "_" for c in session.title).strip()
    safe = safe[:50].strip(" _-") or "transcript"
    if prefix and not safe.startswith(prefix[:10]):
        return f"{prefix}_{safe}"
    return safe


def format_timestamp_display(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    total_sec = int(seconds)
    hours = total_sec // 3600
    minutes = (total_sec % 3600) // 60
    secs = total_sec % 60
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_timestamp_srt(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    total_ms = int(round(seconds * 1000))
    hours = total_ms // 3_600_000
    rem = total_ms % 3_600_000
    minutes = rem // 60_000
    rem %= 60_000
    secs = rem // 1000
    ms = rem % 1000
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def format_timestamp_vtt(seconds: float) -> str:
    return format_timestamp_srt(seconds).replace(",", ".")


def _wrap_subtitle_lines(text: str, max_chars: int = 42, max_lines: int = 2) -> str:
    """Wrap subtitle text neatly for video editors (Premiere Pro, CapCut, DaVinci, Filmcraft)."""
    clean = " ".join(text.strip().split())
    if len(clean) <= max_chars:
        return clean

    # If text contains spaces (English or spaced Thai), wrap at word boundaries
    if " " in clean:
        words = clean.split(" ")
        lines: List[str] = []
        current = ""
        for w in words:
            candidate = f"{current} {w}".strip() if current else w
            if len(candidate) <= max_chars or not current:
                current = candidate
            else:
                lines.append(current)
                current = w
                if len(lines) == max_lines - 1:
                    break
        if len(lines) == max_lines - 1:
            # Append remaining words to last line
            consumed = sum(len(l.split(" ")) for l in lines)
            rest = " ".join(words[consumed:])
            lines.append(rest)
        elif current:
            lines.append(current)
        return "\n".join(lines[:max_lines])

    # Continuous Thai text without spaces: split cleanly into balanced lines
    if max_lines <= 1:
        return clean
    mid = min(max_chars, (len(clean) + 1) // 2)
    return f"{clean[:mid]}\n{clean[mid:]}"


def export_txt(
    segments: Iterable[Segment],
    session: Optional[Session] = None,
    include_timestamps: bool = True,
) -> str:
    lines: list[str] = []
    if session is not None:
        started_local = format_local_datetime(session.created_at)
        lines.append(session.title)
        lines.append(f"Started: {started_local} | Source: {session.source_name}")
        lines.append("")
    for seg in segments:
        prefix_parts: list[str] = []
        if include_timestamps:
            prefix_parts.append(f"[{format_timestamp_display(seg.start)} - {format_timestamp_display(seg.end)}]")
        if seg.speaker:
            prefix_parts.append(f"{seg.speaker}:")
        prefix = " ".join(prefix_parts)
        text = seg.text.strip()
        if prefix:
            lines.append(f"{prefix} {text}")
        else:
            lines.append(text)
    return "\n".join(lines).strip() + "\n"


def export_srt(segments: Iterable[Segment]) -> str:
    blocks: list[str] = []
    for idx, seg in enumerate(segments, start=1):
        start_s = format_timestamp_srt(seg.start)
        end_s = format_timestamp_srt(max(seg.end, seg.start + 0.05))
        text = seg.text.strip()
        if seg.speaker:
            text = f"{seg.speaker}: {text}"
        blocks.append(f"{idx}\n{start_s} --> {end_s}\n{text}")
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def export_nle_srt(
    segments: Iterable[Segment],
    max_chars_per_line: int = 42,
    max_lines: int = 2,
) -> str:
    """Export NLE-optimized SRT (non-overlapping cues, 2-line wrapped, CRLF) for
    Premiere Pro, CapCut, DaVinci Resolve, and Filmcraft."""
    seg_list = [s for s in segments if s.text and s.text.strip()]
    blocks: list[str] = []
    for idx, seg in enumerate(seg_list):
        start = max(0.0, float(seg.start))
        end = max(float(seg.end), start + 0.4)
        # Prevent overlap with the next cue
        if idx + 1 < len(seg_list):
            next_start = max(0.0, float(seg_list[idx + 1].start))
            if end > next_start and next_start > start + 0.05:
                end = next_start - 0.01

        raw_text = seg.text.strip()
        if seg.speaker:
            raw_text = f"{seg.speaker}: {raw_text}"
        wrapped = _wrap_subtitle_lines(raw_text, max_chars=max_chars_per_line, max_lines=max_lines)
        start_s = format_timestamp_srt(start)
        end_s = format_timestamp_srt(end)
        blocks.append(f"{idx + 1}\r\n{start_s} --> {end_s}\r\n{wrapped.replace(chr(10), chr(13) + chr(10))}")
    return "\r\n\r\n".join(blocks) + ("\r\n" if blocks else "")


def export_vtt(segments: Iterable[Segment]) -> str:
    blocks: list[str] = ["WEBVTT"]
    for seg in segments:
        start_s = format_timestamp_vtt(seg.start)
        end_s = format_timestamp_vtt(max(seg.end, seg.start + 0.05))
        text = seg.text.strip()
        if seg.speaker:
            text = f"<v {seg.speaker}>{text}"
        blocks.append(f"{start_s} --> {end_s}\n{text}")
    return "\n\n".join(blocks) + "\n"


def export_fcpxml(
    segments: Iterable[Segment],
    session: Optional[Session] = None,
    fps: int = 30,
) -> str:
    """Export Final Cut Pro XML (.fcpxml v1.9) titles/captions for iMovie, DaVinci Resolve,
    Final Cut Pro, and Premiere Pro."""
    seg_list = [s for s in segments if s.text and s.text.strip()]
    title = xml_escape(session.title if session else "TxtPress Subtitles")
    total_sec = max((float(s.end) for s in seg_list), default=1.0)
    total_frames = max(1, int(round(total_sec * fps)))

    def _f(sec: float) -> str:
        frames = max(0, int(round(max(0.0, sec) * fps)))
        return f"{frames}/{fps}s"

    title_nodes: list[str] = []
    for idx, seg in enumerate(seg_list, start=1):
        start = max(0.0, float(seg.start))
        dur = max(0.4, float(seg.end) - start)
        raw_text = seg.text.strip()
        if seg.speaker:
            raw_text = f"{seg.speaker}: {raw_text}"
        wrapped = xml_escape(_wrap_subtitle_lines(raw_text, max_chars=42, max_lines=2))
        title_nodes.append(
            f'                        <title ref="r2" lane="1" name="Caption {idx}" '
            f'offset="{_f(start)}" duration="{_f(dur)}" start="0s">\n'
            f'                            <text>\n'
            f'                                <text-style ref="ts{idx}">{wrapped}</text-style>\n'
            f'                            </text>\n'
            f'                            <text-style-def id="ts{idx}">\n'
            f'                                <text-style font="Helvetica" fontSize="48" '
            f'fontColor="1 1 1 1" alignment="center"/>\n'
            f'                            </text-style-def>\n'
            f'                        </title>'
        )

    titles_xml = "\n".join(title_nodes)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE fcpxml>\n'
        '<fcpxml version="1.9">\n'
        '    <resources>\n'
        f'        <format id="r1" name="FFVideoFormat1080p{fps}" frameDuration="1/{fps}s" '
        'width="1920" height="1080"/>\n'
        '        <effect id="r2" name="Basic Title" '
        'uid=".../Titles.localized/Bumper:Opener.localized/Basic Title.localized/Basic Title.moti"/>\n'
        '    </resources>\n'
        '    <library>\n'
        f'        <event name="{title}">\n'
        f'            <project name="{title}">\n'
        f'                <sequence format="r1" duration="{total_frames}/{fps}s" tcStart="0s" tcFormat="NDF">\n'
        '                    <spine>\n'
        f'                        <gap name="Subtitles" offset="0s" duration="{total_frames}/{fps}s" start="0s">\n'
        f'{titles_xml}\n'
        '                        </gap>\n'
        '                    </spine>\n'
        '                </sequence>\n'
        '            </project>\n'
        '        </event>\n'
        '    </library>\n'
        '</fcpxml>\n'
    )


def save_export(
    output_path: Path,
    fmt: str,
    segments: Iterable[Segment],
    session: Optional[Session] = None,
) -> Path:
    fmt_lower = fmt.lower().lstrip(".")
    encoding = "utf-8"
    if fmt_lower == "txt":
        content = export_txt(segments, session=session, include_timestamps=True)
    elif fmt_lower == "srt":
        content = export_srt(segments)
        encoding = "utf-8-sig"  # UTF-8 BOM prevents garbled Thai in Premiere Pro / CapCut / DaVinci / Filmcraft
    elif fmt_lower == "nle_srt":
        content = export_nle_srt(segments)
        encoding = "utf-8-sig"
    elif fmt_lower == "vtt":
        content = export_vtt(segments)
    elif fmt_lower == "fcpxml":
        content = export_fcpxml(segments, session=session)
    else:
        raise ValueError(f"Unsupported export format: {fmt}")
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(content, encoding=encoding)
    return output_path

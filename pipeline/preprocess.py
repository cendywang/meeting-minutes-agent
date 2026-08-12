from __future__ import annotations

import re
from pathlib import Path
from typing import Any


SPEAKER_RE = re.compile(r"^\[(?P<ts>\d{2}:\d{2}:\d{2})\]\s*(?P<speaker>[^:：]+)[:：]\s*(?P<text>.*)$")


def preprocess(path: str | Path) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """Keep the legacy file entry point while delegating parsing to text input support."""

    transcript_path = Path(path)
    return preprocess_text(
        transcript_path.read_text(encoding="utf-8"),
        source_name=transcript_path.name,
        strict_legacy_headers=True,
    )


def preprocess_text(
    text: str,
    *,
    source_name: str | None = None,
    strict_legacy_headers: bool = False,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """Parse legacy files and arbitrary pasted text into the existing utterance shape.

    Extra source spans are additive: existing pipeline callers continue to use line_no,
    speaker_label and text, while Agent M0 uses the canonical raw text coordinates.
    """

    raw_text = canonicalize_transcript_text(text)
    lines = raw_text.split("\n")
    title, meeting_date, body_start = _parse_headers(lines, source_name, strict_legacy_headers)
    line_records = _line_records(raw_text)
    raw_body = [
        (record, record["text"].strip())
        for record in line_records[body_start:]
        if record["text"].strip()
    ]

    probe = [line for _, line in raw_body[:5]]
    legacy_format = body_start == 3 and len(lines) >= 3 and lines[0].startswith("会议：") and lines[1].startswith("日期：")
    has_speaker_labels = (
        sum(1 for line in probe if SPEAKER_RE.match(line)) >= 3
        if legacy_format
        else any(SPEAKER_RE.match(line) for _, line in raw_body)
    )

    utterances: list[dict[str, Any]] = []
    for record, stripped in raw_body:
        match = SPEAKER_RE.match(stripped)
        stripped_offset = record["text"].find(stripped)
        if has_speaker_labels and match:
            content_raw = match.group("text")
            content = content_raw.strip()
            content_offset = match.start("text") + (len(content_raw) - len(content_raw.lstrip()))
            content_start = record["char_start"] + stripped_offset + content_offset
            speaker_raw = match.group("speaker")
            speaker_start = record["char_start"] + stripped_offset + match.start("speaker")
            utterances.append(
                {
                    "line_no": record["line_no"],
                    "timestamp": match.group("ts"),
                    "speaker_label": speaker_raw.strip(),
                    "text": content,
                    "char_start": content_start,
                    "char_end": content_start + len(content),
                    "line_char_start": record["char_start"],
                    "line_char_end": record["char_end"],
                    "speaker_char_start": speaker_start,
                    "speaker_char_end": speaker_start + len(speaker_raw.strip()),
                }
            )
        else:
            content_start = record["char_start"] + stripped_offset
            utterances.append(
                {
                    "line_no": record["line_no"],
                    "timestamp": None,
                    "speaker_label": None,
                    "text": stripped,
                    "char_start": content_start,
                    "char_end": content_start + len(stripped),
                    "line_char_start": record["char_start"],
                    "line_char_end": record["char_end"],
                    "speaker_char_start": None,
                    "speaker_char_end": None,
                }
            )

    meta = {
        "meeting_id": _meeting_id(source_name),
        "title": title,
        "date": meeting_date,
        "date_status": _date_status(lines, meeting_date),
        "has_speaker_labels": has_speaker_labels,
        "source_name": source_name,
        "raw_text": raw_text,
    }
    segments = build_segments(utterances)
    return meta, segments, utterances


def build_segments(
    utterances: list[dict[str, Any]],
    *,
    target_chars: int = 1200,
    overlap_utterances: int = 2,
    single_segment_char_limit: int = 1500,
) -> list[dict[str, Any]]:
    """Build the legacy Map segments with configurable size and overlap."""

    if not utterances:
        return []
    total_chars = sum(len(u["text"]) for u in utterances)
    if total_chars <= single_segment_char_limit:
        return [{"segment_id": "S1", "utterances": utterances, "char_count": total_chars}]

    target_chars = max(1, target_chars)
    overlap_utterances = max(0, overlap_utterances)
    segments: list[dict[str, Any]] = []
    current: list[dict[str, Any]] = []
    current_chars = 0
    for utterance in utterances:
        current.append(utterance)
        current_chars += len(utterance["text"])
        if current_chars >= target_chars:
            segments.append(
                {
                    "segment_id": f"S{len(segments) + 1}",
                    "utterances": current,
                    "char_count": current_chars,
                }
            )
            current = current[-overlap_utterances:] if overlap_utterances else []
            current_chars = sum(len(u["text"]) for u in current)

    if current:
        if segments and [u["line_no"] for u in current] == [u["line_no"] for u in segments[-1]["utterances"][-len(current) :]]:
            return segments
        segments.append(
            {
                "segment_id": f"S{len(segments) + 1}",
                "utterances": current,
                "char_count": current_chars,
            }
        )
    return segments


def render_segment(segment: dict[str, Any]) -> str:
    lines: list[str] = []
    for utterance in segment["utterances"]:
        speaker = utterance.get("speaker_label")
        prefix = f"{speaker}: " if speaker else ""
        lines.append(f"L{utterance['line_no']} {prefix}{utterance['text']}")
    return "\n".join(lines)


def _parse_headers(
    lines: list[str],
    source_name: str | None,
    strict_legacy_headers: bool,
) -> tuple[str, str | None, int]:
    looks_like_legacy = len(lines) >= 3 and lines[0].startswith("会议：") and lines[1].startswith("日期：")
    if looks_like_legacy:
        title = _parse_header_value(lines[0], "会议")
        meeting_date = _parse_header_value(lines[1], "日期")
        date_match = re.search(r"\d{4}-\d{2}-\d{2}", meeting_date)
        if lines[2].strip() != "---":
            if strict_legacy_headers:
                raise ValueError(f"第三行必须是 ---：{source_name or 'text'}")
            return title, date_match.group(0) if date_match else None, 0
        if not date_match and strict_legacy_headers:
            raise ValueError(f"日期行未包含 ISO 日期：{lines[1]}")
        return title, date_match.group(0) if date_match else None, 3

    if strict_legacy_headers:
        raise ValueError(f"转写文件格式错误，至少需要三行头信息：{source_name or 'text'}")
    stem = Path(source_name).stem if source_name else ""
    return (stem.replace("_", " ") or "未命名会议"), None, 0


def _line_records(raw_text: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    offset = 0
    for line_no, line in enumerate(raw_text.split("\n"), start=1):
        records.append({"line_no": line_no, "text": line, "char_start": offset, "char_end": offset + len(line)})
        offset += len(line) + 1
    return records


def canonicalize_transcript_text(text: str) -> str:
    """Return the sole transcript representation used for source coordinates.

    This stays deliberately narrow: it removes UTF-8 BOM markers and normalizes
    line endings, but never trims or folds user-provided whitespace.
    """

    return text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")


def _meeting_id(source_name: str | None) -> str:
    return Path(source_name).stem if source_name else "pasted_transcript"


def _date_status(lines: list[str], meeting_date: str | None) -> str:
    if meeting_date:
        return "explicit"
    if len(lines) >= 2 and lines[0].startswith("会议：") and lines[1].startswith("日期："):
        raw = lines[1][len("日期：") :].strip()
        # NORMALIZE may inject a placeholder when ASR exports omit the meeting date.
        if not raw or raw in {"未提供", "未知", "N/A", "n/a"}:
            return "missing"
        return "invalid"
    return "missing"


def _parse_header_value(line: str, label: str) -> str:
    prefix = f"{label}："
    if not line.startswith(prefix):
        raise ValueError(f"头信息格式错误，期望 {prefix}：{line}")
    return line[len(prefix) :].strip()

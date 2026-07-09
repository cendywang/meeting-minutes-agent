from __future__ import annotations

import re
from pathlib import Path
from typing import Any


SPEAKER_RE = re.compile(r"^\[(?P<ts>\d{2}:\d{2}:\d{2})\]\s*(?P<speaker>[^:：]+)[:：]\s*(?P<text>.*)$")


def preprocess(path: str | Path) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    transcript_path = Path(path)
    lines = transcript_path.read_text(encoding="utf-8").splitlines()
    if len(lines) < 3:
        raise ValueError(f"转写文件格式错误，至少需要三行头信息：{transcript_path}")

    title = _parse_header_value(lines[0], "会议")
    meeting_date = _parse_header_value(lines[1], "日期")
    date_match = re.search(r"\d{4}-\d{2}-\d{2}", meeting_date)
    if not date_match:
        raise ValueError(f"日期行未包含 ISO 日期：{lines[1]}")
    if lines[2].strip() != "---":
        raise ValueError(f"第三行必须是 ---：{transcript_path}")

    raw_body = [(idx + 1, line.strip()) for idx, line in enumerate(lines[3:], start=3) if line.strip()]
    probe = [line for _, line in raw_body[:5]]
    has_speaker_labels = sum(1 for line in probe if SPEAKER_RE.match(line)) >= 3

    utterances: list[dict[str, Any]] = []
    for line_no, raw in raw_body:
        match = SPEAKER_RE.match(raw)
        if has_speaker_labels and match:
            utterances.append(
                {
                    "line_no": line_no,
                    "timestamp": match.group("ts"),
                    "speaker_label": match.group("speaker").strip(),
                    "text": match.group("text").strip(),
                }
            )
        else:
            utterances.append(
                {
                    "line_no": line_no,
                    "timestamp": None,
                    "speaker_label": None,
                    "text": raw,
                }
            )

    meta = {
        "meeting_id": transcript_path.stem,
        "title": title,
        "date": date_match.group(0),
        "has_speaker_labels": has_speaker_labels,
    }
    segments = build_segments(utterances)
    return meta, segments, utterances


def build_segments(utterances: list[dict[str, Any]]) -> list[dict[str, Any]]:
    total_chars = sum(len(u["text"]) for u in utterances)
    if total_chars <= 1500:
        return [{"segment_id": "S1", "utterances": utterances, "char_count": total_chars}]

    segments: list[dict[str, Any]] = []
    current: list[dict[str, Any]] = []
    current_chars = 0
    for utterance in utterances:
        current.append(utterance)
        current_chars += len(utterance["text"])
        if current_chars >= 1200:
            segments.append(
                {
                    "segment_id": f"S{len(segments) + 1}",
                    "utterances": current,
                    "char_count": current_chars,
                }
            )
            current = current[-2:]
            current_chars = sum(len(u["text"]) for u in current)

    if current:
        if segments and [u["line_no"] for u in current] == [u["line_no"] for u in segments[-1]["utterances"][-2:]]:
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


def _parse_header_value(line: str, label: str) -> str:
    prefix = f"{label}："
    if not line.startswith(prefix):
        raise ValueError(f"头信息格式错误，期望 {prefix}：{line}")
    return line[len(prefix) :].strip()

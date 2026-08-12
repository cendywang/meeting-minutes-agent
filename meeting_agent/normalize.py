from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pipeline.preprocess import SPEAKER_RE, canonicalize_transcript_text


TranscriptFormat = Literal["canonical", "asr_diarization_lines", "plain_unlabeled"]

# Speaker-only line used by common meeting ASR / diarization exports:
#   说话人 1 00:52
#   测试员甲 00:59
#   发言人 1  00:00:00
ASR_SPEAKER_LINE_RE = re.compile(
    r"^(?P<speaker>(?:说话人|发言人)\s*\d+|[^\d\[\]\n:：]{1,40}?)\s+"
    r"(?P<ts>\d{1,2}:\d{2}(?::\d{2})?)\s*$"
)

_MIN_ASR_BLOCKS = 3
_ASR_HEADER_RATIO = 0.15


@dataclass(frozen=True)
class NormalizeResult:
    format: TranscriptFormat
    text: str
    converted: bool
    warnings: tuple[str, ...] = ()
    title: str | None = None
    utterance_count: int = 0
    extras: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "format": self.format,
            "converted": self.converted,
            "warnings": list(self.warnings),
            "utterance_count": self.utterance_count,
        }
        if self.title is not None:
            payload["title"] = self.title
        if self.extras:
            payload.update(self.extras)
        return payload


def detect_format(text: str) -> TranscriptFormat:
    """Classify transcript layout without mutating content."""

    raw = canonicalize_transcript_text(text)
    lines = raw.split("\n")
    if _has_legacy_headers(lines):
        return "canonical"

    body = _body_lines(lines)
    nonempty = [line for line in body if line.strip()]
    if not nonempty:
        return "plain_unlabeled"

    canonical_hits = sum(1 for line in nonempty if SPEAKER_RE.match(line.strip()))
    if canonical_hits >= 1 and canonical_hits / len(nonempty) >= 0.5:
        return "canonical"
    if canonical_hits >= 3:
        return "canonical"

    asr_blocks = _count_asr_blocks(nonempty)
    asr_headers = sum(1 for line in nonempty if _is_asr_speaker_line(line))
    if asr_blocks >= _MIN_ASR_BLOCKS and asr_headers / len(nonempty) >= _ASR_HEADER_RATIO:
        return "asr_diarization_lines"
    return "plain_unlabeled"


def to_canonical(
    text: str,
    *,
    source_name: str | None = None,
    detected: TranscriptFormat | None = None,
) -> NormalizeResult:
    """Convert known ASR diarization exports to canonical speaker lines.

    Body text is copied verbatim into `[HH:MM:SS] speaker: body` lines. No polishing.
    """

    raw = canonicalize_transcript_text(text)
    fmt = detected or detect_format(raw)
    if fmt != "asr_diarization_lines":
        warnings: tuple[str, ...] = ()
        if fmt == "plain_unlabeled":
            warnings = ("未识别为 Canonical 或已知 ASR 分行格式；按无标签文本继续",)
        return NormalizeResult(
            format=fmt,
            text=raw,
            converted=False,
            warnings=warnings,
            title=_default_title(source_name),
            utterance_count=_estimate_utterances(raw, fmt),
        )

    lines = raw.split("\n")
    title, body_start = _peel_title(lines, source_name)
    body_lines = lines[body_start:]
    converted_rows, utterance_count = _convert_asr_body(body_lines)
    if utterance_count < _MIN_ASR_BLOCKS:
        return NormalizeResult(
            format="plain_unlabeled",
            text=raw,
            converted=False,
            warnings=("ASR 分行特征不足，未转换；按无标签文本继续",),
            title=title,
            utterance_count=utterance_count,
        )

    header = [f"会议：{title}", "日期：未提供", "---"]
    converted_lines = [*header, *[row["text"] for row in converted_rows]]
    converted_text = "\n".join(converted_lines)
    if raw.endswith("\n"):
        converted_text += "\n"
    source_map = _build_source_map(
        original_lines=lines,
        body_start=body_start,
        header_line_count=len(header),
        converted_rows=converted_rows,
    )
    return NormalizeResult(
        format="asr_diarization_lines",
        text=converted_text,
        converted=True,
        warnings=("已将 ASR 分行说话人格式规则转换为 Canonical",),
        title=title,
        utterance_count=utterance_count,
        extras={"header_date": "未提供", "source_map": source_map},
    )


def normalize_transcript(text: str, *, source_name: str | None = None) -> NormalizeResult:
    """Detect format and convert when needed. Deterministic; never calls an LLM."""

    return to_canonical(text, source_name=source_name)


def _has_legacy_headers(lines: list[str]) -> bool:
    return len(lines) >= 3 and lines[0].startswith("会议：") and lines[1].startswith("日期：") and lines[2].strip() == "---"


def _body_lines(lines: list[str]) -> list[str]:
    if _has_legacy_headers(lines):
        return lines[3:]
    return lines


def _is_asr_speaker_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped or SPEAKER_RE.match(stripped):
        return False
    return ASR_SPEAKER_LINE_RE.match(stripped) is not None


def _count_asr_blocks(nonempty_lines: list[str]) -> int:
    blocks = 0
    index = 0
    while index < len(nonempty_lines) - 1:
        if _is_asr_speaker_line(nonempty_lines[index]) and not _is_asr_speaker_line(nonempty_lines[index + 1]):
            blocks += 1
            index += 2
            continue
        index += 1
    return blocks


def _peel_title(lines: list[str], source_name: str | None) -> tuple[str, int]:
    default = _default_title(source_name)
    index = 0
    while index < len(lines) and not lines[index].strip():
        index += 1
    if index >= len(lines):
        return default, index

    first = lines[index]
    if _is_asr_speaker_line(first):
        return default, index

    # Leading non-speaker line (e.g. "00-04 产品同步样例会") becomes the meeting title.
    look_ahead = index + 1
    while look_ahead < len(lines) and not lines[look_ahead].strip():
        look_ahead += 1
    if look_ahead < len(lines) and _is_asr_speaker_line(lines[look_ahead]):
        title = first.strip() or default
        return title, index + 1
    return default, index


def _convert_asr_body(lines: list[str]) -> tuple[list[dict[str, Any]], int]:
    """Convert ASR body lines; each row keeps original 0-based line indexes for source_map."""

    rows: list[dict[str, Any]] = []
    utterance_count = 0
    index = 0
    while index < len(lines):
        raw_line = lines[index]
        stripped = raw_line.strip()
        if not stripped:
            index += 1
            continue
        match = ASR_SPEAKER_LINE_RE.match(stripped)
        if not match or SPEAKER_RE.match(stripped):
            # Preserve leftover prose verbatim as unlabeled lines (still exact substrings).
            rows.append(
                {
                    "text": stripped,
                    "original_line_indexes": [index],
                    "speaker_line_index": None,
                }
            )
            index += 1
            continue

        speaker = match.group("speaker").strip()
        timestamp = _normalize_timestamp(match.group("ts"))
        speaker_line_index = index
        index += 1
        content_parts: list[tuple[int, str]] = []
        while index < len(lines):
            candidate = lines[index]
            candidate_stripped = candidate.strip()
            if not candidate_stripped:
                if content_parts:
                    break
                index += 1
                continue
            if _is_asr_speaker_line(candidate):
                break
            content_parts.append((index, candidate_stripped))
            index += 1

        if not content_parts:
            continue
        for original_index, part in content_parts:
            rows.append(
                {
                    "text": f"[{timestamp}] {speaker}: {part}",
                    "original_line_indexes": [speaker_line_index, original_index],
                    "speaker_line_index": speaker_line_index,
                }
            )
            utterance_count += 1
    return rows, utterance_count


def _build_source_map(
    *,
    original_lines: list[str],
    body_start: int,
    header_line_count: int,
    converted_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Bidirectional original ↔ canonical line map (1-based line numbers)."""

    canonical_to_original: list[dict[str, Any]] = []
    original_to_canonical: dict[str, list[int]] = {}

    for offset, row in enumerate(converted_rows):
        canonical_line_no = header_line_count + offset + 1
        original_line_nos = [body_start + idx + 1 for idx in row["original_line_indexes"]]
        canonical_to_original.append(
            {
                "canonical_line_no": canonical_line_no,
                "original_line_nos": original_line_nos,
                "quote": row["text"][:80],
            }
        )
        for original_line_no in original_line_nos:
            key = str(original_line_no)
            original_to_canonical.setdefault(key, []).append(canonical_line_no)

    return {
        "version": 1,
        "original_line_count": len(original_lines),
        "canonical_body_start_line_no": header_line_count + 1,
        "canonical_to_original": canonical_to_original,
        "original_to_canonical": original_to_canonical,
    }


def _normalize_timestamp(raw: str) -> str:
    parts = [int(piece) for piece in raw.split(":")]
    if len(parts) == 2:
        minutes, seconds = parts
        hours = 0
    else:
        hours, minutes, seconds = parts
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def _default_title(source_name: str | None) -> str:
    if not source_name:
        return "未命名会议"
    stem = Path(source_name).stem.strip()
    return stem.replace("_", " ") or "未命名会议"


def _estimate_utterances(text: str, fmt: TranscriptFormat) -> int:
    lines = [line for line in canonicalize_transcript_text(text).split("\n") if line.strip()]
    if fmt == "canonical":
        return sum(1 for line in lines if SPEAKER_RE.match(line.strip())) or len(lines)
    if fmt == "asr_diarization_lines":
        return _count_asr_blocks(lines)
    return len(lines)

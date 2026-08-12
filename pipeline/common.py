from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Iterable


WEEKDAY_MAP = {
    "一": 0,
    "二": 1,
    "三": 2,
    "四": 3,
    "五": 4,
    "六": 5,
    "日": 6,
    "天": 6,
}


NOISE_WORDS = ("川菜", "外卖", "奶茶", "午饭", "哈哈", "散会再说", "接龙")


def read_json(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path: str | Path, data: Any) -> None:
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def compact_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def similarity(left: str | None, right: str | None) -> float:
    if not left or not right:
        return 0.0
    return SequenceMatcher(None, left, right).ratio()


def unique_by(items: Iterable[Any], key_func) -> list[Any]:
    seen: set[Any] = set()
    out: list[Any] = []
    for item in items:
        key = key_func(item)
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def clip_quote(text: str, start: int = 0, max_len: int = 60) -> str:
    text = text.strip()
    start = max(0, min(start, len(text)))
    quote = text[start : start + max_len].strip(" ，。；;：:")
    if not quote and text:
        quote = text[:max_len].strip(" ，。；;：:")
    return quote


def quote_around(text: str, keyword: str, max_len: int = 60) -> str:
    idx = text.find(keyword)
    if idx < 0:
        return clip_quote(text, 0, max_len)
    return clip_quote(text, idx, max_len)


def first_match(patterns: Iterable[str], text: str) -> re.Match[str] | None:
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return match
    return None


def parse_iso_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None


def last_day_of_month(anchor: date) -> date:
    if anchor.month == 12:
        return date(anchor.year, 12, 31)
    first_next = date(anchor.year, anchor.month + 1, 1)
    return first_next - timedelta(days=1)


def parse_due_date(due_raw: str | None, meeting_date: str | None) -> str | None:
    if not due_raw:
        return None

    raw = due_raw.strip()
    anchor = parse_iso_date(meeting_date)
    if anchor is None:
        return None

    if "今天" in raw or "今晚" in raw:
        return anchor.isoformat()
    if "明天" in raw:
        return (anchor + timedelta(days=1)).isoformat()
    if "后天" in raw:
        return (anchor + timedelta(days=2)).isoformat()
    if "两周内" in raw:
        return (anchor + timedelta(days=14)).isoformat()
    if "本月底" in raw or raw.startswith("月底"):
        return last_day_of_month(anchor).isoformat()

    md = re.search(r"(?P<month>\d{1,2})月(?P<day>\d{1,2})日", raw)
    if md:
        try:
            return date(anchor.year, int(md.group("month")), int(md.group("day"))).isoformat()
        except ValueError:
            return None

    week = re.search(r"(?P<prefix>本周|这周|周|下周)(?P<weekday>[一二三四五六日天])", raw)
    if week:
        target = WEEKDAY_MAP[week.group("weekday")]
        if week.group("prefix") == "下周":
            start_next_week = anchor + timedelta(days=(7 - anchor.weekday()))
            return (start_next_week + timedelta(days=target)).isoformat()
        delta = target - anchor.weekday()
        if delta <= 0:
            delta += 7
        return (anchor + timedelta(days=delta)).isoformat()

    return None


def detect_due_raw(text: str) -> str | None:
    patterns = [
        r"明天(?:之内|之前)?",
        r"后天(?:之内|之前)?",
        r"今天(?:之内|之前)?",
        r"今晚",
        r"下周[一二三四五六日天](?:之内|之前)?",
        r"(?:本周|这周|周)[一二三四五六日天](?:之内|之前)?",
        r"(?:本月底|月底)(?:之内|之前)?",
        r"两周内",
        r"\d{1,2}月\d{1,2}日(?:之内|之前)?",
        r"这周之内",
        r"本周之内",
        r"下周",
        r"会后",
        r"回头",
        r"尽快",
    ]
    matches: list[re.Match[str]] = []
    for pattern in patterns:
        matches.extend(re.finditer(pattern, text))
    if not matches:
        return None
    matches.sort(key=lambda item: (item.start(), -(item.end() - item.start())))
    return matches[0].group(0)


def is_noise(text: str) -> bool:
    return any(word in text for word in NOISE_WORDS)


def safe_evidence(quote: str, line_no: int | None = None) -> dict[str, Any]:
    return {"quote": quote[:60], "line_no": line_no}


def evidence_key(evidence: dict[str, Any]) -> tuple[str, int | None]:
    return (evidence.get("quote") or "", evidence.get("line_no"))


def merge_evidence(items: Iterable[dict[str, Any] | list[dict[str, Any]]]) -> list[dict[str, Any]]:
    flat: list[dict[str, Any]] = []
    for item in items:
        if isinstance(item, list):
            flat.extend(item)
        elif item:
            flat.append(item)
    merged: list[dict[str, Any]] = []
    by_key: dict[tuple[str, int | None], dict[str, Any]] = {}
    for raw in flat:
        if not isinstance(raw, dict):
            continue
        key = evidence_key(raw)
        existing = by_key.get(key)
        if existing is None:
            copied = dict(raw)
            if isinstance(copied.get("segment_ids"), list):
                copied["segment_ids"] = sorted(dict.fromkeys(copied["segment_ids"]))
            by_key[key] = copied
            merged.append(copied)
            continue
        segment_ids = [*existing.get("segment_ids", []), *raw.get("segment_ids", [])]
        if segment_ids:
            existing["segment_ids"] = sorted(dict.fromkeys(segment_ids))
        for field in ("char_start", "char_end"):
            if existing.get(field) is None and raw.get(field) is not None:
                existing[field] = raw[field]
    return merged


def body_text_from_utterances(utterances: list[dict[str, Any]]) -> str:
    return "\n".join(u["text"] for u in utterances)


def line_map_from_utterances(utterances: list[dict[str, Any]]) -> dict[int, str]:
    return {int(u["line_no"]): u["text"] for u in utterances}


def extract_json_loose(text: str) -> Any:
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)\s*```", cleaned, flags=re.S)
    if fence:
        cleaned = fence.group(1).strip()
    cleaned = re.sub(r"<think>.*?</think>", "", cleaned, flags=re.S).strip()
    if cleaned and cleaned[0] not in "[{":
        starts = [idx for idx in (cleaned.find("{"), cleaned.find("[")) if idx >= 0]
        if starts:
            start = min(starts)
            end = max(cleaned.rfind("}"), cleaned.rfind("]"))
            if end > start:
                cleaned = cleaned[start : end + 1]
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        repaired = _repair_unescaped_inner_quotes(cleaned)
        if repaired != cleaned:
            return json.loads(repaired)
        raise


def _repair_unescaped_inner_quotes(text: str) -> str:
    """Replace bare ASCII quotes inside JSON string values with 「」.

    LLMs (especially Chinese models) often emit:
      "point": "计划先针对"场景美术师"单一岗位……"
    which is invalid JSON. Structural closing quotes (followed by , } ] :) are kept.
    """

    out: list[str] = []
    index = 0
    in_string = False
    inner_open = False
    length = len(text)
    while index < length:
        char = text[index]
        if char == "\\" and in_string and index + 1 < length:
            out.append(char)
            out.append(text[index + 1])
            index += 2
            continue
        if char == '"':
            if not in_string:
                in_string = True
                inner_open = False
                out.append(char)
                index += 1
                continue
            look = index + 1
            while look < length and text[look] in " \t\r\n":
                look += 1
            if look >= length or text[look] in ",}]:":
                in_string = False
                inner_open = False
                out.append(char)
            else:
                out.append("「" if not inner_open else "」")
                inner_open = not inner_open
            index += 1
            continue
        out.append(char)
        index += 1
    return "".join(out)


def token_estimate(value: Any) -> int:
    if not isinstance(value, str):
        value = compact_json(value)
    return max(1, len(value) // 4)

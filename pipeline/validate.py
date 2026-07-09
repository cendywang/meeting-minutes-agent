from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from .common import line_map_from_utterances


def validate_minutes(minutes: dict[str, Any], utterances: list[dict[str, Any]], *, fake: bool = True) -> dict[str, Any]:
    """按 R1-R4 校验并执行有界修复；fake 修复策略为降级。"""

    warnings = minutes.setdefault("quality", {}).setdefault("warnings", [])
    unresolved = minutes.setdefault("quality", {}).setdefault("unresolved", [])
    names = {item["name"] for item in minutes.get("participants", [])}
    line_map = line_map_from_utterances(utterances)
    full_text = "\n".join(line_map.values())

    for idx, todo in enumerate(list(minutes.get("todos", [])), start=1):
        if todo.get("assignee") not in names and todo.get("assignee") is not None:
            warnings.append(f"待办#{idx} 负责人不在参会人列表，已置空：{todo.get('assignee')}")
            todo["assignee"] = None
        if not _valid_iso_or_none(todo.get("due_date")):
            unresolved.append({"section": "todos", "item": todo, "reason": "R2 due_date 不是合法 ISO 日期"})
            minutes["todos"].remove(todo)
            continue
        reason = _evidence_error(todo.get("evidence", []), full_text, line_map)
        if reason:
            unresolved.append({"section": "todos", "item": todo, "reason": f"R3 {reason}"})
            minutes["todos"].remove(todo)

    for section in ("key_points", "decisions"):
        for item in list(minutes.get(section, [])):
            reason = _evidence_error(item.get("evidence", []), full_text, line_map)
            if reason:
                unresolved.append({"section": section, "item": item, "reason": f"R3 {reason}"})
                minutes[section].remove(item)

    for participant in minutes.get("participants", []):
        reason = _evidence_error(participant.get("evidence", []), full_text, line_map)
        if reason:
            warnings.append(f"参会人 {participant.get('name')} 的 evidence 无法定位，已清空")
            participant["evidence"] = []

    decision_conclusions = {item.get("conclusion") for item in minutes.get("decisions", [])}
    for decision in list(minutes.get("decisions", [])):
        for superseded in decision.get("superseded", []):
            if superseded in decision_conclusions:
                unresolved.append({"section": "decisions", "item": decision, "reason": "R4 superseded 仍作为终态存在"})
                minutes["decisions"].remove(decision)
                break

    _ensure_schema(minutes)
    return minutes


def r3_ok(minutes: dict[str, Any], utterances: list[dict[str, Any]]) -> bool:
    line_map = line_map_from_utterances(utterances)
    full_text = "\n".join(line_map.values())
    for section in ("key_points", "todos", "decisions"):
        for item in minutes.get(section, []):
            if _evidence_error(item.get("evidence", []), full_text, line_map):
                return False
    return True


def _valid_iso_or_none(value: str | None) -> bool:
    if value is None:
        return True
    try:
        datetime.strptime(value, "%Y-%m-%d")
        return True
    except ValueError:
        return False


def _evidence_error(
    evidence_list: list[dict[str, Any]],
    full_text: str,
    line_map: dict[int, str],
) -> str | None:
    for evidence in evidence_list:
        quote = evidence.get("quote")
        line_no = evidence.get("line_no")
        if not quote:
            return "evidence.quote 为空"
        if line_no is not None:
            line_no_int = _parse_line_no(line_no)
            if line_no_int is None:
                return f"line_no 非整数：{line_no}"
            evidence["line_no"] = line_no_int
            if quote not in line_map.get(line_no_int, ""):
                return f"quote 不在指定行：{quote}"
        elif quote not in full_text:
            return f"quote 不在正文：{quote}"
    return None


def _ensure_schema(minutes: dict[str, Any]) -> None:
    minutes.setdefault("meta", {})
    minutes.setdefault("participants", [])
    minutes.setdefault("key_points", [])
    minutes.setdefault("todos", [])
    minutes.setdefault("decisions", [])
    quality = minutes.setdefault("quality", {})
    quality.setdefault("warnings", [])
    quality.setdefault("unresolved", [])


def _parse_line_no(value: Any) -> int | None:
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        match = re.fullmatch(r"L?(\d+)", value.strip(), flags=re.I)
        if match:
            return int(match.group(1))
    return None

from __future__ import annotations

import copy
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any


SECTIONS = ("participants", "key_points", "todos", "decisions")


@dataclass(frozen=True)
class ValidationIssue:
    item_id: str | None
    section: str | None
    field: str | None
    code: str
    severity: str
    repairable: bool
    reason: str


@dataclass(frozen=True)
class ValidationReport:
    issues: tuple[ValidationIssue, ...]

    @property
    def hard_item_ids(self) -> set[str]:
        return {issue.item_id for issue in self.issues if issue.severity == "hard" and issue.item_id is not None}

    @property
    def has_repairable_hard_issues(self) -> bool:
        return any(issue.severity == "hard" and issue.repairable for issue in self.issues)

    def for_item(self, item_id: str) -> list[ValidationIssue]:
        return [issue for issue in self.issues if issue.item_id == item_id]


def normalize_and_validate_minutes(
    minutes: dict[str, Any],
    *,
    raw_text: str,
    utterances: list[dict[str, Any]],
    meeting_date: str | None,
) -> tuple[dict[str, Any], ValidationReport]:
    """Run deterministic normalization and all M0 validation gates without deleting items."""

    normalized = copy.deepcopy(minutes)
    quality = normalized.setdefault("quality", {})
    quality.setdefault("warnings", [])
    quality.setdefault("unresolved", [])
    issues: list[ValidationIssue] = []
    _normalize_sections(normalized, issues)
    _tag_items(normalized)

    for section in SECTIONS:
        for item in normalized[section]:
            if not isinstance(item, dict):
                continue
            _validate_schema(item, section, issues)
            _normalize_evidence(item, section, raw_text, utterances, issues)

    invalid_participant_names = {
        item.get("name")
        for item in normalized["participants"]
        if isinstance(item, dict)
        and item.get("item_id") in {issue.item_id for issue in issues if issue.severity == "hard"}
        and isinstance(item.get("name"), str)
    }
    roster_names, alias_map = _roster_names(normalized["participants"], invalid_participant_names)
    for todo in normalized["todos"]:
        if isinstance(todo, dict):
            _normalize_owner(todo, roster_names, alias_map, utterances, issues)
            _normalize_due_date(todo, meeting_date, issues)

    _validate_duplicates_and_conflicts(normalized, issues)
    return normalized, ValidationReport(tuple(issues))


def partition_confirmed_and_unresolved(
    normalized: dict[str, Any],
    report: ValidationReport,
    *,
    repair_attempted: bool,
) -> dict[str, Any]:
    """Quarantine hard-invalid items and retain soft unknowns as explicit unresolved records."""

    result = copy.deepcopy(normalized)
    quality = result.setdefault("quality", {})
    quality.setdefault("warnings", [])
    unresolved: list[dict[str, Any]] = list(quality.get("unresolved") or [])
    hard_ids = report.hard_item_ids
    raw_section_snapshots = result.pop("_schema_section_snapshots", {})

    for section in SECTIONS:
        confirmed: list[dict[str, Any]] = []
        for item in result.get(section, []):
            if not isinstance(item, dict):
                continue
            item_id = item.get("item_id")
            item_issues = report.for_item(item_id) if isinstance(item_id, str) else []
            hard = [issue for issue in item_issues if issue.severity == "hard"]
            soft = [issue for issue in item_issues if issue.severity == "soft"]
            if item_id in hard_ids or hard:
                unresolved.append(_unresolved_record(section, item_id, item, hard, repair_attempted))
                continue
            confirmed.append(_public_item(item))
            for issue in soft:
                unresolved.append(_unresolved_record(section, item_id, item, [issue], repair_attempted))
        result[section] = confirmed

    for issue in report.issues:
        if issue.item_id is None and issue.severity == "hard":
            raw_section = raw_section_snapshots.get(issue.section) if isinstance(raw_section_snapshots, dict) else None
            snapshot = {"raw_section": raw_section} if raw_section is not None else None
            unresolved.append(_unresolved_record(issue.section, None, snapshot, [issue], repair_attempted))

    quality["unresolved"] = _dedupe_unresolved(unresolved)
    return result


def validate_minutes(minutes: dict[str, Any], utterances: list[dict[str, Any]], *, fake: bool = True) -> dict[str, Any]:
    """Backward-compatible wrapper used by older callers.

    ``fake`` remains accepted for the original function signature; validation is deterministic
    in both modes. New Agent code should call ``normalize_and_validate_minutes`` directly.
    """

    del fake
    raw_text, synthetic_utterances = _synthetic_source(utterances)
    normalized, report = normalize_and_validate_minutes(
        minutes,
        raw_text=raw_text,
        utterances=synthetic_utterances,
        meeting_date=minutes.get("meta", {}).get("date"),
    )
    return partition_confirmed_and_unresolved(normalized, report, repair_attempted=False)


def r3_ok(minutes: dict[str, Any], utterances: list[dict[str, Any]]) -> bool:
    raw_text, synthetic_utterances = _synthetic_source(utterances)
    _, report = normalize_and_validate_minutes(
        minutes,
        raw_text=raw_text,
        utterances=synthetic_utterances,
        meeting_date=minutes.get("meta", {}).get("date"),
    )
    return not any(issue.code.startswith("EVIDENCE_") and issue.severity == "hard" for issue in report.issues)


def _normalize_sections(minutes: dict[str, Any], issues: list[ValidationIssue]) -> None:
    for section in SECTIONS:
        if section not in minutes:
            issues.append(
                ValidationIssue(
                    item_id=None,
                    section=section,
                    field=None,
                    code="SCHEMA_SECTION_MISSING",
                    severity="hard",
                    repairable=False,
                    reason=f"缺少顶层 section：{section}",
                )
            )
            minutes[section] = []
            continue
        value = minutes.get(section)
        if not isinstance(value, list):
            issues.append(
                ValidationIssue(
                    item_id=None,
                    section=section,
                    field=None,
                    code="SCHEMA_SECTION_TYPE_INVALID",
                    severity="hard",
                    repairable=False,
                    reason=f"{section} 必须是 list",
                )
            )
            minutes.setdefault("_schema_section_snapshots", {})[section] = copy.deepcopy(value)
            minutes[section] = []


def _tag_items(minutes: dict[str, Any]) -> None:
    for section in SECTIONS:
        tagged: list[Any] = []
        for index, item in enumerate(minutes[section], start=1):
            if isinstance(item, dict):
                item["item_id"] = f"{section}:{index}"
                tagged.append(item)
                continue
            tagged.append(
                {
                    "item_id": f"{section}:{index}",
                    "raw_item": copy.deepcopy(item),
                    "_invalid_item_type": True,
                }
            )
        minutes[section] = tagged


def _validate_schema(item: dict[str, Any], section: str, issues: list[ValidationIssue]) -> None:
    item_id = item["item_id"]
    if item.get("_invalid_item_type"):
        _issue(issues, item_id, section, None, "SCHEMA_ITEM_TYPE_INVALID", "hard", False, "section 条目必须是对象")
        return
    required_field = {
        "participants": "name",
        "key_points": "point",
        "todos": "task",
        "decisions": "conclusion",
    }[section]
    if not isinstance(item.get(required_field), str) or not item.get(required_field, "").strip():
        _issue(issues, item_id, section, required_field, "SCHEMA_REQUIRED_FIELD_INVALID", "hard", False, f"{required_field} 必须是非空字符串")

    evidence = item.get("evidence")
    if isinstance(evidence, dict):
        item["evidence"] = [evidence]
    elif evidence is None:
        item["evidence"] = []
    elif not isinstance(evidence, list):
        _issue(issues, item_id, section, "evidence", "SCHEMA_EVIDENCE_TYPE_INVALID", "hard", False, "evidence 必须是 list 或 dict")
        item["evidence"] = []
        item["_evidence_schema_invalid"] = True

    if section == "participants":
        if item.get("role") is not None and not isinstance(item.get("role"), str):
            _issue(issues, item_id, section, "role", "SCHEMA_ROLE_TYPE_INVALID", "hard", False, "role 必须是字符串或 null")
        aliases = item.get("aliases")
        if aliases is None:
            item["aliases"] = []
        elif not isinstance(aliases, list) or not all(isinstance(alias, str) for alias in aliases):
            _issue(issues, item_id, section, "aliases", "SCHEMA_ALIASES_TYPE_INVALID", "hard", False, "aliases 必须是字符串列表")
    elif section == "todos":
        if item.get("assignee") is not None and not isinstance(item.get("assignee"), str):
            _issue(issues, item_id, section, "assignee", "SCHEMA_ASSIGNEE_TYPE_INVALID", "hard", False, "assignee 必须是字符串或 null")
        for field in ("due_date", "due_raw"):
            if item.get(field) is not None and not isinstance(item.get(field), str):
                _issue(issues, item_id, section, field, "SCHEMA_DATE_TYPE_INVALID", "hard", False, f"{field} 必须是字符串或 null")
    elif section == "decisions":
        if item.get("superseded") is None:
            item["superseded"] = []
        elif not isinstance(item.get("superseded"), list) or not all(isinstance(value, str) for value in item["superseded"]):
            _issue(issues, item_id, section, "superseded", "SCHEMA_SUPERSEDED_TYPE_INVALID", "hard", False, "superseded 必须是字符串列表")


def _normalize_evidence(
    item: dict[str, Any],
    section: str,
    raw_text: str,
    utterances: list[dict[str, Any]],
    issues: list[ValidationIssue],
) -> None:
    item_id = item["item_id"]
    evidence_list = item.get("evidence")
    item["_repair_evidence_anchors"] = _repair_evidence_anchors(evidence_list, utterances)
    has_schema_hard_error = any(
        issue.item_id == item_id and issue.severity == "hard" and issue.code.startswith("SCHEMA_")
        for issue in issues
    )
    if item.get("_evidence_schema_invalid") or item.get("_invalid_item_type") or has_schema_hard_error:
        return
    if not isinstance(evidence_list, list) or not evidence_list:
        _issue(issues, item_id, section, "evidence", "EVIDENCE_EMPTY", "hard", True, "至少需要一条 evidence")
        return

    normalized: list[dict[str, Any]] = []
    had_type_invalid = False
    for evidence in evidence_list:
        if not isinstance(evidence, dict):
            _issue(issues, item_id, section, "evidence", "EVIDENCE_TYPE_INVALID", "hard", False, "evidence 条目必须是对象")
            had_type_invalid = True
            continue
        located, code, reason = _locate_evidence(evidence, raw_text, utterances)
        if located is None:
            _issue(issues, item_id, section, "evidence", code or "EVIDENCE_NOT_FOUND", "hard", True, reason or "evidence 无法定位")
            continue
        normalized.append(located)
    item["evidence"] = normalized
    if not normalized and not had_type_invalid and not any(issue.item_id == item_id and issue.code == "EVIDENCE_EMPTY" for issue in issues):
        _issue(issues, item_id, section, "evidence", "EVIDENCE_EMPTY", "hard", True, "没有可用 evidence")


def _locate_evidence(
    evidence: dict[str, Any],
    raw_text: str,
    utterances: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, str | None, str | None]:
    quote = evidence.get("quote")
    if not isinstance(quote, str) or not quote:
        return None, "EVIDENCE_EMPTY", "evidence.quote 为空"

    raw_line_no = evidence.get("line_no")
    line_no = _parse_line_no(raw_line_no)
    if raw_line_no is not None and line_no is None:
        return None, "EVIDENCE_SPAN_MISMATCH", f"line_no 非整数：{raw_line_no}"
    start = evidence.get("char_start")
    end = evidence.get("char_end")

    if start is not None or end is not None:
        if not isinstance(start, int) or not isinstance(end, int) or start < 0 or end <= start or end > len(raw_text):
            return None, "EVIDENCE_SPAN_MISMATCH", "char_start/char_end 非法"
        if raw_text[start:end] != quote:
            return None, "EVIDENCE_SPAN_MISMATCH", "span 指向的原文与 quote 不一致"
        span_line = _line_for_span(start, end, utterances)
        if span_line is None:
            return None, "EVIDENCE_SPAN_MISMATCH", "span 不在可用发言行内"
        if line_no is not None and line_no != span_line:
            return None, "EVIDENCE_SPAN_MISMATCH", "line_no 与 span 不一致"
        return _normalized_evidence(evidence, quote, span_line, start, end), None, None

    candidates = _quote_candidates(quote, raw_text, utterances, line_no)
    if not candidates:
        return None, "EVIDENCE_NOT_FOUND", "quote 不在原文或指定行"
    if len(candidates) > 1:
        return None, "EVIDENCE_SPAN_AMBIGUOUS", "quote 在原文中有多个候选位置"
    span_line, found_start, found_end = candidates[0]
    return _normalized_evidence(evidence, quote, span_line, found_start, found_end), None, None


def _quote_candidates(
    quote: str,
    raw_text: str,
    utterances: list[dict[str, Any]],
    requested_line: int | None,
) -> list[tuple[int, int, int]]:
    candidates: list[tuple[int, int, int]] = []
    for utterance in utterances:
        line_no = int(utterance["line_no"])
        if requested_line is not None and line_no != requested_line:
            continue
        line_start = int(utterance["line_char_start"])
        line_end = int(utterance["line_char_end"])
        line_text = raw_text[line_start:line_end]
        cursor = 0
        while True:
            index = line_text.find(quote, cursor)
            if index < 0:
                break
            candidates.append((line_no, line_start + index, line_start + index + len(quote)))
            cursor = index + 1
    return candidates


def _normalized_evidence(
    original: dict[str, Any],
    quote: str,
    line_no: int,
    start: int,
    end: int,
) -> dict[str, Any]:
    out = {"quote": quote, "line_no": line_no, "char_start": start, "char_end": end}
    segment_ids = original.get("segment_ids")
    if isinstance(segment_ids, list):
        out["segment_ids"] = list(dict.fromkeys(str(value) for value in segment_ids if isinstance(value, str)))
    return out


def _line_for_span(start: int, end: int, utterances: list[dict[str, Any]]) -> int | None:
    for utterance in utterances:
        if int(utterance["line_char_start"]) <= start and end <= int(utterance["line_char_end"]):
            return int(utterance["line_no"])
    return None


def _repair_evidence_anchors(evidence_list: Any, utterances: list[dict[str, Any]]) -> list[dict[str, int]]:
    if not isinstance(evidence_list, list):
        return []
    present = {int(utterance["line_no"]) for utterance in utterances}
    anchors: list[dict[str, int]] = []
    for evidence in evidence_list:
        if not isinstance(evidence, dict):
            continue
        line_no = _parse_line_no(evidence.get("line_no"))
        if line_no not in present:
            start = evidence.get("char_start")
            end = evidence.get("char_end")
            if isinstance(start, int) and isinstance(end, int) and start >= 0 and end > start:
                line_no = _line_for_span(start, end, utterances)
        if line_no in present and {"line_no": line_no} not in anchors:
            anchors.append({"line_no": line_no})
    return anchors


def _roster_names(
    participants: list[Any],
    invalid_names: set[str | None],
) -> tuple[set[str], dict[str, str | None]]:
    names: set[str] = set()
    aliases: dict[str, str | None] = {}
    for participant in participants:
        if not isinstance(participant, dict):
            continue
        name = participant.get("name")
        if not isinstance(name, str) or name in invalid_names:
            continue
        names.add(name)
        for alias in participant.get("aliases", []):
            if not isinstance(alias, str):
                continue
            aliases[alias] = name if alias not in aliases else None
    return names, aliases


def _normalize_owner(
    todo: dict[str, Any],
    roster_names: set[str],
    aliases: dict[str, str | None],
    utterances: list[dict[str, Any]],
    issues: list[ValidationIssue],
) -> None:
    assignee = todo.get("assignee")
    if assignee is None or not isinstance(assignee, str):
        return
    if assignee in roster_names:
        pass
    elif canonical := aliases.get(assignee):
        todo["assignee"] = canonical
        assignee = canonical
    else:
        todo["assignee"] = None
        code = "OWNER_AMBIGUOUS" if assignee in aliases else "OWNER_NOT_IN_ROSTER"
        _issue(issues, todo["item_id"], "todos", "assignee", code, "soft", False, "负责人无法唯一对齐，已置空")
        return

    if any(
        issue.item_id == todo["item_id"] and issue.severity == "hard" and issue.code.startswith("EVIDENCE_")
        for issue in issues
    ):
        return
    if _owner_has_field_evidence(todo, assignee, aliases, utterances):
        return
    todo["assignee"] = None
    _issue(
        issues,
        todo["item_id"],
        "todos",
        "assignee",
        "OWNER_EVIDENCE_MISSING",
        "soft",
        False,
        "负责人虽在 roster 中，但 todo evidence 未证明其承担该任务，已置空",
    )


def _normalize_due_date(todo: dict[str, Any], meeting_date: str | None, issues: list[ValidationIssue]) -> None:
    due_date = todo.get("due_date")
    due_raw = todo.get("due_raw")
    if due_date is not None and not _valid_iso_or_none(due_date):
        todo["due_date"] = None
        _issue(issues, todo["item_id"], "todos", "due_date", "DATE_INVALID", "soft", False, "due_date 不是合法 ISO 日期，已置空")
        return
    if meeting_date is None and due_date is not None:
        todo["due_date"] = None
        code = "DATE_MISSING_ANCHOR" if due_raw else "DATE_UNVERIFIABLE"
        reason = "缺会议日期，不能把相对 due_raw 转为具体日期" if due_raw else "缺会议日期且没有可验证 due_raw，due_date 已置空"
        _issue(issues, todo["item_id"], "todos", "due_date", code, "soft", False, reason)


def _owner_has_field_evidence(
    todo: dict[str, Any],
    assignee: str,
    aliases: dict[str, str | None],
    utterances: list[dict[str, Any]],
) -> bool:
    utterances_by_line = {int(item["line_no"]): item for item in utterances}
    names = [assignee, *sorted(alias for alias, canonical in aliases.items() if canonical == assignee)]
    evidence_lines: list[int] = []
    for evidence in todo.get("evidence", []):
        if not isinstance(evidence, dict):
            continue
        line_no = _parse_line_no(evidence.get("line_no"))
        if line_no is None:
            continue
        evidence_lines.append(line_no)
        utterance = utterances_by_line.get(line_no)
        if utterance and _speaker_maps_to_assignee(utterance.get("speaker_label"), assignee, aliases):
            return True
        if _explicit_owner_relation(str(evidence.get("quote") or ""), names):
            return True

    for line_no in evidence_lines:
        for nearby_line in range(line_no - 1, line_no + 3):
            if nearby_line == line_no:
                continue
            utterance = utterances_by_line.get(nearby_line)
            if not utterance or not _speaker_maps_to_assignee(utterance.get("speaker_label"), assignee, aliases):
                continue
            nearby_text = str(utterance.get("text") or "")
            if _first_person_owner_confirmation(nearby_text) and _task_text_overlaps(str(todo.get("task") or ""), nearby_text):
                return True
    return False


def _speaker_maps_to_assignee(label: Any, assignee: str, aliases: dict[str, str | None]) -> bool:
    return isinstance(label, str) and (label == assignee or aliases.get(label) == assignee)


def _explicit_owner_relation(text: str, names: list[str]) -> bool:
    for name in names:
        escaped = re.escape(name)
        patterns = (
            rf"(?:由|请|交给|让)?\s*{escaped}\s*(?:负责|认领|来(?:做|完成|跟进|处理)|会(?:做|完成|跟进|处理))",
            rf"(?:由|请|交给|让)\s*{escaped}(?:\s*(?:负责|来(?:做|完成|跟进|处理)))?",
        )
        if any(re.search(pattern, text) for pattern in patterns):
            return True
    return False


def _first_person_owner_confirmation(text: str) -> bool:
    return bool(re.search(r"我\s*(?:来(?:做|完成|跟进|处理)|会(?:做|完成|跟进|处理)|负责|认领)", text))


def _task_text_overlaps(task: str, source_text: str) -> bool:
    task_pairs = _bigrams(task)
    source_pairs = _bigrams(source_text)
    return len(task_pairs & source_pairs) >= 2


def _bigrams(value: str) -> set[str]:
    normalized = re.sub(r"\s+|[，。；;、：:（）()【】\[\]！!？?]", "", value)
    return {normalized[index : index + 2] for index in range(len(normalized) - 1)}


def _validate_duplicates_and_conflicts(minutes: dict[str, Any], issues: list[ValidationIssue]) -> None:
    for section, field in (("participants", "name"), ("key_points", "point"), ("todos", "task"), ("decisions", "conclusion")):
        seen: dict[str, dict[str, Any]] = {}
        for item in minutes[section]:
            if not isinstance(item, dict) or not isinstance(item.get(field), str):
                continue
            key = _normalized_text(item[field])
            if not key:
                continue
            existing = seen.get(key)
            if existing is not None:
                _issue(issues, existing["item_id"], section, field, "DUPLICATE_ITEM", "hard", False, "存在未解决重复项")
                _issue(issues, item["item_id"], section, field, "DUPLICATE_ITEM", "hard", False, "存在未解决重复项")
            else:
                seen[key] = item

    decisions = [item for item in minutes["decisions"] if isinstance(item, dict)]
    for decision in decisions:
        for superseded in decision.get("superseded", []):
            superseded_key = _normalized_text(superseded)
            for other in decisions:
                if other is decision:
                    continue
                if superseded_key and superseded_key == _normalized_text(other.get("conclusion", "")):
                    _issue(issues, decision["item_id"], "decisions", "superseded", "DECISION_CONFLICT", "hard", False, "被替代结论仍作为最终决策存在")
                    _issue(issues, other["item_id"], "decisions", "conclusion", "DECISION_CONFLICT", "hard", False, "与 superseded 决策冲突")


def _unresolved_record(
    section: str | None,
    item_id: str | None,
    item: dict[str, Any] | None,
    issues: list[ValidationIssue],
    repair_attempted: bool,
) -> dict[str, Any]:
    codes = list(dict.fromkeys(issue.code for issue in issues))
    reason = "; ".join(dict.fromkeys(issue.reason for issue in issues))
    snapshot = copy.deepcopy(item) if item is not None else None
    if isinstance(snapshot, dict):
        for key in list(snapshot):
            if key.startswith("_"):
                snapshot.pop(key)
    return {
        "unresolved_id": f"{section or 'run'}:{item_id or 'none'}:{'-'.join(codes)}",
        "item_id": item_id,
        "section": section,
        "item": snapshot,
        "issue_codes": codes,
        "reason": reason,
        "repair_attempted": repair_attempted,
    }


def _public_item(item: dict[str, Any]) -> dict[str, Any]:
    return {key: copy.deepcopy(value) for key, value in item.items() if not key.startswith("_")}


def _dedupe_unresolved(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items:
        key = str(item.get("unresolved_id"))
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def _issue(
    issues: list[ValidationIssue],
    item_id: str,
    section: str,
    field: str | None,
    code: str,
    severity: str,
    repairable: bool,
    reason: str,
) -> None:
    issues.append(
        ValidationIssue(
            item_id=item_id,
            section=section,
            field=field,
            code=code,
            severity=severity,
            repairable=repairable,
            reason=reason,
        )
    )


def _parse_line_no(value: Any) -> int | None:
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        match = re.fullmatch(r"L?(\d+)", value.strip(), flags=re.I)
        if match:
            return int(match.group(1))
    return None


def _valid_iso_or_none(value: str | None) -> bool:
    if value is None:
        return True
    try:
        datetime.strptime(value, "%Y-%m-%d")
        return True
    except ValueError:
        return False


def _normalized_text(value: str) -> str:
    return re.sub(r"\s+", "", value).lower()


def _synthetic_source(utterances: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """Support the legacy public validate_minutes API when raw source is unavailable."""

    lines: list[str] = []
    rebuilt: list[dict[str, Any]] = []
    offset = 0
    for utterance in utterances:
        text = str(utterance.get("text") or "")
        lines.append(text)
        copied = dict(utterance)
        copied["char_start"] = offset
        copied["char_end"] = offset + len(text)
        copied["line_char_start"] = offset
        copied["line_char_end"] = offset + len(text)
        rebuilt.append(copied)
        offset += len(text) + 1
    return "\n".join(lines), rebuilt

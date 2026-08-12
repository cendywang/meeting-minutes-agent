from __future__ import annotations

import time
import re
from difflib import SequenceMatcher
from typing import Any

from .common import merge_evidence, parse_due_date, similarity
from .llm import llm_call
from .roster import resolve_person_name
from .trace import TraceRecorder


def reconcile(
    meta: dict[str, Any],
    participants: list[dict[str, Any]],
    todos: list[dict[str, Any]],
    decisions: list[dict[str, Any]],
    key_points: list[dict[str, Any]],
    utterances: list[dict[str, Any]],
    *,
    fake: bool,
    llm_reduce: bool,
    trace: TraceRecorder | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[str], list[dict[str, Any]]]:
    start = time.perf_counter()
    warnings: list[str] = []

    if llm_reduce and not fake:
        try:
            reduced = _llm_reduce(meta, participants, todos, decisions, key_points, trace)
            todos = reduced.get("todos", todos)
            decisions = reduced.get("decisions", decisions)
            key_points = reduced.get("key_points", key_points)
        except Exception as exc:  # noqa: BLE001 - Reduce 失败时按规格走规则兜底
            warnings.append(f"Reduce-LLM 失败，已退回规则路径：{exc}")
    elif trace:
        trace.add(
            "reduce",
            kind="llm",
            model_tier="large",
            input_value={"todos": todos, "decisions": decisions, "key_points": key_points},
            output_value={"mode": "rules"},
            elapsed_ms=(time.perf_counter() - start) * 1000,
            fake=fake,
        )

    final_todos = _finalize_todos(meta, participants, _dedupe_todos(todos), utterances, warnings)
    final_decisions, proposals = _finalize_decisions(decisions)
    final_key_points = _finalize_key_points(key_points)
    return final_todos, final_decisions, final_key_points, warnings, proposals


def _llm_reduce(
    meta: dict[str, Any],
    participants: list[dict[str, Any]],
    todos: list[dict[str, Any]],
    decisions: list[dict[str, Any]],
    key_points: list[dict[str, Any]],
    trace: TraceRecorder | None,
) -> dict[str, Any]:
    prompt = (
        "你是会议纪要终审。给你参会人表、待办候选、决策候选、要点候选。请合并重复项，"
        "处理指代，决策按时间序保留最终态；不得新增没有 evidence 的条目，不得改写 evidence。"
        '只输出 JSON：{"todos":[],"decisions":[{"conclusion":"...","superseded":[],"evidence":[]}],"key_points":[]}\n'
    )
    payload = {
        "meta": meta,
        "participants": participants,
        "todos": todos,
        "decisions": decisions,
        "key_points": key_points,
    }
    result = llm_call(
        [{"role": "user", "content": prompt + "\n" + str(payload)}],
        model_tier="large",
        expect_json=True,
        trace=trace,
        stage="reduce",
    )
    return result if isinstance(result, dict) else {}


def _dedupe_todos(todos: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in sorted(todos, key=lambda todo: (_first_line_no(todo.get("evidence")) or 0)):
        merged = False
        for existing in out:
            same_line = _first_line_no(existing.get("evidence")) == _first_line_no(item.get("evidence"))
            same_task = similarity(existing.get("task"), item.get("task")) > 0.7
            same_topic = _todo_topic(existing) and _todo_topic(existing) == _todo_topic(item)
            same_quote = _first_quote(existing.get("evidence")) == _first_quote(item.get("evidence"))
            if same_task or same_topic or (same_line and same_quote):
                existing["evidence"] = merge_evidence([existing.get("evidence"), item.get("evidence")])
                existing["task"] = _choose_better(existing.get("task"), item.get("task"))
                existing["assignee_raw"] = existing.get("assignee_raw") or item.get("assignee_raw")
                existing["speaker_label"] = existing.get("speaker_label") or item.get("speaker_label")
                existing["due_raw"] = _choose_due(existing.get("due_raw"), item.get("due_raw"))
                merged = True
                break
        if not merged:
            copied = dict(item)
            copied["evidence"] = merge_evidence([item.get("evidence")])
            out.append(copied)
    return out


def _finalize_todos(
    meta: dict[str, Any],
    participants: list[dict[str, Any]],
    todos: list[dict[str, Any]],
    utterances: list[dict[str, Any]],
    warnings: list[str],
) -> list[dict[str, Any]]:
    final: list[dict[str, Any]] = []
    for todo in todos:
        evidence = todo.get("evidence") or []
        text = _todo_text(todo, utterances)
        normalized_task = _normalize_final_task(todo.get("task") or "", text)
        raw_assignee = _infer_assignee_raw(todo, text, utterances)
        assignee = resolve_person_name(raw_assignee, todo.get("speaker_label"), participants)
        due_raw = todo.get("due_raw")
        if "今天" in text and due_raw in (None, "会后"):
            due_raw = "今天"
        due_date = parse_due_date(due_raw, meta["date"])

        if assignee is None and raw_assignee:
            warnings.append(f"待办「{normalized_task}」负责人无法对齐到参会人：{raw_assignee}")
        elif assignee is None and not meta.get("has_speaker_labels"):
            warnings.append(f"待办「{normalized_task}」无说话人标注且无确认线索，负责人标注为 null")

        final.append(
            {
                "task": normalized_task,
                "assignee": assignee,
                "due_date": due_date,
                "due_raw": due_raw,
                "evidence": evidence,
            }
        )
    return _dedupe_final_todos(final)


def _finalize_decisions(decisions: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    ordered = sorted(decisions, key=lambda item: item.get("order_key") or _first_line_no(item.get("evidence")) or 0)
    finals: list[dict[str, Any]] = []
    pending: list[dict[str, Any]] = []

    for item in ordered:
        status = item.get("status_hint") or "final"
        evidence = merge_evidence([item.get("evidence")])
        conclusion = _normalize_decision(item.get("conclusion") or "")
        evidence_text = " ".join(e.get("quote", "") for e in evidence)
        decision_text = f"{conclusion} {evidence_text}"
        if ("初步" in decision_text or "先按" in decision_text) and "作废" not in decision_text:
            status = "proposed"
        if "作废" in decision_text and any(word in decision_text for word in ("改用", "改成", "替换")):
            status = "overturn"
        if status == "proposed":
            pending.append({"conclusion": conclusion, "evidence": evidence, "status": "proposed"})
            continue
        if status == "overturn":
            superseded = [p["conclusion"] for p in pending]
            finals = [d for d in finals if not _is_superseded_by_overturn(d["conclusion"], conclusion)]
            finals.append({"conclusion": conclusion, "superseded": superseded, "evidence": evidence})
            pending = []
            continue
        finals.append({"conclusion": conclusion, "superseded": [], "evidence": evidence})

    return _dedupe_decisions(finals), pending


def _finalize_key_points(key_points: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ordered = sorted(key_points, key=lambda item: (_first_line_no(item.get("evidence")) or 0))
    out: list[dict[str, Any]] = []
    for item in ordered:
        point = _normalize_key_point(item.get("point") or "")
        if any(similarity(point, existing["point"]) > 0.65 for existing in out):
            continue
        if any(noise in point for noise in ("川菜", "奶茶", "签到", "弹幕抽奖", "开屏彩蛋")):
            continue
        out.append({"point": point, "evidence": merge_evidence([item.get("evidence")])})
    return out[:8]


def _todo_text(todo: dict[str, Any], utterances: list[dict[str, Any]]) -> str:
    quotes = " ".join(e.get("quote") or "" for e in todo.get("evidence", []))
    line_nos = [e.get("line_no") for e in todo.get("evidence", []) if e.get("line_no") is not None]
    line_text = " ".join(u["text"] for u in utterances if u["line_no"] in line_nos)
    return f"{todo.get('task') or ''} {quotes} {line_text}"


def _infer_assignee_raw(todo: dict[str, Any], text: str, utterances: list[dict[str, Any]]) -> str | None:
    raw = todo.get("assignee_raw")
    if raw and raw != "我":
        return raw
    if todo.get("speaker_label"):
        return todo.get("speaker_label")

    line_no = None
    evidence = todo.get("evidence") or []
    if evidence:
        line_no = evidence[0].get("line_no")
    next_line = ""
    if line_no is not None:
        try:
            line_no_int = int(line_no)
        except (TypeError, ValueError):
            line_no_int = None
        if line_no_int is not None:
            next_line = " ".join(u["text"] for u in utterances if line_no_int < u["line_no"] <= line_no_int + 2)

    return _confirmed_name(next_line)


def _normalize_final_task(task: str, text: str) -> str:
    return task.strip("，。；; ")[:80]


def _confirmed_name(text: str) -> str | None:
    match = re.search(r"(?:辛苦|谢谢)?([一-龥]{2,4})(?:靠谱|辛苦|收到|认领|负责)", text)
    if match:
        return match.group(1)
    return None


def _normalize_decision(conclusion: str) -> str:
    return conclusion.strip("，。；; ")[:120]


def _normalize_key_point(point: str) -> str:
    return point


def _dedupe_final_todos(todos: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for todo in todos:
        if any(similarity(todo["task"], existing["task"]) > 0.72 for existing in out):
            existing = next(existing for existing in out if similarity(todo["task"], existing["task"]) > 0.72)
            existing["evidence"] = merge_evidence([existing.get("evidence"), todo.get("evidence")])
            existing["due_raw"] = _choose_due(existing.get("due_raw"), todo.get("due_raw"))
            existing["due_date"] = existing.get("due_date") or todo.get("due_date")
            existing["assignee"] = existing.get("assignee") or todo.get("assignee")
            continue
        out.append(todo)
    return out


def _dedupe_decisions(decisions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for decision in decisions:
        if any(similarity(decision["conclusion"], existing["conclusion"]) > 0.72 for existing in out):
            continue
        out.append(decision)
    return out


def _todo_topic(todo: dict[str, Any]) -> str | None:
    return None


def _first_line_no(evidence: Any) -> int | None:
    if isinstance(evidence, list):
        if not evidence:
            return None
        return _as_int(evidence[0].get("line_no"))
    if isinstance(evidence, dict):
        return _as_int(evidence.get("line_no"))
    return None


def _first_quote(evidence: Any) -> str | None:
    if isinstance(evidence, list):
        return evidence[0].get("quote") if evidence else None
    if isinstance(evidence, dict):
        return evidence.get("quote")
    return None


def _as_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _choose_better(left: str | None, right: str | None) -> str:
    if not left:
        return right or ""
    if not right:
        return left
    return right if len(right) > len(left) else left


def _choose_due(left: str | None, right: str | None) -> str | None:
    if not left:
        return right
    if not right:
        return left
    return right if len(right) > len(left) else left


def _is_superseded_by_overturn(existing: str, overturn: str) -> bool:
    return SequenceMatcher(None, existing, overturn).ratio() > 0.82

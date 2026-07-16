from __future__ import annotations

from pathlib import Path
from typing import Any

from .common import write_json
from .trace import TraceRecorder


def assemble_minutes(
    meta: dict[str, Any],
    participants: list[dict[str, Any]],
    key_points: list[dict[str, Any]],
    todos: list[dict[str, Any]],
    decisions: list[dict[str, Any]],
    warnings: list[str],
    unresolved: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "meta": {"meeting_id": meta["meeting_id"], "title": meta["title"], "date": meta["date"]},
        "participants": [
            {
                "name": participant["canonical_name"],
                "role": participant.get("role"),
                "aliases": participant.get("aliases", []),
                "evidence": participant.get("evidence", []),
            }
            for participant in participants
        ],
        "key_points": key_points,
        "todos": todos,
        "decisions": decisions,
        "quality": {"warnings": warnings, "unresolved": unresolved or []},
    }


def write_outputs(minutes: dict[str, Any], out_dir: str | Path, trace: TraceRecorder | None = None) -> dict[str, Path]:
    target_dir = Path(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    meeting_id = minutes["meta"]["meeting_id"]
    json_path = target_dir / f"{meeting_id}.minutes.json"
    md_path = target_dir / f"{meeting_id}.minutes.md"
    trace_path = target_dir / f"{meeting_id}.trace.jsonl"

    write_json(json_path, minutes)
    md_path.write_text(render_markdown(minutes), encoding="utf-8")
    if trace:
        trace.write(trace_path)
    return {"json": json_path, "markdown": md_path, "trace": trace_path}


def render_markdown(minutes: dict[str, Any]) -> str:
    meta = minutes["meta"]
    meeting_date = meta.get("date") or "日期未标注"
    lines: list[str] = [f"# {meta['title']}（{meeting_date}）", ""]

    lines.append("## 参会人")
    for participant in minutes.get("participants", []):
        role = participant.get("role") or "未标注"
        aliases = f"；别名：{', '.join(participant.get('aliases', []))}" if participant.get("aliases") else ""
        lines.append(f"- {participant['name']}（{role}{aliases}）")
    if not minutes.get("participants"):
        lines.append("- 无")
    lines.append("")

    lines.append("## 决策结论")
    if minutes.get("decisions"):
        for idx, decision in enumerate(minutes["decisions"], start=1):
            evidence = _evidence_text(decision.get("evidence", []))
            superseded = f"（被替代：{'; '.join(decision.get('superseded', []))}）" if decision.get("superseded") else ""
            lines.append(f"{idx}. {decision['conclusion']} ｜依据：「{evidence}」{superseded}")
    else:
        lines.append("无")
    lines.append("")

    lines.append("## 待办事项")
    lines.append("| 任务 | 负责人 | 截止 | 依据 |")
    lines.append("|---|---|---|---|")
    for todo in minutes.get("todos", []):
        assignee = todo.get("assignee") or "未确认"
        due = todo.get("due_date") or todo.get("due_raw") or "未确认"
        lines.append(f"| {todo['task']} | {assignee} | {due} | 「{_evidence_text(todo.get('evidence', []))}」 |")
    if not minutes.get("todos"):
        lines.append("| 无 |  |  |  |")
    lines.append("")

    lines.append("## 关键讨论要点")
    if minutes.get("key_points"):
        for item in minutes["key_points"]:
            lines.append(f"- {item['point']} ｜「{_evidence_text(item.get('evidence', []))}」")
    else:
        lines.append("- 无")
    lines.append("")

    lines.append("## 质量说明")
    quality = minutes.get("quality", {})
    warnings = quality.get("warnings", [])
    unresolved = quality.get("unresolved", [])
    if not warnings and not unresolved:
        lines.append("- 无")
    for warning in warnings:
        lines.append(f"- warning：{warning}")
    for item in unresolved:
        section = item.get("section") or "run"
        item_id = item.get("item_id") or "-"
        codes = ", ".join(item.get("issue_codes") or [])
        snapshot = item.get("item") or {}
        summary = ""
        if isinstance(snapshot, dict):
            summary = snapshot.get("task") or snapshot.get("conclusion") or snapshot.get("point") or snapshot.get("name") or ""
        detail = f"（{summary}）" if summary else ""
        lines.append(f"- unresolved [{section}/{item_id}] {codes}：{item.get('reason')}{detail}")
    lines.append("")
    return "\n".join(lines)


def _evidence_text(evidence: list[dict[str, Any]]) -> str:
    if not evidence:
        return "无"
    return " / ".join(item.get("quote", "") for item in evidence)

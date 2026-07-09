from __future__ import annotations

from typing import Any


def evaluate_traps(meeting_id: str, minutes: dict[str, Any]) -> list[dict[str, Any]]:
    if meeting_id == "standup_meeting":
        return _standup(minutes)
    if meeting_id == "review_meeting":
        return _review(minutes)
    if meeting_id == "brainstorm_meeting":
        return _brainstorm(minutes)
    return []


def _standup(minutes: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        _row("T4", _has_due(minutes, "修复", "2026-07-07") and _has_due(minutes, "联调", "2026-07-10") and _has_due(minutes, "优先级", "2026-07-13"), "相对时间解析"),
        _row("T6", _has_todo(minutes, "回归测试用例", "陈浩", None), "第一人称隐式待办"),
        _row("T9", not _keypoint_contains(minutes, "川菜"), "闲聊不得进入要点"),
    ]


def _review(minutes: dict[str, Any]) -> list[dict[str, Any]]:
    decision_texts = [d.get("conclusion", "") for d in minutes.get("decisions", [])]
    scheme_b = any("灰度双写" in text for text in decision_texts)
    bad_scheme_a = any("全量停机" in text and "作废" not in text for text in decision_texts)
    superseded_a = any(any("方案A" in s or "全量停机" in s for s in d.get("superseded", [])) for d in minutes.get("decisions", []))
    return [
        _row("T1", scheme_b and not bad_scheme_a and superseded_a, "决策反转最终态"),
        _row("T2", _participant_alias(minutes, "张伟", ("张委", "张维总")) and _has_todo(minutes, "详细设计", "张伟", "2026-07-31"), "人名漂移归一"),
        _row("T3", _has_todo(minutes, "容量评估", "刘洋", "2026-07-15"), "中段待办召回"),
        _row("T4", _has_due(minutes, "比对工具", "2026-07-22") and _has_due(minutes, "详细设计", "2026-07-31") and _has_due(minutes, "会议纪要", "2026-07-08"), "相对时间解析"),
        _row("T5", _has_todo(minutes, "数据一致性校验", "孙磊", "2026-07-22") and _has_todo(minutes, "比对工具", "孙磊", "2026-07-22"), "跨距指代还原"),
        _row("T6", _has_todo(minutes, "压测结果", "周芳", None), "第一人称隐式待办"),
    ]


def _brainstorm(minutes: dict[str, Any]) -> list[dict[str, Any]]:
    names = {p.get("name") for p in minutes.get("participants", [])}
    return [
        _row("T7", {"阿凯", "小婷", "大鹏", "明哥", "露露"}.issubset(names), "无标签参会人识别"),
        _row("T8", _keypoint_contains(minutes, "拼团裂变红包") and _keypoint_contains(minutes, "老带新阶梯奖励") and _keypoint_contains(minutes, "团长激励计划") and not _keypoint_contains(minutes, "签到") and not _keypoint_contains(minutes, "弹幕"), "要点收敛与停车场过滤"),
        _row("T9", not _keypoint_contains(minutes, "奶茶"), "闲聊过滤"),
        _row("T10", _has_todo(minutes, "原型", "明哥", None) and _has_todo(minutes, "佣金", None, None), "无标签隐式待办归属"),
        _row("T11", len(minutes.get("decisions", [])) == 0, "无决策抗幻觉"),
        _row("T4", _has_due(minutes, "整理", "2026-07-09") and _has_due(minutes, "原型", None) and _has_due(minutes, "佣金", None), "相对时间解析"),
    ]


def _row(trap_id: str, ok: bool, note: str) -> dict[str, Any]:
    return {"trap_id": trap_id, "ok": bool(ok), "note": note}


def _has_todo(minutes: dict[str, Any], keyword: str, assignee: str | None, due_date: str | None) -> bool:
    for todo in minutes.get("todos", []):
        text = todo.get("task", "") + " " + " ".join(e.get("quote", "") for e in todo.get("evidence", []))
        if keyword not in text:
            continue
        if todo.get("assignee") != assignee:
            continue
        if todo.get("due_date") != due_date:
            continue
        return True
    return False


def _has_due(minutes: dict[str, Any], keyword: str, due_date: str | None) -> bool:
    return any(
        keyword in (todo.get("task", "") + " " + " ".join(e.get("quote", "") for e in todo.get("evidence", [])))
        and todo.get("due_date") == due_date
        for todo in minutes.get("todos", [])
    )


def _keypoint_contains(minutes: dict[str, Any], keyword: str) -> bool:
    return any(
        keyword in (item.get("point", "") + " " + " ".join(e.get("quote", "") for e in item.get("evidence", [])))
        for item in minutes.get("key_points", [])
    )


def _participant_alias(minutes: dict[str, Any], name: str, aliases: tuple[str, ...]) -> bool:
    for participant in minutes.get("participants", []):
        if participant.get("name") != name:
            continue
        existing = set(participant.get("aliases", []))
        return any(alias in existing for alias in aliases)
    return False


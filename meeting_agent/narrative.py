"""NarrativeMinutes: claim-grounded narrative structure + deterministic Markdown."""

from __future__ import annotations

from typing import Any, Literal

from .claims import partition_claims, validate_claim_ids_against_confirmed

MeetingProfile = Literal["project_standup", "requirements_clarification", "partnership_exploration"]


def build_narrative_minutes(
    *,
    meta: dict[str, Any],
    claims: list[dict[str, Any]],
    topics: list[dict[str, Any]],
    profile: MeetingProfile = "project_standup",
    include_inferences: bool = False,
) -> dict[str, Any]:
    confirmed, _, inferences = partition_claims(claims)
    confirmed_by_id = {c["claim_id"]: c for c in confirmed}

    executive_summary = _executive_summary(meta, confirmed, topics, profile)
    topic_sections = _topic_sections(topics, confirmed_by_id, profile)
    action_items = [
        {
            "text": c["text"],
            "owner": c.get("owner"),
            "due_date": c.get("due_date"),
            "claim_ids": [c["claim_id"]],
        }
        for c in confirmed
        if c.get("type") == "action"
    ]
    milestones = [
        {"text": c["text"], "claim_ids": [c["claim_id"]]}
        for c in confirmed
        if c.get("type") == "milestone"
    ]
    inference_rows = (
        [{"text": c["text"], "claim_ids": [c["claim_id"]]} for c in inferences] if include_inferences else []
    )

    narrative = {
        "profile": profile,
        "headline": _headline(meta, profile),
        "executive_summary": executive_summary,
        "topic_sections": topic_sections,
        "action_items": action_items,
        "milestones": milestones,
        "inferences": inference_rows,
    }
    errors = validate_narrative_claim_refs(narrative, confirmed)
    if errors:
        raise ValueError("NarrativeMinutes 引用了非 confirmed claim：" + "; ".join(errors))
    return narrative


def validate_narrative_claim_refs(narrative: dict[str, Any], confirmed_claims: list[dict[str, Any]]) -> list[str]:
    referenced: list[str] = []
    for row in narrative.get("executive_summary") or []:
        referenced.extend(row.get("claim_ids") or [])
    for section in narrative.get("topic_sections") or []:
        for bullet in section.get("bullets") or []:
            referenced.extend(bullet.get("claim_ids") or [])
    for row in narrative.get("action_items") or []:
        referenced.extend(row.get("claim_ids") or [])
    for row in narrative.get("milestones") or []:
        referenced.extend(row.get("claim_ids") or [])
    # inferences may reference inference claims; skip confirmed-only check for that bucket
    return validate_claim_ids_against_confirmed(referenced, confirmed_claims)


def render_narrative_markdown(narrative: dict[str, Any], *, meta: dict[str, Any] | None = None) -> str:
    meta = meta or {}
    title = meta.get("title") or narrative.get("headline") or "会议纪要"
    date = meta.get("date") or "日期未标注"
    lines: list[str] = [f"# {title}（{date}）", "", f"> 画像：{narrative.get('profile')}", ""]

    lines.append("## 执行摘要")
    summary = narrative.get("executive_summary") or []
    if summary:
        for row in summary:
            lines.append(f"- {row['text']} 〔{', '.join(row.get('claim_ids') or [])}〕")
    else:
        lines.append("- （暂无 confirmed 事实可生成摘要）")
    lines.append("")

    for section in narrative.get("topic_sections") or []:
        lines.append(f"## {section.get('title')}")
        bullets = section.get("bullets") or []
        if not bullets:
            lines.append("- （无）")
        else:
            for bullet in bullets:
                lines.append(f"- {bullet['text']} 〔{', '.join(bullet.get('claim_ids') or [])}〕")
        lines.append("")

    lines.append("## 待办")
    actions = narrative.get("action_items") or []
    if not actions:
        lines.append("- （无）")
    else:
        for item in actions:
            owner = item.get("owner") or "未确认"
            due = item.get("due_date") or item.get("due_raw") or "未确认"
            lines.append(f"- {item['text']}（@{owner} / {due}） 〔{', '.join(item.get('claim_ids') or [])}〕")
    lines.append("")

    lines.append("## 节点")
    milestones = narrative.get("milestones") or []
    if not milestones:
        lines.append("- （无）")
    else:
        for item in milestones:
            lines.append(f"- {item['text']} 〔{', '.join(item.get('claim_ids') or [])}〕")
    lines.append("")

    inferences = narrative.get("inferences") or []
    if inferences:
        lines.append("## AI 洞察（非会议事实）")
        for item in inferences:
            lines.append(f"- {item['text']} 〔{', '.join(item.get('claim_ids') or [])}〕")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _headline(meta: dict[str, Any], profile: MeetingProfile) -> str:
    title = meta.get("title") or "未命名会议"
    if profile == "project_standup":
        return f"{title} · 项目例会纪要"
    if profile == "requirements_clarification":
        return f"{title} · 需求澄清纪要"
    return f"{title} · 合作探索纪要"


def _executive_summary(
    meta: dict[str, Any],
    confirmed: list[dict[str, Any]],
    topics: list[dict[str, Any]],
    profile: MeetingProfile,
) -> list[dict[str, str | list[str]]]:
    if not confirmed:
        return []
    decision_ids = [c["claim_id"] for c in confirmed if c.get("type") == "decision"][:3]
    progress_ids = [c["claim_id"] for c in confirmed if c.get("type") in {"progress", "current_state"}][:3]
    action_ids = [c["claim_id"] for c in confirmed if c.get("type") == "action"][:3]
    rows: list[dict[str, Any]] = []
    title = meta.get("title") or "本次会议"
    if profile == "project_standup":
        lead_ids = progress_ids or [c["claim_id"] for c in confirmed[:3]]
        rows.append({"text": f"「{title}」同步了模块进展、决策与待办。", "claim_ids": lead_ids})
    else:
        rows.append({"text": f"「{title}」要点如下。", "claim_ids": [c["claim_id"] for c in confirmed[:3]]})
    if decision_ids:
        rows.append({"text": "已形成若干最终决策（详见决策章节）。", "claim_ids": decision_ids})
    if action_ids:
        rows.append({"text": "明确了后续待办事项。", "claim_ids": action_ids})
    return rows


def _topic_sections(
    topics: list[dict[str, Any]],
    confirmed_by_id: dict[str, dict[str, Any]],
    profile: MeetingProfile,
) -> list[dict[str, Any]]:
    # project_standup preferred order already encoded in synthesis topics
    sections: list[dict[str, Any]] = []
    for topic in topics:
        bullets = []
        for claim_id in topic.get("claim_ids") or []:
            claim = confirmed_by_id.get(claim_id)
            if not claim:
                continue
            prefix = ""
            if claim.get("type") == "proposal":
                prefix = "【提议】"
            elif claim.get("type") == "decision":
                prefix = "【决策】"
            bullets.append({"text": f"{prefix}{claim['text']}", "claim_ids": [claim_id]})
        if not bullets:
            continue
        sections.append(
            {
                "topic_id": topic["topic_id"],
                "title": topic["title"],
                "bullets": bullets,
            }
        )
    if profile != "project_standup":
        return sections
    return sections

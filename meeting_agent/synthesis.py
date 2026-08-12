"""Global synthesis: topic merge and light conflict hints over grounded claims."""

from __future__ import annotations

from collections import defaultdict
from typing import Any


_TYPE_TOPIC_TITLE = {
    "background": "背景",
    "current_state": "现状",
    "progress": "进展",
    "proposal": "提议",
    "decision": "决策",
    "action": "待办",
    "risk": "风险",
    "blocker": "阻塞",
    "open_question": "开放问题",
    "milestone": "节点",
}


def synthesize_claims(claims: list[dict[str, Any]]) -> dict[str, Any]:
    """Group claims into topics and attach topic_id on a shallow copy of claims."""

    confirmed = [c for c in claims if c.get("supported") == "confirmed"]
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for claim in confirmed:
        buckets[str(claim.get("type") or "progress")].append(claim)

    topics: list[dict[str, Any]] = []
    enriched: list[dict[str, Any]] = []
    claim_by_id = {c["claim_id"]: dict(c) for c in claims}

    order = 1
    for claim_type in (
        "background",
        "current_state",
        "progress",
        "decision",
        "proposal",
        "milestone",
        "risk",
        "blocker",
        "open_question",
        "action",
    ):
        group = buckets.get(claim_type) or []
        if not group:
            continue
        topic_id = f"T{order}"
        topics.append(
            {
                "topic_id": topic_id,
                "title": _TYPE_TOPIC_TITLE.get(claim_type, claim_type),
                "claim_ids": [c["claim_id"] for c in group],
                "order": order,
                "claim_type": claim_type,
            }
        )
        for claim in group:
            updated = claim_by_id[claim["claim_id"]]
            updated["topic_id"] = topic_id
            claim_by_id[claim["claim_id"]] = updated
        order += 1

    for claim_id, claim in claim_by_id.items():
        enriched.append(claim)

    conflicts = _detect_conflicts(confirmed)
    return {
        "topics": topics,
        "conflicts": conflicts,
        "timeline": [],
        "claims": enriched,
    }


def _detect_conflicts(confirmed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    conflicts: list[dict[str, Any]] = []
    decisions = [c for c in confirmed if c.get("type") == "decision"]
    proposals = [c for c in confirmed if c.get("type") == "proposal"]
    for decision in decisions:
        for proposal in proposals:
            if _overlap(decision.get("text", ""), proposal.get("text", "")):
                conflicts.append(
                    {
                        "kind": "proposal_vs_decision",
                        "claim_ids": [proposal["claim_id"], decision["claim_id"]],
                        "note": "同主题同时存在提议与决策，叙事层须区分语气",
                    }
                )
    return conflicts


def _overlap(left: str, right: str) -> bool:
    a = {left[i : i + 2] for i in range(max(0, len(left) - 1))}
    b = {right[i : i + 2] for i in range(max(0, len(right) - 1))}
    if not a or not b:
        return False
    return len(a & b) / min(len(a), len(b)) >= 0.35

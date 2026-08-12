"""Derive legacy four-array minutes sections from confirmed grounded claims."""

from __future__ import annotations

from typing import Any


def legacy_sections_from_claims(
    claims: list[dict[str, Any]],
    *,
    participants: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compat view only — single source of truth remains grounded claims."""

    confirmed = [c for c in claims if c.get("supported") == "confirmed"]
    key_points = [
        {"point": c["text"], "evidence": list(c.get("evidence") or [])}
        for c in confirmed
        if c.get("type") in {"background", "current_state", "progress", "risk", "blocker", "open_question", "milestone"}
    ]
    todos = [
        {
            "task": c["text"],
            "assignee": c.get("owner"),
            "due_date": c.get("due_date"),
            "due_raw": c.get("due_raw"),
            "evidence": list(c.get("evidence") or []),
        }
        for c in confirmed
        if c.get("type") == "action"
    ]
    decisions = [
        {
            "conclusion": c["text"],
            "superseded": [],
            "evidence": list(c.get("evidence") or []),
        }
        for c in confirmed
        if c.get("type") == "decision" and (c.get("status") in {None, "final"})
    ]
    return {
        "participants": participants or [],
        "key_points": key_points,
        "todos": todos,
        "decisions": decisions,
    }

"""Grounded claim model: typed atomic facts with exact-span evidence."""

from __future__ import annotations

from typing import Any, Literal

ClaimType = Literal[
    "background",
    "current_state",
    "progress",
    "proposal",
    "decision",
    "action",
    "risk",
    "blocker",
    "open_question",
    "milestone",
]

ClaimSupport = Literal["confirmed", "unresolved", "inference"]

CLAIM_TYPES: frozenset[str] = frozenset(
    {
        "background",
        "current_state",
        "progress",
        "proposal",
        "decision",
        "action",
        "risk",
        "blocker",
        "open_question",
        "milestone",
    }
)


def make_claim(
    *,
    claim_id: str,
    claim_type: ClaimType,
    text: str,
    evidence: list[dict[str, Any]] | None = None,
    topic_id: str | None = None,
    status: str | None = None,
    actors: list[str] | None = None,
    owner: str | None = None,
    due_date: str | None = None,
    due_raw: str | None = None,
    uncertain: bool = False,
    supported: ClaimSupport = "unresolved",
) -> dict[str, Any]:
    return {
        "claim_id": claim_id,
        "type": claim_type,
        "text": text,
        "topic_id": topic_id,
        "status": status,
        "actors": list(actors or []),
        "owner": owner,
        "due_date": due_date,
        "due_raw": due_raw,
        "evidence": list(evidence or []),
        "uncertain": uncertain,
        "supported": supported,
    }


def claims_from_legacy_minutes(minutes: dict[str, Any]) -> list[dict[str, Any]]:
    """Bootstrap grounded claims from validated legacy sections (compat bridge).

    Confirmed todos → action; decisions → decision(final);
    key_points → progress (neutral progress/current_state stand-in until specialist extractors land).
    Unresolved items become unresolved claims of the same type mapping.
    """

    claims: list[dict[str, Any]] = []
    counter = 1

    for point in minutes.get("key_points") or []:
        claim_id = f"C{counter}"
        counter += 1
        claims.append(
            make_claim(
                claim_id=claim_id,
                claim_type="progress",
                text=str(point.get("point") or "").strip(),
                evidence=list(point.get("evidence") or []),
                supported="confirmed" if point.get("evidence") else "unresolved",
            )
        )

    for decision in minutes.get("decisions") or []:
        claim_id = f"C{counter}"
        counter += 1
        claims.append(
            make_claim(
                claim_id=claim_id,
                claim_type="decision",
                text=str(decision.get("conclusion") or "").strip(),
                evidence=list(decision.get("evidence") or []),
                status="final",
                supported="confirmed" if decision.get("evidence") else "unresolved",
            )
        )

    for proposal in minutes.get("proposals") or []:
        claim_id = f"C{counter}"
        counter += 1
        claims.append(
            make_claim(
                claim_id=claim_id,
                claim_type="proposal",
                text=str(proposal.get("conclusion") or proposal.get("text") or "").strip(),
                evidence=list(proposal.get("evidence") or []),
                status="proposed",
                supported="confirmed" if proposal.get("evidence") else "unresolved",
            )
        )

    for todo in minutes.get("todos") or []:
        claim_id = f"C{counter}"
        counter += 1
        claims.append(
            make_claim(
                claim_id=claim_id,
                claim_type="action",
                text=str(todo.get("task") or "").strip(),
                evidence=list(todo.get("evidence") or []),
                owner=todo.get("assignee"),
                due_date=todo.get("due_date"),
                due_raw=todo.get("due_raw"),
                uncertain=todo.get("assignee") is None,
                supported="confirmed" if todo.get("evidence") else "unresolved",
            )
        )

    for item in (minutes.get("quality") or {}).get("unresolved") or []:
        section = str(item.get("section") or "")
        claim_type = _section_to_type(section)
        text = _unresolved_text(item, section)
        if not text:
            continue
        claim_id = f"C{counter}"
        counter += 1
        claims.append(
            make_claim(
                claim_id=claim_id,
                claim_type=claim_type,
                text=text,
                evidence=list(item.get("evidence") or []),
                owner=item.get("assignee"),
                due_date=item.get("due_date"),
                due_raw=item.get("due_raw"),
                status="proposed" if claim_type == "proposal" else item.get("status"),
                uncertain=True,
                supported="unresolved",
            )
        )

    return [claim for claim in claims if claim["text"]]


def partition_claims(claims: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    confirmed = [c for c in claims if c.get("supported") == "confirmed"]
    unresolved = [c for c in claims if c.get("supported") == "unresolved"]
    inferences = [c for c in claims if c.get("supported") == "inference"]
    return confirmed, unresolved, inferences


def validate_claim_ids_against_confirmed(
    referenced_ids: list[str],
    confirmed_claims: list[dict[str, Any]],
) -> list[str]:
    allowed = {c["claim_id"] for c in confirmed_claims}
    return [claim_id for claim_id in referenced_ids if claim_id not in allowed]


def _section_to_type(section: str) -> ClaimType:
    if section == "todos":
        return "action"
    if section == "decisions":
        return "decision"
    if section == "key_points":
        return "progress"
    return "open_question"


def _unresolved_text(item: dict[str, Any], section: str) -> str:
    if section == "todos":
        return str(item.get("task") or "").strip()
    if section == "decisions":
        return str(item.get("conclusion") or "").strip()
    if section == "key_points":
        return str(item.get("point") or "").strip()
    return str(item.get("text") or item.get("reason") or "").strip()

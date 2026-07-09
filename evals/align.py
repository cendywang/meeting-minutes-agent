from __future__ import annotations

from difflib import SequenceMatcher
from typing import Any


NOISE_BLACKLIST = {
    "standup_meeting": ["川菜"],
    "review_meeting": [],
    "brainstorm_meeting": ["奶茶"],
}


def evaluate_minutes(output: dict[str, Any], golden: dict[str, Any]) -> dict[str, float]:
    meeting_id = golden["meta"]["meeting_id"]
    todo_matches = _match_items(output.get("todos", []), golden.get("todos", []), _todo_score, 0.55)
    decision_matches = _match_items(output.get("decisions", []), golden.get("decisions", []), _decision_score, 0.5)
    participant_matches = _match_items(output.get("participants", []), golden.get("participants", []), _participant_score, 1.0)
    keypoint_matches = _match_items(output.get("key_points", []), golden.get("key_points", []), _keypoint_score, 0.45)

    metrics: dict[str, float] = {}
    metrics.update(_prf("todo", len(todo_matches), len(output.get("todos", [])), len(golden.get("todos", []))))
    metrics["assignee_acc"] = _field_acc(todo_matches, "assignee")
    metrics["due_acc"] = _field_acc(todo_matches, "due_date")
    metrics["decision_recall"] = _recall(len(decision_matches), len(golden.get("decisions", [])), empty_is_one=not output.get("decisions"))
    metrics["decision_final_acc"] = _decision_final_acc(output, golden, decision_matches)
    metrics.update(_prf("participant", len(participant_matches), len(output.get("participants", [])), len(golden.get("participants", []))))
    metrics["role_acc"] = _role_acc(participant_matches)
    metrics["keypoint_coverage"] = _recall(len(keypoint_matches), len(golden.get("key_points", [])), empty_is_one=True)
    metrics["noise_rate"] = _noise_rate(output.get("key_points", []), NOISE_BLACKLIST.get(meeting_id, []))
    return metrics


def _match_items(
    outputs: list[dict[str, Any]],
    goldens: list[dict[str, Any]],
    scorer,
    threshold: float,
) -> list[tuple[dict[str, Any], dict[str, Any], float]]:
    scored: list[tuple[float, int, int]] = []
    for oi, output in enumerate(outputs):
        for gi, golden in enumerate(goldens):
            score = scorer(output, golden)
            if score >= threshold:
                scored.append((score, oi, gi))
    scored.sort(reverse=True)
    used_o: set[int] = set()
    used_g: set[int] = set()
    matches: list[tuple[dict[str, Any], dict[str, Any], float]] = []
    for score, oi, gi in scored:
        if oi in used_o or gi in used_g:
            continue
        used_o.add(oi)
        used_g.add(gi)
        matches.append((outputs[oi], goldens[gi], score))
    return matches


def _todo_score(output: dict[str, Any], golden: dict[str, Any]) -> float:
    return max(_quote_score(output, golden), _ratio(output.get("task"), golden.get("task")))


def _decision_score(output: dict[str, Any], golden: dict[str, Any]) -> float:
    return max(_ratio(output.get("conclusion"), golden.get("conclusion")), _quote_score(output, golden))


def _keypoint_score(output: dict[str, Any], golden: dict[str, Any]) -> float:
    return max(_ratio(output.get("point"), golden.get("point")), _quote_score(output, golden))


def _participant_score(output: dict[str, Any], golden: dict[str, Any]) -> float:
    output_names = {output.get("name"), *output.get("aliases", [])}
    golden_names = {golden.get("name"), *golden.get("aliases", [])}
    return 1.0 if any(name and name in golden_names for name in output_names) else 0.0


def _quote_score(output: dict[str, Any], golden: dict[str, Any]) -> float:
    out_quotes = _quotes(output)
    golden_quotes = _quotes(golden)
    best = 0.0
    for left in out_quotes:
        for right in golden_quotes:
            if left and right:
                best = max(best, _ratio(left, right))
                if left in right or right in left:
                    best = max(best, 0.95)
    return best


def _quotes(item: dict[str, Any]) -> list[str]:
    evidence = item.get("evidence") or []
    return [e.get("quote", "") for e in evidence if isinstance(e, dict)]


def _ratio(left: str | None, right: str | None) -> float:
    if not left or not right:
        return 0.0
    return SequenceMatcher(None, left, right).ratio()


def _prf(prefix: str, matches: int, output_count: int, golden_count: int) -> dict[str, float]:
    precision = matches / output_count if output_count else (1.0 if golden_count == 0 else 0.0)
    recall = matches / golden_count if golden_count else (1.0 if output_count == 0 else 0.0)
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {f"{prefix}_precision": precision, f"{prefix}_recall": recall, f"{prefix}_f1": f1}


def _field_acc(matches: list[tuple[dict[str, Any], dict[str, Any], float]], field: str) -> float:
    if not matches:
        return 0.0
    return sum(1 for output, golden, _ in matches if output.get(field) == golden.get(field)) / len(matches)


def _recall(matches: int, golden_count: int, *, empty_is_one: bool = False) -> float:
    if golden_count == 0:
        return 1.0 if empty_is_one else 0.0
    return matches / golden_count


def _decision_final_acc(
    output: dict[str, Any],
    golden: dict[str, Any],
    matches: list[tuple[dict[str, Any], dict[str, Any], float]],
) -> float:
    golden_decisions = golden.get("decisions", [])
    if not golden_decisions:
        return 1.0 if not output.get("decisions") else 0.0
    if not matches:
        return 0.0
    output_conclusions = [item.get("conclusion", "") for item in output.get("decisions", [])]
    ok = 0
    for _, golden_item, _ in matches:
        superseded_ok = True
        for superseded in golden_item.get("superseded", []):
            for conclusion in output_conclusions:
                if _ratio(superseded, conclusion) >= 0.55 and "作废" not in conclusion:
                    superseded_ok = False
        if superseded_ok:
            ok += 1
    return ok / len(golden_decisions)


def _role_acc(matches: list[tuple[dict[str, Any], dict[str, Any], float]]) -> float:
    if not matches:
        return 0.0
    ok = 0
    for output, golden, _ in matches:
        golden_role = golden.get("role") or ""
        output_role = output.get("role") or ""
        parts = [part for part in golden_role.split("/") if part]
        if not parts or any(part in output_role for part in parts):
            ok += 1
    return ok / len(matches)


def _noise_rate(key_points: list[dict[str, Any]], blacklist: list[str]) -> float:
    if not key_points:
        return 0.0
    noisy = 0
    for item in key_points:
        text = item.get("point", "") + " " + " ".join(_quotes(item))
        if any(word in text for word in blacklist):
            noisy += 1
    return noisy / len(key_points)


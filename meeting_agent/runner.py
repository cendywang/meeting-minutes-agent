from __future__ import annotations

import copy
import json
from typing import Any, Callable

from pipeline.assemble import assemble_minutes
from pipeline.common import parse_due_date
from pipeline.extractors import extract_all, extract_full_context
from pipeline.llm import llm_call
from pipeline.reconcile import reconcile
from pipeline.roster import build_roster, resolve_person_name
from pipeline.trace import TraceRecorder
from pipeline.validate import ValidationReport, normalize_and_validate_minutes, partition_confirmed_and_unresolved

from .context import ParsedTranscript, analyze_context, parse_transcript
from .contracts import AgentConfig, AgentRunResult, AgentState, ContextAnalysis, RouteDecision
from .router import build_segmented_route, choose_route


Repairer = Callable[[dict[str, Any]], dict[str, Any] | None]


class AgentRunner:
    """Static M0 workflow over the existing pipeline tools.

    The runner has no tool registry: each transition invokes the fixed meeting-minutes
    functions shown below. Repair is a single optional batch after deterministic validation.
    """

    def __init__(self, *, config: AgentConfig | None = None, repairer: Repairer | None = None) -> None:
        self.config = config or AgentConfig.from_env()
        self._repairer = repairer

    def fail_ingest(
        self,
        *,
        code: str,
        message: str,
        trace: TraceRecorder | None = None,
        fake: bool = False,
    ) -> AgentRunResult:
        """Return a traceable terminal result when a file adapter cannot supply text."""

        trace = trace or TraceRecorder()
        self._transition(trace, AgentState.INGEST, repair_count=0, fake=fake)
        return self._failed(
            trace,
            None,
            None,
            0,
            [],
            {},
            code,
            message,
            fake=fake,
        )

    def run(
        self,
        text: str,
        *,
        source_name: str | None = None,
        fake: bool = False,
        llm_reduce: bool = False,
        trace: TraceRecorder | None = None,
    ) -> AgentRunResult:
        trace = trace or TraceRecorder()
        artifacts: dict[str, Any] = {}
        errors: list[dict[str, str]] = []
        parsed: ParsedTranscript | None = None
        analysis: ContextAnalysis | None = None
        route: RouteDecision | None = None
        repair_count = 0

        try:
            self._transition(trace, AgentState.INGEST, repair_count=repair_count, fake=fake)
            parsed = parse_transcript(text, source_name=source_name)
            artifacts["preprocess"] = {"meta": parsed.meta, "utterances": parsed.utterances}
            if not parsed.utterances:
                return self._failed(trace, route, analysis, repair_count, errors, artifacts, "EMPTY_INPUT", "没有可用会议正文", fake=fake)

            self._transition(trace, AgentState.ANALYZE_CONTEXT, repair_count=repair_count, fake=fake)
            analysis = analyze_context(parsed, self.config)
            artifacts["context_analysis"] = _analysis_dict(analysis)
            if analysis.context_quality == "insufficient":
                return self._failed(trace, route, analysis, repair_count, errors, artifacts, "NO_USABLE_CONTENT", "没有可用发言", fake=fake)

            self._transition(trace, AgentState.ROUTE, repair_count=repair_count, fake=fake)
            route = choose_route(analysis, self.config)
            trace.add(
                "agent.route",
                fake=fake,
                extra={
                    "route": route.route,
                    "reason": route.reason,
                    "estimated_tokens": route.estimated_tokens,
                    "threshold": route.threshold,
                    "token_estimator_id": route.token_estimator_id,
                },
            )

            self._transition(trace, AgentState.EXTRACT, repair_count=repair_count, route=route.route, fake=fake)
            participants, roster_warnings = build_roster(parsed.utterances, parsed.meta, fake=fake, trace=trace)
            if route.route == "full_context":
                segments: list[dict[str, Any]] = []
                todo_candidates, decision_candidates, key_point_candidates = extract_full_context(
                    parsed.utterances,
                    fake=fake,
                    trace=trace,
                )
            else:
                segments = build_segmented_route(parsed, self.config)
                todo_candidates, decision_candidates, key_point_candidates = extract_all(segments, fake=fake, trace=trace)
            artifacts["roster"] = {"participants": participants, "warnings": roster_warnings}
            artifacts["candidates"] = {
                "segments": segments,
                "todos": todo_candidates,
                "decisions": decision_candidates,
                "key_points": key_point_candidates,
            }

            self._transition(trace, AgentState.RECONCILE, repair_count=repair_count, route=route.route, fake=fake)
            todos, decisions, key_points, reduce_warnings = reconcile(
                parsed.meta,
                participants,
                todo_candidates,
                decision_candidates,
                key_point_candidates,
                parsed.utterances,
                fake=fake,
                llm_reduce=llm_reduce,
                trace=trace,
            )
            warnings = [*roster_warnings, *reduce_warnings]
            draft = assemble_minutes(parsed.meta, participants, key_points, todos, decisions, warnings)
            artifacts["reconciled"] = copy.deepcopy(draft)

            self._transition(trace, AgentState.VALIDATE, repair_count=repair_count, route=route.route, validation_pass=1, fake=fake)
            normalized, report = self._validate(draft, parsed)
            artifacts["validation_pass_1"] = _report_dict(report)

            if report.has_repairable_hard_issues:
                self._transition(trace, AgentState.REPAIR, repair_count=repair_count + 1, route=route.route, fake=fake)
                repair_count = 1  # Consume the global semantic repair round before any API/JSON failure.
                request = _build_repair_request(normalized, report, parsed, self.config)
                artifacts["repair_request"] = request
                try:
                    repair_result = self._repair_invalid_items(request, fake=fake, trace=trace)
                except Exception as exc:  # noqa: BLE001 - repair failure is terminal for repair, not a second attempt
                    errors.append({"code": "REPAIR_FAILED", "message": str(exc)})
                    repair_result = {"patches": []}
                normalized, rejected = _apply_repair_patches(
                    normalized,
                    repair_result,
                    parsed,
                    participants,
                    request.get("allowed_line_nos", {}),
                )
                artifacts["repair_result"] = {"result": repair_result, "rejected": rejected}

                self._transition(trace, AgentState.VALIDATE, repair_count=repair_count, route=route.route, validation_pass=2, fake=fake)
                normalized, report = self._validate(normalized, parsed)
                artifacts["validation_pass_2"] = _report_dict(report)

            minutes = partition_confirmed_and_unresolved(
                normalized,
                report,
                repair_attempted=repair_count == 1,
            )
            terminal = AgentState.HUMAN_REVIEW if minutes["quality"].get("unresolved") else AgentState.COMPLETE
            minutes["agent"] = {
                "state": terminal.value,
                "route": route.route,
                "repair_count": repair_count,
                "context_analysis": _analysis_dict(analysis),
            }
            artifacts["final_minutes"] = copy.deepcopy(minutes)
            self._transition(trace, terminal, repair_count=repair_count, route=route.route, fake=fake)
            return AgentRunResult(
                state=terminal,
                minutes=minutes,
                trace=trace,
                route=route,
                context_analysis=analysis,
                repair_count=repair_count,
                errors=errors,
                artifacts=artifacts,
            )
        except Exception as exc:  # noqa: BLE001 - all fatal tool/input failures end in FAILED
            errors.append({"code": type(exc).__name__.upper(), "message": str(exc)})
            return self._failed(trace, route, analysis, repair_count, errors, artifacts, type(exc).__name__.upper(), str(exc), fake=fake)

    def _validate(self, draft: dict[str, Any], parsed: ParsedTranscript) -> tuple[dict[str, Any], ValidationReport]:
        return normalize_and_validate_minutes(
            draft,
            raw_text=parsed.raw_text,
            utterances=parsed.utterances,
            meeting_date=parsed.meta.get("date"),
        )

    def _repair_invalid_items(self, request: dict[str, Any], *, fake: bool, trace: TraceRecorder) -> dict[str, Any]:
        if self._repairer is not None:
            result = self._repairer(copy.deepcopy(request))
            trace.add("agent.repair", kind="llm", fake=fake, input_value=request, output_value=result or {"patches": []})
            return result or {"patches": []}
        if fake:
            trace.add("agent.repair", kind="llm", fake=True, input_value=request, output_value={"patches": []})
            return {"patches": []}

        prompt = (
            "你只能修复给定会议纪要条目的 evidence。每个 patch 只能包含 item_id 和 evidence；"
            "不得新增条目，不得猜负责人或日期。evidence 必须从该 item 的 source_window 原文精确复制。"
            '只输出 JSON：{"patches":[{"item_id":"...","evidence":[{"quote":"...","line_no":1}]}]}。\n\n'
            + json.dumps(request["items"], ensure_ascii=False)
        )
        result = llm_call(
            [{"role": "user", "content": prompt}],
            model_tier="small",
            expect_json=True,
            trace=trace,
            stage="agent.repair",
        )
        return result if isinstance(result, dict) else {"patches": []}

    @staticmethod
    def _transition(
        trace: TraceRecorder,
        state: AgentState,
        *,
        repair_count: int,
        route: str | None = None,
        validation_pass: int = 0,
        fake: bool = False,
    ) -> None:
        trace.add(
            "agent.state",
            fake=fake,
            extra={
                "state": state.value,
                "sequence": len(trace.entries) + 1,
                "route": route,
                "repair_count": repair_count,
                "validation_pass": validation_pass,
            },
        )

    def _failed(
        self,
        trace: TraceRecorder,
        route: RouteDecision | None,
        analysis: ContextAnalysis | None,
        repair_count: int,
        errors: list[dict[str, str]],
        artifacts: dict[str, Any],
        code: str,
        message: str,
        *,
        fake: bool,
    ) -> AgentRunResult:
        if not errors or errors[-1].get("code") != code:
            errors.append({"code": code, "message": message})
        self._transition(trace, AgentState.FAILED, repair_count=repair_count, route=route.route if route else None, fake=fake)
        return AgentRunResult(
            state=AgentState.FAILED,
            minutes=None,
            trace=trace,
            route=route,
            context_analysis=analysis,
            repair_count=repair_count,
            errors=errors,
            artifacts=artifacts,
        )


def _build_repair_request(
    draft: dict[str, Any],
    report: ValidationReport,
    parsed: ParsedTranscript,
    config: AgentConfig,
) -> dict[str, Any]:
    items_by_id = {
        item.get("item_id"): (section, item)
        for section in ("participants", "key_points", "todos", "decisions")
        for item in draft.get(section, [])
        if isinstance(item, dict) and isinstance(item.get("item_id"), str)
    }
    repairable_ids: list[str] = []
    issue_codes: dict[str, list[str]] = {}
    for issue in report.issues:
        if issue.severity != "hard" or not issue.repairable or not issue.item_id or issue.item_id not in items_by_id:
            continue
        if issue.item_id not in repairable_ids and len(repairable_ids) < config.max_repair_items:
            repairable_ids.append(issue.item_id)
        issue_codes.setdefault(issue.item_id, []).append(issue.code)

    allowed_line_nos: dict[str, list[int]] = {}
    repair_items: list[dict[str, Any]] = []
    all_lines = [int(item["line_no"]) for item in parsed.utterances]
    for item_id in repairable_ids:
        section, item = items_by_id[item_id]
        lines = _repair_window_lines(item, parsed.utterances) or all_lines
        allowed_line_nos[item_id] = lines
        source_window = [
            {"line_no": utterance["line_no"], "text": utterance["text"]}
            for utterance in parsed.utterances
            if int(utterance["line_no"]) in lines
        ]
        repair_items.append(
            {
                "item_id": item_id,
                "section": section,
                "item": copy.deepcopy(item),
                "issue_codes": list(dict.fromkeys(issue_codes.get(item_id, []))),
                "source_window": source_window,
            }
        )
    return {"items": repair_items, "allowed_line_nos": allowed_line_nos}


def _repair_window_lines(item: dict[str, Any], utterances: list[dict[str, Any]]) -> list[int]:
    present = {int(utterance["line_no"]) for utterance in utterances}
    lines: set[int] = set()
    for evidence in item.get("evidence", []):
        if not isinstance(evidence, dict):
            continue
        line_no = _as_line_no(evidence.get("line_no"))
        if line_no is None:
            continue
        lines.update(number for number in range(line_no - 1, line_no + 2) if number in present)
    return sorted(lines)


def _apply_repair_patches(
    draft: dict[str, Any],
    repair_result: dict[str, Any],
    parsed: ParsedTranscript,
    participants: list[dict[str, Any]],
    allowed_line_nos: dict[str, list[int]],
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    patched = copy.deepcopy(draft)
    items_by_id = {
        item.get("item_id"): item
        for section in ("participants", "key_points", "todos", "decisions")
        for item in patched.get(section, [])
        if isinstance(item, dict)
    }
    rejected: list[dict[str, str]] = []
    raw_patches = repair_result.get("patches", []) if isinstance(repair_result, dict) else []
    if isinstance(raw_patches, dict):
        raw_patches = [{"item_id": item_id, **patch} for item_id, patch in raw_patches.items() if isinstance(patch, dict)]
    if not isinstance(raw_patches, list):
        return patched, [{"code": "INVALID_PATCH", "message": "patches 必须是列表"}]

    seen: set[str] = set()
    for raw_patch in raw_patches:
        if not isinstance(raw_patch, dict):
            rejected.append({"code": "INVALID_PATCH", "message": "patch 必须是对象"})
            continue
        item_id = raw_patch.get("item_id")
        if not isinstance(item_id, str) or item_id in seen or item_id not in items_by_id:
            rejected.append({"code": "INVALID_PATCH", "message": "item_id 无效或重复"})
            continue
        seen.add(item_id)
        item = items_by_id[item_id]
        evidence = raw_patch.get("evidence")
        if evidence is not None:
            entries = evidence if isinstance(evidence, list) else [evidence]
            if not all(isinstance(entry, dict) for entry in entries) or not _within_repair_window(entries, allowed_line_nos.get(item_id, [])):
                rejected.append({"code": "INVALID_PATCH", "message": f"{item_id} evidence 超出 source_window"})
            else:
                item["evidence"] = copy.deepcopy(entries)
        if "assignee" in raw_patch and not _owner_patch_allowed(raw_patch["assignee"], item, parsed, participants):
            rejected.append({"code": "OWNER_PATCH_REJECTED", "message": f"{item_id} owner 缺少原文依据"})
        elif "assignee" in raw_patch:
            item["assignee"] = raw_patch["assignee"]
        if "due_date" in raw_patch and not _date_patch_allowed(raw_patch["due_date"], item, parsed):
            rejected.append({"code": "DATE_PATCH_REJECTED", "message": f"{item_id} date 缺少原文依据"})
        elif "due_date" in raw_patch:
            item["due_date"] = raw_patch["due_date"]
    return patched, rejected


def _within_repair_window(entries: list[dict[str, Any]], allowed_lines: list[int]) -> bool:
    if not entries or not allowed_lines:
        return False
    for entry in entries:
        line_no = _as_line_no(entry.get("line_no"))
        if line_no not in allowed_lines:
            return False
    return True


def _owner_patch_allowed(
    value: Any,
    item: dict[str, Any],
    parsed: ParsedTranscript,
    participants: list[dict[str, Any]],
) -> bool:
    if not isinstance(value, str) or not value:
        return False
    canonical = resolve_person_name(value, None, participants)
    if canonical is None:
        return False
    for evidence in item.get("evidence", []):
        if not isinstance(evidence, dict):
            continue
        quote = evidence.get("quote") or ""
        line_no = _as_line_no(evidence.get("line_no"))
        utterance = next((entry for entry in parsed.utterances if entry["line_no"] == line_no), None)
        if canonical in quote or value in quote:
            return True
        if utterance and utterance.get("speaker_label") in {canonical, value}:
            return True
    return False


def _date_patch_allowed(value: Any, item: dict[str, Any], parsed: ParsedTranscript) -> bool:
    if not isinstance(value, str) or not parsed.meta.get("date"):
        return False
    expected = parse_due_date(item.get("due_raw"), parsed.meta.get("date"))
    return expected is not None and value == expected


def _as_line_no(value: Any) -> int | None:
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().removeprefix("L").isdigit():
        return int(value.strip().removeprefix("L"))
    return None


def _analysis_dict(analysis: ContextAnalysis) -> dict[str, Any]:
    return {
        "estimated_tokens": analysis.estimated_tokens,
        "token_estimator_id": analysis.token_estimator_id,
        "estimator_status": analysis.estimator_status,
        "char_count": analysis.char_count,
        "line_count": analysis.line_count,
        "utterance_count": analysis.utterance_count,
        "speaker_labels": list(analysis.speaker_labels),
        "speaker_label_quality": analysis.speaker_label_quality,
        "date_status": analysis.date_status,
        "context_quality": analysis.context_quality,
        "quality_reasons": list(analysis.quality_reasons),
    }


def _report_dict(report: ValidationReport) -> dict[str, Any]:
    return {
        "issues": [
            {
                "item_id": issue.item_id,
                "section": issue.section,
                "field": issue.field,
                "code": issue.code,
                "severity": issue.severity,
                "repairable": issue.repairable,
                "reason": issue.reason,
            }
            for issue in report.issues
        ]
    }

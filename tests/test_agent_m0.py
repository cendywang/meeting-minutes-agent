from __future__ import annotations

import copy
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path

from meeting_agent.context import analyze_context, parse_transcript
from meeting_agent.contracts import AgentConfig, AgentState
from meeting_agent.router import build_segmented_route, choose_route
from meeting_agent.runner import AgentRunner
from meeting_agent.service import AgentService, export_minutes
from pipeline.extractors import extract_all, extract_full_context
from pipeline import extractors as extractor_module
from pipeline.preprocess import preprocess
from pipeline.roster import resolve_person_name
from pipeline.run import run_pipeline
from pipeline.trace import TraceRecorder
from pipeline.validate import normalize_and_validate_minutes, partition_confirmed_and_unresolved
from pipeline.v1_baseline import run_v1


LEGACY_TEXT = """会议：路由测试
日期：2026-07-06
---
[00:00:01] 王强: 我明天把登录超时修复上到测试环境。
[00:00:12] 李娜: 购物车还差联调，这周五之前我把联调做完。
[00:00:24] 陈浩: 我回头补回归测试用例。
[00:00:36] 王强: 最后定一下，本周五提测。
"""


class SliceOneContextAndRouterTests(unittest.TestCase):
    def test_legacy_file_parser_remains_compatible_and_adds_spans(self) -> None:
        meta, segments, utterances = preprocess("mock_data/standup_meeting.txt")

        self.assertEqual(meta["meeting_id"], "standup_meeting")
        self.assertEqual(meta["date"], "2026-07-06")
        self.assertTrue(meta["has_speaker_labels"])
        self.assertEqual(segments[0]["segment_id"], "S1")
        self.assertGreater(utterances[0]["char_end"], utterances[0]["char_start"])

    def test_pasted_text_without_headers_keeps_unknown_date(self) -> None:
        parsed = parse_transcript("[00:00:01] 王强: 我来整理纪要。", source_name="paste.txt")
        analysis = analyze_context(parsed, AgentConfig())

        self.assertEqual(parsed.meta["date"], None)
        self.assertEqual(analysis.date_status, "missing")
        self.assertEqual(analysis.context_quality, "degraded")
        self.assertEqual(parsed.utterances[0]["line_no"], 1)
        self.assertEqual(parsed.utterances[0]["speaker_label"], "王强")

    def test_router_threshold_boundary_and_fallback(self) -> None:
        parsed = parse_transcript(LEGACY_TEXT, source_name="route.txt")
        config = AgentConfig(full_context_token_threshold=10)

        at_threshold = analyze_context(parsed, config, estimator=lambda _: 10)
        over_threshold = analyze_context(parsed, config, estimator=lambda _: 11)
        fallback = analyze_context(parsed, config, estimator=lambda _: (_ for _ in ()).throw(RuntimeError("boom")))

        self.assertEqual(choose_route(at_threshold, config).route, "full_context")
        self.assertEqual(choose_route(over_threshold, config).route, "segmented")
        self.assertEqual(choose_route(fallback, config).route, "segmented")
        self.assertEqual(fallback.estimator_status, "fallback")

    def test_router_configuration_can_come_from_environment(self) -> None:
        with patch.dict("os.environ", {"MEETING_AGENT_FULL_CONTEXT_TOKEN_THRESHOLD": "7"}, clear=False):
            config = AgentConfig.from_env()
        self.assertEqual(config.full_context_token_threshold, 7)

    def test_full_context_broadcast_has_no_map_trace(self) -> None:
        parsed = parse_transcript(LEGACY_TEXT, source_name="full.txt")
        trace = TraceRecorder()

        todos, decisions, points = extract_full_context(parsed.utterances, fake=True, trace=trace)

        self.assertTrue(todos)
        self.assertTrue(decisions)
        self.assertTrue(points)
        stages = {entry["stage"] for entry in trace.entries}
        self.assertEqual(stages, {"full_context.todos", "full_context.decisions", "full_context.key_points"})
        self.assertFalse(any(stage.startswith("map.") for stage in stages))
        self.assertFalse(any("segment_id" in item for item in [*todos, *decisions, *points]))

    def test_segmented_path_preserves_spans_and_segment_ids(self) -> None:
        parsed = parse_transcript(LEGACY_TEXT, source_name="long.txt")
        config = AgentConfig(full_context_token_threshold=1, segment_target_tokens=5, segment_overlap_utterances=1)
        analysis = analyze_context(parsed, config, estimator=lambda _: 999)
        self.assertEqual(choose_route(analysis, config).route, "segmented")

        segments = build_segmented_route(parsed, config)
        todos, decisions, points = extract_all(segments, fake=True)

        self.assertGreaterEqual(len(segments), 2)
        self.assertTrue(all(item["char_start"] < item["char_end"] for item in parsed.utterances))
        candidates = [*todos, *decisions, *points]
        self.assertTrue(candidates)
        self.assertTrue(
            any(
                evidence.get("segment_ids")
                for item in candidates
                for evidence in ([item.get("evidence")] if isinstance(item.get("evidence"), dict) else item.get("evidence", []))
            )
        )


class SliceTwoValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.parsed = parse_transcript(LEGACY_TEXT, source_name="validation.txt")
        self.base_minutes = {
            "meta": {"meeting_id": "validation", "title": "验证", "date": "2026-07-06"},
            "participants": [
                {"name": "王强", "role": None, "aliases": [], "evidence": [{"quote": "我明天把登录超时修复上到测试环境", "line_no": 4}]}
            ],
            "key_points": [
                {"point": "登录超时待修复", "evidence": [{"quote": "我明天把登录超时修复上到测试环境", "line_no": 4}]}
            ],
            "todos": [
                {
                    "task": "修复登录超时",
                    "assignee": "王强",
                    "due_date": "2026-07-07",
                    "due_raw": "明天",
                    "evidence": [{"quote": "我明天把登录超时修复上到测试环境", "line_no": 4}],
                }
            ],
            "decisions": [
                {"conclusion": "本周五提测", "superseded": [], "evidence": [{"quote": "最后定一下，本周五提测", "line_no": 7}]}
            ],
            "quality": {"warnings": [], "unresolved": []},
        }

    def _validate(self, minutes: dict):
        return normalize_and_validate_minutes(
            minutes,
            raw_text=self.parsed.raw_text,
            utterances=self.parsed.utterances,
            meeting_date=self.parsed.meta["date"],
        )

    def test_evidence_is_normalized_to_exact_span(self) -> None:
        normalized, report = self._validate(self.base_minutes)

        self.assertFalse(report.issues)
        evidence = normalized["todos"][0]["evidence"][0]
        self.assertEqual(self.parsed.raw_text[evidence["char_start"] : evidence["char_end"]], evidence["quote"])
        self.assertEqual(evidence["line_no"], 4)

    def test_empty_quote_and_span_mismatch_are_quarantined(self) -> None:
        minutes = {**self.base_minutes, "todos": [dict(self.base_minutes["todos"][0]), dict(self.base_minutes["todos"][0])]}
        minutes["todos"][0]["evidence"] = []
        minutes["todos"][1]["evidence"] = [
            {"quote": "我明天把登录超时修复上到测试环境", "line_no": 4, "char_start": 0, "char_end": 1}
        ]

        normalized, report = self._validate(minutes)
        result = partition_confirmed_and_unresolved(normalized, report, repair_attempted=False)

        self.assertEqual(result["todos"], [])
        codes = {code for item in result["quality"]["unresolved"] for code in item["issue_codes"]}
        self.assertIn("EVIDENCE_EMPTY", codes)
        self.assertIn("EVIDENCE_SPAN_MISMATCH", codes)

    def test_unknown_owner_and_relative_date_stay_null(self) -> None:
        missing_date = parse_transcript("会议讨论\n王强：下周我来完成原型。", source_name="paste.txt")
        minutes = {
            "meta": {"meeting_id": "paste", "title": "paste", "date": None},
            "participants": [],
            "key_points": [],
            "todos": [
                {
                    "task": "完成原型",
                    "assignee": "王强",
                    "due_date": "2026-07-13",
                    "due_raw": "下周",
                    "evidence": [{"quote": "下周我来完成原型", "line_no": 2}],
                }
            ],
            "decisions": [],
            "quality": {"warnings": [], "unresolved": []},
        }

        normalized, report = normalize_and_validate_minutes(
            minutes,
            raw_text=missing_date.raw_text,
            utterances=missing_date.utterances,
            meeting_date=None,
        )
        result = partition_confirmed_and_unresolved(normalized, report, repair_attempted=False)

        self.assertEqual(result["todos"][0]["assignee"], None)
        self.assertEqual(result["todos"][0]["due_date"], None)
        codes = {code for item in result["quality"]["unresolved"] for code in item["issue_codes"]}
        self.assertIn("OWNER_NOT_IN_ROSTER", codes)
        self.assertIn("DATE_MISSING_ANCHOR", codes)

    def test_duplicate_and_conflicting_items_do_not_enter_confirmed(self) -> None:
        minutes = {**self.base_minutes, "key_points": [dict(self.base_minutes["key_points"][0]), dict(self.base_minutes["key_points"][0])], "decisions": [dict(self.base_minutes["decisions"][0]), {"conclusion": "旧方案", "superseded": [], "evidence": [{"quote": "最后定一下，本周五提测", "line_no": 7}]}]}
        minutes["decisions"][0]["superseded"] = ["旧方案"]

        normalized, report = self._validate(minutes)
        result = partition_confirmed_and_unresolved(normalized, report, repair_attempted=False)

        self.assertEqual(result["key_points"], [])
        self.assertEqual(result["decisions"], [])
        codes = {code for item in result["quality"]["unresolved"] for code in item["issue_codes"]}
        self.assertIn("DUPLICATE_ITEM", codes)
        self.assertIn("DECISION_CONFLICT", codes)

    def test_schema_hard_error_is_quarantined_without_repairable_issue(self) -> None:
        minutes = {**self.base_minutes, "todos": [dict(self.base_minutes["todos"][0])]}
        minutes["todos"][0]["task"] = []
        minutes["todos"][0]["evidence"] = "not-a-list"

        normalized, report = self._validate(minutes)
        result = partition_confirmed_and_unresolved(normalized, report, repair_attempted=False)

        self.assertEqual(result["todos"], [])
        self.assertFalse(report.has_repairable_hard_issues)
        codes = {code for item in result["quality"]["unresolved"] for code in item["issue_codes"]}
        self.assertIn("SCHEMA_REQUIRED_FIELD_INVALID", codes)
        self.assertIn("SCHEMA_EVIDENCE_TYPE_INVALID", codes)

    def test_missing_section_and_non_object_item_become_explicit_unresolved(self) -> None:
        minutes = {key: value for key, value in self.base_minutes.items() if key != "decisions"}
        minutes["key_points"] = ["not-an-object"]

        normalized, report = self._validate(minutes)
        result = partition_confirmed_and_unresolved(normalized, report, repair_attempted=False)

        self.assertEqual(result["key_points"], [])
        codes = {code for item in result["quality"]["unresolved"] for code in item["issue_codes"]}
        self.assertIn("SCHEMA_SECTION_MISSING", codes)
        self.assertIn("SCHEMA_ITEM_TYPE_INVALID", codes)

    def test_invalid_top_level_section_keeps_original_snapshot(self) -> None:
        minutes = {**self.base_minutes, "todos": "not-a-list"}

        normalized, report = self._validate(minutes)
        result = partition_confirmed_and_unresolved(normalized, report, repair_attempted=False)

        unresolved = next(item for item in result["quality"]["unresolved"] if "SCHEMA_SECTION_TYPE_INVALID" in item["issue_codes"])
        self.assertEqual(unresolved["item"], {"raw_section": "not-a-list"})

    def test_owner_resolution_requires_a_confirmed_roster_alias(self) -> None:
        participants = [{"canonical_name": "张伟", "aliases": ["张维总"]}]

        self.assertEqual(resolve_person_name("张维总", None, participants), "张伟")
        self.assertIsNone(resolve_person_name("张委", None, [{"canonical_name": "张伟", "aliases": []}]))

    def test_roster_owner_without_todo_field_evidence_stays_null(self) -> None:
        minutes = copy.deepcopy(self.base_minutes)
        minutes["participants"].append(
            {"name": "李娜", "role": None, "aliases": [], "evidence": [{"quote": "购物车还差联调", "line_no": 5}]}
        )
        minutes["todos"][0]["assignee"] = "李娜"

        normalized, report = self._validate(minutes)
        result = partition_confirmed_and_unresolved(normalized, report, repair_attempted=False)

        self.assertIsNone(result["todos"][0]["assignee"])
        codes = {code for item in result["quality"]["unresolved"] for code in item["issue_codes"]}
        self.assertIn("OWNER_EVIDENCE_MISSING", codes)

    def test_missing_meeting_date_without_due_raw_nulls_unverifiable_due_date(self) -> None:
        parsed = parse_transcript("讨论\n下周发布原型。", source_name="missing-date.txt")
        minutes = {
            "meta": {"meeting_id": "missing-date", "title": "缺日期", "date": None},
            "participants": [],
            "key_points": [],
            "todos": [
                {
                    "task": "发布原型",
                    "assignee": None,
                    "due_date": "2026-07-13",
                    "due_raw": None,
                    "evidence": [{"quote": "下周发布原型", "line_no": 2}],
                }
            ],
            "decisions": [],
            "quality": {"warnings": [], "unresolved": []},
        }

        normalized, report = normalize_and_validate_minutes(
            minutes,
            raw_text=parsed.raw_text,
            utterances=parsed.utterances,
            meeting_date=None,
        )
        result = partition_confirmed_and_unresolved(normalized, report, repair_attempted=False)

        self.assertIsNone(result["todos"][0]["due_date"])
        codes = {code for item in result["quality"]["unresolved"] for code in item["issue_codes"]}
        self.assertIn("DATE_UNVERIFIABLE", codes)


class _BrokenEvidenceRunner(AgentRunner):
    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._mutated = False

    def _validate(self, draft, parsed):
        if not self._mutated:
            draft = {**draft, "todos": [dict(item) for item in draft["todos"]]}
            draft["todos"][0]["evidence"] = [
                {"quote": "我明天把登录超时修复上到测试环境", "line_no": 4, "char_start": 0, "char_end": 1}
            ]
            self._mutated = True
        return super()._validate(draft, parsed)


class _SourceLessEvidenceRunner(AgentRunner):
    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._mutated = False

    def _validate(self, draft, parsed):
        if not self._mutated:
            draft = {**draft, "todos": [dict(item) for item in draft["todos"]]}
            draft["todos"][0]["evidence"] = []
            self._mutated = True
        return super()._validate(draft, parsed)


class _VirtualTodoEvidenceRunner(AgentRunner):
    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._mutated = False

    def _validate(self, draft, parsed):
        if not self._mutated:
            draft = {**draft, "todos": [dict(item) for item in draft["todos"]]}
            draft["todos"][0]["task"] = "编写无关发布公告"
            draft["todos"][0]["evidence"] = [
                {"quote": "我明天把登录超时修复上到测试环境", "line_no": 4, "char_start": 0, "char_end": 1}
            ]
            self._mutated = True
        return super()._validate(draft, parsed)


class SliceThreeStateMachineTests(unittest.TestCase):
    def test_clean_run_completes_without_repair(self) -> None:
        result = AgentRunner().run(LEGACY_TEXT, source_name="clean.txt", fake=True)

        self.assertEqual(result.state, AgentState.COMPLETE)
        self.assertEqual(result.repair_count, 0)
        self.assertEqual(result.minutes["quality"]["unresolved"], [])
        state_events = [entry["state"] for entry in result.trace.entries if entry["stage"] == "agent.state"]
        self.assertEqual(state_events[-1], "COMPLETE")
        self.assertNotIn("EXPORT", state_events)

    def test_repair_is_global_once_and_owner_date_guesses_are_rejected(self) -> None:
        calls: list[dict] = []

        def repairer(request: dict) -> dict:
            calls.append(request)
            source = request["items"][0]["source_window"][0]
            return {
                "patches": [
                    {
                        "item_id": request["items"][0]["item_id"],
                        "evidence": [{"quote": source["text"], "line_no": source["line_no"]}],
                        "assignee": "李娜",
                        "due_date": "2099-01-01",
                    }
                ]
            }

        result = _BrokenEvidenceRunner(repairer=repairer).run(LEGACY_TEXT, source_name="repair.txt", fake=True)

        self.assertEqual(len(calls), 1)
        self.assertEqual(result.repair_count, 1)
        self.assertEqual(result.state, AgentState.COMPLETE)
        self.assertEqual(result.minutes["todos"][0]["assignee"], "王强")
        self.assertEqual(result.minutes["todos"][0]["due_date"], "2026-07-07")
        rejected = result.artifacts["repair_result"]["rejected"]
        self.assertEqual({item["code"] for item in rejected}, {"OWNER_PATCH_REJECTED", "DATE_PATCH_REJECTED"})

    def test_final_validation_failure_goes_to_human_review_without_second_repair(self) -> None:
        calls: list[dict] = []

        def repairer(request: dict) -> dict:
            calls.append(request)
            return {"patches": []}

        result = _BrokenEvidenceRunner(repairer=repairer).run(LEGACY_TEXT, source_name="review.txt", fake=True)

        self.assertEqual(len(calls), 1)
        self.assertEqual(result.repair_count, 1)
        self.assertEqual(result.state, AgentState.HUMAN_REVIEW)
        self.assertTrue(result.minutes["quality"]["unresolved"])
        states = [entry["state"] for entry in result.trace.entries if entry["stage"] == "agent.state"]
        self.assertEqual(states.count("REPAIR"), 1)
        self.assertEqual(states.count("VALIDATE"), 2)

    def test_repair_exception_consumes_the_only_repair_round(self) -> None:
        def broken_repairer(_: dict) -> dict:
            raise RuntimeError("transport error")

        result = _BrokenEvidenceRunner(repairer=broken_repairer).run(LEGACY_TEXT, source_name="broken-repair.txt", fake=True)

        self.assertEqual(result.state, AgentState.HUMAN_REVIEW)
        self.assertEqual(result.repair_count, 1)
        self.assertIn("REPAIR_FAILED", {error["code"] for error in result.errors})
        states = [entry["state"] for entry in result.trace.entries if entry["stage"] == "agent.state"]
        self.assertEqual(states.count("REPAIR"), 1)

    def test_sourceless_evidence_skips_repair_and_enters_unresolved(self) -> None:
        calls: list[dict] = []

        def repairer(request: dict) -> dict:
            calls.append(request)
            return {"patches": []}

        result = _SourceLessEvidenceRunner(repairer=repairer).run(LEGACY_TEXT, source_name="sourceless.txt", fake=True)

        self.assertEqual(calls, [])
        self.assertEqual(result.repair_count, 0)
        self.assertEqual(result.state, AgentState.HUMAN_REVIEW)
        self.assertEqual(result.artifacts["repair_request"]["items"], [])
        states = [entry["state"] for entry in result.trace.entries if entry["stage"] == "agent.state"]
        self.assertNotIn("REPAIR", states)

    def test_virtual_item_cannot_use_irrelevant_quote_as_repair_evidence(self) -> None:
        calls: list[dict] = []

        def repairer(request: dict) -> dict:
            calls.append(request)
            source = request["items"][0]["source_window"][0]
            return {"patches": [{"item_id": request["items"][0]["item_id"], "evidence": [{"quote": source["text"], "line_no": source["line_no"]}]}]}

        result = _VirtualTodoEvidenceRunner(repairer=repairer).run(LEGACY_TEXT, source_name="virtual.txt", fake=True)

        self.assertEqual(len(calls), 1)
        self.assertEqual(result.repair_count, 1)
        self.assertEqual(result.state, AgentState.HUMAN_REVIEW)
        self.assertNotIn("编写无关发布公告", [todo["task"] for todo in result.minutes["todos"]])
        rejected = result.artifacts["repair_result"]["rejected"]
        self.assertIn("REPAIR_EVIDENCE_UNGROUNDED", {item["code"] for item in rejected})

    def test_full_context_section_failure_is_isolated(self) -> None:
        original = extractor_module._extract_one

        def fail_decisions(task_name, *args, **kwargs):
            if task_name == "decisions":
                raise RuntimeError("decision extractor unavailable")
            return original(task_name, *args, **kwargs)

        with patch("pipeline.extractors._extract_one", side_effect=fail_decisions):
            result = AgentRunner().run(LEGACY_TEXT, source_name="full-failure.txt", fake=True)

        self.assertEqual(result.state, AgentState.HUMAN_REVIEW)
        self.assertTrue(result.minutes["todos"])
        self.assertTrue(result.minutes["key_points"])
        self.assertEqual(result.minutes["decisions"], [])
        unresolved = [item for item in result.minutes["quality"]["unresolved"] if item["section"] == "decisions"]
        self.assertEqual(unresolved[0]["issue_codes"], ["EXTRACTOR_FAILED"])

    def test_segmented_section_failure_is_isolated(self) -> None:
        original = extractor_module._extract_one
        config = AgentConfig(full_context_token_threshold=1, segment_target_tokens=20, segment_overlap_utterances=1)

        def fail_key_points(task_name, *args, **kwargs):
            if task_name == "key_points":
                raise RuntimeError("key point extractor unavailable")
            return original(task_name, *args, **kwargs)

        with patch("pipeline.extractors._extract_one", side_effect=fail_key_points):
            result = AgentRunner(config=config).run(LEGACY_TEXT, source_name="segmented-failure.txt", fake=True)

        self.assertEqual(result.route.route, "segmented")
        self.assertEqual(result.state, AgentState.HUMAN_REVIEW)
        self.assertTrue(result.minutes["todos"])
        self.assertTrue(result.minutes["decisions"])
        self.assertEqual(result.minutes["key_points"], [])
        unresolved = [item for item in result.minutes["quality"]["unresolved"] if item["section"] == "key_points"]
        self.assertEqual(unresolved[0]["issue_codes"], ["EXTRACTOR_FAILED"])

    def test_all_extractor_sections_failed_is_terminal_failed(self) -> None:
        with patch("pipeline.extractors._extract_one", side_effect=RuntimeError("all unavailable")):
            result = AgentRunner().run(LEGACY_TEXT, source_name="all-failure.txt", fake=True)

        self.assertEqual(result.state, AgentState.FAILED)
        self.assertIsNone(result.minutes)
        self.assertIn("EXTRACTION_ALL_SECTIONS_FAILED", {error["code"] for error in result.errors})

    def test_empty_input_fails_before_extract(self) -> None:
        result = AgentRunner().run("   ", source_name="empty.txt", fake=True)

        self.assertEqual(result.state, AgentState.FAILED)
        self.assertIsNone(result.minutes)
        self.assertEqual(result.repair_count, 0)

    def test_runner_uses_segmented_map_only_when_router_selects_it(self) -> None:
        config = AgentConfig(full_context_token_threshold=1, segment_target_tokens=20, segment_overlap_utterances=1)
        result = AgentRunner(config=config).run(LEGACY_TEXT, source_name="segmented.txt", fake=True)

        self.assertEqual(result.route.route, "segmented")
        self.assertEqual(result.state, AgentState.COMPLETE)
        map_stages = [entry["stage"] for entry in result.trace.entries if entry["stage"].startswith("map.")]
        self.assertTrue(map_stages)


class SliceFourCompatibilityTests(unittest.TestCase):
    def test_export_is_pure_and_does_not_change_agent_run(self) -> None:
        result = AgentService().run_text(LEGACY_TEXT, source_name="export.txt", fake=True)
        before_entries = len(result.trace.entries)

        first_json = export_minutes(result.minutes, "json")
        second_json = export_minutes(result.minutes, "json")
        markdown = export_minutes(result.minutes, "markdown")

        self.assertEqual(first_json.content, second_json.content)
        self.assertEqual(first_json.filename, "export.minutes.json")
        self.assertIn(b"## \xe8\xb4\xa8\xe9\x87\x8f\xe8\xaf\xb4\xe6\x98\x8e", markdown.content)
        self.assertEqual(len(result.trace.entries), before_entries)
        self.assertEqual(result.repair_count, 0)

    def test_v2_cli_api_signature_writes_compatible_outputs_and_debug_artifacts(self) -> None:
        with TemporaryDirectory() as temporary_dir:
            minutes, paths, trace = run_pipeline(
                "mock_data/standup_meeting.txt",
                fake=True,
                out_dir=temporary_dir,
                debug_artifacts=True,
            )

            self.assertEqual(minutes["agent"]["state"], "COMPLETE")
            self.assertTrue(paths["json"].exists())
            self.assertTrue(paths["markdown"].exists())
            self.assertTrue(paths["trace"].exists())
            self.assertTrue((paths["debug_dir"] / "01_preprocess.json").exists())
            self.assertTrue((paths["debug_dir"] / "07_final_minutes.md").exists())
            self.assertTrue(any(entry.get("state") == "COMPLETE" for entry in trace.entries))

    def test_v1_baseline_remains_outside_agent_runner(self) -> None:
        with TemporaryDirectory() as temporary_dir:
            minutes, paths, _ = run_v1("mock_data/standup_meeting.txt", fake=True, out_dir=temporary_dir)

            self.assertNotIn("agent", minutes)
            self.assertTrue(paths["json"].exists())

    def test_invalid_utf8_path_becomes_a_traceable_failed_run(self) -> None:
        with TemporaryDirectory() as temporary_dir:
            transcript = Path(temporary_dir) / "invalid.txt"
            transcript.write_bytes(b"\xff\xfe\x00")

            result = AgentService().run_path(transcript, fake=True)

        self.assertEqual(result.state, AgentState.FAILED)
        self.assertIsNone(result.minutes)
        self.assertEqual(result.repair_count, 0)
        self.assertEqual(result.errors[-1]["code"], "INVALID_ENCODING")
        states = [entry["state"] for entry in result.trace.entries if entry["stage"] == "agent.state"]
        self.assertEqual(states, ["INGEST", "FAILED"])

    def test_unresolved_is_exported_in_json_and_markdown(self) -> None:
        result = _BrokenEvidenceRunner(repairer=lambda _: {"patches": []}).run(LEGACY_TEXT, source_name="unresolved.txt", fake=True)

        json_artifact = export_minutes(result.minutes, "json")
        markdown_artifact = export_minutes(result.minutes, "markdown")

        self.assertEqual(result.state, AgentState.HUMAN_REVIEW)
        self.assertIn(b'"unresolved"', json_artifact.content)
        self.assertIn("unresolved [todos/", markdown_artifact.content.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import json
import re
import time
import unittest

from fastapi.testclient import TestClient

from meeting_agent.contracts import AgentRunResult, AgentState
from meeting_agent.service import AgentService, export_minutes
from pipeline.preprocess import canonicalize_transcript_text
from pipeline.trace import TraceRecorder
from web.app import create_app


TRANSCRIPT = """会议：Web 测试
日期：2026-07-06
---
[00:00:01] 王强: 我明天把登录超时修复上到测试环境。
[00:00:12] 李娜: 最后定一下，本周五提测。
"""


class CountingService(AgentService):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def run_text(self, *args, **kwargs):
        self.calls += 1
        return super().run_text(*args, **kwargs)


class FixedResultService:
    def __init__(self, result: AgentRunResult) -> None:
        self.result = result

    def run_text(self, *args, **kwargs) -> AgentRunResult:
        return self.result


class GroundedTranscriptService:
    def __init__(self, minutes: dict, grounded_text: str) -> None:
        self.minutes = minutes
        self.grounded_text = grounded_text

    def run_text(self, *args, **kwargs) -> AgentRunResult:
        return AgentRunResult(
            state=AgentState.COMPLETE,
            minutes=self.minutes,
            trace=TraceRecorder(),
            route=None,
            context_analysis=None,
            repair_count=0,
            errors=[],
            artifacts={"preprocess": {"meta": {"raw_text": self.grounded_text}}},
        )


class ExplodingService:
    def run_text(self, *args, **kwargs) -> AgentRunResult:
        raise RuntimeError("Bearer sk-web-adapter-secret request failed")


def _fixed_result(state: AgentState, minutes: dict | None) -> AgentRunResult:
    trace = TraceRecorder()
    trace.add("agent.state", extra={"state": state.value})
    return AgentRunResult(
        state=state,
        minutes=minutes,
        trace=trace,
        route=None,
        context_analysis=None,
        repair_count=0,
        errors=[{"code": "TEST_FAILURE", "message": "测试终态"}] if state == AgentState.FAILED else [],
        artifacts={},
    )


class WebInputTests(unittest.TestCase):
    def test_home_demo_and_input_rejections(self) -> None:
        app = create_app(max_transcript_chars=20, fake=True)
        with TestClient(app) as client:
            home = client.get("/")
            self.assertEqual(home.status_code, 200)
            self.assertIn('id="transcript"', home.text)
            self.assertIn('id="transcript-file"', home.text)
            self.assertIn("Fake mode（默认）", home.text)
            self.assertIn("MEETING_WEB_FAKE=false", home.text)
            self.assertIn('id="page-loading"', home.text)
            self.assertIn("page-loading-title", home.text)
            js = client.get("/static/app.js").text
            self.assertIn("setLoading", js)
            self.assertIn("textarea.readOnly = active", js)
            self.assertIn("const body = new FormData(form);", js)
            self.assertIn("fileInput.disabled = active", js)

            demo = client.get("/api/demo")
            self.assertEqual(demo.status_code, 200)
            self.assertIn("会议：", demo.json()["text"])

            self.assertEqual(client.post("/runs", data={"transcript": "  "}).status_code, 422)
            self.assertEqual(
                client.post("/runs", files={"file": ("bad.txt", b"\xff\xfe", "text/plain")}).status_code,
                422,
            )
            self.assertEqual(
                client.post("/runs", files={"file": ("bad.md", b"text", "text/plain")}).status_code,
                422,
            )
            self.assertEqual(client.post("/runs", data={"transcript": "x" * 21}).status_code, 413)
            self.assertEqual(client.post("/runs", data={"transcript": "\ufeff" + "x" * 20}).status_code, 202)
            self.assertEqual(
                client.post(
                    "/runs",
                    files={"file": ("bom.txt", ("\ufeff" + "x" * 20).encode("utf-8"), "text/plain")},
                ).status_code,
                202,
            )
            self.assertEqual(
                client.post(
                    "/runs",
                    files={"file": ("bom-only.txt", "\ufeff".encode("utf-8"), "text/plain")},
                ).status_code,
                422,
            )

    def test_export_filename_uses_a_safe_stem(self) -> None:
        minutes = {"meta": {"meeting_id": "../../unsafe meeting?"}}

        artifact = export_minutes(minutes, "json")

        self.assertEqual(artifact.filename, "unsafe_meeting.minutes.json")


class WebRunTests(unittest.TestCase):
    def _wait_for_terminal(self, client: TestClient, run_id: str) -> dict:
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            response = client.get(f"/runs/{run_id}/status")
            self.assertEqual(response.status_code, 200)
            payload = response.json()
            if payload["status"] in {"finished", "failed"}:
                return payload
            time.sleep(0.01)
        self.fail("Web run did not reach a terminal state")

    def test_run_renders_evidence_and_cached_exports(self) -> None:
        service = CountingService()
        app = create_app(service_factory=lambda: service, fake=True)
        with TestClient(app) as client:
            created = client.post("/runs", data={"transcript": TRANSCRIPT})
            self.assertEqual(created.status_code, 202)
            payload = created.json()
            status = self._wait_for_terminal(client, payload["run_id"])
            self.assertEqual(status["terminal_state"], "COMPLETE")
            self.assertIsNone(status["error"])
            self.assertIn("INGEST", status["states"])
            self.assertIn("VALIDATE", status["states"])

            page = client.get(payload["result_url"])
            self.assertEqual(page.status_code, 200)
            self.assertIn("会议转写", page.text)
            self.assertIn("未确认项", page.text)
            self.assertIn("data-start=", page.text)
            self.assertIn("Array.from(rawText)", client.get("/static/app.js").text)

            first_json = client.get(f"/runs/{payload['run_id']}/export/json")
            second_json = client.get(f"/runs/{payload['run_id']}/export/json")
            markdown = client.get(f"/runs/{payload['run_id']}/export/markdown")
            self.assertEqual(first_json.status_code, 200)
            self.assertEqual(first_json.content, second_json.content)
            self.assertEqual(markdown.status_code, 200)
            self.assertIn(b"##", markdown.content)
            self.assertEqual(service.calls, 1)

    def test_upload_uses_same_agent_service(self) -> None:
        service = CountingService()
        app = create_app(service_factory=lambda: service, fake=True)
        with TestClient(app) as client:
            created = client.post(
                "/runs",
                files={"file": ("upload.txt", TRANSCRIPT.encode("utf-8"), "text/plain")},
            )
            self.assertEqual(created.status_code, 202)
            self._wait_for_terminal(client, created.json()["run_id"])
            page = client.get(created.json()["result_url"])
            self.assertIn("upload.txt", page.text)
            self.assertEqual(service.calls, 1)

    def test_human_review_and_failed_pages_are_read_only(self) -> None:
        review_minutes = {
            "meta": {"meeting_id": "review", "title": "人工查看", "date": None},
            "participants": [],
            "key_points": [],
            "todos": [],
            "decisions": [],
            "quality": {
                "warnings": [],
                "unresolved": [
                    {
                        "section": "todos",
                        "item_id": "todos:1",
                        "item": {"task": "整理会议纪要"},
                        "issue_codes": ["EVIDENCE_EMPTY"],
                        "reason": "至少需要一条 evidence",
                    }
                ],
            },
            "agent": {"state": "HUMAN_REVIEW", "route": "full_context", "repair_count": 1, "normalize": {"converted": False}},
        }
        review_app = create_app(
            service_factory=lambda: FixedResultService(_fixed_result(AgentState.HUMAN_REVIEW, review_minutes)),
            fake=True,
        )
        with TestClient(review_app) as client:
            created = client.post("/runs", data={"transcript": TRANSCRIPT})
            self._wait_for_terminal(client, created.json()["run_id"])
            page = client.get(created.json()["result_url"])
            self.assertIn("HUMAN_REVIEW", page.text)
            self.assertIn("未确认项", page.text)
            self.assertIn("整理会议纪要", page.text)
            self.assertIn("缺少可核对的原文依据，系统未自动确认", page.text)
            self.assertIn("技术码：EVIDENCE_EMPTY", page.text)
            self.assertNotIn("data-start=", page.text)

        failed_app = create_app(service_factory=lambda: FixedResultService(_fixed_result(AgentState.FAILED, None)), fake=True)
        with TestClient(failed_app) as client:
            created = client.post("/runs", data={"transcript": TRANSCRIPT})
            self._wait_for_terminal(client, created.json()["run_id"])
            page = client.get(created.json()["result_url"])
            self.assertIn("运行未完成", page.text)
            self.assertIn("TEST_FAILURE", page.text)
            self.assertIn("测试终态", page.text)
            self.assertNotIn('id="transcript"', page.text)
            export = client.get(f"/runs/{created.json()['run_id']}/export/json")
            self.assertEqual(export.status_code, 409)
            self.assertEqual(export.json()["detail"]["code"], "TEST_FAILURE")
            self.assertEqual(export.json()["detail"]["message"], "测试终态")

    def test_failed_agent_result_uses_safe_error_without_adapter_exception(self) -> None:
        failed_result = AgentRunResult(
            state=AgentState.FAILED,
            minutes={"meta": {"meeting_id": "must-not-render"}},
            trace=TraceRecorder(),
            route=None,
            context_analysis=None,
            repair_count=0,
            errors=[{"code": "model error", "message": "Bearer sk-secret-token request failed"}],
            artifacts={},
        )
        app = create_app(service_factory=lambda: FixedResultService(failed_result), fake=True)
        with TestClient(app) as client:
            created = client.post("/runs", data={"transcript": TRANSCRIPT})
            self._wait_for_terminal(client, created.json()["run_id"])
            page = client.get(created.json()["result_url"])
            export = client.get(f"/runs/{created.json()['run_id']}/export/markdown")

        self.assertIn("MODEL_ERROR", page.text)
        self.assertIn("Bearer [redacted]", page.text)
        self.assertNotIn("sk-secret-token", page.text)
        self.assertNotIn("must-not-render", page.text)
        self.assertEqual(export.status_code, 409)
        self.assertEqual(export.json()["detail"]["code"], "MODEL_ERROR")
        self.assertNotIn("sk-secret-token", export.json()["detail"]["message"])

    def test_adapter_failure_uses_the_same_safe_error_for_status_page_and_export(self) -> None:
        app = create_app(service_factory=ExplodingService, fake=True)
        with TestClient(app) as client:
            created = client.post("/runs", data={"transcript": TRANSCRIPT})
            status = self._wait_for_terminal(client, created.json()["run_id"])
            page = client.get(created.json()["result_url"])
            export = client.get(f"/runs/{created.json()['run_id']}/export/json")

        expected_error = {"code": "AGENT_FAILED", "message": "Bearer [redacted] request failed"}
        self.assertEqual(status["terminal_state"], "FAILED")
        self.assertEqual(status["error"], expected_error)
        self.assertNotIn("sk-web-adapter-secret", str(status))
        self.assertIn(expected_error["code"], page.text)
        self.assertIn(expected_error["message"], page.text)
        self.assertNotIn("sk-web-adapter-secret", page.text)
        self.assertEqual(export.status_code, 409)
        self.assertEqual(export.json()["detail"], expected_error)

    def test_canonical_input_keeps_bom_crlf_evidence_offsets_and_duplicate_occurrence(self) -> None:
        supplied_transcript = "\ufeff会议：坐标测试\r\n日期：2026-07-06\r\n---\r\n同一句需要定位。\r\n同一句需要定位。\r\n"
        transcript = canonicalize_transcript_text(supplied_transcript)
        quote = "同一句需要定位"
        second_start = transcript.find(quote, transcript.find(quote) + 1)
        minutes = {
            "meta": {"meeting_id": "duplicate", "title": "重复证据", "date": None},
            "participants": [],
            "key_points": [
                {
                    "point": quote,
                    "evidence": [{"quote": quote, "line_no": 2, "char_start": second_start, "char_end": second_start + len(quote)}],
                }
            ],
            "todos": [],
            "decisions": [],
            "quality": {"warnings": [], "unresolved": []},
            "agent": {"state": "COMPLETE", "route": "full_context", "repair_count": 0},
        }
        app = create_app(service_factory=lambda: FixedResultService(_fixed_result(AgentState.COMPLETE, minutes)), fake=True)
        with TestClient(app) as client:
            created = client.post("/runs", files={"file": ("windows.txt", supplied_transcript.encode("utf-8"), "text/plain")})
            self._wait_for_terminal(client, created.json()["run_id"])
            run = app.state.run_store.get(created.json()["run_id"])
            page = client.get(created.json()["result_url"])
            frontend = client.get("/static/app.js").text

        self.assertEqual(run.transcript, transcript)
        self.assertNotIn("\ufeff", run.transcript)
        self.assertNotIn("\r", run.transcript)
        self.assertEqual(run.transcript[second_start : second_start + len(quote)], quote)
        self.assertIn(f'data-start="{second_start}"', page.text)
        self.assertIn(f'data-end="{second_start + len(quote)}"', page.text)
        self.assertIn('id="raw-transcript"', page.text)
        self.assertIn('Array.from(rawText).slice(start, end).join("")', frontend)

    def test_result_page_prefers_normalized_transcript_for_evidence(self) -> None:
        original = "说话人 1 00:01\n你好世界\n"
        grounded = "会议：demo\n日期：未提供\n---\n[00:00:01] 说话人 1: 你好世界\n"
        quote = "你好世界"
        start = grounded.find(quote)
        minutes = {
            "meta": {"meeting_id": "asr", "title": "demo", "date": None},
            "participants": [],
            "key_points": [
                {
                    "point": quote,
                    "evidence": [
                        {
                            "quote": quote,
                            "line_no": 4,
                            "char_start": start,
                            "char_end": start + len(quote),
                        }
                    ],
                }
            ],
            "todos": [],
            "decisions": [],
            "quality": {"warnings": [], "unresolved": []},
            "agent": {
                "state": "COMPLETE",
                "route": "full_context",
                "repair_count": 0,
                "normalize": {"converted": True, "format": "asr_diarization_lines"},
            },
        }
        app = create_app(
            service_factory=lambda: GroundedTranscriptService(minutes, grounded),
            fake=True,
        )
        with TestClient(app) as client:
            created = client.post("/runs", data={"transcript": original})
            self._wait_for_terminal(client, created.json()["run_id"])
            page = client.get(created.json()["result_url"])

        self.assertIn("规范化转写", page.text)
        self.assertIn("ASR 已规则规范化", page.text)
        self.assertIn(f'data-start="{start}"', page.text)
        match = re.search(r'id="raw-transcript"[^>]*>\s*(.*?)\s*</script>', page.text, re.S)
        self.assertIsNotNone(match)
        assert match is not None
        self.assertEqual(json.loads(match.group(1)), grounded)
        self.assertNotEqual(json.loads(match.group(1)), original)


if __name__ == "__main__":
    unittest.main()

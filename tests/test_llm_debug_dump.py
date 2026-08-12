from __future__ import annotations

import json
import os
import stat
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from pipeline import llm as llm_mod
from pipeline.trace import TraceRecorder


SECRET_PROMPT = "会议机密：客户Acme合同，API_KEY=sk-live-SECRETVALUE999，电话13800138000，项目代号Phoenix-42"
SECRET_REPLY = '{"point":"把API_KEY=sk-live-SECRETVALUE999写进纪要"}'


class LlmDebugDumpTests(unittest.TestCase):
    def test_debug_dump_disabled_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"LLM_DEBUG_DIR": tmp}, clear=False):
                os.environ.pop("LLM_DEBUG_DUMP", None)
                llm_mod._write_llm_debug_dump(
                    stage="test",
                    model="m",
                    model_tier="small",
                    attempt=1,
                    messages=[{"role": "user", "content": SECRET_PROMPT}],
                    raw_content=SECRET_REPLY,
                    response_message={"content": SECRET_REPLY, "reasoning_details": {"thought": SECRET_PROMPT}},
                    error=ValueError("boom api_key=sk-live-SECRETVALUE999"),
                )
            self.assertEqual(list(Path(tmp).glob("*.json")), [])

    def test_debug_dump_is_hash_only_and_mode_0600(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"LLM_DEBUG_DUMP": "1", "LLM_DEBUG_DIR": tmp, "LLM_DEBUG_TTL_HOURS": "24"}):
                llm_mod._write_llm_debug_dump(
                    stage="test",
                    model="m",
                    model_tier="small",
                    attempt=1,
                    messages=[{"role": "user", "content": SECRET_PROMPT}],
                    raw_content=SECRET_REPLY,
                    response_message={
                        "role": "assistant",
                        "content": SECRET_REPLY,
                        "reasoning_details": {"thought": SECRET_PROMPT},
                    },
                    error=ValueError("failed api_key=sk-live-SECRETVALUE999"),
                )
                files = list(Path(tmp).glob("*.json"))
                self.assertEqual(len(files), 1)
                mode = stat.S_IMODE(files[0].stat().st_mode)
                self.assertEqual(mode, 0o600)
                payload = json.loads(files[0].read_text(encoding="utf-8"))
                blob = json.dumps(payload, ensure_ascii=False)
                self.assertNotIn("Acme合同", blob)
                self.assertNotIn("sk-live-SECRETVALUE999", blob)
                self.assertNotIn("13800138000", blob)
                self.assertNotIn("Phoenix-42", blob)
                self.assertNotIn("thought", blob)
                self.assertEqual(payload["redaction"], "hash_only")
                self.assertEqual(payload["messages"][0]["chars"], len(SECRET_PROMPT))
                self.assertIn("sha256", payload["messages"][0])
                self.assertEqual(payload["raw_content"]["chars"], len(SECRET_REPLY))
                self.assertTrue(payload["response_message"]["has_reasoning_details"])
                # dump error text is scrubbed; prefer type + digest fields in traces
                self.assertIn("error_type", payload)

    def test_ttl_expires_without_waiting_for_next_write_failure_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stale = Path(tmp) / "old.json"
            stale.write_text("{}", encoding="utf-8")
            old = time.time() - 48 * 3600
            os.utime(stale, (old, old))
            with mock.patch.dict(os.environ, {"LLM_DEBUG_DIR": tmp, "LLM_DEBUG_TTL_HOURS": "24"}):
                removed = llm_mod.expire_llm_debug_dumps(Path(tmp))
            self.assertEqual(removed, 1)
            self.assertFalse(stale.exists())


class TraceMinimizationTests(unittest.TestCase):
    def test_llm_trace_keeps_hash_not_body(self) -> None:
        trace = TraceRecorder()
        trace.add(
            "map.todos",
            kind="llm",
            model_tier="small",
            input_value=SECRET_PROMPT,
            output_value=SECRET_REPLY,
            fake=False,
            extra={
                "model": "demo",
                "response_message": {"content": SECRET_REPLY, "reasoning_details": {"x": 1}},
                "raw_content": SECRET_REPLY,
                "error": "项目代号Phoenix-42 电话13800138000 api_key=sk-live-SECRETVALUE999",
                "error_type": "ValueError",
            },
        )
        entry = trace.entries[0]
        blob = json.dumps(entry, ensure_ascii=False)
        self.assertNotIn("Acme合同", blob)
        self.assertNotIn("sk-live-SECRETVALUE999", blob)
        self.assertNotIn("13800138000", blob)
        self.assertNotIn("Phoenix-42", blob)
        self.assertNotIn(SECRET_REPLY, blob)
        self.assertIn("input_sha256", entry)
        self.assertIn("output_sha256", entry)
        self.assertIn("response_meta", entry)
        self.assertNotIn("response_message", entry)
        self.assertNotIn("raw_content", entry)
        self.assertEqual(entry.get("error_type"), "ValueError")
        self.assertIn("error_chars", entry)
        self.assertIn("error_sha256", entry)
        self.assertNotIn("error", entry)

    def test_non_llm_failure_extra_digests_free_text(self) -> None:
        trace = TraceRecorder()
        trace.add(
            "agent.extract_failure",
            kind="stage",
            fake=True,
            extra={
                "code": "EXTRACTOR_FAILED",
                "message": "无法解析片段：客户Acme合同 电话13800138000 项目代号Phoenix-42",
                "reason": "原文含敏感业务细节",
                "evidence": [{"quote": "客户Acme合同"}],
            },
        )
        entry = trace.entries[0]
        blob = json.dumps(entry, ensure_ascii=False)
        self.assertNotIn("Acme合同", blob)
        self.assertNotIn("13800138000", blob)
        self.assertNotIn("Phoenix-42", blob)
        self.assertEqual(entry.get("code"), "EXTRACTOR_FAILED")
        self.assertIn("message_sha256", entry)
        self.assertIn("reason_sha256", entry)
        self.assertIn("evidence_sha256", entry)

    def test_default_deny_unknown_short_and_nested_strings(self) -> None:
        trace = TraceRecorder()
        trace.add(
            "agent.state",
            kind="stage",
            fake=True,
            extra={
                "state": "FAILED",
                "route": "full_context",
                "unknown_short": "客户Acme机密",
                "customer_status": "客户Acme机密预算42万",
                "private_type": "客户Acme机密预算42万",
                "person_code": "客户Acme机密预算42万",
                "nested": {
                    "client": "Acme客户",
                    "note": "机密预算42万",
                    "error_type": "ValueError",
                },
            },
        )
        entry = trace.entries[0]
        blob = json.dumps(entry, ensure_ascii=False)
        self.assertNotIn("客户Acme机密", blob)
        self.assertNotIn("Acme客户", blob)
        self.assertNotIn("机密预算42万", blob)
        self.assertNotIn("客户Acme机密预算42万", blob)
        self.assertEqual(entry.get("state"), "FAILED")
        self.assertEqual(entry.get("route"), "full_context")
        self.assertIn("unknown_short_sha256", entry)
        self.assertIn("unknown_short_chars", entry)
        self.assertIn("customer_status_sha256", entry)
        self.assertIn("private_type_sha256", entry)
        self.assertIn("person_code_sha256", entry)
        self.assertNotIn("customer_status", entry)
        self.assertNotIn("private_type", entry)
        self.assertNotIn("person_code", entry)
        nested = entry.get("nested") or {}
        self.assertEqual(nested.get("error_type"), "ValueError")
        self.assertIn("client_sha256", nested)
        self.assertIn("note_sha256", nested)
        self.assertNotIn("client", nested)
        self.assertNotIn("note", nested)
        self.assertNotIn("unknown_short", entry)


if __name__ == "__main__":
    unittest.main()

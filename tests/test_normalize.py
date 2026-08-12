from __future__ import annotations

import unittest
from pathlib import Path

from meeting_agent.context import parse_transcript
from meeting_agent.normalize import detect_format, normalize_transcript
from meeting_agent.runner import AgentRunner


ROOT = Path(__file__).resolve().parents[1]
ASR_SNIPPET = (ROOT / "fixtures" / "asr_snippet_inline.txt").read_text(encoding="utf-8")


class NormalizeTranscriptTests(unittest.TestCase):
    def test_mock_standup_is_canonical_and_unchanged(self) -> None:
        raw = (ROOT / "mock_data" / "standup_meeting.txt").read_text(encoding="utf-8")
        result = normalize_transcript(raw, source_name="standup_meeting.txt")

        self.assertEqual(result.format, "canonical")
        self.assertFalse(result.converted)
        self.assertEqual(result.text.replace("\r\n", "\n"), raw.replace("\r\n", "\n").lstrip("\ufeff"))

    def test_mock_brainstorm_stays_canonical_without_speaker_labels(self) -> None:
        raw = (ROOT / "mock_data" / "brainstorm_meeting.txt").read_text(encoding="utf-8")
        self.assertEqual(detect_format(raw), "canonical")
        result = normalize_transcript(raw, source_name="brainstorm_meeting.txt")
        self.assertFalse(result.converted)
        self.assertEqual(result.text, raw.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n"))

    def test_asr_snippet_converts_without_rewriting_body(self) -> None:
        result = normalize_transcript(ASR_SNIPPET, source_name="sample_alpha.txt")
        self.assertEqual(result.format, "asr_diarization_lines")
        self.assertTrue(result.converted)
        self.assertIn("[00:00:52] 说话人 1: 测试信号，Alpha 组听得到吗？", result.text)
        self.assertIn("[00:00:59] 测试员甲: 听得到，请继续。", result.text)
        self.assertIn("会议：sample alpha", result.text)
        self.assertIn("日期：未提供", result.text)

        parsed = parse_transcript(result.text, source_name="sample_alpha.txt")
        self.assertTrue(parsed.meta["has_speaker_labels"])
        self.assertEqual(parsed.meta["date_status"], "missing")
        self.assertEqual(parsed.utterances[0]["speaker_label"], "说话人 1")
        self.assertEqual(parsed.utterances[0]["text"], "测试信号，Alpha 组听得到吗？")
        self.assertNotEqual(parsed.utterances[0]["text"], "说话人 1 00:52")

        source_map = result.extras.get("source_map") or {}
        self.assertEqual(source_map.get("version"), 1)
        self.assertTrue(source_map.get("canonical_to_original"))
        self.assertTrue(source_map.get("original_to_canonical"))

    def test_fixture_asr_file_gains_speaker_labels(self) -> None:
        raw = (ROOT / "fixtures" / "asr_diarization_snippet.txt").read_text(encoding="utf-8")
        before = parse_transcript(raw, source_name="asr_diarization_snippet.txt")
        self.assertFalse(before.meta["has_speaker_labels"])

        result = normalize_transcript(raw, source_name="asr_diarization_snippet.txt")
        self.assertEqual(result.format, "asr_diarization_lines")
        self.assertTrue(result.converted)
        self.assertTrue(result.text.startswith("会议：00-04 产品同步样例会"))
        self.assertIn("[00:00:00] 发言人 1: 刚才掉线了，抱歉。", result.text)
        after = parse_transcript(result.text, source_name="asr_diarization_snippet.txt")
        self.assertTrue(after.meta["has_speaker_labels"])
        labeled = [u for u in after.utterances if u.get("speaker_label")]
        self.assertGreaterEqual(len(labeled), 3)
        self.assertFalse(
            any(u["text"].startswith("说话人 ") or u["text"].startswith("发言人 ") for u in after.utterances[:20])
        )

    def test_optional_local_conference_files(self) -> None:
        """Skip when real data/ transcripts are absent (CI / clean clones)."""

        data_dir = ROOT / "data"
        for name in ("conference1.txt", "conference2.txt"):
            path = data_dir / name
            if not path.exists():
                self.skipTest(f"local {name} not present")
            raw = path.read_text(encoding="utf-8")
            result = normalize_transcript(raw, source_name=name)
            self.assertEqual(result.format, "asr_diarization_lines")
            self.assertTrue(result.converted)
            after = parse_transcript(result.text, source_name=name)
            self.assertTrue(after.meta["has_speaker_labels"])

    def test_runner_exposes_normalize_audit(self) -> None:
        result = AgentRunner().run(ASR_SNIPPET, source_name="sample_alpha.txt", fake=True)
        self.assertIsNotNone(result.minutes)
        assert result.minutes is not None
        normalize = result.minutes["agent"]["normalize"]
        self.assertEqual(normalize["format"], "asr_diarization_lines")
        self.assertTrue(normalize["converted"])
        self.assertIn("claims", result.minutes)
        self.assertIn("narrative", result.minutes)
        self.assertEqual(result.minutes["quality"]["review_status"], "draft")
        trace_formats = [
            entry["format"]
            for entry in result.trace.entries
            if entry.get("stage") == "agent.normalize"
        ]
        self.assertEqual(trace_formats, ["asr_diarization_lines"])
        self.assertEqual(result.artifacts["normalize"]["converted"], True)

    def test_plain_unlabeled_warns_without_conversion(self) -> None:
        text = "今天随便聊聊项目进度。\n没有明确待办。"
        result = normalize_transcript(text, source_name="notes.txt")
        self.assertEqual(result.format, "plain_unlabeled")
        self.assertFalse(result.converted)
        self.assertTrue(result.warnings)
        self.assertEqual(result.text, text)


if __name__ == "__main__":
    unittest.main()

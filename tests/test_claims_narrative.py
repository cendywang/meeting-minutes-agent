from __future__ import annotations

import json
import unittest
from pathlib import Path

from meeting_agent.claims import claims_from_legacy_minutes, validate_claim_ids_against_confirmed
from meeting_agent.compat import legacy_sections_from_claims
from meeting_agent.narrative import build_narrative_minutes, render_narrative_markdown, validate_narrative_claim_refs
from meeting_agent.offline_narrative import enrich_minutes_with_claims
from meeting_agent.synthesis import synthesize_claims


ROOT = Path(__file__).resolve().parents[1]


class GroundedClaimsNarrativeTests(unittest.TestCase):
    def test_reference_packs_load_and_self_audit(self) -> None:
        for name in ("conference2.compare.json", "conference3.compare.json"):
            payload = json.loads((ROOT / "evals" / "reference_packs" / name).read_text(encoding="utf-8"))
            self.assertTrue(payload["items"])
            statuses = {item["reference_status"] for item in payload["items"]}
            self.assertTrue(statuses & {"supported", "unsupported", "ambiguous", "inference"})

        c3 = json.loads((ROOT / "evals" / "reference_packs" / "conference3.compare.json").read_text(encoding="utf-8"))
        proposal = next(item for item in c3["items"] if item["id"] == "RS-001")
        decision = next(item for item in c3["items"] if item["id"] == "RS-002")
        self.assertEqual(proposal["error_type"], "proposal_as_decision")
        self.assertIsNone(decision["error_type"])

    def test_claims_synthesis_narrative_roundtrip(self) -> None:
        minutes = {
            "meta": {"meeting_id": "demo", "title": "Alpha 样例筹备会", "date": "2026-08-01"},
            "participants": [{"name": "Pat", "role": None, "aliases": []}],
            "key_points": [
                {
                    "point": "主会场已确认样例酒店 A",
                    "evidence": [{"quote": "主会场已确认样例酒店 A", "line_no": 10}],
                }
            ],
            "proposals": [
                {
                    "conclusion": "建议把休息区改成短社交环节",
                    "status": "proposed",
                    "evidence": [{"quote": "建议把休息区改成短社交环节", "line_no": 25}],
                }
            ],
            "todos": [
                {
                    "task": "补充候选讲者名单",
                    "assignee": "Pat",
                    "due_date": None,
                    "due_raw": "本周",
                    "evidence": [{"quote": "全员同步补充候选讲者名单", "line_no": 20}],
                }
            ],
            "decisions": [
                {
                    "conclusion": "样例晚宴只保留抽奖与赞助短讲",
                    "superseded": [],
                    "evidence": [{"quote": "样例晚宴只保留抽奖与赞助短讲", "line_no": 30}],
                }
            ],
            "quality": {"warnings": [], "unresolved": []},
            "agent": {"state": "COMPLETE"},
        }
        claims = claims_from_legacy_minutes(minutes)
        self.assertEqual(len(claims), 4)
        self.assertTrue(any(c["type"] == "proposal" for c in claims))
        synthesis = synthesize_claims(claims)
        narrative = build_narrative_minutes(
            meta=minutes["meta"],
            claims=synthesis["claims"],
            topics=synthesis["topics"],
            profile="project_standup",
        )
        self.assertEqual(narrative["profile"], "project_standup")
        self.assertFalse(validate_narrative_claim_refs(narrative, [c for c in synthesis["claims"] if c["supported"] == "confirmed"]))
        md = render_narrative_markdown(narrative, meta=minutes["meta"])
        self.assertIn("执行摘要", md)
        self.assertIn("【决策】", md)
        self.assertIn("【提议】", md)

        enriched = enrich_minutes_with_claims(minutes, profile="project_standup")
        self.assertEqual(enriched["quality"]["run_status"], "ok")
        self.assertEqual(enriched["quality"]["quality_status"], "passed")
        self.assertEqual(enriched["quality"]["review_status"], "draft")
        self.assertTrue(enriched["claims"]["confirmed"])

        legacy = legacy_sections_from_claims(enriched["claims"]["all"], participants=minutes["participants"])
        self.assertEqual(len(legacy["decisions"]), 1)
        self.assertEqual(len(legacy["todos"]), 1)

    def test_narrative_rejects_non_confirmed_refs(self) -> None:
        confirmed = [{"claim_id": "C1", "type": "progress", "text": "x", "supported": "confirmed", "evidence": []}]
        bad = validate_claim_ids_against_confirmed(["C9"], confirmed)
        self.assertEqual(bad, ["C9"])


if __name__ == "__main__":
    unittest.main()

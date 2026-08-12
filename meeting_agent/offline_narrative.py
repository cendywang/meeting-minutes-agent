"""Offline NarrativeMinutes builder over Agent/pipeline minutes JSON."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .claims import claims_from_legacy_minutes, partition_claims
from .narrative import MeetingProfile, build_narrative_minutes, render_narrative_markdown
from .synthesis import synthesize_claims


def enrich_minutes_with_claims(
    minutes: dict[str, Any],
    *,
    profile: MeetingProfile = "project_standup",
    include_inferences: bool = False,
) -> dict[str, Any]:
    """Attach grounded claims, synthesis, narrative, and status triad to minutes."""

    enriched = dict(minutes)
    claims = claims_from_legacy_minutes(minutes)
    synthesis = synthesize_claims(claims)
    claims = synthesis["claims"]
    confirmed, unresolved_claims, inferences = partition_claims(claims)
    narrative = build_narrative_minutes(
        meta=minutes.get("meta") or {},
        claims=claims,
        topics=synthesis["topics"],
        profile=profile,
        include_inferences=include_inferences,
    )

    quality = dict(enriched.get("quality") or {})
    run_status = "ok"
    agent_state = ((enriched.get("agent") or {}).get("state") or "").upper()
    if agent_state == "FAILED":
        run_status = "failed"
    quality_status = "needs_review" if (quality.get("unresolved") or unresolved_claims) else "passed"
    if run_status == "failed":
        quality_status = "failed"
    quality.update(
        {
            "run_status": run_status,
            "quality_status": quality_status,
            "review_status": "draft",
        }
    )
    enriched["quality"] = quality
    enriched["claims"] = {
        "all": claims,
        "confirmed": confirmed,
        "unresolved": unresolved_claims,
        "inferences": inferences,
    }
    enriched["synthesis"] = {
        "topics": synthesis["topics"],
        "conflicts": synthesis["conflicts"],
        "timeline": synthesis["timeline"],
    }
    enriched["narrative"] = narrative
    enriched["narrative_markdown"] = render_narrative_markdown(narrative, meta=minutes.get("meta") or {})
    return enriched


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="从已有 minutes JSON 离线生成 NarrativeMinutes")
    parser.add_argument("minutes_json", type=Path, help="输入 *.minutes.json")
    parser.add_argument("--profile", default="project_standup", choices=("project_standup", "requirements_clarification", "partnership_exploration"))
    parser.add_argument("--include-inferences", action="store_true")
    parser.add_argument("--out", type=Path, default=None, help="输出目录，默认与输入同目录")
    args = parser.parse_args(argv)

    minutes = json.loads(args.minutes_json.read_text(encoding="utf-8"))
    enriched = enrich_minutes_with_claims(
        minutes,
        profile=args.profile,
        include_inferences=args.include_inferences,
    )
    out_dir = args.out or args.minutes_json.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    meeting_id = (minutes.get("meta") or {}).get("meeting_id") or args.minutes_json.stem
    json_path = out_dir / f"{meeting_id}.narrative.json"
    md_path = out_dir / f"{meeting_id}.narrative.md"
    json_path.write_text(json.dumps(enriched.get("narrative"), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(enriched["narrative_markdown"], encoding="utf-8")
    full_path = out_dir / f"{meeting_id}.minutes.v2.json"
    full_path.write_text(json.dumps(enriched, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"narrative json: {json_path}")
    print(f"narrative md:   {md_path}")
    print(f"enriched:       {full_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

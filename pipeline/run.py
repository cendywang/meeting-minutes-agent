from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from .assemble import assemble_minutes, write_outputs
from .debug_artifacts import DebugArtifacts
from .extractors import extract_all
from .preprocess import preprocess
from .reconcile import reconcile
from .roster import build_roster
from .trace import TraceRecorder, stage_timer
from .validate import validate_minutes


def run_pipeline(
    transcript_path: str | Path,
    *,
    fake: bool = False,
    out_dir: str | Path = "out",
    llm_reduce: bool = False,
    write: bool = True,
    debug_artifacts: bool = False,
) -> tuple[dict[str, Any], dict[str, Path], TraceRecorder]:
    trace = TraceRecorder()
    debug: DebugArtifacts | None = None

    with stage_timer(trace, "preprocess", fake=fake):
        meta, segments, utterances = preprocess(transcript_path)
    if debug_artifacts:
        debug = DebugArtifacts(out_dir, meta["meeting_id"])
        debug.write(
            "01_preprocess.json",
            {
                "meta": meta,
                "segments": segments,
                "utterances": utterances,
            },
        )
    trace.add(
        "routing",
        fake=fake,
        extra={
            "segment_count": len(segments),
            "degraded_to_single_segment": len(segments) == 1,
            "has_speaker_labels": meta["has_speaker_labels"],
        },
    )

    with stage_timer(trace, "roster_total", fake=fake):
        participants, roster_warnings = build_roster(utterances, meta, fake=fake, trace=trace)
    if debug:
        debug.write(
            "02_roster.json",
            {
                "participants": participants,
                "warnings": roster_warnings,
            },
        )

    with stage_timer(trace, "map_total", fake=fake):
        todo_candidates, decision_candidates, key_point_candidates = extract_all(segments, fake=fake, trace=trace)
    if debug:
        debug.write(
            "03_map_candidates.json",
            {
                "todos": todo_candidates,
                "decisions": decision_candidates,
                "key_points": key_point_candidates,
            },
        )

    with stage_timer(trace, "reconcile_total", fake=fake):
        todos, decisions, key_points, reduce_warnings = reconcile(
            meta,
            participants,
            todo_candidates,
            decision_candidates,
            key_point_candidates,
            utterances,
            fake=fake,
            llm_reduce=llm_reduce,
            trace=trace,
        )
    if debug:
        debug.write(
            "04_reduce_reconcile.json",
            {
                "todos": todos,
                "decisions": decisions,
                "key_points": key_points,
                "warnings": reduce_warnings,
            },
        )

    warnings = [*roster_warnings, *reduce_warnings]
    with stage_timer(trace, "assemble_validate", fake=fake):
        assembled = assemble_minutes(meta, participants, key_points, todos, decisions, warnings)
        if debug:
            debug.write("05_assembled_pre_validate.json", assembled)
        minutes = validate_minutes(assembled, utterances, fake=fake)
    if debug:
        debug.write("06_final_minutes.json", minutes)
        debug.write_markdown("07_final_minutes.md", minutes)

    paths: dict[str, Path] = {}
    if write:
        paths = write_outputs(minutes, out_dir, trace)
        if debug:
            paths["debug_dir"] = debug.dir
            debug.write_trace(trace)
    return minutes, paths, trace


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="运行会议纪要提取 V2 管道")
    parser.add_argument("transcript", help="转写文本路径")
    parser.add_argument("--fake", action="store_true", help="使用规则 fake LLM")
    parser.add_argument("--out", default="out", help="输出目录")
    parser.add_argument("--llm-reduce", choices=("on", "off"), default="off", help="真实模式是否启用 LLM Reduce")
    parser.add_argument("--debug-artifacts", action="store_true", help="额外落盘每个阶段的中间产物")
    args = parser.parse_args(argv)

    minutes, paths, _ = run_pipeline(
        args.transcript,
        fake=args.fake,
        out_dir=args.out,
        llm_reduce=args.llm_reduce == "on",
        write=True,
        debug_artifacts=args.debug_artifacts,
    )
    print(f"已生成：{paths['json']}")
    print(f"已生成：{paths['markdown']}")
    print(f"已生成：{paths['trace']}")
    if paths.get("debug_dir"):
        print(f"已生成阶段产物目录：{paths['debug_dir']}")
    print(f"待办 {len(minutes['todos'])} 条，决策 {len(minutes['decisions'])} 条，要点 {len(minutes['key_points'])} 条")
    return 0


if __name__ == "__main__":
    sys.exit(main())

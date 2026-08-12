from __future__ import annotations

import argparse
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from pipeline.common import read_json
from pipeline.run import run_pipeline
from pipeline.v1_baseline import run_v1

from .align import evaluate_minutes
from .traps import evaluate_traps


CASES = ("standup_meeting", "review_meeting", "brainstorm_meeting")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="运行会议纪要 PoC 评测")
    parser.add_argument("--all", action="store_true", help="运行全部 mock 场景")
    parser.add_argument("--case", choices=CASES, help="运行单个场景")
    parser.add_argument("--fake", action="store_true", help="使用 fake LLM")
    parser.add_argument("--compare-v1", action="store_true", help="同时运行 V1 baseline")
    parser.add_argument("--out", default="out/eval", help="评测产物输出目录")
    parser.add_argument("--llm-reduce", choices=("on", "off"), default="off", help="V2 是否启用 LLM Reduce，默认 off")
    parser.add_argument("--sentinel", action="store_true", help="运行防过拟合哨兵：改名副本 + fake V2 稳定性检查")
    parser.add_argument("--debug-artifacts", action="store_true", help="评测时为 V2 额外落盘阶段中间产物")
    parser.add_argument(
        "--write-tracked-report",
        action="store_true",
        help="额外覆盖 tracked 的 evals/REPORT.md；默认只写入 --out 目录",
    )
    args = parser.parse_args(argv)

    case_ids = list(CASES) if args.all or not args.case else [args.case]
    result = run_eval(
        case_ids,
        fake=args.fake,
        compare_v1=args.compare_v1,
        out_dir=Path(args.out),
        llm_reduce=args.llm_reduce == "on",
        sentinel=args.sentinel,
        debug_artifacts=args.debug_artifacts,
    )
    report_text = render_report(result, fake=args.fake, compare_v1=args.compare_v1)
    out_report = Path(args.out) / "REPORT.md"
    out_report.parent.mkdir(parents=True, exist_ok=True)
    out_report.write_text(report_text, encoding="utf-8")
    print(f"评测报告已生成：{out_report}")
    if args.write_tracked_report:
        tracked = Path("evals") / "REPORT.md"
        tracked.write_text(report_text, encoding="utf-8")
        print(f"同步 tracked 报告：{tracked}")
    print(_summary_line(result, compare_v1=args.compare_v1))
    # Soft gate: structural failures already raise; trap/metric thresholds can be extended later.
    return 0


def run_eval(
    case_ids: list[str],
    *,
    fake: bool,
    compare_v1: bool,
    out_dir: Path,
    llm_reduce: bool,
    sentinel: bool = False,
    debug_artifacts: bool = False,
) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    trap_rows: list[dict[str, Any]] = []
    cost_rows: list[dict[str, Any]] = []

    for case_id in case_ids:
        print(f"[eval] start {case_id} V2", flush=True)
        transcript = Path("mock_data") / f"{case_id}.txt"
        golden = read_json(Path("mock_data") / f"{case_id}.golden.json")

        v2_minutes, _, v2_trace = run_pipeline(
            transcript,
            fake=fake,
            out_dir=out_dir / "v2",
            llm_reduce=llm_reduce and not fake,
            write=True,
            debug_artifacts=debug_artifacts,
        )
        print(f"[eval] done  {case_id} V2", flush=True)
        rows.append({"case": case_id, "mode": "V2", "metrics": evaluate_minutes(v2_minutes, golden)})
        for trap in evaluate_traps(case_id, v2_minutes):
            trap_rows.append({"case": case_id, "mode": "V2", **trap})
        cost_rows.append({"case": case_id, "mode": "V2", **_cost(v2_trace.entries)})

        if compare_v1:
            print(f"[eval] start {case_id} V1", flush=True)
            v1_minutes, _, v1_trace = run_v1(transcript, fake=fake, out_dir=out_dir / "v1", write=True)
            print(f"[eval] done  {case_id} V1", flush=True)
            rows.append({"case": case_id, "mode": "V1", "metrics": evaluate_minutes(v1_minutes, golden)})
            for trap in evaluate_traps(case_id, v1_minutes):
                trap_rows.append({"case": case_id, "mode": "V1", **trap})
            cost_rows.append({"case": case_id, "mode": "V1", **_cost(v1_trace.entries)})

    result = {"metrics": rows, "traps": trap_rows, "costs": cost_rows}
    if sentinel:
        result["sentinel"] = run_sentinel(case_ids, result, out_dir)
    return result


def run_sentinel(case_ids: list[str], baseline_result: dict[str, Any], out_dir: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    input_dir = out_dir / "sentinel_inputs"
    input_dir.mkdir(parents=True, exist_ok=True)
    for idx, case_id in enumerate(case_ids, start=1):
        source = Path("mock_data") / f"{case_id}.txt"
        target = input_dir / f"renamed_case_{idx}.txt"
        shutil.copyfile(source, target)
        golden = read_json(Path("mock_data") / f"{case_id}.golden.json")
        print(f"[sentinel] start {case_id} as {target.name}", flush=True)
        minutes, _, _ = run_pipeline(target, fake=True, out_dir=out_dir / "sentinel_v2", llm_reduce=False, write=True)
        metrics = evaluate_minutes(minutes, golden)
        traps = evaluate_traps(case_id, minutes)
        base_metrics = _metric_lookup(baseline_result["metrics"], case_id, "V2")
        base_traps = [row for row in baseline_result["traps"] if row["case"] == case_id and row["mode"] == "V2"]
        trap_delta = sum(1 for t in traps if t["ok"]) - sum(1 for t in base_traps if t["ok"])
        todo_f1_delta = metrics.get("todo_f1", 0.0) - base_metrics.get("todo_f1", 0.0)
        warn = trap_delta < 0 or abs(todo_f1_delta) > 0.25
        rows.append(
            {
                "case": case_id,
                "renamed_id": target.stem,
                "trap_ok": sum(1 for t in traps if t["ok"]),
                "trap_total": len(traps),
                "trap_delta": trap_delta,
                "todo_f1_delta": todo_f1_delta,
                "warning": warn,
            }
        )
        print(f"[sentinel] done  {case_id}: trap_delta={trap_delta}, todo_f1_delta={todo_f1_delta:.2f}", flush=True)
    return rows


def render_report(result: dict[str, Any], *, fake: bool, compare_v1: bool) -> str:
    lines: list[str] = [
        "# 会议纪要提取系统 PoC 评测报告",
        "",
        f"- 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- 模式：{'fake 规则桩' if fake else '真实 LLM'}",
        f"- 对比 V1：{'是' if compare_v1 else '否'}",
        "",
        "## 场景 × 指标总表",
        "",
        "| 场景 | 模式 | todo_F1 | assignee_acc | due_acc | decision_recall | decision_final_acc | participant_F1 | role_acc | keypoint_coverage | noise_rate |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in sorted(result["metrics"], key=lambda item: (item["case"], item["mode"])):
        m = row["metrics"]
        lines.append(
            "| {case} | {mode} | {todo_f1} | {assignee_acc} | {due_acc} | {decision_recall} | "
            "{decision_final_acc} | {participant_f1} | {role_acc} | {keypoint_coverage} | {noise_rate} |".format(
                case=row["case"],
                mode=row["mode"],
                todo_f1=_fmt(m.get("todo_f1")),
                assignee_acc=_fmt(m.get("assignee_acc")),
                due_acc=_fmt(m.get("due_acc")),
                decision_recall=_fmt(m.get("decision_recall")),
                decision_final_acc=_fmt(m.get("decision_final_acc")),
                participant_f1=_fmt(m.get("participant_f1")),
                role_acc=_fmt(m.get("role_acc")),
                keypoint_coverage=_fmt(m.get("keypoint_coverage")),
                noise_rate=_fmt(m.get("noise_rate")),
            )
        )

    lines.extend(
        [
            "",
            "## Trap 打勾表",
            "",
            "| 场景 | Trap | V1 | V2 | 备注 |",
            "|---|---|---:|---:|---|",
        ]
    )
    for case in CASES:
        trap_ids = sorted({row["trap_id"] for row in result["traps"] if row["case"] == case})
        for trap_id in trap_ids:
            v1 = _trap_lookup(result["traps"], case, trap_id, "V1") if compare_v1 else None
            v2 = _trap_lookup(result["traps"], case, trap_id, "V2")
            note = (v2 or v1 or {}).get("note", "")
            lines.append(f"| {case} | {trap_id} | {_mark(v1)} | {_mark(v2)} | {note} |")

    lines.extend(
        [
            "",
            "## 成本对比",
            "",
            "| 场景 | 模式 | LLM/fake 调用数 | 输入 token 估算 | 输出 token 估算 | 调用耗时 ms |",
            "|---|---|---:|---:|---:|---:|",
        ]
    )
    for row in sorted(result["costs"], key=lambda item: (item["case"], item["mode"])):
        lines.append(
            f"| {row['case']} | {row['mode']} | {row['calls']} | {row['input_tokens']} | {row['output_tokens']} | {row['elapsed_ms']} |"
        )

    if result.get("sentinel"):
        lines.extend(
            [
                "",
                "## 防过拟合哨兵",
                "",
                "| 场景 | 改名 meeting_id | Trap | trap_delta | todo_F1_delta | 告警 |",
                "|---|---|---:|---:|---:|---:|",
            ]
        )
        for row in result["sentinel"]:
            lines.append(
                f"| {row['case']} | {row['renamed_id']} | {row['trap_ok']}/{row['trap_total']} | "
                f"{row['trap_delta']} | {row['todo_f1_delta']:.2f} | {'是' if row['warning'] else '否'} |"
            )

    lines.extend(["", "## 失败分析", ""])
    failures = _failures(result)
    if failures:
        for failure in failures:
            lines.append(f"- {failure}")
    else:
        mode_label = "fake 模式" if fake else "真实模式"
        lines.append(f"- V2 {mode_label}全部 trap 通过；schema/R3 由管道校验保证。")

    if fake:
        lines.extend(
            [
                "",
                "说明：fake 模式用于结构回归，指标只代表规则桩在 mock 数据上的确定性表现，不代表真实 LLM 抽取质量。",
            ]
        )
    lines.append("")
    return "\n".join(lines)


def _cost(entries: list[dict[str, Any]]) -> dict[str, int | float]:
    llm_entries = [entry for entry in entries if entry.get("kind") == "llm"]
    return {
        "calls": len(llm_entries),
        "input_tokens": int(sum(entry.get("input_tokens_est", 0) for entry in llm_entries)),
        "output_tokens": int(sum(entry.get("output_tokens_est", 0) for entry in llm_entries)),
        "elapsed_ms": round(sum(entry.get("elapsed_ms", 0.0) for entry in llm_entries), 3),
    }


def _fmt(value: float | None) -> str:
    return f"{(value or 0.0):.2f}"


def _trap_lookup(rows: list[dict[str, Any]], case: str, trap_id: str, mode: str) -> dict[str, Any] | None:
    for row in rows:
        if row["case"] == case and row["trap_id"] == trap_id and row["mode"] == mode:
            return row
    return None


def _metric_lookup(rows: list[dict[str, Any]], case: str, mode: str) -> dict[str, float]:
    for row in rows:
        if row["case"] == case and row["mode"] == mode:
            return row["metrics"]
    return {}


def _mark(row: dict[str, Any] | None) -> str:
    if row is None:
        return "-"
    return "✓" if row.get("ok") else "✗"


def _failures(result: dict[str, Any]) -> list[str]:
    failures: list[str] = []
    for row in result["traps"]:
        if row["mode"] == "V2" and not row["ok"]:
            failures.append(f"{row['case']} {row['trap_id']} 未通过：{row['note']}")
    return failures


def _summary_line(result: dict[str, Any], *, compare_v1: bool) -> str:
    v2_total = sum(1 for row in result["traps"] if row["mode"] == "V2")
    v2_ok = sum(1 for row in result["traps"] if row["mode"] == "V2" and row["ok"])
    if not compare_v1:
        return f"V2 trap：{v2_ok}/{v2_total}"
    v1_total = sum(1 for row in result["traps"] if row["mode"] == "V1")
    v1_ok = sum(1 for row in result["traps"] if row["mode"] == "V1" and row["ok"])
    return f"V1 trap：{v1_ok}/{v1_total}；V2 trap：{v2_ok}/{v2_total}"


if __name__ == "__main__":
    sys.exit(main())

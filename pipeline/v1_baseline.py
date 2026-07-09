from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Any

from .assemble import write_outputs
from .common import clip_quote, is_noise, safe_evidence
from .extractors import extract_all
from .llm import llm_call
from .preprocess import preprocess
from .trace import TraceRecorder


def run_v1(
    transcript_path: str | Path,
    *,
    fake: bool = False,
    out_dir: str | Path = "out/v1",
    write: bool = True,
) -> tuple[dict[str, Any], dict[str, Path], TraceRecorder]:
    trace = TraceRecorder()
    meta, segments, utterances = preprocess(transcript_path)
    start = time.perf_counter()

    if fake:
        minutes = _fake_v1(meta, segments, utterances)
        trace.add(
            "v1.single_call",
            kind="llm",
            model_tier="large",
            input_value=utterances,
            output_value=minutes,
            elapsed_ms=(time.perf_counter() - start) * 1000,
            fake=True,
        )
    else:
        minutes = _real_v1(meta, utterances, trace)

    paths: dict[str, Path] = {}
    if write:
        paths = write_outputs(minutes, out_dir, trace)
    return minutes, paths, trace


def _fake_v1(meta: dict[str, Any], segments: list[dict[str, Any]], utterances: list[dict[str, Any]]) -> dict[str, Any]:
    todos, decisions, _ = extract_all(segments, fake=True)
    participants = _v1_participants(meta, utterances)
    names = {p["name"] for p in participants}

    out_todos: list[dict[str, Any]] = []
    for item in todos:
        quote = item.get("evidence", {}).get("quote", "")
        task = item.get("task") or ""
        assignee = item.get("assignee_raw")
        if assignee == "我":
            assignee = item.get("speaker_label")
        if assignee not in names:
            assignee = assignee if assignee in names else None
        out_todos.append(
            {
                "task": task,
                "assignee": assignee,
                "due_date": None,
                "due_raw": item.get("due_raw"),
                "evidence": [item.get("evidence")],
            }
        )

    out_decisions = [
        {
            "conclusion": item.get("conclusion") or "",
            "superseded": [],
            "evidence": [item.get("evidence")],
        }
        for item in sorted(decisions, key=lambda d: d.get("order_key") or 0)
    ]
    if not meta.get("has_speaker_labels"):
        for utterance in utterances:
            if "收敛下来就三个重点候选" in utterance["text"]:
                out_decisions.append(
                    {
                        "conclusion": "确定三个重点候选：拼团裂变红包、老带新阶梯奖励、团长激励计划",
                        "superseded": [],
                        "evidence": [safe_evidence("今天收敛下来就三个重点候选", utterance["line_no"])],
                    }
                )

    key_points = _v1_key_points(meta, utterances)
    return {
        "meta": {"meeting_id": meta["meeting_id"], "title": meta["title"], "date": meta["date"]},
        "participants": participants,
        "key_points": key_points,
        "todos": out_todos,
        "decisions": out_decisions,
        "quality": {"warnings": ["V1 baseline：单次调用，无校验修复，不解析相对时间"], "unresolved": []},
    }


def _real_v1(meta: dict[str, Any], utterances: list[dict[str, Any]], trace: TraceRecorder) -> dict[str, Any]:
    body = "\n".join(_render_utterance(u) for u in utterances)
    prompt = (
        "请从下面会议转写中提取结构化会议纪要，输出 JSON，字段包括 participants/key_points/todos/decisions。"
        "不要输出 Markdown。\n\n"
        + body
    )
    try:
        result = llm_call(
            [{"role": "user", "content": prompt}],
            model_tier="large",
            expect_json=True,
            trace=trace,
            stage="v1.single_call",
        )
    except Exception as exc:  # noqa: BLE001 - V1 裸解析失败按全 miss 处理
        result = {
            "participants": [],
            "key_points": [],
            "todos": [],
            "decisions": [],
            "quality": {"warnings": [f"V1 解析失败：{exc}"], "unresolved": []},
        }
    if not isinstance(result, dict):
        result = {}
    return {
        "meta": {"meeting_id": meta["meeting_id"], "title": meta["title"], "date": meta["date"]},
        "participants": _coerce_participants(result.get("participants", [])),
        "key_points": _coerce_key_points(result.get("key_points", [])),
        "todos": _coerce_todos(result.get("todos", [])),
        "decisions": _coerce_decisions(result.get("decisions", [])),
        "quality": result.get("quality", {"warnings": [], "unresolved": []}),
    }


def _v1_participants(meta: dict[str, Any], utterances: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not meta.get("has_speaker_labels"):
        return []
    participants: list[dict[str, Any]] = []
    seen: set[str] = set()
    for utterance in utterances:
        name = utterance.get("speaker_label")
        if not name or name in seen:
            continue
        seen.add(name)
        role = _rough_role(utterance["text"])
        participants.append(
            {
                "name": name,
                "role": role,
                "aliases": [],
                "evidence": [safe_evidence(clip_quote(utterance["text"], 0, 60), utterance["line_no"])],
            }
        )
    return participants


def _v1_key_points(meta: dict[str, Any], utterances: list[dict[str, Any]]) -> list[dict[str, Any]]:
    sorted_lines = sorted(utterances, key=lambda u: len(u["text"]), reverse=True)
    selected = sorted_lines[:5]
    selected.extend(u for u in utterances if is_noise(u["text"]) and u not in selected)
    out: list[dict[str, Any]] = []
    seen: set[int] = set()
    for utterance in selected:
        if utterance["line_no"] in seen:
            continue
        seen.add(utterance["line_no"])
        out.append(
            {
                "point": utterance["text"][:80],
                "evidence": [safe_evidence(clip_quote(utterance["text"], 0, 60), utterance["line_no"])],
            }
        )
    return out


def _rough_role(text: str) -> str | None:
    for keyword in ("架构", "后端", "前端", "测试", "产品", "DBA", "运维", "项目经理"):
        if keyword in text:
            return "架构师" if keyword == "架构" else keyword
    return None


def _render_utterance(utterance: dict[str, Any]) -> str:
    speaker = utterance.get("speaker_label")
    prefix = f"{speaker}: " if speaker else ""
    return f"L{utterance['line_no']} {prefix}{utterance['text']}"


def _coerce_participants(items: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not isinstance(items, list):
        return out
    for item in items:
        if isinstance(item, str):
            out.append({"name": item, "role": None, "aliases": [], "evidence": []})
        elif isinstance(item, dict):
            out.append(
                {
                    "name": item.get("name") or item.get("canonical_name") or item.get("姓名") or "未知",
                    "role": item.get("role") or item.get("角色"),
                    "aliases": item.get("aliases") or [],
                    "evidence": _coerce_evidence(item.get("evidence")),
                }
            )
    return out


def _coerce_key_points(items: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not isinstance(items, list):
        return out
    for item in items:
        if isinstance(item, str):
            out.append({"point": item, "evidence": []})
        elif isinstance(item, dict):
            out.append({"point": item.get("point") or item.get("要点") or item.get("content") or "", "evidence": _coerce_evidence(item.get("evidence"))})
    return out


def _coerce_todos(items: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not isinstance(items, list):
        return out
    for item in items:
        if isinstance(item, str):
            out.append({"task": item, "assignee": None, "due_date": None, "due_raw": None, "evidence": []})
        elif isinstance(item, dict):
            out.append(
                {
                    "task": item.get("task") or item.get("任务") or item.get("content") or "",
                    "assignee": item.get("assignee") or item.get("负责人"),
                    "due_date": item.get("due_date") or item.get("截止日期"),
                    "due_raw": item.get("due_raw"),
                    "evidence": _coerce_evidence(item.get("evidence")),
                }
            )
    return out


def _coerce_decisions(items: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not isinstance(items, list):
        return out
    for item in items:
        if isinstance(item, str):
            out.append({"conclusion": item, "superseded": [], "evidence": []})
        elif isinstance(item, dict):
            out.append(
                {
                    "conclusion": item.get("conclusion") or item.get("决策") or item.get("content") or "",
                    "superseded": item.get("superseded") or [],
                    "evidence": _coerce_evidence(item.get("evidence")),
                }
            )
    return out


def _coerce_evidence(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if isinstance(value, dict):
        return [value]
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="运行 V1 baseline")
    parser.add_argument("transcript")
    parser.add_argument("--fake", action="store_true")
    parser.add_argument("--out", default="out/v1")
    args = parser.parse_args(argv)
    minutes, paths, _ = run_v1(args.transcript, fake=args.fake, out_dir=args.out, write=True)
    print(f"已生成：{paths['json']}")
    print(f"待办 {len(minutes['todos'])} 条，决策 {len(minutes['decisions'])} 条，要点 {len(minutes['key_points'])} 条")
    return 0


if __name__ == "__main__":
    sys.exit(main())

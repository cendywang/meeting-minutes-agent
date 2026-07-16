from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from meeting_agent.service import AgentService, require_exportable

from .trace import TraceRecorder


def run_pipeline(
    transcript_path: str | Path,
    *,
    fake: bool = False,
    out_dir: str | Path = "out",
    llm_reduce: bool = False,
    write: bool = True,
    debug_artifacts: bool = False,
) -> tuple[dict[str, Any], dict[str, Path], TraceRecorder]:
    """Run V2 through the bounded M0 Agent while preserving the public CLI/API signature."""

    service = AgentService()
    result = service.run_path(
        transcript_path,
        fake=fake,
        llm_reduce=llm_reduce,
    )
    minutes = require_exportable(result)

    debug_dir: Path | None = None
    if debug_artifacts:
        debug_dir = service.write_debug_artifacts(result, out_dir)

    paths: dict[str, Path] = {}
    if write:
        paths = service.write_outputs(result, out_dir)
        if debug_dir is not None:
            paths["debug_dir"] = debug_dir
    return minutes, paths, result.trace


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

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pipeline.assemble import render_markdown
from pipeline.debug_artifacts import DebugArtifacts
from pipeline.trace import TraceRecorder

from .contracts import AgentConfig, AgentRunResult, AgentState
from .runner import AgentRunner


@dataclass(frozen=True)
class ExportArtifact:
    filename: str
    media_type: str
    content: bytes


def export_minutes(minutes: dict[str, Any], format: str) -> ExportArtifact:
    """Serialize a completed Agent result without calling models, validation, or repair."""

    meeting_id = _safe_export_stem(str(minutes.get("meta", {}).get("meeting_id") or "minutes"))
    if format == "json":
        return ExportArtifact(
            filename=f"{meeting_id}.minutes.json",
            media_type="application/json; charset=utf-8",
            content=(json.dumps(minutes, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        )
    if format == "markdown":
        return ExportArtifact(
            filename=f"{meeting_id}.minutes.md",
            media_type="text/markdown; charset=utf-8",
            content=render_markdown(minutes).encode("utf-8"),
        )
    raise ValueError(f"不支持的导出格式：{format}")


def _safe_export_stem(value: str) -> str:
    """Keep a local download filename within a portable, non-path-like subset."""

    return re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("._-") or "minutes"


class AgentService:
    """Shared CLI/API facade; Web is deliberately outside M0."""

    def __init__(self, *, config: AgentConfig | None = None, runner: AgentRunner | None = None) -> None:
        self.runner = runner or AgentRunner(config=config)

    def run_text(
        self,
        text: str,
        *,
        source_name: str | None = None,
        fake: bool = False,
        llm_reduce: bool = False,
        trace: TraceRecorder | None = None,
    ) -> AgentRunResult:
        return self.runner.run(
            text,
            source_name=source_name,
            fake=fake,
            llm_reduce=llm_reduce,
            trace=trace,
        )

    def run_path(
        self,
        transcript_path: str | Path,
        *,
        fake: bool = False,
        llm_reduce: bool = False,
        trace: TraceRecorder | None = None,
    ) -> AgentRunResult:
        path = Path(transcript_path)
        trace = trace or TraceRecorder()
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            return self.runner.fail_ingest(
                code="INVALID_ENCODING",
                message=f"转写文件不是有效 UTF-8：{path.name} ({exc})",
                trace=trace,
                fake=fake,
            )
        except OSError as exc:
            return self.runner.fail_ingest(
                code="INPUT_READ_FAILED",
                message=f"无法读取转写文件：{path} ({exc})",
                trace=trace,
                fake=fake,
            )
        return self.run_text(
            text,
            source_name=path.name,
            fake=fake,
            llm_reduce=llm_reduce,
            trace=trace,
        )

    def write_outputs(self, result: AgentRunResult, out_dir: str | Path) -> dict[str, Path]:
        if result.minutes is None:
            raise RuntimeError("FAILED Agent run 没有可导出的 minutes")
        target_dir = Path(out_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        json_artifact = export_minutes(result.minutes, "json")
        markdown_artifact = export_minutes(result.minutes, "markdown")
        json_path = target_dir / json_artifact.filename
        markdown_path = target_dir / markdown_artifact.filename
        meeting_id = result.minutes["meta"]["meeting_id"]
        trace_path = target_dir / f"{meeting_id}.trace.jsonl"
        json_path.write_bytes(json_artifact.content)
        markdown_path.write_bytes(markdown_artifact.content)
        result.trace.write(trace_path)
        try:
            from pipeline.llm import expire_llm_debug_dumps

            expire_llm_debug_dumps()
        except Exception:  # noqa: BLE001 - cleanup must not block export
            pass
        paths: dict[str, Path] = {"json": json_path, "markdown": markdown_path, "trace": trace_path}
        narrative_md = result.minutes.get("narrative_markdown")
        if isinstance(narrative_md, str) and narrative_md.strip():
            narrative_path = target_dir / f"{meeting_id}.narrative.md"
            narrative_path.write_text(narrative_md, encoding="utf-8")
            paths["narrative"] = narrative_path
        return paths

    def write_debug_artifacts(self, result: AgentRunResult, out_dir: str | Path) -> Path:
        meta = result.artifacts.get("preprocess", {}).get("meta")
        meeting_id = (meta or {}).get("meeting_id") or "agent_run"
        debug = DebugArtifacts(out_dir, meeting_id)
        if "normalize" in result.artifacts:
            debug.write("00_normalize.json", result.artifacts["normalize"])
        if "preprocess" in result.artifacts:
            debug.write("01_preprocess.json", result.artifacts["preprocess"])
        if "context_analysis" in result.artifacts:
            debug.write("08_context_analysis.json", result.artifacts["context_analysis"])
        if "roster" in result.artifacts:
            debug.write("02_roster.json", result.artifacts["roster"])
        if "candidates" in result.artifacts:
            debug.write("03_map_candidates.json", result.artifacts["candidates"])
        if "reconciled" in result.artifacts:
            debug.write("04_reduce_reconcile.json", result.artifacts["reconciled"])
            debug.write("05_assembled_pre_validate.json", result.artifacts["reconciled"])
        if "validation_pass_1" in result.artifacts:
            debug.write("09_validation_pass_1.json", result.artifacts["validation_pass_1"])
        if "repair_request" in result.artifacts:
            debug.write("10_repair_request.json", result.artifacts["repair_request"])
        if "repair_result" in result.artifacts:
            debug.write("11_repair_result.json", result.artifacts["repair_result"])
        if "validation_pass_2" in result.artifacts:
            debug.write("12_validation_pass_2.json", result.artifacts["validation_pass_2"])
        if result.minutes is not None:
            debug.write("06_final_minutes.json", result.minutes)
            debug.write_markdown("07_final_minutes.md", result.minutes)
        debug.write_trace(result.trace)
        return debug.dir


def require_exportable(result: AgentRunResult) -> dict[str, Any]:
    if result.state == AgentState.FAILED or result.minutes is None:
        error = result.errors[-1]["message"] if result.errors else "未知错误"
        raise RuntimeError(f"Agent run FAILED：{error}")
    return result.minutes

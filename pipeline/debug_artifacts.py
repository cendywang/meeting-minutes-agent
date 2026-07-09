from __future__ import annotations

from pathlib import Path
from typing import Any

from .assemble import render_markdown
from .common import write_json
from .trace import TraceRecorder


class DebugArtifacts:
    def __init__(self, out_dir: str | Path, meeting_id: str) -> None:
        self.dir = Path(out_dir) / f"{meeting_id}.debug"
        self.dir.mkdir(parents=True, exist_ok=True)

    def write(self, filename: str, data: Any) -> Path:
        path = self.dir / filename
        write_json(path, data)
        return path

    def write_markdown(self, filename: str, minutes: dict[str, Any]) -> Path:
        path = self.dir / filename
        path.write_text(render_markdown(minutes), encoding="utf-8")
        return path

    def write_trace(self, trace: TraceRecorder) -> Path:
        path = self.dir / "99_trace.jsonl"
        trace.write(path)
        return path


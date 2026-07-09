from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from .common import token_estimate


class TraceRecorder:
    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []

    def add(
        self,
        stage: str,
        *,
        kind: str = "stage",
        model_tier: str | None = None,
        input_value: Any = "",
        output_value: Any = "",
        elapsed_ms: float | None = None,
        fake: bool = False,
        extra: dict[str, Any] | None = None,
    ) -> None:
        entry: dict[str, Any] = {
            "ts": time.time(),
            "stage": stage,
            "kind": kind,
            "fake": fake,
            "elapsed_ms": round(elapsed_ms or 0.0, 3),
        }
        if model_tier:
            entry["model_tier"] = model_tier
        if kind == "llm":
            entry["input_tokens_est"] = token_estimate(input_value)
            entry["output_tokens_est"] = token_estimate(output_value)
        if extra:
            entry.update(extra)
        self.entries.append(entry)

    def write(self, path: str | Path) -> None:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            "\n".join(json.dumps(item, ensure_ascii=False) for item in self.entries) + "\n",
            encoding="utf-8",
        )


class stage_timer:
    def __init__(self, trace: TraceRecorder, stage: str, *, fake: bool = False) -> None:
        self.trace = trace
        self.stage = stage
        self.fake = fake
        self.start = 0.0

    def __enter__(self) -> "stage_timer":
        self.start = time.perf_counter()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        elapsed = (time.perf_counter() - self.start) * 1000
        self.trace.add(self.stage, elapsed_ms=elapsed, fake=self.fake)


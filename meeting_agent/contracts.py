from __future__ import annotations

import os
from dataclasses import dataclass
from enum import Enum
from typing import Any, Literal


class AgentState(str, Enum):
    INGEST = "INGEST"
    ANALYZE_CONTEXT = "ANALYZE_CONTEXT"
    ROUTE = "ROUTE"
    EXTRACT = "EXTRACT"
    RECONCILE = "RECONCILE"
    VALIDATE = "VALIDATE"
    REPAIR = "REPAIR"
    COMPLETE = "COMPLETE"
    HUMAN_REVIEW = "HUMAN_REVIEW"
    FAILED = "FAILED"


@dataclass(frozen=True)
class AgentConfig:
    """Product routing limits, deliberately independent from a model context limit."""

    full_context_token_threshold: int = 6000
    segment_target_tokens: int = 1200
    segment_overlap_utterances: int = 2
    chars_per_token: int = 4
    max_repair_items: int = 20

    def __post_init__(self) -> None:
        if self.full_context_token_threshold < 1:
            raise ValueError("full_context_token_threshold 必须大于 0")
        if self.segment_target_tokens < 1:
            raise ValueError("segment_target_tokens 必须大于 0")
        if self.segment_overlap_utterances < 0:
            raise ValueError("segment_overlap_utterances 不能为负数")
        if self.chars_per_token < 1:
            raise ValueError("chars_per_token 必须大于 0")
        if self.max_repair_items < 1:
            raise ValueError("max_repair_items 必须大于 0")

    @classmethod
    def from_env(cls) -> "AgentConfig":
        return cls(
            full_context_token_threshold=_env_int("MEETING_AGENT_FULL_CONTEXT_TOKEN_THRESHOLD", 6000),
            segment_target_tokens=_env_int("MEETING_AGENT_SEGMENT_TARGET_TOKENS", 1200),
            segment_overlap_utterances=_env_int("MEETING_AGENT_SEGMENT_OVERLAP_UTTERANCES", 2),
            chars_per_token=_env_int("MEETING_AGENT_CHARS_PER_TOKEN", 4),
            max_repair_items=_env_int("MEETING_AGENT_MAX_REPAIR_ITEMS", 20),
        )


@dataclass(frozen=True)
class ContextAnalysis:
    estimated_tokens: int
    token_estimator_id: str
    estimator_status: Literal["ok", "fallback"]
    char_count: int
    line_count: int
    utterance_count: int
    speaker_labels: tuple[str, ...]
    speaker_label_quality: Literal["good", "partial", "missing"]
    date_status: Literal["explicit", "missing", "invalid"]
    context_quality: Literal["good", "degraded", "insufficient"]
    quality_reasons: tuple[str, ...]


@dataclass(frozen=True)
class RouteDecision:
    route: Literal["full_context", "segmented"]
    reason: str
    estimated_tokens: int
    threshold: int
    token_estimator_id: str


@dataclass
class AgentRunResult:
    state: AgentState
    minutes: dict[str, Any] | None
    trace: Any
    route: RouteDecision | None
    context_analysis: ContextAnalysis | None
    repair_count: int
    errors: list[dict[str, str]]
    artifacts: dict[str, Any]


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} 必须是整数") from exc

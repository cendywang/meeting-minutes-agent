from __future__ import annotations

from typing import Any

from pipeline.preprocess import build_segments

from .context import ParsedTranscript
from .contracts import AgentConfig, ContextAnalysis, RouteDecision


def choose_route(analysis: ContextAnalysis, config: AgentConfig) -> RouteDecision:
    if analysis.context_quality == "insufficient":
        raise ValueError("没有可用于路由的会议正文")
    if analysis.estimator_status == "fallback":
        return RouteDecision(
            route="segmented",
            reason="primary_estimator_failed_using_fallback",
            estimated_tokens=analysis.estimated_tokens,
            threshold=config.full_context_token_threshold,
            token_estimator_id=analysis.token_estimator_id,
        )
    if analysis.estimated_tokens <= config.full_context_token_threshold:
        return RouteDecision(
            route="full_context",
            reason="within_configured_threshold",
            estimated_tokens=analysis.estimated_tokens,
            threshold=config.full_context_token_threshold,
            token_estimator_id=analysis.token_estimator_id,
        )
    return RouteDecision(
        route="segmented",
        reason="exceeds_configured_threshold",
        estimated_tokens=analysis.estimated_tokens,
        threshold=config.full_context_token_threshold,
        token_estimator_id=analysis.token_estimator_id,
    )


def build_segmented_route(parsed: ParsedTranscript, config: AgentConfig) -> list[dict[str, Any]]:
    """Use the existing segmenter, but make Router configuration authoritative."""

    segments = build_segments(
        parsed.utterances,
        target_chars=config.segment_target_tokens * config.chars_per_token,
        overlap_utterances=config.segment_overlap_utterances,
        single_segment_char_limit=0,
    )
    if len(segments) == 1 and len(parsed.utterances) > 1:
        return _force_two_segments(parsed.utterances, config.segment_overlap_utterances)
    return segments


def _force_two_segments(utterances: list[dict[str, Any]], overlap: int) -> list[dict[str, Any]]:
    split_at = max(1, len(utterances) // 2)
    first = utterances[:split_at]
    second_start = max(0, split_at - overlap)
    second = utterances[second_start:]
    return [
        {"segment_id": "S1", "utterances": first, "char_count": sum(len(item["text"]) for item in first)},
        {"segment_id": "S2", "utterances": second, "char_count": sum(len(item["text"]) for item in second)},
    ]

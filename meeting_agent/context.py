from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from pipeline.preprocess import preprocess_text

from .contracts import AgentConfig, ContextAnalysis


@dataclass(frozen=True)
class ParsedTranscript:
    meta: dict[str, Any]
    raw_text: str
    utterances: list[dict[str, Any]]
    line_index: dict[int, tuple[int, int]]


def parse_transcript(text: str, *, source_name: str | None = None) -> ParsedTranscript:
    """Accept pasted text and legacy transcript files through the same parser."""

    meta, _, utterances = preprocess_text(text, source_name=source_name)
    raw_text = meta["raw_text"]
    line_index = {
        int(item["line_no"]): (int(item["line_char_start"]), int(item["line_char_end"]))
        for item in utterances
    }
    return ParsedTranscript(meta=meta, raw_text=raw_text, utterances=utterances, line_index=line_index)


def analyze_context(
    parsed: ParsedTranscript,
    config: AgentConfig,
    *,
    estimator: Callable[[str], int] | None = None,
) -> ContextAnalysis:
    """Measure deterministic routing facts; missing labels or dates are degradation, not failure."""

    token_estimator = estimator or _default_estimator(config)
    estimator_id = getattr(token_estimator, "__name__", "configured_estimator")
    try:
        estimated_tokens = max(1, int(token_estimator(parsed.raw_text)))
        estimator_status: str = "ok"
    except Exception:  # noqa: BLE001 - route conservatively when a custom estimator fails
        estimated_tokens = max(1, len(parsed.raw_text))
        estimator_id = "unicode_codepoint_upper_bound_v1"
        estimator_status = "fallback"

    label_count = sum(1 for item in parsed.utterances if item.get("speaker_label"))
    if not parsed.utterances:
        label_quality = "missing"
    elif label_count == len(parsed.utterances):
        label_quality = "good"
    elif label_count:
        label_quality = "partial"
    else:
        label_quality = "missing"

    reasons: list[str] = []
    if not parsed.utterances:
        reasons.append("no_usable_utterances")
    if label_quality != "good":
        reasons.append(f"speaker_labels_{label_quality}")
    date_status = parsed.meta.get("date_status", "missing")
    if date_status != "explicit":
        reasons.append(f"date_{date_status}")
    if estimator_status == "fallback":
        reasons.append("token_estimator_fallback")

    quality = "insufficient" if not parsed.utterances else ("degraded" if reasons else "good")
    labels = tuple(dict.fromkeys(str(item["speaker_label"]) for item in parsed.utterances if item.get("speaker_label")))
    return ContextAnalysis(
        estimated_tokens=estimated_tokens,
        token_estimator_id=estimator_id,
        estimator_status=estimator_status,  # type: ignore[arg-type]
        char_count=len(parsed.raw_text),
        line_count=len(parsed.raw_text.split("\n")),
        utterance_count=len(parsed.utterances),
        speaker_labels=labels,
        speaker_label_quality=label_quality,  # type: ignore[arg-type]
        date_status=date_status,  # type: ignore[arg-type]
        context_quality=quality,  # type: ignore[arg-type]
        quality_reasons=tuple(reasons),
    )


def _default_estimator(config: AgentConfig) -> Callable[[str], int]:
    def char_division_estimator(text: str) -> int:
        return max(1, len(text) // config.chars_per_token)

    return char_division_estimator

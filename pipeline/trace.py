"""Trace recording with default minimization for sensitive payloads."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

from .common import token_estimate


_SENSITIVE_BODY_KEYS = frozenset(
    {
        "response_message",
        "raw_content",
        "messages",
        "prompt",
        "content",
        "reasoning_details",
        "input_value",
        "output_value",
        "evidence",
        "source_window",
        "items",
        "utterances",
        "participants",
        "todos",
        "decisions",
        "key_points",
    }
)

# Default-deny: only these metadata scalars may remain plaintext in extras.
_SAFE_META_KEYS = frozenset(
    {
        "error_type",
        "code",
        "error_code",
        "state",
        "route",
        "format",
        "model",
        "model_tier",
        "section",
        "segment_id",
        "item_id",
        "converted",
        "sequence",
        "repair_count",
        "validation_pass",
        "utterance_count",
        "redacted",
        "redaction",
        "role",
        "kind",
        "fake",
        "attempt",
        "has_reasoning_details",
        "has_tool_calls",
    }
)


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
            entry["input_chars"] = payload_chars(input_value)
            entry["output_chars"] = payload_chars(output_value)
            entry["input_sha256"] = payload_sha256(input_value)
            entry["output_sha256"] = payload_sha256(output_value)
        if extra:
            entry.update(sanitize_trace_extra(extra))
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


def payload_chars(value: Any) -> int:
    if isinstance(value, str):
        return len(value)
    try:
        return len(json.dumps(value, ensure_ascii=False, default=str))
    except TypeError:
        return len(str(value))


def payload_sha256(value: Any) -> str:
    if isinstance(value, str):
        raw = value.encode("utf-8", errors="replace")
    else:
        try:
            raw = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
        except TypeError:
            raw = str(value).encode("utf-8", errors="replace")
    return hashlib.sha256(raw).hexdigest()


def sanitize_trace_extra(extra: dict[str, Any]) -> dict[str, Any]:
    """Default-deny sanitizer: only allowlisted metadata scalars stay in plaintext.

    Every other value — including unknown short strings and nested free-text fields —
    is reduced to ``*_chars`` + ``*_sha256``.
    """

    cleaned: dict[str, Any] = {}
    for key, value in extra.items():
        lowered = str(key).lower()
        if key in _SENSITIVE_BODY_KEYS or lowered in _SENSITIVE_BODY_KEYS:
            if key == "response_message" and isinstance(value, dict):
                cleaned["response_meta"] = {
                    "role": value.get("role"),
                    "content_chars": payload_chars(value.get("content") or ""),
                    "content_sha256": payload_sha256(value.get("content") or ""),
                    "has_reasoning_details": value.get("reasoning_details") is not None,
                    "has_tool_calls": bool(value.get("tool_calls")),
                }
            else:
                cleaned.update(_digest_field(key, value))
            continue

        if _is_allowlisted_meta_key(key) and _is_meta_scalar(value):
            cleaned[key] = value if not isinstance(value, str) else value[:96]
            continue

        if isinstance(value, dict):
            nested = sanitize_trace_extra(value)
            if nested:
                cleaned[key] = nested
            else:
                cleaned.update(_digest_field(key, value))
            continue

        if isinstance(value, list):
            cleaned[f"{key}_count"] = len(value)
            cleaned[f"{key}_sha256"] = payload_sha256(value)
            continue

        cleaned.update(_digest_field(key, value))
    return cleaned


def _is_allowlisted_meta_key(key: str) -> bool:
    lowered = key.lower()
    return key in _SAFE_META_KEYS or lowered in _SAFE_META_KEYS


def _is_meta_scalar(value: Any) -> bool:
    return value is None or isinstance(value, (bool, int, float, str))


def _digest_field(key: str, value: Any) -> dict[str, Any]:
    return {
        f"{key}_chars": payload_chars(value),
        f"{key}_sha256": payload_sha256(value),
    }


def scrub_secrets(text: str) -> str:
    """Legacy helper for non-trace surfaces; prefer digests in traces."""

    import re

    cleaned = text or ""
    cleaned = re.sub(r"(?i)(api[_-]?key|token|secret|password)\s*[:=]\s*\S+", r"\1=[REDACTED]", cleaned)
    cleaned = re.sub(r"sk-[A-Za-z0-9_\-]{8,}", "sk-[REDACTED]", cleaned)
    cleaned = re.sub(r"Bearer\s+\S+", "Bearer [REDACTED]", cleaned, flags=re.I)
    return cleaned

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from .common import extract_json_loose
from .trace import TraceRecorder, payload_chars, payload_sha256

_ENV_LOADED = False


def llm_call(
    messages: list[dict[str, str]],
    *,
    model_tier: str,
    expect_json: bool = True,
    trace: TraceRecorder | None = None,
    stage: str = "llm",
) -> dict[str, Any] | list[Any] | str:
    """OpenAI 兼容 LLM 调用封装；fake 路径不会进入这里。"""

    _load_local_env()
    expire_llm_debug_dumps()

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("未设置 OPENAI_API_KEY；本地零成本评测请使用 --fake")

    model = os.getenv("MODEL_SMALL" if model_tier == "small" else "MODEL_LARGE")
    if not model:
        model = os.getenv("OPENAI_MODEL")
    if not model:
        model = "gpt-4o-mini" if model_tier == "small" else "gpt-4o"

    try:
        from openai import OpenAI
    except ImportError as exc:
        raise RuntimeError("未安装 openai 包；真实模式需要安装 openai") from exc

    client_kwargs: dict[str, str] = {"api_key": api_key}
    base_url = os.getenv("OPENAI_BASE_URL")
    if base_url:
        client_kwargs["base_url"] = base_url
    client = OpenAI(**client_kwargs)

    last_error: Exception | None = None
    start = time.perf_counter()
    raw_content = ""
    create_kwargs: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": 0,
        "timeout": float(os.getenv("OPENAI_TIMEOUT", "90")),
    }
    reasoning_split = os.getenv("REASONING_SPLIT")
    if reasoning_split is None and model.lower().startswith("minimax"):
        reasoning_split = "true"
    if reasoning_split and reasoning_split.lower() in ("1", "true", "yes", "on"):
        create_kwargs["extra_body"] = {"reasoning_split": True}

    for attempt in range(1, 3):
        response_message_data: dict[str, Any] | None = None
        raw_content = ""
        try:
            response = client.chat.completions.create(**create_kwargs)
            response_message = response.choices[0].message
            response_message_data = _serialize_response_message(response_message)
            raw_content = response_message.content or ""
            result: dict[str, Any] | list[Any] | str
            result = extract_json_loose(raw_content) if expect_json else raw_content
            if trace:
                trace.add(
                    stage,
                    kind="llm",
                    model_tier=model_tier,
                    input_value=messages,
                    output_value=result,
                    elapsed_ms=(time.perf_counter() - start) * 1000,
                    fake=False,
                    extra={"model": model, "response_message": response_message_data},
                )
            return result
        except Exception as exc:  # noqa: BLE001 - 这里需要把解析与接口异常统一重试
            last_error = exc
            if expect_json and raw_content:
                _write_llm_debug_dump(
                    stage=stage,
                    model=model,
                    model_tier=model_tier,
                    attempt=attempt,
                    messages=messages,
                    raw_content=raw_content,
                    response_message=response_message_data,
                    error=exc,
                )

    if trace:
        trace.add(
            stage,
            kind="llm",
            model_tier=model_tier,
            input_value=messages,
            output_value=raw_content,
            elapsed_ms=(time.perf_counter() - start) * 1000,
            fake=False,
            extra={
                "model": model,
                "raw_content": raw_content,
                "error_type": type(last_error).__name__ if last_error else "Error",
                "error": str(last_error) if last_error else "",
            },
        )
    raise RuntimeError(f"LLM 调用失败：{type(last_error).__name__ if last_error else 'Error'}") from last_error


def expire_llm_debug_dumps(debug_dir: Path | None = None) -> int:
    """Delete expired LLM debug dumps. Returns number of removed files.

    Runs on each ``llm_call`` and when writing a new dump, so TTL is not
    only opportunistic on the next failure write.
    """

    target = debug_dir or Path(os.getenv("LLM_DEBUG_DIR", "out/llm_debug"))
    if not target.exists():
        return 0
    ttl_hours = float(os.getenv("LLM_DEBUG_TTL_HOURS", "24"))
    if ttl_hours <= 0:
        return 0
    cutoff = time.time() - ttl_hours * 3600
    removed = 0
    for path in target.glob("*.json"):
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
                removed += 1
        except OSError:
            continue
    return removed


def _write_llm_debug_dump(
    *,
    stage: str,
    model: str,
    model_tier: str,
    attempt: int,
    messages: list[dict[str, str]],
    raw_content: str,
    response_message: dict[str, Any] | None,
    error: Exception,
) -> None:
    """Write parse-failure dumps only when explicitly enabled.

    Default is off. Enable with ``LLM_DEBUG_DUMP=1``. Even when enabled, dumps
    store hashes/counts only — never prompt/response body prefixes.
    """

    if not _env_flag("LLM_DEBUG_DUMP"):
        return

    debug_dir = Path(os.getenv("LLM_DEBUG_DIR", "out/llm_debug"))
    debug_dir.mkdir(parents=True, exist_ok=True)
    expire_llm_debug_dumps(debug_dir)

    safe_stage = "".join(char if char.isalnum() or char in "_-" else "_" for char in stage)
    path = debug_dir / f"{int(time.time() * 1000)}_{safe_stage}_attempt{attempt}.json"
    payload = {
        "stage": stage,
        "model": model,
        "model_tier": model_tier,
        "attempt": attempt,
        "error_type": type(error).__name__,
        "error": _content_digest(str(error)),
        "messages": _summarize_messages(messages),
        "raw_content": _content_digest(raw_content),
        "response_message": _summarize_response_message(response_message),
        "redacted": True,
        "redaction": "hash_only",
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    print(f"[llm-debug] JSON 解析失败，脱敏摘要已写入：{path}", file=sys.stderr, flush=True)


def _env_flag(name: str) -> bool:
    value = os.getenv(name)
    if value is None:
        return False
    return value.strip().lower() in ("1", "true", "yes", "on")


def _content_digest(text: str) -> dict[str, Any]:
    return {
        "chars": payload_chars(text or ""),
        "sha256": payload_sha256(text or ""),
    }


def _summarize_messages(messages: list[dict[str, str]]) -> list[dict[str, Any]]:
    summarized: list[dict[str, Any]] = []
    for message in messages:
        content = str(message.get("content") or "")
        summarized.append(
            {
                "role": message.get("role"),
                **_content_digest(content),
            }
        )
    return summarized


def _summarize_response_message(response_message: dict[str, Any] | None) -> dict[str, Any] | None:
    if response_message is None:
        return None
    content = str(response_message.get("content") or "")
    return {
        "role": response_message.get("role"),
        **_content_digest(content),
        "has_reasoning_details": response_message.get("reasoning_details") is not None,
        "has_tool_calls": bool(response_message.get("tool_calls")),
    }


def _load_local_env() -> None:
    """加载项目根目录 .env；不覆盖调用方已注入的环境变量。"""

    global _ENV_LOADED
    if _ENV_LOADED:
        return
    _ENV_LOADED = True

    env_path = Path.cwd() / ".env"
    if not env_path.exists():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("\"'")
        if key and key not in os.environ:
            os.environ[key] = value


def _serialize_response_message(message: Any) -> dict[str, Any]:
    if hasattr(message, "model_dump"):
        return message.model_dump(exclude_none=False)
    if isinstance(message, dict):
        return message
    data: dict[str, Any] = {}
    for key in ("role", "content", "tool_calls", "function_call", "reasoning_details"):
        if hasattr(message, key):
            data[key] = getattr(message, key)
    return data

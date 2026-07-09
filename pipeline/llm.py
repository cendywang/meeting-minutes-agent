from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from .common import extract_json_loose
from .trace import TraceRecorder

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

    for _ in range(2):
        try:
            response = client.chat.completions.create(**create_kwargs)
            response_message = response.choices[0].message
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
                    extra={"model": model, "response_message": _serialize_response_message(response_message)},
                )
            return result
        except Exception as exc:  # noqa: BLE001 - 这里需要把解析与接口异常统一重试
            last_error = exc

    if trace:
        trace.add(
            stage,
            kind="llm",
            model_tier=model_tier,
            input_value=messages,
            output_value=raw_content,
            elapsed_ms=(time.perf_counter() - start) * 1000,
            fake=False,
            extra={"model": model, "raw_content": raw_content, "error": str(last_error)},
        )
    raise RuntimeError(f"LLM 调用失败：{last_error}") from last_error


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

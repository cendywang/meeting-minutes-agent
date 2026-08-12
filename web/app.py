from __future__ import annotations

import os
import re
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from meeting_agent.contracts import AgentRunResult
from meeting_agent.service import AgentService, export_minutes
from pipeline.preprocess import canonicalize_transcript_text
from pipeline.trace import TraceRecorder


ROOT_DIR = Path(__file__).resolve().parents[1]
WEB_DIR = Path(__file__).resolve().parent
DEMO_PATH = ROOT_DIR / "mock_data" / "standup_meeting.txt"
DEFAULT_MAX_TRANSCRIPT_CHARS = 120_000
class WebTraceRecorder(TraceRecorder):
    """Existing trace format with a lock for status polling while a run is active."""

    def __init__(self, lock: threading.RLock) -> None:
        super().__init__()
        self._lock = lock

    def add(self, *args: Any, **kwargs: Any) -> None:
        with self._lock:
            super().add(*args, **kwargs)


@dataclass
class WebRun:
    run_id: str
    transcript: str
    source_name: str
    trace: WebTraceRecorder
    status: str = "queued"
    result: AgentRunResult | None = None
    error: str | None = None
    lock: threading.RLock = field(default_factory=threading.RLock)

    def state_events(self) -> list[str]:
        with self.lock:
            return [entry["state"] for entry in self.trace.entries if entry.get("stage") == "agent.state"]


class RunStore:
    """Ephemeral local-process storage. M0.5 deliberately has no persistence layer."""

    def __init__(self, *, service_factory: Callable[[], AgentService], fake: bool) -> None:
        self._service_factory = service_factory
        self._fake = fake
        self._runs: dict[str, WebRun] = {}
        self._lock = threading.RLock()
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="meeting-agent-web")

    def create(self, transcript: str, source_name: str) -> WebRun:
        run_lock = threading.RLock()
        run = WebRun(
            run_id=uuid.uuid4().hex,
            transcript=transcript,
            source_name=source_name,
            trace=WebTraceRecorder(run_lock),
            lock=run_lock,
        )
        with self._lock:
            self._runs[run.run_id] = run
        self._executor.submit(self._execute, run)
        return run

    def get(self, run_id: str) -> WebRun:
        with self._lock:
            run = self._runs.get(run_id)
        if run is None:
            raise KeyError(run_id)
        return run

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)

    def _execute(self, run: WebRun) -> None:
        with run.lock:
            run.status = "running"
        try:
            result = self._service_factory().run_text(
                run.transcript,
                source_name=run.source_name,
                fake=self._fake,
                trace=run.trace,
            )
            with run.lock:
                run.result = result
                run.status = "finished"
        except Exception as exc:  # noqa: BLE001 - adapter must retain a usable FAILED page
            with run.lock:
                run.error = str(exc)
                run.status = "failed"


def create_app(
    *,
    service_factory: Callable[[], AgentService] | None = None,
    max_transcript_chars: int | None = None,
    fake: bool | None = None,
) -> FastAPI:
    configured_max_chars = max_transcript_chars or _env_positive_int(
        "MEETING_WEB_MAX_TRANSCRIPT_CHARS", DEFAULT_MAX_TRANSCRIPT_CHARS
    )
    configured_fake = _env_bool("MEETING_WEB_FAKE", True) if fake is None else fake
    store = RunStore(service_factory=service_factory or AgentService, fake=configured_fake)
    templates = Jinja2Templates(directory=str(WEB_DIR / "templates"))

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        try:
            yield
        finally:
            store.shutdown()

    app = FastAPI(title="Meeting Minutes Agent", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=str(WEB_DIR / "static")), name="static")
    app.state.run_store = store
    app.state.max_transcript_chars = configured_max_chars
    app.state.fake = configured_fake

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(
            request,
            "home.html",
            {
                "max_transcript_chars": configured_max_chars,
                "fake": configured_fake,
            },
        )

    @app.get("/api/demo")
    def demo() -> dict[str, str]:
        return {"text": DEMO_PATH.read_text(encoding="utf-8"), "source_name": DEMO_PATH.name}

    @app.post("/runs")
    async def create_run(
        transcript: str = Form(default=""),
        file: UploadFile | None = File(default=None),
    ) -> JSONResponse:
        text, source_name = await _read_input(transcript, file, configured_max_chars)
        run = store.create(text, source_name)
        return JSONResponse(
            {
                "run_id": run.run_id,
                "status_url": f"/runs/{run.run_id}/status",
                "result_url": f"/runs/{run.run_id}",
            },
            status_code=202,
        )

    @app.get("/runs/{run_id}/status")
    def run_status(run_id: str) -> dict[str, Any]:
        run = _get_run(store, run_id)
        with run.lock:
            terminal_state = run.result.state.value if run.result else ("FAILED" if run.status == "failed" else None)
            errors = run.result.errors if run.result else []
            return {
                "status": run.status,
                "states": run.state_events(),
                "terminal_state": terminal_state,
                "error": _safe_agent_error(errors, run.error) if terminal_state == "FAILED" else None,
            }

    @app.get("/runs/{run_id}", response_class=HTMLResponse)
    def result_page(request: Request, run_id: str) -> HTMLResponse:
        run = _get_run(store, run_id)
        with run.lock:
            if run.status in {"queued", "running"}:
                return templates.TemplateResponse(request, "running.html", {"run": run})
            failed_result = run.result is not None and run.result.state.value == "FAILED"
            if run.status == "failed" or run.result is None or failed_result:
                return templates.TemplateResponse(
                    request,
                    "result.html",
                    {
                        "run": run,
                        "minutes": None,
                        "state_events": run.state_events(),
                        "terminal_state": "FAILED",
                        "error": _safe_agent_error(run.result.errors if run.result else [], run.error),
                        "raw_text": run.transcript,
                        "source_panel_title": "原始转写",
                        "source_panel_note": None,
                        "unresolved_cards": [],
                    },
                )
            minutes = run.result.minutes or {}
            grounded = _grounded_transcript(run)
            converted = bool((minutes.get("agent") or {}).get("normalize", {}).get("converted"))
            return templates.TemplateResponse(
                request,
                "result.html",
                {
                    "run": run,
                    "minutes": minutes,
                    "state_events": run.state_events(),
                    "terminal_state": run.result.state.value,
                    "error": None,
                    "raw_text": grounded,
                    "source_panel_title": "规范化转写" if converted else "会议转写",
                    "source_panel_note": (
                        "左侧为 evidence 定位所用文本（ASR 已规则规范化）。"
                        if converted
                        else "点击右侧「来源」可在左侧高亮对应原文。"
                    ),
                    "unresolved_cards": _present_unresolved((minutes.get("quality") or {}).get("unresolved") or []),
                },
            )

    @app.get("/runs/{run_id}/export/{format}")
    def export_run(run_id: str, format: str) -> Response:
        run = _get_run(store, run_id)
        with run.lock:
            if run.result is None or run.result.minutes is None or run.result.state.value == "FAILED":
                errors = run.result.errors if run.result else []
                raise HTTPException(status_code=409, detail=_safe_agent_error(errors, run.error))
            try:
                artifact = export_minutes(run.result.minutes, format)
            except ValueError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
        return Response(
            content=artifact.content,
            media_type=artifact.media_type,
            headers={"Content-Disposition": f'attachment; filename="{artifact.filename}"'},
        )

    return app


async def _read_input(transcript: str, file: UploadFile | None, max_chars: int) -> tuple[str, str]:
    pasted_canonical_text = canonicalize_transcript_text(transcript)
    has_text = bool(pasted_canonical_text.strip())
    has_file = file is not None and bool(file.filename)
    if has_text and has_file:
        raise HTTPException(status_code=422, detail="请粘贴文本或上传 TXT，不能同时提交两者")
    if has_file:
        assert file is not None
        if Path(file.filename or "").suffix.lower() != ".txt":
            raise HTTPException(status_code=422, detail="只接受 UTF-8 TXT 文件")
        upload_byte_guard = max_chars * 4 + len("\ufeff".encode("utf-8"))
        payload = await file.read(upload_byte_guard + 1)
        if len(payload) > upload_byte_guard:
            raise HTTPException(status_code=413, detail=f"转写超过 {max_chars} 字符上限，未截断")
        try:
            text = payload.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise HTTPException(status_code=422, detail="上传文件不是有效 UTF-8 TXT") from exc
        source_name = Path(file.filename).name
    else:
        text = pasted_canonical_text
        source_name = "pasted_transcript.txt"
    canonical_text = canonicalize_transcript_text(text)
    if not canonical_text.strip():
        raise HTTPException(status_code=422, detail="请粘贴会议转写或上传 UTF-8 TXT 文件")
    # The logical input cap is always applied to canonical text. The upload byte
    # cap above is only an early memory guard before UTF-8 decoding.
    if len(canonical_text) > max_chars:
        raise HTTPException(status_code=413, detail=f"转写超过 {max_chars} 字符上限，未截断")
    return canonical_text, source_name


def _grounded_transcript(run: WebRun) -> str:
    """Prefer the post-NORMALIZE text that evidence spans were computed against."""

    result = run.result
    if result is not None:
        meta = (result.artifacts or {}).get("preprocess", {}).get("meta") or {}
        raw = meta.get("raw_text")
        if isinstance(raw, str) and raw.strip():
            return raw
    return run.transcript


_SECTION_LABELS = {
    "participants": "参会人",
    "key_points": "要点",
    "todos": "待办",
    "decisions": "决策",
}

_ISSUE_EXPLANATIONS = {
    "EVIDENCE_EMPTY": "缺少可核对的原文依据，系统未自动确认",
    "EVIDENCE_NOT_FOUND": "给出的原文引用在转写中找不到或行号对不上",
    "EVIDENCE_SPAN_MISMATCH": "来源坐标与原文不一致",
    "EVIDENCE_SPAN_AMBIGUOUS": "原文引用出现多次，无法唯一定位",
    "EVIDENCE_TYPE_INVALID": "来源字段格式无效",
    "SCHEMA_EVIDENCE_TYPE_INVALID": "来源字段格式无效",
}


def _present_unresolved(items: list[Any]) -> list[dict[str, Any]]:
    cards: list[dict[str, Any]] = []
    for entry in items:
        if not isinstance(entry, dict):
            continue
        payload = entry.get("item") if isinstance(entry.get("item"), dict) else {}
        summary = next(
            (
                str(payload[field]).strip()
                for field in ("task", "point", "conclusion", "name")
                if isinstance(payload.get(field), str) and payload.get(field).strip()
            ),
            "",
        )
        codes = [str(code) for code in (entry.get("issue_codes") or []) if code]
        explanations = [_ISSUE_EXPLANATIONS.get(code, "") for code in codes]
        explanations = [text for text in explanations if text]
        raw_reason = str(entry.get("reason") or "").strip()
        if not explanations and raw_reason:
            explanations = [raw_reason]
        elif raw_reason and raw_reason not in explanations and not any(
            tip in raw_reason for tip in ("至少需要一条 evidence", "没有可用 evidence", "evidence.quote")
        ):
            explanations.append(raw_reason)
        if not explanations:
            explanations = ["尚未通过自动确认，需人工核对"]
        section = entry.get("section")
        cards.append(
            {
                "section_label": _SECTION_LABELS.get(str(section), str(section or "其他")),
                "summary": summary,
                "explanation": "；".join(dict.fromkeys(explanations)),
                "codes": codes,
            }
        )
    return cards


def _safe_agent_error(errors: list[dict[str, str]], adapter_error: str | None) -> dict[str, str]:
    """Expose a concise terminal error without leaking exception details or secrets."""

    selected = errors[-1] if errors else {}
    code = _safe_error_code(selected.get("code") if isinstance(selected, dict) else None)
    message = selected.get("message") if isinstance(selected, dict) else None
    message = message or adapter_error or "Agent 未能完成运行"
    message = str(message).splitlines()[0].strip()
    if _looks_like_traceback(message):
        message = "Agent 运行失败，请检查输入或本地模型配置。"
    message = _redact_sensitive_text(message)[:240] or "Agent 未能完成运行"
    return {"code": code, "message": message}


def _safe_error_code(value: str | None) -> str:
    normalized = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value or "AGENT_FAILED").upper())
    return normalized.strip("._-")[:64] or "AGENT_FAILED"


def _looks_like_traceback(message: str) -> bool:
    return "traceback" in message.lower() or bool(re.search(r'\bfile ".+", line \d+', message, flags=re.IGNORECASE))


def _redact_sensitive_text(message: str) -> str:
    message = re.sub(r"(?i)(api[ _-]?key|authorization|bearer)\s*[:=]?\s*\S+", r"\1 [redacted]", message)
    return re.sub(r"\bsk-[A-Za-z0-9_-]+\b", "[redacted]", message)


def _get_run(store: RunStore, run_id: str) -> WebRun:
    try:
        return store.get(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="未找到该本地运行结果") from exc


def _env_positive_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} 必须是整数") from exc
    if value < 1:
        raise ValueError(f"{name} 必须大于 0")
    return value


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    if raw.lower() in {"1", "true", "yes", "on"}:
        return True
    if raw.lower() in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} 必须是 true/false")


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=_env_positive_int("MEETING_WEB_PORT", 8000))

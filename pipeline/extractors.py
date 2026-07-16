from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any

from .common import clip_quote, detect_due_raw, is_noise, quote_around, safe_evidence
from .llm import llm_call
from .preprocess import render_segment
from .trace import TraceRecorder


@dataclass(frozen=True)
class ExtractionFailure:
    section: str
    segment_id: str | None
    message: str


@dataclass
class ExtractionBatch:
    todos: list[dict[str, Any]] = field(default_factory=list)
    decisions: list[dict[str, Any]] = field(default_factory=list)
    key_points: list[dict[str, Any]] = field(default_factory=list)
    failures: list[ExtractionFailure] = field(default_factory=list)
    successful_sections: set[str] = field(default_factory=set)

    @property
    def all_sections_failed(self) -> bool:
        return not self.successful_sections


def extract_all(
    segments: list[dict[str, Any]],
    *,
    fake: bool,
    trace: TraceRecorder | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Legacy segmented extractor contract.

    The V1 baseline expects extractor failures to raise. Agent M0.1 uses
    ``extract_all_isolated`` instead so it can preserve successful sections.
    """

    batch = extract_all_isolated(segments, fake=fake, trace=trace)
    _raise_first_failure(batch)
    return batch.todos, batch.decisions, batch.key_points


def extract_all_isolated(
    segments: list[dict[str, Any]],
    *,
    fake: bool,
    trace: TraceRecorder | None = None,
) -> ExtractionBatch:
    """Run segmented extractors independently and retain section failures."""

    tasks: list[tuple[str, dict[str, Any], str | None]] = []
    for segment in segments:
        tasks.extend(
            [
                ("todos", segment, None),
                ("decisions", segment, None),
                ("key_points", segment, None),
            ]
        )
    return _collect_extractions(tasks, fake=fake, trace=trace, max_workers=6)


def extract_full_context(
    utterances: list[dict[str, Any]],
    *,
    fake: bool,
    trace: TraceRecorder | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Broadcast one complete transcript to the three specialist extractors.

    This intentionally does not create a Route segment or emit ``map.*`` trace events.
    The temporary context object is only the existing extractor's input shape.
    """

    batch = extract_full_context_isolated(utterances, fake=fake, trace=trace)
    _raise_first_failure(batch)
    return batch.todos, batch.decisions, batch.key_points


def extract_full_context_isolated(
    utterances: list[dict[str, Any]],
    *,
    fake: bool,
    trace: TraceRecorder | None = None,
) -> ExtractionBatch:
    """Broadcast full context while isolating each specialist extractor failure."""

    context = {"segment_id": None, "utterances": utterances, "char_count": sum(len(item["text"]) for item in utterances)}
    tasks = [
        ("todos", context, "full_context.todos"),
        ("decisions", context, "full_context.decisions"),
        ("key_points", context, "full_context.key_points"),
    ]
    return _collect_extractions(tasks, fake=fake, trace=trace, max_workers=3)


def _collect_extractions(
    tasks: list[tuple[str, dict[str, Any], str | None]],
    *,
    fake: bool,
    trace: TraceRecorder | None,
    max_workers: int,
) -> ExtractionBatch:
    batch = ExtractionBatch()
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_map = {
            executor.submit(_extract_one, task_name, segment, fake=fake, trace=trace, stage_name=stage_name): (task_name, segment)
            for task_name, segment, stage_name in tasks
        }
        for future in as_completed(future_map):
            task_name, segment = future_map[future]
            try:
                result = future.result()
            except Exception as exc:  # noqa: BLE001 - section failures are Agent-visible data
                batch.failures.append(
                    ExtractionFailure(
                        section=task_name,
                        segment_id=segment.get("segment_id"),
                        message=str(exc),
                    )
                )
                continue
            batch.successful_sections.add(task_name)
            if task_name == "todos":
                batch.todos.extend(result)
            elif task_name == "decisions":
                batch.decisions.extend(result)
            else:
                batch.key_points.extend(result)
    return batch


def _raise_first_failure(batch: ExtractionBatch) -> None:
    if not batch.failures:
        return
    failure = batch.failures[0]
    scope = f" segment {failure.segment_id}" if failure.segment_id else ""
    raise RuntimeError(f"extract {failure.section}{scope} failed: {failure.message}")


def _extract_one(
    task_name: str,
    segment: dict[str, Any],
    *,
    fake: bool,
    trace: TraceRecorder | None,
    stage_name: str | None = None,
) -> list[dict[str, Any]]:
    start = time.perf_counter()
    segment_id = segment.get("segment_id")
    trace_stage = stage_name or f"map.{task_name}.{segment_id}"
    if fake:
        if task_name == "todos":
            result = _fake_todos(segment)
        elif task_name == "decisions":
            result = _fake_decisions(segment)
        else:
            result = _fake_key_points(segment)
        if trace:
            trace.add(
                trace_stage,
                kind="llm",
                model_tier="small",
                input_value=render_segment(segment),
                output_value=result,
                elapsed_ms=(time.perf_counter() - start) * 1000,
                fake=True,
            )
        if segment_id is None:
            for item in result:
                item.pop("segment_id", None)
        else:
            _attach_segment_ids(result, str(segment_id))
        return result

    rendered = render_segment(segment)
    prompt = _prompt_for_task(task_name, rendered)
    result = llm_call(
        [{"role": "user", "content": prompt}],
        model_tier="small",
        expect_json=True,
        trace=trace,
        stage=trace_stage,
    )
    key = {"todos": "todos", "decisions": "decisions", "key_points": "key_points"}[task_name]
    items = result.get(key, []) if isinstance(result, dict) else []
    for item in items:
        if segment_id is not None:
            item["segment_id"] = segment_id
            _attach_segment_ids([item], str(segment_id))
        else:
            item.pop("segment_id", None)
        if task_name == "decisions":
            evidence = item.get("evidence") or {}
            item["order_key"] = evidence.get("line_no") or 0
    return items


def _attach_segment_ids(items: list[dict[str, Any]], segment_id: str) -> None:
    for item in items:
        evidence = item.get("evidence")
        entries = evidence if isinstance(evidence, list) else [evidence]
        for entry in entries:
            if isinstance(entry, dict):
                entry["segment_ids"] = list(dict.fromkeys([*entry.get("segment_ids", []), segment_id]))


def _fake_todos(segment: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for utterance in segment["utterances"]:
        text = utterance["text"]
        speaker = utterance.get("speaker_label")
        line_no = utterance["line_no"]
        if is_noise(text):
            continue

        direct = _direct_assignment_todo(text, speaker, line_no, segment["segment_id"])
        if direct:
            out.extend(direct)

        first_person = _first_person_todo(text, speaker, line_no, segment["segment_id"])
        if first_person:
            out.append(first_person)

    return _dedupe_candidates(out)


def _direct_assignment_todo(
    text: str,
    speaker: str | None,
    line_no: int,
    segment_id: str,
) -> list[dict[str, Any]]:
    todos: list[dict[str, Any]] = []
    patterns = [
        (r"交给(?P<name>[一-龥]{2,4})", "交给"),
        (r"让(?P<name>[一-龥]{2,4})组里出", "让"),
    ]
    for pattern, anchor in patterns:
        match = re.search(pattern, text)
        if not match:
            continue
        name = match.group("name")
        if name in ("今天", "大家", "方案"):
            continue
        due_raw = detect_due_raw(text)
        if due_raw == "今天" and "今天的结论" in text:
            due_raw = None
        quote = quote_around(text, anchor if anchor in text else name)
        todos.append(
            {
                "task": _task_from_assignment_text(text),
                "assignee_raw": name,
                "speaker_label": speaker,
                "due_raw": due_raw,
                "evidence": safe_evidence(quote, line_no),
                "segment_id": segment_id,
            }
        )
    return todos


def _first_person_todo(
    text: str,
    speaker: str | None,
    line_no: int,
    segment_id: str,
) -> dict[str, Any] | None:
    if "自我介绍" in text:
        return None
    due_raw = detect_due_raw(text)
    trigger_start: int | None = None
    if due_raw:
        due_start = text.find(due_raw)
        before_i = text.rfind("我", 0, due_start)
        after_i = text.find("我", due_start)
        if before_i >= 0 and due_start - before_i <= 28:
            trigger_start = before_i
        elif after_i >= 0 and after_i - due_start <= len(due_raw) + 4:
            trigger_start = due_start
    else:
        trigger = re.search(r"我(?:来|会|可以|回头|先)?(?=.{0,8}(整理|原型|测算|同步|补|做|写|更新))", text)
        if trigger:
            trigger_start = trigger.start()
    if trigger_start is None:
        return None
    due_raw = detect_due_raw(text[trigger_start:])
    if "我改主意" in text or "我同意" in text or "我觉得" in text:
        return None
    if not _looks_like_commitment(text[trigger_start:]):
        return None
    quote = clip_quote(text, trigger_start, 60)
    task = _task_from_first_person_text(text[trigger_start:], due_raw)
    if len(task) < 2:
        return None
    return {
        "task": task,
        "assignee_raw": speaker if speaker else ("我" if "我" in quote else None),
        "speaker_label": speaker,
        "due_raw": due_raw,
        "evidence": safe_evidence(quote, line_no),
        "segment_id": segment_id,
    }


def _fake_decisions(segment: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for utterance in segment["utterances"]:
        text = utterance["text"]
        line_no = utterance["line_no"]
        if re.search(r"不(?:拍板|定方案)", text):
            continue
        if not re.search(r"就定|定一下|定在|拍板|达成一致|就按|作废|改用|采用|先按|正式结论|作为今天的结论", text):
            continue
        if "正式结论" in text and not any(word in text for word in ("方案", "窗口", "预案", "提测")):
            continue
        status = "final"
        if re.search(r"初步|倾向|先按", text):
            status = "proposed"
        if re.search(r"作废|推翻|改用|改成", text):
            status = "overturn"
        out.append(
            {
                "conclusion": text,
                "status_hint": status,
                "evidence": safe_evidence(_decision_quote(text), line_no),
                "segment_id": segment["segment_id"],
                "order_key": line_no,
            }
        )
    return _dedupe_candidates(out)


def _fake_key_points(segment: dict[str, Any]) -> list[dict[str, Any]]:
    scored: list[tuple[int, dict[str, Any]]] = []
    for utterance in segment["utterances"]:
        text = utterance["text"]
        if is_noise(text):
            continue
        line_no = utterance["line_no"]
        scored.append(
            (
                len(text),
                {
                    "point": _point_from_text(text),
                    "evidence": safe_evidence(clip_quote(text, 0, 40), line_no),
                    "segment_id": segment["segment_id"],
                },
            )
        )
    scored.sort(key=lambda item: (-item[0], item[1]["evidence"]["line_no"] or 0))
    return _dedupe_candidates([item for _, item in scored[:2]])


def _task_from_first_person_text(fragment: str, due_raw: str | None) -> str:
    task = fragment
    if due_raw:
        task = task.replace(due_raw, "")
    task = re.sub(r"^我(来|会|先|回头|可以)?", "", task)
    task = task.strip("，。；; ")
    task = re.sub(r"^(把|将|再)?", "", task)
    task = re.sub(r"(一下|给到大家|给大家看个可点的demo|发到群里|发到评审群里)$", "", task)
    return _normalize_task(task)


def _task_from_assignment_text(text: str) -> str:
    return _normalize_task(text)


def _normalize_task(text: str) -> str:
    text = text.strip("，。；; ")
    replacements = [
        ("补出来", "输出"),
        ("做出来", "完成"),
        ("做完", "完成"),
        ("写完", "完成"),
    ]
    for old, new in replacements:
        text = text.replace(old, new)
    return text[:80]


def _decision_quote(text: str) -> str:
    for keyword in ("刚才初步定", "咱们本周五", "那就把", "回滚预案必须", "初步先按"):
        if keyword in text:
            return quote_around(text, keyword)
    return clip_quote(text, 0, 60)


def _looks_like_commitment(fragment: str) -> bool:
    blockers = ("负责记录", "攒的局", "来主持", "来自我介绍", "现场估", "来把关", "跟进整体排期", "更新到项目计划")
    if any(blocker in fragment for blocker in blockers):
        return False
    keywords = ("把", "发", "补", "做", "写", "更新", "整理", "同步", "输出", "出个测算表", "给到", "demo")
    return any(keyword in fragment for keyword in keywords)


def _point_from_text(text: str) -> str:
    text = text.strip()
    if len(text) <= 70:
        return text
    return text[:70].rstrip("，。；;") + "..."


def _dedupe_candidates(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[tuple[int | None, str]] = set()
    for item in items:
        evidence = item.get("evidence") or {}
        text_key = item.get("task") or item.get("conclusion") or item.get("point") or ""
        key = (evidence.get("line_no"), text_key)
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def _prompt_for_task(task_name: str, rendered: str) -> str:
    common = "每条必须带 evidence（quote=原文精确子串≤60字 + line_no）；引不出原文就不要输出。\n"
    if task_name == "todos":
        return (
            common
            + "从下面的会议片段中抽取待办事项。第一人称承诺也是待办，负责人为说话人；"
            '只输出 JSON：{"todos":[{"task","assignee_raw","speaker_label","due_raw","evidence":{"quote","line_no"}}]}。\n\n'
            + rendered
        )
    if task_name == "decisions":
        return (
            common
            + "从下面的会议片段中抽取决策性结论，status_hint 为 proposed/final/overturn；"
            '只输出 JSON：{"decisions":[{"conclusion","status_hint","evidence":{"quote","line_no"}}]}。\n\n'
            + rendered
        )
    return (
        common
        + "从下面的会议片段中提炼关键讨论要点，寒暄闲聊不得成为要点；"
        '只输出 JSON：{"key_points":[{"point","evidence":{"quote","line_no"}}]}。\n\n'
        + rendered
    )

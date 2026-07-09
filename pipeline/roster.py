from __future__ import annotations

import re
import time
from collections import Counter
from difflib import SequenceMatcher
from typing import Any

from .common import clip_quote, safe_evidence
from .llm import llm_call
from .preprocess import render_segment
from .trace import TraceRecorder


ROLE_KEYWORDS = (
    "架构",
    "后端",
    "前端",
    "测试",
    "产品",
    "运营",
    "设计",
    "市场",
    "技术",
    "DBA",
    "运维",
    "项目经理",
    "实习生",
)


def build_roster(
    utterances: list[dict[str, Any]],
    meta: dict[str, Any],
    *,
    fake: bool,
    trace: TraceRecorder | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    start = time.perf_counter()
    if fake:
        participants = _fake_roster(utterances, meta)
        if trace:
            trace.add(
                "roster",
                kind="llm",
                model_tier="large",
                input_value=utterances,
                output_value={"participants": participants},
                elapsed_ms=(time.perf_counter() - start) * 1000,
                fake=True,
            )
        return participants, []

    sample = _sample_for_prompt(utterances, meta)
    prompt = (
        "你是会议纪要助手。下面是会议发言记录（每行带 L 行号）。请识别全部参会人：\n"
        "1. canonical_name：同一个人的规范名。注意语音转写会把同一人名写错成同音字，必须归并；\n"
        "2. role：从发言内容推断职务/角色，推不出填 null；\n"
        "3. evidence：给出判断角色所依据的原文行，quote 为精确子串且不超过60字。\n"
    )
    if not meta.get("has_speaker_labels"):
        prompt += "本转写没有说话人标注。请从自称、他称识别参会人。无法确定人数时宁少勿多。\n"
    prompt += (
        '只输出 JSON：{"participants":[{"canonical_name":"...","aliases":[],"role":null,'
        '"evidence":[{"quote":"...","line_no":1}]}]}\n\n'
        f"{sample}"
    )
    result = llm_call(
        [{"role": "user", "content": prompt}],
        model_tier="large",
        expect_json=True,
        trace=trace,
        stage="roster",
    )
    raw = result.get("participants", []) if isinstance(result, dict) else []
    participants: list[dict[str, Any]] = []
    warnings: list[str] = []
    for idx, item in enumerate(raw, start=1):
        evidence = _valid_evidence_list(item.get("evidence") or [], utterances)
        if item.get("evidence") and not evidence:
            warnings.append(f"参会人#{idx} 的 evidence 无法定位，已清空")
        participants.append(
            {
                "person_id": f"P{idx}",
                "canonical_name": item.get("canonical_name") or f"未知{idx}",
                "aliases": list(item.get("aliases") or []),
                "role": item.get("role"),
                "evidence": evidence,
            }
        )
    return participants, warnings


def resolve_person_name(
    raw: str | None,
    speaker_label: str | None,
    participants: list[dict[str, Any]],
) -> str | None:
    candidates: list[str] = []
    if raw:
        candidates.append(_clean_name(raw))
    if raw in (None, "", "我") and speaker_label:
        candidates.append(_clean_name(speaker_label))

    for candidate in candidates:
        if not candidate:
            continue
        exact = _match_candidate(candidate, participants)
        if exact:
            return exact
        stripped = re.sub(r"(总|哥|姐|老师|阿姨)$", "", candidate)
        exact = _match_candidate(stripped, participants)
        if exact:
            return exact
    return None


def _match_candidate(candidate: str, participants: list[dict[str, Any]]) -> str | None:
    for participant in participants:
        names = [participant["canonical_name"], *participant.get("aliases", [])]
        if candidate in names:
            return participant["canonical_name"]
    for participant in participants:
        names = [participant["canonical_name"], *participant.get("aliases", [])]
        if any(candidate in name or name in candidate for name in names if name):
            return participant["canonical_name"]
    for participant in participants:
        names = [participant["canonical_name"], *participant.get("aliases", [])]
        if any(_same_personish(candidate, name) for name in names if name):
            return participant["canonical_name"]
    return None


def _fake_roster(utterances: list[dict[str, Any]], meta: dict[str, Any]) -> list[dict[str, Any]]:
    if meta.get("has_speaker_labels"):
        return _fake_roster_with_labels(utterances)
    return _fake_roster_without_labels(utterances)


def _fake_roster_with_labels(utterances: list[dict[str, Any]]) -> list[dict[str, Any]]:
    labels = [u["speaker_label"] for u in utterances if u.get("speaker_label")]
    label_counts = Counter(labels)
    clusters: list[dict[str, Any]] = []
    for label in labels:
        cluster = next((item for item in clusters if _same_personish(label, item["canonical_name"])), None)
        if cluster is None:
            clusters.append({"labels": [label], "canonical_name": label})
            continue
        if label not in cluster["labels"]:
            cluster["labels"].append(label)
        cluster["canonical_name"] = max(cluster["labels"], key=lambda name: (label_counts[name], -cluster["labels"].index(name)))

    mentions = _title_mentions(utterances)
    participants: list[dict[str, Any]] = []
    for idx, cluster in enumerate(clusters, start=1):
        canonical = cluster["canonical_name"]
        aliases = [name for name in cluster["labels"] if name != canonical]
        for mention in mentions:
            base = re.sub(r"(总|哥|姐|老师|阿姨)$", "", mention)
            if _same_personish(base, canonical) and mention not in aliases and mention != canonical:
                aliases.append(mention)
        related = [u for u in utterances if u.get("speaker_label") in cluster["labels"]]
        role, evidence = _infer_role_with_labels(canonical, related)
        participants.append(
            {
                "person_id": f"P{idx}",
                "canonical_name": canonical,
                "aliases": aliases,
                "role": role,
                "evidence": evidence,
            }
        )
    return participants


def _fake_roster_without_labels(utterances: list[dict[str, Any]]) -> list[dict[str, Any]]:
    found: list[tuple[str, str | None, dict[str, Any]]] = []
    for utterance in utterances:
        text = utterance["text"]
        line_no = utterance["line_no"]
        patterns = [
            (r"我是(?P<role>运营这边|市场部|实习生)(?:的)?(?P<name>[一-龥A-Za-z]{2,4})", None),
            (r"(?P<role>设计这边).*叫我(?P<name>[一-龥]{2,4}?)(?:就行|，|,|。|$)", None),
            (r"(?P<role>技术).*叫我(?P<name>[一-龥]{2,4}?)(?:就行|，|,|。|$)", None),
            (r"叫我(?P<name>[一-龥]{2,4}?)(?:就行|，|,|。|$)", None),
        ]
        for pattern, _ in patterns:
            match = re.search(pattern, text)
            if not match:
                continue
            name = match.group("name")
            role_text = match.groupdict().get("role")
            role = _normalize_role(role_text or "")
            if role and re.search(r"我来(攒的局|主持)|由我来主持", text):
                role = f"{role}/主持人"
            if role and "负责记录" in text:
                role = f"{role}/记录"
            quote = clip_quote(text, max(0, match.start()), 60)
            found.append((name, role, safe_evidence(quote, line_no)))
            break

    participants: list[dict[str, Any]] = []
    seen: set[str] = set()
    for name, role, evidence in found:
        if name in seen:
            continue
        seen.add(name)
        participants.append(
            {
                "person_id": f"P{len(participants) + 1}",
                "canonical_name": name,
                "aliases": [],
                "role": role,
                "evidence": [evidence],
            }
        )
    return participants


def _infer_role_with_labels(canonical: str, utterances: list[dict[str, Any]]) -> tuple[str | None, list[dict[str, Any]]]:
    role_parts: list[str] = []
    evidence: list[dict[str, Any]] = []
    for utterance in utterances:
        text = utterance["text"]
        role = _role_from_text(text)
        if role:
            for part in role.split("/"):
                if part and part not in role_parts:
                    role_parts.append(part)
            if not evidence:
                evidence.append(safe_evidence(clip_quote(text, 0, 60), utterance["line_no"]))
        if "主持" in text or re.search(r"(人都?齐了)?(咱们|我们)开始|由我来", text):
            if "主持人" not in role_parts:
                role_parts.append("主持人")
            if not evidence:
                evidence.append(safe_evidence(clip_quote(text, 0, 60), utterance["line_no"]))
    return ("/".join(role_parts) if role_parts else None), evidence


def _role_from_text(text: str) -> str | None:
    parts: list[str] = []
    mapping = [
        ("架构组", "架构师"),
        ("架构", "架构师"),
        ("后端", "后端"),
        ("前端", "前端"),
        ("测试负责人", "测试负责人"),
        ("测试", "测试"),
        ("产品", "产品"),
        ("运营", "运营"),
        ("设计", "设计"),
        ("市场", "市场"),
        ("技术负责人", "技术负责人"),
        ("技术", "技术"),
        ("DBA", "DBA"),
        ("运维", "运维"),
        ("项目经理", "项目经理"),
        ("实习生", "实习生"),
    ]
    for keyword, role in mapping:
        if keyword in text and role not in parts:
            parts.append(role)
    return "/".join(parts) if parts else None


def _normalize_role(text: str) -> str | None:
    text = text.replace("这边", "").strip("的 ，。")
    if text == "市场部":
        return "市场"
    if text in ("运营", "设计", "技术", "实习生"):
        return text
    return _role_from_text(text)


def _title_mentions(utterances: list[dict[str, Any]]) -> list[str]:
    mentions: list[str] = []
    for utterance in utterances:
        for match in re.finditer(r"([一-龥]{2,4}(?:总|哥|姐|老师|阿姨))", utterance["text"]):
            value = match.group(1)
            if value not in mentions:
                mentions.append(value)
    return mentions


def _same_personish(left: str, right: str) -> bool:
    if left == right:
        return True
    left_base = re.sub(r"(总|哥|姐|老师|阿姨)$", "", left)
    right_base = re.sub(r"(总|哥|姐|老师|阿姨)$", "", right)
    if left_base == right_base:
        return True
    if len(left_base) == len(right_base) and 2 <= len(left_base) <= 4:
        diff = sum(1 for a, b in zip(left_base, right_base) if a != b)
        if diff <= 1:
            return True
    return SequenceMatcher(None, left_base, right_base).ratio() >= 0.75


def _clean_name(raw: str) -> str:
    return raw.strip().strip(" ，。吧呢您你我").replace("组里", "").replace("这边", "")


def _sample_for_prompt(utterances: list[dict[str, Any]], meta: dict[str, Any]) -> str:
    if sum(len(u["text"]) for u in utterances) <= 6000:
        return "\n".join(_render_utterance(u) for u in utterances)

    by_speaker: dict[str, list[dict[str, Any]]] = {}
    for utterance in utterances:
        by_speaker.setdefault(utterance.get("speaker_label") or "_", []).append(utterance)
    sampled: list[dict[str, Any]] = []
    for items in by_speaker.values():
        sampled.extend(items[:2])
        sampled.extend(items[-1:])
    for utterance in utterances:
        if any(word in utterance["text"] for word in ROLE_KEYWORDS) or re.search(r"[一-龥]{2,4}(总|哥|姐|老师|阿姨)", utterance["text"]):
            sampled.append(utterance)
    sampled.sort(key=lambda item: item["line_no"])
    unique: list[dict[str, Any]] = []
    seen: set[int] = set()
    for utterance in sampled:
        if utterance["line_no"] in seen:
            continue
        seen.add(utterance["line_no"])
        unique.append(utterance)
    return "\n".join(_render_utterance(u) for u in unique)


def _render_utterance(utterance: dict[str, Any]) -> str:
    speaker = utterance.get("speaker_label")
    prefix = f"{speaker}: " if speaker else ""
    return f"L{utterance['line_no']} {prefix}{utterance['text']}"


def _valid_evidence_list(raw: list[dict[str, Any]], utterances: list[dict[str, Any]]) -> list[dict[str, Any]]:
    line_map = {u["line_no"]: u["text"] for u in utterances}
    out: list[dict[str, Any]] = []
    full_text = "\n".join(line_map.values())
    for item in raw:
        quote = item.get("quote")
        line_no = item.get("line_no")
        if not quote:
            continue
        if line_no is not None and quote not in line_map.get(int(line_no), ""):
            continue
        if line_no is None and quote not in full_text:
            continue
        out.append({"quote": quote[:60], "line_no": line_no})
    return out

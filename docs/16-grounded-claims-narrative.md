# 16 · Grounded Claims 与 NarrativeMinutes（纪要 v2）

> 主线：**可信机制保持不变，事实模型适度升级，再加展示层。**  
> 现有 `participants / key_points / todos / decisions` 仅作兼容视图，由 confirmed claims 派生，不再平行维护第二套抽取。

## 1. 产品两层 / 内部三步

```text
ASR 原文（不可变）
  → Grounded Claims（带 evidence 的原子事实）
  → Global Synthesis（主题、状态、冲突与时间归并）
     ├→ 审计视图：facts + evidence + unresolved
     └→ NarrativeMinutes → 确定性 Markdown（按会议 profile）
```

可信底座保留：exact-span evidence、确定性校验、unresolved、有界状态机。

## 2. 状态三分

| 字段 | 含义 |
|---|---|
| `run_status` | 技术运行：`ok` / `failed` |
| `quality_status` | 质量：`passed` / `needs_review` / `failed` |
| `review_status` | 人审：`draft` / `approved`（首轮只读页固定 `draft`） |

Agent 终端态 `COMPLETE` 只表示 `run_status=ok`，**不等于**纪要可用。

## 3. Grounded Claim

```python
ClaimType = (
  "background" | "current_state" | "progress" | "proposal" | "decision"
  | "action" | "risk" | "blocker" | "open_question" | "milestone"
)

GroundedClaim = {
  "claim_id": str,                 # "C1", ...
  "type": ClaimType,
  "text": str,                     # 原子事实陈述（非漂亮长句）
  "topic_id": str | None,          # "T1", ...
  "status": str | None,            # 如 proposed/final/open/done
  "actors": list[str],
  "owner": str | None,
  "due_date": str | None,          # ISO 或 null
  "due_raw": str | None,
  "evidence": list[Evidence],      # exact-span；无 evidence 不得 confirmed
  "uncertain": bool,
  "supported": "confirmed" | "unresolved" | "inference",
}
```

铁律：

1. 无 exact-span evidence → 不得进入 confirmed；
2. `inference` 不得混入会议事实；
3. 姓名 / 数字 / owner / due / 决策状态须可被 evidence 支撑，否则置空或 unresolved。

## 4. Global Synthesis

```python
Topic = {
  "topic_id": str,
  "title": str,
  "claim_ids": list[str],
  "order": int,
}

Synthesis = {
  "topics": list[Topic],
  "conflicts": list[dict],   # 冲突/推翻关系
  "timeline": list[dict],    # 可选时间序提示
}
```

长会必须执行主题归并；同一事实不得因分段重复进入 confirmed。

## 5. NarrativeMinutes（先于 Markdown）

```python
NarrativeMinutes = {
  "profile": "project_standup" | "requirements_clarification" | "partnership_exploration",
  "headline": str,
  "executive_summary": list[{"text": str, "claim_ids": list[str]}],
  "topic_sections": list[{
      "topic_id": str,
      "title": str,
      "bullets": list[{"text": str, "claim_ids": list[str]}],
  }],
  "action_items": list[{"text": str, "owner": str | None, "due_date": str | None, "claim_ids": list[str]}],
  "milestones": list[{"text": str, "claim_ids": list[str]}],
  "inferences": list[{"text": str, "claim_ids": list[str]}],  # 默认关闭/隔离
}
```

代码校验：叙事句引用的每个 `claim_id` 必须来自 **confirmed** claims。  
校验通过后再确定性渲染 Markdown。展示层**不得**再读全文做第二抽取。

### 首个 profile：`project_standup`（项目例会型）

章节约定：模块进展、决策、提议、节点、风险、待办。  
验证集：conference3；开发/负例：conference2；盲测：conference1（方案冻结前不调 Prompt）。

## 6. 兼容视图

```python
compat = {
  "participants": ...,   # 仍可来自 roster
  "key_points": ...,     # 由 background/current_state/progress/… 派生
  "todos": ...,          # 由 type=action 派生
  "decisions": ...,      # 由 type=decision 且 status=final 派生
}
```

旧 CLI / mock eval / Web 审计 Tab 继续消费兼容视图，直到产品切换默认叙事页。

## 7. Reference Pack（不是 golden）

真人 summary 拆成：

1. 风格参考（可读性 / 章节组织）
2. supported claims（人工确认、有原文证据）
3. unsupported / ambiguous / inference 负例

人工 compare 表字段见 [`evals/reference_packs/README.md`](../evals/reference_packs/README.md)。  
**禁止**用 summary 反写 fake 规则或修改 `mock_data/*.golden.json`。

## 8. 工作单元拆分（Git）

| 单元 | 内容 |
|---|---|
| Web UX | 已提交于 `docs/web-fake-default-and-loading` 的 Web 改动，独立 PR |
| ASR Normalize | `meeting_agent/normalize.py` + fixtures/tests + source_map |
| 纪要 v2 | 本文档契约 + claims/synthesis/narrative 实现 |

真实 `data/*` 仅本地；公开仓只保留 `data/README.md`。

## 9. LLM debug dump

默认关闭。显式 `LLM_DEBUG_DUMP=1` 才落盘；内容脱敏；`LLM_DEBUG_TTL_HOURS`（默认 24）自动过期。

## 10. 实施顺序（首轮止于离线叙事）

1. 数据保护 / debug / Git 拆分指引  
2. Reference Pack 自审 compare  
3. 本契约  
4. 抽取升级 + 全局归并  
5. 离线 NarrativeMinutes + 人工对照  
6. 质量门槛后 → Web 叙事页签  
7. revision-aware 校订  
8. 配图可选导出  

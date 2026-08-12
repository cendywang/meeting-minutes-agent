# 10 · Meeting Minutes Agent 状态机

> 文档状态：M0 Agent Core 规格。状态机是静态工作流，不由模型动态规划。

## 1. 状态集合

```python
AgentState = Literal[
    "INGEST",
    "ANALYZE_CONTEXT",
    "ROUTE",
    "EXTRACT",
    "RECONCILE",
    "VALIDATE",
    "REPAIR",
    "COMPLETE",
    "HUMAN_REVIEW",
    "FAILED",
]
```

`COMPLETE`、`HUMAN_REVIEW`、`FAILED` 都是 Agent 终态：

| 终态 | 含义 |
|---|---|
| `COMPLETE` | 已组装结果，所有自动确认项和字段通过校验，没有 active unresolved |
| `HUMAN_REVIEW` | 已组装可确认部分；其余内容隔离在 unresolved，Agent 停止自动推断 |
| `FAILED` | 输入、上下文或运行时不变量导致无法可靠组装结果 |

`EXPORT` 不在状态集合中。`export_minutes(result, format)` 是 Runner 返回后的独立纯函数；调用导出
不能改变终态、增加 Repair 次数或调用模型。

## 2. 状态图

```text
INGEST
  （内嵌 NORMALIZE：detect → 必要时规则 to_canonical → parse_transcript）
  -> ANALYZE_CONTEXT
  -> ROUTE
  -> EXTRACT
  -> RECONCILE
  -> VALIDATE
       |-- 全部通过 -------------------------------> COMPLETE
       |-- 仅有不可修/无需修问题 -----------------> HUMAN_REVIEW
       `-- 有可修问题且 repair_count == 0
              -> REPAIR
              -> VALIDATE  # final pass
                    |-- 全部通过 ------------------> COMPLETE
                    `-- 仍有问题 ------------------> HUMAN_REVIEW

任一非终态 -- 无法恢复的运行错误/不变量破坏 ------> FAILED
```

`NORMALIZE` **不是**独立 `AgentState` 枚举值：它是 `INGEST` 开头的确定性子步骤（无 LLM），
避免破坏既有状态序列与 sentinel。检测结果写入 artifacts / `minutes.agent.normalize` 与
trace `agent.normalize`。已知 ASR 分行格式转为 Canonical；已是 Canonical 则原文不变；
未识别则带 warning 按无标签文本继续。第一期不做 LLM 格式转换（避免改写正文破坏 evidence）。

`REPAIR` 是可选分支，不是每次运行必经阶段。第二次进入 VALIDATE 后只能选择三个终态，不能返回
`REPAIR`。不存在 `REPAIR -> REPAIR`、`HUMAN_REVIEW -> REPAIR` 或终态回到运行态的迁移。

## 3. AgentRunContext

```python
AgentRunContext = {
    "run_id": str,
    "state": AgentState,
    "input": TranscriptInput,
    "parsed": ParsedTranscript | None,
    "context_analysis": ContextAnalysis | None,
    "route": RouteDecision | None,
    "roster": dict | None,
    "candidate_batches": list[dict],
    "draft": dict | None,
    "validation_pass": 0 | 1 | 2,
    "validation_issues": list[ValidationIssue],
    "repair_count": 0 | 1,
    "unresolved": list[UnresolvedItem],
    "errors": list[dict],
    "trace": TraceRecorder,
}
```

Runner 是该上下文的唯一写入者。工具返回值先通过类型/结构边界，再写入 context；模型返回的裸 dict
不能直接成为最终 minutes。M0 不维护用户编辑、人工 evidence 或候选多版本历史。

## 4. 阶段职责与退出条件

| 状态 | 固定动作 | 成功退出条件 | 失败或降级 |
|---|---|---|---|
| `INGEST` | 先 `normalize_transcript`（规则 detect/convert），再 `parse_transcript`，建立 canonical raw text、line/span | 有可用正文和稳定坐标 | 空、非法编码、不可定位原文 -> `FAILED`；未识别格式不因此失败 |
| `ANALYZE_CONTEXT` | 分析 token 规模、speaker 标签、日期和上下文质量 | 产生可解释 `ContextAnalysis` | 缺 speaker/date 仅 degraded；estimator 完全失败 -> `FAILED` |
| `ROUTE` | 按配置阈值选择唯一 route | `full_context` 或 `segmented` 恰好一个 | 非法配置 -> `FAILED` |
| `EXTRACT` | build roster；按 route 调三个 extractor | 每个 section 有 success/empty/failed 状态 | 单 section 失败记 issue，其他 section 继续 |
| `RECONCILE` | 实体归一、跨段合并、owner/date、去重和决策终态 | draft 中每项可追到候选/evidence | Reduce 失败走规则路径；不可组装 -> `FAILED` |
| `VALIDATE` | schema、evidence、owner/date、duplicate/conflict 全量校验 | 生成完整 report，并隔离 invalid | pass 1 可进 Repair；pass 2 只能进终态 |
| `REPAIR` | 一次 batch 定向修复，应用白名单 patch | `repair_count` 已置 1，回到 final VALIDATE | 调用失败也视为已用次数，问题进入 unresolved |
| `COMPLETE` | `assemble_minutes` 生成无 unresolved 的结果 | terminal result 满足全部不变量 | 不再迁移 |
| `HUMAN_REVIEW` | `assemble_minutes` 生成 confirmed + unresolved | invalid 与 confirmed 已隔离 | 不再调用模型或自动补全 |
| `FAILED` | 记录可公开错误和已完成 trace | 不产生伪造成功结果 | 不再迁移 |

`assemble_minutes` 是进入终态时的确定性动作，不额外增加 `ASSEMBLE` 状态。

## 5. Transition Guards

### G1 · 输入完整性

- `raw_text` 非空；
- line/span 全部基于同一份不可变原文；
- parser 不使用替换乱码或截断文本继续抽取；
- 失败时 extractor 调用数为 0。

### G2 · 路由互斥

- `estimated_tokens <= threshold` 选择 `full_context`；
- `estimated_tokens > threshold` 选择 `segmented`；
- `full_context` 不产生 segment Map 事件，三个 extractor 收到相同完整正文；
- `segmented` 每段保留全局 line/span，overlap 不造成重复 confirmed item；
- route、reason、threshold 和 estimator ID 写入 trace。

### G3 · 候选来源

- Reconcile 不能创建没有候选来源的新 item；
- segmented 合并不能改写 evidence 的全局原文坐标；
- 同一行不等于同一事项，去重必须结合 section、内容与 source span；
- partial extractor failure 不能伪装成“该 section 确实为空”。

### G4 · Evidence 强校验

每条自动确认的 participant、key point、todo、decision 至少有一个最终合法 evidence：

```text
quote != ""
0 <= char_start < char_end <= len(raw_text)
raw_text[char_start:char_end] == quote
line_no is None or line_index[line_no] contains the span
```

空 evidence、quote 不存在、span/line 不一致或多重匹配无法消歧均为 hard issue。hard invalid item 必须
从 confirmed 隔离到 unresolved，不能由 Assemble 或 Export 静默删除。

### G5 · 未知负责人和日期

- assignee 只有在 roster 唯一匹配且原文支持时才能规范化；否则 `null`；
- meeting date 缺失时，不把服务器当前日期作为锚点；
- 无锚点的相对日期保留 `due_raw`，`due_date=null`；
- Repair 返回没有 evidence 支持的 owner/date patch 时拒绝应用；
- 有可靠任务内容但字段未知时，任务可确认，未知字段产生 soft unresolved。

### G6 · 终态

- `COMPLETE`：schema hard issue 为 0，confirmed evidence failure 为 0，active unresolved 为 0；
- `HUMAN_REVIEW`：至少一个 unresolved 或 blocking section issue，且所有 invalid item 已与 confirmed 隔离；
- `FAILED`：无法建立可靠输入、路由、draft 或结果不变量；
- 每次运行恰好进入一个终态；
- 任一终态之后不再调用 Agent 工具。

## 6. VALIDATE 语义

VALIDATE 每次都执行完整校验集，不只检查触发 Repair 的字段：

| 校验器 | 典型 issue code | 处理 |
|---|---|---|
| schema | `SCHEMA_FIELD_MISSING`、`SCHEMA_TYPE_INVALID` | 无法确定性规范化则 item 隔离 |
| evidence | `EVIDENCE_EMPTY`、`EVIDENCE_NOT_FOUND`、`EVIDENCE_SPAN_MISMATCH` | hard；不进 confirmed |
| owner | `OWNER_NOT_IN_ROSTER`、`OWNER_AMBIGUOUS` | owner 置 `null`，字段 unresolved |
| date | `DATE_INVALID`、`DATE_MISSING_ANCHOR`、`DATE_CONTRADICTS_SOURCE` | date 置 `null`，保留 `due_raw` |
| duplicate | `DUPLICATE_ITEM`、`DECISION_CONFLICT` | 确定性合并或隔离，不能静默择一 |

校验器无模型调用、无删除副作用。它们返回 issue 和 valid/invalid 分类；Runner 负责应用确定性
normalization、建立 unresolved 和选择迁移。

## 7. 全局一次 Repair

### 7.1 边界

“一次”以整次 Agent run 为单位：

- `repair_invalid_items` 的语义调用次数最多 1；
- 所有可修 issue 在同一个 batch 中提交；
- batch 容量以配置限制，溢出项直接 unresolved；
- `repair_count` 在调用前从 0 置为 1，因此 timeout、模型错误或无效 JSON 也消耗次数；
- API transport/parser 的内部重试可以存在，但必须单独记为 `llm_attempt`，不能重置
  `repair_count`；
- Repair 后只允许一次 final VALIDATE。

### 7.2 可应用 patch

Repair request 只包含 invalid item、对应 issue、允许修改字段、roster snapshot 和受限原文窗口。
返回 patch 必须满足：

- 只修改 issue 白名单字段；
- 不新增 item，不删除其他 item；
- evidence 必须能在受限窗口和全局原文中精确定位；
- owner/date 必须能由原文和确定性规则验证；
- 每个 item 最多一个 patch 结果；
- 未返回、越权或不合法 patch 保持 unresolved。

### 7.3 Runner 伪代码

```python
report = validate_all(draft, validation_pass=1)

if report.is_clean:
    return complete(assemble_minutes(draft, unresolved=[]))

if report.has_repairable and ctx.repair_count == 0:
    ctx.repair_count = 1
    repair_result = repair_invalid_items(build_single_batch(report))
    draft = apply_allowed_patches(draft, repair_result)
    report = validate_all(draft, validation_pass=2)

confirmed, unresolved = quarantine_invalid(draft, report)
result = assemble_minutes(confirmed, unresolved)

if unresolved:
    return human_review(result)
return complete(result)
```

Repair 调用失败时，`apply_allowed_patches` 等价于无 patch；随后仍执行 final VALIDATE 并隔离问题。
任何路径都没有第二个 Repair 入口。

## 8. HUMAN_REVIEW 在 M0 的含义

M0 的 `HUMAN_REVIEW` 只是“需要人看”的终态和隔离区，不是完整人审产品：

- 自动确认内容可读、可由独立函数导出；
- unresolved 保留 section、原 item、issue code、reason 和 `repair_attempted`；
- 模型不会在进入该终态后继续猜 owner、date、evidence 或内容；
- M0.5 只读展示 unresolved，不提供编辑或人工补 evidence。

M2 才在 Agent 外增加 revision、编辑历史、人工 evidence 和完整审计链。人审服务不修改本次 Agent 的
终态，也不重新进入 `VALIDATE` 或 `REPAIR`。

## 9. Trace 与进度事件

每次迁移写入结构化事件：

```python
StateEvent = {
    "run_id": str,
    "sequence": int,
    "state": AgentState,
    "event": "entered" | "completed" | "failed",
    "timestamp": str,
    "duration_ms": int | None,
    "route": str | None,
    "validation_pass": int,
    "repair_count": 0 | 1,
    "issue_counts": dict[str, int],
    "error_code": str | None,
}
```

`sequence` 由 Runner 分配，不能用并发 extractor 的完成顺序推断业务顺序。默认 trace 对任意
`extra` 采用 **default-deny**：仅 allowlist 元数据（精确键如 `error_type`/`code`/`state`/`route`/`model`/`format`，见
`_SAFE_META_KEYS`）可保留明文；**不以** `_code`/`_status`/`_type` 等后缀泛化放行。其余字符串
与未知嵌套字段一律只留 `*_chars` + `*_sha256`。
`kind=llm` 另记 token 估算与内容 hash，**不落**完整原文、prompt、`response_message` 或
`raw_content`。debug artifacts / `LLM_DEBUG_DUMP` 需显式开启，且 dump 同样只写 hash/计数
（权限 `0600`）。

合法 trace 的末事件只能是 `COMPLETE`、`HUMAN_REVIEW` 或 `FAILED`。独立下载可以有 adapter 日志，
但不能伪装成 Agent state event。

## 10. 状态机测试不变量

1. 所有运行只走允许的 transition，且恰好一个终态。
2. `threshold-1`、`threshold` 走 `full_context`，`threshold+1` 走 `segmented`。
3. full_context 没有 Map/segment 事件；segmented 至少两个 segment 并保留跨段 evidence。
4. 初始校验通过时 Repair 调用 0 次。
5. 多个 invalid item 也只有一个 Repair batch，`repair_count == 1`。
6. final VALIDATE 失败后直接 `HUMAN_REVIEW`，不存在第二次 Repair。
7. 空或错误 evidence 的 item 不在 confirmed，但仍在 unresolved。
8. 无依据 owner/date 在抽取、Repair 和 Assemble 后始终为 `null`。
9. invalid 与 confirmed 严格隔离，没有 item 静默消失。
10. `export_minutes` 不改变 context/终态，不增加 trace state，不调用模型。
11. 原 CLI、fake、eval 和 sentinel 仍走兼容入口并保持原有行为门禁。

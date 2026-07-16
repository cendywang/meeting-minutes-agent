# 09 · Meeting Minutes Agent MVP 架构

> 文档状态：收缩后的目标架构。事实基线以 `docs/08-agent-mvp-audit.md` 为准；本文不代表代码已经实现。

## 1. 范围与分期

Meeting Minutes Agent 是现有 V2 管道外的一层有界编排，不是开放式通用 Agent，也不是对
`pipeline/` 的重写。能力按以下阶段交付：

| 阶段 | 交付边界 | 明确不包含 |
|---|---|---|
| M0 · Agent Core | Context Router、两条抽取路径、强校验、全局一次 Repair、unresolved 隔离、旧入口兼容 | Web、真实 12/15 门禁、用户编辑、revision、完整审计链 |
| M0.5 · Web Demo | 粘贴/上传、双栏、evidence 定位、unresolved 展示、JSON/Markdown 下载 | 人工补 evidence、编辑历史、多人并发、数据库 |
| M1 · 真实质量优化 | 固定模型和配置，连续两次真实评测均达到 12/15 | 通过改 golden、挑最好一次或用 fake 代替真实结果 |
| M2 · 完整 Human Review | revision、编辑历史、人工 evidence、字段来源和完整审计链 | 新的自动反思循环或第二次 Repair |

M0 和 M0.5 的完成不以真实 `12/15` 为前提，也不能据此宣称抽取质量已经提升。

## 2. 设计原则

1. **复用现有管道**：Roster、三类 extractor、Map/Reconcile、校验、组装、fake、trace 和 eval
   都从现有实现演进。
2. **固定状态图与工具白名单**：Runner 决定调用顺序，模型不能选择任意工具、修改计划或执行代码。
3. **Evidence 是确认门槛**：participant、key point、todo、decision 的自动确认项都必须有可定位原文；
   不满足者只能进入 unresolved。
4. **未知保持未知**：负责人或日期没有足够原文依据时保留 `null`，不能使用常识、服务器当天日期
   或模型猜测补全。
5. **全局一次 Repair**：一次运行最多调用一次 `repair_invalid_items`，以一个 batch 处理所有可修问题；
   修复后只复检，不允许再次 Repair。
6. **导出与 Agent 解耦**：Runner 在 `COMPLETE`、`HUMAN_REVIEW` 或 `FAILED` 结束；
   `export_minutes` 是终态之后的独立纯函数，不是 Agent 状态。
7. **兼容优先**：保留现有 CLI、V1、fake、eval、sentinel、主要输出字段和 golden。
8. **评测决定质量结论**：Agent 化、路由或 UI 上线都不是质量提升证据。

## 3. 总体架构

```text
                         M0
 TXT / text -> CLI adapter -> AgentRunner ----------------------+
                              |                                 |
                              v                                 v
                    fixed meeting tools                  AgentResult
                              |                       (terminal state,
                              v                        confirmed items,
                       existing pipeline                unresolved)
                                                                |
                              M0.5                              |
 Browser -> FastAPI/Jinja adapter ------------------------------+
                                                                |
                                                                v
                                                  export_minutes(format)
                                                  JSON / Markdown

                              M2
                     post-run ReviewService
                revision / edits / human evidence / audit
```

`AgentRunner` 内部只有文档 10 定义的状态，不包含 `EXPORT`。Web 和 CLI 都调用同一 Runner；下载或
重复导出只读取 `AgentResult`，不得重新触发抽取、校验或 Repair。M2 的 ReviewService 处理终态后的
人工操作，不把 Agent 变成可无限恢复的循环。

## 4. M0 最小数据契约

### 4.1 输入与上下文

```python
TranscriptInput = {
    "text": str,
    "source_name": str | None,
}

ParsedTranscript = {
    "transcript_id": str,
    "raw_text": str,              # evidence 的唯一坐标系
    "meta": {"title": str, "date": str | None},
    "utterances": list[Utterance],
    "line_index": dict[int, SourceSpan],
    "warnings": list[str],
}

ContextAnalysis = {
    "estimated_tokens": int,
    "token_estimator_id": str,
    "char_count": int,
    "utterance_count": int,
    "speaker_labels": list[str],
    "speaker_label_quality": "good" | "partial" | "missing",
    "date_status": "explicit" | "missing" | "invalid",
    "context_quality": "good" | "degraded" | "insufficient",
    "quality_reasons": list[str],
}

RouteDecision = {
    "route": "full_context" | "segmented",
    "reason": str,
    "estimated_tokens": int,
    "threshold": int,
    "token_estimator_id": str,
}
```

`raw_text` 在 INGEST 后不可修改。TXT adapter 只接受明确支持的文本编码；空输入或无法建立可靠原文
坐标时进入 `FAILED`，不能截断或替换乱码后继续抽取。

`context_quality=insufficient` 仅保留给“没有可用正文或无法建立可靠原文坐标”这类致命输入；
缺 speaker/date、标签覆盖不完整等可继续处理的情况统一为 `degraded`。

### 4.2 Evidence 与结果

```python
EvidenceRef = {
    "quote": str,
    "line_no": int | None,
    "char_start": int,
    "char_end": int,              # end-exclusive，全局原文坐标
    "segment_ids": list[str],
}

ValidationIssue = {
    "item_id": str | None,
    "section": "participants" | "key_points" | "todos" | "decisions" | None,
    "field": str | None,
    "code": str,
    "severity": "hard" | "soft",
    "repairable": bool,
    "reason": str,
}

UnresolvedItem = {
    "unresolved_id": str,
    "item_id": str | None,
    "section": str | None,
    "item": dict | None,
    "issue_codes": list[str],
    "reason": str,
    "repair_attempted": bool,
}

AgentResult = {
    "terminal_state": "COMPLETE" | "HUMAN_REVIEW" | "FAILED",
    "route": "full_context" | "segmented" | None,
    "repair_count": 0 | 1,
    "minutes": {
        "meta": dict,
        "participants": list[dict],
        "key_points": list[dict],
        "todos": list[dict],
        "decisions": list[dict],
        "quality": {"unresolved": list[UnresolvedItem], "warnings": list[str]},
    } | None,
    "errors": list[dict],
}
```

最终确认 evidence 必须满足：quote 非空、`raw_text[char_start:char_end] == quote`、line_no 与 span
一致。旧 `{quote, line_no}` 只有在原文中能唯一定位时才可补成 span；多重匹配或坐标不一致进入
unresolved。M0 只保留当前候选和最终校验结果，不建设候选 evidence 的多版本历史。

硬错误会隔离整条 item；软错误只隔离字段。例如任务内容及 evidence 合法但负责人不明时，任务可保留，
`assignee=null`，同时产生字段级 unresolved。只要存在 active unresolved，Agent 终态就是
`HUMAN_REVIEW`。

## 5. Context Router

### 5.1 配置

| 配置 | 建议初始值 | 说明 |
|---|---:|---|
| `MEETING_AGENT_FULL_CONTEXT_TOKEN_THRESHOLD` | 6000 | 产品路由阈值，不等于模型上下文上限 |
| `MEETING_AGENT_SEGMENT_TARGET_TOKENS` | 1200 | segmented 的目标段大小 |
| `MEETING_AGENT_SEGMENT_OVERLAP_UTTERANCES` | 2 | 复用现有 overlap 思路 |
| `MEETING_AGENT_TOKEN_ESTIMATOR` | 明确版本 ID | 运行时写入 route 和 trace |
| `MEETING_AGENT_MAX_REPAIR_ITEMS` | 20 | 唯一 Repair batch 的容量；溢出项直接 unresolved |

`MAX_REPAIR_ROUNDS = 1` 是代码不变量，不允许配置成更大值。阈值由配置注入并可在测试中覆盖；默认值
需要结合固定模型实测校准，不能直接抄模型宣称的上下文长度。

### 5.2 路由规则

```text
输入为空、没有可用正文或无法建立可靠原文坐标
  -> FAILED，不调用 extractor

token 估算成功且 estimated_tokens <= configured_threshold
  -> full_context

token 估算成功且 estimated_tokens > configured_threshold
  -> segmented

主估算器失败但确定性 fallback 可用
  -> segmented，并记录 degraded reason

主估算器与 fallback 都失败
  -> FAILED，不调用 extractor
```

缺 speaker 标签或会议日期只会把上下文标为 `degraded`，不能单独触发 `FAILED`；这两类未知值由后续
保守抽取和校验处理。等于阈值走 `full_context`。生产入口不允许用户强制 route；测试通过注入阈值
稳定覆盖两条路径。

### 5.3 `full_context`

```text
ParsedTranscript
  -> build_roster(全文)
  -> extract_key_points(同一份全文)
  -> extract_todos(同一份全文)
  -> extract_decisions(同一份全文)
  -> reconcile_entities(全局实体、日期、负责人、重复项和决策终态)
```

三个 extractor 可以并行，但输入正文必须完全相同。此路径不创建伪 segment，不产生 Map 事件，仍执行
统一 Reconcile 和 Validate。

### 5.4 `segmented`

```text
ParsedTranscript
  -> 保留全局坐标的 segmenter
  -> build_roster(全局上下文)
  -> 每段 × 三个 extractor 的 Map
  -> reconcile_entities(跨段实体、evidence、重复项和终态)
```

segment 优先在 utterance 边界切分并保留 overlap、原始 line_no 和全局 span。overlap 中的同一 evidence
按原文 span 合并，同时保留全部 `segment_ids`。跨段归并可以规范化实体，不能改写 evidence 坐标；
任何超预算内容不得静默截断。

## 6. 固定工具契约

Runner 只能调用下列会议纪要领域工具。所有工具返回结构化结果或结构化错误；`fake` 实现遵守相同契约。

| 工具 | 输入 | 输出 | M0 不变量 |
|---|---|---|---|
| `parse_transcript` | `TranscriptInput` | `ParsedTranscript` | 保留 canonical raw text、line/span；不分段、不调用模型 |
| `analyze_context` | `ParsedTranscript`、estimator | `ContextAnalysis` | 确定性分析规模、speaker、日期和质量；不生成内容 |
| `build_roster` | transcript、context | roster + warnings | 身份没有原文依据不确认；模糊 alias 不强合并 |
| `extract_key_points` | 全文或 segment、roster、route | typed candidate batch | 每个候选携带来源 evidence；失败与空结果可区分 |
| `extract_todos` | 全文或 segment、roster、route | typed candidate batch | 保留 `due_raw`；owner 不确定时允许 `null` |
| `extract_decisions` | 全文或 segment、roster、route | typed candidate batch | proposed/final/overturn 分离；“不拍板”不是 final |
| `reconcile_entities` | 全部 candidates、roster、route | reconciled draft | 不凭空新增 item；segmented 保留跨段 provenance |
| `validate_evidence` | draft、raw transcript | issues + valid/invalid item IDs | 空、找不到、span/line 不一致均为 hard issue |
| `validate_dates_and_owners` | draft、roster、meeting date | issues + normalized fields | 无唯一依据则 owner/date 为 `null` |
| `repair_invalid_items` | 一批可修 issues、受限原文窗口、允许字段 | bounded patches + unresolved reasons | 全 run 只调用一次；不能新增 item 或猜 owner/date |
| `assemble_minutes` | 复检后的 draft、issues、unresolved、route | `AgentResult.minutes` | invalid item 不进 confirmed；unresolved 不静默丢失 |

VALIDATE 还固定执行纯函数 `validate_schema` 和 `validate_duplicates`。它们不是模型可选择的额外工具：
前者检查字段存在性和类型，后者检查同 section 重复、冲突决策和 superseded 泄漏。

`repair_invalid_items` 只返回当前 draft 的受限 patch。Runner 应用 patch 后重新执行全部确定性校验；
模型声称“已修好”没有效力。Repair 失败、越权 patch、batch 溢出或复检失败都进入 unresolved。

### 6.1 独立导出函数

```text
export_minutes(
    result: AgentResult,
    format: "json" | "markdown",
) -> {filename, media_type, bytes}
```

该函数无模型调用、无状态迁移、无文件写入副作用。CLI adapter 决定是否落盘，Web adapter 返回下载；
同一结果重复调用应产生等价内容。`FAILED` 默认不可导出；`HUMAN_REVIEW` 可导出已确认部分和明确分隔的
`quality.unresolved`，但 unresolved 不能混入 Markdown 正文章节。

## 7. 现有代码复用矩阵

| 现有模块/资产 | M0 复用方式 | 必要收紧 | 阶段 |
|---|---|---|---|
| `pipeline/preprocess.py` | 保留旧文件入口、utterance、speaker、line_no | 增加纯文本适配和 canonical span；路由与分段解耦 | M0 |
| `pipeline/common.py` | 复用日期、evidence、JSON 容错工具 | token estimator 可注入并记录 ID | M0 |
| `pipeline/roster.py` | 包装为 `build_roster` | 模糊人名不强合并，身份必须有 evidence | M0 |
| `pipeline/extractors.py` | 复用三个 extractor、并发 Map 和 fake | 支持全文广播与保留全局 span 的 segment 输入 | M0 |
| `pipeline/reconcile.py` | 复用去重、owner/date、决策终态规则 | 去除样例特化；同行不同 todo 不误合并 | M0/M1 |
| `pipeline/validate.py` | 复用 quote/line、日期、roster 检查 | 空 evidence 必须失败；改为诊断 + 隔离 | M0 |
| `pipeline/assemble.py` | 保留 JSON/Markdown 兼容字段 | confirmed 与 unresolved 严格分离 | M0 |
| `pipeline/llm.py` | 保留真实/fake adapter、解析重试和 trace | API 重试与语义 Repair 分开计数 | M0 |
| `pipeline/trace.py` | 保留 JSONL 和调用观测 | 增加 route、state、validation、repair_count、terminal outcome | M0 |
| `pipeline/run.py` | 保留 V2 CLI/API 参数和输出 | 内部委托 Runner，不复制新管道 | M0 |
| `pipeline/v1_baseline.py` | 冻结 V1 对照 | 不给 V1 偷加 Agent 能力 | 全阶段 |
| `evals/align.py`、`evals/traps.py`、`evals/run.py` | 保留 golden、15 trap、报告和 sentinel | M1 记录固定配置与两次独立真实结果 | M0/M1 |
| `mock_data/*.golden.json` | 继续作为质量基准 | 冻结，不为新实现改标注 | 全阶段 |

## 8. 建议新增/修改文件树

`[A]` 新增，`[M]` 修改，`[K]` 保持兼容或冻结；这里只描述未来实施，不表示本轮改代码。

```text
meeting_agent/
  __init__.py                    [A:M0]
  config.py                      [A:M0] Router 与运行配置
  contracts.py                   [A:M0] 最小输入、evidence、issue、result 契约
  context.py                     [A:M0] analyze_context 与 estimator
  router.py                      [A:M0] full_context / segmented 决策
  tools.py                       [A:M0] 对现有 pipeline 的固定适配器
  runner.py                      [A:M0] 显式状态机与全局一次 Repair
  service.py                     [A:M0] CLI/Web 共用 run facade
  export.py                      [A:M0] Agent 外的 JSON/Markdown 纯函数
  review.py                      [A:M2] revision、人工编辑与人工 evidence
  audit.py                       [A:M2] 完整审计链

pipeline/
  preprocess.py                  [M:M0]
  extractors.py                  [M:M0]
  roster.py                      [M:M0]
  reconcile.py                   [M:M0/M1]
  validate.py                    [M:M0]
  assemble.py                    [M:M0]
  llm.py                         [M:M0/M1]
  trace.py                       [M:M0]
  run.py                         [M:M0]
  v1_baseline.py                 [K]

web/
  app.py                         [A:M0.5] FastAPI 入口
  templates/index.html           [A:M0.5]
  templates/result.html          [A:M0.5]
  static/app.css                 [A:M0.5]
  static/app.js                  [A:M0.5] evidence 定位

tests/
  fixtures/agent/short_labeled.txt           [A:M0]
  fixtures/agent/long_cross_segment.txt      [A:M0]
  fixtures/agent/missing_context.txt         [A:M0]
  fixtures/agent/invalid_evidence.txt        [A:M0]
  test_context_router.py                     [A:M0]
  test_agent_state_machine.py                [A:M0]
  test_validation_repair.py                  [A:M0]
  test_export.py                             [A:M0/M0.5]
  test_web.py                                [A:M0.5]
  test_review.py                             [A:M2]
  test_audit.py                              [A:M2]

evals/
  run.py                         [M:M1] 固定配置、独立双跑产物
  traps.py                       [K]
  REPORT.md                      [K] 事实基线不覆盖成宣传结论
```

现有 `run_pipeline(...)`、`--fake`、`--out`、`--llm-reduce`、`--debug-artifacts`、V1 和主要文件名
保持兼容。新的 Agent fixture 放在 `tests/fixtures/agent/`，不混入现有 golden。

## 9. M0.5 Web Demo

### 9.1 技术选择

| 方案 | Python 复用 | 单命令 | 展示与 evidence 定位 | 复杂度 | 结论 |
|---|---|---|---|---|---|
| FastAPI + Jinja/HTMX | 高 | 是 | 足够且可控 | 低到中 | 选择 |
| FastAPI + React/Vite | 高 | 需额外构建链 | 强 | 中到高 | MVP 过重 |
| Gradio | 高 | 是 | 定制双栏定位较弱 | 低 | 更像模型 Demo，不采用 |

选择 FastAPI + Jinja/HTMX，以一个 Python 进程复用 `AgentService`。HTMX 固定版本并本地托管；
evidence 滚动与高亮只用少量 JavaScript，不引入 Node 构建链、数据库或消息队列。

### 9.2 页面与接口

```text
+----------------------------------------------------------------+
| 粘贴转写 / 上传 TXT                              [开始生成]     |
+-------------------------------+--------------------------------+
| 原文                          | 纪要                            |
| line + evidence highlight     | confirmed sections             |
|                               | unresolved（独立、只读）        |
+-------------------------------+--------------------------------+
|                                      [Markdown] [JSON]          |
+----------------------------------------------------------------+
```

- 输入支持粘贴文本或上传 TXT；空、二进制和超限输入明确报错。
- 结果页为原文/纪要双栏；点击 evidence 按最终 span 定位并高亮原文。
- unresolved 与 confirmed 区域视觉和数据上都分离，M0.5 不允许编辑或人工补 evidence。
- JSON/Markdown 下载调用独立 `export_minutes`，不会触发 Agent 状态迁移或模型调用。
- 安装依赖后以 `python3 -m web.app` 一条命令启动，默认监听本机地址。

最小接口可为 `GET /`、`POST /runs`、`GET /runs/{id}` 和两个下载接口。运行结果仅保存在进程内；
重启丢失是 M0.5 的已知边界，不为此引入数据库。

## 10. M2 扩展边界

M2 在 Agent 终态结果上增加 ReviewService：

- 单调递增 revision；
- append-only 编辑历史；
- 人工选择的 evidence 单独标记为 human，不覆盖自动 source evidence；
- 字段级来源区分 extracted、repaired 和 human；
- 从 extract、validate、repair、unresolved、human edit 到 export 的完整审计链；
- revision-aware JSON/Markdown 导出。

这些能力不改变 M0 状态图，也不允许人审动作重新触发自动 Repair。

## 11. 风险与降级

| 风险 | 检测 | 降级方案 |
|---|---|---|
| token estimator 与目标模型不匹配 | estimator 错误或边界 fixture 失败 | 记录原因并保守走 segmented；fallback 也失败则 `FAILED` |
| full_context 配置高于实际请求预算 | 模型 adapter 拒绝请求 | 不截断或运行中回跳 Router；本次 `FAILED`，校准阈值后重跑 |
| segmented 跨段实体丢失 | 长 fixture/evidence span 测试失败 | 保留现有规则 Reconcile；结果隔离 unresolved，不合并猜测 |
| Repair 不稳定 | 调用次数或越权 patch 测试失败 | 禁用 Repair，invalid item 直接 unresolved |
| 模型或某 extractor 失败 | 结构化 tool error | 保留已验证 section，其余进入 unresolved；完全不可组装才 `FAILED` |
| evidence 无法精确定位 | strict validator 失败 | item 不进 confirmed；一次 Repair 后仍失败则 Human Review |
| M1 未达到 12/15 | 任一次真实评测低于 12 | M1 不退出；M0/M0.5 仍可作为技术 Demo，但不宣称质量达标 |
| Web Demo 不稳定 | HTTP/UI smoke 失败 | 保留 M0 CLI，不扩大到数据库、队列或 React 重构 |
| M2 审计不完整 | revision/audit contract 失败 | 保持 M0.5 只读，不开放编辑 |

MVP 继续不做 ASR、实时录制、用户系统、多租户、数据库、消息队列、外部集成、长期记忆、联网搜索、
代码执行或大型 Agent 框架。

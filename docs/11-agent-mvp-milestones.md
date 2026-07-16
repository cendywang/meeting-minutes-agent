# 11 · Meeting Minutes Agent MVP 里程碑

> 文档状态：收缩后的实施顺序与退出条件。`docs/08-agent-mvp-audit.md` 的事实基线保持不变。

## 1. 里程碑总览

| 阶段 | 核心交付 | 质量/产品含义 |
|---|---|---|
| M0 · Agent Core | 有界编排、两路 Router、强校验、一次 Repair、unresolved、旧入口兼容 | 证明工作流正确，不宣称真实质量提升 |
| M0.5 · Web Demo | 输入、双栏、evidence 定位、unresolved、双格式下载 | 证明核心能力可演示，不包含完整人审 |
| M1 · 真实质量优化 | 固定模型/配置，连续两次真实评测各 `>=12/15` | 达到可验证的质量目标 |
| M2 · 完整 Human Review | revision、编辑历史、人工 evidence、完整审计链 | 提供可追溯的人工作业能力 |

推荐交付顺序为 `M0 -> M0.5 -> M1 -> M2`。M0.5 与 M1 都依赖稳定的 M0 Core；M1 未达线不会
推翻 M0/M0.5 已满足的退出条件，但产品必须继续标注为未达真实质量门槛。M2 不改变 M0 状态图。

## 2. M0 · Agent Core

### 2.1 目标

在现有 V2 管道外增加一层可测试、可观测、有明确终点的 Agent Runner，使自动结果满足“有证据才确认，
不能确认就隔离”的基本可信边界，同时保留当前使用方式。

### 2.2 范围

1. 建立 `INGEST -> ANALYZE_CONTEXT -> ROUTE -> EXTRACT -> RECONCILE -> VALIDATE ->
   REPAIR? -> COMPLETE/HUMAN_REVIEW/FAILED` 固定状态图。
2. 分析会议 token 规模、speaker 标签、日期状态和上下文质量。
3. 用配置化 token 阈值选择 `full_context` 或 `segmented`。
4. full_context 将同一份完整原文广播给三个专用 extractor，不创建伪 chunk。
5. segmented 复用现有 Map/Reconcile，并保留跨段实体和全局 evidence 坐标。
6. 对 schema、evidence、owner、date、重复项和决策冲突执行确定性校验。
7. 所有可修 issue 全局最多进入一个 Repair batch；修复后只复检一次。
8. 无 evidence 的条目、无法验证的 patch 和不可修内容进入 `quality.unresolved`；未知 owner/date 保持
   `null`。
9. `assemble_minutes` 只组装 confirmed 与 unresolved；`export_minutes` 在 Agent 终态之外独立运行。
10. 保留现有 V2/V1 CLI、fake、LLM Reduce 参数、debug artifacts、eval、15 trap 和 sentinel。

### 2.3 非范围

- Web UI；
- 用户编辑、人工补 evidence、revision 或编辑历史；
- 候选 evidence 多版本历史和完整字段审计；
- 第二次 Repair、开放式工具选择或通用 Agent 框架；
- 真实评测 `12/15` 作为 M0 阻塞条件。

### 2.4 建议交付物

```text
meeting_agent/config.py
meeting_agent/contracts.py
meeting_agent/context.py
meeting_agent/router.py
meeting_agent/tools.py
meeting_agent/runner.py
meeting_agent/service.py
meeting_agent/export.py
tests/fixtures/agent/*
tests/test_context_router.py
tests/test_agent_state_machine.py
tests/test_validation_repair.py
tests/test_export.py
必要的 pipeline/* 兼容修改
```

### 2.5 退出条件

M0 只有在以下条件全部满足时退出：

- ContextAnalysis 对 token 规模、speaker 标签、日期和上下文质量有确定性输出；缺日期不使用系统当天。
- Router 阈值来自配置，`threshold-1`、`threshold` 走 full_context，`threshold+1` 走 segmented。
- full_context 三个 extractor 都收到完整正文，trace 中没有 segment Map 或伪单段。
- segmented fixture 至少生成两个 segment；跨段实体可归并，原始 line/span 和 overlap evidence 不丢失。
- participant、key point、todo、decision 的自动确认项均至少有一条可精确定位 evidence。
- 空 evidence、错误 quote、错误 span、schema hard error、未解决重复/冲突不进入 confirmed，且不会
  静默消失。
- owner/date 无唯一原文依据时保持 `null`；Repair 返回猜测值也不能通过复检。
- 初始合法路径 Repair 为 0 次；多个 invalid item 也只有一个 Repair batch；final VALIDATE 后不再 Repair。
- 未修问题进入 unresolved，Agent 终态为 `HUMAN_REVIEW`；完全合法时为 `COMPLETE`；致命输入或运行
  错误为 `FAILED`。
- Agent trace 不含 `EXPORT` 状态；重复导出不调用模型、不改变终态或 Repair 次数。
- 现有 CLI、V1、fake、eval 和 sentinel 命令仍可运行，原 sentinel 不退化。
- 三份现有 golden 内容和 hash 不变；V1 baseline 行为不被 Agent 能力改写。
- 不存在浏览器、联网搜索、代码执行、任意工具注册、第二轮 Repair 或大型编排框架。

当前真实 V2 是 `7/15`，或 M0 完成后真实分数仍低于 `12/15`，都不阻塞本阶段。M0 的退出只能表述为
“Agent Core 工作流契约通过”，不能表述为“真实抽取质量已提升”。

### 2.6 未达条件时的降级

- token Router 不可靠：保守走 segmented；估算器完全不可用则 `FAILED`，不按字符数伪装 token。
- Repair 次数或 patch 边界不可靠：关闭语义 Repair，invalid item 直接 unresolved。
- strict evidence 定位失败：隔离结果，不降低校验强度换取更多输出。
- legacy/sentinel 回退：CLI 继续使用旧 V2 路径，M0 不退出；不能修改 golden/trap 过关。

## 3. M0.5 · Web Demo

### 3.1 目标

在 M0 Core 上提供一个本地、一条命令可运行的只读产品演示。Web 只做输入、展示和下载，不复制
抽取逻辑，也不提前实现完整 Human Review。

### 3.2 范围

1. FastAPI + Jinja/HTMX 单进程应用。
2. 粘贴会议转写或上传 TXT 并开始生成。
3. 原文和纪要双栏展示。
4. 点击 evidence 后定位并高亮对应原文 span。
5. unresolved 独立、只读展示，不与 confirmed 内容混排。
6. 下载 JSON 和 Markdown；下载调用 Agent 外的独立导出函数。

### 3.3 非范围

- 编辑结果或解决 unresolved；
- 人工 evidence、revision、编辑历史和审计视图；
- 数据库、任务队列、用户系统、多租户和公网部署承诺；
- 真实 `12/15` 质量门禁。

### 3.4 建议交付物

```text
web/app.py
web/templates/index.html
web/templates/result.html
web/static/app.css
web/static/app.js
tests/test_web.py
README/docs 中的一命令运行说明
```

### 3.5 退出条件

M0.5 只有在以下条件全部满足时退出：

- 安装依赖后 `python3 -m web.app` 一条命令启动，默认只监听本机地址。
- 粘贴和 TXT 上传均能调用同一个 M0 AgentService；空、非法编码和超限输入有明确错误。
- 桌面端原文/纪要双栏可用，内容不重叠；窄屏仍可访问两部分内容。
- 每个可点击 evidence 都定位到正确 quote/span；无 evidence 的 unresolved 不显示伪定位入口。
- confirmed 与 unresolved 在页面上清楚分离，unresolved 保持只读。
- JSON/Markdown 文件可下载并解析；无效项不进入 confirmed/Markdown 正文，但保留在 unresolved 说明。
- 重复下载不触发 extractor、Validate 或 Repair，Agent terminal state 保持不变。
- Web HTTP/UI smoke 与 M0 Core、legacy fake/sentinel 回归同时通过。

M0.5 不读取真实 trap 分数作为退出条件。若当前仍是 `7/15`，页面和 README 必须明确这是技术 Demo，
不能将可用界面包装成质量达标证据。

### 3.6 未达条件时的降级

- Web 输入或展示不稳定：保留 M0 CLI，M0.5 不退出。
- evidence 定位不可靠：不提供模糊跳转；对应 item 保留为 unresolved。
- 后台执行复杂度上升：先限制为单进程/低并发，不引入 Redis、消息队列或数据库。

## 4. M1 · 真实质量优化

### 4.1 目标

把 `docs/08` 记录的当前真实 V2 `7/15`，通过可归因、可重复的改进提升到固定配置下连续两次
都至少 `12/15`。M1 只负责真实质量，不增加 Agent 状态或产品功能。

### 4.2 固定运行条件

候选双跑之间至少冻结并记录：

- git commit 和 dirty-worktree 状态；
- endpoint 类型与精确模型 ID；
- temperature、seed（若支持）、timeout 和模型档位；
- prompt hash、代码配置 hash、LLM Reduce 开关；
- Router 阈值、segment 参数和 token estimator ID；
- 三份 golden hash、运行序号和独立输出目录。

“连续两次”表示 run 1 与 run 2 之间没有代码、prompt、模型或上述配置变更；两次报告都保留，不允许
覆盖、不取平均值、不挑最好一次。

### 4.3 可验证的优化顺序

先在冻结配置下重跑两次当前实现，建立可复现起点，再做单变量实验：

| 实验 | 对应 `docs/08` 失败簇 | 先通过的确定性测试 |
|---|---|---|
| owner/实体保守归一 | review T2、brainstorm T10 | 有标签第一人称归 speaker；无标签且无唯一线索保持 `null` |
| 日期候选与锚点 | review T4、brainstorm T4 | 仅以明确 meeting date 为锚；裸相对日期保持 `due_date=null` |
| 无决策与 evidence gate | brainstorm T11 | “不拍板”不生成 final；无 evidence 内容只进 unresolved |
| 召回和跨距归并 | review T3/T5/T6 | full_context 广播、segmented 跨段 fixture 和隐式 todo 契约 |

每轮只改变一个可解释策略族，先过 M0 fixture，再跑真实评测。若结果回退，报告失败原因而不是修改
golden 或 trap 预期。

### 4.4 退出条件

M1 只有在以下条件全部满足时退出：

- 同一固定模型和配置的 run 1、run 2 **分别**达到 V2 trap `>=12/15`；
- 两次都是当前候选代码直接生成的真实 LLM 结果，不使用 fake、离线旧产物或人工拼接报告；
- 两次报告分别保留逐 case/逐 trap 结果、仍失败项、模型/config provenance、调用数、token、成本和耗时；
- M0 Core contract、legacy CLI/fake/eval 和原 sentinel 在同一候选上继续通过；
- confirmed evidence 强校验继续通过，无 evidence 项没有为提分重新放回最终结果；
- 三份 golden 和 15 个 trap 的定义均未修改。

一次 `12/15`、一次 `11/15`，或两次平均达到 80%，均不通过 M1。

### 4.5 未达条件时的降级

- 任一次低于 12：M1 不退出，公开两次结果和失败簇，继续单变量实验。
- 模型/endpoint 中途变更：重新建立两次完整基线，不能混用结果。
- 分数提升依赖放宽 evidence：实验无效，恢复强校验并保留 unresolved。
- 波动跨越门槛：增加观测和降低非确定性，不采用 best-of-N 作为通过证据。

## 5. M2 · 完整 Human Review

### 5.1 目标

在 Agent 终态之后提供可追溯的人工修订流程。Human Review 是独立应用服务，不让模型重新规划、
反思或进入第二次 Repair。

### 5.2 范围

1. 每次被接受的人工修改产生单调递增 revision。
2. 编辑历史 append-only，记录 actor、时间、旧值、新值和基准 revision。
3. 人工 evidence 必须引用原文精确 span，并标记为 human；自动 source evidence 不可覆盖。
4. 人工补充内容、owner/date 与自动抽取字段有明确来源标记。
5. 审计链可串起 extract、validate、repair、unresolved、human edit 和 export。
6. JSON/Markdown 导出关联当前 revision，并可追溯旧 revision。
7. Web 增加编辑、解决 unresolved、人工 evidence 和历史查看界面。

### 5.3 建议交付物

```text
meeting_agent/review.py
meeting_agent/audit.py
M2 review contracts 与 revision-aware export
Web review/edit/history views
tests/test_review.py
tests/test_audit.py
```

### 5.4 退出条件

M2 只有在以下条件全部满足时退出：

- 每次有效修改 revision 恰好 +1；基于过期 revision 的写入被拒绝，不静默覆盖。
- 编辑历史不可原地改写或删除，任一 revision 可重建有效内容。
- 修改内容、owner 或 date 后，原自动 evidence 深比较不变。
- 人工 evidence 必须精确定位原文、明确标记人工来源，并与自动 evidence 分开保存。
- 人工填写但原文不支持的字段明确标为 human assertion，不能伪装成模型/原文事实。
- 完整审计链能从最终字段追到自动抽取、校验/Repair 或人工操作及对应导出 revision。
- 人审操作和 revision-aware 导出不调用 LLM，不改变原 Agent terminal state 或 `repair_count`。
- JSON 与 Markdown 对同一 revision 内容一致；旧 revision 仍可审计。
- M0、M0.5 和 M1 的既有门禁没有因人审层引入而退化。

### 5.5 未达条件时的降级

- revision 或历史不可可靠重建：保持 M0.5 只读，不开放编辑。
- 人工 evidence 定位失败：拒绝保存，不自动匹配第一处相似文本。
- 审计链存在断点：结果只能标为技术预览，不能声称完整 Human Review。

## 6. 跨阶段退出矩阵

| 门禁 | M0 | M0.5 | M1 | M2 |
|---|---:|---:|---:|---:|
| Router 两路与固定状态机 | 必须 | 回归 | 回归 | 回归 |
| Evidence 100% 强校验、unknown 不猜 | 必须 | 回归 | 回归 | 回归 |
| 全局 Repair `<=1`、unresolved 隔离 | 必须 | 回归 | 回归 | 回归 |
| CLI/fake/eval/sentinel 与 golden | 必须 | 回归 | 必须 | 回归 |
| 只读 Web 五项能力 | 不要求 | 必须 | 不阻塞 | 回归 |
| 固定配置真实双跑各 `>=12/15` | **不要求** | **不要求** | 必须 | 回归 |
| revision/edit history/human evidence/audit | 不要求 | 不要求 | 不要求 | 必须 |

“回归”表示后续阶段不能破坏已经退出阶段的能力；它不允许后续未完成条件反向否定先前里程碑。

## 7. 建议实施切片

1. 最小 contracts、纯文本解析和原文 span；
2. ContextAnalysis 与 Router；
3. full_context/segmented tool adapters；
4. schema/evidence/owner/date/duplicate validators；
5. 单次 Repair、final Validate 和 unresolved；
6. terminal assembly、独立 export 与 legacy adapter；
7. M0 contract、fake/eval/sentinel 回归；
8. M0.5 输入、双栏、evidence 定位和下载；
9. M1 固定基线与单变量质量实验；
10. M2 revision/edit/history/human evidence/audit。

任何切片都不得同时修改 golden/trap 定义来迁就实现。

## 8. 总体风险登记

| 风险 | 最早发现阶段 | 处理 |
|---|---|---|
| Router 阈值高于实际模型预算 | M0 | adapter 拒绝时本次失败且不截断/回跳；校准配置后重跑 |
| 一次 Repair 降低召回 | M0/M1 | 接受宁缺勿猜，完整保留 unresolved，不开放第二轮 |
| 当前 mock 太短，未覆盖 segmented | M0 | 独立长 fixture，不改现有 golden |
| 三场景过拟合 | M1 | 单变量实验、原 sentinel、失败项公开，不按 case ID 分支 |
| 真实模型波动 | M1 | 固定配置，连续双跑取下界 |
| Web 无持久化导致结果丢失 | M0.5 | 明确本地 Demo，提示及时下载，不临时加数据库 |
| 人工编辑污染自动 evidence | M2 | evidence 分层存储、revision 与不可变性测试 |
| 审计能力范围膨胀 | M2 | M0.5 保持只读；审计未达线不开放编辑 |

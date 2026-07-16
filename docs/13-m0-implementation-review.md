# Meeting Minutes Agent M0 实现审查包

## 1. 审查范围与证据边界

本文件只记录 Meeting Minutes Agent M0 的实现事实、代码位置和已执行验证，不增加功能，也不把
fake 评测解释为真实 LLM 质量提升。

- M0 开始时的 Git `HEAD`：`fed31d4feb81c1a8253836f11e370900e30771be`（`README.md`）。
- M0 完成 commit：`6e626c699b7be993b2d8abd5a07fdf0f730e7e2c`
  （`feat: implement meeting minutes agent m0`，已推送到 `origin/main`）。
- M0.1 hardening commit：`3acf2b8967cdfebc90c5edf1bb42f009b3ddb584`
  （`fix: harden meeting minutes agent m0`）；补充 owner 字段证据、Repair anchor、extractor 部分失败隔离和日期防御。
- 最新测试基线：M0/M0.1 Agent contract tests 为 32 项；M0.5 Web HTTP/UI contract tests 为 5 项，
  当前全量 unittest 共 37 项。fake V2 的 10/15 仍只代表结构回归，不代表真实质量达标。
- M0 commit 未包含实施前已有的 `pipeline/llm.py` 工作树修改；该文件不属于 M0 diff。
- `docs/08` 至 `docs/12` 是 M0 的设计与审计交付物，已随完成 commit 一同纳入版本控制。

M0 的可复核 commit-range 命令和输出如下：

```text
git diff --stat fed31d4feb81c1a8253836f11e370900e30771be..6e626c699b7be993b2d8abd5a07fdf0f730e7e2c

21 files changed, 3940 insertions(+), 233 deletions(-)
```

其中仅限 M0 已跟踪管道文件的子集统计为：

```text
git diff --stat HEAD -- \
  pipeline/assemble.py pipeline/common.py pipeline/extractors.py \
  pipeline/preprocess.py pipeline/reconcile.py pipeline/roster.py \
  pipeline/run.py pipeline/validate.py

 pipeline/assemble.py   |  14 +-
 pipeline/common.py     |  24 +-
 pipeline/extractors.py |  65 +++++-
 pipeline/preprocess.py | 163 +++++++++++---
 pipeline/reconcile.py  |  17 +-
 pipeline/roster.py     |  15 +-
 pipeline/run.py        | 105 ++-------
 pipeline/validate.py   | 601 ++++++++++++++++++++++++++++++++++++++++++-------
 8 files changed, 771 insertions(+), 233 deletions(-)
```

M0 的 6 个 `meeting_agent/` 新文件、测试和文档已包含在完成 commit 的总统计中，见下一节。

## 2. 文件清单与职责

### 2.1 M0 新增文件

| 文件 | 职责与主要内容 |
|---|---|
| `meeting_agent/__init__.py` | M0 Agent 包边界；不含运行时策略。 |
| `meeting_agent/contracts.py` | `AgentState`、`AgentConfig`、`ContextAnalysis`、`RouteDecision` 与 `AgentRunResult` 合约；`AgentConfig.from_env()` 读取 Router/分段/Repair 容量配置。 |
| `meeting_agent/context.py` | `parse_transcript()` 复用 `pipeline.preprocess.preprocess_text()`；`analyze_context()` 给出 token 估计、speaker 标签质量、日期状态和上下文质量。 |
| `meeting_agent/router.py` | `choose_route()` 决定 `full_context` 或 `segmented`；`build_segmented_route()` 以配置调用既有 `build_segments()`。 |
| `meeting_agent/runner.py` | `AgentRunner` 固定编排状态机、收集 trace/artifacts、只允许一次 Repair、决定 `COMPLETE`/`HUMAN_REVIEW`/`FAILED`。 |
| `meeting_agent/service.py` | `AgentService` 的文本/路径适配、结构化输入失败、独立 `export_minutes()`、输出和 debug artifact 落盘。 |
| `tests/test_agent_m0.py` | 25 个单元/兼容测试，覆盖四个实施切片及非法 UTF-8 输入终态。 |

### 2.2 M0 修改文件

| 文件 | 职责 | M0 主要变化 |
|---|---|---|
| `pipeline/preprocess.py` | 转写解析与分段 | 保留 `preprocess(path)` 旧入口；新增 `preprocess_text()`、canonical raw text、1-based `line_no`、line/content char span、日期状态和可配置 `build_segments()`。 |
| `pipeline/extractors.py` | 三类候选抽取 | 新增 `extract_full_context()`，三个 extractor 收同一组 utterance；既有 `extract_all()` 继续用于分段；`_attach_segment_ids()` 保留 segment provenance。 |
| `pipeline/common.py` | 共用日期/evidence 工具 | `parse_due_date()` 接受缺失 meeting date；`merge_evidence()` 归并并排序 `segment_ids`，补保留的 span。 |
| `pipeline/reconcile.py` | 候选归并与终态决策 | `_dedupe_todos()` 不再仅因同一行合并不同待办；`_finalize_decisions()` 去除样例专属的“方案A”判断，使用通用 overturn 规则。 |
| `pipeline/roster.py` | 参会人和 owner 归一 | `_match_candidate()` 只接受唯一 canonical/alias 精确匹配，取消包含/相似度猜测；fake roster 缺 evidence 时补原文 evidence。 |
| `pipeline/validate.py` | 确定性校验 | 新增 `ValidationIssue`/`ValidationReport`、schema/evidence/owner/date/duplicate/conflict 校验、exact span 定位、confirmed/unresolved 分区；旧 `validate_minutes()` 保持兼容包装。 |
| `pipeline/assemble.py` | JSON/Markdown 组装 | Markdown 缺日期显示“日期未标注”，质量说明输出 section、item ID、issue code、原因和摘要。 |
| `pipeline/run.py` | V2 CLI/API 入口 | 保持公开签名和参数，内部改为 `AgentService.run_path()`、`require_exportable()`、独立 output/debug artifact 写入。 |

### 2.3 删除与非 M0 工作树文件

- M0 没有删除文件。`git diff --diff-filter=D --name-only HEAD` 无输出。
- `pipeline/llm.py` 的工作树修改在 M0 开始前就存在，M0 完成 commit 没有包含或修改它。
- `docs/08-agent-mvp-audit.md` 至 `docs/13-m0-implementation-review.md` 是 M0 的设计、验收和审查
  文档；它们不属于 Agent 运行时代码，但已包含在 M0 完成 commit。

## 3. 最终状态机

状态枚举在 `meeting_agent/contracts.py:9` 的 `AgentState`；实际转移由
`meeting_agent/runner.py:59` 的 `AgentRunner.run()` 调用 `_transition()`
（`meeting_agent/runner.py:227`）写入 trace。

```text
INGEST
  -> ANALYZE_CONTEXT
  -> ROUTE
  -> EXTRACT
  -> RECONCILE
  -> VALIDATE (pass 1)
  -> REPAIR (optional, global maximum 1)
  -> VALIDATE (pass 2, only after Repair)
  -> COMPLETE | HUMAN_REVIEW | FAILED
```

| 状态/转移 | 代码证据 | 行为 |
|---|---|---|
| `INGEST` | `AgentRunner.run()`，`meeting_agent/runner.py:75`；文件读取失败走 `fail_ingest()`，`:35` | 建立 canonical text/span；空输入和无法读取 UTF-8 文件进入 `FAILED`。 |
| `ANALYZE_CONTEXT` | `meeting_agent/runner.py:81`，`meeting_agent/context.py:31` | 产生可审计 `ContextAnalysis`；缺 speaker/date 是 degraded，不单独失败。 |
| `ROUTE` | `meeting_agent/runner.py:89`，`meeting_agent/router.py:11` | trace 写入 route、reason、threshold、估计 token 和 estimator ID。 |
| `EXTRACT` | `meeting_agent/runner.py:103` | 先建 roster，再走唯一的全文或分段抽取路径。 |
| `RECONCILE` | `meeting_agent/runner.py:123` 调用 `pipeline.reconcile.reconcile()` | 复用既有归并、待办/决策/要点最终化。 |
| `VALIDATE` | `meeting_agent/runner.py:139` 与 `:164` | 第一次确定性校验；若已消耗 Repair，第二次是唯一 final Validate。 |
| `REPAIR` | `meeting_agent/runner.py:143` | 仅当 `ValidationReport.has_repairable_hard_issues` 为真时进入。 |
| 终态 | `meeting_agent/runner.py:172` 至 `:185`，`_failed()` 在 `:248` | 有 active unresolved 进 `HUMAN_REVIEW`；无 unresolved 进 `COMPLETE`；输入/运行不变量失败进 `FAILED`。 |

`EXPORT` 没有出现在 `AgentState`。`meeting_agent/service.py:23` 的 `export_minutes()` 只序列化既有
minutes，不调用模型、Validate 或 Repair；测试 `tests/test_agent_m0.py:349` 验证其不增加 trace 或
repair_count。

## 4. Context Router 与两条实际调用路径

### 4.1 配置和完整规则

配置定义在 `meeting_agent/contracts.py:23` 的 `AgentConfig`，当前环境变量为：

| 配置 | 默认值 | 使用位置 |
|---|---:|---|
| `MEETING_AGENT_FULL_CONTEXT_TOKEN_THRESHOLD` | `6000` | `choose_route()` 的全文/分段阈值。 |
| `MEETING_AGENT_SEGMENT_TARGET_TOKENS` | `1200` | `build_segmented_route()` 的目标段大小。 |
| `MEETING_AGENT_SEGMENT_OVERLAP_UTTERANCES` | `2` | 分段 overlap。 |
| `MEETING_AGENT_CHARS_PER_TOKEN` | `4` | 默认字符估算器和 target token 到字符数的换算。 |
| `MEETING_AGENT_MAX_REPAIR_ITEMS` | `20` | 唯一 Repair batch 容量。 |

规则实现在 `meeting_agent/context.py:31` 与 `meeting_agent/router.py:11`：

1. 没有可用 utterance 时 `ContextAnalysis.context_quality == "insufficient"`，Runner 在
   `meeting_agent/runner.py:85` 进入 `FAILED`，不调用 extractor。
2. 默认估算器为 `len(raw_text) // chars_per_token`；估算器异常时记录
   `unicode_codepoint_upper_bound_v1` 和 `fallback` 状态，保守选择 `segmented`。
3. 正常估算时 `estimated_tokens <= full_context_token_threshold` 选择 `full_context`；等于阈值也走
   全文路径。
4. 正常估算时 `estimated_tokens > full_context_token_threshold` 选择 `segmented`。
5. 缺 speaker 标签或 meeting date 仅使 context 为 `degraded`，不会触发 `FAILED`；见
   `analyze_context()` 的 `quality` 计算，`meeting_agent/context.py:69`。

### 4.2 `full_context` 实际路径

```text
AgentRunner.run()
  -> build_roster(utterances, meta)
  -> extract_full_context(parsed.utterances)
       -> _extract_one("todos", same utterances)
       -> _extract_one("decisions", same utterances)
       -> _extract_one("key_points", same utterances)
  -> reconcile(...)
  -> normalize_and_validate_minutes(...)
```

证据位置：`meeting_agent/runner.py:105` 选择全文路径；
`pipeline/extractors.py:45` 的 `extract_full_context()` 使用一个 `segment_id=None` 的临时输入对象，
并在 `pipeline/extractors.py:77` 的 `_extract_one()` 使用 `full_context.todos`、
`full_context.decisions`、`full_context.key_points` trace stage。它不构造伪 segment，也不产生
`map.*` trace。`tests/test_agent_m0.py:70` 覆盖该断言。

### 4.3 `segmented` 实际路径

```text
AgentRunner.run()
  -> build_segmented_route(parsed, config)
       -> pipeline.preprocess.build_segments(...)
  -> extract_all(segments)
       -> map.todos.S<n> / map.decisions.S<n> / map.key_points.S<n>
  -> reconcile(..., utterances)
  -> normalize_and_validate_minutes(..., raw_text, utterances)
```

证据位置：`meeting_agent/runner.py:112` 调用 `build_segmented_route()` 和既有
`pipeline.extractors.extract_all()`；`meeting_agent/router.py:39` 以 Router 配置调用
`pipeline.preprocess.build_segments()`；`pipeline/extractors.py:135` 将 `segment_ids` 添加到 evidence；
`pipeline/common.py:176` 的 `merge_evidence()` 合并重复 evidence 的 segment IDs。
`tests/test_agent_m0.py:84` 验证最终候选具有 span 和 `segment_ids`，`:338` 验证仅 Router 选中分段时
才出现 `map.*`。

## 5. Evidence 校验与不变量

主入口是 `pipeline.validate.normalize_and_validate_minutes()`（`pipeline/validate.py:40`）；它按
participants、key_points、todos、decisions 四个 section 统一执行 schema、evidence、owner/date、
duplicate/conflict 校验。`AgentRunner._validate()`（`meeting_agent/runner.py:190`）只调用该纯函数。

| 不变量 | 实现位置 | 处理结果 |
|---|---|---|
| 四类 confirmed item 都需要 evidence | `_normalize_evidence()`，`pipeline/validate.py:248` | `evidence=[]` 或空 quote 产生 `EVIDENCE_EMPTY` hard issue。 |
| quote 必须能定位到原文 | `_locate_evidence()`，`:284`；`_quote_candidates()`，`:321` | 找不到为 `EVIDENCE_NOT_FOUND`；多重匹配为 `EVIDENCE_SPAN_AMBIGUOUS`。 |
| 提供 span 时必须精确一致 | `_locate_evidence()`，`:300` 至 `:315` | 强制 `raw_text[char_start:char_end] == quote`，span 必须落在 utterance 行且与 `line_no` 一致；否则 `EVIDENCE_SPAN_MISMATCH`。 |
| 旧 `{quote, line_no}` 可补 span，但不能模糊猜测 | `_quote_candidates()` 与 `_normalized_evidence()`，`:321`、`:345` | 只有唯一候选才生成 normalized `char_start`/`char_end`。 |
| 分段 provenance 不丢失 | `pipeline/extractors.py:135`、`pipeline/common.py:176`、`pipeline/validate.py:345` | `segment_ids` 保存在 normalized evidence，并在重复候选合并时去重。 |
| schema/重复/决策冲突不进入 confirmed | `_validate_schema()`，`:203`；`_validate_duplicates_and_conflicts()`，`:418`；`partition_confirmed_and_unresolved()`，`:81` | hard-invalid item 从 section 中移出，保留在 `quality.unresolved`。 |

`tests/test_agent_m0.py:140` 验证 evidence 自动变为 exact span；`:148` 验证空 evidence 和错误 span
被隔离；`:196` 验证 duplicate 和 decision conflict 不进 confirmed。

## 6. Unknown owner/date 不猜测

owner 的保守解析有两层：

1. `pipeline/roster.py:94` 的 `resolve_person_name()` 调用 `:118` 的 `_match_candidate()`；它只在
   canonical name 或 alias 精确且唯一时返回值，取消了以前的包含匹配和相似度匹配。
2. `pipeline/validate.py:386` 的 `_normalize_owner()` 对不在唯一 roster/alias 中的 owner 置
   `assignee=None`，并发出 `OWNER_NOT_IN_ROSTER` 或 `OWNER_AMBIGUOUS` soft issue。

日期规则在 `pipeline/common.py:96` 的 `parse_due_date()` 和
`pipeline/validate.py:406` 的 `_normalize_due_date()`：`meeting_date is None` 且有相对 `due_raw`
时，`due_date` 被置为 `None`，`due_raw` 保留并产生 `DATE_MISSING_ANCHOR`。系统日期从未作为锚点。

对于“任务和 evidence 合法、但 owner/date 字段未知”的情形，任务可保留为 confirmed，未知字段为
`null`，并形成字段级 unresolved；这与 `docs/09-agent-mvp-architecture.md:160` 的 M0 合约一致。
`tests/test_agent_m0.py:163` 覆盖 owner/date 均不猜测。

## 7. Repair 的调用、计数和第二次不可达性

Repair 的唯一进入点在 `meeting_agent/runner.py:143`：

1. pass 1 的 `ValidationReport.has_repairable_hard_issues` 为真才进入。
2. Runner 先写 `REPAIR` trace，并在调用前执行 `repair_count = 1`（`:145`）。因此 API 失败、JSON
   失败或 patch 失败都会消耗唯一的语义 Repair round。
3. `_build_repair_request()`（`:276`）只收集 repairable hard issue，限制 item 数量，并提供受限
   `source_window`/`allowed_line_nos`。
4. `_repair_invalid_items()`（`:202`）在 fake 模式返回空 patch；真实模式要求模型只能返回 evidence patch。
5. `_apply_repair_patches()`（`:334`）拒绝窗口外 evidence，`_owner_patch_allowed()`（`:394`）要求
   canonical roster 与 quote/speaker 支持，`_date_patch_allowed()`（`:418`）要求已有 meeting date 且
   `parse_due_date(due_raw, meeting_date)` 精确相等。
6. Repair 后代码只执行一次 pass 2 Validate（`meeting_agent/runner.py:164`），然后立即 partition 和
   terminal 决策（`:169` 至 `:185`）。没有循环、递归或第二个 Repair 分支；所以第二次 Repair 不可达。

`tests/test_agent_m0.py:275` 验证多个越权 owner/date patch 被拒绝且调用恰好一次；`:302` 验证 final
Validate 失败进入 `HUMAN_REVIEW` 而不是二次 Repair；`:319` 验证 Repair 异常同样消耗次数。

## 8. unresolved、JSON 和 Markdown 输出

`pipeline.validate.partition_confirmed_and_unresolved()`（`pipeline/validate.py:81`）是隔离边界：

- hard issue 的整条 item 只进入 `quality.unresolved`，不留在 confirmed section；
- unresolved record 由 `_unresolved_record()`（`:446`）保留 `section`、`item_id`、item snapshot、
  issue codes、reason 和 `repair_attempted`；
- top-level section schema 错误保留原始 snapshot；见 `:114`；
- soft owner/date issue 是字段级 unresolved，保留有 evidence 的任务正文，同时把未知字段归一为 `null`。

输出位置：

- JSON：`meeting_agent/service.py:23` 的 `export_minutes(minutes, "json")` 直接序列化完整 minutes，
  因而包含 `quality.unresolved`。
- Markdown：`pipeline/assemble.py:52` 的 `render_markdown()` 在“质量说明”独立输出
  `unresolved [section/item_id] issue_codes: reason`；hard-invalid item 不会出现在正文 section。
- 文件落盘：`AgentService.write_outputs()`，`meeting_agent/service.py:99`；debug artifacts：`:114`。

`tests/test_agent_m0.py:401` 同时断言 HUMAN_REVIEW JSON 含 `unresolved`，Markdown 含对应质量说明。

## 9. CLI、fake、eval 与 sentinel 兼容

| 能力 | 实现/入口 | 兼容证据 |
|---|---|---|
| V2 CLI/API | `pipeline.run.run_pipeline()`，`pipeline/run.py:13` | 签名仍接受 `fake`、`out_dir`、`llm_reduce`、`write`、`debug_artifacts`；内部委托 `AgentService`。 |
| V1 baseline | `pipeline.v1_baseline.run_v1()`，`pipeline/v1_baseline.py:17` | 未接入 AgentRunner；`tests/test_agent_m0.py:380` 断言 V1 输出不含 `agent`。 |
| fake | `AgentService.run_text()`，`meeting_agent/service.py:48` 将 `fake` 传给 Runner；全文/分段 extractor 均继续传递 fake。 | V1、V2、sentinel 的实际命令均以 `--fake` 成功运行。 |
| eval | `evals.run.run_eval()`，`evals/run.py:57` 调用 V2 `run_pipeline()` 和可选 V1 `run_v1()`；trap 在 `evals/run.py:79`、`:88` 计算。 | 全场景 fake 对比执行完成。 |
| sentinel | `evals.run.run_sentinel()`，`evals/run.py:98` | 改名副本后仍经 `run_pipeline(fake=True)` 执行，比较 trap delta 与 todo F1 delta。 |
| trace | `AgentRunner._transition()`，`meeting_agent/runner.py:227` | state、route、repair_count、validation pass 写入原有 `TraceRecorder`。 |

## 10. 已执行测试与退出码

下表记录本次实现期间执行的最终或针对性验证。所有命令退出码均为 `0`。

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_agent_m0.SliceFourCompatibilityTests` | 0 | 5 项通过：纯导出、V2 API/CLI、V1、非法 UTF-8 `FAILED`、unresolved export。 |
| `env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_agent_m0.SliceThreeStateMachineTests` | 0 | 6 项通过：无 Repair、一次 Repair、异常、final Validate、空输入、segmented state/trace。 |
| `env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_*.py'` | 0 | 25 项通过，耗时约 `0.030s`。 |
| `python3 -m pipeline.run mock_data/standup_meeting.txt --fake --out /private/tmp/meeting-agent-m0-final-v2 --debug-artifacts` | 0 | V2 生成 JSON、Markdown、trace 和 debug artifacts；4 todo、1 decision、2 key points。 |
| `MEETING_AGENT_FULL_CONTEXT_TOKEN_THRESHOLD=1 MEETING_AGENT_SEGMENT_TARGET_TOKENS=20 python3 -m pipeline.run mock_data/standup_meeting.txt --fake --out /private/tmp/meeting-agent-m0-final-segmented` | 0 | 强制 `segmented` 路径，生成 JSON/Markdown/trace；4 todo、1 decision、6 key points。 |
| `python3 -m pipeline.v1_baseline mock_data/standup_meeting.txt --fake --out /private/tmp/meeting-agent-m0-final-v1` | 0 | V1 保持可运行；4 todo、1 decision、7 key points。 |
| `env PYTHONDONTWRITEBYTECODE=1 python3 -m evals.run --all --fake --compare-v1 --sentinel --out out/accept_eval`（临时仓库副本） | 0 | 三场景 V1/V2、15 trap 和改名 sentinel 全部执行；详见第 11 节。 |
| `git diff --check` | 0 | M0 工作树 diff 无空白错误。 |
| `git diff --exit-code -- mock_data/*.golden.json` | 0 | golden 无变更。 |

## 11. fake trap 与 sentinel 结果

评测命令在临时仓库副本运行，以避免 `evals.run` 覆盖主工作树的 `evals/REPORT.md`。报告产物为
`/private/tmp/meeting-agent-m0-eval.tHOzXI/evals/REPORT.md`。

### 11.1 fake V1/V2 trap

| 模式 | 通过数 | 总数 | 说明 |
|---|---:|---:|---|
| V1 fake | 2 | 15 | 现有 V1 baseline 对照。 |
| V2 fake | 10 | 15 | 现有 fake 规则桩结构回归；不是实际 LLM 质量结论。 |

未通过的 fake V2 trap 是 `review_meeting` 的 T2/T4，以及 `brainstorm_meeting` 的 T4/T8/T10；
报告的失败说明分别为人名漂移、相对日期、要点收敛/停车场过滤和无标签隐式待办归属。

### 11.2 sentinel

| 场景 | 改名输入 | trap | `trap_delta` | `todo_f1_delta` | warning |
|---|---|---:|---:|---:|---|
| standup_meeting | `renamed_case_1.txt` | 3/3 | 0 | 0.00 | false |
| review_meeting | `renamed_case_2.txt` | 4/6 | 0 | 0.00 | false |
| brainstorm_meeting | `renamed_case_3.txt` | 3/6 | 0 | 0.00 | false |

sentinel 的比较逻辑在 `evals/run.py:98` 至 `:127`；warning 条件为 `trap_delta < 0` 或
`abs(todo_f1_delta) > 0.25`，本次三个场景均未触发。

## 12. golden 完整性

M0 开始与完成检查点的 SHA-256 相同；`git diff --exit-code -- mock_data/*.golden.json` 的退出码为 `0`。

| golden 文件 | 开始前 SHA-256 | 完成后 SHA-256 |
|---|---|---|
| `mock_data/brainstorm_meeting.golden.json` | `41429ecd917038430bf76ec6547a085aac2d452b0bb27ac386d72aa7fc14614e` | `41429ecd917038430bf76ec6547a085aac2d452b0bb27ac386d72aa7fc14614e` |
| `mock_data/review_meeting.golden.json` | `363d21994296de76aa20b8d5358e214fcd0af853302da4ad420a20ec5e3f85b4` | `363d21994296de76aa20b8d5358e214fcd0af853302da4ad420a20ec5e3f85b4` |
| `mock_data/standup_meeting.golden.json` | `ff419769c14efb0d1fdf02a64f034035b85f21ccaecea7da45039fb8a81ea89e` | `ff419769c14efb0d1fdf02a64f034035b85f21ccaecea7da45039fb8a81ea89e` |

`docs/08-agent-mvp-audit.md` 也保持不变，当前 SHA-256 为
`24c422054b5cb74667979204393212c631ec1f98ee851f35c54cad3d95ddde25`。

## 13. 未通过、跳过和未实现的测试

- 已执行的 M0 单元、CLI、fake eval、sentinel 和 golden 检查没有失败项。
- 未运行真实 LLM 两次 `>=12/15`；这是 M1 的质量门槛，不是 M0 的退出条件。当前 fake V2 的
  `10/15` 不能替代该验证，参见 `docs/08-agent-mvp-audit.md:131` 至 `:148`。
- M0.5 Web UI 的粘贴/上传、双栏、evidence 定位和下载 HTTP/UI smoke 未实现，也未测试。
- M2 的 revision、编辑历史、人工 evidence、字段 provenance 和完整审计链未实现，也未测试。
- `docs/12-agent-mvp-acceptance.md` 中的完整场景矩阵是验收规范；当前
  `tests/test_agent_m0.py` 覆盖核心不变量，但尚未为每个表格 ID 建立独立命名 fixture/测试函数。
  这不是本次已执行测试的失败项，而是后续测试可追溯性的缺口。

## 14. 当前已知问题与技术债

| 项目 | 证据位置 | 影响与建议 |
|---|---|---|
| token 估算非模型特定 | `meeting_agent/context.py:87` 的字符估算器；`AgentConfig.chars_per_token` | Router 阈值不是模型请求预算。M1 应以固定模型/配置校准，adapter 超预算应可观测。 |
| 单条超长 utterance 不在内部切分 | `meeting_agent/router.py:39` 复用 utterance 边界 `build_segments()` | 长单行仍可走 segmented Map/Reconcile，但不能保证段大小低于 target；需在不破坏 source span 的前提下单独设计。 |
| 失败 CLI 的呈现仍是适配层异常 | `AgentService.run_path()` 在 `meeting_agent/service.py:65` 已返回 `FAILED`；`pipeline.run.run_pipeline()` 在 `:29` 通过 `require_exportable()` 抛出 | Agent 结果是结构化的，但当前旧 CLI 没有专门的用户友好错误渲染；保持了原 API 失败语义。 |
| 真实质量尚无证据 | `docs/08-agent-mvp-audit.md:131` 至 `:148`；第 11 节 | 不应宣称质量达到 12/15 或有真实提升；留给 M1 的固定配置双跑。 |
| 当前 fake eval 报告缺完整运行 provenance | `docs/08-agent-mvp-audit.md:119` 至 `:123` | M1 应记录模型 ID、config/prompt hash、git SHA、Router 参数和重复运行标识。 |

## 15. M0 验收标准逐项结论

| M0 验收项 | 状态 | 代码与测试证据 |
|---|---|---|
| 复用既有 preprocess/roster/extractors/reconcile/validate/assemble/trace/fake/eval/sentinel | Pass | `AgentRunner` 的 imports 和调用位于 `meeting_agent/runner.py:6` 至 `:16`；V2 入口为 `pipeline/run.py:13`；第 10、11 节命令通过。 |
| 固定状态机，无 `EXPORT` 状态 | Pass | `AgentState`，`meeting_agent/contracts.py:9`；转移，`meeting_agent/runner.py:75` 至 `:185`；`tests/test_agent_m0.py:265`。 |
| 配置化 Router，支持 full_context/segmented | Pass | `AgentConfig.from_env()`，`meeting_agent/contracts.py:41`；`choose_route()`，`meeting_agent/router.py:11`；`tests/test_agent_m0.py:52`、`:84`。 |
| full_context 给三个 extractor 同一全文且没有伪 segment/Map | Pass | `AgentRunner.run()`，`meeting_agent/runner.py:105`；`extract_full_context()`，`pipeline/extractors.py:45`；`tests/test_agent_m0.py:70`。 |
| segmented 复用 Map/Reconcile，保留 line/span/segment IDs | Pass | `meeting_agent/runner.py:112`、`pipeline/extractors.py:14`、`:135`、`pipeline/common.py:176`；`tests/test_agent_m0.py:84`、`:338`。 |
| confirmed 四类结果具有可定位 evidence | Pass | `normalize_and_validate_minutes()`，`pipeline/validate.py:40`；`_locate_evidence()`，`:284`；`tests/test_agent_m0.py:140`。 |
| 空/错误 evidence、schema hard error、重复/冲突不进入 confirmed | Pass | `partition_confirmed_and_unresolved()`，`pipeline/validate.py:81`；`_validate_duplicates_and_conflicts()`，`:418`；测试 `:148`、`:196`、`:209`。 |
| unknown owner/date 为 `null`，不猜测 | Pass | `pipeline/roster.py:94`、`pipeline/validate.py:386`、`:406`；测试 `tests/test_agent_m0.py:163`。 |
| Normalize/Validate 在 Repair 前，只有语义 evidence issue 可 Repair | Pass | `AgentRunner.run()`，`meeting_agent/runner.py:139`、`:143`；`ValidationReport.has_repairable_hard_issues`，`pipeline/validate.py:30`。 |
| 每次运行最多一个 Repair batch，失败也消耗次数 | Pass | `repair_count = 1`，`meeting_agent/runner.py:145`；唯一 branch，`:143`；测试 `tests/test_agent_m0.py:275`、`:302`、`:319`。 |
| unresolved 不静默丢失，并在 JSON/Markdown 独立呈现 | Pass | `pipeline/validate.py:81`、`:446`；`pipeline/assemble.py:52`；`meeting_agent/service.py:23`；测试 `tests/test_agent_m0.py:401`。 |
| 导出不触发模型、Validate 或 Repair | Pass | `export_minutes()`，`meeting_agent/service.py:23`；测试 `tests/test_agent_m0.py:349`。 |
| V1、V2 CLI、fake、eval、sentinel、golden 兼容 | Pass | `pipeline/run.py:13`、`pipeline/v1_baseline.py:17`、`evals/run.py:57`、`:98`；第 10 至 12 节。 |
| 未引入 LangGraph/OpenManus/AutoGen、动态工具、浏览器或联网工具 | Pass（静态范围审查） | 新代码只定义固定函数调用图，核心在 `meeting_agent/runner.py:24`；M0 新增模块没有这些依赖或工具注册。 |
| 真实 LLM 连续两次 `>=12/15` | N/A（M1） | 未执行；明确不作为 M0 gate，见第 13 节。 |
| Web Demo / 完整 Human Review | N/A（M0.5/M2） | 未实现，未纳入 M0。 |

结论：在本审查所列的 M0 核心范围内，没有已执行测试的 Fail 项；M1 真实质量与 M0.5/M2 产品能力
必须保持为后续工作，不能由本次 fake 结果推断完成。

## 16. 建议人工审查的 10 个关键文件

按风险和行为中心性排序，建议优先审查以下 10 个文件：

| 顺序 | 文件 | 人工审查重点 |
|---:|---|---|
| 1 | `meeting_agent/runner.py` | 固定状态迁移、唯一 Repair branch、Repair 失败后的终态、patch 白名单。 |
| 2 | `pipeline/validate.py` | hard/soft issue 分类、evidence span 定位、confirmed/unresolved 分区、重复与决策冲突。 |
| 3 | `meeting_agent/router.py` | 阈值边界、fallback 走 segmented、分段配置是否真正传到既有 segmenter。 |
| 4 | `meeting_agent/context.py` | 纯文本/旧格式适配、context degradation、token 估算的保守行为。 |
| 5 | `pipeline/preprocess.py` | canonical raw text、line/content span、旧 `preprocess(path)` 兼容性。 |
| 6 | `pipeline/extractors.py` | full_context 不产生 Map/伪 segment，segmented evidence 的 `segment_ids`。 |
| 7 | `pipeline/roster.py` | exact-only canonical/alias 归一是否足够保守，owner 不会因相似名字被猜测。 |
| 8 | `pipeline/reconcile.py` | 同行不同 todo 不误合并，decision overturn 不依赖 fixture 专属字符串。 |
| 9 | `meeting_agent/service.py` | `export_minutes()` 纯度、FAILED 输入适配、输出/trace/debug artifact 的边界。 |
| 10 | `tests/test_agent_m0.py` | 25 个契约测试是否覆盖上述不变量，以及 mock 是否过度依赖当前 fake 规则。 |

其次可快速核对 `meeting_agent/contracts.py`（状态与配置合约）和 `pipeline/run.py`（V2 CLI 参数
兼容）；两者较薄，但分别决定公开接口和旧入口行为。

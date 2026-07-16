# 12 · Meeting Minutes Agent MVP 验收标准

> 文档状态：按阶段独立验收。除明确标记为人工检查的 UI 项外，结论必须由测试、命令和产物证明。

## 1. 验收原则与事实基线

1. `docs/08-agent-mvp-audit.md` 是当前事实基线，本轮不改写。
2. M0 验工作流正确性，M0.5 验只读 Web Demo，M1 验真实质量，M2 验完整 Human Review。
3. 后一阶段未通过，不反向否定前一阶段已经满足的退出条件。
4. 三份现有 golden 和 15 个 trap 冻结，不能为 Agent、Router、Web 或质量优化改标注。
5. 每条自动确认的重要结果必须有可定位 evidence；无效内容必须留在 unresolved，不能静默丢失。
6. 原 CLI、V1、fake、eval 和 sentinel 是所有后续阶段的持续回归门禁。

当前已审计基线：

| 项目 | 当前证据 | 用途 |
|---|---:|---|
| fake V1 trap | 2/15 | 结构参考，不代表真实质量 |
| fake V2 trap | 10/15 | M0 兼容回归参考 |
| 真实 V1 trap | 3/15 | 当前单次报告 |
| 真实 V2 trap | 7/15 | 当前单次报告，尚未达到目标 |
| M1 目标 | 连续两次各 >=12/15 | 只阻塞 M1 |

历史 `evals/REPORT_REAL.md` 的 15/15 和 fake 分数都不能替代 M1 的新双跑。M0/M0.5 验收不读取真实
trap 分数；即使仍为 7/15，只要各自契约通过，也可按阶段完成，但不得宣称质量达标。

## 2. 分阶段 Go/No-Go

| 能力门禁 | M0 | M0.5 | M1 | M2 |
|---|---:|---:|---:|---:|
| 固定状态图、Router 两路 | 必须 | 回归 | 回归 | 回归 |
| strict evidence、unknown 不猜 | 必须 | 回归 | 回归 | 回归 |
| 全局 Repair `<=1`、unresolved 隔离 | 必须 | 回归 | 回归 | 回归 |
| legacy CLI/fake/eval/sentinel、golden | 必须 | 回归 | 必须 | 回归 |
| 粘贴/上传、双栏、定位、unresolved、下载 | 不要求 | 必须 | 不阻塞 | 回归 |
| 固定配置真实双跑各 `>=12/15` | **不要求** | **不要求** | 必须 | 回归 |
| revision、编辑历史、人工 evidence、完整审计 | 不要求 | 不要求 | 不要求 | 必须 |

验收记录必须写明通过到哪个阶段，不能只写一个含糊的 “MVP pass”。

## 3. 测试数据

现有 `mock_data/*` 和 golden 继续用于 legacy/质量回归。Agent 工作流另用独立 fixture，不能复制一套
更容易通过的新 golden：

| Fixture | 目的 |
|---|---|
| `short_labeled.txt` | 稳定触发 full_context，包含四类结果及 evidence |
| `long_cross_segment.txt` | 稳定触发 segmented，包含 overlap 和跨段实体/evidence |
| `missing_context.txt` | 缺 speaker/date，含模糊 owner 和相对日期 |
| `invalid_evidence.txt` | fake 返回空 quote、错误 quote 和错误 span |
| table-driven duplicate cases | overlap 重复、同行两个不同 todo、冲突 decision |
| `no_decision.txt` | 明确“不拍板”，验证抗幻觉与 unresolved |

Router 测试通过注入阈值控制，不依赖生产默认值或 fixture 恰好长度。

## 4. M0 · Agent Core 验收

### 4.1 INGEST 与 ContextAnalysis

| ID | 场景 | 必须断言 |
|---|---|---|
| M0-ING-01 | 现有三行头 TXT | title/date/body、speaker、1-based line_no 与旧入口兼容 |
| M0-ING-02 | 普通粘贴文本 | 可解析；缺日期为 `null`，不插入今天 |
| M0-ING-03 | 空或仅空白 | `FAILED`；extractor 调用数为 0 |
| M0-ING-04 | 非法编码或无法建立坐标 | `FAILED`；不替换乱码、不截断后继续 |
| M0-CTX-01 | 标签完整/部分/缺失 | speaker quality 分别稳定且保留可用标签 |
| M0-CTX-02 | 日期存在/缺失/非法 | date status 可解释；未知日期不由系统时钟补全 |
| M0-CTX-03 | 正常 token estimator | 记录 token 数和 estimator ID |
| M0-CTX-04 | 主 estimator 失败 | fallback 成功则 degraded + segmented；都失败则 `FAILED` |

缺 speaker 或日期只能产生 degraded context，不能单独被归类为“上下文不足”并进入 `FAILED`。

### 4.2 Context Router

| ID | Given | Then |
|---|---|---|
| M0-RTR-01 | `estimated_tokens = threshold - 1` | `route=full_context` |
| M0-RTR-02 | `estimated_tokens = threshold` | `route=full_context` |
| M0-RTR-03 | `estimated_tokens = threshold + 1` | `route=segmented` |
| M0-RTR-04 | 修改注入的阈值 | route 随配置变化，证明未硬编码模型上限 |
| M0-RTR-05 | short fixture | 三个 extractor 各收到同一份完整正文；没有 Map/伪 segment 事件 |
| M0-RTR-06 | long fixture | 至少两个 segment，覆盖原文且不静默截断 |
| M0-RTR-07 | overlap evidence | 最终逻辑 evidence 去重，保留全局 span 和全部 segment IDs |
| M0-RTR-08 | 跨段 owner/实体 | 全局 roster/Reconcile 可处理；原 evidence 坐标不被改写 |

### 4.3 抽取与 Reconcile

| ID | 场景 | 必须断言 |
|---|---|---|
| M0-EXT-01 | extractor 返回错误 schema | 工具边界返回结构化 issue，裸 dict 不进入 Assemble |
| M0-EXT-02 | 单 section 模型失败 | 其他 section 继续；失败 section 进入 unresolved，不伪装为空 |
| M0-REC-01 | overlap 同一事项 | 合并为一个 confirmed item，evidence provenance 不丢失 |
| M0-REC-02 | 同一行两个不同 todo | 不因 line_no 相同误合并 |
| M0-REC-03 | proposed 后明确 overturn | 只确认同议题终态，旧结论不泄漏 |
| M0-REC-04 | 两个不同议题 decision | 不互相 supersede；不依赖样例专属字符串 |

### 4.4 Schema、Evidence、Owner、Date、Duplicate

| ID | 场景 | 必须断言 |
|---|---|---|
| M0-VAL-01 | 缺字段或字段类型错误 | 产生稳定 schema issue，不在校验前未捕获异常 |
| M0-VAL-02 | `evidence=[]` 或 quote 为空 | hard issue；item 不进入 confirmed |
| M0-VAL-03 | quote 不在原文 | `EVIDENCE_NOT_FOUND`；item 只在 unresolved |
| M0-VAL-04 | quote 存在但 span/line 错 | `EVIDENCE_SPAN_MISMATCH`；不能模糊接受 |
| M0-VAL-05 | participant/key point/todo/decision | 每个 confirmed item 至少一条 exact evidence |
| M0-VAL-06 | owner 不在 roster 或 alias 多义 | `assignee=null`；产生字段 unresolved，不保留猜测名字 |
| M0-VAL-07 | meeting date 缺失 + 相对 due_raw | `due_date=null`、`due_raw` 保留；系统日期不参与 |
| M0-VAL-08 | 非 ISO date 或与原文冲突 | 确定性归一失败则 `null` + unresolved |
| M0-VAL-09 | 重复/决策冲突仍存在 | hard issue；Assemble 不静默选一条 |

全局证据断言：confirmed 四个 section 的 evidence 分母中，exact quote/span 通过率必须为 100%。

### 4.5 Repair 与 unresolved

| ID | 初次校验/操作 | 必须结果 |
|---|---|---|
| M0-RPR-01 | 全部合法 | Repair 调用 0 次，直接 `COMPLETE` |
| M0-RPR-02 | 一个或多个可修 issue | 所有问题进入同一个 batch；Repair 调用恰好 1 次 |
| M0-RPR-03 | 修复后全部合法 | final VALIDATE 通过，`COMPLETE` |
| M0-RPR-04 | 修复后 evidence 仍无效 | item 不在 confirmed，只在 unresolved；`HUMAN_REVIEW` |
| M0-RPR-05 | Repair timeout/模型错误/非法 JSON | 次数仍为 1；不重试语义 Repair；问题 unresolved |
| M0-RPR-06 | Repair 猜 owner/date | 越权值不应用，字段保持 `null` |
| M0-RPR-07 | invalid item 超 batch 容量 | 溢出项直接 unresolved；全局仍只有一个 Repair round |
| M0-RPR-08 | final VALIDATE 仍有 issue | 只能进 `HUMAN_REVIEW` 或致命时 `FAILED`，不能再进 Repair |

必须同时断言：

- `REPAIR` transition count `<=1`，`VALIDATE` count `<=2`；
- 不存在 `REPAIR -> REPAIR` 或 final VALIDATE 后回到 Repair；
- hard invalid item 不在 confirmed/Markdown 正文，但完整保留 item、issue code、reason 和
  `repair_attempted`；
- soft owner/date unresolved 不会删除已有 evidence 的任务内容；未知字段仍为 `null`；
- 进入 `HUMAN_REVIEW` 后模型调用数不再增加，unresolved 不被自动补全。

### 4.6 状态与独立导出

| ID | 场景 | 必须断言 |
|---|---|---|
| M0-STM-01 | 任一正常运行 | trace 只包含合法迁移并恰好一个终态 |
| M0-STM-02 | 无 unresolved | 终态 `COMPLETE` |
| M0-STM-03 | 有隔离项/字段 | 终态 `HUMAN_REVIEW` |
| M0-STM-04 | 输入或运行不变量致命失败 | 终态 `FAILED`，不伪造 minutes |
| M0-STM-05 | 检查 state enum/trace | 没有 `EXPORT` 状态或 transition |
| M0-EXP-01 | 导出 COMPLETE JSON/Markdown | 格式可解析；兼容顶层 section 存在 |
| M0-EXP-02 | 导出 HUMAN_REVIEW 结果 | confirmed 与 unresolved 分离，invalid 不进正文 |
| M0-EXP-03 | 对同一结果重复导出 | 不调用模型，不增加 state/repair_count，内容等价 |

### 4.7 Legacy 兼容

实施后的以下现有入口必须继续成功：

```bash
python3 -m pipeline.run mock_data/standup_meeting.txt --fake --out out/m0_cli
python3 -m pipeline.run mock_data/standup_meeting.txt --fake --out out/m0_debug --debug-artifacts
python3 -m pipeline.v1_baseline mock_data/standup_meeting.txt --fake --out out/m0_v1
python3 -m evals.run --all --fake --compare-v1 --sentinel --out out/m0_eval
```

验收断言：

- 原参数、主要输出文件名和 fake/real 选择语义保持兼容；不在模型失败时静默切 fake。
- fake V2 trap 不低于当前 10/15 兼容基线；fake 不是质量达标证据。
- 原 sentinel 三场景继续满足当前实现的兼容条件：`warning=false`，即 `trap_delta >= 0` 且
  `abs(todo_f1_delta) <= 0.25`。更严格的逐项门禁必须另行设计，不能冒充现有行为。
- V1 baseline 不经过 Agent Repair 或新校验，不被偷偷改变为 V2。
- `mock_data/*.golden.json` 的内容/hash 与 `docs/08` 审计值一致。

快速 golden 检查：

```bash
git diff --exit-code -- mock_data/*.golden.json
```

本地 diff 不能替代已记录 hash，但任一差异都是 M0 No-Go。

### 4.8 M0 退出判定

第 4.1 至 4.7 节全部通过即为 **M0 Agent Core Accepted**。真实结果低于 12/15 不改变该结论；
验收报告必须附注“真实质量目标尚由 M1 验证”。

## 5. M0.5 · Web Demo 验收

### 5.1 HTTP 与功能

| ID | 操作 | 必须结果 |
|---|---|---|
| M05-WEB-01 | `GET /` | 200，直接显示粘贴、TXT 上传和开始生成 |
| M05-WEB-02 | 提交粘贴文本 | 调用 M0 AgentService，返回可查看结果 |
| M05-WEB-03 | 上传合法 TXT | 内容完整进入同一 AgentService，文件名不改变抽取规则 |
| M05-WEB-04 | 空、非法编码或超限输入 | 明确 4xx/页面错误，不创建伪成功结果 |
| M05-WEB-05 | 打开结果 | 原文与纪要双栏可见，confirmed sections 可扫描 |
| M05-WEB-06 | 点击 evidence | 滚动并高亮 exact quote/span；重复 quote 也定位正确 occurrence |
| M05-WEB-07 | 查看 unresolved | 与 confirmed 分离、只读，展示 issue reason；无伪 evidence 链接 |
| M05-WEB-08 | 下载 JSON/Markdown | media type 和内容正确，均来自同一 AgentResult |
| M05-WEB-09 | 重复下载 | 不调用 Agent/模型，不改变 terminal state 或 repair_count |

### 5.2 浏览器人工检查

- 桌面视口双栏均可滚动，文本、按钮和 evidence 不重叠。
- 窄屏仍能访问完整原文和纪要，长 speaker/任务/文件名不溢出容器。
- evidence 高亮不遮挡原文；定位失败时明确报错，不跳到猜测位置。
- unresolved 视觉上不能被误认为 confirmed。
- JSON 和 Markdown 下载文件均可打开，Markdown 的 invalid item 不在正文章节。

### 5.3 运行与回归

```bash
python3 -m web.app
python3 -m unittest tests.test_web
```

一条命令启动、5.1 自动检查、5.2 人工检查以及 M0/legacy 回归全部通过，即为
**M0.5 Web Demo Accepted**。此阶段不要求编辑、人工 evidence、revision 或真实 12/15。

## 6. M1 · 真实质量验收

### 6.1 固定配置清单

每次运行的 manifest 至少记录：

- git commit、dirty 状态；
- endpoint 类型、精确 model ID；
- temperature、seed（若支持）、timeout、模型档位；
- prompt hash、代码 config hash、LLM Reduce；
- Router threshold、segment 配置、token estimator ID；
- golden hash、run index、开始时间和独立输出目录。

不得记录 API key。run 1 与 run 2 之间上述内容必须完全相同，且两份结果不能互相覆盖。

### 6.2 双跑硬门槛

| ID | 检查 | 通过条件 |
|---|---|---|
| M1-QLT-01 | run 1 | 真实 V2 trap `>=12/15` |
| M1-QLT-02 | run 2 | 真实 V2 trap `>=12/15` |
| M1-QLT-03 | 连续性 | 两次之间 commit/model/config/prompt/golden 均未变化 |
| M1-QLT-04 | 产物 | 两次 minutes、trace、逐 trap 报告和 manifest 分别保留 |
| M1-QLT-05 | grounded | 两次 confirmed evidence 强校验 100%，无 evidence item 为 0 |
| M1-QLT-06 | core regression | M0 contract、CLI/fake/eval 和原 sentinel 继续通过 |
| M1-QLT-07 | 数据完整性 | 三份 golden 和 15 trap 定义无修改 |

报告还应展示现有 evaluator 的 todo、decision、assignee、noise、调用数、token、成本、端到端耗时和
仍失败项，用于诊断；M1 的核心质量退出值仍是两次各 `>=12/15`，不能以平均值替代。

### 6.3 改进实验验收

每个 owner/实体、日期、无决策/evidence、召回/跨距实验都必须：

1. 先新增不依赖真实模型偶然输出的确定性 fixture；
2. 只改变一个可解释策略族；
3. 在同一固定模型配置下比较前后逐 trap 结果；
4. 记录回退和失败项，不通过改 golden、case ID 分支或放宽 evidence 隐藏问题。

只有 6.2 全部通过才是 **M1 Quality Accepted**。一次 12/15、一次 11/15，平均 80%，fake 12/15，
或历史离线 15/15 都是 M1 No-Go；M0/M0.5 状态保持不变。

## 7. M2 · 完整 Human Review 验收

| ID | 场景 | 必须断言 |
|---|---|---|
| M2-REV-01 | 接受一次业务字段编辑 | revision 恰好 +1，旧 revision 可重建 |
| M2-REV-02 | 基于过期 revision 提交 | 拒绝冲突，不静默覆盖新值 |
| M2-HIS-01 | 多次编辑/删除/恢复 | edit history append-only，actor/time/old/new/base revision 完整 |
| M2-EVI-01 | 修改 item 内容/owner/date | 自动 source evidence 深比较不变 |
| M2-EVI-02 | 人工选择原文 evidence | exact span 校验通过，标记 `human`，单独保存 |
| M2-EVI-03 | 人工填写无原文支持字段 | 标记 human assertion，不冒充 extracted/repaired |
| M2-AUD-01 | 检查最终字段 | 可追到 extract、validate/repair 或 human edit 来源 |
| M2-AUD-02 | unresolved 被人工处理 | 原 issue、Repair 结果和人工解决动作均在审计链中 |
| M2-AUD-03 | 导出 revision | JSON/Markdown 同 revision 内容一致且能回指审计记录 |
| M2-BND-01 | 任意人审操作 | 不调用 LLM，不改变原 Agent terminal state，不增加 Repair |

建议测试：

```bash
python3 -m unittest tests.test_review tests.test_audit
```

上述检查以及 M0/M0.5/M1 回归全部通过，才是 **M2 Human Review Accepted**。审计链、revision 或
人工 evidence 任一不完整时，系统保持 M0.5 只读模式，不开放编辑。

## 8. 验收产物

```text
out/acceptance/<candidate-id>/
  m0/
    contract-tests.txt
    legacy-fake-report.md
    sentinel-result.json
    golden-hashes.json
    sample-traces/
  m05/
    http-tests.txt
    ui-checklist.md
    sample-json-and-markdown/
  m1/
    run-1/manifest-and-report
    run-2/manifest-and-report
    comparison.md
  m2/
    review-tests.txt
    audit-chain-sample.json
    revision-export-samples/
```

只要求提交与当前验收阶段相关的目录。截图、README 文案或历史报告不能替代自动测试和真实双跑产物。

## 9. 失败时的明确降级

| 失败门禁 | 结果 |
|---|---|
| M0 Router/evidence/Repair/sentinel 任一失败 | M0 No-Go；继续使用旧 CLI，不降低校验或改 golden |
| M0.5 输入/定位/下载失败 | M0.5 No-Go；保留已通过的 M0 CLI |
| M1 任一次低于 12/15 | M1 No-Go；如实保留技术 Demo 和失败报告，不宣称质量达标 |
| M2 revision/evidence/audit 失败 | M2 No-Go；Web 保持只读，不开放不可信编辑 |

每个阶段的退出条件都是显式边界，不存在无限反思、best-of 评测或“先上线再补证据”的例外。

# 08 · Meeting Minutes Agent MVP 现状审计

> 文档状态：目标设计前的事实基线，审计日期 2026-07-16。\
> 本文区分“当前已实现”和“Agent MVP 目标”，不把设计稿当作现有能力。

## 1. 审计范围与结论

本次完整阅读并交叉核对了 `README.md`、`CLAUDE.md`、`docs/01-07`、
`pipeline/*.py`、`evals/*` 以及 `mock_data/*`。`__pycache__` 是生成的字节码，
不作为行为规格来源。审计期间没有修改现有代码、golden 或报告。

现有项目不是单 prompt demo，也不是开放式 Agent。它已经具备一条纯 Python 的
会议纪要抽取管道：

```text
Preprocess -> Roster -> Map -> Reconcile -> Validate -> Assemble
```

同时保留 V1 单次调用 baseline、V2 多阶段抽取、fake 规则桩、trace、debug artifacts、
golden 对齐、15 个 trap 和改名 sentinel。这些是 Agent MVP 的基础资产，不应重写。

升级方向应是：在现有函数 DAG 外增加显式的上下文分析、可配置路由、有界状态机、
一次定向修复、人工复核和 Web 交互层。Agent 只调用会议纪要领域工具，不获得浏览器、
Python 执行、网络搜索或任意工具注册能力。

## 2. 当前实现的真实能力

| 能力 | 当前事实 | 状态 |
|---|---|---|
| 输入解析 | `pipeline/preprocess.py` 只接受带固定三行头的文件，生成 meta、utterance、segment 和 1-based 原始行号 | 已实现但输入过严 |
| 会议上下文分析 | 仅探测 `has_speaker_labels`，没有 token 规模、日期可信度、标签覆盖率或上下文质量 | 缺失 |
| 短会路径 | `<=1500` 正文字时返回一个 segment，仍执行三类 Map 和同一个 Reconcile；默认/fake 为规则路径，`--llm-reduce on` 可调用 LLM | 部分实现，不是显式 `full_context` |
| 长会路径 | 约 1200 字收段，复制末 2 条 utterance；每段并发执行三类 extractor，再全局归并 | 已有可复用骨架 |
| Roster | 支持带标签和无标签场景、alias 聚类、角色推断及负责人匹配 | 已实现，模糊匹配需收紧 |
| 三类抽取 | todos、decisions、key points 使用独立 prompt/fake 桩 | 已实现 |
| Reconcile | todo 去重、负责人归一、相对日期解析、决策终态、要点过滤；LLM Reduce 可选 | 已实现但有样例特化和冲突风险 |
| Evidence | 候选携带 quote/line_no，最终校验 quote 是否可定位 | 部分实现；空 evidence 列表会漏过校验 |
| Schema 校验 | `_ensure_schema()` 只补顶层默认字段，不校验字段类型、必填值或 evidence 最小数量 | 不完整 |
| Repair | 负责人可被规则置空，坏项直接移入 unresolved | 没有真正的定向 repair，也没有 attempt 计数 |
| Unresolved | 结构为 `{section, item, reason}` | 可用但不足以支持人工复核 |
| 输出 | JSON、Markdown、trace 和可选阶段产物 | 已实现 |
| 用户编辑 | 没有稳定 item ID、不可变 evidence、revision 或 edit patch | 缺失 |
| CLI/fake | V2、V1、fake、LLM Reduce、debug artifacts 均有入口 | 必须保留 |
| 评测 | 三场景 golden、指标、15 trap、V1/V2 对照、改名 sentinel | 已实现但不是 CI gate |

特别需要纠正三个容易误读的点：

1. `pipeline/run.py:42-50` 写了一条名为 `routing` 的 trace，但只记录 segment 数，
   没有 Context Router 或 route 决策。
2. `pipeline/validate.py:10-54` 的 docstring 写“有界修复”，实现中没有调用 repair LLM；
   `fake` 参数也没有改变校验行为。
3. `pipeline/validate.py:77-96` 对空 evidence 列表返回成功，因此“无 evidence 不产出”
   目前不是完整的运行时不变量。

## 3. 现有代码复用矩阵

| 现有模块/资产 | 可直接复用的职责 | Agent MVP 中的处理 | 不能沿用的假设 |
|---|---|---|---|
| `pipeline/preprocess.py` | utterance、line_no、speaker、segment 渲染 | 保留文件入口；增加纯文本解析适配器；把路由从分段中拆出 | 固定三行头、字符阈值等于 token 路由 |
| `pipeline/common.py` | 日期解析、evidence 合并、JSON 容错、相似度 | 复用确定性工具；token estimator 改为可替换且记录版本 | `len/4` 是所有模型的准确 token 数 |
| `pipeline/roster.py` | roster、alias、角色、负责人归一 | 包装为 `build_roster` 和 `reconcile_entities` | 一字不同的人名一定是同一人 |
| `pipeline/extractors.py` | 三个专用 extractor、并发 Map、fake 桩 | full-context 广播全文；segmented 复用段×任务 Map | 单 segment 自动等于完整 Router 语义 |
| `pipeline/reconcile.py` | 去重、owner/date 规整、终态处理、规则兜底 | 复用规则底座，输出稳定 candidate/item ID 和 provenance | 同行 todo 必然重复；“方案A”特例可泛化 |
| `pipeline/validate.py` | quote/line_no、ISO 日期、roster 成员检查 | 拆成无副作用诊断、一次 repair、复检、quarantine | 空 evidence 合法；补默认键等于 schema 校验 |
| `pipeline/assemble.py` | 当前 JSON/Markdown 兼容格式 | 保持旧字段；增加 agent metadata、原始 evidence 和 edit revision | 结果 dict 可以被 UI 任意原地修改 |
| `pipeline/llm.py` | OpenAI-compatible 调用、模型分层、解析重试、trace | 保留适配器；把传输重试与语义 repair 分开计数 | API/JSON retry 是 Agent repair |
| `pipeline/trace.py` | JSONL、阶段/LLM 耗时和 token 估算 | 增加 state transition、route、issue、repair round、outcome | 并发写入顺序代表业务顺序 |
| `pipeline/debug_artifacts.py` | 中间产物落盘 | CLI 调试继续使用，Web 默认关闭敏感原文 dump | trace 可无条件公开 |
| `pipeline/run.py` | 稳定 V2 CLI/API、fake、输出参数 | 入口保持；内部委托 Agent service | Web 再复制一套 pipeline |
| `pipeline/v1_baseline.py` | V1 对照 | 冻结行为，仅做兼容修复 | V1 应获得 Agent 校验或修复能力 |
| `evals/align.py` | golden 对齐和质量指标 | 原样保留并补充独立契约测试 | 对齐成功等于 evidence 已在原文中验证 |
| `evals/traps.py` | 15 个已知失败模式 | 原 trap 不改；新增 Agent fixture 和断言 | 新场景通过修改原 golden 接入 |
| `evals/run.py` | V1/V2 报告、成本、sentinel 入口 | 保留命令；增加可选报告目录、repeat、provenance 和门禁 | 单跑、退出码 0 足以作发布证据 |
| `mock_data/*.golden.json` | 当前质量基准 | 冻结并校验 hash/diff | 为新实现调分或补 UI 字段 |

## 4. 规格与实现差距

### 4.1 路由规格冲突

`docs/02-architecture.md:72-74` 说短会跳过 Map/Reduce，直接单次抽取；
`docs/04-module-specs.md:206-209` 说短会仍执行单段 Map 和规则 Reduce。当前代码实现后者。
Agent MVP 统一口径如下：

- `full_context` 不是 V1 baseline，也不跳过专用 extractor；
- 三个 extractor 各自收到同一份完整文本，不做无意义 chunk；
- 仍执行轻量的实体/重复项规整和统一校验，但不执行跨段 Map/Reduce；
- `segmented` 才执行现有的段×任务 Map 和跨段 Reconcile。

### 4.2 Repair 边界没有兑现

`docs/02:67-70` 和 `docs/04:166-174` 描述了“违规单条回炉一次”，当前实现只降级。
旧规格还没有说明“一次”是每条、每批还是每次运行。MVP 将其收紧为：

- 每次运行最多进入一个 `REPAIR` round；
- 每个 invalid item 在该 round 最多被处理一次；
- repair 后只允许再做一次确定性复检，不能回到第二个 `REPAIR`；
- 无法确认或超出 repair batch 上限的内容进入 `quality.unresolved`。

进入 unresolved 的无效项不得出现在 confirmed 数组或 Markdown 正文章节，但必须完整保留在
JSON `quality.unresolved` 和 Markdown 质量说明中，不能因“过滤”而静默丢失。

### 4.3 校验能力弱于产品承诺

- R1/R2 只检查负责人集合和 ISO 日期类型，不判断“缺失是诚实未知还是遗漏”。
- R3 没有要求 evidence 至少一条。
- R4 实际只检查 superseded 文本是否仍等于另一 conclusion，不能保证同议题终态唯一。
- todo 同行去重可能把两个任务误合；decision/key point 没有完整的重复/冲突门禁。
- schema 只补默认字段，模型返回错误类型时可能在校验前异常。

### 4.4 产品数据契约不足

- `quality.unresolved` 没有稳定 ID、issue code、repair_count、原始值、人工状态。
- 内部 participant 有 evidence，旧最终规格没有承诺保留；UI 无法可靠点击定位。
- 用户编辑和抽取结果共用可变 dict，无法证明原始 evidence 未被覆盖。
- 最终 evidence 只有 quote/line_no，没有 source span、segment provenance 或稳定 evidence ID。

### 4.5 评测与运行观测不足

- `evals.run` 每次无条件覆盖 tracked `evals/REPORT.md`，单 case 也会覆盖。
- trap 失败仍返回 0，不能直接作为 CI gate。
- 报告未记录完整模型 ID、git SHA、prompt/config hash、Router 配置或重复运行编号。
- cost 把规则 Reduce 的 trace 也计为 LLM 调用，并且只加总调用耗时，不是端到端耗时。
- sentinel 只改文件名，且只比较 trap 通过总数和 todo F1；一增一减可能抵消。
- 当前三份 fixture 都没有 unresolved，golden evidence 的 `line_no` 全为 `null`，也没有
  能稳定触发新 token Router 的专用边界数据。

## 5. `7/15` 与 `>=80%` 的差距

采用当前、较晚且由现有 runner 生成的 `evals/REPORT.md` 作为真实基线：

| 口径 | V1 | V2 | 可用于质量结论 |
|---|---:|---:|---|
| 当前 fake | 2/15 | 10/15 | 否，只用于结构回归 |
| 当前真实 LLM | 3/15 | 7/15 | 是，但仅一次运行且 provenance 不完整 |
| `docs/06` M1 目标 | - | 至少 12/15 | 需要两次真实运行验证 |

`7/15 = 46.7%`。15 个 trap 的 80% 是 12 个，因此当前还差至少 5 个稳定通过项，
即 33.3 个百分点。当前真实失败项为：

- review：T2 人名漂移、T3 中段召回、T4 日期、T5 跨距指代、T6 隐式待办；
- brainstorm：T10 无标签负责人、T11 无决策抗幻觉、T4 日期。

`evals/REPORT_REAL.md` 的 15/15 来自较早 `out/eval_real` 留档产物的离线重打分，
格式、时间和来源均不同于当前 runner 生成的报告。它可作为调查线索，不能替代当前基线。
fake 的 10/15 也不能填补真实质量缺口，因为 `docs/05:8-12` 明确 fake 不评抽取质量。

因此当前可以说“V2 相对 V1 在这一次真实运行中通过更多 trap”，不能说已经达到
原 M1 的 80% DoD，也不能在没有新实验前宣称 Agent 提升了抽取质量。

## 6. 可验证的改进方案

### 6.1 冻结基线

1. 冻结三份现有 golden 和 15 个 trap，记录 git blob hash，评测前后检查无 diff。
2. 固定 git SHA、精确模型 ID、endpoint 类型、temperature、LLM Reduce、prompt hash、
   Router 阈值和 token estimator ID；报告不记录 secret。
3. 当前代码连续真实运行两次，分别保存 minutes、trace、逐 trap 和指标，不允许后一次覆盖前一次。
4. 以两次中的下界作为基线，不使用最好一次或历史留档替代。
5. 将两次均通过的 `(case, trap_id)` 交集冻结为 `baseline_stable_passes`；当前公开单跑的
   7 个通过项只作核对，不能替代这个可复现集合。

### 6.2 单变量实验

| 实验组 | 目标 trap | 先做的确定性验证 | 真实实验判定 |
|---|---|---|---|
| A 实体/负责人/未知值策略 | review T2、brainstorm T10 | roster 广播；带标签第一人称归 speaker；无标签只有相邻他称/确认线索才归属，否则 null | 两次目标 trap 均通过，既有通过项不退 |
| B 日期候选保留与确定性归一 | review T4、brainstorm T4 | meeting date 是唯一锚；明确星期/月底/两周内可解析；裸“下周/这周之内”必须 null 且保留 due_raw | 两次目标 trap 均通过，日期表全绿 |
| C 无决策/evidence gate | brainstorm T11 | “不拍板不定方案”不得进入 final；无有效 evidence 的候选只能 quarantine | 两次 T11 均通过，无 evidence 泄漏 |

这三组正好以 5 个 trap 为目标，但只是实验假设，不是质量承诺。若任一组造成已有 trap、
todo F1、decision final accuracy、assignee accuracy 或 noise rate 回退，该实验不成立。
剩余 T3/T5/T6 再按 extractor recall、full-context 广播和跨距 reconcile 分别做单变量实验，
不能同时改多个 prompt 后只报告一个总分。

### 6.3 达线证据

只有同时满足以下条件，才可更新质量结论：

- 固定配置的两次真实运行都 `>=12/15`；
- `baseline_stable_passes` 中的 trap 两次均不退化；当前公开 7 个通过项另列变化说明；
- V2 todo F1、decision final accuracy、assignee accuracy 均不低于同轮 V1；
- V2 noise rate 为 0；
- 最终自动确认项 evidence 精确子串定位率为 100%；
- golden 未修改，原 sentinel 不退化；
- 报告公开两次差异、调用数、token、端到端耗时和仍失败项。

## 7. Web UI 技术方案比较

| 方案 | Python 复用 | 单命令运行 | GitHub 展示 | 交互精度 | 部署复杂度 | 结论 |
|---|---|---|---|---|---|---|
| FastAPI + Jinja/HTMX | 高，直接调用 Agent service | 高，单 Python 进程 | 高，可做完整产品界面 | 高，适合双栏定位、局部刷新、编辑和下载 | 低到中 | 选择 |
| FastAPI + React/Vite | 后端可复用，前端需独立类型/构建 | 中，需构建或双进程开发 | 很高 | 很高 | 中到高 | MVP 过重 |
| Gradio | 高 | 高 | 中，更像模型 demo | 低到中，复杂 evidence 定位和编辑状态不自然 | 低 | 不适合作为目标产品壳 |

选择 **FastAPI + Jinja/HTMX**。理由不是“前端越少越好”，而是 MVP 的核心交互
可以由服务端模板、HTMX 局部轮询和少量本地 JavaScript 完整实现，同时仍只有一个
Python 运行时。HTMX 应固定版本并本地托管，避免演示依赖 CDN。

这会有意扩展 `CLAUDE.md:38` 的旧依赖上限。建议只增加 FastAPI、Uvicorn、Jinja2、
multipart 解析及必要的开发测试依赖，不引入 Node 构建链或前端状态框架。

## 8. 范围边界

MVP 继续不做 ASR、实时录制、用户系统、多租户、数据库、消息队列、日历/邮件/飞书、
联网搜索、长期记忆和大型 Agent 框架。Web 只处理用户本次明确提交的 TXT/文本；
Agent 不能自行读取其他文件、执行代码或访问外部工具。

升级完成后的正确表述应是：

> Meeting Minutes Agent MVP 是对现有 V2 抽取与评测管道的有界编排和产品化封装；
> 它增加路由、校验修复、人审和 UI 能力。抽取质量是否提升，只由固定配置的真实评测证明。

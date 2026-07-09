# 会议纪要提取系统 PoC（V1 → V2）

从会议录音转写文本，输出结构化会议纪要：**参会人（含角色）/ 关键讨论要点 /
待办事项（含负责人与截止时间）/ 决策结论**。

本目录是完整的**实现文档包**：工程师按 docs/ 顺序阅读即可实现，无需口头补充。
mock_data/ 提供三个"带病造"的会议场景与 golden 标注——每个场景都故意埋了
V1（单次 LLM 调用）的已知死穴，评测的核心就是对照 V1/V2 在这些埋点上的表现。

## 快速导航

| 文档 | 内容 | 谁先读 |
|---|---|---|
| docs/01-v1-analysis.md | V1 缺陷分析（按场景），每个缺陷映射到评测埋点 | 所有人 |
| docs/02-architecture.md | V2 架构与数据流（六阶段管道），设计决策与理由 | 所有人 |
| docs/03-data-structures.md | 全部数据结构定义 + JSON 示例（模块间契约） | 实现前必读 |
| docs/04-module-specs.md | 每个模块的实现规格：输入/输出/算法/完整 prompt 模板/假实现 | 实现时逐节对照 |
| docs/05-eval-protocol.md | 评测协议：指标、golden 对齐规则、埋点断言表、报告格式 | 实现评测器时 |
| docs/06-milestones.md | 里程碑切分与每步验收标准（DoD） | 排期时 |
| docs/07-usage.md | 安装、运行、阶段产物、评测命令 | 使用/演示时 |
| mock_data/README.md | 三个场景的埋点索引与设计说明 | 实现评测器时 |

## 三条铁律（实现时不可妥协）

1. **无 evidence 不产出**：每条待办/决策/要点必须带原文引用（quote 为转写文本的
   精确子串）。引不出原文的内容一律不进结果——这是防幻觉的第一道闸。
2. **fake 优先**：所有 LLM 调用点都有规则版假实现（spec 已给出行为定义）。
   先用 fake 跑通全链路和评测器（零 API 成本），再接真模型。
3. **纯 Python，零框架**：不引 LangChain/LangGraph 等编排框架。DAG 就是
   几个函数的调用图。第三方依赖上限：`pydantic`（schema 校验，可选，用
   dataclass+手写校验替代亦可）。

## 技术栈约定

- Python 3.10+；OpenAI 兼容接口（`openai` 包），模型可配（环境变量）
- 输出双格式：结构化 JSON（机器）+ Markdown 纪要（人读，逐条带引文）
- 全项目中文：注释、文档、报告

## 当前实现状态

已按 docs/ 规格完成 PoC 骨架与 fake 全链路：

- `pipeline/`：预处理、Roster、Map 抽取、Reduce/Reconcile、校验、组装输出、V1 baseline、OpenAI 兼容 LLM 封装；
- `evals/`：golden 对齐、trap 断言、V1/V2 对比报告；
- 产物：`*.minutes.json`、`*.minutes.md`、`*.trace.jsonl`；
- 报告：`evals/REPORT.md`。

本机若 `python` 指向 Python 2，请使用 `python3` 运行：

```bash
python3 -m pipeline.run mock_data/standup_meeting.txt --fake
python3 -m evals.run --all --fake --compare-v1
```

查看每阶段中间产物：

```bash
python3 -m pipeline.run mock_data/standup_meeting.txt --fake --out out/demo --debug-artifacts
```

会生成 `out/demo/standup_meeting.debug/`，包含 `01_preprocess.json` 到
`07_final_minutes.md` 以及 `99_trace.jsonl`。完整使用说明见
`docs/07-usage.md`。

最近一次 fake 评测结论：

- V1 trap：2/15；
- V2 trap：10/15；
- `--sentinel` 改名哨兵：三场景 `trap_delta=0`、`todo_F1_delta=0.00`，未发现 meeting_id 依赖漂移；
- 三场景 V2 输出均通过 R3 evidence 子串校验。

最近一次真实 LLM 评测结论（`out/eval_real_clean/`，报告见 `evals/REPORT.md`）：

- V1 trap：3/15；
- V2 trap：7/15；
- 未通过项：`review_meeting` 的 T2/T3/T4/T5/T6，以及 `brainstorm_meeting` 的 T10/T11/T4；
- 三场景 V2 输出均通过 R3 evidence 子串校验；
- MiniMax 等会输出思考内容的 OpenAI 兼容模型已兼容：trace 保留完整 `response_message`，JSON 解析对 `<think>`/`reasoning_details` 做了隔离处理。

真实 LLM 输出存在非确定性；报告应以当前 `evals/REPORT.md` 为准。

fake 模式只代表结构回归与规则桩表现；真实 LLM 质量需配置 `.env` 后运行真实模式评测。
支持变量：`OPENAI_API_KEY / OPENAI_BASE_URL / OPENAI_MODEL / MODEL_SMALL /
MODEL_LARGE / OPENAI_TIMEOUT / REASONING_SPLIT`。

## 一句话架构

```
预处理(纯代码) → Roster参会人注册表(1次LLM) → Map分段×分任务并行抽取(N次小LLM)
  → Reduce全局归并对齐(1-2次LLM+规则) → 校验与修复(规则+有界重试) → 组装输出
```

短会自动退化为「单次调用+校验」（V1 是 V2 的特例），长会才展开完整管道。

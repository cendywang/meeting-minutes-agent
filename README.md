# 会议纪要提取系统 PoC

这是一个从会议转写文本生成结构化会议纪要的 PoC。系统输入一份 `.txt` 转写，输出：

- 参会人列表，并包含角色/职责信息；
- 关键讨论要点，用于还原会议重点；
- 待办事项，并标注负责人、截止时间和原文证据；
- 决策结论，沉淀明确的会议结果。

项目重点不是做一个单 prompt demo，而是验证一套可解释、可评测的会议纪要抽取管道：V2 采用多阶段处理，和 V1 单次 LLM 调用做对照，并用 golden 数据、trap 断言、trace 和防过拟合哨兵来评估结果可信度。

## 快速开始

建议使用项目自己的虚拟环境。当前代码需要 Python 3，本机 `python` 若指向 Python 2，请使用 `python3` 或 `.venv/bin/python`。

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

零成本 fake 模式跑一个会议：

```bash
python3 -m pipeline.run mock_data/standup_meeting.txt --fake --out out/demo
```

生成结果：

```text
out/demo/standup_meeting.minutes.md      # 给人看的最终纪要
out/demo/standup_meeting.minutes.json    # 给系统消费的结构化结果
out/demo/standup_meeting.trace.jsonl     # 阶段耗时、LLM/fake 调用、token 估算
```

查看每个阶段的中间产物：

```bash
python3 -m pipeline.run mock_data/standup_meeting.txt --fake --out out/demo --debug-artifacts
```

会额外生成 `out/demo/standup_meeting.debug/`，包含 `01_preprocess.json` 到 `07_final_minutes.md` 以及 `99_trace.jsonl`。

## 真实 LLM 模式

真实模式读取项目根目录 `.env`。示例：

```env
OPENAI_API_KEY=...
OPENAI_BASE_URL=...
OPENAI_MODEL=...
OPENAI_TIMEOUT=90
```

也可以区分小/大模型：

```env
MODEL_SMALL=...
MODEL_LARGE=...
REASONING_SPLIT=true
```

运行真实模式：

```bash
python3 -m pipeline.run mock_data/standup_meeting.txt --out out/demo_real
```

真实 LLM 输出存在非确定性，偶发格式错误或质量波动属于需要工程加固的范围；报告应以当前重新跑出的结果为准。

## 评测

三份 mock 数据位于 `mock_data/`：

- `standup_meeting.txt`
- `review_meeting.txt`
- `brainstorm_meeting.txt`

每份都有对应 golden 标注。评测会同时检查结构化指标和预设 trap。

fake 结构回归 + V1/V2 对照：

```bash
python3 -m evals.run --all --fake --compare-v1 --out out/eval_check
```

带防过拟合哨兵：

```bash
python3 -m evals.run --all --fake --compare-v1 --sentinel --out out/eval_check_clean
```

真实 LLM 评测：

```bash
python3 -m evals.run --all --compare-v1 --out out/eval_real_clean
```

评测报告：

- `evals/REPORT.md`：主评测报告，包含 V1/V2 指标、trap、成本和失败分析；
- `evals/SENTINEL.md`：防过拟合哨兵说明，用于检查结果是否依赖样例文件名或 meeting_id。

最近一次 fake 评测结论：

- V1 trap：2/15；
- V2 trap：10/15；
- `--sentinel` 改名哨兵：三场景 `trap_delta=0`、`todo_F1_delta=0.00`；
- 三场景 V2 输出均通过 evidence 子串校验。

最近一次真实 LLM 评测结论：

- V1 trap：3/15；
- V2 trap：7/15；
- 三场景 V2 输出均通过 evidence 子串校验。

fake 模式用于结构回归，不代表真实 LLM 抽取质量。真实模式结果受 `.env` 模型配置和模型输出稳定性影响。

## 架构

V2 管道分为六个阶段：

```text
预处理 -> Roster -> Map -> Reduce/Reconcile -> Validate -> Assemble
```

- `Preprocess`：解析会议标题、日期、说话人标签，生成 utterances 和 segments；
- `Roster`：抽取参会人、别名、角色/职责；
- `Map`：按 segment 抽取待办、决策、关键要点候选；
- `Reduce/Reconcile`：跨 segment 去重、归并、规整负责人和日期；
- `Validate`：校验 schema 和 evidence，过滤无法回指原文的内容；
- `Assemble`：输出最终 JSON、Markdown 和 trace。

核心约束：无 evidence 不产出。每条待办、决策、要点都必须带原文精确子串引用，用于降低幻觉风险并支持结果审计。

## 目录结构

```text
pipeline/      # V2 管道、V1 baseline、LLM 封装、输出组装
evals/         # golden 对齐、trap 断言、评测报告生成
mock_data/     # 三个测试会议和 golden 标注
docs/          # 架构、数据结构、模块规格、评测协议、使用说明
requirements.txt
```

更完整的使用说明见 `docs/07-usage.md`。设计背景和模块细节见 `docs/01-v1-analysis.md` 到 `docs/06-milestones.md`。

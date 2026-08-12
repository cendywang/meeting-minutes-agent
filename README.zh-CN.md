# Meeting Minutes Agent｜可信会议纪要智能体

[English](README.md) | [简体中文](README.zh-CN.md)

[![Tests](https://github.com/cendywang/meeting-minutes-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/cendywang/meeting-minutes-agent/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Version](https://img.shields.io/badge/version-v0.1.0-0f766e.svg)](docs/15-v010-release-notes.md)

> **v0.1.0 Technical Preview**

一个把会议转写转换为带可定位原文 evidence 的结构化纪要的有界 Agent PoC。它是本地技术预览，不是生产级系统。

M0 包含可配置 Context Router、`full_context` / `segmented` 抽取、严格 evidence 校验、未知 owner/date 不猜测、
全局最多一次 Repair 和 unresolved 隔离；M0.5 提供只读本地 Web Demo、evidence 定位和 JSON/Markdown 下载。

## Web 预览

<p align="center">
  <img src="docs/assets/02.png" alt="带 evidence 的会议纪要结果页" width="100%">
  <br>
  <em>confirmed 纪要与可定位的原文 evidence 并排展示。</em>
</p>

<details>
  <summary>展开输入流程截图</summary>

  <p align="center">
    <img src="docs/assets/00.png" alt="空白的 Meeting Minutes Agent 输入页" width="100%">
    <br>
    <em>粘贴会议转写、上传 UTF-8 TXT，或加载内置 Demo。</em>
  </p>

  <p align="center">
    <img src="docs/assets/01.png" alt="已加载内置 Demo 转写的输入页" width="100%">
    <br>
    <em>默认 fake 模式无需 API Key，即可运行内置 Demo。</em>
  </p>
</details>

## 三步快速启动

1. `python3 -m venv .venv && source .venv/bin/activate`
2. `pip install -r requirements.txt`
3. `python3 -m web.app`，然后打开 `http://127.0.0.1:8000`

> **Web 默认是 Fake 模式**（`MEETING_WEB_FAKE=true`）。  
> Fake 是对着 `mock_data/` 的确定性规则桩，适合演示和结构回归，**不适合真实 ASR / 真实会议质量**。  
> 首页右上角会显示 `Fake mode` 或 `LLM mode`。要用真模型：
>
> ```bash
> MEETING_WEB_FAKE=false python3 -m web.app
> ```
>
> 请先配置 `.env`（`OPENAI_API_KEY`、`OPENAI_BASE_URL`、`OPENAI_MODEL` 等）。未配置时请保持 Fake，并加载内置 Demo。

CLI（需要规则桩时显式加 `--fake`）：

```bash
python3 -m pipeline.run mock_data/standup_meeting.txt --fake --out out/demo
```

fake V2 的 `10/15` 仅代表 mock 数据上的确定性结构回归，**不代表真实质量**。当前记录的真实 V2 基线仍为
`7/15`；M1 的真实 `12/15` 目标尚未执行。本项目不是生产级系统或公网部署方案。发布范围和限制见
[docs/15-v010-release-notes.md](docs/15-v010-release-notes.md)。

## 项目差异

- **Evidence-grounded**：confirmed 结果必须带有能定位到原文精确 span 的 evidence。
- **Unknown stays unknown**：原文无法支持 owner 或 date 时，字段保持 `null`，不猜测。
- **Bounded repair**：全局最多执行一个 Repair batch，且只处理符合条件的校验失败。
- **Context-aware routing**：可配置 Router 为短转写选择 `full_context`，为长转写选择 `segmented` Map/Reconcile。
- **Explicit unresolved**：未确认内容进入 `quality.unresolved` 隔离，绝不静默升级或丢弃。

## Agent Core

```mermaid
stateDiagram-v2
    [*] --> INGEST
    INGEST --> ANALYZE_CONTEXT
    ANALYZE_CONTEXT --> ROUTE
    ROUTE --> EXTRACT
    EXTRACT --> RECONCILE
    RECONCILE --> VALIDATE
    VALIDATE --> COMPLETE: 校验通过
    VALIDATE --> REPAIR: 可修复问题，仅一次
    VALIDATE --> HUMAN_REVIEW: unresolved
    REPAIR --> COMPLETE: 最终校验通过
    REPAIR --> HUMAN_REVIEW: 仍 unresolved
    INGEST --> FAILED: 输入无效
    EXTRACT --> FAILED: 三个 section 均失败
```

## 命令行使用

项目需要 Python 3。本机 `python` 若指向 Python 2，请使用 `python3` 或 `.venv/bin/python`。

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 -m pipeline.run mock_data/standup_meeting.txt --fake --out out/demo
```

输出文件：

```text
out/demo/standup_meeting.minutes.md      # 给人看的最终纪要
out/demo/standup_meeting.minutes.json    # 给系统消费的结构化结果
out/demo/standup_meeting.trace.jsonl     # 阶段耗时、LLM/fake 调用、token 估算
```

查看中间产物：

```bash
python3 -m pipeline.run mock_data/standup_meeting.txt --fake --out out/demo --debug-artifacts
```

会额外生成 `out/demo/standup_meeting.debug/`，包含 `01_preprocess.json` 到 `07_final_minutes.md` 和 `99_trace.jsonl`。

## Web Technical Preview

M0.5 是只读本地 Web Demo，直接调用现有 `AgentService`，不复制抽取流程，也不提供编辑、人工 evidence、
revision 或数据持久化。

```bash
python3 -m web.app
```

默认监听 `127.0.0.1:8000`，支持：

- 粘贴会议转写或上传 UTF-8 `.txt`；
- 加载 `mock_data/standup_meeting.txt` 内置 Demo；
- 查看实际 Agent 阶段、route、终态和 Repair 次数；
- 点击 confirmed item 的来源，按最终 `char_start` / `char_end` 高亮原文；
- 单独查看 unresolved，下载 JSON 或 Markdown，且不会重新运行 Agent。

**再次强调：`python3 -m web.app` 默认 Fake。** 真实模式必须显式 `MEETING_WEB_FAKE=false` 并配置模型环境变量；无 `.env` 时请用 Fake + 内置 Demo。Web 会去除 UTF-8 BOM、把 CRLF/CR 规范为 LF，并按 canonical 文本检查默认 120000 字符上限；可通过 `MEETING_WEB_MAX_TRANSCRIPT_CHARS` 和 `MEETING_WEB_PORT` 配置上限与端口。

30–60 秒录制脚本和本地录屏说明见 [docs/14-m05-demo-recording.md](docs/14-m05-demo-recording.md)。

## 真实 LLM 模式

真实模式读取项目根目录 `.env`：

```env
OPENAI_API_KEY=...
OPENAI_BASE_URL=...
OPENAI_MODEL=...
OPENAI_TIMEOUT=90
```

可选的大小模型配置：

```env
MODEL_SMALL=...
MODEL_LARGE=...
REASONING_SPLIT=true
```

```bash
python3 -m pipeline.run mock_data/standup_meeting.txt --out out/demo_real
```

真实 LLM 输出有非确定性。应在固定模型和配置下重新运行并报告结果。

## 评测

`mock_data/` 包含 `standup_meeting.txt`、`review_meeting.txt` 和 `brainstorm_meeting.txt`，每份都有 golden 标注。评测检查结构化指标和预设 trap。

```bash
# fake 结构回归与 V1/V2 对照
python3 -m evals.run --all --fake --compare-v1 --out out/eval_check

# 改名输入的防过拟合 sentinel
python3 -m evals.run --all --fake --compare-v1 --sentinel --out out/eval_check_clean

# 真实模型评测
python3 -m evals.run --all --compare-v1 --out out/eval_real_clean
```

- `evals/REPORT.md`：V1/V2 指标、trap、成本和失败分析。
- `evals/SENTINEL.md`：文件名和 meeting ID 依赖的防过拟合哨兵说明。

最近记录的 fake 评测：V1 trap `2/15`、V2 trap `10/15`；改名 sentinel 三场景均为 `trap_delta=0`、`todo_F1_delta=0.00`，且 V2 输出都通过 evidence 子串校验。

最近记录的真实 LLM 评测：V1 trap `3/15`、V2 trap `7/15`，且 V2 输出都通过 evidence 子串校验。

fake 模式只用于结构回归，不代表真实 LLM 抽取质量。真实结果受 `.env` 模型配置和模型稳定性影响。

## 架构

```text
预处理 -> Roster -> Map -> Reduce/Reconcile -> Validate -> Assemble
```

- `Preprocess`：解析会议标题、日期和说话人标签，生成 utterances 和 segments。
- `Roster`：抽取参会人、别名、角色/职责。
- `Map`：按 segment 抽取待办、决策和关键要点候选。
- `Reduce/Reconcile`：跨 segment 去重、归并，规整负责人和日期。
- `Validate`：校验 schema 和 evidence，过滤无法回指原文的输出。
- `Assemble`：输出最终 JSON、Markdown 和 trace。

核心约束：无 evidence 不产出。每条待办、决策和要点都必须带原文精确子串引用，以降低幻觉并支持审计。

## 目录结构

```text
pipeline/      # V2 管道、V1 baseline、LLM 封装、输出组装
meeting_agent/ # 有界 Agent Core、Router、Repair 与独立导出
web/           # M0.5 FastAPI/Jinja/原生 JavaScript 只读 Demo
evals/         # golden 对齐、trap 断言、评测报告生成
mock_data/     # 三个测试会议和 golden 标注
docs/          # 架构、数据结构、模块规格、评测协议、使用说明
requirements.txt
```

更完整的使用说明见 [docs/07-usage.md](docs/07-usage.md)。设计背景和模块细节见 [docs/01-v1-analysis.md](docs/01-v1-analysis.md) 到 [docs/06-milestones.md](docs/06-milestones.md)。

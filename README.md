# 会议纪要提取系统 PoC

> **v0.1.0 Technical Preview**

一个把会议转写转换为带可定位原文证据的结构化纪要的有界 Agent PoC。

M0 已具备 Context Router、`full_context` / `segmented` 抽取、strict evidence 校验、未知 owner/date 不猜测、
全局最多一次 Repair 与 unresolved 隔离；M0.5 已具备只读本地 Web Demo、evidence 定位和 JSON/Markdown
下载。它是技术预览，不是生产级系统。

Web UI 截图/GIF 占位路径：`docs/assets/v010-web-preview.gif`（发布前按
[`docs/14-m05-demo-recording.md`](docs/14-m05-demo-recording.md) 替换为仅含内置 demo 的录屏产物）。

## 三步快速启动

1. `python3 -m venv .venv && source .venv/bin/activate`
2. `pip install -r requirements.txt`
3. `python3 -m web.app`，然后打开 `http://127.0.0.1:8000`

Web 默认运行 fake 模式，无需 API Key；也可执行
`python3 -m pipeline.run mock_data/standup_meeting.txt --fake --out out/demo` 查看 CLI 输出。

fake V2 的 `10/15` 仅代表 mock 数据上的确定性结构回归，**不代表真实质量**。当前记录的真实 V2 基线仍为
`7/15`；M1 的真实 `12/15` 目标尚未执行。本项目不应被视为生产级系统或公网部署方案。更多发布边界见
[`docs/15-v010-release-notes.md`](docs/15-v010-release-notes.md)。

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

## Web Technical Preview

M0.5 提供一个只读的本地 Web Demo。它直接调用现有 `AgentService`，不会复制抽取流程，也不提供编辑、
人工补 evidence、revision 或数据持久化。

安装依赖并激活前述虚拟环境后，一条命令启动：

```bash
python3 -m web.app
```

默认只监听 `127.0.0.1:8000`。打开 `http://127.0.0.1:8000` 后可以：

- 粘贴会议转写，或上传 UTF-8 `.txt`；
- 使用“加载内置 Demo”查看仓库自带的 `mock_data/standup_meeting.txt`；
- 查看真实 Agent trace 中的阶段、route、终态和 Repair 次数；
- 在原文/纪要双栏中点击 confirmed item 的来源，按最终 `char_start`/`char_end` 高亮原文；
- 单独查看 unresolved，并下载当前运行的 JSON 或 Markdown。下载不会重新执行 Agent。

Web 默认使用 fake 模式，确保没有 `.env` 时也可本地演示。真实模式需明确设置
`MEETING_WEB_FAKE=false` 并配置“真实 LLM 模式”所需环境变量。输入不会被截断；Web 会先去除 UTF-8 BOM
并把 CRLF/CR 规范为 LF，再按该 canonical 文本检查默认 120000 字符上限（可通过
`MEETING_WEB_MAX_TRANSCRIPT_CHARS` 配置）。上传时另有同等规模的 UTF-8 字节读取保护，不影响最终字符
限制。端口可通过 `MEETING_WEB_PORT` 配置。

30–60 秒录制脚本和本地录屏说明见 `docs/14-m05-demo-recording.md`。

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
meeting_agent/ # 有界 Agent Core、Router、Repair 与独立导出
web/           # M0.5 FastAPI/Jinja/原生 JavaScript 只读 Demo
evals/         # golden 对齐、trap 断言、评测报告生成
mock_data/     # 三个测试会议和 golden 标注
docs/          # 架构、数据结构、模块规格、评测协议、使用说明
requirements.txt
```

更完整的使用说明见 `docs/07-usage.md`。设计背景和模块细节见 `docs/01-v1-analysis.md` 到 `docs/06-milestones.md`。

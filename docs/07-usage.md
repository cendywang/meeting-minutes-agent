# 07 · 使用说明

本文面向演示与日常运行，说明如何安装、运行单个会议、查看阶段产物、跑评测。

## 1. 环境准备

```bash
cd /Users/cendy/Developer/meeting-minutes-agent
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

真实 LLM 模式读取项目根目录 `.env`：

```env
OPENAI_API_KEY=...
OPENAI_BASE_URL=...
OPENAI_MODEL=...
OPENAI_TIMEOUT=90
```

也可以分别配置：

```env
MODEL_SMALL=...
MODEL_LARGE=...
REASONING_SPLIT=true
```

## 2. 运行单个会议

零成本 fake 模式：

```bash
.venv/bin/python -m pipeline.run mock_data/standup_meeting.txt --fake --out out/demo
```

真实 LLM 模式：

```bash
.venv/bin/python -m pipeline.run mock_data/standup_meeting.txt --out out/demo_real
```

输出：

```text
out/demo/
  standup_meeting.minutes.json
  standup_meeting.minutes.md
  standup_meeting.trace.jsonl
```

## 3. 查看每阶段产物

加 `--debug-artifacts`：

```bash
.venv/bin/python -m pipeline.run mock_data/standup_meeting.txt --fake --out out/demo --debug-artifacts
```

会额外生成：

```text
out/demo/standup_meeting.debug/
  01_preprocess.json
  02_roster.json
  03_map_candidates.json
  04_reduce_reconcile.json
  05_assembled_pre_validate.json
  06_final_minutes.json
  07_final_minutes.md
  99_trace.jsonl
```

各文件含义：

- `01_preprocess.json`：会议元数据、分段、发言列表。
- `02_roster.json`：参会人、别名、角色、参会人阶段 warning。
- `03_map_candidates.json`：Map 阶段抽出的待办/决策/要点候选。
- `04_reduce_reconcile.json`：Reduce/Reconcile 后的待办/决策/要点。
- `05_assembled_pre_validate.json`：组装后、校验前的完整纪要。
- `06_final_minutes.json`：最终 JSON。
- `07_final_minutes.md`：最终 Markdown。
- `99_trace.jsonl`：阶段耗时、LLM 调用、token 估算、完整模型返回。

## 4. 跑评测

fake 结构回归 + V1 对照 + 防过拟合哨兵：

```bash
.venv/bin/python -m evals.run --all --fake --compare-v1 --sentinel --out out/eval_check_clean
```

真实 LLM 评测：

```bash
.venv/bin/python -m evals.run --all --compare-v1 --out out/eval_real_clean
```

评测时也可落阶段产物：

```bash
.venv/bin/python -m evals.run --all --fake --compare-v1 --debug-artifacts --out out/eval_debug
```

报告：

```text
evals/REPORT.md
evals/SENTINEL.md
```

## 5. 输入格式

带说话人标签：

```text
会议：会议标题
日期：2026-07-08（星期三）
---
[00:00:10] 张伟: 大家开始。
[00:00:25] 刘洋: 我下周三之前把报告发出来。
```

无说话人标签：

```text
会议：会议标题
日期：2026-07-09（星期四）
---
我是运营这边的阿凯，今天讨论拉新玩法。
叫我小婷就行，视觉和交互的活都归我。
```

硬要求：正文中每条最终待办/决策/要点都必须能找到原文精确子串作为 evidence。


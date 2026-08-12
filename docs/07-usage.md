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
  00_normalize.json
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

- `00_normalize.json`：输入格式检测与是否规则转换为 Canonical。
- `01_preprocess.json`：会议元数据、分段、发言列表。
- `02_roster.json`：参会人、别名、角色、参会人阶段 warning。
- `03_map_candidates.json`：Map 阶段抽出的待办/决策/要点候选。
- `04_reduce_reconcile.json`：Reduce/Reconcile 后的待办/决策/要点。
- `05_assembled_pre_validate.json`：组装后、校验前的完整纪要。
- `06_final_minutes.json`：最终 JSON。
- `07_final_minutes.md`：最终 Markdown。
- `99_trace.jsonl`：阶段耗时、LLM 调用的 token 估算与内容 hash（默认不落完整模型返回）。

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
out/<eval-dir>/REPORT.md          # 默认产物（本仓库不再默认覆盖 tracked 报告）
evals/SENTINEL.md                 # 哨兵说明（若启用 --sentinel）
```

如需同步覆盖仓库内历史报告文件，显式加 `--write-tracked-report`。

## 5. 输入格式

管道在 `INGEST` 开头先做一次确定性 **NORMALIZE**（规则检测 + 必要时规则转换，不调用 LLM），
再进入原有 `parse_transcript`。见 [docs/10](10-agent-state-machine.md) 与下文 §5.1–5.3。

### 5.1 Canonical（推荐 / mock_data 形态）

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

### 5.2 常见 ASR 分行导出（自动转换）

部分会议 ASR / 说话人分离工具导出为「说话人行 + 下一行正文」：

```text
说话人 1 00:52
测试信号，Alpha 组听得到吗？

测试员甲 00:59
听得到，请继续。
```

或：

```text
00-04 产品同步样例会

发言人 1  00:00:00
刚才掉线了，抱歉。
```

NORMALIZE 会将其转为 Canonical 发言行（`[HH:MM:SS] 姓名: 正文`），**逐字保留正文**，不润色、
不纠错、不合并碎句。缺会议头时补最小头信息；无可用日期时 `date_status=missing`。
转换审计写入 `minutes.agent.normalize` 与 trace 的 `agent.normalize`。

### 5.3 未识别格式

既非 Canonical、也不匹配已知 ASR 分行模式时，按无标签纯文本继续，并在 normalize
结果中标记 `format=plain_unlabeled` 与 warning；不调用 LLM 猜测结构。

硬要求：正文中每条最终待办/决策/要点都必须能找到（NORMALIZE 之后）原文精确子串作为 evidence。

## 6. 纪要 v2（Grounded Claims / Narrative）

契约见 [`docs/16-grounded-claims-narrative.md`](16-grounded-claims-narrative.md)。Agent 跑完后 minutes 会附带：

- `claims` / `synthesis` / `narrative` / `narrative_markdown`
- `quality.run_status` / `quality_status` / `review_status`
- `proposals`（未升格为最终决策的提议，进入 claim type=`proposal`）

离线从已有 JSON 再生成叙事：

```bash
.venv/bin/python -m meeting_agent.offline_narrative out/demo/standup_meeting.minutes.json --profile project_standup --out out/narrative
```

真人 summary 对照包（不是 golden）：[`evals/reference_packs/`](../evals/reference_packs/)。

真实转写只放本地 `data/`（gitignore）；公开仓仅 `data/README.md`。

## 7. LLM debug dump

默认**不**落盘。需要排障时：

```bash
LLM_DEBUG_DUMP=1 LLM_DEBUG_TTL_HOURS=24 .venv/bin/python -m pipeline.run mock_data/standup_meeting.txt
```

写入 `out/llm_debug/`（可用 `LLM_DEBUG_DIR` 改路径）。即使开启也只写 **hash/计数/错误类别**，
不写 prompt/回复正文前缀；文件权限 `0600`。TTL 在每次 `llm_call` 与导出时也会清理。

默认 `*.trace.jsonl` 对 `kind=llm` 同样只保留 token 估算、字符数、sha256、模型与错误摘要，
不落完整 messages / response_message / raw_content（见 docs/10）。


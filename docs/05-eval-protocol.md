# 05 · 评测协议

评测回答一个问题：**V1 在哪些已知死穴上失分，V2 修回了多少，代价是什么**。
产出对比报告，而不是单一分数。

## 1. 双模式

- `--fake`：全链路规则桩，零 API 成本。用途：结构正确性回归（每次改代码必跑）。
  fake 模式**不评抽取质量**，只断言：管道跑通、输出 schema 合法、R3 evidence
  校验通过、评测器本身工作。
- 真实模式：接真模型跑三场景，输出质量指标与 trap 表。温度 0；建议跑 2 遍观察
  非确定性（报告标注两遍差异）。

## 2. 对齐规则（输出 ↔ golden）

- **待办**：候选匹配分 = max(evidence 引文重叠, task 文本相似度)；
  `difflib.SequenceMatcher.ratio()`，阈值 0.55；贪心一对一匹配（按分降序）。
  匹配上的再评字段：assignee 与 golden 完全一致（None 也须一致）才计对；
  due_date 精确等值（ISO 字符串或双 None）。
- **决策**：conclusion 相似度 ≥0.5 计命中。**终态正确率**额外要求：
  golden.superseded 中的历史提议，不得出现在输出的 decisions[].conclusion 里
  （出现即"把中间态当结论"，该条计错——这是 T1 的判定核心）。
- **参会人**：canonical 或任一 alias 命中 golden 姓名即算人对；
  角色正确 = golden role 的关键词（"/"分隔的任一段）出现在输出 role 中。
- **要点**：覆盖率 = golden 要点被命中的比例（相似度 ≥0.45，要点表述自由度大，
  阈值刻意放宽）；**噪声率** = 输出要点命中场景噪声黑名单（见各场景 golden
  trap_notes）的比例，应为 0。

## 3. 指标

| 指标 | 定义 |
|---|---|
| todo_recall / precision / F1 | 基于 §2 匹配 |
| assignee_acc | 匹配上的待办中负责人正确比例 |
| due_acc | 匹配上的待办中截止日期正确比例 |
| decision_recall | golden 决策命中率 |
| decision_final_acc | 终态正确率（含"不把中间态当结论"） |
| participant_f1 / role_acc | 参会人与角色 |
| keypoint_coverage / noise_rate | 要点覆盖与噪声 |
| cost | LLM 调用次数 / 估算 token / 端到端耗时（读 trace.jsonl） |

## 4. Trap 断言表（报告的灵魂）

评测器为每个场景执行 mock_data/README.md 中登记的 trap 断言，输出
V1/V2 两列打勾表。断言写成确定性谓词，例：

```
T1  输出 decisions 存在含「灰度双写」的终态；且不存在含「全量停机」的终态；
    且某终态的 superseded 含「全量停机」相关表述
T2  participants 存在 canonical=张伟 且 aliases 含（张委 或 张维）；
    容量评估/详细设计相关待办的 assignee 均为 张伟 或 刘洋（按 golden）
T3  存在 task 含「容量评估」的待办，assignee=刘洋，due_date=2026-07-15
...（完整清单见 mock_data/README.md，评测器逐条实现为函数）
```

## 5. 报告格式 `evals/REPORT.md`

```
## 场景 × 指标总表          （V1 / V2 两列）
## Trap 打勾表              （trap_id × V1✓✗ × V2✓✗ × 备注）
## 成本对比                 （调用数 / token / 耗时）
## 失败分析                 （V2 仍失分的 trap：原因归类——抽取漏 / 归并错 / 校验误伤）
## 两遍差异（真实模式）      （非确定性观察）
```

## 6. 判定基线（M2 里程碑的验收线）

- fake 模式：三场景管道全通过、schema/R3 全绿（硬性）；
- 真实模式：V2 的 trap 通过数 **严格大于** V1；todo_F1、decision_final_acc、
  assignee_acc 三项 V2 ≥ V1；V2 noise_rate = 0；
- V2 不达线时：失败分析必须给出归因，禁止调 golden 迁就实现。

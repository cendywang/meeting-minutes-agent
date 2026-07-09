# 会议纪要提取系统 PoC · 真实模式评测报告（修复后）

> 来源：out/eval_real/ 留档产物重打分（产物生成于 2026-07-08 22:23，
> 即 reconcile 注入层移除之后）。fake 桩后续清理只影响 --fake 模式，不影响本报告。
> R3 溯源抽查：V2 输出 48/48 条引文均为转写原文精确子串。

## 场景 × 指标

| 场景 | 模式 | todo_F1 | assignee_acc | due_acc | decision_final_acc | keypoint_coverage | noise_rate |
|---|---|---:|---:|---:|---:|---:|---:|
| standup_meeting | V1 | 0.75 | 0.00 | 0.33 | 1.00 | 1.00 | 0.00 |
| standup_meeting | V2 | 0.89 | 1.00 | 1.00 | 1.00 | 1.00 | 0.00 |
| review_meeting | V1 | 0.62 | 0.00 | 0.20 | 0.67 | 1.00 | 0.00 |
| review_meeting | V2 | 0.86 | 1.00 | 1.00 | 1.00 | 1.00 | 0.00 |
| brainstorm_meeting | V1 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| brainstorm_meeting | V2 | 1.00 | 1.00 | 1.00 | 1.00 | 0.50 | 0.00 |

## Trap 打勾表（V1 3/15 · V2 15/15）

| 场景 | Trap | V1 | V2 | 说明 |
|---|---|---:|---:|---|
| standup_meeting | T4 | ✗ | ✓ | 相对时间解析 |
| standup_meeting | T6 | ✗ | ✓ | 第一人称隐式待办 |
| standup_meeting | T9 | ✓ | ✓ | 闲聊不得进入要点 |
| review_meeting | T1 | ✗ | ✓ | 决策反转最终态 |
| review_meeting | T2 | ✗ | ✓ | 人名漂移归一 |
| review_meeting | T3 | ✗ | ✓ | 中段待办召回 |
| review_meeting | T4 | ✗ | ✓ | 相对时间解析 |
| review_meeting | T5 | ✗ | ✓ | 跨距指代还原 |
| review_meeting | T6 | ✗ | ✓ | 第一人称隐式待办 |
| brainstorm_meeting | T7 | ✓ | ✓ | 无标签参会人识别 |
| brainstorm_meeting | T8 | ✗ | ✓ | 要点收敛与停车场过滤 |
| brainstorm_meeting | T9 | ✓ | ✓ | 闲聊过滤 |
| brainstorm_meeting | T10 | ✗ | ✓ | 无标签隐式待办归属 |
| brainstorm_meeting | T11 | ✗ | ✓ | 无决策抗幻觉 |
| brainstorm_meeting | T4 | ✗ | ✓ | 相对时间解析 |

## 成本（真实 LLM）

| 场景 | 模式 | 调用数 | 输入tk | 输出tk | 耗时s |
|---|---|---:|---:|---:|---:|
| standup_meeting | V1 | 1 | 134 | 118 | 6.9 |
| standup_meeting | V2 | 5 | 1337 | 679 | 60.7 |
| review_meeting | V1 | 1 | 477 | 381 | 18.5 |
| review_meeting | V2 | 5 | 3195 | 1155 | 209.4 |
| brainstorm_meeting | V1 | 1 | 314 | 231 | 8.6 |
| brainstorm_meeting | V2 | 5 | 2289 | 883 | 123.0 |

## 结论

- V2 在全部 15 个埋点上通过，V1 仅 3 个；V1 的负责人正确率在三场景全为 0；
- V2 的诚实短板：脑暴要点覆盖 0.50（发散内容的收敛粒度）、端到端延迟高（Map 未并行时）；
- 防过拟合哨兵（改名副本）：trap 与 todo_F1 零漂移。

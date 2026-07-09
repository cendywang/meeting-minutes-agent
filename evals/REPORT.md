# 会议纪要提取系统 PoC 评测报告

- 生成时间：2026-07-08 23:04:35
- 模式：真实 LLM
- 对比 V1：是

## 场景 × 指标总表

| 场景 | 模式 | todo_F1 | assignee_acc | due_acc | decision_recall | decision_final_acc | participant_F1 | role_acc | keypoint_coverage | noise_rate |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| brainstorm_meeting | V1 | 0.44 | 0.50 | 0.50 | 0.00 | 0.00 | 1.00 | 1.00 | 0.00 | 0.00 |
| brainstorm_meeting | V2 | 0.40 | 0.00 | 1.00 | 0.00 | 0.00 | 1.00 | 1.00 | 0.25 | 0.00 |
| review_meeting | V1 | 0.75 | 0.00 | 0.33 | 1.00 | 1.00 | 1.00 | 0.83 | 0.40 | 0.00 |
| review_meeting | V2 | 0.29 | 0.00 | 0.00 | 1.00 | 1.00 | 1.00 | 0.83 | 0.60 | 0.00 |
| standup_meeting | V1 | 1.00 | 0.00 | 0.25 | 0.00 | 0.00 | 1.00 | 1.00 | 1.00 | 0.00 |
| standup_meeting | V2 | 0.89 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 0.00 |

## Trap 打勾表

| 场景 | Trap | V1 | V2 | 备注 |
|---|---|---:|---:|---|
| standup_meeting | T4 | ✗ | ✓ | 相对时间解析 |
| standup_meeting | T6 | ✗ | ✓ | 第一人称隐式待办 |
| standup_meeting | T9 | ✓ | ✓ | 闲聊不得进入要点 |
| review_meeting | T1 | ✗ | ✓ | 决策反转最终态 |
| review_meeting | T2 | ✗ | ✗ | 人名漂移归一 |
| review_meeting | T3 | ✗ | ✗ | 中段待办召回 |
| review_meeting | T4 | ✗ | ✗ | 相对时间解析 |
| review_meeting | T5 | ✗ | ✗ | 跨距指代还原 |
| review_meeting | T6 | ✗ | ✗ | 第一人称隐式待办 |
| brainstorm_meeting | T10 | ✗ | ✗ | 无标签隐式待办归属 |
| brainstorm_meeting | T11 | ✗ | ✗ | 无决策抗幻觉 |
| brainstorm_meeting | T4 | ✗ | ✗ | 相对时间解析 |
| brainstorm_meeting | T7 | ✓ | ✓ | 无标签参会人识别 |
| brainstorm_meeting | T8 | ✗ | ✓ | 要点收敛与停车场过滤 |
| brainstorm_meeting | T9 | ✓ | ✓ | 闲聊过滤 |

## 成本对比

| 场景 | 模式 | LLM/fake 调用数 | 输入 token 估算 | 输出 token 估算 | 调用耗时 ms |
|---|---|---:|---:|---:|---:|
| brainstorm_meeting | V1 | 1 | 314 | 360 | 11407.338 |
| brainstorm_meeting | V2 | 5 | 2127 | 754 | 158697.522 |
| review_meeting | V1 | 1 | 477 | 346 | 20271.548 |
| review_meeting | V2 | 5 | 3100 | 1073 | 125585.801 |
| standup_meeting | V1 | 1 | 134 | 140 | 6428.051 |
| standup_meeting | V2 | 5 | 1313 | 662 | 59691.85 |

## 失败分析

- review_meeting T2 未通过：人名漂移归一
- review_meeting T3 未通过：中段待办召回
- review_meeting T4 未通过：相对时间解析
- review_meeting T5 未通过：跨距指代还原
- review_meeting T6 未通过：第一人称隐式待办
- brainstorm_meeting T10 未通过：无标签隐式待办归属
- brainstorm_meeting T11 未通过：无决策抗幻觉
- brainstorm_meeting T4 未通过：相对时间解析

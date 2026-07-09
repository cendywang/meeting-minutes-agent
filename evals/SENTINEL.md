# 会议纪要提取系统 PoC 评测报告

- 生成时间：2026-07-08 22:25:10
- 模式：fake 规则桩
- 对比 V1：是

## 场景 × 指标总表

| 场景 | 模式 | todo_F1 | assignee_acc | due_acc | decision_recall | decision_final_acc | participant_F1 | role_acc | keypoint_coverage | noise_rate |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| brainstorm_meeting | V1 | 0.57 | 0.50 | 0.50 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.25 |
| brainstorm_meeting | V2 | 0.57 | 0.50 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 0.00 | 0.00 |
| review_meeting | V1 | 0.73 | 0.75 | 0.50 | 1.00 | 0.67 | 0.92 | 0.67 | 0.60 | 0.00 |
| review_meeting | V2 | 0.73 | 1.00 | 0.75 | 1.00 | 1.00 | 1.00 | 1.00 | 0.40 | 0.00 |
| standup_meeting | V1 | 1.00 | 1.00 | 0.25 | 1.00 | 1.00 | 1.00 | 0.75 | 1.00 | 0.14 |
| standup_meeting | V2 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 0.25 | 0.00 |

## Trap 打勾表

| 场景 | Trap | V1 | V2 | 备注 |
|---|---|---:|---:|---|
| standup_meeting | T4 | ✗ | ✓ | 相对时间解析 |
| standup_meeting | T6 | ✓ | ✓ | 第一人称隐式待办 |
| standup_meeting | T9 | ✗ | ✓ | 闲聊不得进入要点 |
| review_meeting | T1 | ✗ | ✓ | 决策反转最终态 |
| review_meeting | T2 | ✗ | ✗ | 人名漂移归一 |
| review_meeting | T3 | ✗ | ✓ | 中段待办召回 |
| review_meeting | T4 | ✗ | ✗ | 相对时间解析 |
| review_meeting | T5 | ✗ | ✓ | 跨距指代还原 |
| review_meeting | T6 | ✓ | ✓ | 第一人称隐式待办 |
| brainstorm_meeting | T10 | ✗ | ✗ | 无标签隐式待办归属 |
| brainstorm_meeting | T11 | ✗ | ✓ | 无决策抗幻觉 |
| brainstorm_meeting | T4 | ✗ | ✗ | 相对时间解析 |
| brainstorm_meeting | T7 | ✗ | ✓ | 无标签参会人识别 |
| brainstorm_meeting | T8 | ✗ | ✗ | 要点收敛与停车场过滤 |
| brainstorm_meeting | T9 | ✗ | ✓ | 闲聊过滤 |

## 成本对比

| 场景 | 模式 | LLM/fake 调用数 | 输入 token 估算 | 输出 token 估算 | 调用耗时 ms |
|---|---|---:|---:|---:|---:|
| brainstorm_meeting | V1 | 1 | 712 | 450 | 0.628 |
| brainstorm_meeting | V2 | 5 | 1749 | 383 | 2.85 |
| review_meeting | V1 | 1 | 979 | 812 | 0.897 |
| review_meeting | V2 | 5 | 2804 | 718 | 1.062 |
| standup_meeting | V1 | 1 | 253 | 572 | 0.513 |
| standup_meeting | V2 | 5 | 857 | 450 | 3.279 |

## 防过拟合哨兵

| 场景 | 改名 meeting_id | Trap | trap_delta | todo_F1_delta | 告警 |
|---|---|---:|---:|---:|---:|
| standup_meeting | renamed_case_1 | 3/3 | 0 | 0.00 | 否 |
| review_meeting | renamed_case_2 | 4/6 | 0 | 0.00 | 否 |
| brainstorm_meeting | renamed_case_3 | 3/6 | 0 | 0.00 | 否 |

## 失败分析

- review_meeting T2 未通过：人名漂移归一
- review_meeting T4 未通过：相对时间解析
- brainstorm_meeting T8 未通过：要点收敛与停车场过滤
- brainstorm_meeting T10 未通过：无标签隐式待办归属
- brainstorm_meeting T4 未通过：相对时间解析

说明：fake 模式用于结构回归，指标只代表规则桩在 mock 数据上的确定性表现，不代表真实 LLM 抽取质量。

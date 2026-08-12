# Reference Pack（真人 summary 对照包）

真人 `*.summary.md` **不是** golden。本目录存放**合成化**的对照模式表（公开仓可审），用于分别回答：

1. 事实有没有抽对？
2. 正确事实有没有组织成好读的纪要？

文件名 `conference2/3.compare.json` 仅作为本地私有样本的别名挂钩；**文件内容不含真实逐字摘录**。治理说明见 [`docs/data-governance-manifest.md`](../../docs/data-governance-manifest.md)。

## 条目状态

| `reference_status` | 含义 |
|---|---|
| `supported` | 原文可支撑；可作为正例 |
| `ambiguous` | 原文含糊或可多解；不可硬性扣分 |
| `unsupported` | 原文不支持；负例（如凭空姓名） |
| `inference` | AI/人工推断，不是会议事实 |

## Compare 行字段

```json
{
  "id": "R2-001",
  "reference_text": "……",
  "reference_status": "unsupported",
  "evidence_hint": "原文时间戳或行号提示；无私有全文",
  "system_claims": "hit|miss|n/a",
  "narrative": "shown|hidden|n/a",
  "error_type": "owner_mismatch|fabricated_name|proposal_as_decision|scope_merge|other",
  "notes": "……"
}
```

## 文件

| 文件 | 用途 |
|---|---|
| `conference2.compare.json` | 开发/错误分析；大量待办标负例或 ambiguous |
| `conference3.compare.json` | 验证集；区分提议 vs 决策 |
| `schema.md` | 字段说明 |

真实转写与完整 summary 仅保存在本地 `data/`（gitignore）。

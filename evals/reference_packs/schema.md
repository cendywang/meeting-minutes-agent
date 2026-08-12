# Reference Pack schema

每份 `*.compare.json`：

```python
{
  "meeting_id": str,
  "profile_hint": "project_standup" | "partnership_exploration" | "requirements_clarification",
  "role": "dev_error_analysis" | "locked_validation" | "blind_holdout",
  "summary_audit_note": str,
  "items": list[CompareItem],
}
```

`CompareItem` 见同目录 README。评测脚本后续按 `reference_status` 过滤：

- 只对 `supported` 计 recall/precision 正例；
- `unsupported` / 明确错误类型计入幻觉/错配负例；
- `ambiguous` / `inference` 不计硬性失败。

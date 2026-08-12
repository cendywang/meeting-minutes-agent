# 本地真实会议数据（不入库）

本目录存放真实 ASR 转写与人工 summary，**默认被 `.gitignore` 忽略，不得提交到公开仓库**。

建议本地放置：

```text
data/
  conference1.txt
  conference2.txt
  conference2.summary.md
  conference3.txt
  conference3.summary.md
```

人工对照表（Reference Pack）模板与已审计条目在：

- [`evals/reference_packs/`](../evals/reference_packs/)

CI 与单元测试使用 [`mock_data/`](../mock_data/) 与 [`fixtures/`](../fixtures/) 中的匿名小切片，不依赖本目录。

# 06 · 里程碑与验收标准

顺序不可跳。每个里程碑一个（或多个）commit，DoD 全绿才进下一个。

## M0 · 骨架 + fake 全链路（预计 0.5-1 天）

- 项目骨架：`pipeline/`（preprocess / roster / extractors / reconcile /
  validate / assemble / run）+ `evals/`（align / traps / run）+ `llm.py`
  （统一封装 + fake 注入点）；
- 全部 fake 桩按 04 号文档行为实现；
- 三场景 `--fake` 全链路跑通，产出 minutes.json / minutes.md / trace.jsonl；
- 评测器跑通：`python -m evals.run --all --fake` 出报告（此时只看结构断言）。

**DoD**：fake 三场景管道零异常；输出全部通过 schema 校验与 R3（evidence
子串校验）；评测报告生成；golden JSON 能被评测器加载并完成对齐流程。

## M1 · 真 LLM 接入（预计 0.5-1 天）

- `llm.py` 接 OpenAI 兼容端点（env：`OPENAI_API_KEY/OPENAI_BASE_URL/
  MODEL_SMALL/MODEL_LARGE`）；JSON 容错、重试 1 次、temperature=0；
- 三场景真实跑，逐场景核对 trap 表；
- 对失分 trap 做一轮 prompt 迭代（记录改了什么、分数变化——留档到报告）。

**DoD**：真实模式三场景端到端成功；trap 通过率 ≥80%；每次 LLM 调用都在
trace.jsonl 有记录；两遍运行差异已观察并记录。

## M2 · V1 对照与最终报告（预计 0.5 天）

- `v1_baseline.py`（题目原样实现 + 最低限度解析容错）；
- 评测器 `--compare-v1`：同一 golden 集跑 V1/V2，产出 05 号文档格式的
  `evals/REPORT.md`；
- README 回填最终结论（哪些 D 缺陷被修复、代价、遗留问题）。

**DoD**：报告含 场景×指标总表 / trap 打勾表（V1 vs V2）/ 成本对比 /
失败分析 四节；达到 05 号文档 §6 判定基线；演示口径一句话可说清
（"V1 在 N 个埋点上失分 X 个，V2 修复 Y 个，成本增加 Z 倍"）。

## 可选 M3（时间富余再做）

- `--llm-reduce on` 与规则 Reduce 的对比实验（指代消解 T5 的收益量化）；
- 场景参数化（要点数量预算、待办严格度）；
- 大转写（>3 万字）合成样本的压力测试。

## 给实现者的三个提醒

1. 先让评测器活起来，再优化管道——没有报告的改进都是感觉；
2. fake 桩写好了，90% 的调试不花一分钱；
3. 卡在 prompt 质量时，先检查是不是 Reduce/校验层的问题——
   分段抽取的错误一半以上应该在下游被修掉，而不是死磕上游 prompt。

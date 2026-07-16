# v0.1.0 Technical Preview Release Notes

## 定位

v0.1.0 是本地运行、用于展示和验证有界会议纪要 Agent 工作流的 Technical Preview。它不是生产级系统，
不提供多租户、持久化、身份验证或公网部署保证。

## Agent Core

M0 已提供受限状态机：`INGEST -> ANALYZE_CONTEXT -> ROUTE -> EXTRACT -> RECONCILE -> VALIDATE -> REPAIR`
（全局最多一次）`-> COMPLETE / HUMAN_REVIEW / FAILED`。

- Context Router 按可配置阈值选择 `full_context` 或 `segmented`：短转写完整广播给 extractor，长转写复用
  Map/Reconcile 并保留 line、span、segment ID。
- confirmed participant、key point、todo 和 decision 都需要可定位的原文 evidence；schema、evidence、owner、
  date、重复项和决策冲突会在确认前校验。
- 不确定 owner/date 不猜测：无法确认 owner 时为 `null`；没有会议日期时保留 `due_raw`，`due_date` 为 `null`。
- 无法确认的条目与 confirmed 隔离，保留在 `quality.unresolved` 和 Markdown 质量说明中。
- Repair 只允许一个全局 batch，且只处理具有原有候选 evidence 的定位问题；最终仍不通过的内容进入
  `HUMAN_REVIEW` 或 unresolved。

## Web Technical Preview

M0.5 提供 FastAPI + Jinja2 的本地只读 Demo：可粘贴或上传 UTF-8 TXT、加载内置 demo、查看实际 Agent
阶段、在原文/纪要双栏中按 `char_start`/`char_end` 定位 evidence，并下载同一次运行的 JSON 或 Markdown。
Web 调用现有 `AgentService`，不复制抽取流程；默认只监听 `127.0.0.1`，也不提供编辑、revision、人工
evidence、数据库或登录。

## 质量基线

- fake V1 trap：`2/15`；fake V2 trap：`10/15`。fake 仅用于确定性结构回归，不代表真实 LLM 质量。
- 当前记录的真实 V2 基线为 `7/15`。M1 的真实 `12/15` 目标尚未执行，也没有在本版本中宣称达成。
- golden、trap、trace 和 renamed-input sentinel 继续用于防止为样例或文件名特化。

## 已知限制

- 仅接受已存在的文本转写；不包含 ASR、录音或实时会议能力。
- 本地内存保存运行结果，进程重启后结果会丢失。
- 真实 LLM 输出具有模型与配置相关的非确定性，当前真实质量未达到 M1 目标。
- Human Review 目前只隔离 unresolved；revision、编辑历史和人工 evidence 尚未实现。

## 非目标

本版本不包含 M1 真实质量优化、M2 完整 Human Review、用户系统、多租户、数据库、队列、浏览器自动化、
外部搜索、日历/邮件/飞书集成、长期记忆或第二次 Repair。

是否进入 M1，将取决于真实试用反馈和固定模型/配置下的可重复真实评测结果。

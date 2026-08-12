# HANDOFF · 可信底座 + 升级事实层 + 叙事层（首轮）

> 更新时间：2026-08-12  
> 分支语境：`docs/web-fake-default-and-loading`（Web 提交 + 其后的数据治理/安全/Normalize/Reference Pack/纪要 v2 主题提交）。  
> 主线一句话：**可信机制不变，事实模型适度升级，再加展示层。**

---

## 1. 已经做到哪儿了（首轮 = 计划步骤 1–5）

| 步骤 | 状态 | 落点 |
|---|---|---|
| 1. 数据保护 / debug / Git 治理指引 | ✅ | `.gitignore` 忽略 `data/*`（保留 `data/README.md`）；`LLM_DEBUG_DUMP` 默认关 + 脱敏 + TTL；normalize 双向 `source_map`；CI 用 `fixtures/` |
| 2. Reference Pack 自审 | ✅ | `evals/reference_packs/conference{2,3}.compare.json`（审计 summary 自身，不是 golden） |
| 3. v2 契约 | ✅ | `docs/16-grounded-claims-narrative.md`；`docs/03` / `07` / `CLAUDE.md` 已挂链接 |
| 4. 抽取升级 + 全局归并（骨架） | ✅ 过渡版 | 校验后的兼容四数组 → grounded claims；reconcile 保留 `proposals`；synthesis 按类型归主题 |
| 5. 离线 NarrativeMinutes | ✅ | Agent 跑完写入 `claims` / `synthesis` / `narrative` / `narrative_markdown`；CLI 另写 `*.narrative.md`；离线模块可重跑 |
| 6. Web「叙事纪要」页签 | ❌ 未做 | Web 仍是旧审计视图（参会人/要点/待办/决策 Tab） |
| 7. revision-aware 校订 | ❌ 未做 | |
| 8. 配图导出 | ❌ 未做 | |

测试：`python -m unittest discover -s tests` 当前 **60** 全绿。  
评测报告默认写 `out/.../REPORT.md`，不再默认覆盖 tracked `evals/REPORT.md`（需 `--write-tracked-report`）。

> 分支说明：纪要 v2 / 安全收尾提交目前仍叠在 Web UX 分支上，便于本地联调；合入时应拆成独立 PR（Web / Normalize+安全 / 纪要 v2），这不是步骤 1 的安全阻塞。

---

## 2. 当前产物长什么样

Agent `COMPLETE` / `HUMAN_REVIEW` 的 minutes JSON 在**原有四数组之外**还会有：

- `proposals`：未升格为最终决策的提议  
- `claims`：`all` / `confirmed` / `unresolved` / `inferences`  
- `synthesis`：`topics` / `conflicts` / …  
- `narrative`：可校验的 NarrativeMinutes（`project_standup` profile）  
- `narrative_markdown`：由 narrative **确定性**渲染的中文稿  
- `quality.run_status` / `quality_status` / `review_status`（`COMPLETE ≠ 可用` 的拆分）

兼容视图：`participants` / `key_points` / `todos` / `decisions` **仍在**，供旧 eval / 旧 Web Tab 使用。

重要限制（诚实边界）：

- Claims 目前主要是 **从校验后的兼容四数组 + proposals 派生**，还不是「整场长会专用原子抽取器」。  
- 首个 profile 固定 **`project_standup`（项目例会）**；conference2 更偏合作探索，叙事模板尚未切换。  
- 展示层**不会**再读全文做第二抽取；叙事句必须引用 confirmed `claim_ids`。

---

## 3. 你现在怎么用（含 conference2）

### 3.1 丢进 Web UI？

**不会出现「新的会议结构页面」。**

把 `data/conference2.txt` 粘贴/上传到 Web：

1. 仍走 Fake 或 LLM（看首页徽章；默认 Fake）。  
2. Normalize 会把 ASR 分行转成 Canonical（这点有效）。  
3. 结果页仍是：**参会人 / 要点 / 待办 / 决策 + 左侧原文高亮**。  
4. **没有**「叙事纪要」页签；UI **不渲染** `narrative` / `topic_sections`。  
5. 若下载 JSON，里面**可能已经带上** `claims` / `narrative` 等字段——但页面上看不见新结构。

因此：**UI ≠ 验收新结构的地方**；新结构请看 JSON / `*.narrative.md`。

### 3.2 想看新结构，请用 CLI（推荐）

```bash
# 真实 ASR（本地 data/，勿提交）
.venv/bin/python -m pipeline.run data/conference2.txt --out out/conference2
# 真模型时去掉 --fake；默认 Web 是 Fake，CLI 也请显式选择

# 已生成：
#   out/conference2/conference2.minutes.json   # 含 claims / narrative
#   out/conference2/conference2.minutes.md     # 旧四段 Markdown
#   out/conference2/conference2.narrative.md   # 新叙事稿（若 service 写出）
```

或对已有 JSON 离线再生成叙事：

```bash
.venv/bin/python -m meeting_agent.offline_narrative \
  out/conference2/conference2.minutes.json \
  --profile project_standup \
  --out out/conference2/narrative
```

对照人工 Reference Pack（先审 summary 自身）：

- `evals/reference_packs/conference2.compare.json`  
- `evals/reference_packs/conference3.compare.json`

### 3.3 Fake vs 真模型

| 模式 | 适合 | 不适合 |
|---|---|---|
| `--fake` / Web Fake | 结构回归、状态机、evidence 骨架 | 真实 ASR 内容质量 |
| 真 LLM（配好 `.env`） | conference2/3 内容试跑 | 当作已达标产品纪要 |

conference2 长会 + Fake：仍可能「COMPLETE 但内容很差」；这正是拆 `run_status` / `quality_status` 的原因。

---

## 4. 关键文件地图

| 路径 | 作用 |
|---|---|
| `docs/16-grounded-claims-narrative.md` | v2 契约与实施顺序 |
| `meeting_agent/claims.py` | grounded claim 模型 / 从 legacy 派生 |
| `meeting_agent/synthesis.py` | 主题归并 |
| `meeting_agent/narrative.py` | NarrativeMinutes + Markdown |
| `meeting_agent/offline_narrative.py` | 离线生成 CLI |
| `meeting_agent/compat.py` | 由 claims 回推兼容四数组 |
| `meeting_agent/normalize.py` | ASR → Canonical + `source_map` |
| `meeting_agent/runner.py` | 跑完后 `enrich_minutes_with_claims` |
| `evals/reference_packs/` | summary 自审对照表 |
| `fixtures/asr_diarization_snippet.txt` | CI 匿名 ASR 切片 |
| `pipeline/llm.py` | debug dump 门禁 |

---

## 5. 建议下一步（未开工）

1. ~~Git 拆分~~：已拆为数据治理 / 安全脱敏 / Normalize / Reference Pack / 纪要 v2 独立提交（见 `git log`）。  
2. **真跑 conference3**（验证集）对照 Reference Pack；conference2 只做错误分析。  
3. **升级真正的 claim 抽取**（现状/提议/决策/风险/里程碑），减少对四数组派生的依赖。  
4. **质量门槛达标后**再做 Web「叙事纪要」只读页签（计划步骤 6）。  
5. 再往后：人审 revision、配图。

### 步骤 1（Phase 0）验收收尾（2026-08-12）

已处理验收阻塞：

- Debug dump 改为 **hash/计数 only**，权限 `0600`，TTL 在 `llm_call`/导出时主动清理  
- 默认 `kind=llm` 与非 LLM 失败事件：错误自由文本只保留 `error_type/code` + `*_chars` + `*_sha256`  
- Reference Pack / fixture / 测试与注释改为**合成样本**；见 `docs/data-governance-manifest.md`  
- 混合提交已拆分；若历史中再发现真实派生内容，会 rewrite 可达提交后重扫

---

## 6. 一句话回答「丢 UI 会怎样」

> **Normalize 会生效，旧审计页会出来；新的「两层纪要结构」在 JSON/`narrative.md` 里，Web 还没接上。要验收新结构，请用 CLI 看 `*.minutes.json` 和 `*.narrative.md`，不要指望把 conference2 丢进当前 UI 就换版面。**

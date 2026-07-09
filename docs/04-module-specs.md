# 04 · 模块实现规格

每节 = 一个模块：职责 / 输入输出 / 算法 / prompt 模板（真 LLM）/ fake 桩行为 /
边界条件。**fake 桩不追求抽取质量，只保证结构合法、链路可通、评测可跑**；
质量归真 LLM 和评测管。

约定：段文本渲染给 LLM 时每行加行号前缀 `L<line_no> `（LLM 据此回填 evidence.line_no）。

---

## §1 预处理 `preprocess.py`（纯代码，零 LLM）

**输入** 转写文件路径 → **输出** `(MeetingMeta, list[Segment])`

算法：
1. 解析头三行：`会议：<title>`、`日期：<YYYY-MM-DD>（星期X）`、`---`；
2. 标签探测：正文前 5 个非空行中 ≥3 行匹配 `^\[\d{2}:\d{2}:\d{2}\]\s*[^:：]+[:：]`
   → `has_speaker_labels=True`；
3. 逐行解析为 Utterance（正则捕获时间戳/说话人/内容；无标签行整行为 text）；
4. 分段：顺序累计 utterance，`char_count ≥ 1200` 收段；**重叠 = 上一段末尾
   2 条 utterance 复制到下一段开头**（跨段语境）；
5. 退化判定：全文 ≤ 1500 字 → 单段，管道走退化路径（§8）。

边界：空行跳过；行内多个冒号只切第一个；时间戳缺失容忍（timestamp=None）。

---

## §2 Roster `roster.py`（1 次 LLM，large 档）

**输入** 全部 Utterance + meta → **输出** `list[Participant]`

采样：全文 ≤6000 字直接全文；否则每个 speaker_label 取首 2 条+末 1 条发言，
外加所有出现"人名+称呼词（总/哥/姐/老师/阿姨）"的行。

**Prompt（带标签场景）**：
```
你是会议纪要助手。下面是会议发言记录（每行带 L 行号）。请识别全部参会人：
1. canonical_name：同一个人的规范名。注意语音转写会把同一人名写错成同音字
   （如 张伟/张委/张维），必须归并为同一人，规范名取出现次数最多的写法，
   其余写法放入 aliases；
2. role：从发言内容推断职务/角色（如"架构师""前端""主持人"），推不出填 null；
3. evidence：给出判断角色所依据的原文行（quote 为该行的精确子串，≤60字，含 line_no）。
只输出 JSON：{"participants": [{"canonical_name","aliases":[],"role","evidence":[{"quote","line_no"}]}]}
```

**Prompt（无标签场景）附加规则**：
```
本转写没有说话人标注。请从自称（"我是市场部的大鹏"）、他称（"小婷你觉得呢"）
识别参会人。无法确定人数时宁少勿多，只列有明确文本依据的人。
```

代码侧：LLM 返回后由代码分配 person_id（P1..Pn，按首次出现顺序）；
校验每条 evidence.quote 确为原文子串，不合格的 participant 保留但 evidence 置空 + warning。

**fake 桩**：带标签→speaker_label 去重即 participants（canonical=标签原文），
role=正则在该人发言里找 `(我这边|我是)(前端|后端|测试|产品|运营|设计|市场|技术|DBA|运维|架构)`
或 `(前端|后端|测试|产品)(这边|没什么)`；无标签→正则找 `我是([^，。]{1,8}的)?([一-龥A-Za-z]{2,4})`
与 `叫我([一-龥]{2,4})`。别名归并：编辑距离 1 且同长度的中文名合并。

---

## §3 Map 抽取器 `extractors.py`（每段 × 3 任务，small 档，可并行）

**输入** 单个 Segment（渲染为带行号文本）→ **输出** 三类候选列表。
共同硬规则（写入每个 prompt）：**每条必须带 evidence（quote=原文精确子串≤60字 + line_no）；
引不出原文就不要输出这一条**。

### 3a 待办抽取 prompt
```
从下面的会议片段中抽取待办事项（可执行的任务承诺）。规则：
1. 明确的任务分配（"交给X""X负责一下"）→ assignee_raw 填 X；
2. 第一人称承诺（"我来/我会/我先/我回头/我可以…做某事"）也是待办，
   assignee_raw 填该行说话人名；
3. 单纯的讨论、建议、疑问不是待办；
4. due_raw 原样抄写时间说法（"下周三之前""回头"），没有则 null；不要自己换算日期；
5. speaker_label 填该行行首的说话人（无标注则 null）。
只输出 JSON：{"todos": [{"task","assignee_raw","speaker_label","due_raw","evidence":{"quote","line_no"}}]}
没有待办输出 {"todos": []}。
```

### 3b 决策抽取 prompt
```
从下面的会议片段中抽取决策性结论。规则：
1. 只抽结论性表述（"就定…""拍板""达成一致""就按…来""…作废，改用…"）；
2. status_hint：带"先/初步/倾向"等保留语气 → "proposed"；
   明确推翻此前某个决定（"作废/推翻/不用…了，改…"）→ "overturn"；
   其余明确定论 → "final"；
3. 讨论中的观点、担忧、方案介绍不是决策。
只输出 JSON：{"decisions": [{"conclusion","status_hint","evidence":{"quote","line_no"}}]}
```

### 3c 要点抽取 prompt
```
从下面的会议片段中提炼关键讨论要点（对会议主题有信息量的事实/进展/风险/数据），
每段最多 3 条，一条一句话。寒暄、玩笑、点餐等与会议主题无关的闲聊绝不能成为要点。
只输出 JSON：{"key_points": [{"point","evidence":{"quote","line_no"}}]}
```

**fake 桩**（正则，行为需与上述语义近似）：
- 待办：`我(来|会|先|回头|可以)([^，。]{2,30})` → task=捕获段, assignee_raw=说话人；
  `交给([一-龥]{2,4})` / `([一-龥]{2,4})(来)?负责` → assignee_raw=捕获名；
  due_raw=时间词表首个命中（今天|今晚|明天|后天|本周[一二三四五六日]|这周[一二三四五六日]|周[一二三四五六日]|下周[一二三四五六日]|下周|本月底|两周内|会后|回头）；
- 决策：行含（就定|定一下|拍板|达成一致|就按|作废|改用|采用|先按）→ conclusion=该行 text；
  status：含"先按|初步|倾向"→proposed；含"作废|推翻|改用|改成"→overturn；否则 final；
- 要点：每段取字数最长的 2 行，其 text 前 40 字为 point；黑名单行剔除
  （川菜|外卖|奶茶|午饭|哈哈|散会再说）。
- evidence 一律 quote=命中行 text 的前 40 字，line_no=该行号。

并行：`concurrent.futures.ThreadPoolExecutor(max_workers=6)`，任务粒度=（段×任务）。

---

## §4 Reduce/Reconcile `reconcile.py`（规则为主 + 1 次 LLM，large 档）

**输入** roster + 三类候选全集 + meta → **输出** 终稿四块（未校验）

执行顺序：

1. **规则预去重**（代码）：todo 候选两两比较，evidence.line_no 相同，或
   `difflib.SequenceMatcher(task_a, task_b).ratio() > 0.7` → 合并（evidence 取并集）；
2. **Reduce-LLM 单次调用**（治指代与语义级重复；输入是候选 JSON，体量小）：
```
你是会议纪要终审。给你参会人表、待办候选、决策候选、要点候选（均带原文引用与行号）。请：
1. 待办：合并语义重复项；把代词/简称指代还原为具体内容（结合要点候选中的上下文，
   如"那个校验的事"应还原为它指代的具体任务）；assignee_raw 尽量替换为参会人表中的
   canonical_name，替换不了保留原样；
2. 决策：按行号从小到大梳理时间线。被后续明确推翻的历史提议不得作为最终决策，
   放入该终态决策的 superseded 数组；status_hint 为 proposed 且从未被确认的不进终稿；
3. 要点：全局去重，保留 5-8 条最重要的；
4. 不得新增任何没有 evidence 的条目；不得改写 evidence。
只输出 JSON：{"todos":[...], "decisions":[{"conclusion","superseded":[],"evidence"}], "key_points":[...]}
```
   LLM 失败（异常/解析失败）→ 规则兜底：预去重结果直接下传；决策规则兜底：
   按 order_key 排序，存在 overturn 时丢弃其行号之前的全部 proposed/final 并把
   最后一条 overturn 设为终态；
3. **负责人对齐**（纯代码，逐条 todo）：
   assignee_raw → exact canonical → in aliases → 互为子串 →
   ("我"/None 且 speaker_label 非空 → 用 speaker_label 走同样匹配)
   → 全部失败：assignee=None + warning；
4. **时间解析**（纯代码，锚点=meta.date，**映射表死板执行，不交给 LLM**）：

| due_raw 模式 | due_date |
|---|---|
| 今天 / 今晚 | date |
| 明天 | date+1 |
| 后天 | date+2 |
| 本周X / 这周X / 周X | 本自然周（周一起算）的星期X；若 ≤ 会议日则取下一周 |
| 下周X | 下一自然周的星期X |
| X月Y日 | 当年该日期 |
| 本月底 / 月底 | 当月最后一日 |
| 两周内 | date+14 |
| 下周（裸）/ 尽快 / 回头 / 会后 / 其他无法解析 | null（due_raw 原样保留） |

**fake 桩**：跳过 Reduce-LLM，直接走规则路径（预去重+兜底+对齐+时间表）。

---

## §5 校验与修复 `validate.py`

规则（逐条检查，违规记录 `(条目, 规则号, 原因)`）：
- **R1** todo.assignee ∈ {canonical_names} ∪ {None}；
- **R2** due_date 是合法 ISO 日期或 None；
- **R3** 每条 evidence.quote 是转写正文的**精确子串**；line_no 给出时该行必须包含 quote；
- **R4** decisions 内部一致：任何 conclusion 不得与其他条目的 superseded 项相同。

修复回路：violating 条目 + 错误原因 → 单条修复 prompt（small 档，≤1 次）：
```
下面这条纪要条目未通过校验，原因：<原因>。请只修复该问题并返回同结构 JSON；
若无法修复（如原文里确实找不到依据），返回 {"drop": true, "reason": "..."}。
条目：<JSON>   可用参会人表：<names>   相关原文行：<该 evidence 附近 ±3 行>
```
修复后复检；仍违规或返回 drop → 移入 `quality.unresolved`（附原因），不进正文。

**fake 桩**：修复桩直接返回 drop → 条目降级（验证降级路径本身）。

---

## §6 组装输出 `assemble.py`（纯代码）

JSON 按 03 号文档 §4；Markdown 模板：
```
# <title>（<date>）
## 参会人
- 张伟（架构师/主持人）
## 决策结论
1. <conclusion>  ｜依据：「<quote>」（被替代：<superseded>）
## 待办事项
| 任务 | 负责人 | 截止 | 依据 |
## 关键讨论要点
- <point> ｜「<quote>」
## 质量说明
- warnings / unresolved 逐条列出
```

---

## §7 V1 对照实现 `v1_baseline.py`

与题目完全一致：单次调用、题目原 prompt、不注入会议日期、`json.loads` 外仅
加一层"剥 markdown 代码块"的最低限度容错（解析仍失败 → 空结果 + warning，
评测按全 miss 计）。输出尽力映射到 MeetingMinutes 结构（字段名对齐；缺失置空）。
**V1 不享受校验修复与时间解析**——它就是被测的原始基线。

---

## §8 退化路径（短会）

全文 ≤1500 字：Roster 照常 → Map 仅 1 段（即全文）→ Reduce 走规则路径
（无跨段去重需求）→ 校验照常。日志标注 `degraded_to_single_segment=true`。

---

## §9 运行入口 `pipeline/run.py`

```
python -m pipeline.run <transcript.txt> [--fake] [--out out/] [--llm-reduce on|off]
```
产物：`<meeting_id>.minutes.json` + `<meeting_id>.minutes.md` +
`<meeting_id>.trace.jsonl`（每次 LLM 调用与每阶段耗时的一行 JSON，评测成本列的数据源）。

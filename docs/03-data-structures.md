# 03 · 数据结构（模块间契约）

以下用带类型标注的 dict 描述（实现可用 pydantic BaseModel 或 dataclass，
字段名与语义不得更改）。**所有行号 `line_no` 指转写文件的 1-based 物理行号；
所有日期为 ISO `YYYY-MM-DD` 字符串或 null。**

## 0. 输入

### 转写文件格式（.txt）
```
会议：<标题>
日期：<YYYY-MM-DD>（<星期X>）
---
[HH:MM:SS] <说话人>: <内容>          # 带标签场景，每行一条发言
<纯段落文本>                          # 无标签场景（脑暴），每行一段
```
前三行是元数据头（评测场景固定此格式）；`---` 之后为正文。
无标签场景正文行没有 `[时间] 人名:` 前缀。

### MeetingMeta
```python
{
  "meeting_id": str,          # 文件名去扩展名
  "title": str,
  "date": str,                # ISO，相对时间解析的锚点，必填
  "has_speaker_labels": bool, # 预处理探测得出
}
```

## 1. 预处理产物

### Utterance（发言）
```python
{
  "line_no": int,             # 正文内的物理行号（含元数据头计数）
  "timestamp": str | None,    # "HH:MM:SS"，无标签场景为 None
  "speaker_label": str | None,# 行首原始说话人字符串（未归一），无标签为 None
  "text": str,                # 冒号后内容；无标签场景=整行
}
```

### Segment（分段）
```python
{
  "segment_id": str,          # "S1", "S2", ...
  "utterances": list[Utterance],
  "char_count": int,
}
```
分段规则见 04 号文档 §1。

## 2. Roster 产物

### Participant
```python
{
  "person_id": str,           # "P1", "P2", ... 后续一切归属只用这个 id
  "canonical_name": str,      # 规范名（出现频次最高的写法）
  "aliases": list[str],       # 含 ASR 漂移变体与昵称，例 ["张委", "张维", "张维总"]
  "role": str | None,         # 例 "架构师/主持人"；推不出为 None
  "evidence": list[Evidence], # 角色判断依据
}
```

### Evidence（全项目通用的溯源结构）
```python
{
  "quote": str,               # 转写正文的精确子串，≤60 字（防幻觉的核心约束）
  "line_no": int | None,      # 可选；给出则校验该行确实包含 quote
}
```

## 3. Map 阶段候选

```python
TodoCandidate = {
  "task": str,                      # 待办内容（简洁祈使句）
  "assignee_raw": str | None,       # 原文中的负责人说法（可能是漂移名/代词/"我"）
  "speaker_label": str | None,      # 该发言的说话人（隐式待办归属线索）
  "due_raw": str | None,            # 原文时间说法，如 "下周三之前"
  "evidence": Evidence,
  "segment_id": str,
}

DecisionCandidate = {
  "conclusion": str,
  "status_hint": "proposed" | "final" | "overturn",  # overturn=明确推翻此前某决定
  "evidence": Evidence,
  "segment_id": str,
  "order_key": int,                 # = evidence.line_no，Reduce 按此排时间序
}

KeyPointCandidate = {
  "point": str,                     # 一句话要点
  "evidence": Evidence,
  "segment_id": str,
}
```

## 4. 最终输出 MeetingMinutes

```python
{
  "meta": {"meeting_id": str, "title": str, "date": str},
  "participants": [
    {"name": str, "role": str | None, "aliases": list[str]}
  ],
  "key_points": [
    {"point": str, "evidence": list[Evidence]}
  ],
  "todos": [
    {
      "task": str,
      "assignee": str | None,       # canonical_name；对不上人为 None（并入 warnings）
      "due_date": str | None,       # ISO；解析不出为 None
      "due_raw": str | None,        # 永远保留原文说法
      "evidence": list[Evidence],
    }
  ],
  "decisions": [
    {
      "conclusion": str,
      "superseded": list[str],      # 被本结论推翻的历史提议（无则空列表）
      "evidence": list[Evidence],
    }
  ],
  "quality": {
    "warnings": list[str],          # 如 "待办#3 负责人无法对齐到参会人"
    "unresolved": list[dict],       # 校验修复失败被降级的条目原样存放（含失败原因）
  },
}
```

## 5. Golden 标注格式（mock_data/*.golden.json）

与 MeetingMinutes 输出结构一致，另加顶层 `"trap_notes"`（字符串列表，
说明本场景埋点，仅供人读，评测器忽略）。对齐规则见 05 号文档——
**golden 的 evidence.quote 是对齐主键**，因此 golden 里每条 quote
必须是对应转写文件的精确子串（本文档包已用脚本校验过这一点，
实现者若改动转写文件必须重新校验 golden）。

## 6. LLM 接口约定

```python
def llm_call(messages: list[dict], *, model_tier: "small"|"large",
             expect_json: bool = True) -> dict | str
```
- 统一封装：JSON 解析容错（剥 markdown 代码块、截取最外层 {...}）、
  失败重试 1 次、temperature=0；
- `--fake` 模式下由规则桩替换（各调用点的桩行为定义见 04 号文档各节）；
- 每次调用记录：阶段名、模型档、输入/输出 token 估算、耗时（评测报告的成本列）。
- JSON 解析失败时的 debug dump **默认关闭**；显式 `LLM_DEBUG_DUMP=1` 才落盘，
  内容脱敏，并由 `LLM_DEBUG_TTL_HOURS`（默认 24）过期。

## 7. 纪要 v2（Grounded Claims / Narrative）

完整契约见 [`docs/16-grounded-claims-narrative.md`](16-grounded-claims-narrative.md)。
最终 minutes 在保留兼容四数组的同时，可附带 `claims` / `synthesis` / `narrative` /
`quality.run_status|quality_status|review_status`。
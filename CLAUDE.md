# 会议纪要提取 PoC

从会议转写文本提取结构化纪要（参会人/要点/待办/决策）的 V2 管道实现。
**本项目按 docs/ 里的规格文档实现——文档是唯一事实源，实现与文档冲突时以文档为准；
认为文档有错时先在文档里改并注明理由，再改代码。**

## 阅读顺序

README.md → docs/01（为什么）→ docs/02（怎么设计）→ docs/03（数据契约）→
docs/04（逐模块实现）→ docs/05（怎么评测）→ docs/06（做的顺序）→
docs/16（Grounded Claims / Narrative v2）。

## 环境准备

建议先创建并激活本项目自己的虚拟环境，再安装固定依赖：

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

本项目需要 Python 3。若本机 `python` 指向 Python 2，请明确使用 `python3`，或激活
`.venv` 后再运行下面的命令。

## 常用命令（实现后应满足）

```bash
python3 -m pipeline.run mock_data/standup_meeting.txt --fake     # 假LLM全链路
python3 -m pipeline.run mock_data/review_meeting.txt             # 真LLM
python3 -m evals.run --all --fake                                # 三场景评测（零成本）
python3 -m evals.run --all --compare-v1                          # V1/V2 对比报告
```

## 铁律

1. 无 evidence（原文精确子串引用）不产出任何待办/决策/要点。
2. 每个 LLM 调用点必须有 fake 规则桩；先 fake 跑通链路与评测，再接真模型。
3. 纯 Python 零编排框架；依赖上限 openai + pydantic(可选) + pyyaml(可选)。
4. 里程碑顺序不可跳：M0 骨架+fake → M1 真LLM → M2 V1对照报告（见 docs/06）。
5. mock_data/*.golden.json 是评测基准，**不许为了通过评测反向修改 golden**；
   认为 golden 标错了，先提出来讨论。

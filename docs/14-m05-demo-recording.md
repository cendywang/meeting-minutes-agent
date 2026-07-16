# M0.5 Web Demo 录制说明

目标录制时长为 30–60 秒。录制使用本地 fake 模式，不展示 API key、`.env`、真实模型输出或任何外部账号。

## 启动

```bash
source .venv/bin/activate
python3 -m web.app
```

浏览器打开 `http://127.0.0.1:8000`。启动日志和浏览器地址栏应保留本地地址，不使用公网部署。

## 建议脚本（约 45 秒）

1. 0–5 秒：展示首页的粘贴区、TXT 上传入口和“加载内置 Demo”。
2. 5–10 秒：点击“加载内置 Demo”，确认转写被填入文本区。
3. 10–18 秒：点击“开始生成”，录制真实 Agent 阶段逐步出现，直到终态。
4. 18–30 秒：展示 route、terminal state、repair_count，以及右侧的 Participants/Todos/Decisions 标签页。
5. 30–40 秒：点击一条 confirmed item 的“来源 Lx”，展示左侧准确高亮到对应 occurrence。
6. 40–48 秒：切换到 unresolved 区域，说明它与 confirmed 区域分离且没有伪来源链接。
7. 48–55 秒：点击 JSON 和 Markdown 下载各一次，展示下载操作不触发新的运行进度。

## 录制工具

- macOS：QuickTime Player 的“新建屏幕录制”，或系统截图工具的录屏模式；
- Windows：Snipping Tool 录制或 Xbox Game Bar；
- Linux：OBS Studio 或桌面环境自带录屏。

建议以 1440×900 或 1280×800 录制。先确认文本、按钮和 evidence 高亮没有遮挡，再裁剪为 GIF 或导出
MP4。生成的媒体应只展示仓库内置 demo；如提交到 GitHub，放入项目的发布附件或后续专用媒体目录，
不要把录屏工具的临时文件加入源码提交。

const AGENT_STATES = [
  "INGEST",
  "ANALYZE_CONTEXT",
  "ROUTE",
  "EXTRACT",
  "RECONCILE",
  "VALIDATE",
  "REPAIR",
  "COMPLETE",
  "HUMAN_REVIEW",
  "FAILED",
];

function renderProgress(list, states) {
  if (!list) return;
  const unique = [];
  states.forEach((state) => {
    if (!unique.includes(state)) unique.push(state);
  });
  list.replaceChildren();
  const visibleStates = AGENT_STATES.filter((state) => state !== "REPAIR" || unique.includes("REPAIR"));
  visibleStates.forEach((state) => {
    const item = document.createElement("li");
    item.className = `progress-step${unique.includes(state) ? " done" : ""}`;
    item.textContent = state;
    list.appendChild(item);
  });
}

async function pollRun(runId, resultUrl, label) {
  const response = await fetch(`/runs/${runId}/status`, { headers: { Accept: "application/json" } });
  if (!response.ok) throw new Error("无法读取 Agent 运行状态");
  const payload = await response.json();
  renderProgress(document.getElementById("progress-list"), payload.states);
  if (label) label.textContent = payload.terminal_state || (payload.status === "running" ? "运行中" : "准备中");
  if (payload.status === "finished" || payload.status === "failed") {
    window.location.assign(resultUrl);
    return true;
  }
  return false;
}

function setLoading(active, title) {
  const overlay = document.getElementById("page-loading");
  const overlayTitle = document.getElementById("page-loading-title");
  const progress = document.getElementById("run-progress");
  const loadingTitle = document.getElementById("loading-title");
  const form = document.getElementById("run-form");
  const textarea = document.getElementById("transcript");
  const fileInput = document.getElementById("transcript-file");
  const fileControl = document.querySelector(".file-control");
  const submitButton = document.getElementById("submit-run");
  const demoButton = document.getElementById("demo-button");
  const message = title || "正在处理会议转写并生成纪要…";

  document.body.classList.toggle("is-loading", active);
  if (overlay) {
    overlay.hidden = !active;
    overlay.setAttribute("aria-hidden", active ? "false" : "true");
  }
  if (overlayTitle) overlayTitle.textContent = message;
  if (progress && active) progress.hidden = false;
  if (loadingTitle) loadingTitle.textContent = message;
  if (form) form.setAttribute("aria-busy", active ? "true" : "false");
  if (textarea) {
    // Prefer readOnly over disabled so a future FormData snapshot still includes the text.
    textarea.readOnly = active;
    textarea.disabled = false;
  }
  if (fileInput) fileInput.disabled = active;
  if (fileControl) {
    fileControl.classList.toggle("is-disabled", active);
    fileControl.setAttribute("aria-disabled", active ? "true" : "false");
    if (active) fileControl.setAttribute("tabindex", "-1");
    else fileControl.removeAttribute("tabindex");
  }
  if (submitButton) {
    submitButton.disabled = active;
    submitButton.textContent = active ? "生成中…" : "开始生成";
  }
  if (demoButton) demoButton.disabled = active;
}

function setupHome() {
  const form = document.getElementById("run-form");
  if (!form) return;
  const textarea = document.getElementById("transcript");
  const fileInput = document.getElementById("transcript-file");
  const selectedFile = document.getElementById("selected-file");
  const error = document.getElementById("input-error");
  const label = document.getElementById("progress-label");
  const submitButton = document.getElementById("submit-run");

  fileInput.addEventListener("change", () => {
    selectedFile.textContent = fileInput.files[0] ? fileInput.files[0].name : "未选择文件";
  });

  document.getElementById("demo-button").addEventListener("click", async () => {
    const response = await fetch("/api/demo");
    const demo = await response.json();
    textarea.value = demo.text;
    fileInput.value = "";
    selectedFile.textContent = `已加载 ${demo.source_name}`;
    error.hidden = true;
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    error.hidden = true;
    // FormData must be captured before controls are disabled; disabled fields are omitted.
    const body = new FormData(form);
    setLoading(true, "正在提交并启动 Agent…");
    let response;
    let payload;
    try {
      response = await fetch("/runs", { method: "POST", body });
      payload = await response.json();
    } catch (requestError) {
      error.textContent = "网络异常，未能开始运行";
      error.hidden = false;
      setLoading(false);
      return;
    }
    if (!response.ok) {
      error.textContent = typeof payload.detail === "string" ? payload.detail : (payload.detail?.message || "无法开始运行");
      error.hidden = false;
      setLoading(false);
      return;
    }
    setLoading(true, "正在处理会议转写并生成纪要…");
    renderProgress(document.getElementById("progress-list"), []);
    const timer = window.setInterval(async () => {
      try {
        if (await pollRun(payload.run_id, payload.result_url, label)) window.clearInterval(timer);
      } catch (pollError) {
        window.clearInterval(timer);
        error.textContent = pollError.message;
        error.hidden = false;
        setLoading(false);
      }
    }, 500);
  });
}

function setupRunningPage() {
  if (!window.MEETING_RUN) return;
  const error = document.getElementById("poll-error");
  const timer = window.setInterval(async () => {
    try {
      if (await pollRun(window.MEETING_RUN.runId, window.MEETING_RUN.resultUrl, null)) window.clearInterval(timer);
    } catch (pollError) {
      window.clearInterval(timer);
      if (error) {
        error.textContent = "网络异常，无法继续读取 Agent 运行状态";
        error.hidden = false;
      }
    }
  }, 500);
}

function setupTabs() {
  const tabs = document.querySelectorAll(".tab-button");
  tabs.forEach((tab) => {
    tab.addEventListener("click", () => {
      tabs.forEach((candidate) => {
        const active = candidate === tab;
        candidate.classList.toggle("active", active);
        candidate.setAttribute("aria-selected", String(active));
      });
      document.querySelectorAll(".tab-panel").forEach((panel) => {
        const active = panel.id === `tab-${tab.dataset.tab}`;
        panel.classList.toggle("active", active);
        panel.hidden = !active;
      });
    });
  });
}

function setupEvidence() {
  const sourceNode = document.getElementById("raw-transcript");
  const transcript = document.getElementById("transcript");
  if (!sourceNode || !transcript) return;
  const rawText = JSON.parse(sourceNode.textContent);
  const status = document.getElementById("evidence-status");
  transcript.textContent = rawText;
  const codeUnitOffset = (codePointOffset) => Array.from(rawText).slice(0, codePointOffset).join("").length;

  document.querySelectorAll(".evidence-button").forEach((button) => {
    button.addEventListener("click", () => {
      const start = Number(button.dataset.start);
      const end = Number(button.dataset.end);
      const quote = button.dataset.quote || "";
      const actual = Array.from(rawText).slice(start, end).join("");
      if (actual !== quote || start < 0 || end <= start) {
        status.textContent = "来源坐标无效，未执行模糊定位";
        return;
      }
      transcript.textContent = rawText;
      const textNode = transcript.firstChild;
      const range = document.createRange();
      range.setStart(textNode, codeUnitOffset(start));
      range.setEnd(textNode, codeUnitOffset(end));
      const mark = document.createElement("mark");
      mark.className = "evidence-highlight";
      range.surroundContents(mark);
      mark.scrollIntoView({ behavior: "smooth", block: "center" });
      status.textContent = `已定位 L${button.textContent.replace("来源 L", "")}`;
    });
  });
}

setupHome();
setupRunningPage();
setupTabs();
setupEvidence();

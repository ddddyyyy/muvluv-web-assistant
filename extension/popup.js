"use strict";

const elements = Object.fromEntries(
  ["status", "start", "stop", "refresh", "scene", "mark", "events", "copy"]
    .map((id) => [id, document.getElementById(id)]),
);
let latest;

function render(state) {
  latest = state?.error ? undefined : state;
  elements.status.textContent = state.error ?? (
    `${state.recording ? "采样中" : "已停止"} · ${state.events.length} 条记录`
    + (state.dropped ? ` · ${state.dropped} 条旧记录已移除` : "")
    + (!state.hooks?.start || !state.hooks?.stop ? " · Web Audio 探针不可用或不完整" : "")
    + (state.schemaVersion >= 3 && !state.hooks?.unityImports ? " · 尚未找到 Unity 音频导入" : "")
  );
  elements.start.disabled = !latest || latest.recording;
  elements.stop.disabled = !latest?.recording;
  elements.mark.disabled = !latest?.recording;
  elements.copy.disabled = !latest?.events.length;
  elements.events.textContent = latest?.events.slice(-12).map((event) => (
    `${event.ms} ms  ${event.type}${event.id ? ` #${event.id}` : ""}${event.label ? ` ${event.label}` : ""}`
  )).join("\n") ?? "";
}

async function request(command = "status", marker) {
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!Number.isInteger(tab?.id)) throw new Error("No active tab");
    const response = await chrome.tabs.sendMessage(tab.id, { type: "voice-probe", command, marker });
    render(response ?? { error: "游戏画布尚未就绪。" });
  } catch {
    render({ error: "未连接到游戏。请打开 FANZA X 版并刷新页面后再试。" });
  }
}

elements.start.addEventListener("click", () => request("start"));
elements.stop.addEventListener("click", () => request("stop"));
elements.refresh.addEventListener("click", () => request());
elements.mark.addEventListener("click", () => request("mark", elements.scene.value));
elements.copy.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(JSON.stringify(latest, null, 2));
    elements.status.textContent = "采样已复制。";
  } catch {
    elements.status.textContent = "无法复制采样。";
  }
});
request();

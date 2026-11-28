(() => {
  "use strict";

  if (!/^\/game\/muvluv_ggx_538269\/?$/.test(location.pathname)) return;

  const host = document.createElement("muvluv-audio-controls");
  const shadow = host.attachShadow({ mode: "closed" });
  shadow.innerHTML = `
    <style>
      :host { all: initial; position: fixed; right: 14px; bottom: 14px; z-index: 2147483647; }
      div { display: flex; gap: 3px; padding: 3px; border: 1px solid #52647a; border-radius: 8px;
        background: #192639; box-shadow: 0 2px 9px #0004; }
      button { border: 0; border-radius: 5px; padding: 6px 9px; color: #f4f7fb; background: transparent;
        font: 600 12px/1.35 system-ui, sans-serif; cursor: pointer; }
      button:hover:not(:disabled) { background: #314663; }
      button[aria-pressed="true"] { color: #d5f4ff; background: #184b68; }
      button:focus-visible { outline: 2px solid #9bddff; outline-offset: -2px; }
      button:disabled { opacity: .65; cursor: default; }
    </style>
    <div role="group" aria-label="游戏音频快捷控制">
      <button type="button" disabled aria-label="无声台词续播" title="无声台词续播">续播</button>
      <button type="button" disabled aria-label="一键静音" title="切换此游戏标签页的声音">静音</button>
    </div>`;
  const [continuation, mute] = shadow.querySelectorAll("button");
  document.body.append(host);

  function showContinuation(enabled) {
    continuation.setAttribute("aria-pressed", enabled);
    continuation.textContent = enabled ? "续播：开" : "续播：关";
    continuation.title = "无声台词续播";
  }

  function showMute(muted) {
    mute.setAttribute("aria-pressed", muted);
    mute.textContent = muted ? "已静音" : "静音";
    mute.title = "切换此游戏标签页的声音";
    mute.disabled = false;
  }

  chrome.storage.onChanged.addListener((changes, area) => {
    if (area === "local" && changes.continueVoice) showContinuation(changes.continueVoice.newValue !== false);
  });
  chrome.storage.local.get({ continueVoice: true }).then(({ continueVoice }) => {
    showContinuation(continueVoice !== false);
    continuation.disabled = false;
  }).catch(() => { continuation.title = "无法读取续播设置，请刷新页面。"; });
  continuation.addEventListener("click", async (event) => {
    if (!event.isTrusted) return;
    continuation.disabled = true;
    try {
      await chrome.storage.local.set({ continueVoice: continuation.getAttribute("aria-pressed") !== "true" });
    } catch {
      continuation.title = "无法保存续播设置，请重试。";
    } finally {
      continuation.disabled = false;
    }
  });

  async function requestMute(muted) {
    try {
      const result = await chrome.runtime.sendMessage({ type: "game-audio", muted });
      if (typeof result?.muted !== "boolean") throw new Error();
      showMute(result.muted);
    } catch {
      mute.title = "无法切换静音，请刷新页面。";
      mute.disabled = !mute.hasAttribute("aria-pressed");
    }
  }

  chrome.runtime.onMessage.addListener((message, sender, reply) => {
    if (sender.id !== chrome.runtime.id) return;
    if (message?.type === "game-audio-changed" && typeof message.muted === "boolean") showMute(message.muted);
    if (message?.type !== "popup-game-audio") return;
    chrome.runtime.sendMessage({ type: "game-audio", muted: message.muted }).then(reply, () => reply({}));
    return true;
  });
  mute.addEventListener("click", (event) => {
    if (!event.isTrusted) return;
    mute.disabled = true;
    requestMute(mute.getAttribute("aria-pressed") !== "true");
  });
  requestMute();
})();

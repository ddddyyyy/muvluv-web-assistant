"use strict";

const elements = {
  continueVoice: document.getElementById("continueVoice"),
  mute: document.getElementById("mute"),
};
let storedContinuation = true;
function showContinuation(enabled) {
  storedContinuation = enabled;
  elements.continueVoice.checked = enabled;
}
chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "local" && changes.continueVoice) showContinuation(changes.continueVoice.newValue !== false);
});
chrome.storage.local.get({ continueVoice: true }).then(({ continueVoice }) => {
  showContinuation(continueVoice !== false);
  elements.continueVoice.disabled = false;
}).catch(() => {});
elements.continueVoice.addEventListener("change", async () => {
  try {
    await chrome.storage.local.set({ continueVoice: elements.continueVoice.checked });
  } catch {
    showContinuation(storedContinuation);
  }
});
let tabMuted = false;
async function requestMute(muted) {
  elements.mute.disabled = true;
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    const result = await chrome.tabs.sendMessage(tab.id, { type: "popup-game-audio", muted }, { frameId: 0 });
    if (typeof result?.muted !== "boolean") throw new Error();
    tabMuted = result.muted;
    elements.mute.disabled = false;
  } catch {
    elements.mute.title = "请打开 FANZA X 游戏页后重试。";
  }
  elements.mute.checked = tabMuted;
}
elements.mute.addEventListener("change", () => requestMute(elements.mute.checked));
requestMute();

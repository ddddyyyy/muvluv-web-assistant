"use strict";

chrome.runtime.onMessage.addListener((message, sender, reply) => {
  if (sender.id !== chrome.runtime.id || sender.frameId !== 0 || message?.type !== "game-audio"
    || !/^https:\/\/play\.games\.dmm\.co\.jp\/game\/muvluv_ggx_538269\/?(?:[?#]|$)/.test(sender.url ?? "")
    || !Number.isInteger(sender.tab?.id)
    || (message.muted !== undefined && typeof message.muted !== "boolean")) return;

  const tabId = sender.tab.id;
  const operation = message.muted === undefined
    ? chrome.tabs.get(tabId)
    : chrome.tabs.update(tabId, { muted: message.muted });
  operation.then(
    (tab) => reply({ muted: tab?.mutedInfo?.muted === true }),
    () => reply({ error: "无法读取或切换标签页静音。" }),
  );
  return true;
});

chrome.tabs.onUpdated.addListener((tabId, change) => {
  if (!change.mutedInfo) return;
  chrome.tabs.sendMessage(tabId, {
    type: "game-audio-changed",
    muted: change.mutedInfo.muted,
  }, { frameId: 0 }).catch(() => {});
});

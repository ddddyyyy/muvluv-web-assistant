(() => {
  "use strict";

  if (location.pathname !== "/Content/Atom") return;

  const commands = new Set(["status", "start", "stop", "mark", "enable-continuation", "disable-continuation"]);
  chrome.runtime.onMessage.addListener((message, sender, reply) => {
    if (sender.id !== chrome.runtime.id || message?.type !== "voice-probe" || !commands.has(message.command)) return;

    const responseEvent = "muvluv-voice-probe:response";
    let state;
    const receive = (event) => {
      if (typeof event.detail !== "string" || event.detail.length > 1_000_000) return;
      try {
        const data = JSON.parse(event.detail);
        if (typeof data?.recording === "boolean" && Array.isArray(data.events)) state = data;
      } catch {
        // Ignore invalid page-side responses.
      }
    };
    document.addEventListener(responseEvent, receive);
    try {
      document.dispatchEvent(new CustomEvent("muvluv-voice-probe:request", {
        detail: JSON.stringify({ command: message.command, marker: message.marker }),
      }));
    } finally {
      document.removeEventListener(responseEvent, receive);
    }
    reply(state ?? { error: "未找到音频探针。请重新加载游戏页。" });
  });
})();

(() => {
  "use strict";

  if (location.pathname !== "/Content/Atom") return;

  function applyContinuation(enabled) {
    document.dispatchEvent(new CustomEvent("muvluv:continue-voice", {
      detail: enabled,
    }));
  }

  let preferenceChanged = false;
  chrome.storage.onChanged.addListener((changes, area) => {
    if (area !== "local" || !changes.continueVoice) return;
    preferenceChanged = true;
    applyContinuation(changes.continueVoice.newValue !== false);
  });
  chrome.storage.local.get({ continueVoice: true }).then(({ continueVoice }) => {
    if (!preferenceChanged && continueVoice === false) applyContinuation(false);
  }).catch(() => {});
})();

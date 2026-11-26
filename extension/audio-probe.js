(() => {
  "use strict";

  if (location.pathname !== "/Content/Atom") return;

  const requestEvent = "muvluv-voice-probe:request";
  const responseEvent = "muvluv-voice-probe:response";
  const markers = new Set(["voice-line", "unvoiced-next", "voiced-next", "story-exit", "story-skip", "natural-end"]);
  const limit = 500;
  const events = [];
  let recording = false;
  let session = 0;
  let nextId = 0;
  let nextEvent = 0;
  let startedAt = 0;
  let sources = new WeakMap();

  function record(data) {
    events.push({ seq: ++nextEvent, ms: Math.round(performance.now() - startedAt), ...data });
    if (events.length > limit) events.shift();
  }

  function describe(source, id, type) {
    return {
      id,
      type,
      duration: Number.isFinite(source.buffer?.duration) ? source.buffer.duration : null,
      loop: source.loop,
      contextTime: source.context.currentTime,
    };
  }

  function timing(value) {
    return value === undefined ? 0 : Number.isFinite(value) ? value : null;
  }

  function observe(prototype, method, afterCall) {
    const original = prototype?.[method];
    if (typeof original !== "function") return false;
    try {
      prototype[method] = function (...args) {
        const result = Reflect.apply(original, this, args);
        if (recording) {
          try {
            afterCall(this, args);
          } catch {
            // A diagnostic failure must not change the result of an audio call.
          }
        }
        return result;
      };
      return true;
    } catch {
      return false;
    }
  }

  const bufferPrototype = globalThis.AudioBufferSourceNode?.prototype;
  const hooks = {
    start: observe(bufferPrototype, "start", (source, args) => {
      const id = ++nextId;
      const sourceSession = session;
      sources.set(source, id);
      record({ ...describe(source, id, "buffer.start"), when: timing(args[0]), offset: timing(args[1]) });
      source.addEventListener("ended", () => {
        if (recording && session === sourceSession) record(describe(source, id, "buffer.ended"));
      }, { capture: true, once: true });
    }),
    stop: observe(bufferPrototype, "stop", (source, args) => {
      const id = sources.get(source);
      if (id) record({ ...describe(source, id, "buffer.stop"), when: timing(args[0]) });
    }),
    disconnect: observe(globalThis.AudioNode?.prototype, "disconnect", (source) => {
      const id = sources.get(source);
      if (id) record(describe(source, id, "buffer.disconnect"));
    }),
  };

  function recordMedia(event) {
    const media = event.target;
    if (!recording || !(media instanceof HTMLMediaElement)) return;
    let id = sources.get(media);
    if (!id) {
      id = ++nextId;
      sources.set(media, id);
    }
    record({
      type: `media.${event.type}`,
      id,
      duration: Number.isFinite(media.duration) ? media.duration : null,
      time: media.currentTime,
      loop: media.loop,
    });
  }

  for (const type of ["playing", "pause", "ended"]) {
    document.addEventListener(type, recordMedia, true);
  }

  document.addEventListener("pointerdown", (event) => {
    if (recording && event.isTrusted && event.target?.id === "unity-canvas") {
      record({ type: "canvas.pointerdown" });
    }
  }, true);

  document.addEventListener(requestEvent, (event) => {
    let request;
    try {
      request = JSON.parse(event.detail);
    } catch {
      return;
    }
    if (request?.command === "start") {
      session += 1;
      startedAt = performance.now();
      nextId = 0;
      nextEvent = 0;
      sources = new WeakMap();
      events.length = 0;
      recording = true;
    } else if (request?.command === "stop") {
      recording = false;
    } else if (request?.command === "mark" && recording && markers.has(request.marker)) {
      record({ type: "marker", label: request.marker });
    }
    document.dispatchEvent(new CustomEvent(responseEvent, {
      detail: JSON.stringify({ recording, hooks, dropped: nextEvent - events.length, events }),
    }));
  });
})();

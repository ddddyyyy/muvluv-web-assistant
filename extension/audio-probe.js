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
  let identifyBuffer = createIdentifier();
  let identifyNode = createIdentifier();
  const connections = new WeakMap();

  function createIdentifier() {
    const ids = new WeakMap();
    let next = 0;
    return (object) => {
      if (!ids.has(object)) ids.set(object, ++next);
      return ids.get(object);
    };
  }

  function record(data) {
    events.push({ seq: ++nextEvent, ms: Math.round(performance.now() - startedAt), ...data });
    if (events.length > limit) events.shift();
  }

  function describe(source, id, type) {
    const buffer = source.buffer;
    return {
      id,
      type,
      bufferId: buffer ? identifyBuffer(buffer) : null,
      duration: Number.isFinite(buffer?.duration) ? buffer.duration : null,
      loop: source.loop,
      contextTime: source.context.currentTime,
    };
  }

  function timing(value) {
    return value === undefined ? 0 : Number.isFinite(value) ? value : null;
  }

  function callSite(wrapper) {
    const trace = {};
    Error.captureStackTrace?.(trace, wrapper);
    if (typeof trace.stack !== "string") return [];
    const frames = [];
    for (const line of trace.stack.split("\n").slice(1)) {
      const wasm = line.match(/wasm-function\[(\d{1,9})\]:(0x[0-9a-f]{1,12})\)?$/i);
      const js = line.match(/([^\s/()]+\.js(?:\.(?:br|gz|unityweb))?)(?:[?#][^\s)]*)?:(\d{1,9}):(\d{1,9})\)?$/i);
      if (wasm) {
        frames.push(`wasm[${wasm[1]}]:${wasm[2]}`);
      } else if (js) {
        const family = js[1].match(/(?:^|\.)(framework|loader)\.js(?:\.(?:br|gz|unityweb))?$/i);
        frames.push(`${family ? family[1].toLowerCase() : "js"}:${js[2]}:${js[3]}`);
      }
      if (frames.length === 5) break;
    }
    return frames;
  }

  function observe(prototype, method, afterCall, { trackWhileIdle = false } = {}) {
    const original = prototype?.[method];
    if (typeof original !== "function") return false;
    try {
      prototype[method] = function wrapped(...args) {
        const result = Reflect.apply(original, this, args);
        if (recording || trackWhileIdle) {
          try {
            afterCall(this, args, wrapped);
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

  function rememberConnection(source, [target, output = 0, input = 0]) {
    const edges = (connections.get(source) ?? []).filter((edge) => edge.target.deref());
    if (!edges.some((edge) => edge.target.deref() === target && edge.output === output && edge.input === input)) {
      edges.push({ target: new WeakRef(target), output, input });
    }
    connections.set(source, edges);
  }

  function forgetConnections(source, args) {
    const [target, output, input] = args;
    const edges = connections.get(source);
    if (!edges) return;
    if (!args.length) {
      connections.delete(source);
      return;
    }
    connections.set(source, edges.filter((edge) => {
      const destination = edge.target.deref();
      if (!destination) return false;
      if (typeof target !== "object" || target === null) return edge.output !== target;
      return destination !== target || (output !== undefined && edge.output !== output)
        || (input !== undefined && edge.input !== input);
    }));
  }

  function describeGraph(source) {
    const edges = [];
    const visited = new Set([source]);
    const queue = [{ node: source, depth: 0 }];
    for (const { node, depth } of queue) {
      if (depth >= 4) break;
      for (const edge of connections.get(node) ?? []) {
        const target = edge.target.deref();
        if (!target) continue;
        const className = target.constructor?.name;
        edges.push({
          from: identifyNode(node),
          to: identifyNode(target),
          kind: /^(?:[a-zA-Z]{1,25}Node|AudioParam)$/.test(className) ? className : "unknown",
          output: Number.isSafeInteger(edge.output) ? edge.output : null,
          input: Number.isSafeInteger(edge.input) ? edge.input : null,
        });
        if (edges.length >= 10) return edges;
        if (!visited.has(target)) {
          visited.add(target);
          queue.push({ node: target, depth: depth + 1 });
        }
      }
    }
    return edges;
  }

  const bufferPrototype = globalThis.AudioBufferSourceNode?.prototype;
  const nodePrototype = globalThis.AudioNode?.prototype;
  const hooks = {
    connect: observe(nodePrototype, "connect", rememberConnection, { trackWhileIdle: true }),
    start: observe(bufferPrototype, "start", (source, args, wrapper) => {
      const id = ++nextId;
      const sourceSession = session;
      sources.set(source, id);
      record({
        ...describe(source, id, "buffer.start"), when: timing(args[0]), offset: timing(args[1]),
        graph: describeGraph(source), callSite: callSite(wrapper),
      });
      source.addEventListener("ended", () => {
        if (recording && session === sourceSession) record(describe(source, id, "buffer.ended"));
      }, { capture: true, once: true });
    }),
    stop: observe(bufferPrototype, "stop", (source, args, wrapper) => {
      const id = sources.get(source);
      if (id) record({
        ...describe(source, id, "buffer.stop"), when: timing(args[0]),
        graph: describeGraph(source), callSite: callSite(wrapper),
      });
    }),
    disconnect: observe(nodePrototype, "disconnect", (source, args, wrapper) => {
      const id = sources.get(source);
      try {
        if (recording && id) record({
          ...describe(source, id, "buffer.disconnect"), graph: describeGraph(source), callSite: callSite(wrapper),
        });
      } finally {
        forgetConnections(source, args);
      }
    }, { trackWhileIdle: true }),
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
      identifyBuffer = createIdentifier();
      identifyNode = createIdentifier();
      events.length = 0;
      recording = true;
    } else if (request?.command === "stop") {
      recording = false;
    } else if (request?.command === "mark" && recording && markers.has(request.marker)) {
      record({ type: "marker", label: request.marker });
    }
    document.dispatchEvent(new CustomEvent(responseEvent, {
      detail: JSON.stringify({ schemaVersion: 2, recording, hooks, dropped: nextEvent - events.length, events }),
    }));
  });
})();

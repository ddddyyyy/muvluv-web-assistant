(() => {
  "use strict";

  if (location.pathname !== "/Content/Atom") return;

  const requestEvent = "muvluv-voice-probe:request";
  const responseEvent = "muvluv-voice-probe:response";
  const markers = new Set(["voice-line", "unvoiced-next", "voiced-next", "story-exit", "story-skip", "natural-end", "voice-volume"]);
  const limit = 500;
  const events = [];
  let recording = false;
  let session = 0;
  let nextId = 0;
  let nextEvent = 0;
  let nextUnityCall = 0;
  let activeUnityCall = null;
  let unityImportsFound = false;
  let unityVolumeFound = false;
  let continueVoice = true;
  let startingChannel;
  let continued;
  let startedAt = 0;
  let sources = new WeakMap();
  let identifyBuffer = createIdentifier();
  let identifyNode = createIdentifier();
  const connections = new WeakMap();
  const lipSyncSources = new WeakSet();
  let startingLipSync = false;

  function clearContinuedVoice(reason) {
    const audio = continued;
    continued = undefined;
    if (!audio) return;
    if (recording) record({ type: "voice.finished", clipId: audio.clipId, reason });
    try {
      audio.source.stop();
    } catch {
      // The source may have reached its natural end.
    } finally {
      audio.gain.disconnect();
    }
  }

  function continuePlaying(channel) {
    const playback = channel?.playback;
    const source = playback?.source.deref();
    if (!source || source.loop || !source.buffer || source.detune.value !== 0
      || playback.duration !== undefined) return "unsupported-source";
    const context = source.context;
    const rate = source.playbackRate.value;
    if (!Number.isFinite(rate) || rate <= 0) return "unsupported-rate";
    const elapsed = context.currentTime - playback.when;
    const offset = typeof source.estimatePlaybackPosition === "function"
      ? source.estimatePlaybackPosition()
      : playback.offset + elapsed * rate;
    if (elapsed < 0 || !Number.isFinite(offset) || offset < 0 || offset >= source.buffer.duration) return "outside-playback";
    const branches = (connections.get(source) ?? []).map((edge) => edge.target.deref()).filter(Boolean);
    // Unity's lip-sync tap reads samples from the source but does not feed the speakers.
    const audibleBranches = branches.filter((node) => node.constructor?.name !== "AnalyserNode"
      || connections.get(node)?.some((edge) => edge.target.deref()));
    const [channelGain] = audibleBranches;
    const outputs = connections.get(channelGain);
    const volume = channelGain?.gain?.value;
    if (audibleBranches.length !== 1 || outputs?.length !== 1 || outputs[0].target.deref() !== context.destination
      || !Number.isFinite(volume) || volume <= 0) return "unsupported-output";

    clearContinuedVoice("replaced");
    const resumed = context.createBufferSource();
    const gain = context.createGain();
    try {
      resumed.buffer = source.buffer;
      resumed.playbackRate.value = rate;
      gain.gain.value = volume;
      resumed.connect(gain);
      gain.connect(context.destination);
      resumed.addEventListener("ended", () => {
        if (continued?.source === resumed) {
          if (recording) record({ type: "voice.finished", clipId: continued.clipId, reason: "natural-end" });
          continued = undefined;
        }
        gain.disconnect();
      }, { once: true });
      resumed.start(0, offset);
      continued = { source: resumed, gain, clipId: channel.lastPlayClipId };
      if (recording) record({ type: "voice.continued", clipId: channel.lastPlayClipId, offset });
    } catch {
      gain.disconnect();
      return "audio-start-failed";
    }
    return null;
  }

  function createIdentifier() {
    const ids = new WeakMap();
    let next = 0;
    return (object) => {
      if (!ids.has(object)) ids.set(object, ++next);
      return ids.get(object);
    };
  }

  function record(data) {
    const event = { seq: ++nextEvent, ms: Math.round(performance.now() - startedAt), ...data };
    if (activeUnityCall !== null) event.unityCallId = activeUnityCall;
    events.push(event);
    if (events.length > limit) events.shift();
  }

  function describe(source, id, type) {
    const buffer = source.buffer;
    return {
      id,
      type,
      bufferId: buffer ? identifyBuffer(buffer) : null,
      duration: Number.isFinite(buffer?.duration) ? buffer.duration : null,
      channels: Number.isSafeInteger(buffer?.numberOfChannels) ? buffer.numberOfChannels : null,
      loop: source.loop,
      contextTime: source.context.currentTime,
    };
  }

  function timing(value) {
    return value === undefined ? 0 : Number.isFinite(value) ? value : null;
  }

  function callSite(wrapper) {
    const trace = {};
    if (typeof Error.captureStackTrace !== "function") return [];
    const priorLimit = Error.stackTraceLimit;
    try {
      Error.stackTraceLimit = 24;
      Error.captureStackTrace(trace, wrapper);
    } finally {
      Error.stackTraceLimit = priorLimit;
    }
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
      if (frames.length === 16) break;
    }
    return frames;
  }

  const unityAudioImports = {
    JS_Sound_Play: ["unity.play", "clipId", "channelId", "offset", "delay"],
    JS_Sound_Stop: ["unity.stop", "channelId", "delay"],
    JS_Sound_SetPaused: ["unity.setPaused", "channelId", "paused"],
    JS_Sound_ReleaseInstance: ["unity.release", "instanceId"],
  };
  const unityLoadImports = {
    JS_Sound_Load: ["encoded", null, "byteLength", "decompress", "soundType"],
    JS_Sound_Load_PCM: ["pcm", "channels", "sampleFrames", "sampleRate"],
  };

  function wrapUnityLoad(original, [format, ...fields], clips) {
    return function unityAudioLoad(...args) {
      const clipId = Reflect.apply(original, this, args);
      if (!Number.isSafeInteger(clipId) || clipId <= 0) return clipId;
      try {
        const load = { format, callSite: callSite(unityAudioLoad) };
        for (const [index, field] of fields.entries()) {
          if (field && Number.isFinite(args[index])) load[field] = args[index];
        }
        clips.set(clipId, load);
        if (clips.size > limit) clips.delete(clips.keys().next().value);
        if (recording) record({ type: "unity.load", clipId, ...load });
      } catch {
        // Return the game's clip ID even if the diagnostic cannot describe it.
      }
      return clipId;
    };
  }

  // Exact addresses belong to the FANZA X build observed in the episode 2 and 3 samples.
  function unityPath(type, frames) {
    const wasm = frames.filter((frame) => frame.startsWith("wasm["));
    if (type === "unity.stop") {
      const [, , , dispatch, manager, caller, parent, grandparent] = wasm;
      if (dispatch !== "wasm[40604]:0xfbe581") return null;
      if (manager === "wasm[167493]:0x3d24640" && caller === "wasm[240611]:0x55298e5"
        && parent === "wasm[240851]:0x5536382") return "scene-audio-stop";
      if (manager !== "wasm[167430]:0x3d17987" && manager !== "wasm[167436]:0x3d1a297") return null;
      if (parent === "wasm[128189]:0x2f6f92a" && grandparent === "wasm[168576]:0x3dd3a0a"
        && (caller === "wasm[115371]:0x291bf48" || caller === "wasm[115371]:0x291c2b3")) return "line-advance-stop";
      if (parent === "wasm[168547]:0x3dd2669" && grandparent === "wasm[134157]:0x32f54fb"
        && (caller === "wasm[115516]:0x293e104" || caller === "wasm[115516]:0x293dffa")) return "story-skip-stop";
    } else if (type === "unity.play") {
      if (wasm.includes("wasm[167422]:0x3d15e7f") && wasm.includes("wasm[70173]:0x1898e41")) return "direct-music-play";
      if (wasm.includes("wasm[167427]:0x3d16bcd") && wasm.includes("wasm[70186]:0x189967b")) return "direct-shared-play";
      if (wasm.includes("wasm[338085]:0x7398d72") && wasm.includes("wasm[343612]:0x74f2411")) return "deferred-shared-play";
    }
    return null;
  }

  function knownClipKind(channel, source) {
    if (source && lipSyncSources.has(source)) return "dialogue";
    if (channel?.playPath === "direct-music-play" || source?.loop) return "music";
    const load = channel?.clipLoad;
    if (load?.format !== "encoded" || !source?.buffer) return null;
    const milliseconds = Math.round(source.buffer.duration * 1000);
    // These clips shared the same low-level paths in the live FANZA X samples.
    if (load.soundType === 8 && load.byteLength === 7144 && milliseconds === 302) return "effect";
    if (load.soundType !== 0) return null;
    if (load.byteLength === 778147 && milliseconds === 47067) return "effect";
    if (load.byteLength === 34283 && milliseconds === 2020) return "dialogue";
    return null;
  }

  function wrapUnityVolume(original, channels) {
    return function unityAudioVolume(channelId, volume) {
      const result = Reflect.apply(original, this, arguments);
      if (!Number.isSafeInteger(channelId) || !Number.isFinite(volume)) return result;
      try {
        const channel = channels.get(channelId) ?? {};
        // The caller identifies dialogue even when the game requests the same gain as before.
        if (channel.playback && !channel.dialogue && performance.now() - channel.playback.observedAt < 100) {
          const frames = callSite(unityAudioVolume);
          if (frames.includes("wasm[167432]:0x3d18583") && frames.includes("wasm[67733]:0x17efa16")) {
            channel.dialogue = true;
            clearContinuedVoice("new-dialogue");
            if (recording && !channel.playback.dialogueRecorded) {
              channel.playback.dialogueRecorded = true;
              record({ type: "voice.detected", channelId, clipId: channel.lastPlayClipId });
            }
          }
        }
        if (channel.volume !== volume) {
          channel.volume = volume;
          channels.set(channelId, channel);
          if (recording) record({
            type: "unity.volume", channelId, volume,
            lastPlayClipId: channel.lastPlayClipId ?? null,
            callSite: callSite(unityAudioVolume),
          });
        }
      } catch {
        // The diagnostic must not change the result of a volume call.
      }
      return result;
    };
  }

  function wrapUnityAudioImport(original, [type, ...fields], clips, channels) {
    return function unityAudioCall(...args) {
      if (type === "unity.release") {
        clips.delete(args[0]);
        channels.delete(args[0]);
      } else if (type === "unity.play" && Number.isSafeInteger(args[1])) {
        const channel = channels.get(args[1]) ?? {};
        channel.playback = undefined;
        channel.dialogue = false;
        channel.lastPlayClipId = args[0];
        channels.set(args[1], channel);
      }
      if (!recording && !continueVoice) return Reflect.apply(original, this, args);
      const parent = activeUnityCall;
      const previousChannel = startingChannel;
      if (recording) activeUnityCall = ++nextUnityCall;
      try {
        try {
          const channelId = type === "unity.play" ? args[1] : args[0];
          const channel = channels.get(channelId);
          const frames = recording || (continueVoice && (type === "unity.stop" || type === "unity.play"))
            ? callSite(unityAudioCall) : [];
          const path = unityPath(type, frames);
          const clipLoad = type === "unity.play" ? clips.get(args[0]) : undefined;
          if (continueVoice && type === "unity.stop") {
            if (path === "line-advance-stop") {
              const source = channel?.playback?.source.deref();
              const knownKind = knownClipKind(channel, source);
              if (args[1] === 0 && knownKind !== "effect" && knownKind !== "music"
                && (knownKind === "dialogue" || channel?.dialogue || frames.includes("wasm[167436]:0x3d1a297"))) {
                const reason = continuePlaying(channel);
                if (recording && reason) record({ type: "voice.missed", clipId: channel?.lastPlayClipId ?? null, reason });
              } else if (recording && source && !knownKind) {
                record({ type: "voice.unclassified", clipId: channel.lastPlayClipId });
              }
            } else {
              clearContinuedVoice(path ?? "other-stop");
            }
            if (channel) channel.playback = undefined;
          } else if (continueVoice && (type === "unity.play" || type === "unity.setPaused")) {
            if (type === "unity.setPaused" && args[1]) {
              if (channel) channel.playback = undefined;
            } else {
              if (type === "unity.play" && channel) {
                channel.clipLoad = clipLoad;
                channel.playPath = path;
              }
              startingChannel = channel;
            }
          }
          if (recording) {
            const event = { type, callSite: frames };
            if (path) event.path = path;
            for (const [index, field] of fields.entries()) {
              const value = args[index];
              event[field] = Number.isFinite(value) || typeof value === "boolean" ? value : null;
            }
            if (clipLoad) event.clipLoad = clipLoad;
            const volume = channels.get(event.channelId)?.volume;
            if (Number.isFinite(volume)) event.volume = volume;
            record(event);
          }
        } catch {
          // A failed sample must not prevent the game from calling its import.
        }
        return Reflect.apply(original, this, args);
      } finally {
        startingChannel = previousChannel;
        activeUnityCall = parent;
      }
    };
  }

  function withUnityAudioImports(imports) {
    const envDescriptor = imports && Object.getOwnPropertyDescriptor(imports, "env");
    const env = envDescriptor?.value;
    if (!env) return imports;
    const descriptors = Object.getOwnPropertyDescriptors(env);
    if (!Object.hasOwn(descriptors, "JS_Sound_Play") || !Object.hasOwn(descriptors, "JS_Sound_Stop")) return imports;
    if (typeof descriptors.JS_Sound_Play.value !== "function" || typeof descriptors.JS_Sound_Stop.value !== "function") {
      return imports;
    }
    const clips = new Map();
    const channels = new Map();
    const volume = descriptors.JS_Sound_SetVolume;
    if (typeof volume?.value === "function") volume.value = wrapUnityVolume(volume.value, channels);
    const sampling = descriptors.StartSampling;
    if (typeof sampling?.value === "function") {
      const original = sampling.value;
      sampling.value = function (...args) {
        const previous = startingLipSync;
        startingLipSync = true;
        try {
          return Reflect.apply(original, this, args);
        } finally {
          startingLipSync = previous;
        }
      };
    }
    for (const [name, fields] of Object.entries(unityLoadImports)) {
      const descriptor = descriptors[name];
      if (typeof descriptor?.value === "function") descriptor.value = wrapUnityLoad(descriptor.value, fields, clips);
    }
    for (const [name, fields] of Object.entries(unityAudioImports)) {
      const descriptor = descriptors[name];
      if (typeof descriptor?.value === "function") descriptor.value = wrapUnityAudioImport(descriptor.value, fields, clips, channels);
    }
    const root = Object.getOwnPropertyDescriptors(imports);
    root.env.value = Object.create(Object.getPrototypeOf(env), descriptors);
    const wrappedImports = Object.create(Object.getPrototypeOf(imports), root);
    unityImportsFound = true;
    unityVolumeFound ||= typeof volume?.value === "function";
    return wrappedImports;
  }

  for (const method of ["instantiate", "instantiateStreaming"]) {
    const original = WebAssembly[method];
    if (typeof original !== "function") continue;
    WebAssembly[method] = function (...args) {
      try {
        if (args.length >= 2) args[1] = withUnityAudioImports(args[1]);
      } catch {
        // Fall back to the original imports if the diagnostic cannot wrap them.
      }
      return Reflect.apply(original, this, args);
    };
  }

  function observe(prototype, method, afterCall, { trackWhileIdle = false, beforeCall } = {}) {
    const original = prototype?.[method];
    if (typeof original !== "function") return false;
    try {
      prototype[method] = function wrapped(...args) {
        try {
          beforeCall?.(this);
        } catch {
          // The game must still be able to start audio if continuation cleanup fails.
        }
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
    if (startingLipSync && target.constructor?.name === "AnalyserNode") {
      lipSyncSources.add(source);
      if (recording) record(describe(source, sources.get(source) ?? null, "voice.lip-sync"));
    }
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
      if (continueVoice && startingChannel) {
        startingChannel.playback = {
          source: new WeakRef(source),
          when: Math.max(args[0] ?? 0, source.context.currentTime),
          observedAt: performance.now(),
          offset: args[1] ?? 0,
          duration: args[2],
        };
      }
      if (!recording) return;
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
    }, {
      trackWhileIdle: true,
      beforeCall(source) {
        if (!continued || source === continued.source) return;
        const kind = knownClipKind(startingChannel, source);
        if (kind !== "effect" && kind !== "music") {
          clearContinuedVoice("new-audio");
          if (recording) record({ type: "voice.handoff", clipId: startingChannel?.lastPlayClipId ?? null });
        }
      },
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
    if (request?.command === "enable-continuation" && unityVolumeFound && hooks.start && hooks.connect) {
      continueVoice = true;
    } else if (request?.command === "disable-continuation") {
      continueVoice = false;
      clearContinuedVoice("disabled");
    } else if (request?.command === "start") {
      session += 1;
      startedAt = performance.now();
      nextId = 0;
      nextEvent = 0;
      nextUnityCall = 0;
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
      detail: JSON.stringify({
        schemaVersion: 3, recording, continueVoice,
        hooks: { ...hooks, unityImports: unityImportsFound, unityVolume: unityVolumeFound },
        dropped: nextEvent - events.length, events,
      }),
    }));
  });
  globalThis.addEventListener?.("pagehide", () => {
    continueVoice = false;
    clearContinuedVoice("page-hidden");
  });
})();

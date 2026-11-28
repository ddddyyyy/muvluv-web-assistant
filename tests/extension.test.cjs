const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const extension = path.join(__dirname, "..", "extension");
const read = (file) => fs.readFileSync(path.join(extension, file), "utf8");

function load({ pathname = "/Content/Atom", withProbe = true, framesForImport, continueVoice = true } = {}) {
  class AudioNode extends EventTarget {
    connect(target) { return target; }
    disconnect() { this.disconnected = true; }
  }

  class GainNode extends AudioNode {}
  class AudioDestinationNode extends AudioNode {}

  class AudioBufferSourceNode extends AudioNode {
    buffer = { duration: 3.5 };
    context = { currentTime: 2 };
    loop = false;
    playbackRate = { value: 1 };
    detune = { value: 0 };
    start(...args) {
      if (args[0] < 0) throw new RangeError("invalid start time");
      this.startedWith = args;
      return "start result";
    }
    stop(...args) { this.stoppedWith = args; }
  }

  const document = new EventTarget();
  let onMessage;
  let onPreferenceChanged;
  const page = vm.createContext({
    document, AudioNode, AudioBufferSourceNode, CustomEvent, performance,
    location: { pathname },
  });
  if (framesForImport) {
    page.WebAssembly = { instantiate: (_module, imports) => imports };
    page.framesForImport = framesForImport;
    vm.runInContext(`
      Error.captureStackTrace = (target, wrapper) => {
        target.stack = ["Error", ...framesForImport(wrapper.name)
          .map(frame => "    at wasm (" + frame.replace("wasm[", "wasm-function[") + ")")].join("\\n");
      };
    `, page);
  }
  const isolated = vm.createContext({
    document, CustomEvent, location: { pathname },
    chrome: {
      runtime: { id: "test-extension", onMessage: { addListener(fn) { onMessage = fn; } } },
      storage: {
        local: { get: async () => ({ continueVoice }) },
        onChanged: { addListener(fn) { onPreferenceChanged = fn; } },
      },
    },
  });
  if (withProbe) vm.runInContext(read("audio-probe.js"), page);
  vm.runInContext(read("bridge.js"), isolated);

  return {
    AudioBufferSourceNode,
    GainNode,
    AudioDestinationNode,
    setContinuation(enabled) {
      onPreferenceChanged?.({ continueVoice: { newValue: enabled } }, "local");
    },
    instantiateUnity(moduleBytes, imports, streaming) {
      page.fixtureWasm = moduleBytes;
      page.fixtureImports = imports;
      page.fixtureResponse = new Response(moduleBytes, { headers: { "Content-Type": "application/wasm" } });
      return vm.runInContext(streaming
        ? "WebAssembly.instantiateStreaming(fixtureResponse, fixtureImports)"
        : "WebAssembly.instantiate(fixtureWasm, fixtureImports)", page);
    },
    startFromGameScript(source) {
      page.fixtureSource = source;
      vm.runInContext("fixtureSource.start()", page, {
        filename: "https://game.example/private/client.framework.js?secret=do-not-export",
      });
    },
    send(command, marker, sender = "test-extension") {
      let result;
      onMessage?.({ type: "voice-probe", command, marker }, { id: sender }, (reply) => { result = reply; });
      return result === undefined ? result : JSON.parse(JSON.stringify(result));
    },
  };
}

test("captures a correlated Web Audio sequence without suppressing native calls", () => {
  const { AudioBufferSourceNode, send } = load();
  const source = new AudioBufferSourceNode();
  assert.equal(send("status").recording, false);
  assert.equal(source.start(), "start result");
  assert.equal(send("status").events.length, 0);

  send("start");
  assert.throws(() => source.start(-1), RangeError);
  assert.equal(source.start(4, 0.5), "start result");
  send("mark", "unvoiced-next");
  source.stop(6);
  source.disconnect();
  source.dispatchEvent(new Event("ended"));
  assert.deepEqual(source.startedWith, [4, 0.5]);
  assert.deepEqual(source.stoppedWith, [6]);
  assert.equal(source.disconnected, true);

  const { events, recording } = send("stop");
  assert.equal(recording, false);
  assert.deepEqual(events.map((event) => event.type), [
    "buffer.start", "marker", "buffer.stop", "buffer.disconnect", "buffer.ended",
  ]);
  assert.deepEqual(events.filter((event) => event.id).map((event) => event.id), [1, 1, 1, 1]);
  assert.equal(events[0].duration, 3.5);
  assert.equal(events[0].offset, 0.5);
  assert.equal(events[2].when, 6);
  source.stop();
  assert.equal(send("status").events.length, 5);
});

test("restores saved continuation and applies changes to the current game frame", async () => {
  const { send, setContinuation } = load({ continueVoice: false });
  await Promise.resolve();
  assert.equal(send("status").continueVoice, false);
  setContinuation(true);
  assert.equal(send("status").continueVoice, true);
  setContinuation(false);
  assert.equal(send("status").continueVoice, false);
});

test("correlates the same buffer across sources and records existing mixer paths", () => {
  const { AudioBufferSourceNode, GainNode, AudioDestinationNode, send, startFromGameScript } = load();
  const first = new AudioBufferSourceNode();
  const second = new AudioBufferSourceNode();
  const voiceGain = new GainNode();
  const masterGain = new GainNode();
  const destination = new AudioDestinationNode();
  second.buffer = first.buffer;
  voiceGain.connect(masterGain);
  masterGain.connect(destination);
  assert.equal(first.connect(voiceGain), voiceGain);
  second.connect(voiceGain);

  send("start");
  startFromGameScript(first);
  first.stop();
  first.disconnect(voiceGain);
  first.dispatchEvent(new Event("ended"));
  second.start();
  const state = send("stop");
  const [start, stop, disconnect, ended, replacement] = state.events;
  assert.equal(state.schemaVersion, 3);
  assert.ok(state.hooks.connect);
  assert.deepEqual(state.events.map((event) => event.bufferId), [1, 1, 1, 1, 1]);
  assert.deepEqual(start.graph.map((edge) => edge.kind), ["GainNode", "GainNode", "AudioDestinationNode"]);
  assert.deepEqual(stop.graph, start.graph);
  assert.deepEqual(disconnect.graph, start.graph);
  assert.equal(ended.graph, undefined);
  assert.equal(replacement.graph[0].to, start.graph[0].to);
  assert.notEqual(replacement.id, start.id);
  assert.ok(start.callSite.includes("framework:1:15"), start.callSite.join(", "));
  assert.doesNotMatch(JSON.stringify(state), /game\.example|private\/|do-not-export/);
});

test("links native WASM audio imports with nested Web Audio calls on both loading paths", async () => {
  const name = (value) => [value.length, ...Buffer.from(value)];
  const section = (id, payload) => [id, payload.length, ...payload];
  const call = (index) => [0x20, 0, 0x20, 1, 0x20, 2, 0x20, 3, 0x10, index];
  const volumeCall = [0x20, 1, 0x20, 3, 0x10, 3];
  const body = [0, ...volumeCall, ...volumeCall, ...call(0), ...call(1), ...call(2), 0x1a, 0x0b];
  const bytes = Uint8Array.from([
    0, 97, 115, 109, 1, 0, 0, 0,
    ...section(1, [3, 0x60, 4, 0x7f, 0x7f, 0x7f, 0x7f, 0,
      0x60, 4, 0x7f, 0x7f, 0x7f, 0x7f, 1, 0x7f,
      0x60, 2, 0x7f, 0x7f, 0]),
    ...section(2, [4, ...name("env"), ...name("JS_Sound_Play"), 0, 0,
      ...name("env"), ...name("JS_Sound_Stop"), 0, 0,
      ...name("env"), ...name("JS_Sound_Load"), 0, 1,
      ...name("env"), ...name("JS_Sound_SetVolume"), 0, 2]),
    ...section(3, [1, 0]), ...section(7, [1, ...name("run"), 0, 4]),
    ...section(10, [1, body.length, ...body]),
  ]);

  for (const streaming of [false, true]) {
    const { AudioBufferSourceNode, instantiateUnity, send } = load();
    const source = new AudioBufferSourceNode();
    const play = (...args) => source.start(...args);
    const volumeCalls = [];
    const imports = Object.freeze({ env: Object.freeze({
      JS_Sound_Play: play,
      JS_Sound_Stop: (...args) => source.stop(...args),
      JS_Sound_Load: () => 4,
      JS_Sound_SetVolume: (...args) => volumeCalls.push(args),
    }) });
    const { instance } = await instantiateUnity(bytes, imports, streaming);
    assert.equal(send("status").hooks.unityImports, true);
    assert.equal(send("status").hooks.unityVolume, true);
    instance.exports.run(1, 5, 3, 4);
    assert.deepEqual(send("status").events, []);
    send("start");
    instance.exports.run(4, 5, 6, 7);
    const [volumeEvent, playEvent, audioStart, stopEvent, audioStop, loadEvent, ...rest] = send("stop").events;
    assert.deepEqual(volumeCalls, [[5, 4], [5, 4], [5, 7], [5, 7]]);
    assert.deepEqual([volumeEvent.type, volumeEvent.channelId, volumeEvent.volume, volumeEvent.lastPlayClipId],
      ["unity.volume", 5, 7, 1]);
    assert.equal(playEvent.volume, 7);
    assert.deepEqual(rest, []);
    assert.equal(imports.env.JS_Sound_Play, play);
    assert.deepEqual(source.startedWith, [4, 5, 6, 7]);
    assert.deepEqual(source.stoppedWith, [4, 5, 6, 7]);
    assert.deepEqual([playEvent.type, audioStart.type, stopEvent.type, audioStop.type],
      ["unity.play", "buffer.start", "unity.stop", "buffer.stop"]);
    assert.deepEqual([playEvent.clipId, playEvent.channelId, stopEvent.channelId], [4, 5, 4]);
    assert.equal(audioStart.unityCallId, playEvent.unityCallId);
    assert.equal(audioStop.unityCallId, stopEvent.unityCallId);
    assert.ok(playEvent.callSite.some((frame) => frame.startsWith("wasm[")));
    assert.deepEqual(Object.keys(playEvent.clipLoad).sort(),
      ["byteLength", "callSite", "decompress", "format", "soundType"]);
    assert.equal(playEvent.clipLoad.byteLength, 5);
    assert.equal(loadEvent.type, "unity.load");
    assert.equal(loadEvent.clipId, 4);
    assert.equal(loadEvent.byteLength, 5);
  }
});

test("applies targeted disconnects before taking the next graph snapshot", () => {
  const { AudioBufferSourceNode, GainNode, send } = load();
  const source = new AudioBufferSourceNode();
  const retained = new GainNode();
  const removed = new GainNode();
  source.connect(retained);
  source.connect(removed, 0, 1);
  send("start");
  source.start();
  source.disconnect(removed, 0, 1);
  source.stop();
  const [start, disconnect, stop] = send("stop").events;
  assert.equal(start.graph.length, 2);
  assert.deepEqual(disconnect.graph, start.graph);
  assert.deepEqual(stop.graph, [start.graph[0]]);
});

test("hands off continued dialogue before new audio starts even without a volume callback", () => {
  const advance = [
    "wasm[319375]:0x685df40", "wasm[319505]:0x686dde6", "wasm[342551]:0x74929e9",
    "wasm[40604]:0xfbe581", "wasm[167436]:0x3d1a297", "wasm[115371]:0x291c2b3",
    "wasm[128189]:0x2f6f92a", "wasm[168576]:0x3dd3a0a",
  ];
  const shared = ["wasm[167427]:0x3d16bcd", "wasm[70186]:0x189967b"];
  const sharedAdvance = [
    ...advance.slice(0, 4), "wasm[167430]:0x3d17987", "wasm[115371]:0x291bf48", ...advance.slice(6),
  ];
  let frames = [];
  const { AudioBufferSourceNode, GainNode, AudioDestinationNode, instantiateUnity, send } =
    load({ framesForImport: () => frames });
  const created = [];
  const originals = new Map();
  const clipIds = new Map([[34283, 1], [7144, 2], [778147, 3], [130000, 4]]);
  const durations = new Map([[1, 2.02010416666667], [2, 0.301833333333], [3, 47.0668125], [4, 7.6]]);
  const context = {
    currentTime: 1,
    destination: new AudioDestinationNode(),
    createBufferSource() {
      const source = new AudioBufferSourceNode();
      source.context = this;
      created.push(source);
      return source;
    },
    createGain() {
      return Object.assign(new GainNode(), { gain: { value: 0.1 } });
    },
  };
  const { env } = instantiateUnity(Uint8Array.of(), { env: {
    JS_Sound_Load: (_ptr, length) => clipIds.get(length),
    JS_Sound_SetVolume() {},
    StartSampling(channelId) {
      originals.get(channelId).connect(new (class AnalyserNode extends GainNode {})());
    },
    JS_Sound_Play(clipId, channelId) {
      const source = context.createBufferSource();
      source.buffer = { duration: durations.get(clipId) };
      const gain = context.createGain();
      source.connect(gain);
      gain.connect(context.destination);
      originals.set(channelId, source);
      source.start(context.currentTime, 0);
    },
    JS_Sound_Stop(channelId) {
      originals.get(channelId).stop();
      originals.get(channelId).disconnect();
    },
  } });

  assert.equal(send("enable-continuation").continueVoice, true);
  send("start");
  env.JS_Sound_Load(0, 34283, 1, 0);
  frames = shared;
  env.JS_Sound_Play(1, 4);
  const original = originals.get(4);
  original.connect(new (class AnalyserNode extends GainNode {})());
  original.playbackRate.value = 1.25;
  original.estimatePlaybackPosition = () => 1.125;
  context.currentTime = 2;
  frames = sharedAdvance;
  env.JS_Sound_Stop(4, 0);
  const continued = created.at(-1);
  assert.deepEqual(continued.startedWith, [0, 1.125]);
  assert.equal(continued.playbackRate.value, 1.25);
  assert.equal(continued.stoppedWith, undefined);

  frames = shared;
  env.JS_Sound_Load(0, 7144, 1, 8);
  env.JS_Sound_Play(2, 4);
  assert.equal(continued.stoppedWith, undefined);

  env.JS_Sound_Load(0, 778147, 1, 0);
  env.JS_Sound_Play(3, 4);
  assert.equal(continued.stoppedWith, undefined);

  env.JS_Sound_Load(0, 130000, 1, 0);
  env.JS_Sound_Play(4, 4);
  assert.deepEqual(continued.stoppedWith, []);
  env.StartSampling(4);
  context.currentTime = 3;
  frames = sharedAdvance;
  env.JS_Sound_Stop(4, 0);
  assert.deepEqual(created.at(-1).startedWith, [0, 1]);
  const { events } = send("stop");
  const handoff = events.findIndex((event) => event.type === "voice.handoff");
  assert.equal(events[handoff].clipId, 4);
  assert.equal(events[handoff + 1].type, "buffer.start");
});

test("bounds the timeline and resets both records and node tracking on start", () => {
  const { AudioBufferSourceNode, send } = load();
  send("start");
  const source = new AudioBufferSourceNode();
  source.start();
  for (let count = 0; count < 500; count += 1) send("mark", "voice-line");
  send("mark", "unknown-marker");
  const { events, dropped } = send("stop");
  assert.equal(events.length, 500);
  assert.equal(dropped, 1);
  assert.equal(events[0].seq, 2);
  send("start");
  source.stop();
  source.dispatchEvent(new Event("ended"));
  assert.deepEqual(send("status").events, []);
});

test("responds only in the game frame and only to the extension sender", () => {
  assert.equal(load({ pathname: "/content/AtomGuide" }).send("status"), undefined);
  assert.equal(load().send("start", undefined, "another-extension"), undefined);
  assert.match(load({ withProbe: false }).send("status").error, /未找到音频探针/);
});

test("manifest references existing files and injects the probe into the main world early", () => {
  const manifest = JSON.parse(read("manifest.json"));
  const [main, isolated, pageControls] = manifest.content_scripts;
  assert.equal(manifest.manifest_version, 3);
  assert.equal(main.world, "MAIN");
  assert.equal(main.run_at, "document_start");
  assert.equal(main.all_frames, true);
  assert.deepEqual(main.matches, isolated.matches);
  assert.equal(pageControls.all_frames, undefined);
  for (const file of [manifest.action.default_popup, manifest.background.service_worker,
    ...main.js, ...isolated.js, ...pageControls.js]) {
    assert.ok(read(file).length > 0);
  }
});

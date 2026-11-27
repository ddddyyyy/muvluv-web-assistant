const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const extension = path.join(__dirname, "..", "extension");
const read = (file) => fs.readFileSync(path.join(extension, file), "utf8");

function load({ pathname = "/Content/Atom", withProbe = true } = {}) {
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
    start(...args) {
      if (args[0] < 0) throw new RangeError("invalid start time");
      this.startedWith = args;
      return "start result";
    }
    stop(...args) { this.stoppedWith = args; }
  }

  const document = new EventTarget();
  let onMessage;
  const page = vm.createContext({
    document, AudioNode, AudioBufferSourceNode, CustomEvent, performance,
    location: { pathname },
  });
  const isolated = vm.createContext({
    document, CustomEvent, location: { pathname },
    chrome: { runtime: { id: "test-extension", onMessage: { addListener(fn) { onMessage = fn; } } } },
  });
  if (withProbe) vm.runInContext(read("audio-probe.js"), page);
  vm.runInContext(read("bridge.js"), isolated);

  return {
    AudioBufferSourceNode,
    GainNode,
    AudioDestinationNode,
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
  const body = [0, ...call(0), ...call(1), 0x0b];
  const bytes = Uint8Array.from([
    0, 97, 115, 109, 1, 0, 0, 0,
    ...section(1, [1, 0x60, 4, 0x7f, 0x7f, 0x7f, 0x7f, 0]),
    ...section(2, [2, ...name("env"), ...name("JS_Sound_Play"), 0, 0,
      ...name("env"), ...name("JS_Sound_Stop"), 0, 0]),
    ...section(3, [1, 0]), ...section(7, [1, ...name("run"), 0, 2]),
    ...section(10, [1, body.length, ...body]),
  ]);

  for (const streaming of [false, true]) {
    const { AudioBufferSourceNode, instantiateUnity, send } = load();
    const source = new AudioBufferSourceNode();
    const play = (...args) => source.start(...args);
    const imports = Object.freeze({ env: Object.freeze({
      JS_Sound_Play: play,
      JS_Sound_Stop: (...args) => source.stop(...args),
    }) });
    const { instance } = await instantiateUnity(bytes, imports, streaming);
    assert.equal(send("status").hooks.unityImports, true);
    instance.exports.run(1, 2, 3, 4);
    assert.deepEqual(send("status").events, []);
    send("start");
    instance.exports.run(4, 5, 6, 7);
    const [playEvent, audioStart, stopEvent, audioStop] = send("stop").events;
    assert.equal(imports.env.JS_Sound_Play, play);
    assert.deepEqual(source.startedWith, [4, 5, 6, 7]);
    assert.deepEqual(source.stoppedWith, [4, 5, 6, 7]);
    assert.deepEqual([playEvent.type, audioStart.type, stopEvent.type, audioStop.type],
      ["unity.play", "buffer.start", "unity.stop", "buffer.stop"]);
    assert.deepEqual([playEvent.clipId, playEvent.channelId, stopEvent.channelId], [4, 5, 4]);
    assert.equal(audioStart.unityCallId, playEvent.unityCallId);
    assert.equal(audioStop.unityCallId, stopEvent.unityCallId);
    assert.ok(playEvent.callSite.some((frame) => frame.startsWith("wasm[")));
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
  const [main, isolated] = manifest.content_scripts;
  assert.equal(manifest.manifest_version, 3);
  assert.equal(main.world, "MAIN");
  assert.equal(main.run_at, "document_start");
  assert.equal(main.all_frames, true);
  assert.deepEqual(main.matches, isolated.matches);
  for (const file of [manifest.action.default_popup, ...main.js, ...isolated.js]) {
    assert.ok(read(file).length > 0);
  }
});

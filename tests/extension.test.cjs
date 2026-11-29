const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const extension = path.join(__dirname, "..", "extension");
const read = (file) => fs.readFileSync(path.join(extension, file), "utf8");

function load({ framesForImport }) {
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
  let onPreferenceChanged;
  const page = vm.createContext({
    document, AudioNode, AudioBufferSourceNode, CustomEvent, performance,
    location: { pathname: "/Content/Atom" },
    WebAssembly: { instantiate: (_module, imports) => imports },
    framesForImport,
  });
  vm.runInContext(`
    Error.captureStackTrace = (target, wrapper) => {
      target.stack = ["Error", ...framesForImport(wrapper.name)
        .map(frame => "    at wasm (" + frame.replace("wasm[", "wasm-function[") + ")")].join("\\n");
    };
  `, page);
  const isolated = vm.createContext({
    document, CustomEvent, location: { pathname: "/Content/Atom" },
    chrome: {
      storage: {
        local: { get: async () => ({ continueVoice: true }) },
        onChanged: { addListener(fn) { onPreferenceChanged = fn; } },
      },
    },
  });
  vm.runInContext(read("voice-continuation.js"), page);
  vm.runInContext(read("bridge.js"), isolated);

  return {
    AudioBufferSourceNode, GainNode, AudioDestinationNode,
    setContinuation(enabled) {
      onPreferenceChanged({ continueVoice: { newValue: enabled } }, "local");
    },
    instantiateUnity(imports) {
      page.fixtureImports = imports;
      return vm.runInContext("WebAssembly.instantiate(undefined, fixtureImports)", page);
    },
  };
}

test("restores a disabled preference and applies later changes", async () => {
  const document = new EventTarget();
  const settings = [];
  document.addEventListener("muvluv:continue-voice", (event) => settings.push(event.detail));
  let onChanged;
  vm.runInNewContext(read("bridge.js"), {
    document, CustomEvent, location: { pathname: "/Content/Atom" },
    chrome: { storage: {
      local: { get: async () => ({ continueVoice: false }) },
      onChanged: { addListener(listener) { onChanged = listener; } },
    } },
  });
  await Promise.resolve();
  onChanged({ continueVoice: { newValue: true } }, "local");
  assert.deepEqual(settings, [false, true]);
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
  const { AudioBufferSourceNode, GainNode, AudioDestinationNode, instantiateUnity, setContinuation } =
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
  const { env } = instantiateUnity({ env: {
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
  const lastContinuation = created.at(-1);
  assert.equal(lastContinuation.stoppedWith, undefined);
  setContinuation(false);
  assert.deepEqual(lastContinuation.stoppedWith, []);
  setContinuation(true);

  frames = [];
  env.JS_Sound_Play(1, 4);
  context.currentTime = 4;
  frames = sharedAdvance;
  env.JS_Sound_Stop(4, 0);
  const skipped = created.at(-1);
  assert.deepEqual(skipped.startedWith, [0, 1]);
  frames = [];
  env.JS_Sound_Stop(4, 0);
  assert.deepEqual(skipped.stoppedWith, []);
});

test("manifest references existing files and injects voice continuation into the main world early", () => {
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

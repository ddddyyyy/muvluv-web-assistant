const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const extension = path.join(__dirname, "..", "extension");
const read = (file) => fs.readFileSync(path.join(extension, file), "utf8");

function load({ pathname = "/Content/Atom", withProbe = true } = {}) {
  class AudioNode extends EventTarget {
    disconnect() { this.disconnected = true; }
  }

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

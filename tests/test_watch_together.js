/**
 * Watch-together prefs, control/heartbeat sync, latency-aware follow.
 */
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const SRC = path.join(__dirname, "../fronts/room/watch-together.js");
const ROOM = path.join(__dirname, "../fronts/room/clevertree-room.js");
const CT = path.join(__dirname, "../fronts/room/ct-builtins.js");

const store = {};
const localStorage = {
  getItem(k) {
    return Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null;
  },
  setItem(k, v) {
    store[k] = String(v);
  },
  removeItem(k) {
    delete store[k];
  },
};

const sent = [];
const mediaListeners = {};

const sandbox = {
  console,
  localStorage,
  Date,
  setInterval: () => 1,
  clearInterval: () => {},
  setTimeout: (fn) => {
    setImmediate(() => {
      try {
        fn();
      } catch (e) {}
    });
    return 1;
  },
  clearTimeout: () => {},
  document: {
    createElement() {
      return {
        style: {},
        setAttribute() {},
        appendChild() {},
        querySelector() {
          return null;
        },
        querySelectorAll() {
          return [];
        },
        addEventListener() {},
        classList: { toggle() {}, add() {}, remove() {} },
      };
    },
    getElementById() {
      return null;
    },
    head: { appendChild() {} },
    querySelectorAll() {
      return [];
    },
    querySelector() {
      return null;
    },
    addEventListener() {},
    removeEventListener() {},
    fullscreenElement: null,
  },
  BroadcastChannel: function () {
    this.postMessage = (o) => {
      try {
        sent.push(JSON.parse(JSON.stringify(o)));
      } catch (e) {
        sent.push(o);
      }
    };
    this.onmessage = null;
  },
  module: { exports: {} },
  globalThis: null,
};
sandbox.globalThis = sandbox;
sandbox.self = sandbox;
sandbox.window = sandbox;

const fakeEl = {
  currentTime: 10,
  playbackRate: 1,
  readyState: 3,
  classList: {
    _fs: false,
    contains(c) {
      return c === "ct-media-fs" && this._fs;
    },
    add(c) {
      if (c === "ct-media-fs") this._fs = true;
    },
    remove(c) {
      if (c === "ct-media-fs") this._fs = false;
    },
  },
  addEventListener(type, fn) {
    mediaListeners[type] = fn;
  },
  removeEventListener(type) {
    delete mediaListeners[type];
  },
};

let fsOn = false;
const fsCalls = [];
sandbox.ClevertreeMediaController = {
  getState() {
    return { playing: true, url: "https://cdn.example/video.mp4", active: true };
  },
  getElement() {
    return fakeEl;
  },
  play(url) {
    return Promise.resolve({ ok: true });
  },
  pause() {},
  resume() {
    return Promise.resolve({ ok: true });
  },
  subscribe() {
    return function () {};
  },
  isFullscreen() {
    return fsOn;
  },
  enterFullscreen() {
    fsCalls.push("enter");
    fsOn = true;
    fakeEl.classList._fs = true;
    return true;
  },
  exitFullscreen() {
    fsCalls.push("exit");
    fsOn = false;
    fakeEl.classList._fs = false;
    return true;
  },
  fullscreen() {
    return fsOn ? this.exitFullscreen() : this.enterFullscreen();
  },
};

vm.runInNewContext(fs.readFileSync(SRC, "utf8"), sandbox);
const WT = sandbox.ClevertreeWatchTogether || sandbox.module.exports;
assert.ok(WT, "ClevertreeWatchTogether exports");
assert.strictEqual(WT.PREFS_KEY, "clevertree.cast.v1");
assert.strictEqual(WT.HEARTBEAT_MS, 15000, "heartbeat 15s");
assert.strictEqual(WT.STALE_MS, 45000, "stale ~45s");
assert.ok(WT.STALE_MS >= WT.HEARTBEAT_MS * 2);

const defaults = WT.readPrefs();
assert.strictEqual(defaults.lanBroadcast, true);
assert.strictEqual(defaults.notify, true);
assert.strictEqual(defaults.autoConnect, false);
assert.strictEqual(defaults.remoteFullscreen, "enter");
assert.strictEqual(WT.cycleRemoteFullscreen(), "mirror");
assert.strictEqual(WT.readPrefs().remoteFullscreen, "mirror");
assert.strictEqual(WT.cycleRemoteFullscreen(), "off");
assert.strictEqual(WT.cycleRemoteFullscreen(), "enter");
assert.ok(/Auto enter/i.test(WT.fsModeLabel("enter")));

/* Latency-aware target */
const now = Date.now();
assert.strictEqual(
  WT.computeFollowTargetMs({
    position_ms: 10000,
    paused: true,
    sent_at_ms: now - 500,
    rate: 1,
  }),
  10000,
  "paused: no lag extrapolation"
);
const playingTarget = WT.computeFollowTargetMs({
  cast_id: "lag-test",
  position_ms: 10000,
  paused: false,
  sent_at_ms: now - 500,
  rate: 1,
});
assert.ok(playingTarget >= 10000, "playing advances by lag");
assert.ok(playingTarget <= 10000 + WT.LAG_CLAMP_MS + 1);

WT.writePrefs({
  lanBroadcast: true,
  notify: true,
  autoConnect: false,
  remoteFullscreen: "enter",
});
sent.length = 0;
fsOn = false;

const started = WT.startFromMedia({
  src: "https://cdn.example/video.mp4",
  title: "Demo",
  nick: "host",
});
assert.ok(started.ok);
assert.ok(
  sent.some(
    (p) =>
      p.op === "start" &&
      p.sent_at_ms &&
      p.rate === 1 &&
      typeof p.fullscreen === "boolean"
  ),
  "start includes sent_at_ms + fullscreen"
);

function tick() {
  return new Promise((resolve) => setImmediate(resolve));
}

async function main() {
  assert.ok(mediaListeners.seeked, "seeked listener bound");
  sent.length = 0;
  mediaListeners.seeked();
  await tick();
  assert.ok(
    sent.some((p) => p.op === "control" && p.reason === "seek" && p.sent_at_ms),
    "seeked emits control"
  );

  sent.length = 0;
  WT.sendControl("pause");
  assert.ok(sent.some((p) => p.op === "control" && p.reason === "pause"));

  WT.stopHost();

  /* Remote control + heartbeat retain fields */
  WT.onLanMessage(
    JSON.stringify({
      v: 1,
      type: "watch",
      op: "control",
      cast_id: "c-peer-1",
      device_id: "peer-device",
      nick: "alice",
      title: "Demo",
      src: "https://cdn.example/video.mp4",
      position_ms: 45000,
      paused: false,
      sent_at_ms: Date.now() - 200,
      rate: 1,
      reason: "seek",
    })
  );
  const rem = WT.listRemotes()[0];
  assert.strictEqual(rem.position_ms, 45000);
  assert.strictEqual(rem.reason, "seek");
  assert.strictEqual(rem.last_op, "control");
  assert.ok(rem.sent_at_ms);

  WT.onLanMessage(
    JSON.stringify({
      v: 1,
      type: "watch",
      op: "heartbeat",
      cast_id: "c-peer-1",
      device_id: "peer-device",
      nick: "alice",
      title: "Demo",
      src: "https://cdn.example/video.mp4",
      position_ms: 60000,
      paused: true,
      sent_at_ms: Date.now(),
      rate: 1,
      reason: "tick",
    })
  );
  assert.strictEqual(WT.listRemotes().length, 1);
  assert.strictEqual(WT.listRemotes()[0].position_ms, 60000);
  assert.strictEqual(WT.listRemotes()[0].last_op, "heartbeat");
  assert.strictEqual(WT.listRemotes()[0].paused, true);
  assert.strictEqual(
    typeof WT.listRemotes()[0].fullscreen,
    "boolean",
    "remote sess stores fullscreen"
  );
  const seeks = [];
  const plays = [];
  let t = 0;
  fsCalls.length = 0;
  fsOn = false;
  sandbox.ClevertreeMediaController = {
    getState() {
      return {
        playing: true,
        url: "https://cdn.example/video.mp4",
        active: true,
      };
    },
    getElement() {
      return {
        get currentTime() {
          return t;
        },
        set currentTime(v) {
          t = v;
          seeks.push(v);
        },
        playbackRate: 1,
        readyState: 3,
        buffered: { length: 0 },
        paused: false,
        classList: fakeEl.classList,
        addEventListener() {},
        removeEventListener() {},
      };
    },
    play(url) {
      plays.push(url);
      return Promise.resolve({ ok: true });
    },
    pause() {},
    resume() {
      return Promise.resolve({ ok: true });
    },
    subscribe() {
      return function () {};
    },
    isFullscreen() {
      return fsOn;
    },
    enterFullscreen() {
      fsCalls.push("enter");
      fsOn = true;
      return true;
    },
    exitFullscreen() {
      fsCalls.push("exit");
      fsOn = false;
      return true;
    },
  };

  WT.writePrefs({ remoteFullscreen: "enter" });
  const joinRes = await WT.join(WT.listRemotes()[0]);
  assert.ok(joinRes && joinRes.ok !== false);
  assert.deepStrictEqual(plays, ["https://cdn.example/video.mp4"]);
  assert.ok(fsCalls.includes("enter"), "default enter FS on join");

  /* Missed control → heartbeat reconcile */
  fsCalls.length = 0;
  fsOn = false;
  WT.writePrefs({ remoteFullscreen: "enter" });
  WT.onLanMessage(
    JSON.stringify({
      v: 1,
      type: "watch",
      op: "start",
      cast_id: "c-fs-1",
      device_id: "peer-device",
      nick: "alice",
      title: "FS",
      src: "https://cdn.example/video.mp4",
      position_ms: 0,
      paused: false,
      fullscreen: false,
      sent_at_ms: Date.now(),
      rate: 1,
    })
  );
  await WT.join(WT.listRemotes().find((r) => r.cast_id === "c-fs-1"));
  fsCalls.length = 0;
  fsOn = false;
  WT.onLanMessage(
    JSON.stringify({
      v: 1,
      type: "watch",
      op: "heartbeat",
      cast_id: "c-fs-1",
      device_id: "peer-device",
      nick: "alice",
      title: "FS",
      src: "https://cdn.example/video.mp4",
      position_ms: 1000,
      paused: false,
      fullscreen: true,
      sent_at_ms: Date.now(),
      rate: 1,
      reason: "tick",
    })
  );
  assert.deepStrictEqual(fsCalls, ["enter"], "heartbeat enters once when missed control");
  fsCalls.length = 0;
  WT.onLanMessage(
    JSON.stringify({
      v: 1,
      type: "watch",
      op: "heartbeat",
      cast_id: "c-fs-1",
      device_id: "peer-device",
      nick: "alice",
      title: "FS",
      src: "https://cdn.example/video.mp4",
      position_ms: 2000,
      paused: false,
      fullscreen: true,
      sent_at_ms: Date.now(),
      rate: 1,
      reason: "tick",
    })
  );
  assert.deepStrictEqual(fsCalls, [], "second heartbeat idempotent");

  /* mirror exits on fullscreen false */
  WT.writePrefs({ remoteFullscreen: "mirror" });
  fsOn = true;
  fsCalls.length = 0;
  WT.onLanMessage(
    JSON.stringify({
      v: 1,
      type: "watch",
      op: "control",
      cast_id: "c-fs-1",
      device_id: "peer-device",
      nick: "alice",
      title: "FS",
      src: "https://cdn.example/video.mp4",
      position_ms: 3000,
      paused: false,
      fullscreen: false,
      reason: "fullscreen_exit",
      sent_at_ms: Date.now(),
      rate: 1,
    })
  );
  assert.deepStrictEqual(fsCalls, ["exit"], "mirror exits on host exit");

  /* off never FS */
  WT.writePrefs({ remoteFullscreen: "off" });
  fsOn = false;
  fsCalls.length = 0;
  WT.onLanMessage(
    JSON.stringify({
      v: 1,
      type: "watch",
      op: "heartbeat",
      cast_id: "c-fs-1",
      device_id: "peer-device",
      nick: "alice",
      title: "FS",
      src: "https://cdn.example/video.mp4",
      position_ms: 4000,
      paused: false,
      fullscreen: true,
      sent_at_ms: Date.now(),
      rate: 1,
      reason: "tick",
    })
  );
  assert.deepStrictEqual(fsCalls, [], "off ignores fullscreen");

  /* enter mode ignores exit */
  WT.writePrefs({ remoteFullscreen: "enter" });
  fsOn = true;
  fsCalls.length = 0;
  WT.onLanMessage(
    JSON.stringify({
      v: 1,
      type: "watch",
      op: "control",
      cast_id: "c-fs-1",
      device_id: "peer-device",
      nick: "alice",
      title: "FS",
      src: "https://cdn.example/video.mp4",
      position_ms: 5000,
      paused: false,
      fullscreen: false,
      reason: "fullscreen_exit",
      sent_at_ms: Date.now(),
      rate: 1,
    })
  );
  assert.deepStrictEqual(fsCalls, [], "enter pref ignores host exit");

  WT.onLanMessage(
    JSON.stringify({
      v: 1,
      type: "watch",
      op: "stop",
      cast_id: "c-peer-1",
      device_id: "peer-device",
    })
  );
  WT.onLanMessage(
    JSON.stringify({
      v: 1,
      type: "watch",
      op: "stop",
      cast_id: "c-fs-1",
      device_id: "peer-device",
    })
  );

  const roomJs = fs.readFileSync(ROOM, "utf8");
  assert.ok(/watch-together\.js/.test(roomJs));
  assert.ok(/watch-fs-cycle/.test(roomJs), "room settings has FS cycle");
  const ctJs = fs.readFileSync(CT, "utf8");
  assert.ok(/ClevertreeWatchTogether/.test(ctJs));

  const docs = fs.readFileSync(
    path.join(__dirname, "../docs/watch-together.md"),
    "utf8"
  );
  assert.ok(/15s|15000|control/.test(docs));
  assert.ok(/remoteFullscreen/.test(docs));
  assert.ok(/fullscreen/.test(docs));

  console.log("test_watch_together: ok");
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});

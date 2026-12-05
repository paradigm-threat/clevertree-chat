/**
 * Watch-together prefs, event-only control sync, hard stop, peer Sync.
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
let stopCalls = 0;
let exitFsCalls = 0;
let timerSeq = 0;
const pendingTimers = new Map();

const sandbox = {
  console,
  localStorage,
  Date,
  setInterval: () => 1,
  clearInterval: () => {},
  setTimeout: (fn, ms) => {
    const id = ++timerSeq;
    const delay = Number(ms) || 0;
    /* Flush short debounce timers; keep Sync timeout pending until cleared. */
    if (delay <= 200) {
      setImmediate(() => {
        if (!pendingTimers.has(id)) return;
        pendingTimers.delete(id);
        try {
          fn();
        } catch (e) {}
      });
    }
    pendingTimers.set(id, fn);
    return id;
  },
  clearTimeout: (id) => {
    pendingTimers.delete(id);
  },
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
  getPositionMs() {
    return Math.floor((fakeEl.currentTime || 0) * 1000);
  },
  play() {
    return Promise.resolve({ ok: true });
  },
  pause() {},
  resume() {
    return Promise.resolve({ ok: true });
  },
  stop() {
    stopCalls += 1;
  },
  seek(ms) {
    fakeEl.currentTime = ms / 1000;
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
    exitFsCalls += 1;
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
assert.strictEqual(WT.STALE_MS, 45000, "stale ~45s");
assert.strictEqual(WT.CONTROL_SYNC_SKEW_MS, 400);
assert.ok(!("HEARTBEAT_MS" in WT), "no heartbeat export");
assert.ok(!("SOFT_SYNC_SKEW_MS" in WT), "no soft sync export");
assert.ok(typeof WT.requestSync === "function");

const defaults = WT.readPrefs();
assert.strictEqual(defaults.lanBroadcast, true);
assert.strictEqual(defaults.notify, true);
assert.strictEqual(defaults.autoConnect, false);
assert.strictEqual(defaults.receiverModeOnStartup, false);
assert.strictEqual(defaults.remoteFullscreen, "enter");
assert.strictEqual(defaults.youtubePlayer, "external");
assert.ok(typeof WT.enterReceiverMode === "function");
assert.ok(typeof WT.exitReceiverMode === "function");
assert.ok(typeof WT.isReceiverMode === "function");
assert.ok(typeof WT.onRtpPresence === "function");
assert.strictEqual(WT.isReceiverMode(), false);
assert.ok(WT.enterReceiverMode().ok);
assert.strictEqual(WT.isReceiverMode(), true);
assert.ok(WT.exitReceiverMode().ok);
assert.strictEqual(WT.isReceiverMode(), false);
WT.writePrefs({ receiverModeOnStartup: true });
assert.strictEqual(WT.readPrefs().receiverModeOnStartup, true);
WT.writePrefs({ receiverModeOnStartup: false });
assert.strictEqual(WT.cycleRemoteFullscreen(), "mirror");
assert.strictEqual(WT.readPrefs().remoteFullscreen, "mirror");
assert.strictEqual(WT.cycleRemoteFullscreen(), "off");
assert.strictEqual(WT.cycleRemoteFullscreen(), "enter");
assert.ok(/Auto enter/i.test(WT.fsModeLabel("enter")));
assert.strictEqual(WT.cycleYoutubePlayer(), "webview");
assert.strictEqual(WT.readPrefs().youtubePlayer, "webview");
assert.strictEqual(WT.cycleYoutubePlayer(), "external");
assert.ok(/External/i.test(WT.youtubePlayerLabel("external")));
assert.ok(/WebView/i.test(WT.youtubePlayerLabel("webview")));

assert.ok(WT.isYoutubeUrl("https://www.youtube.com/watch?v=dQw4w9WgXcQ"));
assert.ok(WT.isYoutubeUrl("https://youtu.be/dQw4w9WgXcQ"));
assert.ok(WT.isYoutubeUrl("vnd.youtube:dQw4w9WgXcQ"));
assert.ok(!WT.isYoutubeUrl("https://cdn.example/video.mp4"));
assert.strictEqual(WT.detectDelivery(null, "https://cdn.example/a.mp4"), "url");
assert.strictEqual(
  WT.detectDelivery({ kind: "smb", locator: "smb://nas/a.mkv" }, "http://127.0.0.1:9/x"),
  "rtp"
);
assert.strictEqual(
  WT.detectDelivery({ kind: "dlna", dlna_http: "http://nas/item" }, "http://nas/item"),
  "rtp"
);
assert.strictEqual(WT.detectDelivery(null, "https://youtu.be/abc123"), null);
assert.strictEqual(WT.detectDelivery({ kind: "youtube" }, "https://cdn.example/x"), null);
assert.ok(WT.RTP_URL && /^rtp:\/\//.test(WT.RTP_URL));
assert.strictEqual(WT.DELIVERY.rtp, "rtp");
assert.strictEqual(WT.DELIVERY.url, "url");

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
assert.ok(!sent.some((p) => p.op === "heartbeat"), "start does not emit heartbeat");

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
  assert.ok(sent.some((p) => p.op === "stop"), "stopHost emits stop");

  /* Remote control retains fields; heartbeat ignored */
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
      fullscreen: false,
    })
  );
  const rem = WT.listRemotes()[0];
  assert.strictEqual(rem.position_ms, 45000);
  assert.strictEqual(rem.reason, "seek");
  assert.strictEqual(rem.last_op, "control");
  assert.ok(rem.sent_at_ms);

  const beforeHb = rem.position_ms;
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
      fullscreen: true,
    })
  );
  assert.strictEqual(WT.listRemotes().length, 1);
  assert.strictEqual(
    WT.listRemotes()[0].position_ms,
    beforeHb,
    "heartbeat ignored — position unchanged"
  );
  assert.strictEqual(WT.listRemotes()[0].last_op, "control");

  const seeks = [];
  const plays = [];
  let t = 0;
  let playing = true;
  stopCalls = 0;
  exitFsCalls = 0;
  fsCalls.length = 0;
  fsOn = false;
  sandbox.ClevertreeMediaController = {
    getState() {
      return {
        playing,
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
        paused: !playing,
        classList: fakeEl.classList,
        addEventListener() {},
        removeEventListener() {},
      };
    },
    getPositionMs() {
      return Math.floor(t * 1000);
    },
    play(url) {
      plays.push(url);
      playing = true;
      return Promise.resolve({ ok: true });
    },
    pause() {
      playing = false;
    },
    resume() {
      playing = true;
      return Promise.resolve({ ok: true });
    },
    stop() {
      stopCalls += 1;
      playing = false;
    },
    seek(ms) {
      t = ms / 1000;
      seeks.push(t);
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
      exitFsCalls += 1;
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
  assert.ok(WT.isFollowing(), "following after join");

  /* Control seek once (not heartbeat) */
  seeks.length = 0;
  t = 1;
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
      position_ms: 90000,
      paused: false,
      sent_at_ms: Date.now(),
      rate: 1,
      reason: "seek",
      fullscreen: true,
    })
  );
  assert.ok(seeks.length >= 1, "control seeks once");
  assert.ok(seeks[0] >= 89, "control seek near host position");

  /* Heartbeat while following must not yank */
  const afterControl = seeks.length;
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
      position_ms: 1000,
      paused: false,
      sent_at_ms: Date.now(),
      rate: 1,
      reason: "tick",
      fullscreen: true,
    })
  );
  assert.strictEqual(seeks.length, afterControl, "heartbeat does not seek");

  /* FS via start/control (not heartbeat) */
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
      op: "control",
      cast_id: "c-fs-1",
      device_id: "peer-device",
      nick: "alice",
      title: "FS",
      src: "https://cdn.example/video.mp4",
      position_ms: 1000,
      paused: false,
      fullscreen: true,
      reason: "fullscreen",
      sent_at_ms: Date.now(),
      rate: 1,
    })
  );
  assert.deepStrictEqual(fsCalls, ["enter"], "control enters FS");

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
      op: "control",
      cast_id: "c-fs-1",
      device_id: "peer-device",
      nick: "alice",
      title: "FS",
      src: "https://cdn.example/video.mp4",
      position_ms: 4000,
      paused: false,
      fullscreen: true,
      reason: "fullscreen",
      sent_at_ms: Date.now(),
      rate: 1,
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

  /* Hard stop → peer mc.stop + exit FS */
  stopCalls = 0;
  exitFsCalls = 0;
  WT.onLanMessage(
    JSON.stringify({
      v: 1,
      type: "watch",
      op: "stop",
      cast_id: "c-fs-1",
      device_id: "peer-device",
    })
  );
  assert.ok(stopCalls >= 1, "stop calls mc.stop");
  assert.ok(exitFsCalls >= 1, "stop exits fullscreen");
  assert.ok(!WT.isFollowing(), "cleared following after stop");

  WT.onLanMessage(
    JSON.stringify({
      v: 1,
      type: "watch",
      op: "stop",
      cast_id: "c-peer-1",
      device_id: "peer-device",
    })
  );

  /* --- Peer Sync --- */
  sent.length = 0;
  WT.onLanMessage(
    JSON.stringify({
      v: 1,
      type: "watch",
      op: "start",
      cast_id: "c-sync-1",
      device_id: "peer-device",
      nick: "bob",
      title: "SyncMe",
      src: "https://cdn.example/video.mp4",
      position_ms: 10000,
      paused: false,
      fullscreen: false,
      sent_at_ms: Date.now(),
      rate: 1,
    })
  );
  await WT.join(WT.listRemotes().find((r) => r.cast_id === "c-sync-1"));
  assert.ok(WT.isFollowing());

  seeks.length = 0;
  t = 5;
  playing = true;
  const syncStart = WT.requestSync();
  assert.ok(syncStart.ok, "sync_req ok");
  const req = sent.find((p) => p.op === "sync_req");
  assert.ok(req, "emits sync_req");
  assert.strictEqual(req.cast_id, "c-sync-1");
  assert.ok(req.req_id);

  const debounced = WT.requestSync();
  assert.strictEqual(debounced.error, "in_flight", "debounce overlapping Sync");

  /* Simulate host answering as a separate device would — deliver sync_res to peer.
   * Host path: start local host then answer sync_req. */
  WT.stopHost(true);
  /* Still following after silent stopHost? stopHost clears host only — keep follow. */
  assert.ok(WT.isFollowing());

  seeks.length = 0;
  t = 5;
  const rttSentAt = req.sent_at_ms;
  WT.onLanMessage(
    JSON.stringify({
      v: 1,
      type: "watch",
      op: "sync_res",
      cast_id: "c-sync-1",
      device_id: "other-host",
      req_id: req.req_id,
      position_ms: 50000,
      paused: false,
      rate: 1,
      sent_at_ms: Date.now(),
      host_ready: true,
    })
  );
  await tick();
  await tick();
  assert.ok(seeks.length >= 1, "sync_res seeks");
  const targetSec = seeks[seeks.length - 1];
  assert.ok(targetSec >= 50, "compensated target >= host position");
  assert.ok(targetSec <= 50 + (WT.SYNC_RTT_CLAMP_MS / 1000) + 1, "RTT clamp");

  /* Host paused → no RTT lead */
  seeks.length = 0;
  t = 1;
  const sync2 = WT.requestSync();
  assert.ok(sync2.ok);
  const req2 = sent.filter((p) => p.op === "sync_req").pop();
  WT.onLanMessage(
    JSON.stringify({
      v: 1,
      type: "watch",
      op: "sync_res",
      cast_id: "c-sync-1",
      device_id: "other-host",
      req_id: req2.req_id,
      position_ms: 12000,
      paused: true,
      rate: 1,
      sent_at_ms: Date.now(),
      host_ready: true,
    })
  );
  await tick();
  await tick();
  assert.ok(seeks.length >= 1);
  assert.strictEqual(seeks[seeks.length - 1], 12, "paused: exact position, no lead");

  /* Host answers sync_req */
  WT.writePrefs({ lanBroadcast: true });
  const hostStart = WT.startFromMedia({
    src: "https://cdn.example/video.mp4",
    title: "HostSync",
    nick: "host",
  });
  assert.ok(hostStart.ok);
  const hostCast = WT.getHostSession().cast_id;
  sent.length = 0;
  fakeEl.currentTime = 33;
  WT.onLanMessage(
    JSON.stringify({
      v: 1,
      type: "watch",
      op: "sync_req",
      cast_id: hostCast,
      device_id: "follower-device",
      req_id: "s-test-1",
      sent_at_ms: Date.now(),
    })
  );
  const res = sent.find((p) => p.op === "sync_res");
  assert.ok(res, "host emits sync_res");
  assert.strictEqual(res.req_id, "s-test-1");
  assert.strictEqual(res.cast_id, hostCast);
  assert.ok(typeof res.position_ms === "number");
  assert.ok("host_ready" in res);
  WT.stopHost();

  /* YouTube must not enter watch-together cast */
  const ytBlock = WT.startFromMedia({
    src: "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    title: "Trailer",
  });
  assert.ok(!ytBlock.ok);
  assert.strictEqual(ytBlock.error, "youtube_no_cast");
  assert.ok(!WT.getHostSession(), "no host session for YouTube");

  const ytJoin = await WT.join({
    cast_id: "c-yt",
    src: "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    network: { kind: "youtube" },
  });
  assert.ok(!ytJoin.ok);
  assert.strictEqual(ytJoin.error, "youtube_no_cast");

  /* HTTPS / Bunny → URL delivery (no AndroidRoom → no RTP) */
  sent.length = 0;
  const urlStart = WT.startFromMedia({
    src: "https://cdn.example/bunny.mp4",
    title: "Bunny",
  });
  assert.ok(urlStart.ok);
  assert.strictEqual(urlStart.delivery, "url");
  assert.ok(
    sent.some((p) => p.op === "start" && p.delivery === "url" && /cdn\.example/.test(p.src)),
    "URL start advertises CDN src"
  );
  WT.stopHost();

  /* SMB → RTP when AndroidRoom.playerStartRtpBroadcast available */
  let rtpCalls = 0;
  let rtpStopCalls = 0;
  sandbox.AndroidRoom = {
    playerStartRtpBroadcast() {
      rtpCalls += 1;
      return JSON.stringify({ ok: true, rtp: WT.RTP_URL });
    },
    playerStopRtpBroadcast() {
      rtpStopCalls += 1;
      return JSON.stringify({ ok: true });
    },
  };
  sent.length = 0;
  const rtpStart = WT.startFromMedia({
    src: "http://127.0.0.1:9/proxy.mkv",
    title: "LAN Film",
    network: { kind: "smb", locator: "smb://nas/Movies/Film.mkv" },
  });
  assert.ok(rtpStart.ok);
  assert.strictEqual(rtpStart.delivery, "rtp");
  assert.strictEqual(rtpCalls, 1);
  assert.ok(
    sent.some(
      (p) =>
        p.op === "start" &&
        p.delivery === "rtp" &&
        p.stream &&
        p.stream.rtp === WT.RTP_URL
    ),
    "RTP start includes stream.rtp"
  );

  /* Peer lists remote RTP session; Sync retunes via mc.play */
  WT.stopHost();
  assert.ok(rtpStopCalls >= 1, "stop tears down RTP");
  const playCalls = [];
  const prevPlay = sandbox.ClevertreeMediaController.play;
  sandbox.ClevertreeMediaController.play = function (url, opts) {
    playCalls.push({ url, opts });
    return Promise.resolve({ ok: true });
  };
  sandbox.ClevertreeMediaController.getState = function () {
    return { playing: true, url: WT.RTP_URL, active: true, backend: "native" };
  };
  WT.onLanMessage(
    JSON.stringify({
      v: 1,
      type: "watch",
      op: "start",
      cast_id: "c-rtp-1",
      device_id: "peer-host",
      nick: "bob",
      title: "LAN Film",
      src: WT.RTP_URL,
      delivery: "rtp",
      stream: { rtp: WT.RTP_URL },
      network: { kind: "smb", locator: "smb://nas/Movies/Film.mkv" },
      position_ms: 0,
      paused: false,
      sent_at_ms: Date.now(),
      rate: 1,
      fullscreen: true,
    })
  );
  const remRtp = WT.listRemotes().find((r) => r.cast_id === "c-rtp-1");
  assert.ok(remRtp);
  assert.strictEqual(remRtp.delivery, "rtp");

  const joined = await WT.join(remRtp);
  assert.ok(joined.ok);
  assert.ok(
    playCalls.some((c) => String(c.url).indexOf("rtp://") === 0),
    "join tunes rtp URL"
  );

  playCalls.length = 0;
  sent.length = 0;
  const syncRtp = WT.requestSync();
  assert.ok(syncRtp.ok);
  /* Receiver Mode + RTP: Sync retunes locally (stream is truth; no sync_req). */
  if (syncRtp.retune) {
    await tick();
    await tick();
  } else {
    const syncReq = sent.filter((p) => p.op === "sync_req").pop();
    assert.ok(syncReq, "legacy sync_req when not on RTP cinema");
    WT.onLanMessage(
      JSON.stringify({
        v: 1,
        type: "watch",
        op: "sync_res",
        cast_id: "c-rtp-1",
        device_id: "peer-host",
        req_id: syncReq.req_id,
        position_ms: 90000,
        paused: false,
        rate: 1,
        sent_at_ms: Date.now(),
        host_ready: true,
        delivery: "rtp",
        stream: { rtp: WT.RTP_URL },
      })
    );
    await tick();
    await tick();
  }
  assert.ok(
    playCalls.some((c) => String(c.url).indexOf("rtp://") === 0),
    "RTP Sync retunes (re-opens rtp URL)"
  );
  sandbox.ClevertreeMediaController.play = prevPlay;
  delete sandbox.AndroidRoom;

  const roomJs = fs.readFileSync(ROOM, "utf8");
  assert.ok(/watch-together\.js/.test(roomJs));
  assert.ok(/watch-fs-cycle/.test(roomJs), "room settings has FS cycle");
  assert.ok(/watch-yt-cycle/.test(roomJs), "room settings has YouTube player cycle");
  assert.ok(/watch-rm-switch/.test(roomJs), "room settings has Receiver mode");
  assert.ok(/watch-rm-boot-switch/.test(roomJs), "room settings has Receiver mode on startup");
  const ctJs = fs.readFileSync(CT, "utf8");
  assert.ok(/ClevertreeWatchTogether/.test(ctJs));

  const docs = fs.readFileSync(
    path.join(__dirname, "../docs/watch-together.md"),
    "utf8"
  );
  assert.ok(/event-only|no heartbeat/i.test(docs));
  assert.ok(/sync_req/.test(docs));
  assert.ok(/remoteFullscreen/.test(docs));
  assert.ok(/fullscreen/.test(docs));
  assert.ok(/youtubePlayer/.test(docs));
  assert.ok(/\brtp\b/i.test(docs));
  assert.ok(/Local play only/i.test(docs));
  assert.ok(!/Every \*\*15s\*\*/.test(docs), "docs drop 15s heartbeat");

  console.log("test_watch_together: ok");
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});

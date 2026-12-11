/**
 * Crossfade: #EXT-CROSSFADE parsing, when ct-music starts the overlap, and the media
 * controller's crossfadeMs path (outgoing track fades on its own, incoming fades in).
 */
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const b = require(path.join(__dirname, "../fronts/room/ct-builtins.js"));
const MC = path.join(__dirname, "../fronts/room/media-controller.js");

/* ---------- #EXT-CROSSFADE ---------- */

const m3u = b.m3u;
assert.ok(m3u && typeof m3u.parse === "function", "ct-builtins exports m3u helpers");
assert.strictEqual(m3u.parse("#EXTM3U\na.mp3").crossfade, null, "absent header = null (inherit)");
assert.strictEqual(m3u.parse("#EXTM3U\n#EXT-CROSSFADE:8\na.mp3").crossfade, 8);
assert.strictEqual(m3u.parse("#ext-crossfade: 3.6s\na.mp3").crossfade, 4, "case-insensitive, rounds, s suffix");
assert.strictEqual(m3u.parse("#EXT-CROSSFADE\na.mp3").crossfade, m3u.DEFAULT_CROSSFADE_S, "bare header = default");
assert.strictEqual(m3u.parse("#EXT-CROSSFADE:off\na.mp3").crossfade, 0);
assert.strictEqual(m3u.parse("#EXT-CROSSFADE:0\na.mp3").crossfade, 0);
assert.strictEqual(m3u.parse("#EXT-CROSSFADE:600\na.mp3").crossfade, m3u.MAX_CROSSFADE_S, "capped");
assert.strictEqual(m3u.parse("#EXT-CROSSFADE:-4\na.mp3").crossfade, 0, "negative = off");
assert.strictEqual(m3u.parse("#EXT-CROSSFADE:soon\na.mp3").crossfade, m3u.DEFAULT_CROSSFADE_S, "junk = default");
const both = m3u.parse("\uFEFF#EXTM3U\n#EXT-CROSSFADE:5\n#EXT-RANDOM\n#EXTINF:20,Tone A\na.mp3\n#EXTINF:-1 type=\"playlist\",Sub\nsub.m3u\n");
assert.strictEqual(both.random, true, "EXT-RANDOM still parsed next to EXT-CROSSFADE");
assert.strictEqual(both.crossfade, 5);
assert.deepStrictEqual(
  both.entries.map((e) => [e.url, e.title, e.kind]),
  [["a.mp3", "Tone A", "track"], ["sub.m3u", "Sub", "playlist"]],
  "entries unaffected by the header"
);

/* ---------- when ct-music starts a crossfade ---------- */

const due = m3u.crossfadeDue;
assert.strictEqual(due(0, 5, 200, 199), 0, "off");
assert.strictEqual(due(6, 1, 200, 199), 0, "one-track queue");
assert.strictEqual(due(6, 5, Infinity, 1000), 0, "stream");
assert.strictEqual(due(6, 5, NaN, 10), 0, "unknown duration");
assert.strictEqual(due(6, 5, 200, 100), 0, "too early");
assert.strictEqual(due(6, 5, 200, 193.9), 0, "just outside the window");
assert.strictEqual(due(6, 5, 200, 194), 6000, "at the window");
assert.strictEqual(Math.round(due(6, 5, 200, 197)), 3000, "late tick fades over what is left");
assert.strictEqual(due(6, 5, 200, 199.95), 250, "never shorter than 250 ms");
assert.strictEqual(due(15, 5, 9, 6), 3000, "a third of a short track");
assert.strictEqual(due(999, 5, 3600, 3600 - 30), 30000, "capped at MAX_CROSSFADE_S");

/* ---------- media controller crossfadeMs ---------- */

function loadMc() {
  const clock = { t: 0, timers: [], seq: 0 };
  const audios = [];
  class FakeAudio {
    constructor() {
      this.volume = 1;
      this.paused = true;
      this._src = "";
      this.srcSets = 0;
      this.readyState = 4;
      this.error = null;
      this.listeners = {};
      this.currentTime = 0;
      this.duration = 20;
      this.style = {};
      this.firstChild = null;
      this.parentNode = null;
      audios.push(this);
    }
    get src() {
      return this._src;
    }
    set src(v) {
      this._src = v;
      if (v) this.srcSets++;
    }
    fire(type) {
      (this.listeners[type] || []).slice().forEach((fn) => fn());
    }
    play() {
      this.paused = false;
      return Promise.resolve();
    }
    pause() {
      this.paused = true;
    }
    load() {}
    removeAttribute(n) {
      if (n === "src") this.src = "";
    }
    setAttribute() {}
    addEventListener(type, fn) {
      (this.listeners[type] = this.listeners[type] || []).push(fn);
    }
    removeEventListener(type, fn) {
      this.listeners[type] = (this.listeners[type] || []).filter((f) => f !== fn);
    }
  }
  const store = {};
  const sandbox = {
    console,
    Audio: FakeAudio,
    performance: { now: () => clock.t },
    localStorage: {
      getItem: (k) => (k in store ? store[k] : null),
      setItem: (k, v) => (store[k] = String(v)),
      removeItem: (k) => delete store[k],
    },
    setTimeout(fn, ms) {
      const id = ++clock.seq;
      clock.timers.push({ id, at: clock.t + (ms || 0), fn });
      return id;
    },
    clearTimeout(id) {
      clock.timers = clock.timers.filter((x) => x.id !== id);
    },
    setInterval: () => 1,
    clearInterval: () => {},
    document: {
      createElement: () => new FakeAudio(),
      body: { appendChild() {}, removeChild() {} },
      addEventListener() {},
      removeEventListener() {},
      getElementById: () => null,
    },
    module: { exports: {} },
  };
  sandbox.globalThis = sandbox;
  sandbox.self = sandbox;
  sandbox.window = sandbox;
  vm.runInNewContext(fs.readFileSync(MC, "utf8"), sandbox);
  return { mc: sandbox.module.exports, clock, audios };
}

const tick = () => new Promise((r) => setImmediate(r));

async function advance(env, ms) {
  const end = env.clock.t + ms;
  for (;;) {
    await tick();
    env.clock.timers.sort((x, y) => x.at - y.at || x.id - y.id);
    const next = env.clock.timers[0];
    if (!next || next.at > end) break;
    env.clock.timers.shift();
    env.clock.t = next.at;
    next.fn();
  }
  env.clock.t = end;
  await tick();
}

const near = (v, want, eps, msg) => assert.ok(Math.abs(v - want) <= eps, `${msg}: ${v} vs ${want}`);

async function crossfadeOverlaps() {
  const env = loadMc();
  const { mc, audios } = env;
  const owner = {};
  const events = [];
  mc.subscribe((ev) => events.push(ev.type));
  let endedA = 0;
  const pa = mc.play("https://cdn/a.mp3", { kind: "audio", role: "lobby", owner, fadeInMs: 0, onended: () => endedA++ });
  await advance(env, 10);
  assert.ok((await pa).ok, "a plays");
  const A = audios[0];
  assert.strictEqual(A.volume, 1);

  events.length = 0;
  const pb = mc.play("https://cdn/b.mp3", { kind: "audio", role: "lobby", owner, crossfadeMs: 1000 });
  await tick();
  const B = audios[1];
  assert.ok(B, "incoming element created immediately (no fade-out wait)");
  assert.strictEqual(A.paused, false, "outgoing keeps playing");
  assert.strictEqual(A.onended, null, "outgoing no longer drives onended");
  assert.strictEqual(A.onpause, null, "outgoing no longer drives state");
  assert.strictEqual(mc.getElement(), B, "incoming is the active element");
  assert.strictEqual(mc.getState().url, "https://cdn/b.mp3");
  assert.ok(!events.includes("stop"), "no stop event for the outgoing track");

  await advance(env, 500);
  near(A.volume, Math.cos(Math.PI / 4), 0.06, "outgoing at half time");
  near(B.volume, Math.sin(Math.PI / 4), 0.06, "incoming at half time");
  near(A.volume * A.volume + B.volume * B.volume, 1, 0.08, "equal power mid-fade");

  await advance(env, 600);
  assert.strictEqual(A.paused, true, "outgoing stopped after the fade");
  assert.strictEqual(A.src, "", "outgoing released");
  assert.strictEqual(B.volume, 1, "incoming at full volume");
  assert.strictEqual(B.paused, false);
  assert.ok((await pb).ok, "b play resolves ok");
  assert.strictEqual(endedA, 0, "a's onended never fired");
  assert.strictEqual(mc.getState().playing, true);
}

async function withoutCrossfadeIsSequential() {
  const env = loadMc();
  const { mc, audios } = env;
  const owner = {};
  mc.play("https://cdn/a.mp3", { kind: "audio", role: "lobby", owner, fadeInMs: 0, fadeOutMs: 400 });
  await advance(env, 10);
  const pb = mc.play("https://cdn/b.mp3", { kind: "audio", role: "lobby", owner, fadeInMs: 0 });
  await advance(env, 100);
  assert.strictEqual(audios.length, 1, "next waits for the fade-out");
  await advance(env, 400);
  assert.strictEqual(audios.length, 2, "next created after the fade-out");
  assert.strictEqual(audios[0].paused, true);
  assert.ok((await pb).ok);
}

async function pausedOutgoingIsNotCrossfaded() {
  const env = loadMc();
  const { mc, audios } = env;
  const owner = {};
  const events = [];
  mc.subscribe((ev) => events.push([ev.type, ev.reason]));
  mc.play("https://cdn/a.mp3", { kind: "audio", role: "lobby", owner, fadeInMs: 0, fadeOutMs: 0 });
  await advance(env, 10);
  mc.pause();
  events.length = 0;
  mc.play("https://cdn/b.mp3", { kind: "audio", role: "lobby", owner, crossfadeMs: 1000 });
  await advance(env, 50);
  assert.ok(events.some(([t, r]) => t === "stop" && r === "replaced"), "paused track goes through teardown");
  assert.strictEqual(audios[0].src, "", "paused track released at once");
}

async function fadesOnDifferentElementsRunTogether() {
  /* The old global fade token cancelled one side of an overlap; both must reach their end. */
  const env = loadMc();
  const { mc, audios } = env;
  const owner = {};
  mc.play("https://cdn/a.mp3", { kind: "audio", role: "lobby", owner, fadeInMs: 0 });
  await advance(env, 10);
  mc.play("https://cdn/b.mp3", { kind: "audio", role: "lobby", owner, crossfadeMs: 600 });
  await advance(env, 200);
  mc.play("https://cdn/c.mp3", { kind: "audio", role: "lobby", owner, crossfadeMs: 600 });
  await advance(env, 1000);
  const [A, B, C] = audios;
  assert.strictEqual(A.paused, true, "first outgoing finished");
  assert.strictEqual(B.paused, true, "interrupted incoming faded out too");
  assert.strictEqual(C.volume, 1, "latest at full volume");
  assert.strictEqual(mc.getElement(), C);
}

/* ---------- preloading the next track ---------- */

const preloadDue = m3u.preloadDue;
assert.strictEqual(preloadDue(0, 200, 100), false, "mid-track: not yet");
assert.strictEqual(preloadDue(0, 200, 180), true, "20 s before the end even without a fade");
assert.strictEqual(preloadDue(6, 200, 173.9), false, "just outside lead + fade");
assert.strictEqual(preloadDue(6, 200, 174), true, "lead + fade before the end");
assert.strictEqual(preloadDue(6, Infinity, 1000), false, "never for streams");
assert.strictEqual(preloadDue(6, NaN, 10), false, "unknown duration");

async function startA(env, opts) {
  const owner = {};
  env.mc.play("https://cdn/a.mp3", Object.assign({ kind: "audio", role: "lobby", owner, fadeInMs: 0 }, opts));
  await advance(env, 10);
  return owner;
}

async function preloadIsAdoptedByCrossfade() {
  const env = loadMc();
  const { mc, audios } = env;
  const owner = await startA(env);
  const A = audios[0];
  assert.strictEqual(mc.preload("https://cdn/b.mp3"), true);
  const B = audios[1];
  assert.strictEqual(B.src, "https://cdn/b.mp3", "preload starts buffering");
  assert.strictEqual(B.preload, "auto");
  assert.strictEqual(B.paused, true, "preload stays silent");
  assert.strictEqual(mc.getElement(), A, "preload is not the active element");
  assert.strictEqual(mc.preload("https://cdn/b.mp3"), true, "same url again is a no-op");
  assert.strictEqual(audios.length, 2);

  const pb = mc.play("https://cdn/b.mp3", { kind: "audio", role: "lobby", owner, crossfadeMs: 1000 });
  await tick();
  assert.strictEqual(audios.length, 2, "no new element: the preload is reused");
  assert.strictEqual(mc.getElement(), B, "preloaded element is now active");
  assert.strictEqual(B.srcSets, 1, "src not re-assigned (would restart buffering)");
  assert.strictEqual(mc.preloadedUrl(), "", "preload slot consumed");
  assert.strictEqual(A.paused, false, "outgoing overlaps");
  await advance(env, 500);
  near(B.volume, Math.sin(Math.PI / 4), 0.06, "incoming at half time");
  await advance(env, 600);
  assert.strictEqual(A.src, "", "outgoing released");
  assert.strictEqual(B.volume, 1);
  assert.ok((await pb).ok);
}

async function preloadIsAdoptedWithoutCrossfade() {
  const env = loadMc();
  const { mc, audios } = env;
  const owner = await startA(env, { fadeOutMs: 0 });
  mc.preload("https://cdn/b.mp3");
  const B = audios[1];
  const pb = mc.play("https://cdn/b.mp3", { kind: "audio", role: "lobby", owner, fadeInMs: 0 });
  await advance(env, 50);
  assert.ok((await pb).ok);
  assert.strictEqual(audios.length, 2, "plain next also reuses the preload");
  assert.strictEqual(mc.getElement(), B);
  assert.strictEqual(B.paused, false);
}

async function stalePreloadsAreReleased() {
  const env = loadMc();
  const { mc, audios } = env;
  const owner = await startA(env);
  mc.preload("https://cdn/b.mp3");
  const B = audios[1];
  mc.preload("https://cdn/c.mp3");
  const C = audios[2];
  assert.strictEqual(B.src, "", "queue/shuffle change: old preload released");
  assert.strictEqual(mc.preloadedUrl(), "https://cdn/c.mp3");

  mc.play("https://cdn/d.mp3", { kind: "audio", role: "lobby", owner, crossfadeMs: 600 });
  await tick();
  assert.strictEqual(C.src, "", "playing another track releases the stale preload");
  assert.strictEqual(audios.length, 4, "fresh element for the unpreloaded track");
  assert.strictEqual(mc.getElement(), audios[3]);
  assert.strictEqual(mc.preloadedUrl(), "");

  mc.preload("https://cdn/e.mp3");
  const E = audios[4];
  mc.stop();
  assert.strictEqual(E.src, "", "stop releases the preload");
  assert.strictEqual(mc.preloadedUrl(), "");
}

async function failedPreloadIsNotReused() {
  const env = loadMc();
  const { mc, audios } = env;
  const owner = await startA(env);
  mc.preload("https://cdn/b.mp3");
  const B = audios[1];
  B.error = { code: 2 };
  mc.play("https://cdn/b.mp3", { kind: "audio", role: "lobby", owner, crossfadeMs: 600 });
  await tick();
  assert.strictEqual(B.src, "", "errored preload released");
  assert.strictEqual(mc.getElement(), audios[2], "fresh element retries the url");
  assert.strictEqual(audios[2].src, "https://cdn/b.mp3");
}

async function unreadyPreloadHoldsTheOutgoingThenStartsAnyway() {
  const env = loadMc();
  const { mc, audios } = env;
  const owner = await startA(env);
  const A = audios[0];
  mc.preload("https://cdn/b.mp3");
  const B = audios[1];
  B.readyState = 1;
  const pb = mc.play("https://cdn/b.mp3", { kind: "audio", role: "lobby", owner, crossfadeMs: 2000 });
  await advance(env, 500);
  assert.strictEqual(mc.getElement(), A, "still buffering: outgoing stays active");
  assert.strictEqual(A.volume, 1, "outgoing not fading yet");
  assert.strictEqual(B.paused, true);
  await advance(env, 510);
  assert.strictEqual(mc.getElement(), B, "gives up waiting at half the fade");
  assert.strictEqual(B.paused, false);
  await advance(env, 200);
  assert.ok(A.volume < 1 && A.paused === false, "fade runs over what is left");
  await advance(env, 900);
  assert.strictEqual(A.src, "", "outgoing released by the end of the track");
  assert.ok((await pb).ok);
  assert.strictEqual(B.listeners.canplay.length, 0, "no listener left behind");
}

async function readyPreloadStartsAsSoonAsItCanPlay() {
  const env = loadMc();
  const { mc, audios } = env;
  const owner = await startA(env);
  const A = audios[0];
  mc.preload("https://cdn/b.mp3");
  const B = audios[1];
  B.readyState = 2;
  mc.play("https://cdn/b.mp3", { kind: "audio", role: "lobby", owner, crossfadeMs: 2000 });
  await advance(env, 300);
  assert.strictEqual(mc.getElement(), A);
  B.readyState = 3;
  B.fire("canplay");
  await tick();
  assert.strictEqual(mc.getElement(), B, "starts on canplay");
  await advance(env, 1750);
  assert.strictEqual(A.src, "", "fade shortened by the wait (2000 - 300 ms)");
  assert.strictEqual(B.volume, 1);
}

async function newerPlayWinsOverAWaitingPreload() {
  const env = loadMc();
  const { mc, audios } = env;
  const owner = await startA(env);
  mc.preload("https://cdn/b.mp3");
  const B = audios[1];
  B.readyState = 0;
  const pb = mc.play("https://cdn/b.mp3", { kind: "audio", role: "lobby", owner, crossfadeMs: 2000 });
  await advance(env, 100);
  mc.play("https://cdn/c.mp3", { kind: "audio", role: "lobby", owner, crossfadeMs: 600 });
  await advance(env, 1500);
  const res = await pb;
  assert.strictEqual(res.superseded, true, "user skipped while it buffered");
  assert.strictEqual(B.src, "", "abandoned preload released");
  assert.strictEqual(B.paused, true);
  assert.strictEqual(mc.getElement(), audios[2]);
  assert.strictEqual(audios[2].src, "https://cdn/c.mp3");
}

(async () => {
  await crossfadeOverlaps();
  await withoutCrossfadeIsSequential();
  await pausedOutgoingIsNotCrossfaded();
  await fadesOnDifferentElementsRunTogether();
  await preloadIsAdoptedByCrossfade();
  await preloadIsAdoptedWithoutCrossfade();
  await stalePreloadsAreReleased();
  await failedPreloadIsNotReused();
  await unreadyPreloadHoldsTheOutgoingThenStartsAnyway();
  await readyPreloadStartsAsSoonAsItCanPlay();
  await newerPlayWinsOverAWaitingPreload();
  console.log("test_music_crossfade: ok");
})().catch((e) => {
  console.error(e);
  process.exit(1);
});

/**
 * Network library prefs + watch-together network resolve / handoff rules.
 */
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const NET = path.join(__dirname, "../fronts/room/network-library.js");
const WT = path.join(__dirname, "../fronts/room/watch-together.js");
const ROOM = path.join(__dirname, "../fronts/room/clevertree-room.js");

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

function load(src, extra) {
  const sandbox = Object.assign(
    {
      console,
      localStorage,
      setInterval: () => 1,
      clearInterval: () => {},
      setTimeout: (fn) => {
        /* Defer so waitForMediaReady polling does not recurse synchronously. */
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
        body: { appendChild() {}, removeChild() {} },
        querySelectorAll() {
          return [];
        },
        addEventListener() {},
      },
      BroadcastChannel: function () {
        this.postMessage = () => {};
      },
      module: { exports: {} },
      globalThis: null,
    },
    extra || {}
  );
  sandbox.globalThis = sandbox;
  sandbox.self = sandbox;
  sandbox.window = sandbox;
  vm.runInNewContext(fs.readFileSync(src, "utf8"), sandbox);
  return sandbox;
}

const netBox = load(NET);
const NL = netBox.ClevertreeNetworkLibrary;
assert.ok(NL);
assert.strictEqual(NL.PREFS_KEY, "clevertree.network.v1");
assert.strictEqual(NL.available(), false, "web has no native bridge");

NL.writeMeta({
  shares: [{ id: "smb-1", label: "NAS", host: "10.0.0.5", share: "Movies", lastPath: "/" }],
});
assert.strictEqual(NL.readMeta().shares.length, 1);
assert.ok(!JSON.stringify(NL.readMeta()).includes("password"));

assert.ok(NL.isLoopbackSrc("http://127.0.0.1:9/n/x/media"));
assert.ok(NL.isLoopbackSrc("http://localhost:9/a"));
assert.ok(!NL.isLoopbackSrc("https://cdn.example/v.mp4"));

/* Shareable paths never advertise loopback when network is present */
assert.strictEqual(
  NL.shareableSrc(
    { kind: "smb", locator: "smb://nas/Movies/Film.mkv" },
    "http://127.0.0.1:9/n/tok/media"
  ),
  "smb://nas/Movies/Film.mkv"
);
assert.strictEqual(
  NL.shareableSrc(
    {
      kind: "dlna",
      locator: "A0$1",
      dlna_http: "http://10.0.0.9:8200/MediaItems/1.mp4",
    },
    "http://127.0.0.1:9/n/tok/media"
  ),
  "http://10.0.0.9:8200/MediaItems/1.mp4"
);
assert.ok(NL.shortPathLabel({ kind: "smb", locator: "smb://nas/Movies/Film.mkv" }).includes("smb://"));

async function main() {
  /* Foreign loopback without network locator is rejected */
  const bad = await NL.resolvePlayUrl({
    src: "http://127.0.0.1:1/x",
    title: "x",
  });
  assert.strictEqual(bad.ok, false);
  assert.strictEqual(bad.error, "foreign_loopback");

  /* Web (no native): DLNA falls back to shareable dlna_http */
  const dlna = await NL.resolvePlayUrl({
    src: "http://127.0.0.1:1/ignored",
    network: {
      kind: "dlna",
      locator: "id-1",
      dlna_http: "http://10.0.0.9:8200/MediaItems/12.mp4",
    },
  });
  assert.strictEqual(dlna.ok, true);
  assert.strictEqual(dlna.src, "http://10.0.0.9:8200/MediaItems/12.mp4");

  /* Web: SMB needs native */
  const smbWeb = await NL.resolvePlayUrl({
    src: "smb://nas/Movies/Film.mkv",
    network: { kind: "smb", locator: "smb://nas/Movies/Film.mkv" },
  });
  assert.strictEqual(smbWeb.ok, false);
  assert.strictEqual(smbWeb.error, "need_native_network");

  /* CDN src still fine */
  const cdn = await NL.resolvePlayUrl({
    src: "https://cdn.example/a.mp4",
  });
  assert.strictEqual(cdn.ok, true);

  /* Native SMB open forwards srt arrays into resolve + playAndMaybeCast */
  const netNative = load(NET, {
    AndroidRoom: {
      networkAvailable() {
        return true;
      },
      networkCall(reqId, method, argsJson) {
        assert.strictEqual(method, "networkOpenLocator");
        const args = JSON.parse(argsJson || "{}");
        assert.strictEqual(args.kind, "smb");
        setImmediate(() => {
          netNative.ClevertreeNetworkLibrary.onNativeResult(
            reqId,
            JSON.stringify({
              ok: true,
              src: "http://127.0.0.1:9/n/tok/media",
              nativeSrc: "smb://nas/Movies/Film.mkv",
              locator: "smb://nas/Movies/Film.mkv",
              srtSrc: "http://127.0.0.1:9/n/srt/media",
              srtNativeSrc: "smb://nas/Movies/Film.srt",
              srtSrcs: ["http://127.0.0.1:9/n/srt/media"],
              srtNativeSrcs: [
                "smb://nas/Movies/Film.srt",
                "smb://nas/Movies/Film.en.srt",
              ],
              title: "Film.mkv",
            })
          );
        });
      },
    },
  });
  const NLNative = netNative.ClevertreeNetworkLibrary;
  const resolvedSmb = await NLNative.resolvePlayUrl({
    src: "smb://nas/Movies/Film.mkv",
    title: "Film",
    network: { kind: "smb", locator: "smb://nas/Movies/Film.mkv" },
  });
  assert.strictEqual(resolvedSmb.ok, true);
  /* JSON round-trip: vm realm arrays are not deepStrictEqual to host arrays. */
  assert.strictEqual(
    JSON.stringify(resolvedSmb.srtNativeSrcs),
    JSON.stringify([
      "smb://nas/Movies/Film.srt",
      "smb://nas/Movies/Film.en.srt",
    ])
  );
  assert.strictEqual(
    JSON.stringify(resolvedSmb.srtSrcs),
    JSON.stringify(["http://127.0.0.1:9/n/srt/media"])
  );

  const castOpts = [];
  netNative.ClevertreeMediaController = {
    play(url, opts) {
      castOpts.push({ url, opts });
      return Promise.resolve({ ok: true });
    },
    enterFullscreen() {},
  };
  netNative.ClevertreeWatchTogether = { startFromMedia() {} };
  await NLNative.playAndMaybeCast({
    src: resolvedSmb.src,
    nativeSrc: resolvedSmb.nativeSrc,
    locator: resolvedSmb.locator,
    srtSrc: resolvedSmb.srtSrc,
    srtNativeSrc: resolvedSmb.srtNativeSrc,
    srtSrcs: resolvedSmb.srtSrcs,
    srtNativeSrcs: resolvedSmb.srtNativeSrcs,
    title: "Film",
    network: { kind: "smb", locator: "smb://nas/Movies/Film.mkv" },
  });
  assert.strictEqual(castOpts.length, 1);
  assert.strictEqual(
    JSON.stringify(castOpts[0].opts.srtNativeSrcs),
    JSON.stringify([
      "smb://nas/Movies/Film.srt",
      "smb://nas/Movies/Film.en.srt",
    ])
  );
  assert.strictEqual(
    JSON.stringify(castOpts[0].opts.srtSrcs),
    JSON.stringify(["http://127.0.0.1:9/n/srt/media"])
  );

  const sent = [];
  const wtBox = load(WT, {
    ClevertreeNetworkLibrary: NL,
    AndroidRoom: {
      lanAvailable() {
        return true;
      },
      lanSend(json) {
        sent.push(JSON.parse(json));
      },
      notifyMessage() {},
    },
  });
  const WTApi = wtBox.ClevertreeWatchTogether;
  const plays = [];
  let playUrl = "";
  wtBox.ClevertreeMediaController = {
    getState() {
      return { playing: false, url: playUrl, active: !!playUrl };
    },
    getElement() {
      return { currentTime: 0, readyState: 3, paused: true, buffered: { length: 0 } };
    },
    play(url, opts) {
      playUrl = url;
      plays.push({ url, opts: opts || {} });
      return Promise.resolve({ ok: true });
    },
    pause() {},
    resume() {
      return Promise.resolve({ ok: true });
    },
    subscribe() {
      return function () {};
    },
  };

  WTApi.writePrefs({ lanBroadcast: true, notify: true, autoConnect: false });
  const started = WTApi.startFromMedia({
    src: "http://127.0.0.1:9/n/tok/media",
    title: "Film",
    network: { kind: "smb", locator: "smb://nas/Movies/Film.mkv", dlna_http: null },
  });
  assert.ok(started.ok);
  assert.strictEqual(started.session.network.kind, "smb");
  /* Wire src must be shareable, not host loopback */
  assert.strictEqual(started.session.src, "smb://nas/Movies/Film.mkv");
  assert.strictEqual(started.session.localSrc, "http://127.0.0.1:9/n/tok/media");
  assert.ok(sent.length >= 1, "start packet sent");
  assert.strictEqual(sent[0].src, "smb://nas/Movies/Film.mkv");
  assert.strictEqual(sent[0].network.locator, "smb://nas/Movies/Film.mkv");
  assert.ok(!String(sent[0].src).includes("127.0.0.1"));

  WTApi.onLanMessage(
    JSON.stringify({
      v: 1,
      type: "watch",
      op: "start",
      cast_id: "c-net-1",
      device_id: "other",
      nick: "bob",
      title: "Film",
      src: "http://10.0.0.9:8200/v.mp4",
      position_ms: 0,
      paused: false,
      network: {
        kind: "dlna",
        locator: "x",
        dlna_http: "http://10.0.0.9:8200/v.mp4",
      },
    })
  );
  assert.strictEqual(WTApi.listRemotes()[0].network.kind, "dlna");
  assert.ok(!WTApi.listRemotes()[0].src.includes("127.0.0.1"));

  const joinRes = await WTApi.join(WTApi.listRemotes()[0]);
  assert.ok(joinRes.ok !== false);
  /* LAN sources (smb/dlna) join the RTP multicast channel, not the origin URL. */
  assert.deepStrictEqual(
    plays.map((p) => p.url),
    ["rtp://239.255.77.89:5010"]
  );

  const roomJs = fs.readFileSync(ROOM, "utf8");
  assert.ok(/network-library\.js/.test(roomJs));
  assert.ok(/data-role="network-library-section"/.test(roomJs));
  assert.ok(/netlib-browse-smb/.test(roomJs));

  const docs = fs.readFileSync(
    path.join(__dirname, "../docs/network-library.md"),
    "utf8"
  );
  assert.ok(/smb:\/\//.test(docs));
  assert.ok(/shareable/i.test(docs) || /peer-safe|handoff/i.test(docs));

  console.log("test_network_library: ok");
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});

/**
 * Native playNative payload forwards sidecar srt arrays + opts.tracks.
 */
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const MC = path.join(__dirname, "../fronts/room/media-controller.js");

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

function loadMc(androidRoom) {
  const sandbox = {
    console,
    localStorage,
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
          removeChild() {},
          addEventListener() {},
          removeEventListener() {},
          classList: { toggle() {}, add() {}, remove() {} },
          play() {
            return Promise.resolve();
          },
          pause() {},
        };
      },
      body: {
        appendChild() {},
        removeChild() {},
      },
      addEventListener() {},
    },
    AndroidRoom: androidRoom,
    module: { exports: {} },
    globalThis: null,
  };
  sandbox.globalThis = sandbox;
  sandbox.self = sandbox;
  sandbox.window = sandbox;
  vm.runInNewContext(fs.readFileSync(MC, "utf8"), sandbox);
  sandbox.ClevertreeMediaController =
    sandbox.module.exports || sandbox.ClevertreeMediaController;
  return sandbox;
}

async function main() {
  const plays = [];
  const box = loadMc({
    playerAvailable() {
      return true;
    },
    playerActive() {
      return true;
    },
    playerPlay(json) {
      plays.push(JSON.parse(json));
      return JSON.stringify({ ok: true, pending: true });
    },
    playerGetState() {
      return JSON.stringify({ ok: true, active: true, playing: true, scale: "fit" });
    },
    playerCycleSpu() {
      return JSON.stringify({ ok: true, spuTrack: 0, name: "Track 0", spuCount: 1 });
    },
    playerGetSpuTracks() {
      return JSON.stringify({
        ok: true,
        tracks: [{ id: 0, name: "English", selected: true }],
        spuTrack: 0,
        spuCount: 1,
      });
    },
  });
  const mc = box.ClevertreeMediaController;
  assert.ok(mc);
  mc.writePlayerBackend("native");

  const tracks = [{ src: "https://cdn.example/si.vtt", label: "SI", kind: "subtitles" }];
  await mc.play("http://127.0.0.1:9/n/tok/media", {
    kind: "video",
    nativeSrc: "smb://nas/Movies/Film.mkv",
    locator: "smb://nas/Movies/Film.mkv",
    httpUrl: "http://127.0.0.1:9/n/tok/media",
    srtSrc: "http://127.0.0.1:9/n/srt/media",
    srtNativeSrc: "smb://nas/Movies/Film.srt",
    srtSrcs: ["http://127.0.0.1:9/n/srt/media", "http://127.0.0.1:9/n/srt2/media"],
    srtNativeSrcs: ["smb://nas/Movies/Film.srt", "smb://nas/Movies/Film.en.srt"],
    tracks: tracks,
  });

  assert.strictEqual(plays.length, 1, "playerPlay called once");
  const p = plays[0];
  assert.strictEqual(p.nativeUrl, "smb://nas/Movies/Film.mkv");
  assert.strictEqual(p.srtUrl, "smb://nas/Movies/Film.srt");
  assert.deepStrictEqual(p.srtNativeSrcs, [
    "smb://nas/Movies/Film.srt",
    "smb://nas/Movies/Film.en.srt",
  ]);
  assert.deepStrictEqual(p.srtSrcs, [
    "http://127.0.0.1:9/n/srt/media",
    "http://127.0.0.1:9/n/srt2/media",
  ]);
  assert.ok(Array.isArray(p.srtUrls) && p.srtUrls.length >= 2);
  assert.strictEqual(p.tracks.length, 1);
  assert.strictEqual(p.tracks[0].src, "https://cdn.example/si.vtt");

  assert.strictEqual(typeof mc.cycleSpu, "function");
  assert.strictEqual(mc.cycleSpu(), "Track 0");
  assert.ok(/English|On/.test(mc.getSpuLabel()));

  /* Room advanced menu wires Spu cycle + i18n. */
  const roomJs = fs.readFileSync(
    path.join(__dirname, "../fronts/room/clevertree-room.js"),
    "utf8"
  );
  assert.ok(/data-role="spu-cycle"/.test(roomJs));
  assert.ok(/menu\.spu/.test(roomJs) || /Subtitles/.test(roomJs));
  const i18n = fs.readFileSync(path.join(__dirname, "../fronts/room/i18n.js"), "utf8");
  assert.ok(/"menu\.spu"/.test(i18n));
  assert.ok(/"menu\.spuOff"/.test(i18n));

  console.log("test_media_controller_native: ok");
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});

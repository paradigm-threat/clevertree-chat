/**
 * ct-video / ct-playlist external player: heuristics, URL builders, shared pref.
 */
const assert = require("assert");
const fs = require("fs");
const path = require("path");

const src = fs.readFileSync(
  path.join(__dirname, "../fronts/room/ct-builtins.js"),
  "utf8"
);
global.window = global;
global.self = global;
const store = {};
global.localStorage = {
  getItem: (k) => (k in store ? store[k] : null),
  setItem: (k, v) => {
    store[k] = String(v);
  },
  removeItem: (k) => {
    delete store[k];
  },
};
global.document = {
  createElement: () => ({ canPlayType: () => "" }),
  dispatchEvent: () => true,
};
global.CustomEvent = function (type, init) {
  this.type = type;
  this.detail = init && init.detail;
};
const b = require("../fronts/room/ct-builtins.js");
const ext = b.ext;
assert.ok(ext, "ext helpers exported");

// canPlayType stub returns "" → hard containers are unplayable; mkv is risky; mp4 ok.
assert.strictEqual(ext.assess("https://x/y/movie.avi", "video").level, "unplayable");
assert.strictEqual(ext.assess("https://x/y/movie.wmv?x=1", "video").level, "unplayable");
assert.strictEqual(ext.assess("https://x/y/track.ac3", "audio").level, "unplayable");
assert.strictEqual(ext.assess("https://x/y/movie.mkv", "video").level, "risky");
assert.strictEqual(ext.assess("https://x/y/movie.mp4", "video").level, "ok");
assert.strictEqual(ext.assess("https://x/stream", "video").level, "ok");

assert.strictEqual(
  ext.vlcUrl("https://a.b/c d.mkv"),
  "vlc://weblink?url=" + encodeURIComponent("https://a.b/c%20d.mkv")
);
assert.ok(
  /^intent:https:\/\/a\.b\/c\.mkv#Intent;action=android\.intent\.action\.VIEW;type=video\/\*;scheme=https;end$/.test(
    ext.intentUrl("https://a.b/c.mkv")
  )
);

assert.strictEqual(ext.readPref(), null);
ext.writePref("vlc");
assert.deepStrictEqual(ext.readPref(), { mode: "vlc" });
assert.strictEqual(JSON.parse(store[ext.PREF_KEY]).mode, "vlc");
ext.writePref("");
assert.strictEqual(ext.readPref(), null);
store[ext.PREF_KEY] = JSON.stringify({ mode: "bogus" });
assert.strictEqual(ext.readPref(), null);

// Wiring present in both elements.
assert.ok((src.match(/mountExtMenu\(/g) || []).length >= 3, "ct-video + ct-playlist mount menu");
assert.ok(/clevertree\.media\.externalPref/.test(src), "shared localStorage key");

console.log("test_ct_external_player OK");

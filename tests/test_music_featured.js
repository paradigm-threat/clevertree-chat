/**
 * Library Featured section: repo featured.json + this device's pins
 * (localStorage clevertree.music.pins.v1). Same rules as clevertree-components
 * music-core Featured.kt.
 *
 * Run: node tests/test_music_featured.js
 */
const assert = require("assert");
const fs = require("fs");
const path = require("path");

const root = path.join(__dirname, "..");
const lib = require(path.join(root, "fronts/room/music-library.js"));
const f = lib.featured;

assert.ok(f, "featured namespace exported");
assert.strictEqual(f.PINS_KEY, "clevertree.music.pins.v1");

assert.strictEqual(
  f.featuredUrlFor("https://clevos-music.b-cdn.net/catalog/browse.jsonl"),
  "https://clevos-music.b-cdn.net/catalog/featured.json"
);
assert.strictEqual(f.featuredUrlFor("browse.jsonl"), "featured.json");

const published = {
  v: 1,
  featured: [
    { id: "casual", title: "Casual", kind: "facet", facet: "Casual", m3u: "https://x/playlists/casual.m3u", count: 1642 },
    { id: "ambient", title: "Ambient", kind: "facet", facet: "Ambient", count: 445 },
    { id: "casual", title: "Dup", facet: "Other" },
    { id: "empty", title: "Nothing" },
    { id: "somafm", title: "SomaFM", kind: "m3u", m3u: "https://x/playlists/somafm.m3u", count: 51, crossfade: 4 },
    null,
  ],
};
const featured = f.parseFeatured(published);
assert.deepStrictEqual(
  featured.map((e) => [e.id, e.kind, e.facet, e.count]),
  [
    ["casual", "facet", "Casual", 1642],
    ["ambient", "facet", "Ambient", 445],
    ["somafm", "m3u", "", 51],
  ],
  "keeps repo order, drops duplicate ids and entries with no facet or m3u"
);
assert.strictEqual(featured[2].crossfade, 4);
assert.deepStrictEqual(f.parseFeatured(null), []);
assert.deepStrictEqual(f.parseFeatured({ featured: "nope" }), []);

assert.deepStrictEqual(f.cleanPins([" VGM ", "VGM", "", 3, null, "Calm"]), ["VGM", "3", "Calm"]);
assert.deepStrictEqual(f.cleanPins("x"), []);

const merged = f.mergeFeatured(featured, ["VGM", "Casual", "Calm", "VGM"]);
assert.deepStrictEqual(
  merged.map((e) => [e.title, e.featured, e.pinned]),
  [
    ["Casual", true, false],
    ["Ambient", true, false],
    ["SomaFM", true, false],
    ["VGM", false, true],
    ["Calm", false, true],
  ],
  "featured first in repo order, then pins; a pin of a featured facet is not repeated"
);
assert.strictEqual(merged[3].id, "pin:VGM");
assert.strictEqual(merged[3].kind, "facet");
assert.deepStrictEqual(f.mergeFeatured([], []), []);

let pins = [];
pins = f.togglePin(pins, "VGM", featured);
pins = f.togglePin(pins, "Calm", featured);
assert.deepStrictEqual(pins, ["VGM", "Calm"], "pins append");
pins = f.togglePin(pins, "VGM", featured);
assert.deepStrictEqual(pins, ["Calm"], "toggling again unpins");
assert.deepStrictEqual(f.togglePin(pins, "Casual", featured), ["Calm"], "featured facets can't be pinned locally");
assert.deepStrictEqual(f.togglePin(pins, "  ", featured), ["Calm"]);

const src = fs.readFileSync(path.join(root, "fronts/room/music-library.js"), "utf8");
assert.ok(/renderSection\("Featured"\)/.test(src), "library renders a Featured section");
assert.ok(/data-pin/.test(src), "playlist rows offer a pin toggle");
const builtins = fs.readFileSync(path.join(root, "fronts/room/ct-builtins.js"), "utf8");
assert.ok(/clevertree\.music\.pins\.v1/.test(builtins), "ct-music persists pins in localStorage");
assert.ok(/pins:\s*musicReadJson\(MUSIC_PINS_KEY/.test(builtins), "ct-music hands saved pins to the library");
assert.ok(/onPinsChange/.test(builtins), "ct-music saves pin changes");

console.log("test_music_featured: ok");

/**
 * Room language packs: English fallback, Hebrew RTL, unknown-lang safety.
 * Run: node tests/test_room_i18n.js
 */
const assert = require("assert");
const path = require("path");
const fs = require("fs");

const root = path.join(__dirname, "..");
const I18n = require(path.join(root, "fronts/room/i18n.js"));
const roomJs = fs.readFileSync(
  path.join(root, "fronts/room/clevertree-room.js"),
  "utf8"
);
const liveHtml = fs.readFileSync(
  path.join(root, "fronts/room/live.html"),
  "utf8"
);
const indexHtml = fs.readFileSync(path.join(root, "index.html"), "utf8");
const en = require(path.join(root, "fronts/room/i18n/en.json"));
const he = require(path.join(root, "fronts/room/i18n/he.json"));
const registry = require(path.join(root, "fronts/room/i18n/index.json"));

assert.ok(I18n && typeof I18n.t === "function", "i18n exports t()");
assert.ok(Array.isArray(registry) && registry.some((r) => r.code === "he"));
assert.strictEqual(en.meta.dir, "ltr");
assert.strictEqual(he.meta.dir, "rtl");

I18n.activate("en");
assert.strictEqual(I18n.lang, "en");
assert.strictEqual(I18n.dir, "ltr");
assert.strictEqual(I18n.t("rail.hideChat"), "Hide chat");
assert.strictEqual(
  I18n.t("composer.placeholder.generic"),
  "What do you need help with?"
);

I18n.activate("he");
assert.strictEqual(I18n.lang, "he");
assert.strictEqual(I18n.dir, "rtl");
assert.strictEqual(I18n.t("rail.hideChat"), "הסתר צ׳אט");
assert.strictEqual(I18n.t("menu.advanced"), "מתקדם");
assert.ok(I18n.t("composer.placeholder.generic").indexOf("עזור") >= 0);

/* Missing key falls back to English. */
assert.strictEqual(I18n.t("rail.hideChat"), he["rail.hideChat"]);
const missing = I18n.t("__no_such_key__");
assert.strictEqual(missing, "__no_such_key__");

/* Unknown language → English. */
I18n.activate("zz");
assert.strictEqual(I18n.lang, "en");
assert.strictEqual(I18n.t("rail.hideChat"), "Hide chat");

/* Aliases + resolve helpers. */
assert.strictEqual(I18n.normalizeCode("he-IL"), "he");
assert.strictEqual(I18n.normalizeCode("iw"), "he");
assert.strictEqual(I18n.resolveLang("he-IL"), "he");

/* Browser locale auto-detect (vm with navigator.languages). */
const vm = require("vm");
const i18nSrc = fs.readFileSync(path.join(root, "fronts/room/i18n.js"), "utf8");
const store = {};
const sandbox = {
  self: {
    navigator: { languages: ["he-IL", "en-US"], language: "he-IL" },
    localStorage: {
      getItem: (k) => (k in store ? store[k] : null),
      setItem: (k, v) => {
        store[k] = String(v);
      },
      removeItem: (k) => {
        delete store[k];
      },
    },
  },
  console,
};
vm.createContext(sandbox);
vm.runInContext(i18nSrc, sandbox);
const auto = sandbox.self.ClevertreeI18n;
assert.ok(auto, "vm boots ClevertreeI18n");
auto.activate("");
assert.strictEqual(auto.lang, "he", "auto-detects Hebrew from navigator.languages");
assert.strictEqual(auto.dir, "rtl");
assert.strictEqual(auto.t("rail.hideChat"), "הסתר צ׳אט");
store["clevertree.room.lang"] = "en";
auto.activate("");
assert.strictEqual(auto.lang, "en", "stored preference wins over navigator");

/* Room uses tr() helper and loads i18n.js from shells. */
assert.ok(/function tr\(/.test(roomJs), "room defines tr()");
assert.ok(/i18nApi\(\)/.test(roomJs), "room reads ClevertreeI18n");
assert.ok(/opts\.lang/.test(roomJs), "mount accepts lang");
assert.ok(/nickInitials/.test(roomJs) && /\\p\{L\}/.test(roomJs), "Hebrew-safe initials");
/* Source contains the regex literal /[^\p{L}\p{N}]+/gu */
assert.ok(liveHtml.includes("i18n.js"), "live.html loads i18n.js");
assert.ok(liveHtml.includes("ClevertreeI18n.ensure"), "live awaits packs");
assert.ok(indexHtml.includes("i18n.js"), "home loads i18n.js");
assert.ok(/lang:\s*lang/.test(indexHtml) || indexHtml.includes("lang: lang"), "home passes lang");

/* Pack key parity: he covers every en string key. */
const enKeys = Object.keys(en).filter((k) => k !== "meta");
const heKeys = new Set(Object.keys(he).filter((k) => k !== "meta"));
const missingInHe = enKeys.filter((k) => !heKeys.has(k));
assert.deepStrictEqual(missingInHe, [], "he pack missing keys: " + missingInHe.join(", "));

console.log("test_room_i18n.js: ok");

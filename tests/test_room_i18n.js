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
assert.strictEqual(I18n.t("rail.hideChat"), "Chat");
assert.strictEqual(
  I18n.t("composer.placeholder.generic"),
  "What do you need help with?"
);

I18n.activate("he");
assert.strictEqual(I18n.lang, "he");
assert.strictEqual(I18n.dir, "rtl");
assert.strictEqual(I18n.t("rail.hideChat"), "צ׳אט");
assert.strictEqual(I18n.t("menu.advanced"), "מתקדם");
assert.ok(I18n.t("composer.placeholder.generic").indexOf("עזור") >= 0);

/* Missing key falls back to English. */
assert.strictEqual(I18n.t("rail.hideChat"), he["rail.hideChat"]);
const missing = I18n.t("__no_such_key__");
assert.strictEqual(missing, "__no_such_key__");

/* Unknown language → English. */
I18n.activate("zz");
assert.strictEqual(I18n.lang, "en");
assert.strictEqual(I18n.t("rail.hideChat"), "Chat");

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
assert.strictEqual(auto.t("rail.hideChat"), "צ׳אט");
store["clevertree.room.lang"] = "en";
auto.activate("");
assert.strictEqual(auto.lang, "en", "stored preference wins over navigator");
assert.strictEqual(auto.readStoredLangPref(), "en");
auto.writeStoredLang("");
assert.strictEqual(auto.readStoredLangPref(), "default");
auto.activate("default", "", "");
assert.strictEqual(auto.lang, "he", "Default follows navigator after clear");

/* Page default (Hebrew landing page): beats navigator, loses to stored pref. */
const store2 = {};
let metaContent = "he";
const sandbox2 = {
  self: {
    navigator: { languages: ["en-US"], language: "en-US" },
    localStorage: {
      getItem: (k) => (k in store2 ? store2[k] : null),
      setItem: (k, v) => {
        store2[k] = String(v);
      },
    },
    document: {
      querySelector: (sel) =>
        sel === 'meta[name="clevertree:default-lang"]' && metaContent
          ? { getAttribute: () => metaContent }
          : null,
    },
  },
  console,
};
vm.createContext(sandbox2);
vm.runInContext(i18nSrc, sandbox2);
const page = sandbox2.self.ClevertreeI18n;
page.activate("");
assert.strictEqual(page.lang, "he", "meta clevertree:default-lang beats navigator");
assert.strictEqual(page.dir, "rtl");
metaContent = "";
page.activate("", "", "he");
assert.strictEqual(page.lang, "he", "mount defaultLang beats navigator");
page.activate("");
assert.strictEqual(page.lang, "en", "no page default → navigator");
store2["clevertree.room.lang"] = "en";
metaContent = "he";
page.activate("", "", "he");
assert.strictEqual(page.lang, "en", "stored preference beats page default");
page.activate("he", "", "");
assert.strictEqual(page.lang, "he", "explicit lang still wins");
assert.ok(liveHtml.includes("defaultLang"), "live.html accepts ?defaultLang=");
assert.ok(/opts\.defaultLang/.test(roomJs), "mount accepts defaultLang");

/* Room uses tr() helper and loads i18n.js from shells. */
assert.ok(/function tr\(/.test(roomJs), "room defines tr()");
assert.ok(/i18nApi\(\)/.test(roomJs), "room reads ClevertreeI18n");
assert.ok(/opts\.lang/.test(roomJs), "mount accepts lang");
assert.ok(/nickInitials/.test(roomJs) && /\\p\{L\}/.test(roomJs), "Hebrew-safe initials");
/* Source contains the regex literal /[^\p{L}\p{N}]+/gu */
assert.ok(liveHtml.includes("i18n.js"), "live.html loads i18n.js");
assert.ok(liveHtml.includes("ClevertreeI18n.ensure"), "live awaits packs");
assert.ok(indexHtml.includes("i18n.js"), "home loads i18n.js");
const roomMountJs = fs.readFileSync(path.join(__dirname, "..", "assets", "room-mount.js"), "utf8");
assert.ok(indexHtml.includes("/assets/room-mount.js"), "home loads room-mount.js");
assert.ok(/lang:\s*lang/.test(roomMountJs), "home passes lang");

/* Pack key parity: he covers every en string key. */
const enKeys = Object.keys(en).filter((k) => k !== "meta");
const heKeys = new Set(Object.keys(he).filter((k) => k !== "meta"));
const missingInHe = enKeys.filter((k) => !heKeys.has(k));
assert.deepStrictEqual(missingInHe, [], "he pack missing keys: " + missingInHe.join(", "));

console.log("test_room_i18n.js: ok");

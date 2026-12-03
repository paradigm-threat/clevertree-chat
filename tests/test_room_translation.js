/**
 * Room translation UI: on-demand button, auto-visible pref, toggle original.
 * Run: node tests/test_room_translation.js
 */
"use strict";

const assert = require("assert");
const fs = require("fs");
const os = require("os");
const path = require("path");

const root = path.join(__dirname, "..");
const roomDir = path.join(root, "fronts/room");
const roomJs = fs.readFileSync(path.join(roomDir, "clevertree-room.js"), "utf8");
const roomCss = fs.readFileSync(path.join(roomDir, "clevertree-room.css"), "utf8");
const en = JSON.parse(fs.readFileSync(path.join(roomDir, "i18n/en.json"), "utf8"));
const he = JSON.parse(fs.readFileSync(path.join(roomDir, "i18n/he.json"), "utf8"));

assert.ok(en["lang.label"], "en pack has lang.label");
assert.ok(he["lang.label"], "he pack has lang.label");
assert.ok(en["trans.translate"], "en pack has Translate");
assert.ok(en["trans.showOriginal"], "en pack has show original");
assert.ok(en["menu.autoTranslate"], "en pack has auto-translate");
assert.ok(he["trans.translate"], "he pack has Translate");
assert.ok(en["lang.default"], "en pack has Default language option");
assert.ok(he["lang.default"], "he pack has Default language option");
assert.ok(/data-role="lang-select"/.test(roomJs), "settings language select present");
assert.ok(/data-role="lang-section"/.test(roomJs), "settings language section present");
assert.ok(/value="default"/.test(roomJs), "Default language option present");
assert.ok(!/data-role="lang-pill"/.test(roomJs), "header language pill removed");
assert.ok(/retranslateStaticUi/.test(roomJs), "full UI retranslate on lang change");
assert.ok(/data-role="trans-request"/.test(roomJs), "per-line Translate button");
assert.ok(/data-role="trans-toggle"/.test(roomJs), "show original toggle");
assert.ok(/data-role="auto-translate-switch"/.test(roomJs), "auto-translate setting");
assert.ok(/readAutoTranslatePref/.test(roomJs), "auto-translate pref helpers");
assert.ok(/TRANSLATE_SLOT_MAX/.test(roomJs), "concurrency cap present");
assert.ok(/scheduleVisibleTranslations/.test(roomJs), "viewport scheduler present");
assert.ok(/readAutoTranslatePref\(\)/.test(roomJs), "auto gate on scheduler");
assert.ok(/action:\s*"translate_lines"/.test(roomJs), "translate_lines request present");
assert.ok(/action:\s*"translate_status"/.test(roomJs), "translate_status backup present");
assert.ok(
  /action:\s*"translation_feedback"/.test(roomJs),
  "translation_feedback request present"
);
assert.ok(/tryBrowserTranslate/.test(roomJs), "browser Translator path");
assert.ok(/lineNeedsTranslation/.test(roomJs), "exports lineNeedsTranslation");
assert.ok(/\.msg-trans-request/.test(roomCss), "translate button CSS");
assert.ok(/\.msg-trans-toggle/.test(roomCss), "toggle CSS");
assert.ok(/\.msg-line\.is-translated/.test(roomCss), "translated line CSS present");

function hostPage() {
  const msgs = [
    {
      id: "msg-he-1",
      nick: "dana",
      text: "איך מארגנים חיפוש שכונתי אחרי חתול שנעלם?",
      time: "12:00",
    },
    {
      id: "msg-en-1",
      nick: "alex",
      text: "I can help print flyers tonight.",
      time: "12:01",
    },
  ];
  const translatedMsgs = [
    {
      id: "msg-he-1",
      nick: "dana",
      text: "איך מארגנים חיפוש שכונתי אחרי חתול שנעלם?",
      time: "12:00",
      translations: {
        en: {
          text: "How do you organize a neighborhood search for a missing cat?",
          thumbs_up: 0,
          thumbs_down: 0,
        },
        fr: {
          text: "Comment organiser une recherche de quartier pour un chat disparu?",
          thumbs_up: 0,
          thumbs_down: 0,
        },
      },
    },
  ];
  const otherLangOnlyMsgs = [
    {
      id: "msg-he-2",
      nick: "dana",
      text: "איך מארגנים חיפוש שכונתי אחרי חתול שנעלם?",
      time: "12:00",
      translations: {
        fr: {
          text: "Comment organiser une recherche de quartier pour un chat disparu?",
          thumbs_up: 0,
          thumbs_down: 0,
        },
      },
    },
  ];
  const html =
    "<!doctype html><html><head><meta charset=\"utf-8\">" +
    '<link rel="stylesheet" href="file://' +
    roomDir +
    '/tokens.css">' +
    '<link rel="stylesheet" href="file://' +
    roomDir +
    '/clevertree-room.css">' +
    "</head><body>" +
    '<div id="root" style="height:640px"></div>' +
    '<script src="file://' +
    roomDir +
    '/i18n.js"></script>' +
    '<script src="file://' +
    roomDir +
    '/clevertree-room.js"></script>' +
    "<script>window.__seed=" +
    JSON.stringify(msgs) +
    ";window.__seedTranslated=" +
    JSON.stringify(translatedMsgs) +
    ";window.__seedOtherLangOnly=" +
    JSON.stringify(otherLangOnlyMsgs) +
    ";</script></body></html>";
  const f = path.join(os.tmpdir(), "ct-room-trans-" + process.pid + ".html");
  fs.writeFileSync(f, html);
  return f;
}

(async function () {
  let chromium;
  try {
    chromium = require("@playwright/test").chromium;
  } catch (e) {
    try {
      chromium = require("playwright").chromium;
    } catch (e2) {
      console.log("test_room_translation.js: SKIP browser (playwright missing)");
      return;
    }
  }
  let browser;
  try {
    browser = await chromium.launch({ headless: true });
  } catch (e) {
    if (process.env.CI) throw e;
    console.log("test_room_translation.js: SKIP browser (chromium unavailable)");
    return;
  }

  const hostFile = hostPage();
  const ctx = await browser.newContext();
  await ctx.route(/^https?:/, (route) => route.abort());
  await ctx.addInitScript(() => {
    localStorage.removeItem("clevertree.room.lang");
    localStorage.removeItem("clevertree.room.autoTranslate.v1");
  });
  const page = await ctx.newPage();
  await page.goto("file://" + hostFile);

  const result = await page.evaluate(async () => {
    const root = document.getElementById("root");
    const api = window.CleverTreeRoom.mount(root, {
      mode: "embed",
      channel: "#il-general",
      lang: "en",
      defaultLang: "he",
      apiBase: "http://127.0.0.1:1",
      mirrors: [],
      seedMessages: window.__seed,
    });
    await new Promise((r) => setTimeout(r, 80));
    const host = api.el || root;
    const translateBtn = !!host.querySelector('[data-role="trans-request"]');
    const autoSwitch = !!host.querySelector('[data-role="auto-translate-switch"]');
    api.destroy && api.destroy();

    const api2 = window.CleverTreeRoom.mount(root, {
      mode: "embed",
      channel: "#il-general",
      lang: "en",
      defaultLang: "he",
      apiBase: "http://127.0.0.1:1",
      mirrors: [],
      seedMessages: window.__seedTranslated,
    });
    await new Promise((r) => setTimeout(r, 80));
    const host2 = api2.el || root;
    const translated = !!host2.querySelector(".msg-line.is-translated");
    const primary = (host2.querySelector(".msg-line-primary") || {}).textContent || "";
    const toggle = !!host2.querySelector('[data-role="trans-toggle"]');
    const langSelect = host2.querySelector('[data-role="lang-select"]');
    const hasDefaultOpt = !!(
      langSelect && langSelect.querySelector('option[value="default"]')
    );
    const advancedLbl =
      (host2.querySelector('[data-role="advanced-toggle"] [data-i18n="menu.advanced"]') ||
        {})
        .textContent || "";
    if (api2.setLang) api2.setLang("he");
    await new Promise((r) => setTimeout(r, 40));
    const advancedHe =
      (host2.querySelector('[data-role="advanced-toggle"] [data-i18n="menu.advanced"]') ||
        {})
        .textContent || "";
    const dirHe = host2.getAttribute("dir") || "";
    api2.destroy && api2.destroy();

    const api3 = window.CleverTreeRoom.mount(root, {
      mode: "embed",
      channel: "#il-general",
      lang: "en",
      defaultLang: "he",
      apiBase: "http://127.0.0.1:1",
      mirrors: [],
      seedMessages: window.__seedOtherLangOnly,
    });
    await new Promise((r) => setTimeout(r, 80));
    const host3 = api3.el || root;
    const ignoresOtherLang = !!host3.querySelector('[data-role="trans-request"]');
    const noFrPaint = !/Comment organiser/i.test(host3.textContent || "");
    api3.destroy && api3.destroy();

    return {
      translateBtn,
      autoSwitch,
      translated,
      primary,
      toggle,
      hasDefaultOpt,
      advancedLbl,
      advancedHe,
      dirHe,
      ignoresOtherLang,
      noFrPaint,
    };
  });

  assert.equal(result.translateBtn, true, "untranslated foreign line shows Translate");
  assert.equal(result.autoSwitch, true, "auto-translate setting in menu");
  assert.equal(result.translated, true, "ready translation paints translated UI");
  assert.ok(/neighborhood search/i.test(result.primary), "primary shows translation");
  assert.equal(result.toggle, true, "show original toggle present");
  assert.equal(result.hasDefaultOpt, true, "Default option in language select");
  assert.ok(/Advanced/i.test(result.advancedLbl), "menu starts in English");
  assert.ok(/מתקדם/.test(result.advancedHe), "setLang retranslates Advanced label");
  assert.equal(result.dirHe, "rtl", "Hebrew UI sets rtl");
  assert.equal(result.ignoresOtherLang, true, "other-lang cache still shows Translate");
  assert.equal(result.noFrPaint, true, "does not paint non-UI-lang translation");

  await browser.close();
  console.log("test_room_translation: ok");
})().catch((err) => {
  console.error(err);
  process.exit(1);
});

/**
 * Room translation UI: language switcher, needs-translation heuristics,
 * stacked bilingual markers. Run: node tests/test_room_translation.js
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
assert.ok(en["trans.good"], "en pack has thumbs-up label");
assert.ok(he["trans.improve"], "he pack has thumbs-down label");
assert.ok(/data-role="lang-select"/.test(roomJs), "menu language select present");
assert.ok(/data-role="lang-pill"/.test(roomJs), "header language pill present");
assert.ok(/scheduleVisibleTranslations/.test(roomJs), "viewport scheduler present");
assert.ok(/msg-line-orig-row/.test(roomJs), "stacked original row present");
assert.ok(/msg-line-primary/.test(roomJs), "primary translated line present");
assert.ok(/action:\s*"translate_lines"/.test(roomJs), "translate_lines request present");
assert.ok(
  /action:\s*"translation_feedback"/.test(roomJs),
  "translation_feedback request present"
);
assert.ok(/lineNeedsTranslation/.test(roomJs), "exports lineNeedsTranslation");
assert.ok(/lang=/.test(roomJs), "WS URL carries lang");
assert.ok(/\.msg-line\.is-translated/.test(roomCss), "translated line CSS present");
assert.ok(/\.msg-line-orig-row/.test(roomCss), "original row CSS present");
assert.ok(/\.lang-pill/.test(roomCss), "language pill CSS present");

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
    window.WebSocket = class FakeWS {
      constructor(url) {
        this.url = url;
        this.readyState = 0;
        setTimeout(() => {
          this.readyState = 1;
          if (this.onopen) this.onopen({});
        }, 5);
      }
      send() {}
      close() {
        this.readyState = 3;
        if (this.onclose) this.onclose({});
      }
    };
  });
  const page = await ctx.newPage();
  await page.goto("file://" + hostFile);
  await page.waitForFunction(() => !!(window.ClevertreeI18n && window.CleverTreeRoom));

  const result = await page.evaluate(async () => {
    localStorage.removeItem("clevertree.room.lang");
    await window.ClevertreeI18n.ensure({ lang: "en", applyDocument: false });
    const host = document.getElementById("root");
    const api = window.CleverTreeRoom.mount(host, {
      mode: "embed",
      channel: "#il-general",
      lang: "en",
      defaultLang: "he",
      apiBase: "http://127.0.0.1:1",
      mirrors: [],
      seedMessages: window.__seed,
    });

    const hasLangSelect = !!host.querySelector('[data-role="lang-select"]');
    const hasLangPill = !!host.querySelector('[data-role="lang-pill"]');
    const initialLang = api.getLang();
    const hadSeedLine = !!host.querySelector('.msg-line[data-msg-id="msg-he-1"]');

    const needsHeToEn = window.CleverTreeRoom.lineNeedsTranslation(
      {
        id: "msg-he-1",
        text: "איך מארגנים חיפוש שכונתי אחרי חתול שנעלם?",
      },
      "en",
      "he"
    );
    const needsEnToHe = window.CleverTreeRoom.lineNeedsTranslation(
      {
        id: "msg-en-1",
        text: "I can help print flyers tonight.",
      },
      "he",
      "en"
    );
    const noNeedSame = window.CleverTreeRoom.lineNeedsTranslation(
      {
        id: "msg-en-2",
        text: "Hello [[d:example.com]]",
      },
      "en",
      "en"
    );

    api.setLang("he");
    const afterHe = api.getLang();
    const dirHe = host.getAttribute("dir");
    const selectHe = host.querySelector('[data-role="lang-select"]').value;
    const storedHe = localStorage.getItem("clevertree.room.lang");

    api.setLang("en");
    const afterEn = api.getLang();
    const dirEn = host.getAttribute("dir");
    const storedEn = localStorage.getItem("clevertree.room.lang");

    api.destroy();
    host.innerHTML = "";
    const api2 = window.CleverTreeRoom.mount(host, {
      mode: "embed",
      channel: "#il-general",
      lang: "en",
      defaultLang: "he",
      apiBase: "http://127.0.0.1:1",
      mirrors: [],
      seedMessages: window.__seedTranslated,
    });
    const translated = !!host.querySelector(".msg-line.is-translated");
    const primary = host.querySelector(".msg-line-primary");
    const orig = host.querySelector(".msg-line-orig");
    const up = host.querySelector('[data-role="trans-up"]');
    const down = host.querySelector('[data-role="trans-down"]');
    const primaryText = primary ? primary.textContent : "";
    const origText = orig ? orig.textContent : "";
    const origDir = orig ? orig.getAttribute("dir") : "";
    api2.destroy();

    return {
      hasLangSelect,
      hasLangPill,
      initialLang,
      needsHeToEn,
      needsEnToHe,
      noNeedSame,
      afterHe,
      dirHe,
      selectHe,
      storedHe,
      afterEn,
      dirEn,
      storedEn,
      hadSeedLine,
      translated,
      primaryText,
      origText,
      origDir,
      hasVotes: !!(up && down),
    };
  });

  assert.equal(result.hasLangSelect, true, "language select mounted");
  assert.equal(result.hasLangPill, true, "language pill mounted");
  assert.equal(result.initialLang, "en", "explicit lang wins over defaultLang");
  assert.equal(result.needsHeToEn, true, "Hebrew line needs English translation");
  assert.equal(result.needsEnToHe, true, "English line needs Hebrew translation");
  assert.equal(result.noNeedSame, false, "same-language English skips");
  assert.equal(result.afterHe, "he", "setLang switches to Hebrew");
  assert.equal(result.dirHe, "rtl", "Hebrew sets RTL");
  assert.equal(result.selectHe, "he", "select tracks Hebrew");
  assert.equal(result.storedHe, "he", "persists Hebrew preference");
  assert.equal(result.afterEn, "en", "setLang switches back to English");
  assert.equal(result.dirEn, "ltr", "English sets LTR");
  assert.equal(result.storedEn, "en", "persists English preference");
  assert.equal(result.hadSeedLine, true, "seed message lines keep data-msg-id");
  assert.equal(result.translated, true, "ready translation paints stacked UI");
  assert.ok(
    /neighborhood search|missing cat/i.test(result.primaryText),
    "primary shows English translation"
  );
  assert.ok(/חתול/.test(result.origText), "original row keeps Hebrew");
  assert.equal(result.origDir, "auto", "original uses dir=auto");
  assert.equal(result.hasVotes, true, "thumbs up/down controls present");

  await browser.close();
  try {
    fs.unlinkSync(hostFile);
  } catch (e) {}
  console.log("test_room_translation.js: ok");
})().catch((err) => {
  console.error(err);
  process.exit(1);
});

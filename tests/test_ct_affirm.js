/**
 * ct-affirm: cover children until confirmed, per-key persistence, global
 * opt-out (live), TV one-button flow, SI markdown allowlist.
 *
 * Part 1 runs in plain Node (helpers + markdown). Part 2 runs the real
 * ct-builtins.js in headless Chromium (Playwright) because ct-affirm relies on
 * custom elements, focus, storage events and real DOM unmounting.
 */
const assert = require("assert");
const fs = require("fs");
const path = require("path");

const BUILTINS = path.join(__dirname, "../fronts/room/ct-builtins.js");
const MEDIA = path.join(__dirname, "../fronts/room/media-controller.js");
const I18N = path.join(__dirname, "../fronts/room/i18n.js");

async function loadRoomScripts(page) {
  await page.addScriptTag({ path: I18N });
  await page.evaluate(async () => {
    if (window.ClevertreeI18n && ClevertreeI18n.ensure) {
      await ClevertreeI18n.ensure({ lang: "en", applyDocument: false });
    }
  });
  await page.addScriptTag({ path: MEDIA });
  await page.addScriptTag({ path: BUILTINS });
}

/* ---------------- Part 1: Node (helpers + markdown) ---------------- */

const store = {};
global.window = global;
global.self = global;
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
const b = require(BUILTINS);

assert.strictEqual(typeof b.ctAffirmDisabled, "function", "ctAffirmDisabled exported");
assert.strictEqual(typeof b.setCtAffirmDisabled, "function", "setCtAffirmDisabled exported");
assert.strictEqual(b.affirm.DISABLED_KEY, "clevertree.affirm.disabled.v1");
assert.strictEqual(b.affirm.PREFIX, "clevertree.affirm.v1.");
assert.strictEqual(b.affirm.storageKey("the-dream"), "clevertree.affirm.v1.the-dream");
assert.strictEqual(b.affirm.key(""), "default");
assert.strictEqual(b.affirm.key("a b<c>"), "a_b_c_");

assert.strictEqual(b.ctAffirmDisabled(), false);
b.setCtAffirmDisabled(true);
assert.strictEqual(store["clevertree.affirm.disabled.v1"], "1");
assert.strictEqual(b.ctAffirmDisabled(), true);
b.setCtAffirmDisabled(false);
assert.ok(!("clevertree.affirm.disabled.v1" in store), "opt-out removed when cleared");
assert.strictEqual(b.ctAffirmDisabled(), false);

assert.strictEqual(b.affirm.isAcked("m1"), false);
b.affirm.setAcked("m1", true);
assert.strictEqual(store["clevertree.affirm.v1.m1"], "1");
assert.strictEqual(b.affirm.isAcked("m1"), true);
assert.strictEqual(b.affirm.isAcked("m2"), false, "per-key isolation");
b.affirm.setAcked("m1", false);
assert.strictEqual(b.affirm.isAcked("m1"), false);

// Markdown allowlist: open/close pass through balanced; attrs sanitized.
assert.ok(b.SiMarkdown.CT_TAGS.indexOf("ct-affirm") >= 0, "ct-affirm in CT_TAGS");
const md = [
  '<ct-affirm key="movie-x" kind="movie" title="T &amp; <b>" onclick="x()" style="x">',
  "Hello <script>alert(1)</script> **bold**",
  '<ct-video src="https://a.b/c.mp4" label="Watch" onerror="x()" />',
  "</ct-affirm>",
  "</ct-affirm>",
].join("\n");
const html = b.render(md);
assert.ok(/<ct-affirm key="movie-x" kind="movie" title="T &amp;amp; &lt;b&gt;">/.test(html), html);
assert.ok(!/onclick|onerror|style=/.test(html), "event/style attrs dropped");
assert.ok(!/<script/i.test(html), "children stay escaped: " + html);
assert.ok(/&lt;script&gt;/.test(html), "script text escaped inside affirm");
assert.ok(/<strong>bold<\/strong>/.test(html), "markdown inside affirm rendered");
assert.ok(/<ct-video src="https:\/\/a\.b\/c\.mp4" label="Watch"><\/ct-video>/.test(html));
assert.strictEqual((html.match(/<ct-affirm\b/g) || []).length, 1);
assert.strictEqual((html.match(/<\/ct-affirm>/g) || []).length, 1, "stray closer dropped, balanced");
// Unclosed open is auto-closed.
const unclosed = b.render('<ct-affirm key="u">\ntext');
assert.strictEqual((unclosed.match(/<\/ct-affirm>/g) || []).length, 1, unclosed);
// Self-closing is an empty complete element.
assert.ok(/<ct-affirm key="s"><\/ct-affirm>/.test(b.render('<ct-affirm key="s" />')));
// javascript: src still blocked on children.
assert.ok(!/javascript:/.test(b.render('<ct-affirm key="j"><ct-video src="javascript:alert(1)" /></ct-affirm>')));
// Depth is capped.
const deep = b.render("<ct-affirm><ct-affirm><ct-affirm><ct-affirm>x</ct-affirm></ct-affirm></ct-affirm></ct-affirm>");
assert.ok((deep.match(/<ct-affirm\b/g) || []).length <= 3, "nesting capped");
assert.strictEqual(
  (deep.match(/<ct-affirm\b/g) || []).length,
  (deep.match(/<\/ct-affirm>/g) || []).length,
  "capped nesting stays balanced"
);

const src = fs.readFileSync(BUILTINS, "utf8");
assert.ok(/ct-builtins-style-v15/.test(src), "STYLE_ID bumped to v15");

console.log("test_ct_affirm (node) OK");

/* ---------------- Part 2: real browser ---------------- */

async function browserPart() {
  let chromium;
  try {
    chromium = require("playwright").chromium;
  } catch (e) {
    console.log("test_ct_affirm: SKIP browser part (playwright missing)");
    return;
  }
  let browser;
  try {
    browser = await chromium.launch();
  } catch (e) {
    if (process.env.CI) throw e;
    console.log("test_ct_affirm: SKIP browser part (chromium unavailable): " + e.message.split("\n")[0]);
    return;
  }
  const ORIGIN = "http://affirm.test";
  try {
    const ctx = await browser.newContext({ viewport: { width: 900, height: 700 } });
    await ctx.route(ORIGIN + "/**", (route) =>
      route.fulfill({ contentType: "text/html", body: "<!doctype html><html><body><div id=host></div></body></html>" })
    );
    const mediaRequests = [];
    ctx.on("request", (r) => {
      if (/media\.test/.test(r.url())) mediaRequests.push(r.url());
    });

    async function open(page, { tv = false } = {}) {
      await page.goto(ORIGIN + "/");
      await loadRoomScripts(page);
      if (tv) await page.evaluate(() => document.documentElement.setAttribute("data-tv", "1"));
    }
    const mount = (page, html) =>
      page.evaluate((h) => {
        document.getElementById("host").innerHTML = h;
      }, html);
    const VID = (k) =>
      '<ct-affirm key="' + k + '" kind="movie"><ct-video src="http://media.test/' + k + '.mp4" label="Watch ' + k + '"></ct-video></ct-affirm>';

    /* 1. covered until confirmed; children not mounted */
    const page = await ctx.newPage();
    await open(page);
    await mount(page, VID("a") + VID("b"));
    assert.strictEqual(await page.locator("ct-affirm").count(), 2);
    assert.strictEqual(await page.locator('ct-affirm[data-state="covered"]').count(), 2);
    assert.strictEqual(
      await page.evaluate(() => document.querySelectorAll("ct-affirm ct-video").length),
      0,
      "ct-video not in the document while covered"
    );
    assert.strictEqual(await page.locator("ct-video").count(), 0);
    assert.strictEqual(await page.locator("ct-video .ct-toolbar").count(), 0, "ct-video never built");
    const first = page.locator("ct-affirm").first();
    assert.strictEqual(await first.locator('[role="group"]').count(), 1, "card has role=group");
    assert.ok(await first.locator('input[type="checkbox"]').count(), "phone/desktop card has checkbox");
    assert.strictEqual(await first.locator("button").count(), 1);
    assert.strictEqual(await first.locator('[data-ct="never"],[data-role="never"]').count(), 0, "no never-ask shortcut");
    assert.ok(!/never ask/i.test(await first.innerText()), "card has no 'never ask' text");

    // OK without the checkbox warns and stays covered.
    // aria-disabled (not [disabled]) so it stays focusable; Playwright needs force.
    assert.strictEqual(await first.locator("button.ct-affirm-ok").getAttribute("aria-disabled"), "true");
    await first.locator("button.ct-affirm-ok").click({ force: true });
    assert.strictEqual(await first.getAttribute("data-state"), "covered");
    assert.ok(await first.locator('[data-ct="warn"]').isVisible(), "warning shown");
    assert.strictEqual(await page.evaluate(() => localStorage.getItem("clevertree.affirm.v1.a")), null);

    // Tick + OK reveals, persists, fires event, focuses revealed content.
    await page.evaluate(() => {
      window.__confirmed = [];
      document.addEventListener("ct-affirm-confirm", (e) => window.__confirmed.push(e.detail));
    });
    await first.locator('input[type="checkbox"]').check();
    await first.locator("button.ct-affirm-ok").click();
    assert.strictEqual(await first.getAttribute("data-state"), "revealed");
    assert.strictEqual(await page.locator("ct-affirm ct-video .ct-toolbar").count(), 1, "ct-video mounted after reveal");
    assert.strictEqual(await page.evaluate(() => localStorage.getItem("clevertree.affirm.v1.a")), "1");
    assert.strictEqual(
      await page.evaluate(() => localStorage.getItem("clevertree.affirm.disabled.v1")),
      null,
      "phone/desktop confirm never sets the global opt-out"
    );
    assert.deepStrictEqual(await page.evaluate(() => window.__confirmed), [{ key: "a", tv: false, disabled: false }]);
    assert.ok(
      await page.evaluate(() => !!document.activeElement && !!document.activeElement.closest("ct-affirm ct-video")),
      "focus moved into revealed content"
    );
    // Isolation: key b still covered.
    assert.strictEqual(await page.locator('ct-affirm[key="b"]').getAttribute("data-state"), "covered");

    /* 2. persistence across reload + per-key isolation */
    await page.reload();
    await loadRoomScripts(page);
    await mount(page, VID("a") + VID("b"));
    assert.strictEqual(await page.locator('ct-affirm[key="a"]').getAttribute("data-state"), "revealed");
    assert.strictEqual(await page.locator('ct-affirm[key="a"] .ct-affirm-card').count(), 0, "no card when acked");
    assert.strictEqual(await page.locator('ct-affirm[key="b"]').getAttribute("data-state"), "covered");
    assert.strictEqual(await page.locator('ct-affirm[key="a"] ct-video .ct-toolbar').count(), 1);
    assert.strictEqual(await page.locator('ct-affirm[key="b"] ct-video').count(), 0);
    assert.deepStrictEqual(mediaRequests, [], "no media requests while covered");

    /* 3. global opt-out: pass-through, live toggle, re-cover */
    await page.evaluate(() => window.ClevertreeBuiltins.setCtAffirmDisabled(true));
    assert.strictEqual(await page.locator('ct-affirm[key="b"]').getAttribute("data-state"), "revealed", "live uncover");
    assert.strictEqual(await page.locator('ct-affirm[key="b"]').getAttribute("data-affirm"), "disabled");
    assert.strictEqual(await page.locator('ct-affirm[key="b"] ct-video .ct-toolbar').count(), 1);
    assert.strictEqual(await page.locator(".ct-affirm-card").count(), 0);
    // New instance while disabled: transparent pass-through, no card ever.
    await page.evaluate(() => {
      const d = document.createElement("div");
      d.innerHTML = '<ct-affirm key="late"><p id="late-child">hi</p></ct-affirm>';
      document.body.appendChild(d);
    });
    assert.strictEqual(await page.locator('ct-affirm[key="late"]').getAttribute("data-state"), "revealed");
    assert.ok(await page.locator("#late-child").isVisible());
    assert.strictEqual(await page.locator('ct-affirm[key="late"] .ct-affirm-card').count(), 0);
    // Removing the key re-covers unconfirmed instances, keeps confirmed ones.
    await page.evaluate(() => window.ClevertreeBuiltins.setCtAffirmDisabled(false));
    assert.strictEqual(await page.locator('ct-affirm[key="b"]').getAttribute("data-state"), "covered", "live re-cover");
    assert.strictEqual(await page.locator('ct-affirm[key="b"] ct-video').count(), 0, "unmounted again");
    assert.strictEqual(await page.locator('ct-affirm[key="a"]').getAttribute("data-state"), "revealed", "acked key stays");
    assert.strictEqual(await page.locator('ct-affirm[key="late"]').getAttribute("data-state"), "covered");

    // Cross-tab `storage` event path.
    const page2 = await ctx.newPage();
    await page2.goto(ORIGIN + "/");
    await page2.evaluate(() => localStorage.setItem("clevertree.affirm.disabled.v1", "1"));
    await page.waitForFunction(
      () => document.querySelector('ct-affirm[key="b"]').getAttribute("data-state") === "revealed",
      null,
      { timeout: 5000 }
    );
    await page2.evaluate(() => localStorage.removeItem("clevertree.affirm.disabled.v1"));
    await page.waitForFunction(
      () => document.querySelector('ct-affirm[key="b"]').getAttribute("data-state") === "covered",
      null,
      { timeout: 5000 }
    );
    await page2.close();
    await page.evaluate(() => {
      localStorage.clear();
      document.querySelectorAll("body > div:not(#host)").forEach((n) => n.remove());
    });

    /* 4. SI markdown → DOM: children sanitized, unmounted until reveal */
    const mdHtml = await page.evaluate(() =>
      window.ClevertreeSiMarkdown.render(
        [
          '<ct-affirm key="md1" kind="movie">',
          "Watch <img src=x onerror=alert(1)> **now**",
          '<ct-video src="http://media.test/md1.mp4" label="Go" />',
          "</ct-affirm>",
        ].join("\n")
      )
    );
    await mount(page, mdHtml);
    const md1 = page.locator('ct-affirm[key="md1"]');
    assert.strictEqual(await md1.getAttribute("data-state"), "covered");
    assert.strictEqual(await page.locator("#host ct-video").count(), 0);
    assert.strictEqual(await page.locator("#host strong").count(), 0, "inner markdown not mounted while covered");
    await md1.locator('input[type="checkbox"]').check();
    await md1.locator("button.ct-affirm-ok").click();
    assert.strictEqual(await page.locator("#host ct-video .ct-toolbar").count(), 1);
    assert.strictEqual(await page.locator("#host strong").innerText(), "now");
    assert.strictEqual(await page.locator("#host img").count(), 0, "raw <img> stayed escaped text");
    assert.strictEqual(await page.evaluate(() => !!window.alert && !document.querySelector("#host [onerror]")), true);
    assert.deepStrictEqual(mediaRequests, [], "still no media network without Play");

    /* 5. Escape on the phone card does not confirm */
    await page.evaluate(() => localStorage.clear());
    await mount(page, VID("esc"));
    await page.locator("ct-affirm button.ct-affirm-ok").focus();
    await page.keyboard.press("Escape");
    assert.strictEqual(await page.locator("ct-affirm").getAttribute("data-state"), "covered");
    assert.strictEqual(await page.evaluate(() => localStorage.getItem("clevertree.affirm.v1.esc")), null);

    /* 6. TV: one auto-focused button; one Select confirms + global opt-out */
    await page.evaluate(() => localStorage.clear());
    await page.close();
    const tvPage = await ctx.newPage();
    await open(tvPage, { tv: true });
    await mount(tvPage, VID("t1") + VID("t2"));
    const tv1 = tvPage.locator('ct-affirm[key="t1"]');
    assert.strictEqual(await tv1.getAttribute("data-state"), "covered");
    assert.strictEqual(await tv1.getAttribute("data-tv"), "1");
    assert.strictEqual(await tv1.locator("button").count(), 1, "exactly one button");
    assert.strictEqual(await tv1.locator('input,a,select,textarea,[tabindex]').count(), 0, "no other focusable controls");
    assert.strictEqual(
      await tvPage.evaluate(() => {
        const a = document.activeElement;
        return a && a.matches && a.matches('ct-affirm[key="t1"] button.ct-affirm-ok');
      }),
      true,
      "button auto-focused"
    );
    const label = await tv1.locator("button").innerText();
    assert.ok(/I own it, continue/.test(label), label);
    assert.ok(/all movies on this device/i.test(await tv1.innerText()), "copy states it is saved for all movies");
    const box = await tv1.locator("button").boundingBox();
    assert.ok(box.height >= 60 && box.width >= 300, "large button " + JSON.stringify(box));
    // Escape / Back does nothing destructive.
    await tvPage.keyboard.press("Escape");
    assert.strictEqual(await tv1.getAttribute("data-state"), "covered");
    // Single Select (Enter) confirms.
    await tvPage.keyboard.press("Enter");
    assert.strictEqual(await tv1.getAttribute("data-state"), "revealed");
    assert.strictEqual(await tvPage.evaluate(() => localStorage.getItem("clevertree.affirm.v1.t1")), "1");
    assert.strictEqual(
      await tvPage.evaluate(() => localStorage.getItem("clevertree.affirm.disabled.v1")),
      "1",
      "TV confirm sets the global opt-out"
    );
    // Other movie on the page uncovers live; a fresh one never asks.
    assert.strictEqual(await tvPage.locator('ct-affirm[key="t2"]').getAttribute("data-state"), "revealed");
    assert.strictEqual(await tvPage.locator('ct-affirm[key="t2"] ct-video .ct-toolbar').count(), 1);
    await mount(tvPage, VID("t3"));
    assert.strictEqual(await tvPage.locator(".ct-affirm-card").count(), 0);
    assert.strictEqual(await tvPage.locator('ct-affirm[key="t3"]').getAttribute("data-state"), "revealed");
    // Relaunch: still no cover.
    await tvPage.reload();
    await loadRoomScripts(tvPage);
    await mount(tvPage, VID("t4"));
    assert.strictEqual(await tvPage.locator(".ct-affirm-card").count(), 0);
    // Turning the opt-out off restores covers.
    await tvPage.evaluate(() => window.ClevertreeBuiltins.setCtAffirmDisabled(false));
    assert.strictEqual(await tvPage.locator('ct-affirm[key="t4"]').getAttribute("data-state"), "covered");

    // TV detection via AndroidRoom.isTv() bridge (no data-tv attribute).
    await tvPage.evaluate(() => {
      document.documentElement.removeAttribute("data-tv");
      window.AndroidRoom = { isTv: () => true };
      localStorage.clear();
    });
    await mount(tvPage, VID("t5"));
    assert.strictEqual(await tvPage.locator('ct-affirm[key="t5"] button').count(), 1);
    assert.strictEqual(await tvPage.locator('ct-affirm[key="t5"] input').count(), 0);

    console.log("test_ct_affirm (browser) OK");
  } finally {
    await browser.close();
  }
}

browserPart().then(
  () => console.log("test_ct_affirm OK"),
  (e) => {
    console.error(e);
    process.exit(1);
  }
);

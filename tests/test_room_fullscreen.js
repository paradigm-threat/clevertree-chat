/**
 * Room full screen button (SI rail, right of Share): toggles aria state,
 * maximizes the room with no document scrolling (only .history / SI panes
 * scroll), works with the native Fullscreen API and with the CSS-only
 * fallback (`ct-room-maximized`, used by WebViews / iOS). Hosted in a tall
 * synthetic page so any page-level overflow would show up. Skips when
 * Chromium is unavailable (not in CI).
 */
const assert = require("assert");
const path = require("path");
const fs = require("fs");
const os = require("os");

const roomDir = path.resolve(__dirname, "../fronts/room");
const roomJs = fs.readFileSync(path.join(roomDir, "clevertree-room.js"), "utf8");
const roomCss = fs.readFileSync(path.join(roomDir, "clevertree-room.css"), "utf8");
assert.ok(/data-role="si-fullscreen"/.test(roomJs), "fullscreen button present");
assert.ok(/var ICON_EXPAND =/.test(roomJs) && /var ICON_COMPRESS =/.test(roomJs), "ICON_EXPAND/ICON_COMPRESS");
assert.ok(
  roomJs.indexOf('data-role="si-share"') < roomJs.indexOf('data-role="si-fullscreen"'),
  "fullscreen follows share in the rail markup"
);
assert.ok(/ct-room-maximized/.test(roomCss), "CSS fallback class defined");
assert.ok(/\.si-fullscreen:focus-visible/.test(roomCss), "focus ring defined");

function hostPage() {
  const msgs = [];
  for (let i = 0; i < 80; i++) msgs.push({ nick: "tester", text: "line " + i + " lorem ipsum dolor sit amet", time: "12:00" });
  const html =
    '<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">' +
    '<link rel="stylesheet" href="file://' + roomDir + '/tokens.css">' +
    '<link rel="stylesheet" href="file://' + roomDir + '/themes/index.css">' +
    '<link rel="stylesheet" href="file://' + roomDir + '/clevertree-room.css">' +
    "</head><body><h1>Article</h1>" +
    '<div style="height:1400px;background:#eee">tall article filler</div>' +
    '<div id="host" style="height:520px;margin:0 auto;max-width:900px"></div>' +
    '<div style="height:900px">more article</div>' +
    ['i18n', 'context-tags', 'channel-route', 'guest-nicks', 'clevertree-room']
      .map((n) => '<script src="file://' + roomDir + "/" + n + '.js"></script>')
      .join("") +
    "<script>window.__room=CleverTreeRoom.mount(document.getElementById('host'),{mode:'embed',channel:'#web'," +
    "apiBase:'http://127.0.0.1:1',aiOpen:false,seedMessages:" + JSON.stringify(msgs) + "});</script></body></html>";
  const f = path.join(os.tmpdir(), "ct-room-fs-host-" + process.pid + ".html");
  fs.writeFileSync(f, html);
  return f;
}

async function main() {
  let chromium;
  try {
    chromium = require("playwright").chromium;
  } catch (e) {
    console.log("test_room_fullscreen: SKIP browser part (playwright missing)");
    return;
  }
  let browser;
  try {
    browser = await chromium.launch();
  } catch (e) {
    if (process.env.CI) throw e;
    console.log("test_room_fullscreen: SKIP browser part (chromium unavailable)");
    return;
  }
  const hostFile = hostPage();
  try {
    const noScroll = (page) =>
      page.evaluate(() => {
        const se = document.scrollingElement;
        return {
          sh: se.scrollHeight,
          sw: se.scrollWidth,
          ih: window.innerHeight,
          iw: window.innerWidth,
          y: window.scrollY,
        };
      });

    for (const mode of ["native", "fallback"]) {
      const viewports = [
        [1100, 800],
        [800, 1100],
        [390, 844],
        [844, 390],
      ];
      for (const [w, h] of viewports) {
        for (const layout of ["chat", "si", "split"]) {
          const ctx = await browser.newContext({ viewport: { width: w, height: h }, reducedMotion: "reduce" });
          await ctx.route(/^https?:/, (r) => r.abort());
          await ctx.addInitScript(
            ([layoutMode, m]) => {
              localStorage.setItem("clevertree.room.layoutMode", layoutMode);
              if (m === "fallback") {
                // WebView / iOS: no element fullscreen at all.
                Element.prototype.requestFullscreen = undefined;
                Element.prototype.webkitRequestFullscreen = undefined;
                Object.defineProperty(document, "fullscreenEnabled", { value: false });
              }
            },
            [layout, mode]
          );
          const page = await ctx.newPage();
          await page.goto("file://" + hostFile);
          const btn = page.locator('[data-role="si-fullscreen"]');
          const tag = " [" + mode + " " + w + "x" + h + " " + layout + "]";
          await btn.waitFor({ state: "attached" });
          assert.strictEqual(await btn.getAttribute("aria-pressed"), "false", "starts unpressed" + tag);
          assert.strictEqual(await btn.getAttribute("aria-label"), "Enter full screen");
          // Scroll the article so the room is mid-page, then maximize.
          await page.evaluate(() => document.getElementById("host").scrollIntoView());
          const before = await noScroll(page);
          assert.ok(before.sh > before.ih, "host page is taller than viewport (sanity)");
          await btn.click();
          await page.waitForTimeout(250);
          assert.strictEqual(await btn.getAttribute("aria-pressed"), "true", "pressed after click" + tag);
          assert.strictEqual(await btn.getAttribute("aria-label"), "Exit full screen");
          assert.ok(await page.locator(".room.ct-room-maximized").count(), "maximized class" + tag);
          if (mode === "native") {
            const isFs = await page.evaluate(() => document.fullscreenElement === document.querySelector("#host"));
            assert.ok(isFs, "native fullscreen element is the room host" + tag);
          } else {
            assert.ok(!(await page.evaluate(() => !!document.fullscreenElement)), "fallback uses no native fullscreen" + tag);
          }
          const rect = await page.evaluate(() => {
            const r = document.querySelector("#host").getBoundingClientRect();
            return { x: r.x, y: r.y, w: r.width, h: r.height, iw: innerWidth, ih: innerHeight };
          });
          assert.ok(Math.abs(rect.x) < 1 && Math.abs(rect.y) < 1, "room at viewport origin" + tag);
          assert.ok(Math.abs(rect.w - rect.iw) < 1.5 && Math.abs(rect.h - rect.ih) < 1.5, "room fills viewport" + tag + JSON.stringify(rect));
          // Room itself overflow-free and the body scroll is locked.
          const inner = await page.evaluate(() => {
            const room = document.querySelector("#host .room, #host.room") || document.querySelector("#host");
            const root = document.querySelector("#host");
            return {
              rootOverflow: root.scrollHeight - root.clientHeight,
              rootOverflowX: root.scrollWidth - root.clientWidth,
              bodyOverflow: getComputedStyle(document.body).overflow,
            };
          });
          assert.ok(inner.rootOverflow <= 1, "room has no inner page overflow" + tag + JSON.stringify(inner));
          assert.ok(inner.rootOverflowX <= 1, "room has no horizontal overflow" + tag);
          assert.strictEqual(inner.bodyOverflow, "hidden", "body scroll locked" + tag);
          const after = await noScroll(page);
          // Fixed room contributes no scrollable overflow; tall filler is still the
          // article, so assert the *room* adds none and the wheel cannot scroll.
          await page.mouse.wheel(0, 600);
          await page.waitForTimeout(100);
          const afterWheel = await noScroll(page);
          assert.strictEqual(afterWheel.y, after.y, "page does not scroll while maximized" + tag);

          // .history still scrolls internally (chat visible layouts).
          const hist = page.locator('[data-role="history"]');
          if (await hist.isVisible()) {
            const hs = await hist.evaluate((n) => {
              n.scrollTop = 0;
              n.scrollTop = 200;
              return { top: n.scrollTop, sh: n.scrollHeight, ch: n.clientHeight, oy: getComputedStyle(n).overflowY };
            });
            assert.ok(hs.sh > hs.ch && hs.top > 0 && /auto|scroll/.test(hs.oy), ".history scrolls" + tag + JSON.stringify(hs));
          }

          // Exit via the button.
          await btn.click();
          await page.waitForTimeout(250);
          assert.strictEqual(await btn.getAttribute("aria-pressed"), "false", "unpressed after exit" + tag);
          assert.strictEqual(await page.locator(".ct-room-maximized").count(), 0, "class removed" + tag);
          assert.ok(!(await page.evaluate(() => !!document.fullscreenElement)), "left native fullscreen" + tag);
          assert.notStrictEqual(
            await page.evaluate(() => getComputedStyle(document.body).overflow),
            "hidden",
            "body scroll restored" + tag
          );
          await ctx.close();
        }
      }
    }

    // Standalone live page (the app / extension embed): no document scrollbar at all.
    for (const [w, h] of [[1100, 800], [390, 844], [844, 390]]) {
      for (const layout of ["chat", "si", "split"]) {
        const ctx = await browser.newContext({ viewport: { width: w, height: h }, reducedMotion: "reduce" });
        await ctx.route(/^https?:/, (r) => r.abort());
        await ctx.addInitScript((l) => localStorage.setItem("clevertree.room.layoutMode", l), layout);
        const page = await ctx.newPage();
        await page.goto(
          "file://" + path.join(roomDir, "live.html") + "?c=web&api=" + encodeURIComponent("http://127.0.0.1:1")
        );
        const btn = page.locator('[data-role="si-fullscreen"]');
        await btn.waitFor({ state: "attached" });
        await btn.click();
        await page.waitForTimeout(250);
        const m = await noScroll(page);
        const tag = " [live " + w + "x" + h + " " + layout + "]";
        assert.ok(m.sh <= m.ih && m.sw <= m.iw, "no document scrollbar" + tag + JSON.stringify(m));
        assert.strictEqual(await btn.getAttribute("aria-pressed"), "true", "pressed" + tag);
        await ctx.close();
      }
    }

    // Keyboard operation, Esc (fallback), fullscreenchange sync (native), placement.
    {
      const ctx = await browser.newContext({ viewport: { width: 1100, height: 800 }, reducedMotion: "reduce" });
      await ctx.route(/^https?:/, (r) => r.abort());
      await ctx.addInitScript(() => {
        Element.prototype.requestFullscreen = undefined;
        Element.prototype.webkitRequestFullscreen = undefined;
      });
      const page = await ctx.newPage();
      await page.goto("file://" + hostFile);
      const btn = page.locator('[data-role="si-fullscreen"]');
      // Placement: same actions group, immediately after Share.
      const order = await page.evaluate(() => {
        const kids = [...document.querySelector('[data-role="si-rail-actions"]').children].map((n) => n.getAttribute("data-role"));
        return kids;
      });
      assert.deepStrictEqual(order, ["ext-open", "si-share", "si-fullscreen"], "rail order: " + order);
      await page.evaluate(() => (document.querySelector('[data-role="si-share"]').hidden = false));
      const geo = await page.evaluate(() => {
        const a = document.querySelector('[data-role="si-share"]').getBoundingClientRect();
        const b = document.querySelector('[data-role="si-fullscreen"]').getBoundingClientRect();
        return { aRight: a.right, bLeft: b.left, aTop: a.top, bTop: b.top };
      });
      assert.ok(geo.bLeft >= geo.aRight - 0.5 && Math.abs(geo.aTop - geo.bTop) < 2, "fullscreen sits right of share " + JSON.stringify(geo));
      // 36px target, focusable, keyboard operable.
      const box = await btn.boundingBox();
      assert.ok(box.width >= 36 && box.height >= 36, "target size");
      await btn.focus();
      await page.keyboard.press("Enter");
      assert.strictEqual(await btn.getAttribute("aria-pressed"), "true", "Enter toggles on");
      await page.keyboard.press("Space");
      assert.strictEqual(await btn.getAttribute("aria-pressed"), "false", "Space toggles off");
      await page.keyboard.press("Enter");
      assert.strictEqual(await btn.getAttribute("aria-pressed"), "true");
      // Tab moves on (no focus trap).
      await page.keyboard.press("Tab");
      assert.notStrictEqual(await page.evaluate(() => document.activeElement.getAttribute("data-role")), "si-fullscreen", "no focus trap");
      // Esc exits the CSS fallback.
      await page.keyboard.press("Escape");
      assert.strictEqual(await btn.getAttribute("aria-pressed"), "false", "Esc exits fallback");
      assert.strictEqual(await page.locator(".ct-room-maximized").count(), 0);
      await ctx.close();
    }
    {
      // Native: external exit (Esc / browser UI) syncs the button via fullscreenchange.
      const ctx = await browser.newContext({ viewport: { width: 1100, height: 800 }, reducedMotion: "reduce" });
      await ctx.route(/^https?:/, (r) => r.abort());
      const page = await ctx.newPage();
      await page.goto("file://" + hostFile);
      const btn = page.locator('[data-role="si-fullscreen"]');
      await btn.click();
      await page.waitForTimeout(250);
      assert.strictEqual(await btn.getAttribute("aria-pressed"), "true");
      await page.evaluate(() => document.exitFullscreen());
      await page.waitForTimeout(300);
      assert.strictEqual(await btn.getAttribute("aria-pressed"), "false", "fullscreenchange syncs state");
      assert.strictEqual(await page.locator(".ct-room-maximized").count(), 0);
      await ctx.close();
    }
  } finally {
    try {
      fs.unlinkSync(hostFile);
    } catch (e) {}
    await browser.close();
  }
  console.log("test_room_fullscreen: OK");
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});

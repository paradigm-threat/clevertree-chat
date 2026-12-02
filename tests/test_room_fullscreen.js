/**
 * Room maximize button (chrome toolbar): toggles aria state, maximizes the
 * room in-page with no document scrolling (only .history / SI panes scroll).
 * CSS-only — never uses the browser Fullscreen API. Hosted in a tall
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
assert.ok(/data-role="chrome-fullscreen"/.test(roomJs), "maximize button present");
assert.ok(/var ICON_EXPAND =/.test(roomJs) && /var ICON_COMPRESS =/.test(roomJs), "ICON_EXPAND/ICON_COMPRESS");
assert.ok(
  !/el\.requestFullscreen|el\.webkitRequestFullscreen/.test(roomJs),
  "room chrome must not call browser Fullscreen API"
);
assert.ok(
  !/document\.addEventListener\("fullscreenchange"/.test(roomJs),
  "no fullscreenchange wiring on room chrome"
);
assert.ok(/ct-room-maximized/.test(roomCss), "CSS maximize class defined");
assert.ok(!/\.room:fullscreen/.test(roomCss), "no :fullscreen CSS for room chrome");
assert.ok(
  /ct-room-host:not\(\.ct-room-maximized\):not\(\.ct-room-docked\)/.test(roomCss) &&
    /z-index:\s*auto/.test(roomCss),
  "inline embed host uses z-index:auto (no host compensation)"
);
assert.ok(
  /\.room\.ct-room-maximized[\s\S]*contain:\s*none!important/.test(roomCss),
  "maximize clears host contain"
);
assert.ok(/syncEmbedPortal/.test(roomJs), "maximize portals out of host stacking contexts");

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
    '<header id="site-header" style="position:fixed;top:0;left:0;right:0;height:48px;z-index:200;background:#333;color:#fff">Host header</header>' +
    '<div style="position:relative;z-index:2;isolation:isolate;contain:layout paint">' +
    '<div id="host" style="height:520px;margin:0 auto;max-width:900px"></div>' +
    "</div>" +
    '<div style="height:900px">more article</div>' +
    ['context-tags', 'channel-route', 'guest-nicks', 'clevertree-room']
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
        await ctx.addInitScript((layoutMode) => {
          localStorage.setItem("clevertree.room.layoutMode", layoutMode);
        }, layout);
        const page = await ctx.newPage();
        await page.goto("file://" + hostFile);
        const btn = page.locator('[data-role="chrome-fullscreen"]');
        const tag = " [" + w + "x" + h + " " + layout + "]";
        await btn.waitFor({ state: "attached" });
        assert.strictEqual(await btn.getAttribute("aria-pressed"), "false", "starts unpressed" + tag);
        assert.strictEqual(await btn.getAttribute("aria-label"), "Enter full screen");
        await page.evaluate(() => document.getElementById("host").scrollIntoView());
        const before = await noScroll(page);
        assert.ok(before.sh > before.ih, "host page is taller than viewport (sanity)");
        await btn.click();
        await page.waitForTimeout(250);
        assert.strictEqual(await btn.getAttribute("aria-pressed"), "true", "pressed after click" + tag);
        assert.strictEqual(await btn.getAttribute("aria-label"), "Exit full screen");
        assert.ok(await page.locator(".room.ct-room-maximized").count(), "maximized class" + tag);
        assert.ok(
          !(await page.evaluate(() => !!document.fullscreenElement)),
          "must not enter browser fullscreen" + tag
        );
        const stack = await page.evaluate(() => {
          const room = document.querySelector("#host");
          const header = document.getElementById("site-header");
          const cs = getComputedStyle(room);
          return {
            parentIsBody: room.parentNode === document.body,
            z: cs.zIndex,
            pos: cs.position,
            roomTop: room.getBoundingClientRect().top,
            headerZ: header ? getComputedStyle(header).zIndex : null,
          };
        });
        assert.strictEqual(stack.parentIsBody, true, "portaled to body out of host stack" + tag);
        assert.ok(Number(stack.z) > Number(stack.headerZ || 0), "room z above host header" + tag + JSON.stringify(stack));
        assert.strictEqual(stack.pos, "fixed", "maximized is fixed" + tag);
        const rect = await page.evaluate(() => {
          const r = document.querySelector("#host").getBoundingClientRect();
          return { x: r.x, y: r.y, w: r.width, h: r.height, iw: innerWidth, ih: innerHeight };
        });
        assert.ok(Math.abs(rect.x) < 1 && Math.abs(rect.y) < 1, "room at viewport origin" + tag);
        assert.ok(Math.abs(rect.w - rect.iw) < 1.5 && Math.abs(rect.h - rect.ih) < 1.5, "room fills viewport" + tag + JSON.stringify(rect));
        const inner = await page.evaluate(() => {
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
        await page.mouse.wheel(0, 600);
        await page.waitForTimeout(100);
        const afterWheel = await noScroll(page);
        assert.strictEqual(afterWheel.y, after.y, "page does not scroll while maximized" + tag);

        const hist = page.locator('[data-role="history"]');
        if (await hist.isVisible()) {
          const hs = await hist.evaluate((n) => {
            n.scrollTop = 0;
            n.scrollTop = 200;
            return { top: n.scrollTop, sh: n.scrollHeight, ch: n.clientHeight, oy: getComputedStyle(n).overflowY };
          });
          assert.ok(hs.sh > hs.ch && hs.top > 0 && /auto|scroll/.test(hs.oy), ".history scrolls" + tag + JSON.stringify(hs));
        }

        /* Edge dock from maximize must leave the page scrollable (no F11, no max-lock). */
        const dockLeft = page.locator('[data-dock-pos="left"]');
        if (await dockLeft.count()) {
          await page.locator('[data-role="dock-switch"]').click();
          await dockLeft.click();
          await page.waitForTimeout(200);
          assert.ok(await page.locator(".room.ct-room-docked").count(), "edge docked" + tag);
          assert.strictEqual(await page.locator(".ct-room-maximized").count(), 0, "maximize cleared on dock" + tag);
          assert.ok(!(await page.evaluate(() => !!document.fullscreenElement)), "still no browser FS" + tag);
          const bodyOy = await page.evaluate(() => getComputedStyle(document.body).overflow);
          assert.notStrictEqual(bodyOy, "hidden", "edge dock leaves page scrollable" + tag);
          await btn.click();
          await page.waitForTimeout(200);
        } else {
          await btn.click();
          await page.waitForTimeout(250);
        }
        assert.strictEqual(await btn.getAttribute("aria-pressed"), "false", "unpressed after exit" + tag);
        assert.strictEqual(await page.locator(".ct-room-maximized").count(), 0, "class removed" + tag);
        assert.notStrictEqual(
          await page.evaluate(() => getComputedStyle(document.body).overflow),
          "hidden",
          "body scroll restored" + tag
        );
        await ctx.close();
      }
    }

    for (const [w, h] of [[1100, 800], [390, 844], [844, 390]]) {
      for (const layout of ["chat", "si", "split"]) {
        const ctx = await browser.newContext({ viewport: { width: w, height: h }, reducedMotion: "reduce" });
        await ctx.route(/^https?:/, (r) => r.abort());
        await ctx.addInitScript((l) => localStorage.setItem("clevertree.room.layoutMode", l), layout);
        const page = await ctx.newPage();
        await page.goto(
          "file://" + path.join(roomDir, "live.html") + "?c=web&api=" + encodeURIComponent("http://127.0.0.1:1")
        );
        const btn = page.locator('[data-role="chrome-fullscreen"]');
        await btn.waitFor({ state: "attached" });
        await btn.click();
        await page.waitForTimeout(250);
        const m = await noScroll(page);
        const tag = " [live " + w + "x" + h + " " + layout + "]";
        assert.ok(m.sh <= m.ih && m.sw <= m.iw, "no document scrollbar" + tag + JSON.stringify(m));
        assert.strictEqual(await btn.getAttribute("aria-pressed"), "true", "pressed" + tag);
        assert.ok(!(await page.evaluate(() => !!document.fullscreenElement)), "live: no browser FS" + tag);
        await ctx.close();
      }
    }

    {
      const ctx = await browser.newContext({ viewport: { width: 1100, height: 800 }, reducedMotion: "reduce" });
      await ctx.route(/^https?:/, (r) => r.abort());
      const page = await ctx.newPage();
      await page.goto("file://" + hostFile);
      const btn = page.locator('[data-role="chrome-fullscreen"]');
      await btn.waitFor({ state: "visible" });
      const box = await btn.boundingBox();
      /* Icon-only chrome control (~32×36); still a usable hit target. */
      assert.ok(box && box.width >= 28 && box.height >= 32, "target size " + JSON.stringify(box));
      await btn.focus();
      await page.keyboard.press("Enter");
      assert.strictEqual(await btn.getAttribute("aria-pressed"), "true", "Enter toggles on");
      await page.keyboard.press("Space");
      assert.strictEqual(await btn.getAttribute("aria-pressed"), "false", "Space toggles off");
      await page.keyboard.press("Enter");
      assert.strictEqual(await btn.getAttribute("aria-pressed"), "true");
      await page.keyboard.press("Tab");
      assert.notStrictEqual(
        await page.evaluate(() => document.activeElement.getAttribute("data-role")),
        "chrome-fullscreen",
        "no focus trap"
      );
      await page.keyboard.press("Escape");
      assert.strictEqual(await btn.getAttribute("aria-pressed"), "false", "Esc exits maximize");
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

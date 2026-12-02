/**
 * Lazy chat: when the extension is NOT handling chat, hidden chat makes no
 * chat network activity (WebSocket, /api/chat, reconnect timers). The
 * Hide/Show state persists in localStorage `clevertree.room.chatOpen.v1`.
 * Runs live.html in headless Chromium with a recording WebSocket stub and all
 * http(s) requests recorded + aborted. Skips when Chromium is unavailable
 * (not in CI).
 */
const assert = require("assert");
const path = require("path");
const fs = require("fs");

const roomJs = fs.readFileSync(path.join(__dirname, "../fronts/room/clevertree-room.js"), "utf8");
assert.ok(roomJs.includes('"clevertree.room.chatOpen.v1"'), "persist key present");
for (const fn of ["function startChat", "function stopChat", "function syncChatLifecycle", "function chatWanted"]) {
  assert.ok(roomJs.includes(fn), "single lifecycle: " + fn);
}
// Exactly one `new WebSocket(` in the room: all connects flow through connect()/startChat().
assert.strictEqual((roomJs.match(/new WebSocket\(/g) || []).length, 1, "one WebSocket construction site");
assert.ok(!/loadChannelCatalog\(\)\.catch\(function \(\) \{\}\);\n\n\s*\/\/ Starter/.test(roomJs), "no load-time catalog fetch");

const KEY = "clevertree.room.chatOpen.v1";

async function main() {
  let chromium;
  try {
    chromium = require("playwright").chromium;
  } catch (e) {
    console.log("test_room_chat_lazy: SKIP browser part (playwright missing)");
    return;
  }
  let browser;
  try {
    browser = await chromium.launch();
  } catch (e) {
    if (process.env.CI) throw e;
    console.log("test_room_chat_lazy: SKIP browser part (chromium unavailable)");
    return;
  }
  try {
    const live = (extra) =>
      "file://" +
      path.resolve(__dirname, "../fronts/room/live.html") +
      "?c=web&api=" +
      encodeURIComponent("http://127.0.0.1:1") +
      (extra || "");

    async function newCtx(init) {
      const ctx = await browser.newContext({ viewport: { width: 1100, height: 800 }, reducedMotion: "reduce" });
      const net = [];
      await ctx.route(/^https?:/, (r) => {
        net.push(r.request().method() + " " + r.request().url());
        return r.abort();
      });
      await ctx.addInitScript(() => {
        window.__ws = { created: [], closed: 0 };
        window.WebSocket = class FakeWS {
          constructor(url) {
            this.url = url;
            this.readyState = 0;
            window.__ws.created.push(url);
            setTimeout(() => {
              if (this.readyState === 0) {
                this.readyState = 1;
                if (this.onopen) this.onopen({});
              }
            }, 10);
          }
          send() {}
          close() {
            if (this.readyState === 3) return;
            this.readyState = 3;
            window.__ws.closed++;
            setTimeout(() => this.onclose && this.onclose({}), 5);
          }
        };
      });
      if (init) await ctx.addInitScript(init);
      return { ctx, net };
    }
    const wsCount = (page) => page.evaluate(() => window.__ws.created.length);
    const settle = (page, ms) => page.waitForTimeout(ms || 1300); // > 800ms reconnect delay
    const chatNet = (net) => net.filter((n) => /127\.0\.0\.1:1/.test(n));

    // 1. First visit (nothing stored): default unchanged — chat shown, connects.
    {
      const { ctx, net } = await newCtx();
      const page = await ctx.newPage();
      await page.goto(live());
      await page.waitForSelector('[data-role="ext-open"]');
      await settle(page);
      assert.strictEqual(await page.locator('[data-role="ext-open"]').getAttribute("data-mode"), "hide");
      assert.strictEqual(await page.locator(".room").getAttribute("data-chat"), "shown");
      assert.strictEqual(await wsCount(page), 1, "first visit connects once");
      assert.ok(chatNet(net).some((n) => /api\/chat/.test(n)), "first visit loads channel catalog");
      assert.strictEqual(await page.evaluate((k) => localStorage.getItem(k), KEY), null, "nothing persisted until user toggles");

      // 2. Hide: closes the socket, persists "0", no reconnect, no new requests.
      const netBefore = net.length;
      await page.locator('[data-role="ext-open"]').click();
      await settle(page, 1800);
      assert.strictEqual(await page.locator('[data-role="ext-open"]').getAttribute("data-mode"), "show");
      assert.strictEqual(await page.evaluate(() => window.__ws.closed), 1, "hide closes the websocket");
      assert.strictEqual(await wsCount(page), 1, "no reconnect while hidden");
      assert.strictEqual(net.length, netBefore, "no requests while hidden");
      assert.strictEqual(await page.evaluate((k) => localStorage.getItem(k), KEY), "0");
      assert.ok(/hidden/i.test(await page.locator('[data-role="conn"]').innerText()), "conn label says hidden");

      // Menu nick edit while hidden stays local (no /api/chat name call).
      await page.evaluate(() => {
        const i = document.querySelector('[data-role="menu-nick-input"]');
        i.value = "lazy-nick";
        i.dispatchEvent(new Event("input", { bubbles: true }));
        i.dispatchEvent(new Event("change", { bubbles: true }));
        i.dispatchEvent(new Event("blur", { bubbles: true }));
      });
      await settle(page, 400);
      assert.strictEqual(net.length, netBefore, "nick commit while hidden makes no request");

      // 3. Reload keeps hidden: zero chat activity, SI only.
      const mark = net.length;
      await page.reload();
      await page.waitForSelector('[data-role="ext-open"]');
      await settle(page, 1800);
      assert.strictEqual(await wsCount(page), 0, "reload while hidden: no websocket");
      assert.strictEqual(chatNet(net.slice(mark)).length, 0, "reload while hidden: no chat requests");
      assert.strictEqual(await page.locator(".room").getAttribute("data-chat"), "hidden");
      assert.strictEqual(await page.locator('[data-role="ext-open"]').getAttribute("data-mode"), "show");
      assert.ok(await page.locator('[data-role="si"]').isVisible(), "SI panel visible");
      assert.ok(!(await page.locator('[data-role="chat-stack"]').isVisible()), "chat stack not shown");

      // 4. Show: connects fresh (one socket), loads catalog, persists "1".
      await page.locator('[data-role="ext-open"]').click();
      await settle(page);
      assert.strictEqual(await wsCount(page), 1, "show connects once");
      assert.ok(chatNet(net.slice(mark)).some((n) => /api\/chat/.test(n)), "show loads catalog");
      assert.strictEqual(await page.evaluate((k) => localStorage.getItem(k), KEY), "1");
      // The pending nick was filed on Show.
      assert.ok(net.some((n) => /^POST .*\/api\/chat/.test(n)), "chat API available after Show");

      // 5. Reload keeps shown -> connects.
      await page.reload();
      await page.waitForSelector('[data-role="ext-open"]');
      await settle(page);
      assert.strictEqual(await wsCount(page), 1, "reload while shown connects");

      // Hide then show again reconnects fresh (second socket in same page).
      await page.locator('[data-role="ext-open"]').click();
      await page.waitForTimeout(400);
      await page.locator('[data-role="ext-open"]').click();
      await settle(page);
      assert.strictEqual(await wsCount(page), 2, "re-show opens a fresh socket");
      await ctx.close();
    }

    // 6. Extension present: in-page chat still connects; rail stays Chat (hide mode).
    {
      const { ctx } = await newCtx(() => {
        localStorage.setItem("clevertree.extension.id", "fakeextensionid");
        window.chrome = { runtime: { sendMessage: (id, msg, cb) => cb({ ok: true }) } };
      });
      const page = await ctx.newPage();
      await page.goto(live());
      await page.waitForSelector('[data-role="ext-open"]');
      await settle(page);
      assert.strictEqual(
        await page.locator('[data-role="ext-open"]').getAttribute("data-mode"),
        "hide"
      );
      assert.strictEqual(
        await page.locator('[data-role="ext-open"]').textContent(),
        "Chat"
      );
      assert.strictEqual(await wsCount(page), 1, "extension present: in-page websocket still opens");
      assert.strictEqual(
        await page.evaluate(() => document.querySelector(".room")?.getAttribute("data-ext")),
        null
      );
      await ctx.close();
    }

    // 7. Side panel (extension surface): always connects, ignores the page key.
    {
      const { ctx } = await newCtx(() => localStorage.setItem("clevertree.room.chatOpen.v1", "0"));
      const page = await ctx.newPage();
      await page.goto(live("&surface=side"));
      await page.waitForSelector('[data-role="ext-open"]');
      await settle(page);
      assert.strictEqual(await wsCount(page), 1, "side panel connects regardless of page pref");
      await ctx.close();
    }
  } finally {
    await browser.close();
  }
  console.log("test_room_chat_lazy: OK");
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});

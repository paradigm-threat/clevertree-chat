/**
 * Room menu drawer: Simple vs collapsed Advanced, nick change bound to the
 * composer nick input, affirm opt-out switch. Runs live.html in headless
 * Chromium (network blocked); skips when Chromium is unavailable (not in CI).
 */
const assert = require("assert");
const path = require("path");
const fs = require("fs");

const roomJs = fs.readFileSync(path.join(__dirname, "../fronts/room/clevertree-room.js"), "utf8");
// Static guards (always run).
assert.ok(/data-role="advanced-toggle"/.test(roomJs), "Advanced disclosure present");
assert.ok(/aria-controls="ct-room-advanced"/.test(roomJs), "disclosure has aria-controls");
assert.ok(/data-role="menu-nick-input"/.test(roomJs), "Simple 'Change name' field present");
assert.ok(/role="switch"/.test(roomJs), "affirm opt-out is a role=switch");
assert.ok(/clevertree\.affirm\.disabled\.v1/.test(roomJs), "drawer uses the global opt-out key");
for (const role of [
  "passkey-register",
  "passkey-login",
  "nick-passphrase",
  "nick-passphrase-set",
  "nick-passphrase-reclaim",
  "coalesce-mode",
  "coalesce-gap",
  "orient-left",
  "orient-right",
  "identity-section",
  "coalesce-section",
  "watch-section",
  "watch-lan-switch",
  "watch-notify-switch",
  "watch-auto-switch",
  "identity-nick",
  "identity-status",
  "layout-switch",
  "theme-toggle",
]) {
  assert.ok(roomJs.includes('data-role="' + role + '"'), "data-role hook kept: " + role);
}
// Advanced panel markup must wrap identity security / posts / orientation.
const advStart = roomJs.indexOf('data-role="advanced-panel"');
for (const role of ["passkey-register", "coalesce-mode", "orient-left", "nick-passphrase-set"]) {
  assert.ok(roomJs.indexOf('data-role="' + role + '"') > advStart, role + " lives inside Advanced");
}
/* Nick fields live in the Simple menu (before Advanced). Layout/theme live
 * in room-chrome (after the menu markup in the HTML string) — still not
 * inside Advanced. */
for (const role of ["identity-nick", "menu-nick-input"]) {
  assert.ok(
    roomJs.indexOf('data-role="' + role + '"') < advStart,
    role + " stays in Simple"
  );
}
for (const role of ["layout-switch", "theme-toggle"]) {
  const idx = roomJs.indexOf('data-role="' + role + '"');
  assert.ok(idx >= 0, role + " present");
  assert.ok(
    idx < advStart ||
      roomJs.indexOf('data-role="room-chrome"') < idx,
    role + " is outside Advanced (Simple menu or room chrome)"
  );
}

async function main() {
  let chromium;
  try {
    chromium = require("playwright").chromium;
  } catch (e) {
    console.log("test_room_menu_advanced: SKIP browser part (playwright missing)");
    return;
  }
  let browser;
  try {
    browser = await chromium.launch();
  } catch (e) {
    if (process.env.CI) throw e;
    console.log("test_room_menu_advanced: SKIP browser part (chromium unavailable)");
    return;
  }
  try {
    const ctx = await browser.newContext({ viewport: { width: 1100, height: 800 }, reducedMotion: "reduce" });
    const page = await ctx.newPage();
    await page.route(/^https?:/, (r) => r.abort());
    const live =
      "file://" +
      path.resolve(__dirname, "../fronts/room/live.html") +
      "?channel=" +
      encodeURIComponent("#web") +
      "&api=" +
      encodeURIComponent("http://127.0.0.1:1") +
      "&title=Clevertree";
    await page.goto(live);
    await page.waitForSelector('[data-role="send"]', { state: "visible", timeout: 15000 });
    const R = (role) => page.locator('[data-role="' + role + '"]');
    const ADV_ROLES = [
      "affirm-disabled-switch",
      "passkey-register",
      "passkey-login",
      "nick-passphrase",
      "nick-passphrase-set",
      "nick-passphrase-reclaim",
      "coalesce-mode",
      "coalesce-gap",
      "orient-left",
      "orient-right",
    ];

    async function openDrawer() {
      await R("menu-fab").click();
      await R("menu-drawer").waitFor({ state: "visible" });
    }
    async function closeDrawer() {
      await R("menu-close").click();
      await R("menu-drawer").waitFor({ state: "hidden" });
    }

    await openDrawer();
    // Simple controls visible; Advanced collapsed.
    for (const r of ["layout-switch", "theme-toggle", "conn", "identity-nick", "menu-nick-input"]) {
      assert.ok(await R(r).isVisible(), r + " visible in Simple");
    }
    assert.strictEqual(await R("advanced-toggle").getAttribute("aria-expanded"), "false");
    assert.strictEqual(await R("advanced-toggle").getAttribute("aria-controls"), "ct-room-advanced");
    assert.ok(await R("advanced-panel").evaluate((n) => n.hidden), "panel hidden");
    for (const r of ADV_ROLES) assert.ok(!(await R(r).isVisible()), r + " not visible while collapsed");

    // Advanced controls are not reachable by Tab while collapsed.
    await R("advanced-toggle").focus();
    for (let i = 0; i < 6; i++) {
      await page.keyboard.press("Tab");
      const inAdv = await page.evaluate(() => !!document.activeElement.closest('[data-role="advanced-panel"]'));
      assert.ok(!inAdv, "Tab never enters collapsed Advanced");
    }

    // Keyboard: Enter expands, Space collapses (D-pad Select acts as Enter).
    await R("advanced-toggle").focus();
    await page.keyboard.press("Enter");
    assert.strictEqual(await R("advanced-toggle").getAttribute("aria-expanded"), "true");
    for (const r of ADV_ROLES) assert.ok(await R(r).isVisible(), r + " visible when expanded");
    await page.keyboard.press("Space");
    assert.strictEqual(await R("advanced-toggle").getAttribute("aria-expanded"), "false");
    await R("advanced-toggle").click();
    assert.strictEqual(await R("advanced-toggle").getAttribute("aria-expanded"), "true");

    // Affirm opt-out switch writes/removes the global key.
    const sw = R("affirm-disabled-switch");
    assert.strictEqual(await sw.getAttribute("role"), "switch");
    assert.strictEqual(await sw.getAttribute("aria-checked"), "false");
    assert.strictEqual(await page.evaluate(() => localStorage.getItem("clevertree.affirm.disabled.v1")), null);
    await sw.click();
    assert.strictEqual(await sw.getAttribute("aria-checked"), "true");
    assert.strictEqual(await page.evaluate(() => localStorage.getItem("clevertree.affirm.disabled.v1")), "1");
    await sw.click();
    assert.strictEqual(await sw.getAttribute("aria-checked"), "false");
    assert.strictEqual(await page.evaluate(() => localStorage.getItem("clevertree.affirm.disabled.v1")), null);
    // External change (other tab / TV confirm) is reflected while open.
    await page.evaluate(() => {
      localStorage.setItem("clevertree.affirm.disabled.v1", "1");
      window.dispatchEvent(new CustomEvent("ct-affirm-change"));
    });
    assert.strictEqual(await sw.getAttribute("aria-checked"), "true");
    await page.evaluate(() => {
      localStorage.removeItem("clevertree.affirm.disabled.v1");
      window.dispatchEvent(new CustomEvent("ct-affirm-change"));
    });

    // Advanced closes every time the drawer opens (not persisted).
    await closeDrawer();
    await openDrawer();
    assert.strictEqual(await R("advanced-toggle").getAttribute("aria-expanded"), "false");
    assert.ok(!(await R("passkey-register").isVisible()));
    assert.strictEqual(await page.evaluate(() => Object.keys(localStorage).filter((k) => /advanced/i.test(k)).length), 0);

    // Nick change in Simple updates the composer nick + storage + identity display.
    const menuNick = R("menu-nick-input");
    await menuNick.fill("Zed");
    await page.keyboard.press("Enter");
    assert.strictEqual(await R("nick-input").inputValue(), "Zed");
    assert.strictEqual(await page.evaluate(() => localStorage.getItem("clevertree.nick")), "Zed");
    assert.strictEqual((await R("identity-nick").innerText()).trim(), "Zed");
    // Composer edit reflects back into the drawer field.
    await closeDrawer();
    await R("nick-input").fill("Quill");
    await R("nick-input").press("Enter");
    await openDrawer();
    assert.strictEqual(await menuNick.inputValue(), "Quill");
    assert.strictEqual((await R("identity-nick").innerText()).trim(), "Quill");

    // Existing Advanced hooks still work once expanded (coalesce, orientation).
    await R("advanced-toggle").click();
    await R("coalesce-mode").selectOption("combined");
    assert.strictEqual(await R("coalesce-mode").inputValue(), "combined");
    await R("orient-right").click();
    assert.strictEqual(await R("orient-right").getAttribute("aria-pressed"), "true");
    await R("orient-left").click();

    console.log("test_room_menu_advanced (browser) OK");
  } finally {
    await browser.close();
  }
}

main().then(
  () => console.log("test_room_menu_advanced OK"),
  (e) => {
    console.error(e);
    process.exit(1);
  }
);

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import path from "node:path";

/**
 * ADA contrast for the IRC room shell (composer Send, channel switcher, etc.).
 * The board a11y suite only covers [data-clevertree-board]; this covers .room.
 */

function liveUrl(theme: "light" | "dark") {
  const livePath = path.resolve("fronts/room/live.html");
  const api = process.env.PLAYWRIGHT_TEST_BASE_URL || "http://127.0.0.1:8790";
  return (
    `file://${livePath}?channel=${encodeURIComponent("#web")}` +
    `&api=${encodeURIComponent(api)}` +
    `&title=${encodeURIComponent("Clevertree")}` +
    `&theme=${theme}`
  );
}

async function openRoom(page: Page, theme: "light" | "dark") {
  await page.emulateMedia({ colorScheme: theme });
  await page.addInitScript((t) => {
    try {
      localStorage.setItem(
        "clevertree.room.theme",
        t === "dark" ? "dark" : "light"
      );
    } catch (_) {}
  }, theme);
  await page.goto(liveUrl(theme));
  const room = page.locator(".room, .ct-room").first();
  await expect(room).toBeVisible({ timeout: 15_000 });
  await expect(page.locator('[data-role="send"]')).toBeVisible({
    timeout: 15_000,
  });
  if (theme === "dark") {
    await page.evaluate(() => {
      const el = document.querySelector(".room, .ct-room");
      if (el) {
        el.setAttribute("data-theme", "dark");
        el.setAttribute("data-theme-pref", "dark");
      }
    });
  }
  return room;
}

async function expectRoomContrastOk(
  page: Page,
  label: string,
  scope = ".room, .ct-room"
) {
  const results = await new AxeBuilder({ page })
    .include(scope)
    .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
    .analyze();

  const blocking = results.violations.filter(
    (v) =>
      v.id === "color-contrast" ||
      v.impact === "serious" ||
      v.impact === "critical"
  );

  if (blocking.length) {
    const detail = blocking
      .map((v) => {
        const nodes = (v.nodes || [])
          .slice(0, 8)
          .map(
            (n) =>
              `  - ${n.target.join(" ")} :: ${(n.failureSummary || "").split("\n")[0]}`
          )
          .join("\n");
        return `${v.id} (${v.impact}): ${v.help}\n${nodes}`;
      })
      .join("\n\n");
    expect(blocking, `${label}\n${detail}`).toEqual([]);
  }
}

async function expectSendDarkOnLight(page: Page, label: string) {
  const sample = await page.locator('[data-role="send"]').evaluate((btn) => {
    const cs = getComputedStyle(btn);
    const parse = (c: string) => {
      const m = c.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/i);
      if (!m) return null;
      return [Number(m[1]), Number(m[2]), Number(m[3])];
    };
    const fg = parse(cs.color);
    const bg = parse(cs.backgroundColor);
    const lum = (rgb: number[]) => {
      const lin = rgb.map((v) => {
        const c = v / 255;
        return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
      });
      return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2];
    };
    if (!fg || !bg) return { ok: false, reason: "unparsed", fg: cs.color, bg: cs.backgroundColor };
    const Lfg = lum(fg);
    const Lbg = lum(bg);
    const ratio =
      (Math.max(Lfg, Lbg) + 0.05) / (Math.min(Lfg, Lbg) + 0.05);
    return {
      ok: ratio >= 4.5 && Lfg < Lbg,
      ratio,
      darkOnLight: Lfg < Lbg,
      fg: cs.color,
      bg: cs.backgroundColor,
    };
  });
  expect(
    sample.ok,
    `${label}: Send must be dark-on-light with ≥4.5:1 (got ${JSON.stringify(sample)})`
  ).toBeTruthy();
}

test.describe("room a11y contrast", () => {
  test("live room meets WCAG AA contrast (light)", async ({ page }) => {
    await openRoom(page, "light");
    await expectSendDarkOnLight(page, "light send");
    await expectRoomContrastOk(page, "light room");
  });

  test("live room meets WCAG AA contrast (dark)", async ({ page }) => {
    await openRoom(page, "dark");
    await expectSendDarkOnLight(page, "dark send");
    await expectRoomContrastOk(page, "dark room");
  });

  for (const theme of ["light", "dark"] as const) {
    test(`menu drawer + Advanced meets WCAG AA (${theme})`, async ({ page }) => {
      await openRoom(page, theme);
      await page.locator('[data-role="menu-fab"]').click();
      await expect(page.locator('[data-role="menu-drawer"]')).toBeVisible();
      const toggle = page.locator('[data-role="advanced-toggle"]');
      await expect(toggle).toHaveAttribute("aria-expanded", "false");
      await expectRoomContrastOk(page, `${theme} drawer (Advanced collapsed)`, ".menu-drawer");
      await toggle.click();
      await expect(toggle).toHaveAttribute("aria-expanded", "true");
      await expect(page.locator('[data-role="affirm-disabled-switch"]')).toBeVisible();
      await expectRoomContrastOk(page, `${theme} drawer (Advanced expanded)`, ".menu-drawer");
    });
  }

  for (const theme of ["light", "dark"] as const) {
    test(`Translate button meets WCAG AA (${theme})`, async ({ page }) => {
      const roomDir = path.resolve("fronts/room");
      const msgs = [
        {
          id: "msg-he-a11y",
          nick: "dana",
          text: "איך מארגנים חיפוש שכונתי אחרי חתול שנעלם?",
          time: "12:00",
        },
      ];
      const html =
        "<!doctype html><html><head><meta charset=\"utf-8\">" +
        `<link rel="stylesheet" href="file://${roomDir}/tokens.css">` +
        `<link rel="stylesheet" href="file://${roomDir}/clevertree-room.css">` +
        "</head><body>" +
        '<div id="host" style="height:640px;max-width:420px"></div>' +
        `<script src="file://${roomDir}/i18n.js"></script>` +
        `<script src="file://${roomDir}/clevertree-room.js"></script>` +
        "<script>localStorage.setItem('clevertree.room.lang','en');" +
        `localStorage.setItem('clevertree.room.theme','${theme}');` +
        "window.__room=CleverTreeRoom.mount(document.getElementById('host'),{" +
        "mode:'embed',channel:'#il-general',lang:'en',defaultLang:'he'," +
        "apiBase:'http://127.0.0.1:1',mirrors:[],seedMessages:" +
        JSON.stringify(msgs) +
        "});</script></body></html>";
      const file = path.join(
        require("node:os").tmpdir(),
        `ct-a11y-trans-${theme}-${process.pid}.html`
      );
      require("node:fs").writeFileSync(file, html);
      await page.route(/^https?:/, (route) => route.abort());
      await page.emulateMedia({ colorScheme: theme });
      await page.goto("file://" + file);
      const room = page.locator(".room, .ct-room").first();
      await expect(room).toBeVisible({ timeout: 15_000 });
      if (theme === "dark") {
        await page.evaluate(() => {
          const el = document.querySelector(".room, .ct-room");
          if (el) {
            el.setAttribute("data-theme", "dark");
            el.setAttribute("data-theme-pref", "dark");
          }
        });
      }
      const btn = page.locator('[data-role="trans-request"]').first();
      await expect(btn).toBeVisible();
      const sample = await btn.evaluate((el) => {
        const cs = getComputedStyle(el);
        const parse = (c: string) => {
          const m = c.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/i);
          if (!m) return null;
          return [Number(m[1]), Number(m[2]), Number(m[3])];
        };
        const fg = parse(cs.color);
        const bg = parse(cs.backgroundColor);
        const lum = (rgb: number[]) => {
          const lin = rgb.map((v) => {
            const c = v / 255;
            return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
          });
          return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2];
        };
        if (!fg || !bg) return { ok: false, fg: cs.color, bg: cs.backgroundColor };
        const Lfg = lum(fg);
        const Lbg = lum(bg);
        const ratio =
          (Math.max(Lfg, Lbg) + 0.05) / (Math.min(Lfg, Lbg) + 0.05);
        // Light = white-on-green; dark = dark-ink-on-mint. Either pair is fine if AA.
        return { ok: ratio >= 4.5, ratio, fg: cs.color, bg: cs.backgroundColor };
      });
      expect(
        sample.ok,
        `${theme} Translate must meet WCAG AA ≥4.5:1 (got ${JSON.stringify(sample)})`
      ).toBeTruthy();
      await expectRoomContrastOk(
        page,
        `${theme} Translate button`,
        '[data-role="trans-request"]'
      );
      try {
        require("node:fs").unlinkSync(file);
      } catch {
        /* ignore */
      }
    });
  }

  for (const theme of ["light", "dark"] as const) {
    test(`ct-mail / ct-health MCP widgets meet WCAG AA (${theme})`, async ({ page }) => {
      await openRoom(page, theme);
      await page.addScriptTag({
        path: path.resolve("fronts/room/ct-builtins.js"),
      });
      await page.evaluate(() => {
        const host = document.querySelector(".room .si-pane, .room [data-role='si-pane'], .room") ||
          document.querySelector(".room, .ct-room");
        if (!host) throw new Error("room host missing");
        const wrap = document.createElement("div");
        wrap.setAttribute("data-role", "mcp-a11y-fixture");
        wrap.innerHTML =
          '<ct-health><div class="ct-mcp-card">' +
          "<h3>Mesh health</h3>" +
          '<p class="ct-mcp-meta">node=pub1 · lag=0s</p>' +
          '<pre class="ct-mcp-body">ok: fleet_snapshot</pre>' +
          '<p class="ct-mcp-err">Sample error for contrast</p>' +
          '<div class="ct-mcp-actions">' +
          "<button type=\"button\">Refresh</button>" +
          '<button type="button" class="primary">Resync</button>' +
          "</div></div></ct-health>" +
          '<ct-mail><div class="ct-mcp-card">' +
          "<h3>Inbox</h3>" +
          '<p class="ct-mcp-meta">2 unread</p>' +
          '<p class="ct-mcp-err">Unlock Identity to load mail</p>' +
          '<ul class="ct-mcp-list">' +
          '<li class="ct-mcp-unread"><span class="subj">Hello</span> ' +
          '<span class="from">ops@clevertree.chat</span></li>' +
          "<li><span class=\"subj\">Status</span> " +
          '<span class="from">noreply@example.com</span></li>' +
          "</ul>" +
          '<pre class="ct-mcp-body">Body preview for contrast.</pre>' +
          '<div class="ct-mcp-actions">' +
          "<button type=\"button\">Refresh</button>" +
          "<button type=\"button\">Mark all read</button>" +
          '<button type="button" class="primary">Open</button>' +
          "</div></div></ct-mail>";
        host.appendChild(wrap);
      });
      await expect(page.locator(".ct-mcp-card").first()).toBeVisible();
      await expect(page.locator(".ct-mcp-actions button").first()).toBeVisible();
      await expectRoomContrastOk(
        page,
        `${theme} MCP SI widgets`,
        '[data-role="mcp-a11y-fixture"]'
      );
      // Explicit dark-on-light (or AA) check for action chips.
      const sample = await page.locator(".ct-mcp-actions button").first().evaluate((btn) => {
        const cs = getComputedStyle(btn);
        const parse = (c: string) => {
          const m = c.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/i);
          if (!m) return null;
          return [Number(m[1]), Number(m[2]), Number(m[3])];
        };
        const fg = parse(cs.color);
        const bg = parse(cs.backgroundColor);
        const lum = (rgb: number[]) => {
          const lin = rgb.map((v) => {
            const c = v / 255;
            return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
          });
          return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2];
        };
        if (!fg || !bg) return { ok: false, fg: cs.color, bg: cs.backgroundColor };
        const Lfg = lum(fg);
        const Lbg = lum(bg);
        const ratio =
          (Math.max(Lfg, Lbg) + 0.05) / (Math.min(Lfg, Lbg) + 0.05);
        return { ok: ratio >= 4.5, ratio, fg: cs.color, bg: cs.backgroundColor };
      });
      expect(
        sample.ok,
        `${theme} MCP action button must meet WCAG AA ≥4.5:1 (got ${JSON.stringify(sample)})`
      ).toBeTruthy();
    });
  }

  for (const theme of ["light", "dark"] as const) {
    test(`full screen button contrast, focus ring, keyboard (${theme})`, async ({ page }) => {
      await openRoom(page, theme);
      const btn = page.locator('[data-role="chrome-fullscreen"]');
      await expect(btn).toBeVisible();
      await expect(btn).toHaveAttribute("aria-label", "Enter full screen");
      await expect(btn).toHaveAttribute("aria-pressed", "false");
      await expectRoomContrastOk(page, `${theme} full screen (off)`, '[data-role="dock-tools"]');
      // Visible focus ring when keyboard-focused.
      await btn.focus();
      await page.keyboard.press("Shift+Tab");
      await page.keyboard.press("Tab");
      const ring = await btn.evaluate((n) => {
        const cs = getComputedStyle(n);
        return { w: parseFloat(cs.outlineWidth), style: cs.outlineStyle };
      });
      expect(ring.style).not.toBe("none");
      expect(ring.w).toBeGreaterThanOrEqual(2);
      await page.keyboard.press("Enter");
      await expect(btn).toHaveAttribute("aria-pressed", "true");
      await expect(btn).toHaveAttribute("aria-label", "Exit full screen");
      await expectRoomContrastOk(page, `${theme} full screen (on)`, ".room, .ct-room");
      await page.keyboard.press("Space");
      await expect(btn).toHaveAttribute("aria-pressed", "false");
    });
  }
});

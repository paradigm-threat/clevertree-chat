import { expect, test, type Page } from "@playwright/test";
import path from "node:path";

/**
 * Regression: focus/click on the draft must expand the composer and keep it
 * expanded. Chrome height animation reflows .history; that scroll must not
 * immediately collapseChrome() (open→close flicker).
 */

function liveUrl() {
  const livePath = path.resolve("fronts/room/live.html");
  const api = process.env.PLAYWRIGHT_TEST_BASE_URL || "http://127.0.0.1:8790";
  return (
    `file://${livePath}?channel=${encodeURIComponent("#web")}` +
    `&api=${encodeURIComponent(api)}` +
    `&title=${encodeURIComponent("Composer chrome")}`
  );
}

async function openRoom(page: Page) {
  await page.setViewportSize({ width: 390, height: 720 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  // Simple Max defaults to chat-only layout; chrome regressions need SI visible.
  await page.addInitScript(() => {
    try {
      localStorage.setItem("clevertree.room.layoutMode", "split");
    } catch (_) {}
  });
  await page.goto(liveUrl());
  const room = page.locator(".room, .ct-room").first();
  await expect(room).toBeVisible({ timeout: 15_000 });
  await expect(page.locator('[data-role="draft"]')).toBeVisible({
    timeout: 15_000,
  });
  const si = page.locator('[data-role="si"]');
  if (!(await si.evaluate((el) => el.classList.contains("si-expanded")))) {
    await page.locator('[data-role="layout-switch"]').click();
    await page.locator('[data-role="layout-menu"] [data-layout="split"]').click();
  }
  await expect(si).toHaveClass(/si-expanded/, { timeout: 10_000 });
  // Tall scrollable history so expand reflow actually clamps scrollTop.
  await page.evaluate(() => {
    const stream = document.querySelector('[data-role="stream"]');
    const history = document.querySelector('[data-role="history"]');
    if (!stream || !history) return;
    stream.innerHTML = "";
    for (let i = 0; i < 50; i++) {
      const row = document.createElement("div");
      row.className = "msg";
      row.style.minHeight = "52px";
      row.style.padding = "8px";
      row.textContent = `pad message ${i} — enough height to scroll`;
      stream.appendChild(row);
    }
    history.scrollTop = history.scrollHeight;
  });
  return room;
}

async function composerExpanded(page: Page) {
  return page.locator('[data-role="composer"]').evaluate((el) => ({
    expanded: el.classList.contains("composer-expanded"),
    collapsed: el.classList.contains("composer-collapsed"),
    data: el.getAttribute("data-expanded"),
  }));
}

test.describe("room composer chrome", () => {
  test("focus/click draft expands and stays expanded (no open→close flicker)", async ({
    page,
  }) => {
    await openRoom(page);
    const composer = page.locator('[data-role="composer"]');
    const draft = page.locator('[data-role="draft"]');

    await expect(composer).toHaveClass(/composer-expanded/);
    await expect(page.locator('[data-role="si"]')).toHaveClass(/si-expanded/);

    const flicker = await page.evaluate(async () => {
      const el = document.querySelector('[data-role="composer"]');
      const ta = document.querySelector(
        '[data-role="draft"]'
      ) as HTMLTextAreaElement | null;
      if (!el || !ta) return { error: "missing nodes", samples: [] as string[] };
      const samples: string[] = [];
      const iv = window.setInterval(() => {
        samples.push(el.getAttribute("data-expanded") || "missing");
      }, 16);
      ta.focus();
      ta.click();
      await new Promise((r) => setTimeout(r, 650));
      window.clearInterval(iv);
      samples.push(el.getAttribute("data-expanded") || "missing");
      const firstTrue = samples.indexOf("true");
      const flippedBack =
        firstTrue >= 0 && samples.slice(firstTrue).includes("false");
      return {
        samples,
        flippedBack,
        final: el.getAttribute("data-expanded"),
        focused: document.activeElement === ta,
      };
    });

    expect(flicker, JSON.stringify(flicker)).toMatchObject({
      flippedBack: false,
      final: "true",
      focused: true,
    });
    await expect(composer).toHaveClass(/composer-expanded/);
    await expect(draft).toBeFocused();
  });

  test("typing and history clicks keep composer and SI open", async ({
    page,
  }) => {
    await openRoom(page);
    const composer = page.locator('[data-role="composer"]');
    const draft = page.locator('[data-role="draft"]');
    const history = page.locator('[data-role="history"]');
    const si = page.locator('[data-role="si"]');

    await expect(si).toHaveClass(/si-expanded/);
    await expect(composer).toHaveClass(/composer-expanded/);

    await history.click({ position: { x: 24, y: 40 } });
    await expect(si).toHaveClass(/si-expanded/);
    await expect(composer).toHaveClass(/composer-expanded/);

    await draft.click();
    await draft.type("hello from chrome regression", { delay: 15 });
    await page.waitForTimeout(350);
    expect(await composerExpanded(page)).toMatchObject({
      expanded: true,
      data: "true",
    });
    await expect(draft).toBeFocused();
    await expect(si).toHaveClass(/si-expanded/);

    await history.click({ position: { x: 24, y: 40 } });
    await expect(composer).toHaveClass(/composer-expanded/);
    await expect(si).toHaveClass(/si-expanded/);
    // Browse panes when SI markdown loads; otherwise ai-body (incl. the no-repo notice).
    await expect(
      page
        .locator('[data-role="si-panes"]:visible, [data-role="ai-body"]:visible')
        .first()
    ).toBeVisible();
  });

  test("composebox click expands and remains expanded after delay", async ({
    page,
  }) => {
    await openRoom(page);
    const composer = page.locator('[data-role="composer"]');
    const box = page.locator('[data-role="composebox"]');
    const history = page.locator('[data-role="history"]');

    await history.click({ position: { x: 24, y: 40 } });
    await expect(composer).toHaveClass(/composer-expanded/);
    await expect(page.locator('[data-role="si"]')).toHaveClass(/si-expanded/);

    await box.click();
    await expect(composer).toHaveClass(/composer-expanded/);
    await page.waitForTimeout(700);
    expect(await composerExpanded(page)).toMatchObject({
      expanded: true,
      data: "true",
    });
  });

  test("landscape: columns fill height; menu FAB in outer corner", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1100, height: 640 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.addInitScript(() => {
      try {
        localStorage.setItem("clevertree.room.layoutMode", "split");
      } catch (_) {}
    });
    await page.goto(liveUrl());
    const room = page.locator(".room, .ct-room").first();
    await expect(room).toBeVisible({ timeout: 15_000 });
    await expect(room).toHaveAttribute("data-chrome", "row");
    const si = page.locator('[data-role="si"]');
    if (!(await si.evaluate((el) => el.classList.contains("si-expanded")))) {
      await page.locator('[data-role="layout-switch"]').click();
      await page.locator('[data-role="layout-menu"] [data-layout="split"]').click();
    }
    await expect(si).toHaveClass(/si-expanded/, { timeout: 10_000 });
    const history = page.locator('[data-role="history"]');
    await history.click({ position: { x: 40, y: 40 } });
    /* Landscape/desktop keeps the composer expanded when the draft blurs. */
    await expect
      .poll(async () => (await composerExpanded(page)).expanded)
      .toBe(true);

    async function measure(orient: "left" | "right") {
      return page.evaluate((o) => {
        const roomEl = document.querySelector(".room") as HTMLElement | null;
        if (roomEl) roomEl.setAttribute("data-orient", o);
        const body = document.querySelector(".room .body") as HTMLElement | null;
        const si = document.querySelector(
          '[data-role="si"]'
        ) as HTMLElement | null;
        const chat = document.querySelector(".room .chat") as HTMLElement | null;
        const composer = document.querySelector(
          '[data-role="composer"]'
        ) as HTMLElement | null;
        const fab = document.querySelector(
          '[data-role="menu-fab"]'
        ) as HTMLElement | null;
        const tabs = document.querySelector(
          '[data-role="si-tabs"]'
        ) as HTMLElement | null;
        const logHead = document.querySelector(
          '[data-role="chat-log-head"]'
        ) as HTMLElement | null;
        const channelSwitch = document.querySelector(
          '[data-role="channel-switch"]'
        ) as HTMLElement | null;
        const gSi = document.querySelector(
          '[data-role="gutter-si"]'
        ) as HTMLElement | null;
        if (!body || !si || !chat || !composer || !fab || !tabs || !logHead) {
          return null;
        }
        const cs = getComputedStyle(body);
        const contentH =
          body.clientHeight -
          parseFloat(cs.paddingTop) -
          parseFloat(cs.paddingBottom);
        const fabR = fab.getBoundingClientRect();
        const tabsR = tabs.getBoundingClientRect();
        const headEl = document.querySelector(
          '[data-role="si-head"]'
        ) as HTMLElement | null;
        const headR = (headEl || si).getBoundingClientRect();
        const bodyW = body.clientWidth;
        return {
          contentH,
          si: si.getBoundingClientRect().height,
          /* Log + composer share the chat stack; the stack is the full-height column. */
          chat: (
            (chat.closest('[data-role="chat-stack"]') as HTMLElement | null) || chat
          ).getBoundingClientRect().height,
          composer: composer.getBoundingClientRect().height,
          siW: si.getBoundingClientRect().width,
          coW: composer.getBoundingClientRect().width,
          bodyW,
          siCollapsed: si.classList.contains("si-collapsed"),
          composerCollapsed: composer.classList.contains("composer-collapsed"),
          /* Outer corner: FAB hugs the rail head edge on its side (tabs may be hidden). */
          fabLeftOfTabs:
            fabR.left - headR.left < headR.right - fabR.right,
          fabRightOfTabs:
            headR.right - fabR.right < fabR.left - headR.left,
          hasChannelSwitch: !!channelSwitch,
          gutterVisible: !!(gSi && !gSi.hidden),
          orient: o,
        };
      }, orient);
    }

    for (const orient of ["left", "right"] as const) {
      const m = await measure(orient);
      expect(m, orient).toBeTruthy();
      /* Landscape/desktop: SI column stays open (resizable); never collapses. */
      expect(m!.siCollapsed).toBe(false);
      /* Landscape/desktop: composer stays expanded after history blur. */
      expect(m!.composerCollapsed).toBe(false);
      expect(m!.gutterVisible).toBe(true);
      expect(m!.hasChannelSwitch).toBe(true);
      /* Full-height columns: SI and the chat stack (composer sits inside the stack). */
      for (const key of ["si", "chat"] as const) {
        expect(
          Math.abs(m![key] - m!.contentH),
          `${orient} ${key} ${m![key]} vs content ${m!.contentH}`
        ).toBeLessThanOrEqual(2);
      }
      expect(m!.composer, `${orient} composer fits in chat stack`).toBeLessThan(
        m!.chat
      );
      /* Row chrome: SI defaults to ~60% (max 72%); chat stack takes the rest. */
      expect(m!.siW / m!.bodyW).toBeGreaterThan(0.5);
      expect(m!.siW / m!.bodyW).toBeLessThan(0.72);
      expect(m!.coW / m!.bodyW).toBeGreaterThan(0.22);
      expect(m!.coW / m!.bodyW).toBeLessThan(0.5);
      // Menu FAB lives in room-chrome (not SI head) after Simple Max chrome.
      const fabInChrome = await page.evaluate((o) => {
        const roomEl = document.querySelector(".room") as HTMLElement | null;
        if (roomEl) roomEl.setAttribute("data-orient", o);
        const fab = document.querySelector('[data-role="menu-fab"]');
        const chrome = document.querySelector('[data-role="room-chrome"]');
        if (!fab || !chrome) return false;
        const f = fab.getBoundingClientRect();
        const c = chrome.getBoundingClientRect();
        const cx = f.left + f.width / 2;
        const cy = f.top + f.height / 2;
        return cx >= c.left - 2 && cx <= c.right + 2 && cy >= c.top - 2 && cy <= c.bottom + 2;
      }, orient);
      expect(fabInChrome, `${orient}: menu FAB in room chrome`).toBe(true);
    }
  });

  test("row gutter resizes SI width and persists", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1200, height: 700 });
    await page.goto(liveUrl());
    const room = page.locator(".room, .ct-room").first();
    await expect(room).toHaveAttribute("data-chrome", "row");
    /* Ensure split layout so SI gutter is between SI and chat-stack. */
    await page.evaluate(() => {
      try {
        localStorage.setItem("clevertree.room.layoutMode", "split");
        localStorage.removeItem("clevertree.room.panelWidths");
      } catch (_) {}
      const el = document.querySelector(".room") as HTMLElement | null;
      if (el) el.setAttribute("data-layout", "split");
      const body = document.querySelector(".room .body") as HTMLElement | null;
      if (body) body.setAttribute("data-layout", "split");
      const si = document.querySelector('[data-role="si"]') as HTMLElement | null;
      if (si) {
        si.classList.add("si-expanded");
        si.classList.remove("si-collapsed");
        si.setAttribute("data-expanded", "true");
      }
    });
    await page.reload();
    await expect(room).toHaveAttribute("data-chrome", "row");
    await page.evaluate(() => {
      try {
        localStorage.setItem("clevertree.room.layoutMode", "split");
      } catch (_) {}
      const el = document.querySelector(".room") as HTMLElement | null;
      if (el) el.setAttribute("data-layout", "split");
      const body = document.querySelector(".room .body") as HTMLElement | null;
      if (body) body.setAttribute("data-layout", "split");
      const si = document.querySelector('[data-role="si"]') as HTMLElement | null;
      if (si) {
        si.classList.add("si-expanded");
        si.classList.remove("si-collapsed");
        si.setAttribute("data-expanded", "true");
      }
    });
    const gutter = page.locator('[data-role="gutter-si"]');
    await expect(gutter).not.toHaveAttribute("hidden", "");
    await expect
      .poll(async () => {
        const box = await gutter.boundingBox();
        return box && box.width > 0 && box.height > 0;
      })
      .toBe(true);

    const before = await page.evaluate(() => {
      const si = document.querySelector('[data-role="si"]') as HTMLElement;
      return si.getBoundingClientRect().width;
    });

    const box = await gutter.boundingBox();
    expect(box).toBeTruthy();
    await page.mouse.move(box!.x + box!.width / 2, box!.y + box!.height / 2);
    await page.mouse.down();
    await page.mouse.move(box!.x + 80, box!.y + box!.height / 2, { steps: 8 });
    await page.mouse.up();

    const after = await page.evaluate(() => {
      const si = document.querySelector('[data-role="si"]') as HTMLElement;
      const roomEl = document.querySelector(".room") as HTMLElement;
      let stored: { si?: number; co?: number } | null = null;
      try {
        stored = JSON.parse(
          localStorage.getItem("clevertree.room.panelWidths") || "null"
        );
      } catch (_) {}
      return {
        w: si.getBoundingClientRect().width,
        var: getComputedStyle(roomEl).getPropertyValue("--ct-si-w").trim(),
        stored,
      };
    });
    expect(after.w).toBeGreaterThan(before + 20);
    expect(after.var).toMatch(/%$/);
    expect(after.stored?.si).toBeGreaterThan(60);
  });

  test("phone landscape: ~60/40 SI + chat-stack, resizable, remembered", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 844, height: 390 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto(liveUrl());
    await page.evaluate(() => {
      try {
        localStorage.removeItem("clevertree.room.panelWidths");
        localStorage.setItem("clevertree.room.layoutMode", "split");
      } catch (_) {}
    });
    await page.reload();
    const room = page.locator(".room, .ct-room").first();
    await expect(room).toHaveAttribute("data-chrome", "row", { timeout: 15_000 });

    const defaults = await page.evaluate(() => {
      const roomEl = document.querySelector(".room") as HTMLElement;
      const si = document.querySelector('[data-role="si"]') as HTMLElement;
      const stack = document.querySelector(
        '[data-role="chat-stack"]'
      ) as HTMLElement;
      const chat = document.querySelector('[data-role="chat"]') as HTMLElement;
      const co = document.querySelector(
        '[data-role="composer"]'
      ) as HTMLElement;
      const body = document.querySelector(".room .body") as HTMLElement;
      const siBox = si.getBoundingClientRect();
      const stackBox = stack.getBoundingClientRect();
      const chatBox = chat.getBoundingClientRect();
      const coBox = co.getBoundingClientRect();
      return {
        siVar: getComputedStyle(roomEl).getPropertyValue("--ct-si-w").trim(),
        coVar: getComputedStyle(roomEl).getPropertyValue("--ct-co-w").trim(),
        siPct: siBox.width / body.clientWidth,
        stackPct: stackBox.width / body.clientWidth,
        stackedVertically: Math.abs(chatBox.left - coBox.left) < 8 && coBox.top >= chatBox.bottom - 2,
      };
    });
    expect(defaults.siVar).toBe("60%");
    expect(defaults.coVar).toBe("");
    expect(defaults.siPct).toBeGreaterThan(0.5);
    expect(defaults.siPct).toBeLessThan(0.72);
    expect(defaults.stackPct).toBeGreaterThan(0.25);
    expect(defaults.stackPct).toBeLessThan(0.5);
    expect(defaults.stackedVertically).toBe(true);

    await page.evaluate(() => {
      const si = document.querySelector('[data-role="si"]') as HTMLElement | null;
      if (si) {
        si.classList.add("si-expanded");
        si.classList.remove("si-collapsed");
        si.setAttribute("data-expanded", "true");
      }
    });
    const gutter = page.locator('[data-role="gutter-si"]');
    await expect(gutter).not.toHaveAttribute("hidden", "");
    const gBox = await gutter.boundingBox();
    expect(gBox).toBeTruthy();
    await page.mouse.move(gBox!.x + gBox!.width / 2, gBox!.y + gBox!.height / 2);
    await page.mouse.down();
    await page.mouse.move(gBox!.x + 50, gBox!.y + gBox!.height / 2, { steps: 6 });
    await page.mouse.up();

    const saved = await page.evaluate(() =>
      JSON.parse(localStorage.getItem("clevertree.room.panelWidths") || "null")
    );
    expect(saved?.si).toBeGreaterThan(60);

    await page.reload();
    await expect(room).toHaveAttribute("data-chrome", "row");
    const restored = await page.evaluate(() => {
      const roomEl = document.querySelector(".room") as HTMLElement;
      return {
        var: getComputedStyle(roomEl).getPropertyValue("--ct-si-w").trim(),
        stored: JSON.parse(
          localStorage.getItem("clevertree.room.panelWidths") || "null"
        ),
      };
    });
    expect(restored.stored?.si).toBe(saved.si);
    expect(restored.var).toBe(`${saved.si}%`);
  });

  test("portrait: drag down on SI / drag up on composer open chrome", async ({
    page,
  }) => {
    await openRoom(page);
    const history = page.locator('[data-role="history"]');
    const composer = page.locator('[data-role="composer"]');
    const si = page.locator('[data-role="si"]');

    await history.click({ position: { x: 24, y: 40 } });
    await expect(si).toHaveClass(/si-expanded/);
    await expect(composer).toHaveClass(/composer-expanded/);

    const siBox = await si.boundingBox();
    expect(siBox).toBeTruthy();
    const sx = siBox!.x + siBox!.width / 2;
    const sy = siBox!.y + Math.min(20, siBox!.height / 2);
    await page.mouse.move(sx, sy);
    await page.mouse.down();
    await page.mouse.move(sx, sy + 80, { steps: 10 });
    await page.mouse.up();
    await expect
      .poll(async () =>
        si.evaluate((el) => el.classList.contains("si-expanded"))
      )
      .toBe(true);
    await expect(composer).toHaveClass(/composer-expanded/);

    await history.click({ position: { x: 24, y: 40 } });
    await expect(si).toHaveClass(/si-expanded/);

    const coBox = await composer.boundingBox();
    expect(coBox).toBeTruthy();
    const cx = coBox!.x + coBox!.width / 2;
    const cy = coBox!.y + Math.max(12, coBox!.height - 12);
    await page.mouse.move(cx, cy);
    await page.mouse.down();
    await page.mouse.move(cx, cy - 80, { steps: 10 });
    await page.mouse.up();
    await expect
      .poll(async () => (await composerExpanded(page)).expanded)
      .toBe(true);
    await expect(si).toHaveClass(/si-expanded/);
  });

  test("landscape: opening SI keeps composer expanded", async ({ page }) => {
    await page.setViewportSize({ width: 844, height: 390 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.addInitScript(() => {
      try {
        localStorage.setItem("clevertree.room.layoutMode", "chat");
      } catch (_) {}
    });
    await page.goto(liveUrl());
    const history = page.locator('[data-role="history"]');
    const composer = page.locator('[data-role="composer"]');
    const si = page.locator('[data-role="si"]');
    await expect(history).toBeVisible({ timeout: 15_000 });

    await history.click({ position: { x: 24, y: 40 } });
    await expect
      .poll(async () => (await composerExpanded(page)).expanded)
      .toBe(true);

    /* Open SI via layout menu — composer must stay expanded. */
    await page.locator('[data-role="layout-switch"]').click();
    await page.locator('[data-role="layout-menu"] [data-layout="split"]').click();
    await expect
      .poll(async () =>
        si.evaluate((el) => el.classList.contains("si-expanded"))
      )
      .toBe(true);
    await expect(composer).toHaveClass(/composer-expanded/);

    /* Landscape keeps the SI column open after history interaction. */
    await history.click({ position: { x: 24, y: 40 } });
    await expect(si).toHaveClass(/si-expanded/);
    await expect
      .poll(async () => (await composerExpanded(page)).expanded)
      .toBe(true);
  });
  for (const [label, size] of [
    ["landscape row", { width: 1100, height: 640 }],
    ["portrait stack", { width: 390, height: 720 }],
  ] as const) {
    test(`hide chat toggle (${label}): SI fills space, chat returns`, async ({
      page,
    }) => {
      await page.setViewportSize(size);
      await page.emulateMedia({ reducedMotion: "reduce" });
      await page.addInitScript(() => {
        try {
          localStorage.setItem("clevertree.room.layoutMode", "split");
        } catch (_) {}
      });
      await page.goto(liveUrl());
      const room = page.locator(".room, .ct-room").first();
      await expect(room).toBeVisible({ timeout: 15_000 });
      const btn = page.locator('[data-role="ext-open"]');
      const stack = page.locator('[data-role="chat-stack"]');
      const si = page.locator('[data-role="si"]');
      if (!(await si.evaluate((el) => el.classList.contains("si-expanded")))) {
        await page.locator('[data-role="layout-switch"]').click();
        await page.locator('[data-role="layout-menu"] [data-layout="split"]').click();
      }
      await expect(si).toHaveClass(/si-expanded/, { timeout: 10_000 });

      /* Toggle label is always "Chat"; pressed = chat shown. */
      await expect(btn).toBeVisible();
      await expect(btn).toHaveText("Chat");
      await expect(btn).toHaveAttribute("aria-pressed", "true");
      const before = await si.boundingBox();
      expect(before).toBeTruthy();

      await btn.click();
      await expect(room).toHaveAttribute("data-chat", "hidden");
      await expect(btn).toHaveText("Chat");
      await expect(btn).toHaveAttribute("aria-pressed", "false");
      await expect(btn).toBeVisible();
      await expect(stack).toBeHidden();
      const hidden = await si.boundingBox();
      expect(hidden).toBeTruthy();
      expect(hidden!.width * hidden!.height).toBeGreaterThan(
        before!.width * before!.height
      );

      await btn.click();
      await expect(room).toHaveAttribute("data-chat", "shown");
      await expect(btn).toHaveAttribute("aria-pressed", "true");
      await expect(stack).toBeVisible();
    });
  }
});


test.describe("chat toggle from SI-only", () => {
  test("Chat button leaves SI-only layout and shows the chat column", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1100, height: 640 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.addInitScript(() => {
      try {
        localStorage.setItem("clevertree.room.layoutMode", "si");
        localStorage.setItem("clevertree.room.chatOpen.v1", "0");
      } catch (_) {}
    });
    await page.goto(liveUrl());
    const room = page.locator(".room, .ct-room").first();
    await expect(room).toBeVisible({ timeout: 15_000 });
    await expect(room).toHaveAttribute("data-layout", "si");
    const btn = page.locator('[data-role="ext-open"]');
    const stack = page.locator('[data-role="chat-stack"]');
    await expect(btn).toHaveAttribute("aria-pressed", "false");
    await expect(stack).toBeHidden();

    await btn.click();
    await expect(room).toHaveAttribute("data-layout", "split");
    await expect(room).toHaveAttribute("data-chat", "shown");
    await expect(btn).toHaveAttribute("aria-pressed", "true");
    await expect(stack).toBeVisible({ timeout: 10_000 });
  });
});

test.describe("channel switch placeholder", () => {
  test("switching #flashback → #web swaps the composer prompt", async ({ page }) => {
    await page.setViewportSize({ width: 1100, height: 640 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    const livePath = path.resolve("fronts/room/live.html");
    const api = process.env.PLAYWRIGHT_TEST_BASE_URL || "http://127.0.0.1:8790";
    await page.goto(
      `file://${livePath}?channel=${encodeURIComponent("#flashback")}` +
        `&api=${encodeURIComponent(api)}&title=${encodeURIComponent("Flashback")}`
    );
    const room = page.locator(".room, .ct-room").first();
    await expect(room).toBeVisible({ timeout: 15_000 });
    const draft = page.locator('[data-role="draft"]');
    await expect(draft).toHaveAttribute("placeholder", /Please change the SI panel to show/);

    await page.locator('[data-role="channel-switch"]').click();
    await page.locator('[data-role="channel-menu"] [data-channel="#web"]').click();
    await expect(page.locator('[data-role="channel-tag"]')).toHaveText("#web");
    await expect(draft).toHaveAttribute("placeholder", /What do you need help with/);
    await expect(draft).not.toHaveAttribute("placeholder", /Please change the SI panel/);

    /* And back: #web → #flashback restores the Flashback prompt. */
    await page.locator('[data-role="channel-switch"]').click();
    await page.locator('[data-role="channel-menu"] [data-channel="#flashback"]').click();
    await expect(draft).toHaveAttribute("placeholder", /Please change the SI panel to show/);
  });
});

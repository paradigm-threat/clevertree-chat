import { expect, test } from "@playwright/test";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

/**
 * Language switcher + stacked bilingual UI (offline mount with seeded
 * translations). Live Groq drain is covered by Python unit tests.
 */

type RoomApi = {
  getLang: () => string;
  setLang: (code: string) => string;
};

function hostPage() {
  const roomDir = path.resolve("fronts/room");
  const msgs = [
    {
      id: "msg-he-e2e",
      nick: "dana",
      text: "איך מארגנים חיפוש שכונתי אחרי חתול שנעלם?",
      time: "12:00",
      translations: {
        en: {
          text: "How do you organize a neighborhood search for a missing cat?",
          thumbs_up: 1,
          thumbs_down: 0,
        },
      },
    },
    {
      id: "msg-en-e2e",
      nick: "alex",
      text: "I can help print flyers tonight.",
      time: "12:01",
    },
  ];
  const html =
    "<!doctype html><html><head><meta charset=\"utf-8\">" +
    '<meta name="viewport" content="width=device-width,initial-scale=1">' +
    `<link rel="stylesheet" href="file://${roomDir}/tokens.css">` +
    `<link rel="stylesheet" href="file://${roomDir}/clevertree-room.css">` +
    "</head><body>" +
    '<div id="host" style="height:640px;max-width:420px;margin:0 auto"></div>' +
    `<script src="file://${roomDir}/i18n.js"></script>` +
    `<script src="file://${roomDir}/clevertree-room.js"></script>` +
    "<script>window.__room=CleverTreeRoom.mount(document.getElementById('host'),{" +
    "mode:'embed',channel:'#il-general',lang:'en',defaultLang:'he'," +
    "apiBase:'http://127.0.0.1:1',mirrors:[],seedMessages:" +
    JSON.stringify(msgs) +
    "});</script></body></html>";
  const f = path.join(os.tmpdir(), `ct-room-trans-e2e-${process.pid}.html`);
  fs.writeFileSync(f, html);
  return f;
}

async function roomLang(page: import("@playwright/test").Page) {
  return page.evaluate(() => {
    const api = (window as unknown as { __room: RoomApi }).__room;
    return api.getLang();
  });
}

test.describe("room translation UI", () => {
  test("language switcher flips en <-> he and paints stacked bilingual lines", async ({
    page,
  }) => {
    const file = hostPage();
    await page.route(/^https?:/, (route) => route.abort());
    await page.addInitScript(() => {
      localStorage.removeItem("clevertree.room.lang");
      // @ts-expect-error test stub
      window.WebSocket = class FakeWS {
        url: string;
        readyState = 0;
        onopen: ((ev: unknown) => void) | null = null;
        onclose: ((ev: unknown) => void) | null = null;
        constructor(url: string) {
          this.url = url;
          setTimeout(() => {
            this.readyState = 1;
            this.onopen?.({});
          }, 5);
        }
        send() {}
        close() {
          this.readyState = 3;
          this.onclose?.({});
        }
      };
    });

    await page.setViewportSize({ width: 390, height: 720 });
    await page.goto("file://" + file);
    const room = page.locator(".room, .ct-room").first();
    await expect(room).toBeVisible({ timeout: 15_000 });
    await expect(page.locator('[data-role="lang-pill"]')).toBeVisible();
    await expect(page.locator('[data-role="lang-select"]')).toBeAttached();

    await expect.poll(() => roomLang(page)).toBe("en");
    await expect(page.locator(".msg-line.is-translated")).toBeVisible();
    await expect(page.locator(".msg-line-primary")).toContainText(
      /neighborhood search/i
    );
    await expect(page.locator(".msg-line-orig")).toContainText("חתול");
    await expect(page.locator(".msg-line-orig")).toHaveAttribute("dir", "auto");
    await expect(page.locator('[data-role="trans-up"]')).toBeVisible();
    await expect(page.locator('[data-role="trans-down"]')).toBeVisible();

    // Header pill cycles languages (menu <select> stays hidden until drawer opens).
    await page.locator('[data-role="lang-pill"]').click();
    await expect.poll(() => roomLang(page)).toBe("he");
    await expect(room).toHaveAttribute("dir", "rtl");

    await page.evaluate(() => {
      const api = (window as unknown as { __room: RoomApi }).__room;
      api.setLang("en");
    });
    await expect.poll(() => roomLang(page)).toBe("en");
    await expect(room).toHaveAttribute("dir", "ltr");
    await expect(page.locator(".msg-line.is-translated")).toBeVisible();

    const needs = await page.evaluate(() => {
      const CTR = (
        window as unknown as {
          CleverTreeRoom: {
            lineNeedsTranslation: (
              msg: { id: string; text: string },
              lang: string,
              ch: string
            ) => boolean;
          };
        }
      ).CleverTreeRoom;
      return {
        heToEn: CTR.lineNeedsTranslation(
          { id: "a", text: "איך מארגנים חיפוש שכונתי?" },
          "en",
          "he"
        ),
        enToHe: CTR.lineNeedsTranslation(
          { id: "b", text: "I can help print flyers tonight." },
          "he",
          "en"
        ),
      };
    });
    expect(needs.heToEn).toBe(true);
    expect(needs.enToHe).toBe(true);

    try {
      fs.unlinkSync(file);
    } catch {
      /* ignore */
    }
  });
});

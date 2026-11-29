#!/usr/bin/env node
/**
 * Capture Chrome Web Store screenshots (1280x800, 24-bit PNG, no alpha) of the
 * real unpacked extension side panel beside a real page.
 *
 * Uses Playwright's bundled Chromium (branded Chrome ignores --load-extension).
 * Source: fronts/extension (run scripts/pack_extension_webstore.sh-equivalent
 * staging is NOT required; we load the working tree copy directly).
 *
 * Usage (from clevertree-chat root):
 *   node scripts/capture_store_screenshots.mjs
 * Output: dist/chrome-web-store/screenshots/*.png
 */
import { chromium } from "playwright";
import { mkdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const ext = join(root, "fronts", "extension");
const outDir = join(root, "dist", "chrome-web-store", "screenshots");
mkdirSync(outDir, { recursive: true });

const userDataDir = join(root, "dist", ".pw-profile");
const ctx = await chromium.launchPersistentContext(userDataDir, {
  headless: false,
  viewport: { width: 1280, height: 800 },
  args: [
    `--disable-extensions-except=${ext}`,
    `--load-extension=${ext}`,
    "--no-sandbox",
  ],
});

// Find the extension id from its service worker.
let [sw] = ctx.serviceWorkers();
if (!sw) sw = await ctx.waitForEvent("serviceworker", { timeout: 20000 });
const extId = sw.url().split("/")[2];
console.log("extension id:", extId);

// Page on the left: a real MyProblem page, 880px wide.
const page = await ctx.newPage();
await page.setViewportSize({ width: 880, height: 800 });
await page.goto("https://myproblem.app/how-it-works", { waitUntil: "networkidle" });
await page.screenshot({ path: join(outDir, "_page.png") });

// Side panel page rendered as a 400px column on the right.
const panel = await ctx.newPage();
await panel.setViewportSize({ width: 400, height: 800 });
await panel.goto(`chrome-extension://${extId}/sidepanel.html`, { waitUntil: "domcontentloaded" });
await panel.waitForTimeout(6000);
await panel.screenshot({ path: join(outDir, "_panel.png") });

// Compose 1280x800 by placing both captures in a host page (no alpha).
const b64 = (p) => readFileSync(p).toString("base64");
const compose = await ctx.newPage();
await compose.setViewportSize({ width: 1280, height: 800 });
await compose.setContent(`
  <html><body style="margin:0;display:flex;width:1280px;height:800px;background:#fff;overflow:hidden">
    <img src="data:image/png;base64,${b64(join(outDir, "_page.png"))}" style="width:880px;height:800px;object-fit:cover;object-position:top">
    <img src="data:image/png;base64,${b64(join(outDir, "_panel.png"))}" style="width:400px;height:800px;border-left:1px solid #ccd">
  </body></html>`, { waitUntil: "load" });
await compose.waitForTimeout(500);
await compose.screenshot({ path: join(outDir, "screenshot-1-side-panel.png"), type: "png" });

await ctx.close();
console.log("wrote", join(outDir, "screenshot-1-side-panel.png"));

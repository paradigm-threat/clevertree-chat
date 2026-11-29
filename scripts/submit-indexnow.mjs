#!/usr/bin/env node
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const root = join(__dirname, "..");
const baseUrl = (process.env.INDEXNOW_BASE_URL || "https://clevertree.chat").replace(
  /\/$/,
  "",
);
const host = new URL(baseUrl).host;

function findKey() {
  if (process.env.INDEXNOW_KEY) return process.env.INDEXNOW_KEY;
  const match = readdirSync(root).find((name) => /^[a-f0-9]{32}\.txt$/i.test(name));
  if (!match) throw new Error("No IndexNow key file at repo root.");
  const key = match.replace(/\.txt$/i, "");
  const body = readFileSync(join(root, match), "utf8").trim();
  if (body !== key) throw new Error(`Key file ${match} content mismatch.`);
  return key;
}

async function loadUrls() {
  const sitemapUrl = `${baseUrl}/sitemap.xml`;
  const res = await fetch(sitemapUrl);
  if (!res.ok) throw new Error(`Failed to fetch ${sitemapUrl}: ${res.status}`);
  const xml = await res.text();
  return [...xml.matchAll(/<loc>\s*([^<]+?)\s*<\/loc>/gi)]
    .map((m) => m[1].trim())
    .filter((u) => {
      try {
        return new URL(u).host === host;
      } catch {
        return false;
      }
    });
}

const key = findKey();
const keyLocation = `${baseUrl}/${key}.txt`;
const urlList = await loadUrls();
const endpoint =
  process.env.INDEXNOW_ENDPOINT || "https://api.indexnow.org/indexnow";
const res = await fetch(endpoint, {
  method: "POST",
  headers: { "Content-Type": "application/json; charset=utf-8" },
  body: JSON.stringify({ host, key, keyLocation, urlList }),
});
const text = await res.text();
console.log(
  JSON.stringify(
    {
      ok: res.ok,
      status: res.status,
      host,
      keyLocation,
      urlCount: urlList.length,
      response: text.slice(0, 500) || null,
    },
    null,
    2,
  ),
);
if (![200, 202].includes(res.status)) process.exit(1);

/**
 * Node checks for website URL room helpers + /chat shell wiring.
 * Run: node tests/test_website_href_js.js
 */
const fs = require("fs");
const path = require("path");

function assert(cond, msg) {
  if (!cond) throw new Error(msg || "assert failed");
}

function hrefAndScopeFromW(pathRemainder, queryUrl) {
  let raw = String(queryUrl || "").trim();
  if (!raw) {
    const rem = String(pathRemainder || "")
      .replace(/^\/+/, "")
      .trim();
    if (!rem) return { href: "", scope: "" };
    try {
      raw = decodeURIComponent(rem);
    } catch (e) {
      raw = rem;
    }
  }
  const lowered = raw.toLowerCase();
  let href =
    lowered.indexOf("http://") === 0 || lowered.indexOf("https://") === 0
      ? raw
      : "https://" + raw.replace(/^\/+/, "");
  const u = new URL(href);
  const host = (u.hostname || "").toLowerCase().replace(/^www\./, "");
  assert(host, "host required");
  let scheme = (u.protocol || "https:").replace(":", "") || "https";
  if (scheme !== "http" && scheme !== "https") scheme = "https";
  const pathname = u.pathname || "/";
  let netloc = host;
  if (
    u.port &&
    !(
      (scheme === "http" && u.port === "80") ||
      (scheme === "https" && u.port === "443")
    )
  ) {
    netloc = host + ":" + u.port;
  }
  href = scheme + "://" + netloc + pathname + (u.search || "");
  const pathOnly = pathname.replace(/\/+$/, "");
  if (!pathOnly) {
    if (!href.endsWith("/")) href += "/";
    return { href, scope: "domain" };
  }
  return { href, scope: "path" };
}

const hostOnly = hrefAndScopeFromW("example.com");
assert(hostOnly.href === "https://example.com/", "host href " + hostOnly.href);
assert(hostOnly.scope === "domain", "host scope");

const withPath = hrefAndScopeFromW("example.com/news/story");
assert(withPath.href === "https://example.com/news/story", "path href");
assert(withPath.scope === "path", "path scope");

const encoded = hrefAndScopeFromW("https%3A%2F%2Fexample.com%2Fdocs%2F");
assert(encoded.href === "https://example.com/docs/", "encoded " + encoded.href);
assert(encoded.scope === "path", "encoded scope");

const board = fs.readFileSync(
  path.join(__dirname, "../fronts/snippet/clevertree-board.js"),
  "utf8",
);
assert(board.includes("Legacy board widget"), "board marks itself retired");
assert(board.includes("ClevertreeChatLauncher") || board.includes("chat-launcher"), "board stub boots room launcher");

const wPage = fs.readFileSync(path.join(__dirname, "../w/index.html"), "utf8");
assert(wPage.includes("data-api-base") || wPage.includes("api.clevertree.chat"), "w page api host");

const chatPage = fs.readFileSync(path.join(__dirname, "../chat/index.html"), "utf8");
assert(chatPage.includes("room-root"), "chat mounts room-root");
assert(chatPage.includes("CleverTreeRoom"), "chat mounts CleverTreeRoom");
assert(chatPage.includes("sameOrigin"), "chat page detects API/local host for same-origin");
assert(chatPage.includes("api.clevertree.chat"), "chat page can point marketing UI at API host");
assert(chatPage.includes("location.origin"), "local/api hosts use same-origin API");

const manifest = JSON.parse(
  fs.readFileSync(path.join(__dirname, "../site.webmanifest"), "utf8"),
);
assert(manifest.start_url === "/" || manifest.start_url === "./", "PWA start_url must be / (chat-first home)");
assert(manifest.display === "standalone", "PWA display standalone");

const sw = fs.readFileSync(path.join(__dirname, "../sw.js"), "utf8");
assert(sw.includes('"/"'), "SW precaches home room");
assert(sw.includes("site.webmanifest"), "SW precaches manifest");
assert(sw.includes("clevertree-shell-v11"), "SW cache bumped for framed-room site chrome");
assert(sw.includes('url.pathname.startsWith("/assets/")'), "SW network-first for site chrome assets");
assert(
  sw.includes('"/fronts/room/clevertree-room.js') ||
    sw.includes("clevertree-room.js?v="),
  "SW precaches room JS"
);
assert(
  sw.includes('pathname.startsWith("/fronts/room/")'),
  "SW network-first for /fronts/room/ so nick UI updates ship"
);

const homePage = fs.readFileSync(path.join(__dirname, "../index.html"), "utf8");
assert(homePage.includes("room-root"), "home mounts room-root");
assert(homePage.includes("clevertree-room.js"), "home loads the room script");
assert(homePage.includes("/assets/room-mount.js"), "home mounts the room via room-mount.js");
assert(homePage.includes('class="room-frame"'), "home frames the live room");
const mountJs = fs.readFileSync(path.join(__dirname, "../assets/room-mount.js"), "utf8");
assert(mountJs.includes('q.get("c")'), "room mount preserves ?c=");
assert(mountJs.includes('q.get("si")'), "room mount preserves ?si=");
assert(
  mountJs.includes("restoreChannel: !channelFromUrl"),
  "room mount disables last-channel restore when ?c= is present"
);
const roomJs = fs.readFileSync(
  path.join(__dirname, "../fronts/room/clevertree-room.js"),
  "utf8"
);
assert(
  /channelFromUrl[\s\S]{0,200}!channelFromUrl/.test(roomJs) ||
    /!channelFromUrl[\s\S]{0,80}lastMap/.test(roomJs),
  "room mount skips lastChannel when URL has c= or channel="
);
const extPage = fs.readFileSync(path.join(__dirname, "../extension/index.html"), "utf8");
assert(extPage.includes("room-root") && extPage.includes("/assets/room-mount.js"), "extension page shows the live room");
assert(!extPage.includes('class="browser"') && !extPage.includes("Room interface preview"), "extension page has no mock UI image");
for (const p of ["index.html", "extension/index.html", "dev/index.html", "forest/index.html"]) {
  const html = fs.readFileSync(path.join(__dirname, "..", p), "utf8");
  assert(html.includes('class="nav-primary"') && html.includes('class="site-foot"'), p + " uses the shared header and footer");
}
assert(
  !/nick:\s*["']you["']/.test(chatPage),
  "chat page must not hard-code nick you; room uses localStorage / composer"
);

const tryPage = fs.readFileSync(path.join(__dirname, "../try/index.html"), "utf8");
assert(tryPage.includes('href="/chat'), "try page links to same-origin /chat");
assert(!/href=["']https:\/\/api\.clevertree\.chat\/chat\//.test(tryPage), "try must not deep-link api host chat");

console.log("ok test_website_href_js.js");

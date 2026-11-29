/**
 * SI short share URL + tab persistence helpers (static + vm).
 */
const fs = require("fs");
const path = require("path");
const assert = require("assert");
const vm = require("vm");

const root = path.join(__dirname, "..");
const roomJs = fs.readFileSync(
  path.join(root, "fronts/room/clevertree-room.js"),
  "utf8"
);
const roomCss = fs.readFileSync(
  path.join(root, "fronts/room/clevertree-room.css"),
  "utf8"
);
const live = fs.readFileSync(path.join(root, "fronts/room/live.html"), "utf8");
const chat = fs.readFileSync(path.join(root, "chat/index.html"), "utf8");
const policy = JSON.parse(
  fs.readFileSync(path.join(root, "fronts/room/channel-policy.json"), "utf8")
);

assert.ok(/q\.get\("c"\)/.test(live) && /q\.get\("si"\)/.test(live), "live.html parses c+si");
assert.ok(/siOpenId/.test(live), "live.html passes siOpenId");
assert.ok(/q\.get\("c"\)/.test(chat) && /q\.get\("si"\)/.test(chat), "chat parses c+si");
assert.ok(/si-close-tabs/.test(roomJs), "Close tabs control in room");
assert.ok(
  /data-role="si-tabs"[\s\S]{0,280}data-role="si-close-tabs"[\s\S]{0,200}ICON_CLOSE_ALL/.test(
    roomJs
  ),
  "Close-all icon is inside the tab scroller"
);
assert.ok(/siTabsEl\.appendChild\(siCloseTabsBtn\)/.test(roomJs), "Close-all stays after tabs");
assert.ok(!/textContent = "Copied"/.test(roomJs), "Share control has no Copied label");
assert.ok(!/>\s*Close tabs\s*</.test(roomJs), "Close-all has no text label");
assert.ok(/data-role="si-share"/.test(roomJs), "Share control in room");
assert.ok(/ICON_SHARE/.test(roomJs), "Share control is an icon");
assert.ok(
  /si\.share/.test(roomJs) || /aria-label="Share link"/.test(roomJs),
  "Share label has no copy wording"
);
assert.ok(/siCopyActiveShareLink/.test(roomJs), "Share copies active tab URL");
assert.ok(/siPersistTabs/.test(roomJs), "SI tab persistence");
assert.ok(/siShareUrlFor/.test(roomJs), "short share URL builder");
assert.ok(/siRestoreSessionTabs/.test(roomJs), "restore session tabs");
assert.ok(
  /si\.restoring\s*=\s*true[\s\S]*siActivate\("browse"\)[\s\S]*siRestoreSessionTabs/.test(
    roomJs
  ),
  "siEnable holds restoring before Browse activate so persist does not wipe storage"
);
assert.ok(/\.si-share/.test(roomCss), "Share button CSS");
assert.ok(
  /\.si-tabs \.si-close-tabs\{[\s\S]{0,120}position:static/.test(roomCss),
  "Close-all is in normal flow inside the tab strip"
);
assert.ok(
  policy.repos.flashback &&
    policy.repos.flashback.si_detail &&
    policy.repos.flashback.si_detail.url_template,
  "flashback si_detail url_template"
);

/** Mirror siShareUrlFor rules for clevertree.chat hosts (chat-first `/`). */
function shareUrlFor(href, channelKey, detailId) {
  const u = new URL(href);
  const id = String(detailId || "")
    .replace(/^movie:/, "")
    .trim();
  const host = (u.hostname || "").toLowerCase();
  const onCt =
    host === "clevertree.chat" ||
    host === "www.clevertree.chat" ||
    host === "api.clevertree.chat" ||
    host === "127.0.0.1" ||
    host === "localhost";
  const pathName = onCt ? "/" : u.pathname;
  const q = new URLSearchParams();
  q.set("c", channelKey);
  if (id) q.set("si", id);
  return u.origin + pathName + "?" + q.toString();
}

const browse = shareUrlFor(
  "https://clevertree.chat/chat?c=flashback&api=noise",
  "flashback",
  ""
);
assert.strictEqual(browse, "https://clevertree.chat/?c=flashback");
assert.ok(!/[?&]si=/.test(browse), "browse share has no si=");

const detail = shareUrlFor(
  "https://clevertree.chat/?c=flashback",
  "flashback",
  "movie:boogie-nights-1997-the-dream"
);
assert.strictEqual(
  detail,
  "https://clevertree.chat/?c=flashback&si=boogie-nights-1997-the-dream"
);
assert.ok(/[?&]si=boogie-nights-1997-the-dream/.test(detail), "detail share includes si=");

const sandbox = {
  window: {
    location: {
      href: "https://clevertree.chat/chat?c=flashback",
      hostname: "clevertree.chat",
      origin: "https://clevertree.chat",
      pathname: "/chat",
      search: "?c=flashback",
      hash: "",
    },
  },
  document: {
    documentElement: { getAttribute: () => null },
    querySelector: () => null,
  },
  localStorage: {
    _d: {},
    getItem(k) {
      return Object.prototype.hasOwnProperty.call(this._d, k) ? this._d[k] : null;
    },
    setItem(k, v) {
      this._d[k] = String(v);
    },
    removeItem(k) {
      delete this._d[k];
    },
  },
  console,
  setTimeout,
  clearTimeout,
  URL,
  history: { replaceState: function () {} },
};
sandbox.globalThis = sandbox;
sandbox.window = Object.assign(sandbox.window, sandbox);
vm.runInNewContext(roomJs, sandbox);
assert.ok(sandbox.CleverTreeRoom, "CleverTreeRoom loads");

console.log("test_si_share_tabs.js: ok");

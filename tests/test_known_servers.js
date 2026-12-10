/**
 * Multi-server knownServers model + Soulseek adapter surface.
 * Run: node tests/test_known_servers.js
 */
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const root = path.join(__dirname, "..");
const roomJs = fs.readFileSync(
  path.join(root, "fronts/room/clevertree-room.js"),
  "utf8"
);
const css = fs.readFileSync(
  path.join(root, "fronts/room/clevertree-room.css"),
  "utf8"
);
const en = require(path.join(root, "fronts/room/i18n/en.json"));

assert.ok(
  /knownServers\.v1|KNOWN_SERVERS|ClevertreeKnownServers|loadKnownServersLib/.test(
    roomJs
  ),
  "room loads known-servers lib"
);
assert.ok(
  /channel-menu-accordion/.test(roomJs) && /channel-menu-accordion/.test(css),
  "accordion channel menu"
);
assert.ok(
  /channel-add-server/.test(roomJs) && /channels\.addServerNew/.test(roomJs),
  "add channel server dropdown"
);
assert.ok(
  /channel-search-server/.test(roomJs) && /search-auth-submit/.test(roomJs),
  "search server dropdown + auth"
);
assert.ok(
  /siShowEmptyRepo|si\.noRepo/.test(roomJs),
  "empty SI when no tip repo"
);
assert.ok(
  /ClevertreeSoulseekAdapter|searchFiles|kind === "soulseek"/.test(roomJs),
  "Soulseek adapter wired into search"
);
assert.strictEqual(en["si.noRepo"], "No repo for this channel");
assert.ok(en["channels.home"]);
assert.ok(en["chat.searchFilesTab"]);

const store = {};
const sandbox = {
  localStorage: {
    getItem: (k) => (k in store ? store[k] : null),
    setItem: (k, v) => {
      store[k] = String(v);
    },
    removeItem: (k) => {
      delete store[k];
    },
  },
  module: { exports: {} },
  console,
  URL,
  URLSearchParams,
};
sandbox.globalThis = sandbox;
sandbox.self = sandbox;
vm.createContext(sandbox);

const ksSrc = fs.readFileSync(
  path.join(root, "fronts/room/known-servers.js"),
  "utf8"
);
vm.runInContext(ksSrc, sandbox);
const K = sandbox.ClevertreeKnownServers || sandbox.module.exports;
assert.ok(K && typeof K.listServers === "function");

const list = K.ensurePersisted({ apiBase: "https://api.clevertree.chat" });
assert.ok(list.some((s) => s.id === "home" && s.home));
assert.ok(list.some((s) => s.id === "soulseek" && s.kind === "soulseek"));

const added = K.addServerFromUrl(
  "https://chat.example.org",
  "Example",
  { apiBase: "https://api.clevertree.chat" }
);
assert.ok(added.ok && added.server && added.server.id);
assert.strictEqual(
  K.findByApiBase("https://chat.example.org").apiBase,
  "https://chat.example.org"
);

const mig = K.migrateCustomChannels(
  [{ channel: "#x", server: "https://foreign.example", addedAt: "t" }],
  { apiBase: "https://api.clevertree.chat" }
);
assert.ok(mig.changed);
assert.ok(mig.list[0].serverId);
assert.ok(!mig.list[0].server);

K.setAuthSession("soulseek", { token: "t", username: "u" });
assert.ok(!K.needsAuth(K.findById("soulseek")));
K.setAuthSession("soulseek", null);
assert.ok(K.needsAuth(K.findById("soulseek")));

const slSrc = fs.readFileSync(
  path.join(root, "fronts/room/soulseek-adapter.js"),
  "utf8"
);
vm.runInContext(slSrc, sandbox);
const S = sandbox.ClevertreeSoulseekAdapter || sandbox.module.exports;
assert.ok(S && S.KIND === "soulseek");
assert.ok(typeof S.searchRooms === "function");
assert.ok(typeof S.searchFiles === "function");
assert.ok(typeof S.login === "function");

const tipNet = JSON.parse(
  fs.readFileSync(
    path.join(root, "fixtures/soulseek-network/network.json"),
    "utf8"
  )
);
assert.strictEqual(tipNet.id, "soulseek-network");
assert.ok(
  fs.existsSync(
    path.join(root, "fixtures/soulseek-network/hooks/client/si/panel.md")
  )
);

const registry = JSON.parse(
  fs.readFileSync(
    path.join(root, "fronts/room/external-networks.json"),
    "utf8"
  )
);
assert.ok(registry.networks.some((n) => n.id === "soulseek"));

console.log("test_known_servers: ok");

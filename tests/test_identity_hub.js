#!/usr/bin/env node
"use strict";

var assert = require("assert");
var Hub = require("../fronts/extension/identity-hub.js");
var fs = require("fs");
var path = require("path");

assert.strictEqual(Hub.KEY, "clevertree.identity.v1");
assert.strictEqual(Hub.sanitizeNick("  Ari Tree "), "Ari-Tree");

assert.strictEqual(Hub.normalize(null), null);
assert.strictEqual(Hub.normalize({}), null);
assert.deepStrictEqual(Hub.normalize({ nick: "Ari", passphrase: "secret", savePass: true }), {
  nick: "Ari",
  passphrase: "secret",
  savePass: true,
  updatedAt: 0,
});
assert.deepStrictEqual(Hub.normalize({ nick: "Ari", passphrase: "secret", savePass: false }), {
  nick: "Ari",
  passphrase: "",
  savePass: false,
  updatedAt: 0,
});

var seeded = Hub.seedLocal("", "", { nick: "Ari", passphrase: "pw", savePass: true });
assert.deepStrictEqual(seeded, {
  nick: "Ari",
  passphrase: "pw",
  savePass: true,
});
assert.strictEqual(
  Hub.seedLocal("Already", "", { nick: "Ari", passphrase: "pw", savePass: true }),
  null,
  "blank-only: existing local nick must not be overwritten"
);
assert.deepStrictEqual(
  Hub.seedLocal("", "kept-local-pass", { nick: "Ari", passphrase: "hub-pass", savePass: true }),
  { nick: "Ari", passphrase: "", savePass: false },
  "do not overwrite an existing local passphrase"
);

var put1 = Hub.put(null, { nick: "Ari", passphrase: "one" });
assert.strictEqual(put1.nick, "Ari");
assert.strictEqual(put1.passphrase, "one");
assert.strictEqual(put1.savePass, true);
assert.ok(put1.updatedAt > 0);

var putNickOnly = Hub.put(put1, { nick: "Ari" });
assert.strictEqual(putNickOnly.passphrase, "one", "nick-only put preserves passphrase");
assert.strictEqual(putNickOnly.savePass, true);

var putClear = Hub.put(put1, { nick: "Ari", clearPass: true });
assert.strictEqual(putClear.passphrase, "");
assert.strictEqual(putClear.savePass, false);
assert.strictEqual(putClear.nick, "Ari");

var putRename = Hub.put(put1, { nick: "Other" });
assert.strictEqual(putRename.nick, "Other");
assert.strictEqual(putRename.passphrase, "", "different nick drops previous passphrase");

var bg = fs.readFileSync(
  path.join(__dirname, "../fronts/extension/background.js"),
  "utf8"
);
assert.ok(bg.indexOf('importScripts("identity-hub.js")') >= 0);
assert.ok(bg.indexOf("clevertree.identity.get") >= 0);
assert.ok(bg.indexOf("clevertree.identity.put") >= 0);
assert.ok(bg.indexOf("clevertree.chat.toggle") >= 0, "toggle messaging must remain");

var room = fs.readFileSync(
  path.join(__dirname, "../fronts/room/clevertree-room.js"),
  "utf8"
);
assert.ok(room.indexOf("clevertree.identity.get") >= 0);
assert.ok(room.indexOf("clevertree.identity.put") >= 0);
assert.ok(room.indexOf("maybePullIdentityHub") >= 0);
assert.ok(room.indexOf("seedFromHubIdentity") >= 0);

var options = fs.readFileSync(
  path.join(__dirname, "../fronts/extension/options.js"),
  "utf8"
);
assert.ok(options.indexOf("clevertree.identity.put") >= 0);
assert.ok(options.indexOf("roomNick") >= 0, "legacy roomNick still read as fallback");

/* Standalone chat (no extension): localStorage remains authoritative. */
assert.ok(
  room.indexOf("NICK_SAVED_PASS_KEY") >= 0 &&
    room.indexOf("clevertree.nick.savedPass.v1") >= 0,
  "saved passphrase key must remain in room"
);
var writePassIdx = room.indexOf("function writeSavedNickPass");
var localSetIdx = room.indexOf("localStorage.setItem(\n        NICK_SAVED_PASS_KEY", writePassIdx);
var hubPushIdx = room.indexOf("scheduleIdentityHubPush({\n      nick: clean,\n      passphrase: pw", writePassIdx);
assert.ok(writePassIdx >= 0 && localSetIdx > writePassIdx, "writeSavedNickPass must persist locally");
assert.ok(hubPushIdx > localSetIdx, "hub push must run after localStorage save");
assert.ok(
  room.indexOf("Best-effort extension hub messaging. Never required for chat") >= 0,
  "hub must be documented as optional"
);
assert.ok(
  room.indexOf('typeof chromeObj.runtime.sendMessage !== "function"') >= 0,
  "sendIdentityMessage must no-op without chrome.runtime.sendMessage"
);
assert.ok(
  /if \(!extId\) \{\s*resolve\(null\);/.test(room),
  "web pages without extension id must skip hub messaging"
);

console.log("test_identity_hub: ok");

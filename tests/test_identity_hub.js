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
/* Legacy passphrase in hub rows is stripped — never kept. */
assert.deepStrictEqual(Hub.normalize({ nick: "Ari", passphrase: "secret", savePass: true }), {
  nick: "Ari",
  passphrase: "",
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
  passphrase: "",
  savePass: true,
});
assert.strictEqual(
  Hub.seedLocal("Already", "", { nick: "Ari", passphrase: "pw", savePass: true }),
  null,
  "blank-only: existing local nick must not be overwritten"
);
assert.deepStrictEqual(
  Hub.seedLocal("", "ignored-local-pass", { nick: "Ari", passphrase: "hub-pass", savePass: true }),
  { nick: "Ari", passphrase: "", savePass: true },
  "seed never carries a passphrase"
);

var put1 = Hub.put(null, { nick: "Ari", passphrase: "one", savePass: true });
assert.strictEqual(put1.nick, "Ari");
assert.strictEqual(put1.passphrase, "", "put never stores passphrase");
assert.strictEqual(put1.savePass, true);
assert.ok(put1.updatedAt > 0);

var putNickOnly = Hub.put(put1, { nick: "Ari" });
assert.strictEqual(putNickOnly.passphrase, "");
assert.strictEqual(putNickOnly.savePass, true, "nick-only put preserves remember-device flag");

var putClear = Hub.put(put1, { nick: "Ari", clearPass: true });
assert.strictEqual(putClear.passphrase, "");
assert.strictEqual(putClear.savePass, false);
assert.strictEqual(putClear.nick, "Ari");

var putRename = Hub.put(put1, { nick: "Other" });
assert.strictEqual(putRename.nick, "Other");
assert.strictEqual(putRename.passphrase, "");
assert.strictEqual(putRename.savePass, false, "different nick drops remember flag");

var putRememberOff = Hub.put(put1, { nick: "Ari", savePass: false });
assert.strictEqual(putRememberOff.savePass, false);
assert.strictEqual(putRememberOff.passphrase, "");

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

/* Standalone chat: legacy savedPass key is cleared; never write passphrase. */
assert.ok(
  room.indexOf("NICK_SAVED_PASS_KEY") >= 0 &&
    room.indexOf("clevertree.nick.savedPass.v1") >= 0,
  "legacy saved passphrase key must remain for migrate-clear"
);
assert.ok(
  room.indexOf("localStorage.removeItem(NICK_SAVED_PASS_KEY)") >= 0,
  "must clear legacy plaintext savedPass on load"
);
assert.ok(
  room.indexOf("nick_unlock_session") >= 0,
  "cold start must use session unlock"
);
assert.ok(
  room.indexOf("Remember this device") >= 0 ||
    room.indexOf("nick.reservedSavePassword") >= 0,
  "remember-device copy key present"
);
assert.ok(
  room.indexOf("function writeSavedNickPass") >= 0 &&
    /writeSavedNickPass[\s\S]{0,500}removeItem\(NICK_SAVED_PASS_KEY\)/.test(room) &&
    room.indexOf("localStorage.setItem(\n        NICK_SAVED_PASS_KEY") < 0,
  "writeSavedNickPass must clear legacy key and never set passphrase plaintext"
);
assert.ok(
  room.indexOf("scheduleIdentityHubPush({\n      nick: clean,\n      passphrase: pw") < 0,
  "hub push must not send passphrase"
);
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

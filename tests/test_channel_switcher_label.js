"use strict";
/**
 * Channel switcher must show opts.channel, not a stale WS hello channel.
 * Regression: #inbox selected/rendering while the closed label stuck on #pt.
 */
const assert = require("assert");
const fs = require("fs");
const path = require("path");

const roomJs = fs.readFileSync(
  path.join(__dirname, "..", "fronts", "room", "clevertree-room.js"),
  "utf8"
);

assert.ok(
  /opts\.channel \|\| state\.ircChannel/.test(roomJs),
  "updateSiRailChrome picker prefers opts.channel over state.ircChannel"
);
assert.ok(
  !/state\.ircChannel \|\| opts\.channel/.test(
    roomJs.slice(roomJs.indexOf("function updateSiRailChrome"))
  ),
  "updateSiRailChrome must not prefer stale state.ircChannel for the tag"
);
assert.ok(
  /wireCh === wantCh/.test(roomJs),
  "applyIrcChrome ignores late hello from another channel"
);
assert.ok(
  /state\.ircChannel = ch/.test(roomJs),
  "switchChannel sets state.ircChannel immediately"
);

console.log("test_channel_switcher_label: ok");

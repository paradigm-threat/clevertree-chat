/**
 * Static guards for <ct-music> + ClevertreeMusicLibrary.
 */
const fs = require("fs");
const path = require("path");
const assert = require("assert");

const root = path.join(__dirname, "..");
const builtins = fs.readFileSync(
  path.join(root, "fronts/room/ct-builtins.js"),
  "utf8"
);
const roomJs = fs.readFileSync(
  path.join(root, "fronts/room/clevertree-room.js"),
  "utf8"
);
const lib = fs.readFileSync(
  path.join(root, "fronts/room/music-library.js"),
  "utf8"
);

assert.ok(/\bct-music\b/.test(builtins), "ct-music in builtins");
assert.ok(
  /"ct-music"/.test(builtins) || /ct-music,/.test(builtins),
  "ct-music allowlisted in CT_TAGS / CT_TAG_RE"
);
assert.ok(/catalog:\s*1/.test(builtins), "catalog attr allowlisted");
assert.ok(/customElements\.define\(\s*"ct-music"/.test(builtins), "defines ct-music");
assert.ok(
  /clevertree\.music\.queue\.v1/.test(builtins),
  "queue localStorage key"
);
assert.ok(
  /clevertree\.music\.playlists\.v1/.test(builtins),
  "playlists localStorage key"
);
assert.ok(/data-ct="expand"/.test(builtins), "expand control on minimal bar");
assert.ok(/data-ct="prev"/.test(builtins), "prev on minimal bar");
assert.ok(/data-ct="play"/.test(builtins), "play/pause on minimal bar");
assert.ok(/data-ct="next"/.test(builtins), "next on minimal bar");
assert.ok(/open=\"popup\"|mode !== \"embed\"/.test(builtins), "popup/embed modes");
assert.ok(/musicFlattenM3u/.test(builtins), "seeds queue from lobby M3U");
assert.ok(/#EXT-CROSSFADE/.test(builtins), "parses #EXT-CROSSFADE");
assert.ok(/crossfade_s: xf/.test(builtins), "tracks carry their playlist's crossfade");
assert.ok(/data-ct="xfade"/.test(builtins), "crossfade override next to shuffle");
assert.ok(/crossfadeMs: playOpts && playOpts\.crossfadeMs/.test(builtins), "next track overlaps the outgoing one");
assert.ok(/_resetLobby/.test(builtins), "reset to lobby");

assert.ok(
  /music-library\.js/.test(roomJs),
  "room loads music-library.js with SI builtins"
);
assert.ok(
  /ClevertreeMusicLibrary\.mount/.test(lib),
  "library exports mount"
);
assert.ok(/Current playlist/.test(lib), "queue pane");
assert.ok(/data-role="search"/.test(lib), "catalog search");
assert.ok(/data-a="add"/.test(lib), "add-to-queue from browser");

const md = fs.readFileSync(
  path.join(root, "fronts/room/ct-builtins.js"),
  "utf8"
);
assert.ok(
  /ClevertreeSiMarkdown/.test(md),
  "markdown helper still present"
);

console.log("test_ct_music: ok");

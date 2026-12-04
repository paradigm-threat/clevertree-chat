/**
 * Android TV remote / D-pad room mode — including spatial grid focus.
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
const builtins = fs.readFileSync(
  path.join(root, "fronts/room/ct-builtins.js"),
  "utf8"
);
const live = fs.readFileSync(path.join(root, "fronts/room/live.html"), "utf8");
const css = fs.readFileSync(
  path.join(root, "fronts/room/clevertree-room.css"),
  "utf8"
);

assert.ok(/tv:\s*tv/.test(live) || /opts\.tv\s*=\s*tv/.test(live), "live.html passes tv opt");
assert.ok(/q\.get\("tv"\)\s*===\s*"1"/.test(live), "live.html reads tv=1 query");

assert.ok(/tvMode/.test(roomJs), "room JS has tvMode");
assert.ok(/tvBoot/.test(roomJs), "room JS exports tvBoot");
assert.ok(/tvInjectTranscript/.test(roomJs), "room JS exports tvInjectTranscript");
assert.ok(/tvMediaCommand/.test(roomJs), "room JS exports tvMediaCommand");
assert.ok(!/data-role="dictate"/.test(roomJs), "composer has no Dictate control");
assert.ok(!/AndroidRoom\.startDictate/.test(roomJs), "room JS does not call dictate bridge");
assert.ok(/data-role="record-audio"/.test(roomJs), "composer keeps mic record button");
assert.ok(/focusFirstInCluster/.test(roomJs), "TV spatial nav focuses SI/chat clusters");
assert.ok(/ArrowLeft/.test(roomJs) && /ArrowRight/.test(roomJs), "TV arrow key handler");
assert.ok(/tvMoveSpatial/.test(roomJs), "TV uses spatial focus move");
assert.ok(/pickSpatialFocusTarget/.test(roomJs), "spatial picker exported");
assert.ok(
  /tvClusterRoot\("chrome"\)|which === "chrome"/.test(roomJs) &&
    /data-role="room-chrome"/.test(roomJs),
  "TV chrome cluster roots at room-chrome"
);
assert.ok(/tvBodyCluster|tvRememberBodyCluster/.test(roomJs), "TV remembers body cluster");
assert.ok(
  /tvSwitchCluster\("chrome"\)/.test(roomJs),
  "ArrowUp at top of SI/chat switches into chrome"
);
assert.ok(
  /tvFocusChromeFromBody/.test(roomJs) &&
    /channel-switch/.test(roomJs.slice(roomJs.indexOf("function tvFocusChromeFromBody"))),
  "Up into chrome prefers nearest control / channel-switch"
);
assert.ok(
  /colSlack|dy !== 0 && Math\.abs\(ox\)/.test(roomJs),
  "vertical spatial nav stays in-column (no left-then-up zigzag)"
);
assert.ok(
  /z-index:\s*40/.test(css) && /room-chrome\{[^}]*z-index:\s*40/s.test(css),
  "room-chrome stacks above body so channel menu stays clickable"
);
assert.ok(
  /tvBodyCluster === "si" \? "si" : "chat"/.test(roomJs) ||
    /tvSwitchCluster\(tvBodyCluster/.test(roomJs),
  "ArrowDown from chrome restores last body cluster"
);
assert.ok(
  /isLandscapeChrome\(\)\s*return "row"/.test(roomJs.replace(/\s+/g, " ")) ||
    /if \(isLandscapeChrome\(\)\) return "row"/.test(roomJs),
  "landscape chrome axis is row (incl. android/TV)"
);
assert.ok(
  /flex:0 0 var\(--ct-si-w,60%\)/.test(css) &&
    /data-layout="split"\] \.si-panel\.si-expanded/.test(css),
  "landscape split SI uses ~60% width / full height"
);
{
  const focusSi = roomJs.slice(roomJs.indexOf("function focusSi()"), roomJs.indexOf("function releaseComposerHold()"));
  assert.ok(
    /aiPanel\.contains\(aeSi\)/.test(focusSi),
    "TV focusSi keeps focus already inside the SI (Select on ct-affirm must not jump to the menu)"
  );
}
assert.ok(
  /\[tabindex\]:not\(\[tabindex="-1"\]\):not\(\[data-role="history"\]\)/.test(roomJs),
  "TV D-pad skips the focusable chat log"
);

assert.ok(
  /ArrowLeft/.test(builtins) && /ct-car-card/.test(builtins),
  "carousel cards support arrow Left/Right focus move"
);
assert.ok(/ArrowUp/.test(builtins) && /ArrowDown/.test(builtins), "carousel handles Up/Down");

assert.ok(
  /data-tv="1"/.test(css) || /\[data-tv="1"\]/.test(css),
  "TV focus ring CSS present"
);

const sandbox = {
  window: {},
  document: { documentElement: { getAttribute: () => null } },
  localStorage: {
    _d: {},
    getItem(k) {
      return this._d[k] || null;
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
};
sandbox.globalThis = sandbox;
sandbox.window = sandbox;
vm.runInNewContext(roomJs, sandbox);
const Room = sandbox.CleverTreeRoom || sandbox.window.CleverTreeRoom;
assert.ok(Room && Room.pickSpatialFocusTarget, "CleverTreeRoom.pickSpatialFocusTarget");

/* 2×2 grid — Down from top-left must go to bottom-left, not top-right. */
const grid = [
  { left: 0, top: 0, width: 100, height: 100 },
  { left: 120, top: 0, width: 100, height: 100 },
  { left: 0, top: 120, width: 100, height: 100 },
  { left: 120, top: 120, width: 100, height: 100 },
];
assert.strictEqual(
  Room.pickSpatialFocusTarget(grid, 0, 0, 1),
  2,
  "Down from (0,0) → (0,1)"
);
assert.strictEqual(
  Room.pickSpatialFocusTarget(grid, 0, 1, 0),
  1,
  "Right from (0,0) → (1,0)"
);
assert.strictEqual(
  Room.pickSpatialFocusTarget(grid, 1, 0, 1),
  3,
  "Down from (1,0) → (1,1)"
);
assert.strictEqual(
  Room.pickSpatialFocusTarget(grid, 2, 0, -1),
  0,
  "Up from (0,1) → (0,0)"
);
assert.strictEqual(
  Room.pickSpatialFocusTarget(grid, 0, 0, -1),
  -1,
  "Up from top row → none"
);
assert.strictEqual(
  Room.pickHorizontalWrapTarget(grid, 1, 1),
  0,
  "Right wrap on top row → leftmost"
);
/* Far diagonal must not steal Up — forces cluster exit to chrome. */
const wide = [
  { left: 0, top: 0, width: 80, height: 80 },
  { left: 400, top: 200, width: 80, height: 80 },
];
assert.strictEqual(
  Room.pickSpatialFocusTarget(wide, 1, 0, -1),
  -1,
  "Up from right column ignores far-left diagonal"
);

console.log("test_room_tv_nav.js: ok");

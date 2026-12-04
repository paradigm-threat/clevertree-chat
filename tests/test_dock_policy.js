/**
 * Smoke: dock allowlist / coerce / chrome-axis helpers (mirrors room + launcher).
 * Run: node tests/test_dock_policy.js
 */
"use strict";

function allowedDocks(w, h) {
  var landscape = w > h;
  var shortH = h <= 560 || (landscape && h <= 560);
  var narrow = w <= 899;
  if (shortH || (landscape && narrow)) {
    return ["left", "right", "fullscreen"];
  }
  if (narrow && !landscape) {
    return ["top", "bottom", "fullscreen"];
  }
  return ["fullscreen", "right", "left", "bottom", "top"];
}

function coerceDock(dock, w, h) {
  var VALID = ["fullscreen", "right", "left", "bottom", "top"];
  var d = VALID.indexOf(dock) >= 0 ? dock : "fullscreen";
  var allow = allowedDocks(w, h);
  if (allow.indexOf(d) >= 0) return d;
  if (allow.indexOf("bottom") >= 0) return "bottom";
  if (allow.indexOf("right") >= 0) return "right";
  return allow[0] || "fullscreen";
}

function desiredChromeAxis(opts) {
  var shell = String((opts && opts.shell) || "").toLowerCase();
  var mode = String((opts && opts.mode) || "").toLowerCase();
  var nodock = !!(opts && opts.nodock);
  var dock = String((opts && opts.dock) || "").toLowerCase();
  if (dock === "left" || dock === "right") return "stack";
  if (dock === "top" || dock === "bottom") return "row";
  /* Landscape / wide → row even on android/ios/nodock (TV full-height SI). */
  var width = (opts && opts.width) || 1024;
  var height = (opts && opts.height) || 800;
  var landscapeWide =
    width >= 900 || (width >= 600 && width > height);
  if (landscapeWide) return "row";
  if (shell === "android" || shell === "ios" || nodock || mode === "sidepanel") {
    return "stack";
  }
  return "stack";
}

function assert(cond, msg) {
  if (!cond) throw new Error(msg || "assert failed");
}

assert(allowedDocks(390, 844).join() === "top,bottom,fullscreen", "portrait mobile");
assert(allowedDocks(844, 390).join() === "left,right,fullscreen", "landscape short");
assert(allowedDocks(1280, 800).indexOf("left") >= 0, "desktop has left");
assert(coerceDock("left", 390, 844) === "bottom", "coerce left→bottom on portrait");
assert(coerceDock("top", 844, 390) === "right", "coerce top→right on landscape");
assert(coerceDock("fullscreen", 1280, 800) === "fullscreen", "fullscreen stays");

assert(
  desiredChromeAxis({ shell: "android", width: 400, height: 800 }) === "stack",
  "android portrait stack"
);
assert(
  desiredChromeAxis({ shell: "android", width: 1920, height: 1080 }) === "row",
  "android/TV landscape row"
);
assert(
  desiredChromeAxis({ nodock: true, width: 1280, height: 720 }) === "row",
  "nodock landscape row"
);
assert(
  desiredChromeAxis({ nodock: true, dock: "bottom" }) === "row",
  "bottom dock still row"
);
assert(desiredChromeAxis({ mode: "sidepanel", width: 400, height: 800 }) === "stack", "sidepanel portrait stack");
assert(desiredChromeAxis({ dock: "left" }) === "stack", "left dock stack");
assert(desiredChromeAxis({ dock: "right" }) === "stack", "right dock stack");
assert(desiredChromeAxis({ dock: "top" }) === "row", "top dock row");
assert(desiredChromeAxis({ dock: "bottom" }) === "row", "bottom dock row");
assert(desiredChromeAxis({ dock: "fullscreen", width: 1200 }) === "row", "fullscreen wide row");
assert(
  desiredChromeAxis({ dock: "fullscreen", width: 400, height: 800 }) === "stack",
  "fullscreen narrow stack"
);

console.log("test_dock_policy: ok");

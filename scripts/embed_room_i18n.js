#!/usr/bin/env node
/**
 * Embed fronts/room/i18n/{index,en,he,...}.json into fronts/room/i18n.js
 * so WebView / file:// / offline boots work without a fetch.
 * JSON files remain the editable source of truth for translators.
 */
const fs = require("fs");
const path = require("path");

const root = path.join(__dirname, "..");
const i18nDir = path.join(root, "fronts/room/i18n");
const i18nJs = path.join(root, "fronts/room/i18n.js");

const index = JSON.parse(fs.readFileSync(path.join(i18nDir, "index.json"), "utf8"));
const embedded = { index };
for (const row of index) {
  const code = String(row.code || "").trim();
  if (!code) continue;
  const packPath = path.join(i18nDir, code + ".json");
  if (fs.existsSync(packPath)) {
    embedded[code] = JSON.parse(fs.readFileSync(packPath, "utf8"));
  }
}

let src = fs.readFileSync(i18nJs, "utf8");
const markerStart = "/* <embedded-packs> */";
const markerEnd = "/* </embedded-packs> */";
const block =
  markerStart +
  "\n  var EMBEDDED_PACKS = " +
  JSON.stringify(embedded, null, 2) +
  ";\n" +
  markerEnd;

if (src.includes(markerStart) && src.includes(markerEnd)) {
  src = src.replace(
    /\/\* <embedded-packs> \*\/[\s\S]*?\/\* <\/embedded-packs> \*\//,
    () => block
  );
} else {
  src = src.replace(/"use strict";\n/, '"use strict";\n\n' + block + "\n");
}
if (
  !src.includes("builtins = builtins || EMBEDDED_PACKS") &&
  !src.includes('typeof EMBEDDED_PACKS !== "undefined"')
) {
  src = src.replace(
    "var packs = Object.create(null);",
    'if (!builtins && typeof EMBEDDED_PACKS !== "undefined") builtins = EMBEDDED_PACKS;\n  var packs = Object.create(null);'
  );
}
// Collapse repeated fallback lines left by older runs of this script.
src = src.replace(
  /(  if \(!builtins && typeof EMBEDDED_PACKS !== "undefined"\) builtins = EMBEDDED_PACKS;\n)+/,
  "$1"
);
fs.writeFileSync(i18nJs, src);

// English fallback inside clevertree-room.js for hosts that skip i18n.js.
const roomJs = path.join(root, "fronts/room/clevertree-room.js");
let roomSrc = fs.readFileSync(roomJs, "utf8");
const enStart = "/* <embedded-en> */";
const enEnd = "/* </embedded-en> */";
if (!roomSrc.includes(enStart) || !roomSrc.includes(enEnd)) {
  throw new Error("clevertree-room.js is missing the <embedded-en> markers");
}
const enBlock =
  enStart + "\n  var EN_STRINGS = " + JSON.stringify(embedded.en || {}) + ";\n  " + enEnd;
roomSrc = roomSrc.replace(/\/\* <embedded-en> \*\/[\s\S]*?\/\* <\/embedded-en> \*\//, () => enBlock);
fs.writeFileSync(roomJs, roomSrc);
console.log(
  "Embedded language packs into i18n.js:",
  Object.keys(embedded)
    .filter((k) => k !== "index")
    .join(", ")
);

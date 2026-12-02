#!/usr/bin/env bash
# Build the Chrome Web Store upload ZIP for the Clevertree Chat MV3 extension.
#
# Differs from scripts/pack_extension.sh (the Load-unpacked download):
#   - manifest.json is at the ZIP ROOT (Store requirement; no wrapper folder)
#   - no INSTALL.txt, no legacy networker/ mirror (unreferenced)
#   - Store-safe manifest: description <= 132 chars, no localhost/127.0.0.1
#   - does NOT run sync_extension_room.sh (never mutates the working tree)
#
# Usage: bash scripts/pack_extension_webstore.sh
# Output: dist/chrome-web-store/clevertree-chat-<version>-webstore.zip
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$ROOT/fronts/extension"
OUT_DIR="$ROOT/dist/chrome-web-store"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

mkdir -p "$OUT_DIR" "$STAGE/icons" "$STAGE/lib" "$STAGE/data"

# Fail if the extension copy of the room drifted from fronts/room (stale Store build).
if ! diff -rq --exclude=README.md "$ROOT/fronts/room" "$SRC/room" >/dev/null; then
  echo "ERROR: fronts/extension/room is out of sync with fronts/room." >&2
  echo "Run: bash scripts/sync_extension_room.sh  (then re-run this script)" >&2
  exit 1
fi

cp "$SRC/background.js" "$SRC/identity-hub.js" "$SRC/networker-batch.js" \
  "$SRC/sidepanel.html" "$SRC/sidepanel.css" "$SRC/sidepanel.js" \
  "$SRC/options.html" "$SRC/options.js" "$SRC/inject-id.js" \
  "$SRC/content-nextdoor.js" "$STAGE/"
[[ -f "$SRC/normalize-url.js" ]] && cp "$SRC/normalize-url.js" "$STAGE/"
cp "$SRC/icons/"*.png "$STAGE/icons/"
cp -a "$SRC/room" "$STAGE/"
cp -a "$SRC/lib/." "$STAGE/lib/"
cp -a "$SRC/data/." "$STAGE/data/"

# Store-safe manifest (source manifest is left untouched).
node - "$SRC/manifest.json" "$STAGE/manifest.json" <<'NODE'
const fs = require("fs");
const [src, dst] = process.argv.slice(2);
const m = JSON.parse(fs.readFileSync(src, "utf8"));
const dev = (u) => /^http:\/\/(localhost|127\.0\.0\.1)\//.test(u);
m.description =
  "Public help chat on any website: side panel room plus AI-organized findings. Optional Networker gather in Options.";
if (m.description.length > 132) {
  throw new Error(`description is ${m.description.length} chars (max 132)`);
}
for (const cs of m.content_scripts || []) cs.matches = cs.matches.filter((u) => !dev(u));
m.content_scripts = (m.content_scripts || []).filter((cs) => cs.matches.length);
if (m.externally_connectable) {
  m.externally_connectable.matches = m.externally_connectable.matches.filter((u) => !dev(u));
}
fs.writeFileSync(dst, JSON.stringify(m, null, 2) + "\n");
NODE

VERSION="$(node -p "require('$STAGE/manifest.json').version")"
ZIP="$OUT_DIR/clevertree-chat-${VERSION}-webstore.zip"
rm -f "$ZIP"
(cd "$STAGE" && zip -qr -X "$ZIP" .)

# Sanity: manifest at root, all manifest-referenced files present.
node - "$STAGE" <<'NODE'
const fs = require("fs"), path = require("path");
const dir = process.argv[2];
const m = JSON.parse(fs.readFileSync(path.join(dir, "manifest.json"), "utf8"));
const refs = new Set([
  m.background?.service_worker, m.side_panel?.default_path, m.options_ui?.page,
  ...Object.values(m.icons || {}), ...Object.values(m.action?.default_icon || {}),
  ...(m.content_scripts || []).flatMap((c) => c.js || []),
].filter(Boolean));
const missing = [...refs].filter((f) => !fs.existsSync(path.join(dir, f)));
if (missing.length) { console.error("Missing files:", missing); process.exit(1); }
console.log(`manifest OK: v${m.version}, ${refs.size} referenced files present`);
NODE

echo "Wrote $ZIP ($(wc -c <"$ZIP") bytes)"
unzip -l "$ZIP" | tail -n +1 | head -12

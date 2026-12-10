#!/usr/bin/env bash
# Copy fronts/room into fronts/extension/room so Load unpacked works.
# Chromium only serves files inside the extension root — ../room is blocked.
# Also refreshes Networker Nextdoor gather engine from myproblem/extensions/capture when present.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$ROOT/fronts/room"
DST="$ROOT/fronts/extension/room"
# Keep offline-bootable packs in i18n.js aligned with i18n/*.json
node "$ROOT/scripts/embed_room_i18n.js"

mkdir -p "$DST/themes"
cp "$SRC/tokens.css" "$SRC/clevertree-room.css" "$SRC/clevertree-room.js" \
  "$SRC/context-tags.js" "$SRC/url-chips.js" "$SRC/channel-route.js" "$SRC/chat-launcher.js" \
  "$SRC/clevertree-ces.js" "$SRC/channel-policy.json" \
  "$SRC/media-controller.js" "$SRC/ct-builtins.js" "$SRC/music-library.js" "$SRC/watch-together.js" "$SRC/network-library.js" \
  "$SRC/known-servers.js" "$SRC/soulseek-adapter.js" "$SRC/external-networks.json" "$SRC/ct-geo.js" \
  "$SRC/guest-nicks.js" "$SRC/guest-nicks.json" \
  "$SRC/tracked-problems.demo.json" "$SRC/stream-playback.js" \
  "$SRC/i18n.js" \
  "$DST/"
# keep live/embed HTML (script tags) in sync when present under extension room
for html in live.html embed.html; do
  if [[ -f "$SRC/$html" ]]; then
    cp "$SRC/$html" "$DST/$html"
  fi
done
cp -a "$SRC/themes/." "$DST/themes/"
mkdir -p "$DST/i18n"
cp -a "$SRC/i18n/." "$DST/i18n/"
# #web front-door SI panel (+ future per-channel panels under si/)
if [[ -d "$SRC/si" ]]; then
  mkdir -p "$DST/si"
  cp -a "$SRC/si/." "$DST/si/"
fi
echo "Synced $SRC → $DST"

CAPTURE="${ROOT}/../myproblem/extensions/capture"
EXT="$ROOT/fronts/extension"
if [[ -d "$CAPTURE" ]]; then
  mkdir -p "$EXT/lib" "$EXT/data"
  cp "$CAPTURE/lib/scrub.js" "$CAPTURE/lib/topics.js" \
    "$CAPTURE/lib/external-id.js" "$CAPTURE/lib/media-idb.js" \
    "$CAPTURE/lib/social-hosts.js" \
    "$EXT/lib/"
  cp "$CAPTURE/data/"*.json "$EXT/data/"
  cp "$CAPTURE/content.js" "$EXT/content-nextdoor.js"
  echo "Synced Networker gather engine from $CAPTURE"
fi

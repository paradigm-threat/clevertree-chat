#!/usr/bin/env bash
# Sync fronts/room → ClevertreeRoom SPM resources (mirrors Android syncRoomAssets).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SRC="${ROOT}/fronts/room"
DEST="${ROOT}/ios/ClevertreeRoom/Sources/ClevertreeRoom/Resources/clevertree-room"

if [[ ! -d "$SRC" ]]; then
  echo "error: missing room fronts at $SRC" >&2
  exit 1
fi

node "${ROOT}/scripts/embed_room_i18n.js"

rm -rf "$DEST"
mkdir -p "$DEST/themes"

FILES=(
  live.html
  embed.html
  tokens.css
  clevertree-room.css
  clevertree-room.js
  context-tags.js
  url-chips.js
  channel-route.js
  channel-policy.json
  chat-launcher.js
  clevertree-ces.js
  media-controller.js
  ct-builtins.js
  music-library.js
  watch-together.js
  network-library.js
  known-servers.js
  soulseek-adapter.js
  external-networks.json
  ct-geo.js
  guest-nicks.js
  guest-nicks.json
  stream-playback.js
  tracked-problems.demo.json
  i18n.js
)

for f in "${FILES[@]}"; do
  if [[ -f "$SRC/$f" ]]; then
    cp -a "$SRC/$f" "$DEST/$f"
  else
    echo "warn: missing $SRC/$f" >&2
  fi
done

if [[ -d "$SRC/themes" ]]; then
  cp -a "$SRC/themes/." "$DEST/themes/"
fi

if [[ -d "$SRC/i18n" ]]; then
  mkdir -p "$DEST/i18n"
  cp -a "$SRC/i18n/." "$DEST/i18n/"
fi

if [[ -d "$SRC/si" ]]; then
  mkdir -p "$DEST/si"
  cp -a "$SRC/si/." "$DEST/si/"
fi

COUNT="$(find "$DEST" -type f | wc -l | tr -d ' ')"
echo "Synced fronts/room → $DEST ($COUNT files)"
find "$DEST" -type f | sort | sed 's|^|  |'

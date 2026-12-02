# Portable site chrome + chat SoT

## Chat UI (one version)

Canonical: [`fronts/room/`](../fronts/room/)

- `CleverTreeRoom.mount` / `ClevertreeChatLauncher`
- Thin CEs: `clevertree-ces.js` → `<clevertree-room>`, `<clevertree-chat-dock>`
- Extension copies via `scripts/sync_extension_room.sh` (not a fork)

Load from `https://clevertree.chat/fronts/room/…`.

### Intelligent docking + shared header

- **Launcher shell** is position-only (no outer title bar). Dock controls live in the room’s shared header.
- **Edge docks** (`left`/`right`/`top`/`bottom`) must leave the rest of the page **scrollable and clickable**. Scroll-lock (`overflow:hidden` on `html`/`body`) applies **only** for `fullscreen`.
- **Viewport allowlist:** portrait mobile → top/bottom/fullscreen; short/landscape → left/right/fullscreen; tall desktop → all edges.
- **Chrome axis:** side docks + extension/Android → vertical stack; top/bottom docks → horizontal row; fullscreen follows width MQ.
- **Shared header:** Menu · Layout/Theme/Lang/Hide chat/Hide SI/Dock · title + single `#channel` picker (no duplicate hash).
- **Non-dockable shells:** `mode=sidepanel` / `shell=android` / `nodock` → stack, hide dock/maximize/close.
- **Border resize** on the free inner edge of side/top/bottom docks (persisted per edge).

### Host stacking (no site compensation)

Inline embeds use `z-index:auto`. Maximized / edge-docked raise fixed + high z-index and portal to `document.body` so host headers stay covered without Flashback/myproblem-specific stack CSS. Hosts keep layout (header offset, mount size); leave room `z-index` alone. Detail: [`fronts/room/README.md`](../fronts/room/README.md#host-integration-stacking).

## Bottom overlay (one version)

Canonical: [`fronts/site-chrome/`](../fronts/site-chrome/)

- `<pt-bottom-overlay>` — Top → Chat → AI → Play → Settings
- Events: `pt-overlay:top|chat|ai|play|pause|stop|seek|settings|…`
- Hosts wire TTS / Site AI / chat; overlay is UI only

## PT wiring

- One IRC channel `#pt`; topics from `chat/topics.json` → trailing `[[t:N]]`
- Never page-path tags
- Chat entry = overlay Chat button (header Chat removed)
- `/chat` = placeholder

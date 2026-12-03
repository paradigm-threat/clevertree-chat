# Clevertree public IRC room UI

Shared room chrome for web embed, full page, Relay side panel, and the Android AAR ([`docs/android-room.md`](../../docs/android-room.md)).

- **Demo embed:** [`embed.html`](embed.html) (seed messages)
- **Production / APK shell:** [`live.html`](live.html) — query `channel`, `api`, `title`, `collection`, `topic`, `theme`, `ai` (no seeds)
- **Channel policy:** [`channel-policy.json`](channel-policy.json) — `network_channels` (`#web`, `#ga-general`, `#il-general`, `#staff`, `#alerts`) ship in every picker; repos with `listed: false` (Flashback, PT, SongWalker, SNESology, Staff) appear only when the host passes `channel` / `data-channel` / `siteChannels` (Staff is also a network channel)
- **`#web` SI panel:** [`si/web/panel.md`](si/web/panel.md) — front-door routing desk (regions + new-channel requests)
- **`#staff` SI panel:** [`si/staff/panel.md`](si/staff/panel.md) — ops desk + live `<ct-health>` / `<ct-mcp-auth>` (MCP)
- **`#inbox` SI panel:** [`si/inbox/panel.md`](si/inbox/panel.md) — admin `<ct-mail>` via MCP `mail_*`

- **Chat server:** room menu → Settings (`localStorage` `clevertree.room.apiBase.v1`, default `api.clevertree.chat`)
- **Add channel / search:** icon + Search in the channel menu; LIST/WHO on the connected host (Channels | People). People open Direct `@nick` (`clevertree.room.queries.v1`). Custom channels: `clevertree.room.customChannels.v1` (no per-channel server)
- **First post:** soft-claim + Ergo NICK registration ([`docs/nicks.md`](../../docs/nicks.md)); DMs are real IRC PMs (SI panel hidden)

## Language packs (Hebrew + English)

Shared UI copy lives under [`i18n/`](i18n/) (`en.json`, `he.json`, `index.json`). The loader is [`i18n.js`](i18n.js).

- Settings **Language** select: **Default** | pack codes (en / he). Default clears `localStorage.clevertree.room.lang` and follows page attribute then OS/browser. Explicit pack writes that key.
- Resolve order: mount/query `lang` (not Default) → saved pack pref → **page default** (`defaultLang` / meta) → browser/device locale → `en`.
- Page default (e.g. a Hebrew landing page): `<meta name="clevertree:default-lang" content="he">`, mount `{ defaultLang: "he" }`, `?defaultLang=he` on `live.html` / `embed.html`, or Android/iOS `ClevertreeRoomConfig(defaultLang = "he")`.
- Per-line Translate / Show original uses **active UI lang vs message script only** — other cached `translations[lang]` rows are ignored for display.
- Pack `meta.dir` drives RTL (Hebrew) without Hebrew-specific CSS branches.
- Adding a language later: drop `i18n/{code}.json`, list it in `index.json`, run `node scripts/embed_room_i18n.js` (also run by sync scripts), sync assets — no Android/iOS API rewiring.
- English remains the fallback for missing keys / unknown codes.

## Themes (independent of host)

Swappable packs under [`themes/`](themes/) (IRC-client style — base + light + dark; more packs later):

- Storage key: `clevertree.room.theme` — `system` (default / absent) | `light` | `dark`
- `.room` gets `data-theme-pref` (stored) and `data-theme` (resolved light/dark) + `color-scheme` — **not** on host `<html>`
- OS changes update the room live while pref is `system`
- Host sites (e.g. MyProblem) keep their own key (`myproblem.theme`)
- Design SoT: [`design/clevertree-chat-kit/`](../../design/clevertree-chat-kit/)

Sync copies into MyProblem at `public/chat-room/` after room UI changes (include `themes/`).

## Lazy chat (Hide / Show chat)

The room opens with the chat log, the composer, and the SI panel all visible. The page does not detect the browser extension and does not hide either column because an extension is installed.

The rail button toggles **Hide chat** / **Show chat**. That is the user's choice. It persists in `localStorage["clevertree.room.chatOpen.v1"]` (global, not per channel): `"1"` shown, `"0"` hidden, unset = first visit (default: shown). Hiding chat leaves the SI panel in place.

- All chat network activity goes through one lifecycle (`startChat` / `stopChat` / `syncChatLifecycle`, `chatWanted()` in `clevertree-room.js`): the WebSocket, channel catalog (`/api/chat` `channels`), and reconnect timers run only while chat is shown.
- Hidden on load = the room shows the SI panel and makes **zero** chat requests until the user clicks Show chat. Hiding closes the socket and cancels reconnects; showing again reconnects fresh.
- Name edits while hidden stay local (`clevertree.nick`) and are filed with the server on the next Show chat.
- The extension side panel (`surface=side`) ignores the page hide/show key. The in-page launcher always opens the in-page room.

## Maximize button

`data-role="chrome-fullscreen"` in the shared header dock tools (legacy alias `si-fullscreen`). Toggles in-page maximize only: launcher `dock=fullscreen` or embed `.ct-room-maximized` (fixed, `inset:0`, `100dvw`/`100dvh`, body scroll lock). Does **not** call the browser Fullscreen API — that hid OS chrome and broke edge docking. While maximized only `.history` and the SI panes scroll; Esc exits. Edge docks clear maximize and leave the page scrollable. Nothing is persisted.

### Host integration (stacking)

Room CSS owns stacking so hosts do **not** need site-specific `z-index` band rules:

- **Inline embed** (`.ct-room-host` without maximize/dock): `position:relative; z-index:auto` — stays under host headers.
- **Maximized / edge-docked**: `position:fixed; inset:0` (maximize) + high `z-index`, `contain:none`. The room also portals to `document.body` so a host stacking context (`isolation`, low parent `z-index`, `contain:paint`) cannot trap it under site chrome.

Hosts may keep layout only (fixed-header `padding-top`, mount height/borders, article margins). Do not re-declare room `z-index:401` / `z-index:auto` overrides — they fight this stylesheet.

## `<ct-affirm>` confirmations (ct-builtins.js)

Covers (and does not mount) its children until the viewer confirms. Allowlisted in SI markdown; its children stay sanitized markdown / other `ct-*` tags.

```html
<ct-affirm key="the-dream" kind="movie"> <ct-video src="…" label="Watch" /> </ct-affirm>
```

- Attributes: `key` (storage suffix, default `default`), `kind` (`movie` | `photo`, default copy), `title`, `body`, `label` (checkbox text), `confirm` (button text).
- Per-key ack: `localStorage["clevertree.affirm.v1.<key>"] = "1"`.
- Global opt-out: `localStorage["clevertree.affirm.disabled.v1"] = "1"` makes every `ct-affirm` a pass-through (live, incl. other tabs via `storage`). Helpers: `ClevertreeBuiltins.ctAffirmDisabled()` / `setCtAffirmDisabled(bool)` (also `ClevertreeBuiltins.affirm.*`). Host pages outside the room (e.g. Flashback park-native `hasStoredAck`) should read the same key.
- The phone/desktop card has no "never ask" shortcut. The only UI for the opt-out is the room menu drawer → Advanced → "Skip ownership / content confirmations (this device)". On Android TV (`[data-tv="1"]`, `.ct-tv`, `AndroidRoom.isTv()`, or a TV user agent) the card is a single auto-focused button; one Select sets both the per-key ack and the global opt-out.
- Event: `ct-affirm-confirm` (bubbles; `detail = { key, tv, disabled }`).

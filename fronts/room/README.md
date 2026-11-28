# Clevertree public IRC room UI

Shared room chrome for web embed, full page, Relay side panel, and the Android AAR ([`docs/android-room.md`](../../docs/android-room.md)).

- **Demo embed:** [`embed.html`](embed.html) (seed messages)
- **Production / APK shell:** [`live.html`](live.html) — query `channel`, `api`, `title`, `collection`, `topic`, `theme`, `ai` (no seeds)

## Themes (independent of host)

Swappable packs under [`themes/`](themes/) (IRC-client style — base + light + dark; more packs later):

- Storage key: `clevertree.room.theme` — `system` (default / absent) | `light` | `dark`
- `.room` gets `data-theme-pref` (stored) and `data-theme` (resolved light/dark) + `color-scheme` — **not** on host `<html>`
- OS changes update the room live while pref is `system`
- Host sites (e.g. MyProblem) keep their own key (`myproblem.theme`)
- Design SoT: [`design/clevertree-chat-kit/`](../../design/clevertree-chat-kit/)

Sync copies into MyProblem at `public/chat-room/` after room UI changes (include `themes/`).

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

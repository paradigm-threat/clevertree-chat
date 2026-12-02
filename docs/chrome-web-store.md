# Chrome Web Store listing

**Published:** [Clevertree Chat on the Chrome Web Store](https://chromewebstore.google.com/detail/clevertree-chat/pbhcpphmeikecencojgnblfkmejfmgol) (id `pbhcpphmeikecencojgnblfkmejfmgol`). Site CTAs use Add to Chrome; the load-unpacked zip on [clevertree.chat/extension](https://clevertree.chat/extension#unpacked) remains for developers.

## Build the upload ZIP

```bash
bash scripts/pack_extension_webstore.sh
# → dist/chrome-web-store/clevertree-chat-<version>-webstore.zip
```

This is **not** the same file as `downloads/clevertree-chat-extension.zip`:

| | Load-unpacked zip (`pack_extension.sh`) | Store zip (`pack_extension_webstore.sh`) |
|---|---|---|
| `manifest.json` location | inside `clevertree-chat-extension/` folder | **zip root** (Store requires this) |
| Manifest `description` | 172 chars (**over the Store's 132 limit**) | 114 chars |
| `localhost` / `127.0.0.1` entries | kept (dev) | **removed** |
| Legacy `networker/` mirror, `INSTALL.txt` | included | omitted (unreferenced) |
| Runs `sync_extension_room.sh` | yes | no — fails fast if `fronts/extension/room` drifted from `fronts/room` |

Only the Store zip's manifest is rewritten; `fronts/extension/manifest.json` is untouched. The script also checks that every file the manifest references exists in the zip.

**CRX:** not needed. The Store takes the ZIP and signs it itself. A self-made `.crx` can't be installed from outside the Store on stable Chrome, so we don't ship one.

**Re-uploads:** the Store rejects a version it has already seen. Bump `version` in `fronts/extension/manifest.json` before each new upload.

## Before you upload

1. [Developer Dashboard](https://chrome.google.com/webstore/devconsole) account ($5 one-time fee; add a verified contact email).
2. Commit your work first so the uploaded zip matches a commit (the script builds from the working tree).
3. **Screenshots** (1280×800 or 640×400, 1–5, 24-bit PNG or JPEG, no alpha). Generate with `node scripts/capture_store_screenshots.mjs` (needs a display; uses Playwright's bundled Chromium to load the unpacked extension). Output: `dist/chrome-web-store/screenshots/screenshot-1-side-panel.png`. Add more shots (Options, a Networker view) by hand if wanted.
4. Icon: 128×128 is in the zip (`icons/icon128.png`). The dashboard also asks for a 128×128 **store icon** upload; use the same file.
5. Optional promo tiles: small 440×280, marquee 1400×560.

## Listing fields (Store listing tab)

| Field | Text |
|-------|------|
| **Name** | Clevertree Chat |
| **Summary** (≤132) | Public help chat on any website: side panel room plus SI Panel. Optional Networker gather in Options. |
| **Description** | Opens a Clevertree Chat side panel for the site you are on. Ask for help or share advice in a public room. AI organizes findings (it does not vote or pick winners). On MyProblem and similar product sites you join the product channel; elsewhere you join the shared public room with domain attribution only (never the page path). Optional Networker tools live in Options (off by default) so people who already help in neighborhood groups can gather visible posts into a private scrubbed queue — never auto-post. The website room at myproblem.app stays available without the extension. |
| **Category** | Social & Communication |
| **Language** | English |
| **Homepage URL** | https://clevertree.chat/extension |
| **Support URL** | https://clevertree.chat |

Do not claim per-domain private debates or always-on Networker.

## Privacy tab

| Field | Answer |
|-------|--------|
| **Single purpose** | Show a public help chat room (with SI Panel) in a browser side panel on any website. |
| **Privacy policy URL** | https://myproblem.app/privacy  (`clevertree.chat/privacy` currently returns 404 — add one there or keep using this URL) |
| **Remote code** | **No.** All JS ships in the package. The extension fetches *data* only (Nextdoor selector JSON from `myproblem.app`, radio channel list JSON). |
| **Data usage** | Check: **Website content** (only when the user turns on Networker and runs Gather; posts are scrubbed first) and **Personally identifiable information / user-generated content** (chat messages and the chosen nickname the user posts). Do **not** claim "authentication info" or "location". |
| **Certify** | Not sold to third parties; not used for unrelated purposes; not used for creditworthiness/lending. |

## Permission justifications (Privacy tab → each permission)

| Permission | Justification to paste |
|------------|------------------------|
| `sidePanel` | Hosts the chat room beside the page. This is the core UI. |
| `storage` | Saves the user's theme, nickname, and Networker on/off setting locally. |
| `tabs` | Reads the active tab's URL to pick the chat channel and domain tag (domain only; page paths are never sent). |
| `activeTab` | Lets the user's click on the toolbar icon act on the current page. |
| `scripting` | Injects the Networker gather script into a Nextdoor tab only after the user turns on Networker and presses Gather. |
| `clipboardWrite` | "Copy" buttons for message text and links in the room. |
| Host `api.clevertree.chat` (https + wss) | Chat API and WebSocket. |
| Host `*.relaygateway.net` (https + wss) | Backup chat mirrors. |
| Host `myproblem.app` | Product channel + Networker selector/upload endpoints. |
| Host `nextdoor.com`, `*.nextdoor.com`, `*.nextdoor-media.com`, `*.ndimg.com` | Networker reads posts/images the user is already viewing on Nextdoor. Off by default. |

### Review-risk notes

- **Nextdoor access is the most likely thing to draw questions.** It is optional and user-initiated, and the justification above says so. If review pushes back, the fallback is shipping the Store build without the Nextdoor `host_permissions`, `content_scripts`, and `scripting` permission (Networker stays in the unpacked download only). That would need a second manifest transform in `pack_extension_webstore.sh`.
- `tabs` + `activeTab` overlap somewhat; keep both unless a reviewer asks to trim.
- Content scripts only run on Clevertree-family domains (plus Nextdoor); not `<all_urls>`. That keeps review in the faster tier.

## Upload steps

1. Dashboard → **Add new item** → upload the Store zip from `dist/chrome-web-store/`.
2. Fill **Store listing** and **Privacy** tabs from the tables above; add screenshots + icon.
3. **Distribution**: Public (or Unlisted for a soft launch), all regions.
4. **Submit for review**. Expect roughly 1–7 days for a first listing.
5. After approval, keep the Store URL on [extension/index.html](../extension/index.html) and MyProblem's `/extension` page (both already point at the listing above).

## Confidence

High for a side-panel MV3 listing when the copy matches the IRC + `#web` behavior. Main uncertainty is the Nextdoor host access (see risk notes).

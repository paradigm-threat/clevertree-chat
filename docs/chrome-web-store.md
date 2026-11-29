# Chrome Web Store listing

Unpacked zip download already ships from [clevertree.chat/extension](https://clevertree.chat/extension). Store listing is optional distribution; the product works via Load unpacked or the zip.

## Preconditions

1. [Chrome Web Store Developer Dashboard](https://chrome.google.com/webstore/devconsole) account ($5 one-time).
2. Packaged zip from this repo: `bash scripts/pack_extension.sh` → `downloads/clevertree-chat-extension.zip`.
3. 128×128 icon (already in `fronts/extension/icons/icon128.png`).
4. At least one 1280×800 or 640×400 screenshot of the side panel on a real site.

## Listing copy (draft)

| Field | Text |
|-------|------|
| **Name** | Clevertree Chat |
| **Summary** | Public help chat on any website — side panel room plus AI-organized findings. Optional Networker gather. |
| **Description** | Opens a Clevertree Chat side panel for the site you are on. Ask for help or share advice in a public room. AI organizes findings (it does not vote or pick winners). On MyProblem and similar product sites you join the product channel; elsewhere you join the shared public room with domain attribution only (never the page path). Optional Networker tools live in Options (off by default) so people who already help in neighborhood groups can gather visible posts into a private scrubbed queue—never auto-post. Developer preview until this Store listing is approved; the website room at myproblem.app stays available without the extension. |
| **Category** | Social / Productivity |
| **Language** | English |

## Permissions justification

| Permission | Why |
|------------|-----|
| `sidePanel` | Host the IRC + SI debate board beside the page |
| `storage` | Networker flag + theme preference |
| `tabs` | Read the active tab URL for channel routing / domain tag |
| Host `https://api.clevertree.chat/*` | WebSocket + API |

## Upload steps

1. Dashboard → **New item** → upload `clevertree-chat-extension.zip`.
2. Fill store listing (copy above) + screenshots + icon.
3. Privacy: single purpose (public IRC debate board); no remote code; data sent only to `api.clevertree.chat`.
4. Submit for review. Expect 1–7 days for a first listing.
5. After approval, update [extension/index.html](../extension/index.html) to link the Store URL.

## Confidence

High for side-panel MV3 listing if copy matches the IRC+#web behavior. Do not claim per-domain private debates or always-on Networker.

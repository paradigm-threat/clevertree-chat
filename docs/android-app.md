# Clevertree Chat Android app

Standalone APK (`:clevertree-app`) built on the embeddable [`clevertree-room`](./android-room.md) AAR.

## Product shape

- Fullscreen **universal room `#web`** — the **same channel** as [clevertree.chat/chat](https://clevertree.chat/chat).
- **No separate onboarding.** The room composer starts **expanded** (most of the screen) with suggestion chips / placeholder asks; after the first send it collapses to the bottom bar; tap to expand again.
- Guest forest nicknames mint on first post if the name field is empty — see [`nicks.md`](./nicks.md).
- Assigned product embeds (Paradigm Threat `#pt`, MyProblem `#ga-general`, …) stay channel-policy driven; Clevertree Chat site + app always use `#web`.

## Build

```bash
cd android
./gradlew :clevertree-app:assembleDebug
./gradlew :clevertree-app:assembleRelease
```

Outputs: `clevertree-app/build/outputs/apk/{debug,release}/`.

CI job **Android room AAR** also assembles the APK and uploads artifact `clevertree-chat-apk`.

## Install (device)

Rebuild after any `fronts/room` change — Gradle `syncRoomAssets` bundles the room UI into the AAR/APK. A stale APK will miss Direct messages, Search People, and Settings.

```bash
cd android
./gradlew :clevertree-app:assembleDebug
adb -s <device> install -r clevertree-app/build/outputs/apk/debug/clevertree-app-debug.apk
```

Activity: `chat.clevertree/.app.MainActivity`. Do not auto-launch after install unless you intend to; use the launcher / Leanback row on TV.

LAN watch-together device smoke (two authorized adb devices): `npm run smoke:watch-lan` — see [`watch-together.md`](./watch-together.md).

## Local IRC notifications (APK)

While the app process holds a live WebSocket (no FCM):

1. Open the room menu → **Notifications**.
2. Turn on **Enable alerts** (grants `POST_NOTIFICATIONS` on Android 13+).
3. Check channels / Direct `@nick` rows to alert on, or use **Select all** / **Clear all**.
4. Leave that channel (or press Home) so the room is not focused-and-visible; inbound IRC lines for opted-in topics raise a local notification. Tap opens the app on that channel when possible.

See [`mobile-and-notifications.md`](./mobile-and-notifications.md).

## Fleet mail via Direct `@relay-ops`

While the app is open (visitor IRC + WS stay up — no background IRC / FCM):

1. **Settings** → confirm chat server (`https://api.clevertree.chat`).
2. **Identity** → reclaim/unlock nick **`clevertree`** with the NickServ / admin passphrase. **Remember this device** uses a WebAuthn passkey + host session (never stores the passphrase). Many Android WebViews lack passkeys — expect to enter the passphrase each session until a native Credential Manager bridge ships. Soft-claim guests cannot take that reserved nick.
3. **Search → People** (or add channel) → open Direct **`@relay-ops`** (SI panel hides in DM mode).
4. In the DM thread: `!mail list` / `!mail latest`, then `!mail read <id>` for the body (capped ~1.5–2KB). Auth is Ergo **`account=clevertree`** after NickServ IDENTIFY on the visitor session.

`relay-ops` on pub1 (`RELAY_OPS_MAIL_IRC=1`, colocated with chat-host) delivers mail DMs; Channel `!mail` is ignored; guest nicks do not get bodies. OS push notifications are out of scope — see [`mobile-and-notifications.md`](./mobile-and-notifications.md).

## Android TV remote

The APK declares optional Leanback + `LEANBACK_LAUNCHER`. On television / leanback devices (or intent extra `tv=true`), the room loads with `tv=1`:

| Control | Action |
|---|---|
| D-pad Left / Right | Move between SI panel and chat/composer; within a cluster, step focusables |
| D-pad Up / Down | Move among focusables in the active cluster (carousel cards, playlist ▶, Send, …) |
| Select / Center | Activate focused control |
| Back / Esc | Close menu or leave draft → return focus to SI |
| Media play/pause / next / prev | Drive `ClevertreeMediaController` / playlist transport |
| Record audio tool | Existing clip upload → host Whisper (queue / inbox; no intake bypass) |

While **native cinema** (libVLC) is up, the room WebView is hidden and D-pad targets the player instead:

| Control | Action |
|---|---|
| D-pad Up / Down | Open transport bar (further presses move focus) |
| D-pad Left / Right | Seek ±30s when bar hidden; move focus when bar open |
| Select / Center | Play/pause when bar hidden; activate focused control when open |
| Back | Dismiss bar first; stop cinema on the next Back |
| Blue / Zoom | Fit ↔ Fill · Green / Captions / Info | cycle Subs |

Phone / touch builds omit `tv=1` and keep the previous composer autofocus behavior. Tap the video for the same transport bar.

## MyProblem

MyProblem no longer ships a standalone APK. Web embeds Clevertree Chat. Archived MyProblem APK: git tag `archive/android-testmode-2026-11-27` on the myproblem repo.

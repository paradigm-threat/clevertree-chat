# Mobile and notifications (IRC vs push)

**Product rule:** Ergo IRC is the source of truth for **live chat while connected**. OS push is **not** a second chat transcript. Phones do **not** keep a background IRC session.

## Connected (foreground / open room)

```
Browser or WebView  --WSS-->  chat-edge or Clevertree room host  --IRC-->  Ergo
```

- Instant delivery only while the page/app holds a live WebSocket.
- Battery cost ≈ any chat app with an open socket (radio keepalive). Acceptable while the user is in the room.
- On open, hydrate via CHATHISTORY / `/chat/api/history` once — **not** a continuous background poll.

## Background (app suspended / tab discarded)

| Approach | Status | Notes |
|----------|--------|--------|
| Keep IRC/WS alive in background | **Do not** | iOS/Android suspend WebViews; Doze kills sockets; App Store policy rejects fake VoIP/FGS for chat |
| Poll `/chat/api/history` in background | **Do not** | Wastes battery; still misses push-style wake |
| Service Worker `push` for chat | **Not implemented** | PWA SW today = shell cache + outbox flush only |
| OS push (Web Push / FCM / APNs) | **Deferred** | If added: **sparse wake + deep link** (“open #pt”), then catch up via CHATHISTORY |

**iOS v0.1** (`ios/docs/HANDOFF.md`): no background modes, no push.  
**Android APK**: INTERNET, media, and **`POST_NOTIFICATIONS`** for **local** IRC alerts (no FGS, no FCM).

### Android local alerts (while connected)

- Settings → **Notifications** (APK WebView only, when `AndroidRoom` is present): master **Enable alerts**, per-channel / Direct checkboxes, **Select all** / **Clear all**.
- Prefs: `localStorage` `clevertree.room.channelAlerts.v1` (`{ enabled, channels }`).
- Live `post.live` / `privmsg` → `AndroidRoom.notifyMessage` when the topic is opted in, the message is not from self/bots/history, and the user is **not** already focused on that topic with the document visible.
- Notifications are ordinary status-bar locals (channel id `clevertree.chat`). Tap deep-links via launcher intent `channel` extra.
- The room does **not** tear down the WebSocket on `visibilitychange` today; leaving it up while the process lives is what allows alerts after Home / screen-off until the OS kills the app. Still **not** always-on push.

## Reconnect policy

- While the room is **visible**, reconnect with **exponential backoff** (not a fixed 800ms hammer on flaky mobile networks).
- Product intent for browsers: when the room is **hidden/stopped**, prefer closing the socket (not yet wired as `visibilitychange` → `stopChat` in room JS). **APK** keeps the socket for local alerts while the process is alive — do not add FCM or a foreground service as a substitute.
- Prefer park same-origin `/chat/ws` (chat-edge → Ergo); Clevertree host WSS is failover / Clevertree-origin — same Ergo plane.

## MyProblem tickets

Optional future **ticket/project** push or email is a **separate** product plane from IRC chat. It must not become a parallel chat delivery system.

## Copy guidance

- UI: “IRC connected” / “Reconnecting…” / “Offline”.
- Docs: say **room host** or **WSS adapter**, not “chat API network”.
- Never promise always-on mobile IRC delivery.

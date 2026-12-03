# Watch together (LAN group-watch)

Synced play across nearby Clevertree apps — **not** screen cast. The host advertises a CDN URL (or network locator) + playhead; peers fetch the same encoded bytes and decode locally.

The device that taps **Watch together** / `startFromMedia` is the **master**. Followers never emit playback control.

## Prefs (`clevertree.cast.v1`)

| Pref | Default | Meaning |
|---|---|---|
| `lanBroadcast` | on | Advertise when casting; discover nearby sessions |
| `notify` | on | Now-playing strip (+ Android local notification when backgrounded) |
| `autoConnect` | off | Auto Join when a LAN cast starts |
| `remoteFullscreen` | `enter` | How remotes handle host fullscreen (see below) |

### Remote fullscreen

| Value | Behavior |
|---|---|
| `enter` (default) | Remotes enter fullscreen on successful join and when the host is fullscreen. They **ignore** host exit (play until finished / user exits). |
| `mirror` | Enter **and** exit with the host. |
| `off` | No auto fullscreen; keep the user’s current view. |

Room menu → Advanced → **Watch together (LAN)** → **Remote fullscreen** (cycles the three modes).

Host sends immediate `control` with `reason: fullscreen|fullscreen_exit`. Every `start` / `control` / **heartbeat** also carries `fullscreen: true|false` so peers that missed the control still converge within ~15s.

## Protocol

JSON over UDP multicast `239.255.77.88:38472` (Android `ClevertreeLan` / iOS `clevertreeLan`) and same-origin `BroadcastChannel` for multi-tab smoke tests:

| `op` | When | Purpose |
|---|---|---|
| `start` | Host begins cast | Session + initial playhead + `fullscreen` |
| `control` | Master seek / pause / resume / fullscreen (immediate) | Force follower alignment |
| `heartbeat` | Every **15s** while hosting | Drift correction + `fullscreen` confirm |
| `stop` | Host ends cast | Tear down |

```json
{
  "v": 1,
  "type": "watch",
  "op": "control",
  "cast_id": "c-…",
  "device_id": "d-…",
  "nick": "alice",
  "title": "Optional title",
  "src": "https://…/encoded.mp4",
  "position_ms": 123456,
  "paused": false,
  "sent_at_ms": 1730000000123,
  "rate": 1,
  "fullscreen": true,
  "reason": "seek|pause|resume|tick|start|fullscreen|fullscreen_exit"
}
```

- `src` — **peer-safe** URL or locator (CDN / `smb://…` / DLNA HTTP). Never another device’s `127.0.0.1` proxy.
- `sent_at_ms` — host `Date.now()` at send time
- `rate` — `HTMLMediaElement.playbackRate` (default 1)
- `fullscreen` — host fullscreen state (sampled on every start/control/heartbeat)
- Optional `network` — SMB/DLNA handoff (`kind`, `locator`, `dlna_http`); required when playing from the network library (see [`network-library.md`](./network-library.md))

Peers drop sessions after ~**45s** without updates (3× heartbeat).

### Latency-aware soft sync

Followers compute:

- `lag_ms = clamp(now - sent_at_ms, 0…2000)` (EWMA-smoothed per `cast_id`)
- If **playing**: `target_ms = position_ms + lag_ms * rate`
- If **paused**: `target_ms = position_ms`

Seek thresholds:

- After `control` (or legacy `state`): sync if skew &gt; ~400ms
- After `heartbeat` / `start`: sync if skew &gt; ~1500ms

Master seek storms are debounced ~150ms (`seeked` on the media element).

## UI

- **Watch together** on `ct-video` (explicit tap — playing alone does not advertise)
- Receivers: now-playing strip with **Join**; Auto-connect when pref on
- Follow pause/seek/heartbeat until host **Stop**

## Android / iOS

`AndroidRoom.lan*` / iOS `clevertreeLan` → `ClevertreeWatchTogether.onLanMessage`. Host apps need multicast permission where applicable.

## Out of scope

IRC / out-of-network sync; peer→master control; Chromecast / AirPlay; frame-perfect sync; decode→re-encode relay.

## Tests

```bash
node tests/test_watch_together.js
node tests/test_watch_together_multicast.js
npm run smoke:watch-lan
```

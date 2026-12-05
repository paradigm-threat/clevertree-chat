# Watch together (LAN group-watch)

Synced play across nearby Clevertree apps — **not** screen cast. Delivery is **source-based**: the host auto-picks `rtp` or `url`; peers follow that mode.

The device that taps **Watch together** / `startFromMedia` is the **master**. Followers never emit playback control (except optional one-shot **Sync**).

## Receiver Mode

**Receiver Mode** is an explicit “I’m a display” state (banner + **Exit receiver mode**). It is required for RTP presence autoplay.

| Trigger | Effect |
|---|---|
| Settings → **Receiver mode** | Enter / exit now |
| Settings → **Receiver mode on startup** | Enter on app boot (default off) |
| **Join** / `autoConnect` | Enters Receiver Mode, then plays |
| **Exit receiver mode** | Disarms probe, stops cinema, clears follow (Back alone does not exit) |

**RTP while Receiver Mode is on:** peers listen to media multicast `239.255.77.89:5010` directly (`AndroidRoom.rtpPresence*`). Packets → `mc.play(rtp://…)`; ~4s silence → stop cinema but **stay** in Receiver Mode. Control-plane pause/seek is ignored — the stream is truth. **Sync** retunes the live edge. Host devices that are RTP-broadcasting never arm the presence probe (hairpin).

**URL / YouTube** are not multicast presence — they still need Join or `autoConnect`. Startup alone does not auto-join CDN casts.

## Source → delivery

| Source | Default | Watch together |
|---|---|---|
| SMB / DLNA / LAN library | **`rtp`** — host remux (no re-encode) → **one** multicast `rtp://239.255.77.89:5010` (≈ source bitrate); host cinema stays on file/proxy (+ ~4s display delay on cast/seek); Receiver Mode peers auto-tune on presence | Yes — Sync = retune live edge; auto-FS from `remoteFullscreen` |
| Bunny / CDN / `https` | **`url`** — advertise origin URL; each peer fetches + decodes | Yes — control plane seek/pause as today |
| YouTube | **Local play only** | **No** — no cast, no Join, no Sync controls |
| Internet RTP | Later | — |

Bunny stays **URL sync** (no host HTTP re-proxy). YouTube never enters the LAN cast strip.

`start` / `control` payloads include `delivery` (`url` \| `rtp`) and optional `stream: { rtp }` when broadcasting.

## Prefs (`clevertree.cast.v1`)

| Pref | Default | Meaning |
|---|---|---|
| `lanBroadcast` | on | Advertise when casting; discover nearby sessions |
| `notify` | on | Now-playing strip (+ Android local notification when backgrounded) |
| `autoConnect` | off | Auto Join when a LAN cast starts (enters Receiver Mode) |
| `receiverModeOnStartup` | off | Enter Receiver Mode when the app launches |
| `remoteFullscreen` | `enter` | How remotes handle host fullscreen (see below) |
| `youtubePlayer` | `external` | Local YouTube only: open external app or in-app IFrame (see below) |

### Remote fullscreen

| Value | Behavior |
|---|---|
| `enter` (default) | Remotes enter fullscreen on successful join and when the host is fullscreen. They **ignore** host exit (play until finished / user exits). |
| `mirror` | Enter **and** exit with the host. |
| `off` | No auto fullscreen; keep the user’s current view. |

Room menu → Advanced → **Watch together (LAN)** → **Remote fullscreen** (cycles the three modes).

Host sends immediate `control` with `reason: fullscreen|fullscreen_exit`. Every `start` / `control` also carries `fullscreen: true|false`. There is **no heartbeat** — sync is event-only.

### YouTube player (local only)

YouTube stays in Clevertree for **playlist / trailer / preview** on **this device**. It does **not** participate in Watch together (no `startFromMedia`, no Join-as-follower for a YouTube session).

| Value | Behavior |
|---|---|
| `external` (default) | Nova-style: `ACTION_VIEW` / `vnd.youtube:` / watch URL → YouTube app; Back returns to Clevertree |
| `webview` | Official IFrame Player in the room WebView (`loadDataWithBaseURL` + Referer). Anonymous embed + ads typical |

Room menu → Advanced → **YouTube player** (cycles External app \| In-app WebView).

## Protocol

**Control plane:** JSON over UDP multicast `239.255.77.88:38472` (Android `ClevertreeLan` / iOS `clevertreeLan`) and same-origin `BroadcastChannel` for multi-tab smoke tests.

**Media RTP** (SMB/DLNA hosts only): `239.255.77.89:5010` — distinct from the control group. Receiver Mode peers also **probe** this group for presence (any UDP = live).

| `op` | When | Purpose |
|---|---|---|
| `start` | Host begins cast | Session + initial playhead + `fullscreen` + `delivery` |
| `control` | Master seek / pause / resume / fullscreen | Force follower alignment once (**URL**); ignored for RTP while Receiver Mode is on |
| `stop` | Host ends cast | Peer stops cinema; Receiver Mode stays armed; host stops RTP sout |
| `sync_req` | Peer taps **Sync** | Ask host for current playhead (followers only) |
| `sync_res` | Host answers Sync | URL: one-shot compensated seek; RTP: retune (re-open `rtp://…`) |

Legacy `op: "heartbeat"` is ignored. Legacy `op: "state"` is accepted like `control`.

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
  "delivery": "url",
  "position_ms": 123456,
  "paused": false,
  "sent_at_ms": 1730000000123,
  "rate": 1,
  "fullscreen": true,
  "reason": "seek|pause|resume|start|fullscreen|fullscreen_exit"
}
```

RTP example fields:

```json
{
  "delivery": "rtp",
  "src": "rtp://239.255.77.89:5010",
  "stream": { "rtp": "rtp://239.255.77.89:5010" },
  "network": { "kind": "smb", "locator": "smb://nas/Movies/Film.mkv" }
}
```

- `src` — **peer-safe** URL (`https` CDN), RTP tune-in URL, or locator. Never another device’s `127.0.0.1` proxy.
- `sent_at_ms` — host `Date.now()` at send time
- `rate` — `HTMLMediaElement.playbackRate` (default 1)
- `fullscreen` — host fullscreen state (on every start/control)
- Optional `network` — SMB/DLNA handoff (`kind`, `locator`, `dlna_http`); required when playing from the network library (see [`network-library.md`](./network-library.md))

Peers drop sessions after ~**45s** without a start/control update (stale prune from last `updated_at` only).

### Hard events vs Sync

| Path | Role |
|---|---|
| `start` / `control` / `stop` | Always-on. Join, seek/pause/resume/FS, hard stop. No RTT math. |
| `sync_req` / `sync_res` | Optional peer-initiated one-shot. Never used for stop, pause, or routine seeks. |

### Event-only follow

On `start` / `control` / legacy `state`, followers seek if skew &gt; **~400ms** (`CONTROL_SYNC_SKEW_MS`) — **URL delivery only**. RTP followers pause/resume with the host; they do not file-seek the live edge.

Followers compute lag for join/start targeting (URL):

- `lag_ms = clamp(now - sent_at_ms, 0…2000)` (EWMA-smoothed per `cast_id`)
- If **playing**: `target_ms = position_ms + lag_ms * rate`
- If **paused**: `target_ms = position_ms`

Master seek storms are debounced ~150ms (`seeked` on the media element; native cinema emits `seek`).

### Peer Sync (on demand)

```json
{ "v": 1, "type": "watch", "op": "sync_req", "cast_id": "c-…", "device_id": "d-…", "req_id": "s-…", "sent_at_ms": 1730000000123 }
```

```json
{
  "v": 1,
  "type": "watch",
  "op": "sync_res",
  "cast_id": "c-…",
  "device_id": "d-…",
  "req_id": "s-…",
  "position_ms": 123456,
  "paused": false,
  "rate": 1,
  "sent_at_ms": 1730000000456,
  "host_ready": true
}
```

**URL delivery** compensation on the peer (matching `req_id`):

1. **RTT** ≈ `now - sync_req.sent_at_ms` (clamp 0…2000ms); one-way ≈ RTT/2
2. **Load lag** — if not ready, wait up to ~3s (`waitForMediaReady`); else 0
3. If host **playing**: `targetMs = position_ms + (RTT/2 + loadLagMs) * rate`  
   If host **paused**: `targetMs = position_ms` (no lead)
4. One `mc.seek(targetMs)` then pause/resume to match host

**RTP delivery**: Sync re-opens the multicast URL (retune to live edge); no compensated seek. The host does **not** join its own multicast (Android hairpin often blacks the control TV). Sidecar alone sends one remuxed copy; host keeps file/proxy display and pauses ~4s on cast start and seek (match peer ~4s network/live-caching) so it is closer to peer playout without doubling LAN bandwidth. Weak TV peers (Hisense/Insignia) also get looser clock sync and no late-frame drops; if displayed frames show no life for 30s, cinema auto-exits.

Overlapping Sync taps while a request is in flight are ignored (~3s timeout → soft fail).

## UI

- **Watch together** on `ct-video` (explicit tap — playing alone does not advertise). Hidden / no-op for YouTube.
- **Receiver Mode** banner: Waiting for broadcast / Receiving `[RTP|URL]` + **Exit receiver mode** (+ **Sync** when playing). Join remains for URL casts when notify is on.
- Host strip shows `[RTP]` or `[URL]` while broadcasting.
- Host **Stop** tears down RTP sout; peers in Receiver Mode stop cinema but stay armed.

## Android / iOS

`AndroidRoom.lan*` / iOS `clevertreeLan` → `ClevertreeWatchTogether.onLanMessage`.  
`AndroidRoom.rtpPresenceStart/Stop` → `ClevertreeWatchTogether.onRtpPresence({live})` (media group probe). Host apps need multicast permission where applicable.

While native cinema (`ClevertreePlayer`) is active, room **root** key dispatch maps D-pad for cinema chrome (see [`android-app.md`](./android-app.md)). RTP broadcast uses `AndroidRoom.playerStartRtpBroadcast` / `playerStopRtpBroadcast` (sidecar remux) — see [`android-libvlc.md`](./android-libvlc.md).

## Out of scope

IRC / out-of-network sync; peer→master transport (beyond Sync); Chromecast / AirPlay; frame-perfect sync; host HTTP relay for Bunny; YouTube Watch together / sync; internet RTP; yt-dlp / libVLC YouTube extraction; Premium via WebView.

## Tests

```bash
node tests/test_watch_together.js
node tests/test_watch_together_multicast.js
npm run smoke:watch-lan
```

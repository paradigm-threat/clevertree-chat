# Android native player (libVLC)

Clevertree’s **Native** video backend (Advanced → Video player) embeds **libVLC** in the room AAR via:

```text
org.videolan.android:libvlc-all:3.6.5
```

WebView and External backends remain available; Native is the Android default when `AndroidRoom.playerAvailable()` is true.

## License

| Piece | Typical license |
|---|---|
| libVLC Android bindings / core (`libvlc`) | **LGPL-2.1+** |
| Many demux / codec **plugins** shipped in `libvlc-all` | Often **GPL-2.0+** |

Clevertree Chat is open source. Distributing the APK with GPL plugins means GPL obligations apply to those combined works (corresponding source offer for the GPL-covered binaries you ship). Keep VideoLAN copyright notices; do not strip license texts from redistributed AARs.

Upstream: [VideoLAN libvlcjni](https://code.videolan.org/videolan/libvlcjni) · [videolan.org](https://www.videolan.org/).

## Size / ABIs

`libvlc-all` is large (tens of MB of native code across ABIs). The room library filters ABIs to:

- `arm64-v8a` (TV / modern phones)
- `armeabi-v7a` (older 32-bit devices)

Debug APKs with both ABIs are ~95MB (libvlc.so alone is ~43MB arm64 / ~39MB v7a). Measure before/after when bumping libVLC; use Play ABI splits if store size becomes a problem.

## Architecture

- [`ClevertreePlayer.kt`](../android/clevertree-room/src/main/java/chat/clevertree/room/ClevertreePlayer.kt) — LibVLC + SurfaceView overlay, cinema WebView sleep, tap/remote transport chrome (−30 / play-pause / +30 / Fit|Fill / Subs / Stop). D-pad **Up/Down** opens the bar; while open, **Left/Right** move focus, **Center** activates, **Back** dismisses (then stops).
- Bridge: `AndroidRoom.playerPlay` / `playerPause` / `playerSeek` / `playerStop` / `playerGetState` / `playerStartRtpBroadcast` / `playerStopRtpBroadcast` / `openExternal`.
- Facade: [`fronts/room/media-controller.js`](../fronts/room/media-controller.js) `playerBackend` = `native` \| `webview` \| `external`.
- SMB: prefer `smb://` locator into libVLC; on failure fall back to the existing loopback HTTP proxy URL (still decoded by libVLC, not `<video>`).
- **LAN RTP cast** (Watch together for SMB/DLNA): a **sidecar** LibVLC instance remuxes TS → `rtp://239.255.77.89:5010` (`:sout=#rtp{…}`) — **one multicast copy** ≈ source bitrate (no re-encode, not N× peers). Android `libvlc-all` has `stream_out_rtp` but **not** `stream_out_duplicate`, so display and remux cannot share one pipeline. The **host cinema stays on the file/proxy path** (joining our own multicast often fails hairpin → black screen). On cast start **and** seek the host pauses display ~4s while the sidecar keeps remuxing (match peer remux + ~4s network/live-caching) without a second webcast. Seek/pause/rate drive primary + sidecar. If primary ever lands on `rtp://`, it auto-restores the file/proxy. Peers in **Receiver Mode** auto-tune when media multicast packets appear (`ClevertreeRtpPresence` → `onRtpPresence`); Join is not required for RTP. Peer play uses ~4s network/live-caching, `:clock-synchro=0`, and LibVLC `--no-drop-late-frames` so weak TV decoders (Hisense/Insignia) prefer lag over a frozen frame while audio keeps running. **Stall exit:** if displayed pictures (or audio-only abuffers) show no life for 30s while expecting playback, cinema closes (`error=stall` + stop). YouTube uses external Intent or IFrame — never libVLC cast. See [`watch-together.md`](./watch-together.md).

## Not in scope

- Shipping ExoPlayer as a second native menu item
- iOS libVLC (AVPlayer follow-up)
- YouTube extraction / Watch-together sync via libVLC

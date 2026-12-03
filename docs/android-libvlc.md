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

- [`ClevertreePlayer.kt`](../android/clevertree-room/src/main/java/chat/clevertree/room/ClevertreePlayer.kt) — LibVLC + SurfaceView overlay, cinema WebView sleep, watch-together clock events.
- Bridge: `AndroidRoom.playerPlay` / `playerPause` / `playerSeek` / `playerStop` / `playerGetState` / `openExternal`.
- Facade: [`fronts/room/media-controller.js`](../fronts/room/media-controller.js) `playerBackend` = `native` \| `webview` \| `external`.
- SMB: prefer `smb://` locator into libVLC; on failure fall back to the existing loopback HTTP proxy URL (still decoded by libVLC, not `<video>`).

## Not in scope

- Shipping ExoPlayer as a second native menu item
- iOS libVLC (AVPlayer follow-up)

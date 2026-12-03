# Network library (SMB + DLNA)

Settings-only LAN media browser for Clevertree **Android** and **iOS** apps. Not shown in the browser / extension / SI component UI.

## UX

Room menu → Advanced → **Network library** (hidden unless native bridge reports capability):

- **Browse SMB…** — connect to host/share (credentials in Keystore / Keychain)
- **Browse DLNA…** — SSDP discover MediaServers → ContentDirectory folders → video items
- Saved SMB shares (metadata in `clevertree.network.v1`; passwords never in `localStorage`)

Pick a file → play via WebView `ClevertreeMediaController` → optionally advertise watch-together.

## Playback model

SMB (and DLNA on native) bytes are **not** re-encoded for rebroadcast. Native code streams through a **loopback HTTP proxy** (`http://127.0.0.1:<port>/…`) with `Range` support so `<video>` can seek on *this* device only.

## Watch-together handoff (correct paths)

Cast packets must advertise a **shareable** `src` + `network` locator — never the host’s `127.0.0.1` proxy:

```json
{
  "v": 1,
  "type": "watch",
  "src": "smb://nas/Movies/Film.mkv",
  "network": {
    "kind": "smb",
    "locator": "smb://nas/Movies/Film.mkv",
    "dlna_http": null
  }
}
```

DLNA example: `src` / `network.dlna_http` = the NAS HTTP URL; `network.locator` = object id.

Join uses `ClevertreeNetworkLibrary.resolvePlayUrl()`:

- `kind=smb` → peer opens `locator` on its own SMB client → its own loopback proxy
- `kind=dlna` → native peer opens via its own proxy (fallback: direct `dlna_http` on web)
- Notifications / strip show the shareable path (`smb://…` or NAS host path), not loopback

Rule of thumb: **whatever one app can play, peers open by the same locator** — not by copying the host’s local URL.

See also [`watch-together.md`](./watch-together.md).

## Native bridges

| Platform | Capability | Entry |
|---|---|---|
| Android | `AndroidRoom.networkAvailable()` / `networkCall(reqId, method, argsJson)` | `ClevertreeNetworkBridge` + smbj + `ClevertreeDlna` |
| iOS | `webkit.messageHandlers.clevertreeNetwork` | `ClevertreeNetworkHandler` + AMSMB2 + `ClevertreeDlnaClient` |
| Web | unavailable | Settings section stays `hidden` |

iOS also mirrors LAN multicast via `clevertreeLan` for watch-together parity.

## Out of scope (v1)

Web SMB/DLNA; NFS/WebDAV/FTP; Clevertree as a DLNA renderer to third-party TVs; SI/repo chrome entry points.

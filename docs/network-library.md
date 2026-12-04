# Network library (SMB + DLNA)

Settings-only LAN media browser for Clevertree **Android** and **iOS** apps. Not shown in the browser / extension / SI component UI.

## UX

Room menu → Advanced → **Network library** (hidden unless native bridge reports capability):

- **Browse SMB…** — connect to host/share (credentials in Keystore / Keychain)
- **Browse DLNA…** — SSDP discover MediaServers → ContentDirectory folders → video items
- Saved SMB shares (metadata in `clevertree.network.v1`; passwords never in `localStorage`)

Pick a file → play via `ClevertreeMediaController` → optionally advertise watch-together (**not** for YouTube items).

## Playback model

SMB (and DLNA on native) bytes are **not** re-encoded for local play. Native code may stream through a **loopback HTTP proxy** (`http://127.0.0.1:<port>/…`) with `Range` support so this device can seek.

## Watch-together handoff

**Default delivery for SMB/DLNA is RTP** (host remux → multicast; peers tune in). CDN / Bunny / plain `https` stays **URL sync**. YouTube is local playlist/preview only — `playAndMaybeCast` never calls `startFromMedia` for YouTube.

RTP cast packets:

```json
{
  "v": 1,
  "type": "watch",
  "delivery": "rtp",
  "src": "rtp://239.255.77.89:5010",
  "stream": { "rtp": "rtp://239.255.77.89:5010" },
  "network": {
    "kind": "smb",
    "locator": "smb://nas/Movies/Film.mkv",
    "dlna_http": null
  }
}
```

If RTP sout is unavailable, the host falls back to **URL** delivery and must still advertise a **shareable** `src` + `network` locator — never the host’s `127.0.0.1` proxy:

```json
{
  "v": 1,
  "type": "watch",
  "delivery": "url",
  "src": "smb://nas/Movies/Film.mkv",
  "network": {
    "kind": "smb",
    "locator": "smb://nas/Movies/Film.mkv",
    "dlna_http": null
  }
}
```

Join:

- `delivery=rtp` → peer opens `stream.rtp` / `src` (`rtp://…`) — skip per-peer SMB
- URL + `kind=smb` → peer opens `locator` on its own SMB client → its own loopback proxy
- URL + `kind=dlna` → native peer opens via its own proxy (fallback: direct `dlna_http` on web)
- Notifications / strip show the shareable path (`smb://…` or NAS host path), not loopback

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

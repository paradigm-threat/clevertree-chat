# Alternate / external networks

Clevertree’s home mesh is Ergo IRC on the connected chat host (`apiBase`).
**External networks** (Soulseek first) appear as accordion sections in the
channel menu and as entries in `clevertree.room.knownServers.v1`.

## Rules

- One active chat host at a time (Settings `apiBase` mirrors the active known server).
- Bookmarks keep `serverId` so accordion sections stay populated when you switch away.
- Do **not** merge external chat into home Ergo SoT or auto-mint `network_channels`.
- Missing tip repo → empty SI panel (“No repo”), never crash.

## Client pieces

| Piece | Path |
|---|---|
| Known servers store | [`fronts/room/known-servers.js`](../fronts/room/known-servers.js) |
| Registry seed | [`fronts/room/external-networks.json`](../fronts/room/external-networks.json) |
| Soulseek adapter | [`fronts/room/soulseek-adapter.js`](../fronts/room/soulseek-adapter.js) |
| Tip fixture | [`fixtures/soulseek-network/`](../fixtures/soulseek-network/) |

## Soulseek tip (`soulseek-network`)

Expected tip layout (fixture mirrors this):

- `network.json` — id, kind, auth, default channel, `si_markdown_path`
- `hooks/client/si/panel.md` — network SI browse panel
- Optional `hooks/client/si/<room>/panel.md` — per-room panels

Listed only as an external network — never in home `network_channels`.

## Gateway HTTP (Soulseek adapter → slskd)

Base URL = known server `apiBase`. Local smoke uses `http://127.0.0.1:5030`
(your slskd). Production placeholder remains `https://api.clevertree.chat/soulseek`
until a public gateway is parked.

Adapter calls (slskd):

- `POST /api/v0/session` `{ username, password }` → JWT `token`  
  or username `api` + password = `X-API-Key`
- `GET /api/v0/rooms/available` / `POST /api/v0/rooms/joined` (JSON string name)
- `POST /api/v0/searches` + poll `GET /api/v0/searches/{id}?includeResponses=true`

Live check (reads `~/.config/clevos/slskd.env`, never prints secrets):

```bash
node scripts/smoke_soulseek_slskd.js
```

Unreachable gateway → empty search lists; UI stays up.

### Room UI local test

1. Add server `http://127.0.0.1:5030` (or set Soulseek known-server `apiBase` to that).
2. Search → pick Soulseek/local → sign in with slskd **web** user/pass from `slskd.env`.
3. Channels / People / Files tabs hit the live network.

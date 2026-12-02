# Channels — one-channel Simple Max

**Simple Max** = the **simplest** possible method that still delivers the **maximal** features and experience.

**One-channel vision** applies that to how Clevertree organizes the open web (and, by extension, topics and places in the world):

- Categorize in a **simple hierarchy of IRC channels** — maximize connectivity (anyone on our server can join any channel) without minting a channel per page.
- **Defer bandwidth and overflow to sub-features inside a channel**, especially **topic filtering**: one channel can hold **thousands of topics**; the UI asks the server only for the slice the user needs (filtered by topic). The client stays light; the IRC server can carry heavy per-channel traffic in the background.
- **SI panels** for that channel gather, investigate, and orient what flows through it — curate and organize only (no votes, winners, or sides).
- Universal channels like **`#web`** are discovery hubs: help people find the regional, product, or interest channel they need, or record a request for a new one.

Same Simple Max spirit as Networker gather ([`simple-max.md`](simple-max.md)) — simplest surface, max reach — applied to **rooms**: one durable channel, rich internals, SI orientation.

Prefer “one-channel vision” / “IRC channels” in marketing. Forest’s pejorative “it channeled” (corporate ducts) is a different metaphor — do not conflate them.

## Hierarchy

1. **Network discovery** — `#web` (and other network channels in the shipped dropdown) help people find where to go.
2. **Region / product / interest channel** — the join unit on Ergo; the host knows which repo and SI panel that channel loads.
3. **Topics inside the channel** — context tags and human topic indexes; filter the view, do not splinter into new channels ([`context-tags.md`](context-tags.md)).

```
#web (finder)
  → #ga-general / #il-general / product channel / …
       → [[t:N]] / domain chips / collection tags (thousands OK)
            → UI: query active topic slice
            → IRC: full channel traffic
            → SI: curate / orient the channel’s map
```

## Channel → repo (associations)

**Addressing is channel-first.** The join unit and dropdown are IRC channels. Policy storage is still **repo-keyed** today; lookup is by channel.

| Piece | Role |
|---|---|
| IRC **channel** | What users join; what the server maps to repo / SI / title |
| Host `action=channel_info` | Runtime SoT: which repo, SI paths, and tip-repo back that channel ([`irc-backbone.md`](irc-backbone.md)) |
| [`fronts/room/channel-policy.json`](../fronts/room/channel-policy.json) | Offline / embed topology: `repos.*`, `network_channels`, `product_hosts` |
| [`fronts/room/channel-route.js`](../fronts/room/channel-route.js) | Host → channel boot map for extension/sites (unknown host → `#web` + `[[d:domain]]`) |
| Context tags | Many topics in one channel; never mint a channel per page |
| SI panel | Per-channel curated map of what the room is about |

**Network vs product:** `#web`, `#ga-general`, `#il-general`, `#staff`, `#alerts`, `#inbox` ship in the network list. Product rooms with `listed: false` (Flashback, PT, SongWalker, SNESology) appear only when the embedding site or host route passes that channel.

**SI cascade (later wins):** defaults → product repo → region tip repo → collection/channel meta. Same order in `live_runtime.channel_info` and the room’s `siRepoForChannel`.

## Efficiency model

| Layer | Intent |
|---|---|
| Topic filter | Thousands of topics share one channel; UI focuses on the active topic |
| Server query | Ask only for the topic slice needed (history / view) |
| IRC | Carry full channel traffic in the background |
| SI | Orient the channel’s flowing data without splitting rooms |

Topic tags and human indexes exist today (e.g. `#pt` + `chat/topics.json`). Full **topic-filtered history/WS slices at scale** is the efficiency story: state it as vision; clients still often hold fuller room state. See follow-ups below.

## `#web` routing desk

Say hi and what you want to find, do, or need help with. A person or the SI suggests a regional/product channel or notes a new-channel request. SI never mints channels. Panel: [`fronts/room/si/web/panel.md`](../fronts/room/si/web/panel.md).

## Current implementation drift

Documented as-is — not the aspirational end state:

1. Policy schema is still “per-repo topology” (scan repos to find a channel), not a flat `channels[#name] → {…}` table.
2. Four parallel answers to “which room?”: host `channel_info`, client `siRepoForChannel`, `channel-route.js`, and `product_hosts`.
3. Catalog `product_hosts.repo` names can disagree with `repos` keys.
4. Custom user channels have no server SI/repo mapping.
5. SI markdown is fetched from product `site_origin` / hosts, not returned as a host blob for the channel.

## Follow-ups

- Topic-filtered history / WS slices so the UI truly queries only the active topic.
- Single generated host → channel map (retire duplicate hardcoded tables).
- Flat `channels` export from policy for clients.
- Align catalog repo key names with `repos` keys.
- Optional host-served SI blob per channel.

## Related

- [`simple-max.md`](simple-max.md) — Networker / gather Simple Max  
- [`context-tags.md`](context-tags.md) — tags inside a channel  
- [`irc-backbone.md`](irc-backbone.md) — Ergo, policy, `channel_info`  
- [`AGENTS.md`](../AGENTS.md) — locked product rules  

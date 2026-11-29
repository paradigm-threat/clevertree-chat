# IRC backbone (Ergo ↔ Cleverchat)

Realtime updates flow through **Linode Ergo IRC** (`pub1.relaygateway.net`; `mesh1` / `mesh2` proxy the same network). The Cleverchat host runs a thin bridge that mirrors IRC into the debate board (IRC room + SI panel) and fans events to WebSocket clients. Permanent SoT filing (when enabled) is batch / AI consolidation — channel logs are temporary.

**Verified 2026-11-26:** `flashback-ergo` + `flashback-chat-edge` + irc-agent active on **pub1**; mesh1/mesh2 edge-only (`flashback-irc-proxy@6667` + agent); park `/chat/api/health` OK on Flashback + PT. Public mesh is IRC-only; private queues are premium.

| | |
|--|--|
| Primary | `pub1.relaygateway.net` (TLS `:6697` when exposed; mesh `:6667` proxy) |
| Mirrors | `mesh1.relaygateway.net`, `mesh2.relaygateway.net` — clients auto-failover |
| Bridge nick | `clevertree-si` (`CLEVERTREE_IRC_NICK`) |
| Bot denylist | `CLEVERTREE_IRC_BOT_NICKS` (default includes `clevertree-si`, `clevertree-ai`, …) — never act on these nicks |
| Enable | `CLEVERTREE_IRC_ENABLE=1` |

## Debate board (IRC + SI)

The product surface is a **shared room**: rich IRC history/composer plus a toggleable **SI panel** (batch-curated workspace). Batch SI uses **Groq / Bedrock / peers only** — no GPU batch servers.

One **Clevertree Chat** browser extension works on **all websites**. Default panel = IRC + SI toggle only. **Networker** (Gather / Track / Refresh) is **off by default** and configured only on the extension Options page.

## Channel policy (repo-defined)

See [`fronts/room/channel-policy.json`](../fronts/room/channel-policy.json) and [`context-tags.md`](context-tags.md).

- **Paradigm Threat:** **one** channel `#pt` (`CLEVERTREE_IRC_CONSOLIDATE_PT=1`). Topics via trailing `[[t:N]]` from human `chat/topics.json` (`0` = general).
- **Public web catch-all:** `#web` for every non-product site (extension default). Domain attribution `[[d:example.com]]` — not page path.
- **SongWalker:** `#songwalker` (`songwalker.net`).
- **SNESology:** `#snesology` (`snesology.org`).
- **MyProblem public demo:** `#mp-general`; allowlist also `#ga-savannah-cat-rescue` (`/c/…`) and `#il-general` (Hebrew page [myproblem.app/il](https://myproblem.app/il)). See `channel-policy.json` `myproblem.demo_allowlist`.
- **Regional repos:** channel `region` → `myproblem.tip_repos` (`ga` → `myproblem-tickets-georgia`, `il` → `myproblem-tickets-israel`). Clients ask the host `action=channel_info` for the channel's repo, SI panel paths, and tip repo; the bundled policy is only an offline fallback.
- **SI panel cascade (later wins):** defaults → product repo → **region repo** (`tip_repos[region].si_markdown_path`, with a short description and its `collections` list) → **collection/channel** (`channels[x].si_markdown_path`). A regional channel with no panel of its own (e.g. `#il-general`) shows its region repo panel; a collection channel (e.g. `#ga-savannah-cat-rescue`) shows its own. `live_runtime.channel_info` and the room's `siRepoForChannel` implement the same order.
- **Hebrew / UTF-8:** Ergo runs `enforce-utf8: true`; message text may be Hebrew. Channel names stay ASCII (`casemapping: ascii`). The bridge caps outbound PRIVMSG/TOPIC at 400 **bytes** (not characters) and decodes inbound per complete line, so multi-byte text is never split.
- **MyProblem collections:** typically one channel per collection (`CRAFT_CHANNELS`).
- Product sites use a **header corner chat** button (dock or extension side panel) — no in-article scrolled chat.

## Chat-log chrome (TOPIC + pin + channel switch)

IRC identity lives on the **chat log head** (not the SI rail). SI chrome is menu FAB + section tabs only.

| UI | Protocol | Notes |
|--|--|--|
| **Log title** | Channel `TOPIC` | Seeded once from `channel-policy.json` when TOPIC is empty; then Ergo owns it |
| **Log subtitle / pin** | `METADATA` key `clevertree/pin-msgid` → PRIVMSG `msgid` + history | Body resolved from the wire cache / CHATHISTORY |
| **Channel switch** | Dropdown on log head (right) | Silent; drafts persist per channel in `localStorage` |
| Empty SI panel | Show pinned PRIVMSG until SoT sections exist | Also passed into SI batch context |

WS fans `topic.update` / `pin.update` (and the same fields on `hello`). Shared mount: [`fronts/room/clevertree-room.js`](../fronts/room/clevertree-room.js). Both CEs — `<clevertree-room>` and `<clevertree-chat-dock>` in [`clevertree-ces.js`](../fronts/room/clevertree-ces.js) — defer to that mount after hello.

**Who may set TOPIC / pin:** Ergo channel ops and the bridge nick (`clevertree-si`) / SI automation only. **Anonymous room users cannot.** Host actions: `action=set_topic` / `action=set_pin` with `CLEVERTREE_IRC_OPS_TOKEN` or allowlisted ops visitor.

## Sync rules

- Human `PRIVMSG` → intake (anonymous nick; no chat visitor UUID required for room UX).
- Room/API → `PRIVMSG`; echo skipped for bridge + bot denylist.
- **Outbound soft limit:** `IRC_PRIVMSG_SOFT_MAX = 400` characters (`irc_client.privmsg`). Long `SI batch:` / `SI investigate:` posts keep **full text** in the room log/WS and send a short IRC teaser (“Full steps in the room.”).
- Owner answers: `!answer …` / `si answer:` → `owner-answers.md` / `rules.md`.
- **Ephemeral channel logs:** wire cache may vanish after consolidation into the tip/collection repo.
- Extensions and embeds use **HTTPS/WSS** to chat-edge / api host, not raw IRC TCP from the browser.
- **Shared room UI:** [`fronts/room/`](../fronts/room/) — one component for dock, lobby, and extension side panel.

## Environment

| Var | Default | Role |
|--|--|--|
| `CLEVERTREE_IRC_ENABLE` | off locally | Start bridge |
| `CLEVERTREE_IRC_HOST` | `pub1.relaygateway.net` | Ergo hub |
| `CLEVERTREE_IRC_PORT` | `6697` | TLS port |
| `CLEVERTREE_IRC_TLS` | `1` | Wrap socket |
| `CLEVERTREE_IRC_NICK` | `clevertree-si` | Bridge nick |
| `CLEVERTREE_IRC_PREFIX` | `pt` | Default prefix |
| `CLEVERTREE_IRC_CONSOLIDATE_PT` | `1` | Map all PT topics → `#pt` |
| `CLEVERTREE_IRC_BOT_NICKS` | si/ai/… | Self-ignore denylist |

## External networks (planned)

Relay Ergo is the product home. A separate **peer bot** plan covers monitoring and on-demand joins on **outside** IRC networks (Georgia + Israel first), answering only on `!` commands or scarce help-phrases — aimed at MyProblem help workflows. See [`external-irc-peers.md`](external-irc-peers.md).

## Related

- [chat-host.md](chat-host.md) · [context-tags.md](context-tags.md) · [intake-queue.md](intake-queue.md) · [external-irc-peers.md](external-irc-peers.md) · PT mesh chat ops in fan-edits `ops/chat/README.md`

## Display nick (web visitors)

Web users share the bridge connection (`CLEVERTREE_IRC_NICK`). The composer **Name for IRC posts** field is the human-facing nick in the room UI and in PRIVMSG body prefixes — not a distinct Ergo NICK. Native IRC users still map `uuid5(irc:…:nick)`. **Planned:** Ergo account + SASL for verified global nick ownership.

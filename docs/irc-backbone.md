# IRC backbone (Ergo ↔ Cleverchat)

Realtime updates flow through **Ergo IRC** on the chat primary (`pub1.relaygateway.net`). Cleverchat runs a thin **IRC bridge** that mirrors Ergo into the debate board (IRC room + SI panel). Browsers use **HTTPS/WSS adapters** only — those sockets are **not** a second chat network; they fan out the same Ergo traffic.

**Durable live history SoT:** Ergo **CHATHISTORY** (`ergo_history.db`). chat-edge SQLite / Clevertree `history.sqlite` / JSONL are **read caches / backfill**, not peer authorities. Permanent debate SoT filing (when enabled) is batch / AI consolidation into git — channel wire logs may be ephemeral after consolidation.

**Verified topology:** `flashback-ergo` + `flashback-chat-edge` + irc-agent on **pub1**; **mesh1/mesh2** are `--edge-only` (Caddy `/chat/*` → pub1). Fleet bots and Relay mesh clients use **direct TLS `:6697` + CertFP** (no socat / SSH tunnels). Park `/chat/api/health` OK on Flashback + PT.

| | |
|--|--|
| Primary | `pub1.relaygateway.net` — Ergo TLS **`:6697`** (CertFP); plaintext `:6667` is **loopback-only** for chat-edge/bots |
| Mirrors | `mesh1.relaygateway.net`, `mesh2.relaygateway.net` — proxy `/chat/*`; clients auto-failover on WSS |
| Bridge nick | `clevertree-si` (`CLEVERTREE_IRC_NICK`) |
| Bot denylist | `CLEVERTREE_IRC_BOT_NICKS` (default `clevertree-si`, `clevertree-ai`, `relay-bot`) — never act on these nicks. Human administrator nick **`clevertree` is not a bot**. |
| Staff | `#staff` (public **read**, moderated **speak** `+m`) + PM — SI approval/status; only SASL **administrator** may `!approve` / `!deny` / `!mcp`; MCP codes stay PM + Fleet banner |
| Enable | `CLEVERTREE_IRC_ENABLE=1` |

**Browser fan-out (one plane):** park sites prefer **same-origin `/chat/ws`** (chat-edge → Ergo). Clevertree host `wss://api.clevertree.chat/api/chat/ws` is the Clevertree-origin path / failover — same Ergo underneath. Do not treat the two WSS URLs as independent chat networks.

**Mobile / push:** see [`mobile-and-notifications.md`](mobile-and-notifications.md).

## Debate board (IRC + SI)

The product surface is a **shared room**: rich IRC history/composer plus a toggleable **SI panel** (batch-curated workspace). Batch SI uses **Groq / Bedrock / peers only** — no GPU batch servers.

One **Clevertree Chat** browser extension works on **all websites**. Default panel = IRC + SI toggle only. **Networker** (Gather / Track / Refresh) is **off by default** and configured only on the extension Options page.

## Channel policy (repo-defined)

**One-channel vision (Simple Max):** channel is the join unit; topics filter *inside* a channel; host `channel_info` loads repo/SI — [`channels.md`](channels.md).

See [`fronts/room/channel-policy.json`](../fronts/room/channel-policy.json) and [`context-tags.md`](context-tags.md).

- **`#web` front door:** neutral lobby for clevertree.chat, the Clevertree Chat app, QuizGate, and every non-product site (extension default). Tied to **no region**. Topics are routing only — say hi and what you want to find/do/need help with; a person or the SI suggests `#ga-general` / `#il-general` / a product site, or notes a new-channel request for admins. Domain attribution `[[d:example.com]]` — not page path. SI panel: [`fronts/room/si/web/panel.md`](../fronts/room/si/web/panel.md).
- **`#staff` ops desk:** public-read / moderated-speak; approvals and `!mcp` for the SASL administrator. Live mesh via SI `<ct-health>` (MCP). Panel: [`fronts/room/si/staff/panel.md`](../fronts/room/si/staff/panel.md).
- **`#inbox`:** unlisted admin mailbox room (join/read open, **moderated speak** `+m` like `#staff` — administrators + SI bridge only); SI `<ct-mail>` → MCP `mail_*` (same tools as Grok). Unlock Identity as `clevertree` for Bearer — no extra UI. Panel: [`fronts/room/si/inbox/panel.md`](../fronts/room/si/inbox/panel.md).
- **Network channels** (`channel-policy.json` `network_channels`): `#web`, `#ga-general` (MyProblem Georgia), `#il-general` (MyProblem Israel), `#staff` (approval / status), `#alerts`. These ship in every room dropdown.
- **Site-only products** (`listed: false`): `#flashback`, `#pt`, `#songwalker`, `#snesology`. They appear in the picker only when the embedding site passes its channel (`channel` / `data-channel` / `siteChannels`). Hosts still resolve via `product_hosts` / `channel-route.js`.
- **Paradigm Threat:** **one** channel `#pt` (`CLEVERTREE_IRC_CONSOLIDATE_PT=1`). Topics via trailing `[[t:N]]` from human `chat/topics.json` (`0` = general).
- **SongWalker:** `#songwalker` (`songwalker.net`).
- **SNESology:** `#snesology` (`snesology.org`).
- **MyProblem public demo:** `#ga-general`; region entries `#ga-general` / `#il-general`; collection `#ga-savannah-cat-rescue` (`/c/…`). See `channel-policy.json` `myproblem.demo_allowlist` / `network_entry_channels`.
- **Regional repos:** channel `region` → `myproblem.tip_repos` (`ga` → `myproblem-tickets-georgia`, `il` → `myproblem-tickets-israel`). Clients ask the host `action=channel_info` for the channel's repo, SI panel paths, and tip repo; the bundled policy is only an offline fallback.
- **Custom channels:** add-channel icon left of the dropdown; persisted in `localStorage` `clevertree.room.customChannels.v1` (per site origin). Optional foreign server URL (https/wss Clevertree-compatible **room host**); empty / our hosts → Relay Ergo via the default room host.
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
| **Channel switch** | Add-channel icon + dropdown on log head (right) | Silent; drafts persist per channel; custom channels in `clevertree.room.customChannels.v1` |
| Empty SI panel | Show pinned PRIVMSG until SoT sections exist | Also passed into SI batch context |

WS fans `topic.update` / `pin.update` (and the same fields on `hello`). Shared mount: [`fronts/room/clevertree-room.js`](../fronts/room/clevertree-room.js). Both CEs — `<clevertree-room>` and `<clevertree-chat-dock>` in [`clevertree-ces.js`](../fronts/room/clevertree-ces.js) — defer to that mount after hello.

**Who may set TOPIC / pin:** Ergo channel ops and the bridge nick (`clevertree-si`) / SI automation only. **Anonymous room users cannot.** Host actions: `action=set_topic` / `action=set_pin` with `CLEVERTREE_IRC_OPS_TOKEN` or allowlisted ops visitor.

## Sync rules

- Human `PRIVMSG` → intake (anonymous nick; no chat visitor UUID required for room UX).
- Room/API → `PRIVMSG`; echo skipped for bridge + bot denylist.
- **Outbound soft limit:** `IRC_PRIVMSG_SOFT_MAX = 400` characters (`irc_client.privmsg`). Long `SI batch:` / `SI investigate:` posts keep **full text** in the room log/WS and send a short IRC teaser (“Full steps in the room.”).
- Owner answers: `!answer …` / `si answer:` → **queued** for `#staff` approval (`staff.md`); applied only after authenticated administrator `!approve` (commits as `clevertree-chat-ai` with `Approved-By` trailer).
- Staff decisions: `!approve <id|all>` / `!deny <id|all>` in `#staff` or PM — require IRCv3 `account` tag matching the administrator nick (Ergo SASL). Ops: [`scripts/ops_register_clevertree_nick.md`](../scripts/ops_register_clevertree_nick.md).
- **Ephemeral channel logs:** wire cache may vanish after consolidation into the tip/collection repo.
- Extensions and embeds use **HTTPS/WSS adapters** to chat-edge / room host, not raw IRC TCP from the browser. The adapter is transport only; **Ergo remains SoT**.
- **Shared room UI:** [`fronts/room/`](../fronts/room/) — one component for dock, lobby, and extension side panel. Intelligent docking (shared header, edge resize, SI/chat toggles, non-dockable shells) — [`portable-site-chrome.md`](portable-site-chrome.md).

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
| `CLEVERTREE_IRC_BOT_NICKS` | si/ai/relay-bot | Self-ignore denylist (not human `clevertree`) |
| `CLEVERTREE_GIT_SIGNING_KEY` | unset | SSH key path for signed SoT commits |
| `CLEVERTREE_GIT_ALLOWED_SIGNERS` | unset | `allowed_signers` file for verify |
| `CLEVERTREE_GIT_HOST_LABEL` | `pub1` | `Host:` commit trailer |
| `CLEVERTREE_STAFF_TRUST_NICK_ONLY` | off | Dev-only: skip SASL account check (never on pub1) |

## External networks (planned)

Relay Ergo is the product home. A separate **peer bot** plan covers monitoring and on-demand joins on **outside** IRC networks (Georgia + Israel first), answering only on `!` commands or scarce help-phrases — aimed at MyProblem help workflows. See [`external-irc-peers.md`](external-irc-peers.md).

## Related

- [channels.md](channels.md) · [chat-host.md](chat-host.md) · [context-tags.md](context-tags.md) · [intake-queue.md](intake-queue.md) · [external-irc-peers.md](external-irc-peers.md) · PT mesh chat ops in fan-edits `ops/chat/README.md`

## Display nick + visitor Ergo sessions

Web visitors soft-claim a display nick on the host, then get a **real Ergo NICK** on first claim/post via [`visitor_irc.py`](../clevertree_chat/visitor_irc.py) (same Ergo as the SI bridge: `CLEVERTREE_IRC_*`). Channel and DM egress uses that session; the SI bridge (`CLEVERTREE_IRC_NICK` / `clevertree-si`) stays for **ingest + system speech** only.

- `action=search_irc` runs LIST / WHO (visitor session if present, else short-lived search nick).
- DMs: client topic `dm:<peer>` / `@peer`; host stores and fans out per visitor.
- Locked claims: best-effort NickServ REGISTER. Unlocked: live NICK without REGISTER.

Native IRC users still map `uuid5(irc:…:nick)`. **Administrator authority** uses a real Ergo account + SASL for nick `clevertree` (role in comments `staff.md`). Soft-claim alone is not enough to approve.

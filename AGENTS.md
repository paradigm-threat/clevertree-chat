# Clevertree Chat — agent / developer brief

**Public brief:** [clevertree.chat/dev](https://clevertree.chat/dev)  
**Repo:** [GitHub](https://github.com/paradigm-threat/clevertree-chat) · [GitLab](https://gitlab.com/clevertree/clevertree-chat) · **Product:** [clevertree.chat](https://clevertree.chat) · **API / demos:** [api.clevertree.chat](https://api.clevertree.chat)

**Brand spelling:** **Clevertree** — never **CleverTree**. Keep the internal `t` lowercase in copy, titles, docs, and agent text.

**Debate board** = **IRC room** + **SI panel**. People talk in IRC; batch **SI** (Super Intelligence, i.e. AI) curates the SI workspace (topics, findings, keys/counters in comments SoT). **SI curates and organizes only** — it does not vote, pick winners, mint topic-index entries, or take sides. On practical/MyProblem channels the SI panel also lists **tracked problems** (open first, green check when solved) from `tracked_problems` on the view / demo catalog — status is batch/seed display only; clients must not flip solved. Cleverchat is an **independent product** — MyProblem and others may mount it; it does not depend on them. Batch providers: **Groq / Bedrock / peers only** (no GPU batch servers).

## One-sentence rule

> **Queue every claim as soon as it appears; permanent filing only after batch accepts — cite the live web; don’t invent standing exceptions.**

Policy detail: [`docs/intake-queue.md`](docs/intake-queue.md).  
**Batch phases:** [`docs/batch-phases.md`](docs/batch-phases.md) · Relay SoT [`../../myproblem/docs/batch-phases.md`](../../myproblem/docs/batch-phases.md) — same SI procedure as MyProblem/QuizGate (drain → providers → commit queue → merge); Phase 1 Cursor / Phase 2 CPU + Groq/Bedrock/peers ([`../../myproblem/docs/providers-ai.md`](../../myproblem/docs/providers-ai.md)).

## Where things live

| Piece | Location |
|---|---|
| Marketing + extension zip | This repo → Vercel → `clevertree.chat` |
| Chat host (IRC+SI debate board, WS, demos) | `scripts/chat_host.py` on Linode **pub1** → `api.clevertree.chat` |
| Debate record / SI panel SoT | [`clevertree-chat-comments`](https://github.com/paradigm-threat/clevertree-chat-comments) / [GitLab](https://gitlab.com/clevertree/clevertree-chat-comments) branch `comments` |
| Intake queue (ephemeral, not git) | Host disk `var/clevertree-live/queue/` on Linode pub1 (policy; cutover pending) |
| Batch rules (defaults) | [`docs/default-rules.md`](docs/default-rules.md), [`clevertree_chat/rules.py`](clevertree_chat/rules.py) |
| Batch decision cases | [`docs/cases/batch-decisions.md`](docs/cases/batch-decisions.md) |
| PT backlog refile | [`scripts/refile_pt_batch.py`](scripts/refile_pt_batch.py) |
| Browser extension (IRC+SI; all sites) | [`fronts/extension/`](fronts/extension/) → [clevertree.chat/extension](https://clevertree.chat/extension) — Networker via Options only |
| Shared public IRC room UI | [`fronts/room/`](fronts/room/) — dock / page / sidepanel; SI panel; themes; context tags; channel policy |
| `#web` front-door SI panel | [`fronts/room/si/web/panel.md`](fronts/room/si/web/panel.md) — routing desk (regions + new-channel requests) |
| Channel policy | [`fronts/room/channel-policy.json`](fronts/room/channel-policy.json) — `network_channels`, `listed:false` product repos |
| `#web` demo seed | [`fixtures/web-demo-seed.json`](fixtures/web-demo-seed.json) + [`scripts/seed_web_channel.py`](scripts/seed_web_channel.py) |
| Android room AAR (embeddable) | [`android/clevertree-room/`](android/clevertree-room/) → GitHub Packages `chat.clevertree:clevertree-room` — [`docs/android-room.md`](docs/android-room.md) |
| iOS room SPM (embeddable) | [`ios/ClevertreeRoom/`](ios/ClevertreeRoom/) + host [`ios/ClevertreeApp/`](ios/ClevertreeApp/) — [`docs/ios-room.md`](docs/ios-room.md) · Mac handoff [`ios/docs/HANDOFF.md`](ios/docs/HANDOFF.md) |
| Header chat launcher | [`fronts/room/chat-launcher.js`](fronts/room/chat-launcher.js) — corner button; prefers extension side panel |
| Design kit | [`design/clevertree-chat-kit/`](design/clevertree-chat-kit/) — shared IRC+SI room; theme packs in `tokens/` + [`fronts/room/themes/`](fronts/room/themes/) |

Deploy chat host: `bash infra/deploy-chat-host.sh` (SSH to Linode `pub1.relaygateway.net`; see `infra/linode/`).

IRC backbone: [`docs/irc-backbone.md`](docs/irc-backbone.md) — Linode Ergo (`pub1`); **`#web` is the neutral front door** (tied to no region); network channels `#web` / `#ga-general` / `#il-general`; product rooms (`#flashback`, `#pt`, `#songwalker`, `#snesology`) appear only on their own sites via the site channel attribute; context tags [`docs/context-tags.md`](docs/context-tags.md).  
**Planned:** external IRC peers (Georgia/Israel first, MyProblem-oriented helper bot, `!` / help-phrase triggers only) — [`docs/external-irc-peers.md`](docs/external-irc-peers.md).

## What works today

- **Realtime AI host** on `api.clevertree.chat`: `/api/chat` (+ `/api/debate` alias) → host disk; WS fan-out; **room = claim queue** (`CLEVERTREE_ROOM_QUEUE_ONLY=1` default — no live SoT `commit_changes` for new claims)
- **Bunny uncurated inbox**: `POST /api/inbox/upload` + media upload → `inbox/{kind}/{source_user}/{object_id}/…` + host `inbox-index`; speak/video, Networker, SI artifacts share one store
- **IRC bridge**: PRIVMSG ↔ submit; `SI ask` / `!answer` fold into `owner-answers.md` + `rules.md`; manual `!investigate` → Groq text SI (Free-tier soft budgets; assessment JSON also → Bunny `inbox/si/…` when configured)
- **Channel media AI**: `[[mp:media]]` / inbox URLs audio/video auto-queue on host; audio-first Whisper; video → frame VL (Groq) + stripped-audio Whisper, ASR-only fallback (soft RPM/RPD; never drop)
- **Debate board** = shared IRC room + SI panel (extension / dock); legacy standalone board widget retired
- **Craft SI boards** (e.g. `#ga-savannah-cat-rescue`): per-channel `si_markdown_path` on myproblem.app (`hooks/client/si/…/panel.md` + tickets carousel JSON); board markdown under the collection; open float / closed sink / prune on successive batch passes
- Fetch (`CLEVERTREE_FETCH=1`), associations, spam-state hooks
- **Mesh**: catalog `clevertree-chat-comments` → `pub1`; GitLab forge mirror; peers `mesh1`/`mesh2` notify OK; `CLEVERTREE_PUBLISH_REMOTES`
- Extension zip at `/extension` (works on any site → `#web` + `[[d:domain]]`); Chrome Web Store listing optional ([`docs/chrome-web-store.md`](docs/chrome-web-store.md))

## Near-future goals (priority)

1. **Batch claim drain + view merge** — consume `queue/claims/` + inbox-index; provisional rows in board snapshot ([`docs/intake-queue.md`](docs/intake-queue.md)).
2. **Align job schema** with MyProblem/QuizGate shared batch queue ([`docs/batch-phases.md`](docs/batch-phases.md)).
3. **External IRC peers** — MyProblem-oriented helper bot on outside nets (Georgia/Israel first); `!` / help-phrase triggers only — [`docs/external-irc-peers.md`](docs/external-irc-peers.md).
4. **Chrome Web Store** — human dashboard upload + review.
5. **Providers** — Groq/Bedrock/peers for gray-zone spam + curation (metered providers only; no GPU wake).
6. **History `.relay.yaml` inject** — only if fleet ever needs a full history rewrite for hook compliance (tip already has policy).

## Locked product rules (don’t undo)

- Keys = perspectives / sub-axes for SI panel SoT. Topic **index** entries are human/admin only (`chat/topics.json`; `0` = general). Never auto-mint channels or index rows from page paths.
- **Queue** every claim as soon as it appears; **permanent file** only after batch accepts. Agreement does not suppress axes. Non-arguments → `other` when filed.
- Unwritten counters = suggestions only until someone writes them.
- Ask the owner on low confidence; no private standing exceptions.
- **SI curates only** — no votes, no winners, no sides; keep the map fair and organized objectively.
- Rejected intake spam never lands in the comments SoT.
- Public non-product tabs share `#web` with domain attribution only (no page-path tags).
- **`#web` topics are routing only** — say hi, say what you want to find/do/need help with; a person or the SI routes you to a regional/interest channel or records a new-channel request. The SI never mints channels or picks winners.
- **Shipped channel dropdown** = `network_channels` (`#web`, `#ga-general`, `#il-general`) + the embedding site's own channel + user custom channels (`localStorage` `clevertree.room.customChannels.v1`). Product channels with `listed: false` (Flashback, PT, SongWalker, SNESology) never appear outside their own sites.
- Users may add a custom channel (and optional foreign chat-host URL) via the add-channel icon left of the dropdown; defaults to `api.clevertree.chat`.

## Tests

```bash
npm run test:unit
npm run test:e2e
npm run test:e2e:a11y   # axe WCAG AA contrast on board + IRC room (light + dark)
cd android && ./gradlew :clevertree-room:assembleRelease :clevertree-room:test
bash ios/scripts/sync-room-assets.sh   # keep iOS SPM room assets in sync with fronts/room
# Mac only: cd ios/ClevertreeApp && xcodegen generate && xcodebuild -scheme ClevertreeApp -destination 'platform=iOS Simulator,name=iPhone 16' test
```

PR CI is **GitHub Actions only** (`.github/workflows/ci.yml`): unit, durable E2E, ADA contrast, and Android room AAR gates. GitLab CI/CD is disabled for this project (forge mirror only).

## Related

- Comments SoT: https://github.com/paradigm-threat/clevertree-chat-comments · https://gitlab.com/clevertree/clevertree-chat-comments
- MyProblem mount notes: sibling `myproblem` → `docs/clevertree-chat.md`
- Deeper docs: [`README.md`](README.md) · [`docs/chat-host.md`](docs/chat-host.md) · [`docs/infra.md`](docs/infra.md) · [`docs/intake-queue.md`](docs/intake-queue.md) · [`docs/url-pages-and-associations.md`](docs/url-pages-and-associations.md) · [`docs/nicks.md`](docs/nicks.md)

*Last updated: 2026-11-29*

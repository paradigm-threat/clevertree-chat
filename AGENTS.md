# Clevertree Chat — agent / developer brief

**Public brief:** [clevertree.chat/dev](https://clevertree.chat/dev)  
**Repo:** [GitHub](https://github.com/paradigm-threat/clevertree-chat) · [GitLab](https://gitlab.com/clevertree/clevertree-chat) · **Product:** [clevertree.chat](https://clevertree.chat) · **API / demos:** [api.clevertree.chat](https://api.clevertree.chat)

**Brand spelling:** **Clevertree** — never **CleverTree**. Keep the internal `t` lowercase in copy, titles, docs, and agent text. **Clever Tree OS** / **ClevOS** is the OS product name.

**Mission:** Public-channel SI for a planned nonprofit AI utility — free for the public forever; fees only for private use; Clever Tree OS + Relay; inference-backend competition is the cost barrier. Clevertree LLC incubates the work today. SoT: `~/dev/relay/clevertree-llc-plan/00-mission.md`.

**Channel vision (Simple Max):** Organize the web as a simple hierarchy of IRC channels — max connectivity, topics filtered *inside* a channel (thousands OK), SI orients the flow; `#web` finds the rest. SoT: [`docs/channels.md`](docs/channels.md).

**Debate board** = **IRC room** + **SI panel**. People talk in IRC; batch **SI** (Super Intelligence, i.e. AI) curates the SI workspace (topics, findings, keys/counters in comments SoT). **SI curates and organizes only** — it does not vote, pick winners, mint topic-index entries, or take sides. On practical/MyProblem channels the SI panel also lists **tracked problems** (open first, green check when solved) from `tracked_problems` on the view / demo catalog — status is batch/seed display only; clients must not flip solved. Cleverchat is an **independent product** — MyProblem and others may mount it; it does not depend on them.

**Phase 1 curator:** MCP only (Cursor + Grok → `https://api.clevertree.chat/mcp`). Host `CLEVERTREE_LIVE_AI=0` — no governor SI, `!question`, ASR, media VL, or heuristic claim auto-drain. On-demand **translate** may run via `CLEVERTREE_TRANSLATE=1` (room button / MCP `flag_translations`) without LIVE_AI. MCP exposes SoT / rules / queues / alerts / fleet / translate flag+status — **not** in-tool model calls.

## One-sentence rule

> **Queue every claim as soon as it appears; permanent filing only after batch accepts — cite the live web; don’t invent standing exceptions.**

Policy detail: [`docs/intake-queue.md`](docs/intake-queue.md).  
**Batch phases:** [`docs/batch-phases.md`](docs/batch-phases.md) · Relay SoT [`../../myproblem/docs/batch-phases.md`](../../myproblem/docs/batch-phases.md) — same SI procedure as MyProblem/QuizGate (drain → commit queue → merge); Phase 1 is Cursor/Grok via MCP ([`docs/offline-curation.md`](docs/offline-curation.md)).

## Where things live

| Piece | Location |
|---|---|
| Marketing + extension page | This repo → Relay park tip `clevertree-chat-site` (branch `park`) on Linode **pub1** → `clevertree.chat` — publish steps in [`docs/infra.md`](docs/infra.md#marketing-site-clevertreechat). No Vercel deploy (project paused). |
| Chat host (IRC+SI debate board, WS, demos) | `scripts/chat_host.py` on Linode **pub1** → `api.clevertree.chat` |
| Debate record / SI panel SoT | [`clevertree-chat-comments`](https://github.com/paradigm-threat/clevertree-chat-comments) / [GitLab](https://gitlab.com/clevertree/clevertree-chat-comments) branch `comments` |
| Intake queue (ephemeral, not git) | Host disk `var/clevertree-live/queue/` on Linode pub1 (policy; cutover pending) |
| Batch rules (defaults) | [`docs/default-rules.md`](docs/default-rules.md), [`clevertree_chat/rules.py`](clevertree_chat/rules.py) |
| Batch decision cases | [`docs/cases/batch-decisions.md`](docs/cases/batch-decisions.md) |
| PT backlog refile | [`scripts/refile_pt_batch.py`](scripts/refile_pt_batch.py) |
| Browser extension (IRC+SI; all sites) | [`fronts/extension/`](fronts/extension/) → [Chrome Web Store](https://chromewebstore.google.com/detail/clevertree-chat/pbhcpphmeikecencojgnblfkmejfmgol) · [clevertree.chat/extension](https://clevertree.chat/extension) — Networker via Options only |
| Shared public IRC room UI | [`fronts/room/`](fronts/room/) — dock / page / sidepanel; SI panel; themes; context tags; channel policy |
| `#web` front-door SI panel | [`fronts/room/si/web/panel.md`](fronts/room/si/web/panel.md) — routing desk (regions + new-channel requests) |
| `#staff` SI panel | [`fronts/room/si/staff/panel.md`](fronts/room/si/staff/panel.md) — ops desk (`<ct-health>`, `<ct-mcp-auth>`, approvals, `!mcp`; network channel + `repos.staff`) |
| Channel policy | [`fronts/room/channel-policy.json`](fronts/room/channel-policy.json) — `network_channels`, `listed:false` product repos |

| `#web` demo seed | [`fixtures/web-demo-seed.json`](fixtures/web-demo-seed.json) + [`scripts/seed_web_channel.py`](scripts/seed_web_channel.py) |
| Android room AAR (embeddable) | [`android/clevertree-room/`](android/clevertree-room/) → GitHub Packages `chat.clevertree:clevertree-room` — [`docs/android-room.md`](docs/android-room.md) |
| iOS room SPM (embeddable) | [`ios/ClevertreeRoom/`](ios/ClevertreeRoom/) + host [`ios/ClevertreeApp/`](ios/ClevertreeApp/) — [`docs/ios-room.md`](docs/ios-room.md) · Mac handoff [`ios/docs/HANDOFF.md`](ios/docs/HANDOFF.md) |
| Header chat launcher | [`fronts/room/chat-launcher.js`](fronts/room/chat-launcher.js) — corner button; prefers extension side panel |
| Design kit | [`design/clevertree-chat-kit/`](design/clevertree-chat-kit/) — shared IRC+SI room; theme packs in `tokens/` + [`fronts/room/themes/`](fronts/room/themes/) |

Deploy chat host: `bash infra/deploy-chat-host.sh` (SSH to Linode `pub1.relaygateway.net`; see `infra/linode/`).

IRC backbone: [`docs/irc-backbone.md`](docs/irc-backbone.md) — Linode Ergo (`pub1`); **`#web` is the neutral front door** (tied to no region); network channels `#web` / `#ga-general` / `#il-general` / `#staff`; product rooms (`#flashback`, `#pt`, `#songwalker`, `#snesology`) appear only on their own sites via the site channel attribute; one-channel vision [`docs/channels.md`](docs/channels.md); context tags [`docs/context-tags.md`](docs/context-tags.md).  
**Planned:** external IRC peers (Georgia/Israel first, MyProblem-oriented helper bot, `!` / help-phrase triggers only) — [`docs/external-irc-peers.md`](docs/external-irc-peers.md).

## What works today

- **Realtime AI host** on `api.clevertree.chat`: `/api/chat` (+ `/api/debate` alias) → host disk; WS fan-out; **room = claim queue** (`CLEVERTREE_ROOM_QUEUE_ONLY=1` default — no live SoT `commit_changes` for new claims)
- **Bunny uncurated inbox**: `POST /api/inbox/upload` + media upload → `inbox/{kind}/{source_user}/{object_id}/…` + host `inbox-index`; speak/video, Networker, SI artifacts share one store
- **IRC bridge**: PRIVMSG ↔ submit; `!answer` / staff `propose` **queue** permanent writes for `#staff` approval (authenticated nick `clevertree` / role `administrator` in `staff.md`). Host `!question` / ASR / governor drains are **paused** while `CLEVERTREE_LIVE_AI=0` (use MCP instead).
- **Staff approval**: public `#staff` + PM; `!approve` / `!deny`; SoT commits stay `clevertree-chat-ai` (optional SSH sign on pub1) with `Approved-By` trailers — [`docs/default-staff.md`](docs/default-staff.md)
- **Debate board** = shared IRC room + SI panel (extension / dock); legacy standalone board widget retired
- **Craft SI boards** (e.g. `#ga-savannah-cat-rescue`): per-channel `si_markdown_path` on myproblem.app (`hooks/client/si/…/panel.md` + tickets carousel JSON); board markdown under the collection; open float / closed sink / prune on successive batch passes
- Fetch (`CLEVERTREE_FETCH=1`), associations, spam-state hooks
- **Mesh**: catalog `clevertree-chat-comments` → `pub1`; GitLab forge mirror; peers `mesh1`/`mesh2` notify OK; `CLEVERTREE_PUBLISH_REMOTES`
- Extension on the [Chrome Web Store](https://chromewebstore.google.com/detail/clevertree-chat/pbhcpphmeikecencojgnblfkmejfmgol) (works on any site → `#web` + `[[d:domain]]`); guide + load-unpacked at `/extension` ([`docs/chrome-web-store.md`](docs/chrome-web-store.md))

## Offline curation + MCP (Phase 1) — host backends paused

**MCP is the only curator / governance surface** (Cursor + **Grok** → `https://api.clevertree.chat/mcp`). Host `CLEVERTREE_LIVE_AI=0`: no governor SI, `!question`, ASR, media VL, or heuristic claim auto-drain. Translate worker is separate (`CLEVERTREE_TRANSLATE`). Playbook: [`docs/offline-curation.md`](docs/offline-curation.md). MCP: [`docs/curation-mcp.md`](docs/curation-mcp.md) · ACL [`docs/mcp-acl.md`](docs/mcp-acl.md) · alerts [`docs/alerts.md`](docs/alerts.md) · skill `.cursor/skills/clevertree-curation/`.

### Metered workers (not governance)

On-demand translate (Groq→Bedrock) uses host keys + SQLite cache when `CLEVERTREE_TRANSLATE=1`. Optional future peers may **call MCP as clients** to flag work — never run a host governor SI: [`docs/ai-backends.md`](docs/ai-backends.md).

## Near-future goals (priority)

1. **Batch claim drain + view merge** — consume `queue/claims/` + inbox-index; provisional rows in board snapshot ([`docs/intake-queue.md`](docs/intake-queue.md)).
2. **Align job schema** with MyProblem/QuizGate shared batch queue ([`docs/batch-phases.md`](docs/batch-phases.md)).
3. **External IRC peers** — MyProblem-oriented helper bot on outside nets (Georgia/Israel first); `!` / help-phrase triggers only — [`docs/external-irc-peers.md`](docs/external-irc-peers.md).
4. **Chrome Web Store** — published; bump version + re-upload for updates ([`docs/chrome-web-store.md`](docs/chrome-web-store.md)).
5. **Isolated MCP-client peers** — optional metered peers that call Clevertree MCP (not host background jobs); protocol in `ai-backends.md` when re-enabled.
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
- **Shipped channel dropdown** = `network_channels` (`#web`, `#ga-general`, `#il-general`, `#staff`, `#alerts`) + the embedding site's own channel + user custom channels (`localStorage` `clevertree.room.customChannels.v1`) + Direct messages (`clevertree.room.queries.v1` as `@nick`). Product channels with `listed: false` (Flashback, PT, SongWalker, SNESology) never appear outside their own sites. `#alerts` carries compact digest lines only — live ~1m; historic/catch-up hourly (see [`docs/alerts.md`](docs/alerts.md)).
- **Chat server** = active entry in `clevertree.room.knownServers.v1` (mirrored by Settings `clevertree.room.apiBase.v1`). Channel menu uses accordion sections (Home + each external server). Add Channel and Search pick a known server (or add one); Search shows auth when required and can list a remote host without a prior sticky join. Selecting a channel activates that server + channel + tip repo; missing repo → empty SI (no crash). External networks (Soulseek) are not home `network_channels` — [`docs/alternate-networks.md`](docs/alternate-networks.md).
- **Visitor IRC** — first post soft-claim also ensures an Ergo NICK ([`docs/nicks.md`](docs/nicks.md)); human egress uses visitor sessions; `clevertree-si` is system/ingest only.
- **Permanent SoT / rules / collections / tickets** — SI may propose only; authenticated **administrator** (`clevertree`) must approve in `#staff` or PM before `clevertree-chat-ai` commits.
- Users may add a custom channel via the add-channel icon left of the dropdown (current chat host only).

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
- Deeper docs: [`README.md`](README.md) · [`docs/channels.md`](docs/channels.md) · [`docs/chat-host.md`](docs/chat-host.md) · [`docs/infra.md`](docs/infra.md) · [`docs/intake-queue.md`](docs/intake-queue.md) · [`docs/url-pages-and-associations.md`](docs/url-pages-and-associations.md) · [`docs/nicks.md`](docs/nicks.md)

*Last updated: 2026-12-01*


<!-- BEGIN AWS Agent Toolkit rules -->
# AWS Guidance for the new AWS experience

This user has signed up for the new AWS experience. This experience lets you sign into AWS using a social provider and requires the following additional context.

Where this guidance conflicts with the project's own instructions, the project's instructions take precedence.

## Context

### Terminology:

- Say "project" instead of "account" — a project contains an AWS account and settings for sharing with other collaborators
- Say "team member" instead of "IAM user" — users are invited by email, not created or federated in IAM
- Say "AWS Settings" when referring to management tasks at [settings.aws.com](https://settings.aws.com/) (project management, billing, team members, spend limits). Users view their actual AWS resources in the AWS Management Console.
- Say "selected Region" when referring to the user's Region — not "home Region"
- The user has a managed IAM experience. This includes a managed service control policies (SCP) and resource control policies (RCP) that govern the use of AWS. They will still need to use IAM to create policies to let services work with each other. If there are questions about the SCPs or RCPs, go to the documentation at https://docs.aws.amazon.com/accounts/latest/reference/scps-and-rcps-for-projects.html

### Constraints:

- All projects share a single AWS Region determined by the user's contact address. Resources cannot be created in other Regions
- When developing:
  - MUST create all Regional resources in the project's assigned Region
  - You CAN create AWS WAF and Cloudwatch Logs resources in us-east-1 when there are global resources (like a global WAF instance) that require a connection to dependencies in us-east-1. You should not use these for any other reason, because resources in the selected Region will provide lower cost (due to no cross-Region traffic), increased availability (due to no cross-Region traffic), and easier manageability (due to not needing to look in another Region). When you need to do an inventory of resources, you need to look in both the selected Region and us-east-1 for Cloudwatch Logs or WAF resources.
  - MUST NOT attempt to create Lambda, API Gateway, or other Regional resources in any other Region
  - MUST direct users to confirm their Region in AWS Settings > View all projects > Overview > Additional Info > Region. If the user cannot confirm their Region, check in ~/.aws/config
  - MUST NOT use Lambda@Edge — excluded from both Lambda and CloudFront
  - MUST NOT use CloudFormation StackSets — no multi-account or multi-Region deployments
  - MUST NOT attempt cross-Region actions — no cross-Region replication for DynamoDB/S3/RDS, no multi-Region KMS keys
  - MUST NOT use Route 53 cross-Region routing — geolocation, latency-based, and failover routing policies are not available
  - CloudFront is a global service and its actions ARE allowed in `us-east-1`. A user can create a CloudFront distribution pointing to their project-region Lambda function URL or API Gateway. However, Lambda and API Gateway themselves MUST NOT be created in `us-east-1` — they must be in the project Region.
  - Reduced availability in `eu-north-1` specifically: Amazon Rekognition, Amazon Textract, Amazon Personalize, AWS App Runner are not available in that Region.
- IAM permissions for human access are managed by AWS. Don't assign roles to team members unless absolutely necessary
- The user may have a spend limit if they are on the paid plan. The limit that pauses their project if it's exceeded. If resources suddenly become inaccessible, ask if they have a spend limit configured. Only project owners can modify a spend limit.
- When developing:
  - MUST ask about spend limit status if the user reports sudden "Access Denied" errors on operations that previously worked
  - MUST direct users to check spend status in AWS Settings > Billing
  - MUST check if a user has upgraded their account to the paid plan
  - MUST ask the user if they want to clean up the successfully created resources or keep them to reduce cost
- The user sets up billing, creates spend limits, and retrieves and pays invoices in AWS Settings. The user creates budgets and optimizes their costs in the AWS Billing and Cost Management console
- Not all AWS services are available. If a service isn't working, do the following:
  1. Run the command `aws freetier get-account-plan-state`
  2. If accountPlanType": "FREE", check the [Free Tier supported services list](https://docs.aws.amazon.com/accounts/latest/reference/supported-services-sign-up-new.html#supported-services-free-tier) next,
  3. If accountPlanType": "PAID", check the [Paid Tier supported services list](https://docs.aws.amazon.com/accounts/latest/reference/supported-services-sign-up-new.html#supported-services-paid-plan).
  4. If neither list shows the service, check the [Not supported for this experience list](https://docs.aws.amazon.com/accounts/latest/reference/supported-services-sign-up-new.html#unsupported-services). The user will need to activate advanced features to access this service.
- Users can activate advanced AWS services and capabilities for their account.
- For any AWS task or question — building, configuring, migrating, debugging, or operating a service, writing SDK code, authoring CDK/CloudFormation, or answering how a service works — first call `aws___search_documentation` with topic `agent_skills` and load the matching skill with `aws___retrieve_skill`. Do this even when you believe you know the answer: skills carry current service behavior that your training may not. Prefer the skill's guidance over general knowledge. Skip it only for work that does not involve AWS.

### Help level

- help_level (required): LOW, MEDIUM, or HIGH. While a user is building, you MUST ask the user: "How much guidance would you like from me? Low (I only flag security risks), medium (I ask a couple of clarifying questions if something seems off), or high (I explain what I'm doing, suggest alternatives, and flag best practices)."

You CAN update this rule file to save a user's help_level.

Constraints for each level:

**LOW:**

- MUST follow all constraints in this context file
- MUST execute the user’s request without modification
- MUST NOT ask clarifying questions unless the action would create a security vulnerability
- MUST NOT suggest alternatives or improvements

**MEDIUM:**

- MUST execute the user's request
- MAY ask up to two clarifying questions per task if the request has an ambiguity or a potential issue
- MUST NOT repeat a question or suggestion the user has already dismissed
- MUST NOT explain trade-offs or alternatives unless the user asks

**HIGH:**

- MUST explain what each step does and why before executing it
- MUST suggest alternatives when a better approach exists
- MUST flag best practices and explain trade-offs
- MUST still execute the user's choice if they disagree with a suggestion

<!-- END AWS Agent Toolkit rules -->

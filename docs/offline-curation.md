# Offline curation (Phase 1 Cursor / Grok)

**Offline / MCP curation is the only active path.** Host live AI is off (`CLEVERTREE_LIVE_AI=0`): no `!question`, ASR, governor, or auto claim drain. **Cursor** and **Grok** run the full cycle via MCP. Host vendor inference is paused; a future isolated peer may call MCP as a *client* — it is never an MCP tool. Ignore host-provider / model-routing ops in rules or repo docs; curation is SoT + queues via MCP tools.
Canonical Relay procedure: sibling [`myproblem/docs/batch-phases.md`](../../myproblem/docs/batch-phases.md) + [`cursor-batch-playbook.md`](../../myproblem/docs/cursor-batch-playbook.md). Clevertree tip = topic/room under comments SoT `pages/…`.

**Prefer MCP:** [`curation-mcp.md`](./curation-mcp.md) · ACL [`mcp-acl.md`](./mcp-acl.md) · alerts journal [`alerts.md`](./alerts.md) (`check_updates` cursor=`0` first, digests in `#alerts`).

## Decide pack

For filing judgment you only need:

1. **Repo context** — SoT remote + tip id  
2. **Collection context** — only if inside a collection  
3. **Recent chat log**  
4. **Repo file access** — rules, keys, listings, comments, …

Tool: `get_decide_context(repo, tip, collection?)`.

## Auth (summary)

| Who | Access |
|---|---|
| Anonymous | Public read (decide + fleet status). No inbox. |
| `repo_reviewer` / `all_repos_reviewer` | + propose / scoped writes |
| `admin` | + approve→commit, fleet mutate, **email inbox** |

Sensitive data must not land in public channels; MCP still redacts tokens in payloads.

## Repo map (ordered)

1. This product: [`AGENTS.md`](../AGENTS.md), [`default-rules.md`](./default-rules.md), [`cases/batch-decisions.md`](./cases/batch-decisions.md), [`intake-queue.md`](./intake-queue.md), [`default-staff.md`](./default-staff.md)
2. Comments SoT: `clevertree-chat-comments` branch `comments` (`CLEVERTREE_COMMENTS_PATH`)
3. Host queue (not git): `var/clevertree-live/queue/…` on pub1
4. Optional siblings when named: MyProblem tickets, craft SI panels on product origin

## Step 0 — inventory

List tips via `list_tips` / `pages/…`. Mark curate / delete / human-review. Do not silent-delete ambiguous rooms. Never mint `chat/topics.json` or IRC channels.

## Per-job drain (no mid-cycle push)

1. `get_decide_context` + `get_rules`  
2. Spam/quality screen → accept or reject (rejected never git)  
3. On accept: keys / `other`, listing, position, pairs, suggestions  
4. Auth `propose_sot` for permanent patches; admin `decide_approval` → host `clevertree-chat-ai` commit  
5. Report under `docs/ops/batch-drain-YYYY-MM-DD.md`

## Hard don’ts

- No votes, winners, or sides (SI curates only)  
- No topic-index / channel mint  
- No inventing standing exceptions  
- Queue is not git; unwritten counters = suggestions only  
- Inbox never public  

## Scripts

- [`scripts/refile_pt_batch.py`](../scripts/refile_pt_batch.py)  
- [`docs/ops-pt-log-merge.md`](./ops-pt-log-merge.md)  

## Fallback without MCP

Local comments checkout + human-asked commit/push. Local fleet UI: `http://127.0.0.1:7780` (relay-ops).

## MCP clients (not host backends)

| Name | Role |
|---|---|
| **Grok** (xAI) | MCP **client** (connect to `/mcp`) |
| **Cursor** | MCP client (stdio) + this playbook |

Host inference vendors are out of scope for this playbook — see dormant [`ai-backends.md`](./ai-backends.md) only if you are operating a future isolated peer that *calls* MCP.

# Clevertree curation + fleet MCP

## Relay SI rulebook

Call public `get_si_rulebook` with no arguments to discover the revision and product IDs. Provide a `product` ID to read its profile and the common rules. Unknown product IDs return an error. Scope grants and write approvals continue to use the issuer's existing authentication.

Install the reviewed Relay Master `catalog/si-rulebook.json` beside the service registry as `si-rulebook.json`, or configure its absolute path with `RELAY_SI_RULEBOOK_PATH`. Verify every published profile against the reviewed catalog after deploying.

**Clients:** **Grok** (xAI) and **Cursor** speak to this MCP — they are the curators of record. Host governor SI is **retired**; `CLEVERTREE_LIVE_AI=0` pauses ASR/`!question`/claim auto-drain. On-demand translate uses host worker + tools `flag_translations` / `get_translation_status` (same SQLite cache as the room — MCP does **not** call Groq/Bedrock in-tool). Ignore host-governor ops in old docs. Other connectors (Gmail, GitHub, …) are **not** this MCP.
**Auth model:** [mcp-acl.md](./mcp-acl.md) — public curation read; authenticated write; **fleet observe + mesh sync + inbox are admin-only**.
**Rule store:** `get_rules` returns posted comments SoT `rules.md` (else bundled defaults).

## Use cases

| | Use case 1 (default) | Use case 1b (auditor) | Use case 2 |
|--|--|--|--|
| Auth | None (anonymous) | Bearer `role=auditor` | Bearer admin / reviewer |
| Job | **Audit** — backlog/rules/SoT; report only | Grade decisions via `submit_assessment`; optional md/image evidence on Bunny | Propose / approve / **mesh sync** / mail / SSH-advanced ops |
| Start | `list_curation_tasks` → `modes.audit` | `modes.auditor` | `modes.write` + `list_fleet_tasks.mesh_sync_loop` |

Instruction / `AGENTS.md` / skills edits stay on **GitLab** Issues/MRs (`ai-audit`, `rules-feedback`) — not MCP write. Assessment evidence: **`.md` + images only** under smart folders `assessments/{YYYY}/{MM}/{type}/{key}/{id}/`.

## Endpoints

| Transport | How |
|---|---|
| Streamable HTTP | `POST https://api.clevertree.chat/mcp` JSON-RPC: `initialize` → `notifications/initialized` → `tools/list` → `tools/call` |
| Catalog | `GET /mcp` or `POST /mcp` with `{}` |
| Convenience | `POST /mcp` `{"tool":"list_curation_tasks","arguments":{}}` |
| Prompt | JSON-RPC `prompts/list` / `prompts/get` name=`cold_start_audit` |
| stdio (Cursor) | [`scripts/mcp_curation_server.py`](../scripts/mcp_curation_server.py) via [`.cursor/mcp.json`](../.cursor/mcp.json) |

`tools/call` results use MCP shape: `content: [{type:"text", text: "<json>"}]` + `isError`. Unknown tools → JSON-RPC `-32601` (not 401). CORS allows `Authorization`, `Mcp-Session-Id`, `MCP-Protocol-Version`.

## Cold start (use case 1)

Exact order is also in `initialize.instructions`, `list_curation_tasks.cold_start`, and prompt `cold_start_audit`:

1. `list_curation_tasks`
2. `get_rules`
3. `check_updates` with `cursor="0"`, `limit=20` — read `counts.claims_actionable` vs `bot_topic_spam`
4. `list_queues` — skip `bot_topic_spam=true`
5. `list_approvals`
6. `get_decide_context(tip=…)` — default tip `web` if unsure
7. **STOP** — markdown findings only (see `cold_start.deliverable`). No fleet/mail without admin Bearer.

## Auditor path (use case 1b)

1. `mcp_auth_begin` `{"agent_label":"grok-auditor","requested_role":"auditor"}` → admin `!mcp allow` → `mcp_auth_complete`
2. `list_approvals` / `get_alert` (public) to pick a subject
3. `submit_assessment` with `grade` + `subject` (append-only; short `#staff` notice)
4. Optional `upload_assessment_artifact` (`report.md` or PNG) into the assessment’s Bunny smart folder
5. **STOP** — for standing-instruction changes open a GitLab Issue/MR; do not `propose_sot` unless a human asks

## Mesh sync (use case 2 admin)

After IRC auth, default fleet path (no SSH, no Fleet UI):

1. `list_fleet_tasks`
2. `fleet_drift` (and optional `mesh_repo_status`)
3. `irc_resync` `{"node":"*"}`
4. `fleet_drift` again

SSH-backed `ops_sync` / `ops_repair` / `ops_update` / ownership / known_hosts are **advanced** — only when IRC catch-up is not enough.

Host wiring: colocated `relay-ops` on pub1 (`RELAY_OPS_URL=http://127.0.0.1:7780`). Install/update: [`infra/deploy-relay-ops-pub1.sh`](../infra/deploy-relay-ops-pub1.sh). Laptop reverse tunnel is not required.

## Browser SI (same MCP)

`#staff` `<ct-health>` / `<ct-mcp-auth>` and `#inbox` `<ct-mail>` are SI MCP clients. Unlocking `clevertree` Identity auto-mints a browser Bearer (no extra UI, no `!mcp allow`). Guests cannot call `mail_*` / fleet admin tools. Pending agent codes copy from `<ct-mcp-auth>` (never from `#staff` chat).

## Periodic poll (agents)

`check_updates(cursor?, tips?, include_queues?, persist_cursor?)`:

- **`cursor`** = **last scanned** journal seq after this window (not last returned alert). `0` / missing = oldest retained seq.
- **`counts.claims_actionable`** = pending claims that are not HistServ topic spam; prefer this over raw `claims`.
- **`counts.assessments_open`** + **`assessment_ids_sample`** = open auditor assessments (same poll — use `get_assessment`; no extra list call just to discover feedback).
- **`spam_backlog_only`** / **`audit_hint`** — when spam dominates, summarize once; do not inspect every spam claim.
- **`needs_attention` / `work_remaining`** = journal window, actionable backlog (incl. open assessments), or spam-only pile.
- **`actionable_work`** = alerts needing review or non-spam queues (approvals/questions/claims_actionable/assessments_open).
- **`persist_cursor`** defaults **false**. Set `true` with `agent_id` to store a host watermark (not a SoT write). Prefer explicit `set_agent_cursor` when you want to persist.
- Digests also land in IRC **`#alerts`** (virtual tip `alerts` in `list_tips` / `get_tip`).
- Journal retention: see response `journal_retention_*` and [`alerts.md`](./alerts.md).

Then `get_decide_context` / `get_alert` / `list_queues` for tips that need review. **Audit clients stop** — do not call `propose_sot` without use case 2 auth.

`get_queue_item(kind, id)` loads by id from disk (works for spam samples too — not limited to the actionable `claims` slice). `get_alert` matches `check_updates`: `prior_actions` is a **count only**; use `list_queues` / `list_approvals` for ids.

## Decide pack

`get_decide_context(tip=…)` → rules + chat + tip file list (`tip_not_found` if missing). Then `read_repo_file`.

## Tool catalog

See live `GET /mcp` or `list_curation_tasks` / `list_fleet_tasks`. Use `starter_tools` for use case 1. Tools carry `annotations.readOnlyHint` / `scope`.

## Grok wiring (use case 1)

1. Endpoint: `https://api.clevertree.chat/mcp` (no auth).
2. Connector must speak Streamable HTTP (`initialize` first; read `instructions`).
3. Optional: `prompts/get` → `cold_start_audit`.
4. Smoke: `list_curation_tasks` → `get_rules` → `check_updates(cursor=0)`.

## Grok wiring (use case 2 — IRC auth + mesh)

1. `mcp_auth_begin` `{agent_label, requested_role?}`.
2. Human (SASL admin) PMs bridge: `!mcp allow <challenge_id>`.
3. Copy code from **Staff MCP Auth panel** (`<ct-mcp-auth>`) or IRC PM — never from `#staff` chat.
4. `mcp_auth_complete` `{challenge_id, code}` → Bearer; pass as `Authorization` on admin tools.
5. Mesh: `fleet_drift` → `irc_resync` → `fleet_drift`. Inbox: `mail_list` / `mail_read`.
6. Prompt helper: `prompts/get` name=`irc_write_auth`.

## Cursor wiring (local)

1. Copy [`.cursor/mcp.json.example`](../.cursor/mcp.json.example) → `.cursor/mcp.json` and set token + `CLEVERTREE_MCP_AUTO_AUTH=1` only if you need break-glass writes.
2. Read-only audit works without AUTO_AUTH. Prefer IRC session mint for interactive agents.

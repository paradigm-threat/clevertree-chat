# Clevertree curation + fleet MCP

**Clients:** **Grok** (xAI) and **Cursor** speak to this MCP — they are the curators of record while `CLEVERTREE_LIVE_AI=0`. Host inference is paused; any future vendor peer calls MCP as an isolated *client* — never as a tool on this endpoint. Ignore host-inference / governor ops if they appear in old docs; curation is SoT + queues via these tools. Other connectors (Gmail, GitHub, …) are **not** this MCP.
**Auth model:** [mcp-acl.md](./mcp-acl.md) — public read; authenticated write; inbox admin-only.
**Rule store:** `get_rules` returns posted comments SoT `rules.md` (else bundled defaults).

## Use cases

| | Use case 1 (default) | Use case 2 |
|--|--|--|
| Auth | None (anonymous) | `Authorization: Bearer $CLEVERTREE_MCP_WRITE_TOKEN` |
| Job | **Audit** — understand backlog/rules/SoT/fleet; report only | Propose / approve / fleet mutate / mail |
| Start | `list_curation_tasks` → follow `cold_start` / `modes.audit` | Same + `modes.write` |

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
7. Optional `fleet_snapshot` (`relay_ops_unreachable` is OK)
8. **STOP** — markdown findings only (see `cold_start.deliverable`)

## Periodic poll (agents)

`check_updates(cursor?, tips?, include_queues?, persist_cursor?)`:

- **`cursor`** = **last scanned** journal seq after this window (not last returned alert). `0` / missing = oldest retained seq.
- **`counts.claims_actionable`** = pending claims that are not HistServ topic spam; prefer this over raw `claims`.
- **`spam_backlog_only`** / **`audit_hint`** — when spam dominates, summarize once; do not inspect every spam claim.
- **`needs_attention` / `work_remaining`** = journal window, actionable backlog, or spam-only pile.
- **`actionable_work`** = alerts needing review or non-spam queues (approvals/questions/claims_actionable).
- **`persist_cursor`** defaults **false**. Set `true` with `agent_id` to store a host watermark (not a SoT write). Prefer explicit `set_agent_cursor` when you want to persist.
- Digests also land in IRC **`#alerts`** (virtual tip `alerts` in `list_tips` / `get_tip`).
- Journal retention: see response `journal_retention_*` and [`alerts.md`](./alerts.md).

Then `get_decide_context` / `get_alert` / `list_queues` for tips that need review. **Audit clients stop** — do not call `propose_sot` without use case 2 auth.

`get_queue_item(kind, id)` loads by id from disk (works for spam samples too — not limited to the actionable `claims` slice). `get_alert` matches `check_updates`: `prior_actions` is a **count only**; use `list_queues` / `list_approvals` for ids.

## Decide pack

`get_decide_context(tip=…)` → rules + chat + tip file list (`tip_not_found` if missing). Then `read_repo_file`.

## Tool catalog

See live `GET /mcp` or `list_curation_tasks` / `list_fleet_tasks`. Use `starter_tools` for use case 1. Tools carry `annotations.readOnlyHint` / `scope`. Fleet status may return `relay_ops_unreachable` if `RELAY_OPS_URL` is not reachable from the chat host.

## Grok wiring (use case 1)

1. Endpoint: `https://api.clevertree.chat/mcp` (no auth).
2. Connector must speak Streamable HTTP (`initialize` first; read `instructions`).
3. Optional: `prompts/get` → `cold_start_audit`.
4. Smoke: `list_curation_tasks` → `get_rules` → `check_updates(cursor=0)`.

## Grok wiring (use case 2 — IRC auth)

1. `mcp_auth_begin` `{agent_label, requested_role?}`.
2. Human (SASL admin) PMs bridge: `!mcp allow <challenge_id>`.
3. Copy code from **Fleet UI Auth banner** (or IRC PM).
4. `mcp_auth_complete` `{challenge_id, code}` → Bearer; pass as `Authorization` on write tools.
5. Prompt helper: `prompts/get` name=`irc_write_auth`.

## Cursor wiring (local)

1. Copy [`.cursor/mcp.json.example`](../.cursor/mcp.json.example) → `.cursor/mcp.json` and set token + `CLEVERTREE_MCP_AUTO_AUTH=1` only if you need break-glass writes.
2. Read-only audit works without AUTO_AUTH. Prefer IRC session mint for interactive agents.

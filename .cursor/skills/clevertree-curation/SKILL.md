---
name: clevertree-curation
description: >-
  Offline / MCP Clevertree SI curation and fleet status. Use when asked to
  curate, batch drain, refile claims, get_decide_context, offline SI, or
  fleet/mesh ops for Clevertree. Prefer MCP tools (Cursor / Grok clients).
---

# Clevertree curation

## First

1. Prefer MCP cold start: `list_curation_tasks` → follow `cold_start` (also prompt `cold_start_audit`).
2. Then `get_rules` → `check_updates(cursor=0)` → `list_queues` (skip `bot_topic_spam`) → `get_decide_context`.
3. Prefer `counts.claims_actionable` over raw claim totals. Clients: **Grok** / **Cursor**. Host inference paused — ignore governor/ASR ops in old docs.

## Poll then decide

1. Periodically call **`check_updates(agent_id, cursor)`** — first run `cursor=0` (full retained journal). Read `audit_hint` / `spam_backlog_only`. See [`docs/alerts.md`](../../../docs/alerts.md); digests also appear in IRC `#alerts`.
2. For each tip that needs work (or `needs_review`), call `get_decide_context` / `get_alert`. Use `read_repo_file` as needed. Re-assess prior handling; do not assume “handled” means done forever.
3. Do **not** push; `propose_sot` when authenticated; admin `decide_approval` commits on the host. Optional `set_agent_cursor` persists position. Audit-only sessions STOP after findings.
## Auth

- Public read is OK without auth (including sanitized fleet status).
- Writes need Bearer / AuthenticateMCP per [`docs/mcp-acl.md`](../../../docs/mcp-acl.md).
- **Email inbox is admin-only** — never use `mail_*` as a reviewer or anonymously.

## Fleet

`list_fleet_tasks` then public status tools. Mutations (`ops_sync`, DNS, repair, …) are admin-only.

## Don’ts

No votes/winners/sides; no channel or topic-index mint; no secrets in public channels; SI curates only.

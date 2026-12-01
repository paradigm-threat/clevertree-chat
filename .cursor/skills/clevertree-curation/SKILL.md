---
name: clevertree-curation
description: >-
  Offline / MCP Clevertree SI curation and fleet status. Use when asked to
  curate, batch drain, refile claims, get_decide_context, offline SI, or
  fleet/mesh ops for Clevertree. Prefer MCP tools; Groq is live backend only.
---

# Clevertree curation

## First

1. Read [`docs/offline-curation.md`](../../../docs/offline-curation.md).
2. Prefer MCP: `list_curation_tasks` then **`get_decide_context`** for judgment.
3. Naming: **Grok** = MCP client; **Groq** = live host backend; do not conflate.

## Poll then decide

1. Periodically call **`check_updates`** (pass prior `cursor`). If `needs_attention`, inspect `alerts`.
2. For each tip that needs work, call `get_decide_context` (`collection` only if inside a collection). Use `read_repo_file` as needed.
3. Do **not** push; `propose_sot` when authenticated; admin `decide_approval` commits on the host.

## Auth

- Public read is OK without auth (including sanitized fleet status).
- Writes need Bearer / AuthenticateMCP per [`docs/mcp-acl.md`](../../../docs/mcp-acl.md).
- **Email inbox is admin-only** — never use `mail_*` as a reviewer or anonymously.

## Fleet

`list_fleet_tasks` then public status tools. Mutations (`ops_sync`, DNS, repair, …) are admin-only.

## Don’ts

No votes/winners/sides; no channel or topic-index mint; no secrets in public channels; SI curates only.

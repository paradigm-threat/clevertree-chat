# Clevertree curation + fleet MCP

**Clients:** **Grok** (xAI) and **Cursor** speak to this MCP — they are the curators of record while `CLEVERTREE_LIVE_AI=0`. **Groq** (q) is a paused host inference peer, not an automated curator.
**Auth model:** [mcp-acl.md](./mcp-acl.md) — public read; authenticated write; inbox admin-only.

## Endpoints

| Transport | How |
|---|---|
| HTTP (Grok / curl) | `GET https://api.clevertree.chat/mcp` — tool list; `POST /mcp` with `{"tool":"get_decide_context","arguments":{"tip":"web"}}` |
| stdio (Cursor) | [`scripts/mcp_curation_server.py`](../scripts/mcp_curation_server.py) via [`.cursor/mcp.json`](../.cursor/mcp.json) |
| Chat API | `POST /api/chat` `{"action":"mcp_call","tool":"…","arguments":{…}}` |

Writes: `Authorization: Bearer $CLEVERTREE_MCP_WRITE_TOKEN`.

## Periodic poll (agents)

`check_updates(agent_id?, cursor?)` — read the ephemeral **alert journal** from `cursor` (`0` / missing = oldest retained seq). Digests also land in IRC **`#alerts`**. Alerts may be live (`irc_digest`) or `historic_hour` / catch-up after downtime — still tip pointers only. Returns `needs_attention`, `alerts[]` (with handling hints), next `cursor`, and `#alerts` tip. Rules: [`alerts.md`](./alerts.md). Hint: poll ~30s when busy, ~90s when quiet. Then `get_decide_context` / `get_alert` for tips that appeared. Optional `set_agent_cursor` stores position on the host (public OK).

## Decide pack (high-level SI)

One call is enough to judge:

`get_decide_context(repo, tip, collection?)` → rules excerpt + optional collection + recent chat + tip file list. Then `read_repo_file` as needed.

## Tool catalog

See live `GET /mcp` or `list_curation_tasks` / `list_fleet_tasks`. Names align with Relay [`ops/mcp-tools.json`](../../relay/relay-gateway/ops/mcp-tools.json) where possible (`ops_sync`, `ops_index_warm`, …).

Fleet **status** (`fleet_snapshot`, `mesh_log`, …) is public (sanitized). Fleet **mutations** and **mail_*** are admin-only.

## Grok wiring

1. Endpoint: `https://api.clevertree.chat/mcp` (public **read** without auth).
2. In Grok MCP / connectors, add that URL.
3. For **authenticated writes** (propose, approve, fleet mutate): send  
   `Authorization: Bearer <CLEVERTREE_MCP_WRITE_TOKEN>`  
   (same token as local Cursor / pub1 `chat-host.env`). Grok’s MCP auth UI should store that Bearer for the connector.
4. Smoke: `get_decide_context` tip `general` (no auth) → then `propose_sot` with Bearer → staff/admin `decide_approval` or deny.
5. Do **not** put the write token in public prompts; inbox tools remain admin-only even with a reviewer token.

## Cursor wiring (local auth first)

1. Copy [`.cursor/mcp.json.example`](../.cursor/mcp.json.example) → `.cursor/mcp.json` (gitignored) and set `CLEVERTREE_MCP_WRITE_TOKEN` + `CLEVERTREE_MCP_AUTO_AUTH=1`.
2. Reload MCP in Cursor. Stdio server will auto-auth writes from the env token.
3. Optional remote: same `https://api.clevertree.chat/mcp` URL with Bearer header (no AUTO_AUTH on the host).

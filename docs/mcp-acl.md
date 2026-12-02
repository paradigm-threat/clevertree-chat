# MCP ACL (public read / authenticated write)

Clevertree curation tools are **open for read** without authentication. **Writes**, **fleet observe**, **mesh sync**, and **email inbox** require AuthenticateMCP / Bearer mapped through this ACL.

## Roles

| Role | Read | Write |
|---|---|---|
| `anonymous` | Curation decide / queues / rules (no fleet, no inbox) | None |
| `repo_reviewer` | Same | `propose_sot`, `submit_claim`, scoped `ops_index_warm` for `repos[]` only |
| `all_repos_reviewer` | Same | Reviewer writes across repos; no approve; no fleet; no inbox |
| `admin` | Same + fleet observe + inbox | Approve→commit, `irc_resync`, SSH-advanced `ops_*`, inbox |

## Artifact

Prefer host file (not git secrets):

`var/clevertree-live/mcp-acl.json`

Or posted SoT (no tokens — subjects only):

`staff/mcp-acl.json` on `clevertree-chat-comments`

Example:

```json
{
  "version": 1,
  "subjects": {
    "clevertree": { "role": "admin", "repos": ["*"] },
    "reviewer@example.com": {
      "role": "repo_reviewer",
      "repos": ["clevertree-chat-comments"]
    },
    "all-review@example.com": { "role": "all_repos_reviewer", "repos": ["*"] }
  }
}
```

## Auth for writes / admin fleet

Two Bearer paths (first match wins):

1. **IRC session (primary)** — short-lived `ctmcp_…` token from `mcp_auth_begin` → admin `!mcp allow` → `mcp_auth_complete`.
2. **Ops shared secret (break-glass)** — `Authorization: Bearer $CLEVERTREE_MCP_WRITE_TOKEN` (or `CLEVERTREE_IRC_OPS_TOKEN`).

Optional `subject` after a valid Bearer may narrow the ACL role. Subject alone never authenticates.

`CLEVERTREE_MCP_AUTO_AUTH=1` is **stdio/Cursor only** (local process already holds the ops write token). Never set on the public HTTP host.

Fleet observe (`fleet_snapshot`, `fleet_drift`, `mesh_log`, `mesh_repo_status`), `irc_resync`, and inbox stay **admin-only**.

Anonymous callers never receive write/fleet/inbox access even if they guess tool names. **Unknown tool names return `unknown_tool` (JSON-RPC `-32601`), not `authentication_required`.**

### Obtaining a write token (use case 2) — IRC-gated

1. Agent calls **`mcp_auth_begin`** → `challenge_id` (`awaiting_irc`).
2. SASL **administrator** in **`#staff` or PM**: **`!mcp allow <challenge_id>`** (or `!mcp deny`). `#staff` is public-read / staff-only-speak.
3. One-time code appears in IRC **PM** **and** on the **Fleet UI Auth banner** — never in `#staff`.
4. Agent calls **`mcp_auth_complete`** with `{challenge_id, code}` → Bearer (TTL ~4h).
5. Admin helpers: `!mcp status`, `!mcp revoke`.

`mcp_auth_status` never returns the code. Ops shared Bearer remains for Cursor stdio / emergency only. Use case 1 (audit) needs **no token**. HTTP 401 responses include `WWW-Authenticate: Bearer realm="clevertree-mcp"`.

### Mesh heads + sync (admin default)

After admin Bearer, the common Fleet UI failure mode (tip drift) is:

1. `list_fleet_tasks` — see `mesh_sync_loop`
2. `fleet_drift` / `mesh_repo_status`
3. `irc_resync` with `{"node":"*"}` (IRC `RESYNC` → nodes `git fetch`; **no SSH**)
4. `fleet_drift` again

**Do not** use `ops_sync` / `ops_repair` / `ops_update` for the common case — those are SSH-advanced.

Chat-host reaches colocated `relay-ops` via `RELAY_OPS_URL=http://127.0.0.1:7780` on pub1 ([`infra/deploy-relay-ops-pub1.sh`](../infra/deploy-relay-ops-pub1.sh)). No laptop reverse tunnel.

### Fleet UI Auth banner

relay-ops `GET /api/mcp-auth` proxies chat-host `GET /api/mcp-auth/fleet`. That endpoint is **not** public: either loopback without a reverse proxy, or `X-Clevertree-Fleet-Auth` matching `CLEVERTREE_MCP_AUTH_FLEET_SECRET`. Optional override: `RELAY_CLEVERTREE_MCP_AUTH_URL`. Fleet UI is optional; Grok uses web MCP only.

## Redaction

Tokens/secrets are stripped from tool payloads. Do not publish secrets into public IRC or SoT — MCP public read mirrors that surface.

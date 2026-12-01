# MCP ACL (public read / authenticated write)

Clevertree curation + fleet MCP tools are **open for read** without authentication. **Writes** require AuthenticateMCP / Bearer token mapped through this ACL. **Email inbox is admin-only** (read and write).

## Roles

| Role | Read | Write |
|---|---|---|
| `anonymous` | All public decide + fleet **status** tools | None |
| `repo_reviewer` | Same | `propose_sot`, `submit_claim`, scoped `ops_index_warm` for `repos[]` only |
| `all_repos_reviewer` | Same | Reviewer writes across repos; no approve; no fleet mutate; no inbox |
| `admin` | Same + inbox | Approve→commit, fleet mutations, inbox |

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

## Auth for writes

1. `Authorization: Bearer $CLEVERTREE_MCP_WRITE_TOKEN` (or `CLEVERTREE_IRC_OPS_TOKEN`) → treated as **admin** unless `subject` is also sent and found in ACL.
2. Or pass `subject` matching an ACL key with a shared write token in future Clerk AuthenticateMCP builds.

Anonymous callers never receive write access even if they guess tool names.

## Redaction

Tokens/secrets are stripped from tool payloads. Do not publish secrets into public IRC or SoT — MCP public read mirrors that surface.

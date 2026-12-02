# Clevertree chat-host on Linode

Intake / chat-host runs on **Linode pub1** (`pub1.relaygateway.net`, `172.234.148.70`, `us-iad`) as systemd + Caddy.

## Deploy

```bash
bash infra/deploy-chat-host.sh
# Colocated relay-ops for MCP fleet_drift / irc_resync / mail (no laptop tunnel):
bash infra/deploy-relay-ops-pub1.sh
```

Chat-host env: `RELAY_OPS_URL=http://127.0.0.1:7780` (see `chat-host.env.example`). Admin mesh loop: `fleet_drift` → `irc_resync` → `fleet_drift` ([docs/mcp-acl.md](../../docs/mcp-acl.md)).

Optional env:

| Var | Default |
|-----|---------|
| `CLEVERTREE_CHAT_SSH` | `root@pub1.relaygateway.net` |
| `CLEVERTREE_CHAT_SSH_KEY` | `~/.ssh/id_ed25519_relay_gateway` |
| `CLEVERTREE_CHAT_REMOTE` | `/opt/clevertree-chat` |
| `CLEVERTREE_ASR_DRY_RUN` | `1` when `GROQ_API_KEY` unset |
| `GROQ_API_KEY` | Paste on pub1 for Whisper + text SI (never commit) |
| `CLEVERTREE_INVESTIGATE*` / `CLEVERTREE_ASR_SOFT_*` | Optional Free-tier soft budgets (see `docs/chat-host.md`) |
| `GROQ_TEXT_MODEL` | Default `openai/gpt-oss-20b` |
| `CLEVERTREE_PROVIDER_FAILOVER` | Text SI Groq→Bedrock on 429 (default on) |
| `AWS_*` / `CLEVERTREE_BEDROCK_*` | Optional Bedrock failover for **text only** — ASR stays Groq |

On-host files: `chat-host.env`, `caddy/Caddyfile.clevertree`, systemd `clevertree-chat.service`.

DNS: Vercel A records for `api.clevertree.chat` and `intake.myproblem.app` → pub1.

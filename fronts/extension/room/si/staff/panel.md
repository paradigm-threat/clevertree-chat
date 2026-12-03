# Staff

Public-read ops desk. Anyone may join and read. Speak is **moderated** — only voiced/opped staff and the SI bridge may talk here.

## Mesh health (live)

Status is fetched via Clevertree MCP (`fleet_drift` / `irc_resync`) after you unlock administrator Identity — nothing is written back to this markdown file.

<ct-health></ct-health>

Tip catch-up uses **IRC resync** (not SSH Synchronize). Agents use the same MCP tools.

## MCP Auth (live)

Pending challenges and one-time codes (same data as the optional Fleet Auth banner). Unlock administrator Identity, then copy from here — **never paste codes into `#staff` chat**.

<ct-mcp-auth></ct-mcp-auth>

## Approvals

Permanent tip / comments writes are queued for human review. An authenticated **administrator** (Ergo SASL account, not a soft-claim nick alone) decides in `#staff` or by private message:

- `!approve <id>` / `!approve all` — apply pending item(s)
- `!deny <id>` / `!deny all` — drop pending item(s)

Plain “approve …” / “deny …” with the id also works from the administrator account. Approved commits land as `clevertree-chat-ai` with `Approved-By` trailers.

## MCP write sessions

Same administrator may authorize **external agents** (Grok/Cursor) here or in PM:

- `!mcp allow <challenge_id>` / `!mcp deny <id>` / `!mcp status` / `!mcp revoke`

The allow line may appear in this channel. The **one-time code is PM + Staff MCP Auth panel only** — never paste codes in `#staff`. Your **browser** SI session is minted automatically when you unlock Identity — no `!mcp allow` needed for `ct-health` / inbox / this panel.

Unauthorized `!mcp` attempts are rejected and flagged in alerts.

## Related channels

<ct-channel channel="#web" label="Front door (#web)"></ct-channel>

<ct-channel channel="#alerts" label="Alerts (#alerts)"></ct-channel>

<ct-channel channel="#inbox" label="Admin inbox (#inbox)"></ct-channel>

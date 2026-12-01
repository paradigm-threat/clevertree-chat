# Staff

Public-read ops desk. Anyone may join and read. Speak is **moderated** — only voiced/opped staff and the SI bridge may talk here.

## Approvals

Permanent tip / comments writes are queued for human review. An authenticated **administrator** (Ergo SASL account, not a soft-claim nick alone) decides in `#staff` or by private message:

- `!approve <id>` / `!approve all` — apply pending item(s)
- `!deny <id>` / `!deny all` — drop pending item(s)

Plain “approve …” / “deny …” with the id also works from the administrator account. Approved commits land as `clevertree-chat-ai` with `Approved-By` trailers.

## MCP write sessions

Same administrator may authorize MCP write access here or in PM:

- `!mcp allow <challenge_id>` / `!mcp deny <id>` / `!mcp status` / `!mcp revoke`

The allow line may appear in this channel. The **one-time code is PM + Fleet UI Auth banner only** — never paste codes in `#staff`. Unauthorized `!mcp` attempts are rejected and flagged in alerts.

## Related channels

<ct-channel channel="#web" label="Front door (#web)"></ct-channel>

<ct-channel channel="#alerts" label="Alerts (#alerts)"></ct-channel>

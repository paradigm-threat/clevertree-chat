# Staff roles (posted)

This file designates who may authorize permanent changes to this repo’s comments SoT
and where the SI posts approval requests and staff status.

`#staff` is a **public-read** channel (anyone may join and read). Speak is
**moderated** (`+m`): only staff (voiced/opped) and the SI bridge may talk.
Only an **authenticated** administrator account (Ergo NickServ / SASL — not a
soft-claim display nick alone) can approve, deny, or run `!mcp`. Approvals and
MCP allow also work in a private message with that same nick.

## Roles

| Role | Nick | Notes |
|---|---|---|
| **administrator** | `clevertree` | First / sole administrator. Statements from this SASL account are authoritative. |

## Talk target

- **Channel:** `#staff`
- **PM:** same administrator nick (`clevertree`)

## What needs approval (for now)

Before the host commits as `clevertree-chat-ai`, list the batch in `#staff` (or PM) and wait:

1. Permanent modifications to the comments / tip repo
2. Rule adjustments (`rules.md` / owner-answer folds)
3. New collections
4. All ticket or topic-index creations (list every item; approve the batch)
5. FAQ permanence from `!question` / `!investigate` (temporary Bunny answers do **not** need approval; only when SI proposes standing FAQ)
6. New-group **recommendations** (`staff/channel-requests.md`) — approval records the request; humans still create the channel

## Commands (plain speech or bang)

- `!approve <id>` or `!approve all` — apply pending item(s)
- `!deny <id>` or `!deny all` — drop pending item(s)
- Plain “approve …” / “deny …” with the id also works when the speaker is the administrator account
- **MCP write sessions (`#staff` or PM):** `!mcp allow <challenge_id>` / `!mcp deny <id>` / `!mcp status` / `!mcp revoke` — SASL administrator required. The allow line may be public; the **one-time code is PM + Staff MCP Auth panel (`<ct-mcp-auth>`) only** (never paste the code in `#staff`). Unauthorized `!mcp` attempts are rejected and flagged in `#alerts`.

Unauthenticated nicks and non-administrators are ignored for decisions (their lines stay in history only).

## Git identity

Approved writes are committed by the server as **`clevertree-chat-ai`**, preferably
SSH-signed on pub1. Commit messages carry trailers such as `Approved-By: clevertree`
and `Approval-Id: …`. The human nick is never the git author of a rewritten room.

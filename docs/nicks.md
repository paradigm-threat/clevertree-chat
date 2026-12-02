# Display nicks + Ergo registration

Clevertree Chat soft-claims a **display nick** on the chat host and, on first successful claim / first post, also takes a live **Ergo NICK** for that visitor. Visitor UUID stays in `localStorage` (`clevertree.visitor`); the nick is `clevertree.nick`.

Host soft-claim: [`clevertree_chat/nick_claims.py`](../clevertree_chat/nick_claims.py). Per-visitor IRC: [`clevertree_chat/visitor_irc.py`](../clevertree_chat/visitor_irc.py).

## Guest forest nicks

If someone sends without a real name (empty / `anon` / `you`), the room **mints** a forest/nature guest nick on that first send only — e.g. `Fern7k` — from [`fronts/room/guest-nicks.js`](../fronts/room/guest-nicks.js), fills the composer name field, soft-claims it on the host (`action=name`, unlocked), **ensures an Ergo NICK session**, then continues the public post confirm.

- Same device keeps the nick in localStorage.
- Another browser: type the same unlocked nick to keep posting under it (host claim rules); a new visitor session gets its own Ergo connection under that nick when possible (suffix on collision).
- **Lock with passphrase** / passkey (Identity menu) when they want the nick reserved — locked claims also best-effort **NickServ REGISTER** on Ergo; credentials stay on the host claim record, never in public channels.
- **Remember this device** (unlock / Identity checkbox): binds a **WebAuthn passkey** + `clevertree_session` so the next cold load can unlock via `nick_unlock_session` — **never** stores the passphrase in `localStorage` or the extension hub. Legacy `clevertree.nick.savedPass.v1` plaintext rows are wiped on load; unlock once and opt into Remember this device again. Without WebAuthn (some WebViews), the passphrase is prompted each session.
- Unlocked guests may stay unregistered on NickServ but still hold a live NICK while the session is up.

No mint on cold load — only when about to post / name claim.

## Human speech vs SI bridge

- Channel and DM **egress** uses the visitor’s Ergo session (real NICK on the wire).
- The shared [`clevertree-si`](../clevertree_chat/irc_bridge.py) bridge remains the **channel ingest** observer and speaks only for SI digests / system / staff bots — not for human room speech once visitor sessions exist.
- **DMs** are real IRC `PRIVMSG` queries. Room UI stores them under Direct (`@nick`); SI panel is hidden for DM targets. Logs are visitor-private on the host (`dm:<visitor>:<peer>`).

## Administrator nick vs bots

- Soft-claim **reserved** names include `clevertree`, `clevertree-si`, `nickserv`, … — guests cannot soft-claim them.
- Bridge / SI bots: `clevertree-si`, `clevertree-ai`, `relay-bot` (`CLEVERTREE_IRC_BOT_NICKS`).
- Human **administrator** nick is **`clevertree`** (Ergo NickServ / SASL) — not on the bot denylist. Role designation: comments SoT `staff.md` (template [`default-staff.md`](default-staff.md)).
- **Change passphrase** (Identity menu): guests update the host claim hash; administrator also updates Ergo NickServ and the durable host secret (`var/.../secrets/admin-nickserv.pass`, optional `chat-host.env` patch). API: `action=nick_change_passphrase` with `current_passphrase` + `new_passphrase`.

## Future: durable identity if IRC is rebuilt

Today the IRC network (Ergo on pub1) may be wiped and rebuilt; soft claims live on host disk and visitors re-register by posting again. Longer term we want a **passworded contributor identity** (and historic contribution map) that survives a full IRC rebuild — separate from guest minting. Out of scope until that store exists; do not invent standing exceptions in the meantime.

# Ops: register administrator nick `clevertree` on Ergo (pub1)

Run after pub1 is reachable again (e.g. post-resize). Credentials stay in the password manager — never commit them.

## Goal

- Ergo account + nick reservation for **`clevertree`** (human administrator).
- Bridge bot remains **`clevertree-si`** (in `CLEVERTREE_IRC_BOT_NICKS`).
- Human `clevertree` is **not** on the bot denylist.

## Steps (NickServ / Ergo usual means)

1. SSH to pub1; connect to local Ergo (plaintext loopback or TLS 6697).
2. Register the account if missing, e.g.:

   ```
   /msg NickServ REGISTER <password> <admin-email>
   ```

   Or Ergo `ergo` CLI account create if that is how this fleet manages accounts.
3. Identify and enforce nick ownership (`nick-reservation` is already `strict` in fleet Ergo config).
4. Confirm SASL login works for nick `clevertree` (account tag present on PRIVMSG).
5. On pub1 `chat-host.env`, ensure:

   ```
   CLEVERTREE_IRC_BOT_NICKS=clevertree-si,clevertree-ai,relay-bot
   ```

   (no bare `clevertree`). Restart `clevertree-chat` after edit.
6. Join `#staff` as `clevertree` (SASL) and send a test `!deny nonexistent` — host should reply “not pending” / ignore non-authoritative speakers only; authenticated admin should get a staff ack path.

## Git signing key (same window)

While on pub1:

```bash
sudo mkdir -p /etc/clevertree-chat/git-signing
sudo ssh-keygen -t ed25519 -f /etc/clevertree-chat/git-signing/clevertree-chat-ai -N "" -C "clevertree-chat-ai@pub1"
# allowed_signers line:  clevertree-chat-ai@clevertree.chat namespaces="git" <pubkey>
sudo tee /etc/clevertree-chat/git-signing/allowed_signers >/dev/null <<EOF
clevertree-chat-ai@clevertree.chat namespaces="git" $(cat /etc/clevertree-chat/git-signing/clevertree-chat-ai.pub)
EOF
```

Add to `chat-host.env`:

```
CLEVERTREE_GIT_SIGNING_KEY=/etc/clevertree-chat/git-signing/clevertree-chat-ai
CLEVERTREE_GIT_ALLOWED_SIGNERS=/etc/clevertree-chat/git-signing/allowed_signers
CLEVERTREE_GIT_HOST_LABEL=pub1
```

Publish the **public** key in ops notes; never the private key.

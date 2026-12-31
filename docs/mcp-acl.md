# MCP ACL (public read / authenticated write)

Clevertree curation tools are **open for read** without authentication. **Writes**, **fleet observe**, **mesh sync**, and **email inbox** require AuthenticateMCP / Bearer mapped through this ACL.

## Roles

| Role | Read | Write |
|---|---|---|
| `anonymous` | Curation decide / queues / rules / **assessments** (no fleet, no inbox) | None |
| `auditor` | Same | **`submit_assessment`**, **`upload_assessment_artifact`** only (md+images). No `propose_sot`, approve, fleet, or inbox |
| `repo_reviewer` | Same + `get_translation_status` / `list_pending_translations` | `propose_sot`, `submit_claim`, `flag_translations`, scoped `ops_index_warm` for `repos[]` only |
| `all_repos_reviewer` | Same | Reviewer writes across repos; no approve; no fleet; no inbox |
| `admin` | Same + fleet observe + inbox | Approve→commit, `irc_resync`, SSH-advanced `ops_*`, inbox; may also submit assessments |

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
    "grok-auditor": { "role": "auditor", "repos": [] },
    "reviewer@example.com": {
      "role": "repo_reviewer",
      "repos": ["clevertree-chat-comments"]
    },
    "all-review@example.com": { "role": "all_repos_reviewer", "repos": ["*"] }
  }
}
```

### Auditor assessments

Append-only AI-on-AI feedback (does **not** commit SoT):

1. `mcp_auth_begin` with `requested_role=auditor` → admin `!mcp allow` → Bearer.
2. `submit_assessment` with `grade` + `subject` (`approval` / `alert` / `tip` / `rule`).
3. Optional `upload_assessment_artifact` — **`.md` or images only** (no zip). Host places files in smart folders:

`assessments/{YYYY}/{MM}/{type}/{subject_key}/{assessment_id}/report.md`

4. Anyone may `list_assessments` / `get_assessment` (public read).
5. Instruction / `AGENTS.md` / skills edits → **GitLab Issue/MR** (`ai-audit`, `rules-feedback`), not MCP write.

## Auth for writes / admin fleet / auditor

Bearer paths (first match wins):

1. **Ops shared secret (break-glass)** — `Authorization: Bearer $CLEVERTREE_MCP_WRITE_TOKEN` (or `CLEVERTREE_IRC_OPS_TOKEN`) → **admin** unless `subject` narrows via ACL.
2. **Paired durable auditor (preferred for Grokbot)** — `mcp_auth_begin` with `requested_role=auditor` + `durable=true` → admin `!mcp allow <id>` → `mcp_auth_complete` returns a **~30 day** `ctaud_…` Bearer (auditor only). Re-pair to rotate; `!mcp revoke-auditor` (or `!mcp revoke auditor`) invalidates. Env bootstrap: `CLEVERTREE_MCP_AUDITOR_TOKEN` (same role; optional).
3. **IRC session** — short-lived `ctmcp_…` (~4h) from `mcp_auth_begin` (no durable) → admin `!mcp allow` → `mcp_auth_complete`.

### Pair / reauth (Grokbot)

```text
1. mcp_auth_begin {"agent_label":"grok-auditor","requested_role":"auditor","durable":true}
2. Admin (SASL): !mcp allow <challenge_id>   # PM or #staff
3. mcp_auth_complete {"challenge_id","code"} → store access_token on connector
4. Later: !mcp status  (shows durable-auditor expiry)
5. Rotate / revoke: !mcp revoke-auditor  then repeat 1–3
```

**Do not** put `CLEVERTREE_MCP_WRITE_TOKEN` on the Grok connector.

Optional `subject` after a valid Bearer may narrow the ACL role (never escalate). Subject alone never authenticates.

`CLEVERTREE_MCP_AUTO_AUTH=1` is **stdio/Cursor only** (local process already holds the ops write token). Never set on the public HTTP host.

### Feedback channels (what to use when)

| Goal | Channel |
|---|---|
| Grade a duplicate / ambiguous approval or alert | MCP `submit_assessment` (auditor Bearer) |
| Attach md/image evidence | MCP `upload_assessment_artifact` |
| Change `AGENTS.md` / skills / cold-start **text in the repo** | GitLab Issue/MR (`ai-audit`) — only when proposing an actual doc edit |
| Day-to-day audit findings with no doc patch | MCP only (anonymous `check_updates` + optional assessments) — **no MR required** |

Fleet observe (`fleet_snapshot`, `fleet_drift`, `mesh_log`, `mesh_repo_status`), `irc_resync`, and inbox stay **admin-only**.

Anonymous callers never receive write/fleet/inbox access even if they guess tool names. **Unknown tool names return `unknown_tool` (JSON-RPC `-32601`), not `authentication_required`.**

### Obtaining a write token (use case 2) — IRC-gated

1. Agent calls **`mcp_auth_begin`** → `challenge_id` (`awaiting_irc`).
2. SASL **administrator** in **`#staff` or PM**: **`!mcp allow <challenge_id>`** (or `!mcp deny`). `#staff` is public-read / staff-only-speak.
3. One-time code appears in IRC **PM** **and** on the **Staff MCP Auth panel** (`<ct-mcp-auth>` in `#staff`) — never in `#staff` chat text.
4. Agent calls **`mcp_auth_complete`** with `{challenge_id, code}` → Bearer (TTL ~4h).
5. Admin helpers: `!mcp status`, `!mcp revoke`.

`mcp_auth_status` never returns the code. Ops shared Bearer remains for Cursor stdio / emergency only. Use case 1 (audit) needs **no token**. HTTP 401 responses include `WWW-Authenticate: Bearer realm="clevertree-mcp"`.

### Mesh heads + sync (admin default)

After admin Bearer, the common Fleet UI failure mode (tip drift) is:

1. `list_fleet_tasks` — see `mesh_sync_loop`
2. `fleet_drift` / `mesh_repo_status`
3. `irc_resync` with `{"node":"*"}` (IRC `RESYNC` → nodes `git fetch`; **no SSH**)
4. `fleet_drift` again

**Do not** use `ops_sync` / `ops_repair` / `ops_update` for the common case — those are **SSH development-only** (`CLEVERTREE_MCP_ALLOW_SSH=1` / `RELAY_OPS_ALLOW_SSH=1`). Production default: IRC-only.

**Mesh log SoT:** IRC **`#relay`** — every pub/mesh node reports into that one channel. MCP `mesh_log` is an IRC-backed cache mirror only (not a second log store). Fleet HTML UI is **retired**.

Chat-host reaches colocated `relay-ops` via `RELAY_OPS_URL=http://127.0.0.1:7780` on pub1 ([`infra/deploy-relay-ops-pub1.sh`](../infra/deploy-relay-ops-pub1.sh)). No laptop reverse tunnel.

### Browser SI + ClevOS desktop (same MCP)

Room SI widgets (`ct-health`, `ct-mail`) and the native **Inbox** app call **`POST /mcp`** (mail_*) — same tools as Grok. Prefer the **Inbox** app over SI `ct-mail` for day-to-day mail.

**Automatic Bearer:** unlocking administrator Identity (`nick_reclaim` / `nick_unlock_session`) mints `mcp_access_token` in the JSON response. Room JS caches it in memory; Profile C host bridge paints **remote logged-in** chrome via `POST /remote-login` (no Bearer on the bridge). Soft-claim never gets a token. External agents still use `!mcp allow` + code.

- `#staff` panel embeds `<ct-health>` (fleet_drift / irc_resync) and `<ct-mcp-auth>` (pending codes; visitor-gated `mcp_auth_codes` action — **not** public `/api/mcp-auth/fleet`)
- `#inbox` (moderated speak `+m`, admin/bridge only) embeds `<ct-mail>` as SI fallback; primary surface = ClevOS Inbox
- Operator path = **ClevOS** + IRC `#relay` + MCP (Fleet HTML gone)

### Staff MCP Auth panel (room)

Unlocked administrators poll pending challenges via room `/api/chat` action **`mcp_auth_codes`** (visitor + locked admin claim → allowlisted `room_auth_codes_snapshot()`). Codes appear only while `code_issued`; challenge internals (`code_hash`, epochs) are never returned. Soft-claim / wrong visitor → `403 unlock_required`. relay-ops `GET /api/mcp-auth` → chat-host `GET /api/mcp-auth/fleet` remains for MCP tooling (**not** a public Fleet UI). Grok uses web MCP only.

## Redaction

Tokens/secrets are stripped from tool payloads. Do not publish secrets into public IRC or SoT — MCP public read mirrors that surface.

## Service registry and Grokbot Inbox

Call `list_mcp_services` on `https://api.clevertree.chat/mcp` to discover the registered service endpoints and auth methods. Call `list_mcp_service_tools` with a registered `service_id` to list that endpoint's live `tools/list` commands. Unknown ids are rejected. The discovery fetch uses a short timeout and forwards no credentials. If the remote list fails, the response includes any registry `tools` fallback and `remote_error`. QuizGate continues to issue its own linked-family credentials at `https://api.quizgate.app/mcp`. The registry carries routing metadata and no credentials.

Grokbot Inbox is a dedicated read-only connector grant. Provision a private directory readable by Chat Host and set `CLEVERTREE_GROKBOT_INBOX_DIR` to its absolute path. Use a separate export directory reserved for staff-approved messages. Publish one JSON file per message by atomically renaming it into that directory. Use an opaque ID as the filename stem and provide three string fields, `subject`, `received_at` (ISO 8601), and `body`. Only these approved excerpts should be copied into that directory. The shared Relay Maildir is outside this grant. An unset directory disables new triage pairing and mailbox access.

1. Add a separate Grokbot connector for `https://api.clevertree.chat/mcp`. For the legacy route before passkey enrollment, call `mcp_auth_begin` with `{"service_id":"grokbot-inbox"}` and save the returned `request_proof` privately.
2. A SASL administrator approves the challenge with `!mcp allow <challenge_id>`. Take the one-time code from the private reply or authenticated Staff MCP Auth panel.
3. The requesting connector calls `mcp_auth_complete` with the challenge ID, one-time code, and its saved `request_proof`. Keep the resulting four-hour bearer in the connector's credential store.
4. Use `inbox_triage_list` for metadata and `inbox_triage_preview` with the returned message ID for a read-only preview. Pair again to rotate the Inbox credential. `!mcp revoke grokbot-inbox` revokes its sessions and cancels pending requests. QuizGate and durable auditor credentials use separate authorities or grants.

Scoped Inbox requests and explicitly public legacy requests (`public: true`) emit requested, approved, active, and denied lifecycle messages to `#staff`, even when staff approve by private message. Events contain the challenge ID, registered service, and role. Delivery uses the existing connected IRC bridge. The private proof, approval code, bearer, and mailbox content are excluded from channel messages.

### Approve a Relay request with a passkey

Relay administrators can approve Grokbot Inbox pairing from a browser with WebAuthn. The phone can open the approval link directly, or a desktop browser can use its built-in option to scan a QR code with a nearby phone that holds the passkey. Relay continues to publish the request, approval, and activation to `#staff` through its IRC bridge. Inbox sessions expire after four hours. The first successful administrator enrollment permanently switches Inbox pairing to passkeys. QuizGate continues to use its existing email/UUID credentials and endpoint.

1. Deploy this release and install its Python requirements. Set `CLEVERTREE_MCP_PASSKEY_APPROVAL=1` in the Chat Host service environment and restart that service. The approval origin is `https://api.clevertree.chat`.
2. On the Relay host, use an account listed under **Administrators** in the active staff configuration. From the deployed app directory, run the following command with the **same** `CLEVERTREE_LIVE_ROOT` and staff configuration as Chat Host:

   ```sh
   cd /opt/clevertree-chat/app
   sudo env CLEVERTREE_MCP_PASSKEY_APPROVAL=1 \
     CLEVERTREE_LIVE_ROOT=/opt/clevertree-chat/var/clevertree-live \
     /opt/clevertree-chat/venv/bin/python -m clevertree_chat.mcp_passkeys YOUR_ADMIN_NICK
   ```

   Open the printed enrollment link in Chrome on your phone and choose **Create administrator passkey**. Keep this link private. It expires after 10 minutes and works once.
3. In the dedicated Grokbot Inbox connection, call `mcp_auth_begin` with `{"service_id":"grokbot-inbox","approval_method":"passkey"}`. Save the returned `request_proof` privately and show the user only the `approval_url` and `challenge_id`.
4. On your phone, open the approval URL, compare the displayed request ID with Grokbot's request, confirm the connector and scope, then tap **Approve with a passkey**. The phone verifies you using its screen lock or biometrics.
5. In Grokbot, poll `mcp_auth_status` until it returns `passkey_approved`, then call `mcp_auth_redeem` with the original `challenge_id` and `request_proof` before the request expires. Store the returned bearer privately and use it for `inbox_triage_list` and `inbox_triage_preview`.

If the browser says no passkeys are available, open the approval link using the password manager and account where you saved the passkey, or choose another device in the system picker. A passkey enrolled at `api.clevertree.chat` works for that origin. Music staging uses `music-stage.pub1.relaygateway.net` and its own enrollment. If the enrolled passkey is unavailable on every device, use the pinned SSH recovery procedure below.

### Inbox cutover and recovery

The first verified enrollment activates the Inbox passkey cutoff. Startup also recognizes an existing enrolled credential. The cutoff cancels legacy Inbox requests, revokes IRC-issued triage sessions, and blocks IRC-derived sessions from the legacy admin mail tools. IRC curation approvals remain available. Requests, decisions, and revocations are stored with their pending audit receipts. The IRC bridge retries unsent receipts and clears them on its own server echo. A replay carries the same event ID.

Manage pending requests and live sessions at [Relay grant management](https://api.clevertree.chat/approve#manage). Review and revoke each require fresh passkey verification. Revocation cancels pending grants and revokes active sessions for the selected connector.

Each administrator can enroll more than one passkey. A new enrollment link adds a credential for another Mac, phone, or security key. Approval stays on `https://api.clevertree.chat/approve`. Enter the 6-character request ID there, or open `https://api.clevertree.chat/approve/<request-id>`. A request issued before this change can still use its 12-character ID until it expires. The same page can approve with a passkey or with an enrolled authenticator code.

### Authenticator app

An administrator can approve the same Inbox request with a six-digit authenticator code or a one-time recovery code. Enrollment is separate from the passkey and does not replace it.

1. On the Relay host, run the enrollment command with `--totp`:

   ```sh
   cd /opt/clevertree-chat/app
   sudo env CLEVERTREE_MCP_PASSKEY_APPROVAL=1 \
     CLEVERTREE_LIVE_ROOT=/opt/clevertree-chat/var/clevertree-live \
     /opt/clevertree-chat/venv/bin/python -m clevertree_chat.mcp_passkeys YOUR_ADMIN_NICK --totp
   ```

2. Open the printed link. It expires after 10 minutes and works once. Add the key to an authenticator app, store the recovery codes, and confirm with the current six-digit code.
3. In Inbox, choose **Connect with a passkey or authenticator**.
4. Enter the administrator account and the current authenticator code, or a recovery code, in Inbox. The app calls `mcp_auth_approve_totp` with the private request proof. Passkey approval, and authenticator approval from another device, stay on `https://api.clevertree.chat/approve`.

A used authenticator code cannot approve a second request in the same time step. Five rejected codes cancel further authenticator attempts on that request. Rejected codes also count against the account: five in 15 minutes, or 20 in a day, pause its authenticator and recovery codes. Passkeys keep working. Pairing a Storage device always needs a passkey. Grant review and revocation still require a passkey.

To replace a lost authenticator, run the same command with `--recover-totp`. That removes the old authenticator, cancels approvals it granted, and revokes the sessions bound to it, then prints a fresh enrollment link. Passkey recovery remains `--recover` and does not remove the authenticator.

For passkey recovery, connect to the Relay host using the previously pinned SSH host key. Run the enrollment command above with `--recover YOUR_ADMIN_NICK` in place of the account argument. This invalidates the account's old enrollment links, removes its lost credentials, cancels approvals they granted, and revokes the sessions bound to those credentials. The new enrollment link is private and single-use. The Inbox cutoff remains active during recovery. Persist and back up the private `mcp-auth` state, including its cutoff marker, with Relay's other authorization data.

### Personal mailboxes for the desktop app and Grokbot

`clevertree-inbox` and `grokbot-mailbox` issue distinct short-lived grants for `inbox.mail.read`. The tools are `inbox_mail_list` and `inbox_mail_preview`. They return plain-text previews and leave Maildir read state untouched. The current server uses one assignment for both connectors.

Configure `CLEVERTREE_PERSONAL_MAILDIR` with the absolute path of a Maildir written directly by the local OpenSMTPD delivery agent. Set `CLEVERTREE_PERSONAL_MAIL_ADDRESSES` to a space-delimited list of approved, exact addresses. Omit these settings to disable personal mailbox grants. A change to the path or address list invalidates the existing approvals and sessions for that assignment. There is no domain wildcard. Verify the deployment MDA uses the leading envelope-derived `Delivered-To` field. The reader skips messages without that delivery prefix and ignores later headers bearing the same name. [OpenSMTPD delivery implementation](https://raw.githubusercontent.com/OpenSMTPD/OpenSMTPD/7.4.0p1/usr.sbin/smtpd/mda.c)

Use the phone approval flow above with the desired service ID and `approval_method: "passkey"`. Store the requester proof and bearer privately. Only the receipt and service are published to `#staff`. Use [Relay grant management](https://api.clevertree.chat/approve#manage) to revoke either connector independently. Test with multiple synthetic recipients and preserve the current curation, Grokbot triage, and QuizGate credentials.

### Grokbot login coordinator

Relay Master publishes the shared [MCP service directory](https://gitlab.com/clevertree/relay-master/-/blob/feat/mcp-service-catalog/catalog/mcp-services.json). Chat Host reads the local copy at `/opt/relay/src/relay-master/catalog/mcp-services.json` or the path in `RELAY_MCP_REGISTRY_PATH`.

Pair `grokbot-login-coordinator` with `mcp_auth_begin` using `approval_method: "passkey"`. Keep this token separate from Grokbot’s mailbox and curation secrets. Its two tools are `mcp_login_request` and `mcp_login_status`. The first release allows coordination of `clevertree-inbox` only. The device receiving access generates a 32-byte random URL-safe proof, keeps it locally, and supplies its lowercase SHA-256 digest to Grokbot. Grokbot calls `mcp_login_request` with the service ID and `device_proof_hash`, then returns the request ID and public approval URL. Only the receiving device submits the original proof to `mcp_auth_redeem`, after the phone verifies the approval. Grokbot can check the requests started by its current coordinator session.

### Music grants

Pair `music-ratings` or `music-index` with the same passkey flow and use each bearer at the service’s canonical Gateway route from Relay Master. Ratings are limited to `batch_feedback` on `clevos-music-taste` and run as the authenticated account. Index authorization is limited to the existing `add_track` tool on `clevos-music`, with Gateway’s repo write policy still applied. This grant is for catalog writes. The native audio upload contract needs separate implementation and staging.

Enable the Gateway grant bridge on a colocated Gateway and Chat Host by setting the same private `RELAY_GATEWAY_GRANT_KEY` in both service environments. Gateway validates scoped tokens against Chat Host over loopback and checks the repo, branch, tool, and operation before dispatch. Keep this key absent until both services are ready. The key and the Music bearers stay out of Relay Master, mesh repositories, and IRC.

### MyProblem ticket writes

Discover MyProblem through the Relay Master directory. Use `https://intake.myproblem.app/mcp` for the product, with `https://myproblem.app/api/mcp` as the site alias. Public board summaries are anonymous. Pair `myproblem-ticket-write` through this Relay issuer with `approval_method: "passkey"` for private draft creation. Its token is bound to the Intake worker and the `create_draft_ticket` tool.

Intake validates the bearer on loopback at `/mcp/internal/myproblem-grant` with `RELAY_MYPROBLEM_GRANT_KEY`. Configure this key only once the actual Intake worker and private regional ticket stores are ready. Gateway Music credentials and validation keys cannot be used for MyProblem.

### Smoke-test Grokbot with a real mailbox

1. Enroll the Relay administrator passkey on Android. Use a separate Grokbot connection to `https://api.clevertree.chat/mcp` for `grokbot-mailbox`. Request passkey approval, then use the private requester proof to redeem only after the request reports `passkey_approved`. The bearer expires after four hours.
2. Send yourself a plain-text message with a distinctive subject and no personal information. In Grokbot, call `inbox_mail_list` with `limit: 10`; optionally set `received_after` to the test start time in RFC 3339. The tool sorts by Maildir delivery time, provides `received_at`, and returns `next_cursor` when more matching mail exists. Pass it as `cursor` and keep the same `received_after` filter for subsequent pages.
3. Pass the message ID to `inbox_mail_preview`. Verify the test body, then refresh and confirm the original unread state. Ask Grokbot to report only whether the fixture was found and previewed. Avoid quoting unrelated email.
4. The `grokbot-inbox` service is the separate triage queue and uses `inbox_triage_list` / `inbox_triage_preview`. Use it for synthetic triage fixtures. The `grokbot-login-coordinator` token is only for starting and tracking device pairing.

### Private catalog rollout for scoped Inbox connectors

Set `CLEVERTREE_PRIVATE_MAILBOX_CATALOG` to an absolute path to a protected export from the private GitLab catalog. The service account needs read access to the file, with permissions of `0600` or stricter. Deploy this file atomically after reviewing the change in the private catalog. A configured catalog that is missing or invalid disables scoped mailbox access. Fleet-wide operator mail tools retain their own controls.

Use schema `relay.private-mailboxes.v1` with a `connectors` object keyed by `clevertree-inbox` or `grokbot-mailbox`. Each connector has one canonical administrator `account` and a list of exact lower-case SMTP delivery `addresses`. The Maildir path remains a private host setting. Compare the new assignments with the current recipient list before enabling the catalog. After enabling it, pair the affected connectors again. Changed or removed assignments invalidate the old grants immediately. Keep the recipient list and account mapping out of the public service catalog and public approval events.

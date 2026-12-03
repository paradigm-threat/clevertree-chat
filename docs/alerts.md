# Alerts journal + `#alerts` digest

Plain-spoken rules for the ephemeral MCP alert binary-log. Host automation reads this file (or `var/clevertree-live/alerts.md` override). Change numbers here—do not hard-code product exceptions in Python.

## Purpose

Agents (Cursor, Grok, or anything calling MCP) poll **`check_updates`** with their own **cursor** (position). The journal is a short, pruned notification history—not a full IRC mirror and not comments SoT.

`#alerts` is the public IRC firehose for the same digests (one compact line per tick when there is activity).

## Digest modes

| Mode | When | Bucket |
|---|---|---|
| **Live** | Automation healthy | ~**60 seconds** (`digest_interval_s`) |
| **Historic batch** | One-shot operator backfill (`scripts/backfill_alerts_hourly.py`) | **UTC hour** |
| **Downtime catch-up** | Resume after a gap ≥ `catchup_gap_s` | **UTC hour** for the missed window, then return to live minute |

Do **not** replay old rings as minute digests. Hourly is only for historic backfill and outage catch-up.

Line shapes (pointers only — counts + tips, never full chat bodies):

- Live: `alert seq=42 irc+12 tips=web,ga-general claims=1`
- Historic / catch-up: `alert historic hour=2026-11-30T15Z irc+12 tips=web,ga-general`

## Cursor

- Each agent keeps its own position. Returned **`cursor` is the last scanned journal `seq`** after this poll window (not necessarily the last *returned* alert when filters apply).
- **`cursor=0` or missing** means: start at the **oldest retained** journal entry and walk forward (including “old” alerts still in the window).
- Retention defaults: **`max_age_hours: 48`**, **`max_lines: 500`** (see below). Agents do not need history older than the journal window.
- Persistence is **opt-in**: `check_updates(..., persist_cursor=true, agent_id=…)` or explicit `set_agent_cursor`. `agent_id` alone does **not** write a watermark.
- **`needs_attention` / `work_remaining`** is true when new alerts need handling **or** pending claims/approvals/questions/**open assessments** remain — even at the journal tail.
- **`counts.assessments_open`** and **`assessment_ids_sample`** (up to 5 ids) ship on the same `check_updates` response so agents do not need a second discovery call for auditor feedback.

## Digest tick (live)

- **Interval:** about **60 seconds** between digests (`digest_interval_s`).
- If nothing new since the last digest, **skip** (no empty spam).
- Each digest is **one** journal record plus **one** `#alerts` PRIVMSG when activity exists.
- Digest content = **counts + where to look** (tips / channels / repos)—not a copy of every chat line.

## Downtime catch-up

- When `last_digest_ts` is older than **`catchup_gap_s`** (default **600**), the next tick emits **hourly** digests for the gap (skip empty hours), posts them to `#alerts`, advances high-water marks, then resumes minute mode.
- Same noise filters as live.

## Historic batch

- Operator tool scans host `irc-logs/` (segs / current / archive) and fills `#alerts` + journal with one line per non-empty UTC hour.
- Idempotent on `hour=` key. Source depth = whatever is retained on the host disk.
- Going forward, do not re-run unless rebuilding after wipe; routine automation stays on the minute tick (+ catch-up after gaps).

## What counts as activity

Include in a digest when any of these moved since the last tick (or within an hour bucket for historic/catch-up):

- Human IRC/room lines in cached channels (see noise filters)
- Pending claim queue depth / new claims (live / catch-up; historic prefers IRC signal)
- Pending staff approval items (live / catch-up)
- Optional: comments tip directory mtime churn under scanned pages (capped; live)

## Noise filters

Ignore for IRC activity counts:

- Bot nicks (`clevertree-si`, `clevertree-ai`, `relay-bot`, and env `CLEVERTREE_IRC_BOT_NICKS`)
- Lines starting with `SI:` / `SI question`
- Lines starting with `alert seq=` or `alert historic`

Digest lines in `#alerts` itself are not re-counted as tip activity.

## Journal prune

- Keep at most **500** lines (`max_lines`)
- Drop entries older than **48 hours** (`max_age_hours`)
- When pruned, agents that still hold a cursor below the new head should treat the next poll as **from the new head** (server may clamp)
- IRC `#alerts` history may outlive the journal window; MCP agents only need the retained journal.

## Prior-action assessment

When an agent walks an alert (including `historic_hour` / catch-up), MCP attaches a soft status:

- **unhandled** — no clear standing follow-up for those tips
- **handled** — queue cleared / recent staff propose / newer standing files look intentional
- **needs_review** — something was done but fraud/scrub/staff follow-up may still be needed

The agent decides whether to update SoT, re-prompt `#staff`, or ask for warn/ban via staff propose—never silent auto-bans.

## MCP poll loop

1. `check_updates(cursor)` — default `cursor=0` on first run (audit: no token)  
2. If `work_remaining`: inspect alerts + `list_queues` / `list_approvals`  
3. For each tip under review: `get_decide_context` / `get_alert` / assess  
4. **Audit stops here.** Use case 2 only: `propose_sot` / admin `decide_approval`  
5. Pass returned `cursor` next poll (~30s if `work_remaining`, else ~90s)

## Defaults (host may load these keys)

```
digest_interval_s: 60
catchup_gap_s: 600
historic_bucket: hour
max_lines: 500
max_age_hours: 48
repo_mtime_scan: true
repo_mtime_tips_cap: 40
alerts_channel: #alerts
```

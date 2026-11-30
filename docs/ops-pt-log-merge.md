# Ops: merge legacy `#pt-*` logs into `#pt`

Run on **pub1** after shipping topics.json + bridge join of `#pt` / `#web`.

**Status (2026-11-30):** merge installed. Durable `#pt` JSONL + `history.sqlite` hold **5407** tagged messages (post SI-ask/E2E purge). Legacy `pt-*` dirs remain read-only backup. Tip doc: `paradigm-threat-files/docs/PT_CHAT_LOG_MERGE.md`.

```bash
# From clevertree-chat checkout with topics index:
python3 scripts/consolidate_pt_channels.py \
  --log-dir /opt/relay/chat/logs \
  --topics /path/to/paradigm-threat-files/chat/topics.json \
  --write /tmp/pt-merged.jsonl

# Review unmapped slug report, curate chat/topics.json, re-run if needed.
# Install merged history into #pt log dir; leave #pt-* read-only, then remove when empty.
# Keep #logs-pt.

# Noise purge + reindex (after merge):
python3 scripts/purge_pt_noise.py --log-dir /opt/relay/chat/logs/pt
# on pub1 with chat-edge:
node scripts/reindex_pt_history.mjs
```

Env: `CLEVERTREE_IRC_CONSOLIDATE_PT=1` (default). Bridge auto-joins `#pt`, `#web`, craft rooms.

Batch SI-ask IRC announces are **skipped** for consolidated `#pt` (`batch_hooks._announce_questions_irc`) so the newest history page stays human chat.

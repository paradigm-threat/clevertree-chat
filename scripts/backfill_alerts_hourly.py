#!/usr/bin/env python3
"""One-shot hourly historic backfill into #alerts + alert journal.

Scans host irc-logs (current/segs/archive), buckets by UTC hour, posts
pointer digests. Idempotent on hour= keys already in the journal.

Usage:
  CLEVERTREE_LIVE_ROOT=/opt/clevertree-chat/var/clevertree-live \\
    python3 scripts/backfill_alerts_hourly.py --dry-run
  ... --since 2026-11-26T00:00:00Z
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _parse_when(raw: str) -> float:
    text = (raw or "").strip()
    if not text:
        return 0.0
    if text.isdigit():
        return float(text)
    dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def main() -> int:
    parser = argparse.ArgumentParser(description="Hourly historic #alerts backfill")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--since", default="", help="ISO or epoch (inclusive)")
    parser.add_argument("--until", default="", help="ISO or epoch (inclusive)")
    parser.add_argument(
        "--no-irc",
        action="store_true",
        help="Journal + room cache only (no PRIVMSG)",
    )
    parser.add_argument(
        "--rate",
        type=float,
        default=0.3,
        help="Seconds between PRIVMSG (default 0.3)",
    )
    parser.add_argument(
        "--live-root",
        default="",
        help="Override CLEVERTREE_LIVE_ROOT",
    )
    args = parser.parse_args()
    if args.live_root:
        os.environ["CLEVERTREE_LIVE_ROOT"] = args.live_root

    from clevertree_chat import alerts_journal

    since = _parse_when(args.since) if args.since else 0.0
    until = _parse_when(args.until) if args.until else None
    result = alerts_journal.historic_hourly_backfill(
        since_epoch=since,
        until_epoch=until,
        dry_run=bool(args.dry_run),
        post_irc=not args.no_irc,
        cache_room=True,
        rate_sleep_s=max(0.0, float(args.rate)),
    )
    print(json.dumps(result, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())

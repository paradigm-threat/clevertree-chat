"""Alert journal seq cursor, prune, digest (no full IRC body mirror)."""

from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from clevertree_chat import alerts_journal, mcp_curation


class AlertsJournalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        live = root / "live"
        live.mkdir()
        self.env = mock.patch.dict(
            os.environ,
            {"CLEVERTREE_LIVE_ROOT": str(live)},
            clear=False,
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        # Reset module paths via live_root env
        self.live = live

    def test_cursor_zero_reads_all_retained(self):
        a = alerts_journal.append_record(
            kind="irc_digest",
            summary="alert seq=1 irc+1 tips=web",
            pointers={"tips": ["web"], "counts": {"irc": 1}},
        )
        b = alerts_journal.append_record(
            kind="claim_backlog",
            summary="alert seq=2 claims=1",
            pointers={"tips": ["ga-general"], "counts": {"claims": 1}},
        )
        self.assertEqual(a["seq"], 1)
        self.assertEqual(b["seq"], 2)
        rows, nxt = alerts_journal.read_from_seq(0)
        self.assertEqual(len(rows), 2)
        self.assertEqual(nxt, 2)
        rows2, nxt2 = alerts_journal.read_from_seq(1)
        self.assertEqual(len(rows2), 1)
        self.assertEqual(rows2[0]["seq"], 2)
        self.assertEqual(nxt2, 2)
        empty, nxt3 = alerts_journal.read_from_seq(2)
        self.assertEqual(empty, [])
        self.assertEqual(nxt3, 2)

    def test_prune_max_lines(self):
        for i in range(5):
            alerts_journal.append_record(
                kind="irc_digest",
                summary=f"n={i}",
                pointers={"tips": ["web"]},
            )
        dropped = alerts_journal.prune_journal(max_lines=2, max_age_hours=9999)
        self.assertGreaterEqual(dropped, 3)
        rows, _ = alerts_journal.read_from_seq(0)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["seq"], 4)
        self.assertEqual(rows[1]["seq"], 5)

    def test_set_agent_cursor(self):
        out = alerts_journal.set_agent_cursor("cursor-agent", 7)
        self.assertTrue(out["ok"])
        self.assertEqual(alerts_journal.get_agent_cursor("cursor-agent"), 7)

    def test_digest_does_not_copy_bodies(self):
        from clevertree_chat import irc_log_cache

        # Seed IRC with a human line
        irc_log_cache.append_line(
            "web",
            body="hello from human about routing",
            visitor="alice",
            nick="alice",
            source="test",
            rotate=False,
        )
        rec = alerts_journal.build_digest(force=True)
        self.assertIsNotNone(rec)
        assert rec is not None
        self.assertIn("seq", rec)
        self.assertNotIn("hello from human", json.dumps(rec))
        self.assertIn("web", rec.get("pointers", {}).get("tips") or [])
        # Second quiet tick should skip
        rec2 = alerts_journal.build_digest(force=True)
        # force=True bypasses interval but still quiet-skips if no new activity
        self.assertIsNone(rec2)

    def test_check_updates_mcp(self):
        alerts_journal.append_record(
            kind="irc_digest",
            summary="alert seq=1 irc+2 tips=web",
            pointers={"tips": ["web"], "channels": ["#web"], "counts": {"irc": 2}},
        )
        out = mcp_curation.call_tool(
            "check_updates",
            {"agent_id": "test-agent", "cursor": "0", "limit": 10},
        )
        self.assertTrue(out.get("ok"))
        self.assertEqual(out.get("cursor"), "1")
        self.assertTrue(out.get("alerts"))
        self.assertIn("handling", out["alerts"][0])
        self.assertEqual(out.get("alerts_channel"), "#alerts")
        # Returning agent sees nothing new
        out2 = mcp_curation.call_tool(
            "check_updates",
            {"agent_id": "test-agent", "cursor": out["cursor"]},
        )
        self.assertEqual(out2.get("alerts"), [])
        detail = mcp_curation.call_tool("get_alert", {"seq": "1"})
        self.assertTrue(detail.get("ok"))
        cur = mcp_curation.call_tool(
            "set_agent_cursor", {"agent_id": "test-agent", "cursor": "1"}
        )
        self.assertTrue(cur.get("ok"))

    def _write_log_line(self, tip: str, *, ts: str, body: str, nick: str = "alice") -> None:
        from clevertree_chat import irc_log_cache

        path = irc_log_cache.irc_logs_dir(tip) / "current.jsonl"
        row = {
            "ts": ts,
            "topic": tip,
            "channel": f"#{tip}",
            "nick": nick,
            "visitor": nick,
            "body": body,
            "id": f"id-{ts}-{nick}",
        }
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")

    def test_hourly_bucket_and_idempotent_backfill(self):
        self._write_log_line(
            "web", ts="2026-11-30T15:10:00Z", body="need help finding a channel"
        )
        self._write_log_line(
            "web", ts="2026-11-30T15:40:00Z", body="another human line"
        )
        self._write_log_line(
            "ga-general", ts="2026-11-30T16:05:00Z", body="georgia tip talk"
        )
        dry = alerts_journal.historic_hourly_backfill(dry_run=True, post_irc=False)
        self.assertTrue(dry.get("ok"))
        self.assertEqual(dry.get("hours_total"), 2)
        self.assertEqual(dry["preview"][0]["hour"], "2026-11-30T15")
        self.assertNotIn("need help", json.dumps(dry))

        run1 = alerts_journal.historic_hourly_backfill(
            dry_run=False, post_irc=False, cache_room=True, rate_sleep_s=0
        )
        self.assertEqual(run1.get("hours_total"), 2)
        self.assertEqual(run1.get("records"), 2)
        rows, _ = alerts_journal.read_from_seq(0, limit=20)
        historic = [r for r in rows if r.get("kind") == "historic_hour"]
        self.assertEqual(len(historic), 2)
        self.assertIn("hour=2026-11-30T15Z", historic[0]["summary"])

        run2 = alerts_journal.historic_hourly_backfill(
            dry_run=False, post_irc=False, cache_room=False, rate_sleep_s=0
        )
        self.assertEqual(run2.get("hours_total"), 0)
        rows2, _ = alerts_journal.read_from_seq(0, limit=50)
        self.assertEqual(
            len([r for r in rows2 if r.get("kind") == "historic_hour"]), 2
        )

    def test_catchup_hourly_after_gap(self):
        # Seed older activity and a stale last_digest_ts
        from datetime import datetime, timezone

        self._write_log_line(
            "il-general", ts="2026-11-29T12:20:00Z", body="israel chat line"
        )
        since_ep = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc).timestamp()
        until_ep = datetime(2026, 11, 29, 13, 0, tzinfo=timezone.utc).timestamp()
        out = alerts_journal.catchup_hourly(
            since_epoch=since_ep, until_epoch=until_ep, post_irc=False
        )
        self.assertTrue(out.get("ok"))
        self.assertIn("2026-11-29T12", out.get("hours") or [])
        self.assertTrue(out.get("records"))
        # digest_tick should take catchup path when gap large
        state_path = alerts_journal.state_path()
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["last_digest_ts"] = time.time() - 10_000
        state_path.write_text(json.dumps(state) + "\n", encoding="utf-8")
        self._write_log_line(
            "web",
            ts=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            body="fresh after outage",
        )
        tick = alerts_journal.digest_tick(force=True)
        self.assertIsNotNone(tick)
        assert tick is not None
        self.assertEqual(tick.get("mode"), "catchup")


if __name__ == "__main__":
    unittest.main()

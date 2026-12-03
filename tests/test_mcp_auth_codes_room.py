"""Room mcp_auth_codes ACL + !mcp allow private_reply never leaks to channel."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clevertree_chat import live_runtime as live
from clevertree_chat import mcp_auth, nick_claims


class McpAuthCodesRoomTests(unittest.TestCase):
    def setUp(self) -> None:
        live._service = None
        live._store = None
        live._pages.clear()
        live._visitors.clear()
        live.stop_drain_worker()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.comments = tempfile.TemporaryDirectory()
        self.addCleanup(self.comments.cleanup)
        root = Path(self.tmp.name)
        self.env = mock.patch.dict(
            os.environ,
            {
                "CLEVERTREE_LIVE_ROOT": str(root / "live"),
                "CLEVERTREE_COMMENTS_PATH": self.comments.name,
                "CLEVERTREE_SEED_FIXTURES": "0",
                "CLEVERTREE_IRC_ENABLE": "0",
                "CLEVERTREE_MCP_WRITE_TOKEN": "",
                "CLEVERTREE_IRC_OPS_TOKEN": "",
                "CLEVERTREE_MCP_AUTO_AUTH": "0",
                "CLEVERTREE_AUTH_PEPPER": "test-pepper",
            },
            clear=False,
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    def tearDown(self) -> None:
        live.stop_drain_worker()

    def _unlock_admin(self, visitor: str = "vis-admin") -> None:
        nick_claims.write_claim(
            "clevertree",
            visitor=visitor,
            locked=True,
            allow_reserved_admin=True,
        )

    def test_guest_rejected(self) -> None:
        status, body = live.dispatch(
            {"action": "mcp_auth_codes", "name": "guest", "visitor": "vis-x"},
            {},
        )
        self.assertEqual(status, 403)
        self.assertEqual(body.get("error"), "admin_required")

    def test_admin_soft_claim_rejected(self) -> None:
        nick_claims.write_claim(
            "clevertree",
            visitor="vis-admin",
            locked=False,
            allow_reserved_admin=True,
        )
        status, body = live.dispatch(
            {
                "action": "mcp_auth_codes",
                "name": "clevertree",
                "visitor": "vis-admin",
            },
            {},
        )
        self.assertEqual(status, 403)
        self.assertEqual(body.get("error"), "unlock_required")

    def test_wrong_visitor_rejected(self) -> None:
        self._unlock_admin("vis-admin")
        status, body = live.dispatch(
            {
                "action": "mcp_auth_codes",
                "name": "clevertree",
                "visitor": "vis-other",
            },
            {},
        )
        self.assertEqual(status, 403)
        self.assertEqual(body.get("error"), "unlock_required")

    def test_unlocked_admin_sees_code_allowlisted(self) -> None:
        self._unlock_admin("vis-admin")
        begin = mcp_auth.begin_challenge(agent_label="harden-agent")
        cid = begin["challenge_id"]
        allowed = mcp_auth.allow_challenge(cid, account="clevertree")
        self.assertTrue(allowed.get("ok"), allowed)
        code = allowed["code"]

        status, body = live.dispatch(
            {
                "action": "mcp_auth_codes",
                "name": "clevertree",
                "visitor": "vis-admin",
            },
            {},
        )
        self.assertEqual(status, 200, body)
        self.assertTrue(body.get("ok"))
        rows = body.get("challenges") or []
        match = next((r for r in rows if r.get("challenge_id") == cid), None)
        self.assertIsNotNone(match)
        assert match is not None
        self.assertEqual(match.get("code"), code)
        # Allowlist: no challenge internals.
        for row in rows:
            self.assertNotIn("code_hash", row)
            self.assertNotIn("fleet_code", row)
            self.assertNotIn("expires_epoch", row)
            self.assertNotIn("code_expires_epoch", row)

    def test_room_allow_keeps_code_out_of_channel_reply(self) -> None:
        self._unlock_admin("vis-admin")
        begin = mcp_auth.begin_challenge(agent_label="room-allow")
        cid = begin["challenge_id"]
        out = mcp_auth.handle_room_command(
            visitor="vis-admin",
            nick="clevertree",
            body=f"!mcp allow {cid}",
            topic="#staff",
        )
        self.assertTrue(out and out.get("ok"), out)
        assert out is not None
        reply = str(out.get("reply") or "")
        private = str(out.get("private_reply") or "")
        code = str(out.get("code") or "")
        self.assertTrue(code)
        self.assertNotIn("code=", reply)
        self.assertNotIn(code, reply)
        self.assertIn(f"code={code}", private)

    def test_room_auth_snapshot_strips_code_when_awaiting(self) -> None:
        begin = mcp_auth.begin_challenge(agent_label="awaiting-only")
        cid = begin["challenge_id"]
        snap = mcp_auth.room_auth_codes_snapshot()
        row = next(
            (r for r in snap.get("challenges") or [] if r.get("challenge_id") == cid),
            None,
        )
        self.assertIsNotNone(row)
        assert row is not None
        self.assertEqual(row.get("status"), "awaiting_irc")
        self.assertNotIn("code", row)

    def test_fanout_channel_ack_redacts_code(self) -> None:
        self._unlock_admin("vis-admin")
        begin = mcp_auth.begin_challenge(agent_label="fanout-allow")
        cid = begin["challenge_id"]

        channel_replies: list[str] = []
        pms: list[tuple[str, str]] = []

        class _Client:
            def privmsg(self, target: str, text: str) -> None:
                pms.append((target, text))

        class _Bridge:
            def __init__(self) -> None:
                self._client = _Client()

            def announce_submit(self, *a, **k) -> None:
                return None

        def capture_reply(topic, text, author):
            channel_replies.append(str(text))

        with mock.patch(
            "clevertree_chat.channel_asr.default_channel_reply",
            side_effect=capture_reply,
        ), mock.patch(
            "clevertree_chat.irc_bridge.get_bridge", return_value=_Bridge()
        ), mock.patch(
            "clevertree_chat.visitor_irc.send_channel", return_value=True
        ), mock.patch.object(live.HUB, "broadcast"):
            live.fanout_submit(
                "#staff",
                "vis-admin",
                {"body": f"!mcp allow {cid}", "comment_id": "c-mcp"},
                source="ws",
                nick="clevertree",
            )

        self.assertTrue(channel_replies, "expected channel ack")
        for text in channel_replies:
            self.assertNotIn("code=", text)
        # PM should carry the code.
        self.assertTrue(any("code=" in t for _, t in pms), pms)
        for dest, text in pms:
            if "code=" in text:
                self.assertEqual(dest, "clevertree")


if __name__ == "__main__":
    unittest.main()

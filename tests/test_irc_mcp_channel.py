"""#staff !mcp allow — channel ack without code; PM carries code."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clevertree_chat import mcp_auth
from clevertree_chat.irc_bridge import IrcBridge


class _FakeClient:
    def __init__(self) -> None:
        self.nick = "clevertree-si"
        self.msgs: list[tuple[str, str]] = []

    def privmsg(self, target: str, text: str) -> None:
        self.msgs.append((target, text))


class IrcMcpChannelTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.env = mock.patch.dict(
            os.environ,
            {"CLEVERTREE_LIVE_ROOT": str(root / "live")},
            clear=False,
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_channel_allow_hides_code(self) -> None:
        begin = mcp_auth.begin_challenge(agent_label="t")
        cid = begin["challenge_id"]
        bridge = IrcBridge.__new__(IrcBridge)
        client = _FakeClient()
        bridge._client = client  # type: ignore[attr-defined]

        with mock.patch(
            "clevertree_chat.staff_roles.is_authoritative_admin", return_value=True
        ):
            ok = bridge._handle_mcp_auth(
                "clevertree",
                f"!mcp allow {cid}",
                target="#staff",
                tags={"account": "clevertree"},
            )
        self.assertTrue(ok)
        # Channel ack present, no code=
        ch_msgs = [t for dest, t in client.msgs if dest == "#staff"]
        self.assertTrue(ch_msgs)
        self.assertTrue(any("allowed" in m for m in ch_msgs))
        self.assertFalse(any("code=" in m for m in ch_msgs))
        # Code only via PM to the admin nick — never channel.
        for dest, t in client.msgs:
            if dest == "#staff":
                self.assertNotIn("code=", t)
        pm_codes = [t for dest, t in client.msgs if dest == "clevertree" and "code=" in t]
        self.assertTrue(pm_codes, client.msgs)

    def test_unauthorized_flags_alerts(self) -> None:
        bridge = IrcBridge.__new__(IrcBridge)
        client = _FakeClient()
        bridge._client = client  # type: ignore[attr-defined]
        with mock.patch(
            "clevertree_chat.staff_roles.is_authoritative_admin", return_value=False
        ):
            ok = bridge._handle_mcp_auth(
                "intruder", "!mcp allow deadbeef", target="#staff", tags={}
            )
        self.assertTrue(ok)
        joined = " | ".join(t for _, t in client.msgs)
        self.assertIn("SASL administrator required", joined)
        self.assertTrue(any(d == "#alerts" for d, _ in client.msgs))


if __name__ == "__main__":
    unittest.main()

"""IRC-gated MCP write session: begin → allow → complete."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clevertree_chat import mcp_acl, mcp_auth, mcp_curation


class McpAuthFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.env = mock.patch.dict(
            os.environ,
            {
                "CLEVERTREE_LIVE_ROOT": str(root / "live"),
                "RELAY_PERMISSIONS_PATH": str(root / "permissions.json"),
                "CLEVERTREE_MCP_WRITE_TOKEN": "",
                "CLEVERTREE_IRC_OPS_TOKEN": "",
                "CLEVERTREE_MCP_AUTO_AUTH": "0",
            },
            clear=False,
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        (root / "permissions.json").write_text(
            '{"schema":"relay.permissions.v1","users":{'
            '"clevertree":{"mcp_role":"admin","grants":["fleet.manage"]}}}\n',
            encoding="utf-8",
        )

    def test_begin_allow_complete_authorizes_write(self):
        begin = mcp_curation.call_tool(
            "mcp_auth_begin",
            {"agent_label": "test-agent", "requested_role": "admin"},
        )
        self.assertTrue(begin.get("ok"), begin)
        cid = begin["challenge_id"]
        st = mcp_curation.call_tool("mcp_auth_status", {"challenge_id": cid})
        self.assertEqual(st.get("status"), "awaiting_irc")
        self.assertNotIn("code", st)

        allowed = mcp_auth.allow_challenge(cid, account="clevertree")
        self.assertTrue(allowed.get("ok"), allowed)
        code = allowed["code"]
        self.assertEqual(len(code), 8)

        # Fleet snapshot may show code; MCP status must not
        fleet = mcp_auth.fleet_snapshot()
        self.assertTrue(any(c.get("code") == code for c in fleet.get("challenges") or []))
        st2 = mcp_curation.call_tool("mcp_auth_status", {"challenge_id": cid})
        self.assertEqual(st2.get("status"), "code_issued")
        self.assertNotIn("code", st2)

        done = mcp_curation.call_tool(
            "mcp_auth_complete", {"challenge_id": cid, "code": code}
        )
        self.assertTrue(done.get("ok"), done)
        token = done.get("access_token")
        self.assertTrue(token and str(token).startswith("ctmcp_"), done)

        # Wrong code after complete fails
        again = mcp_curation.call_tool(
            "mcp_auth_complete", {"challenge_id": cid, "code": code}
        )
        self.assertFalse(again.get("ok"))

        principal = mcp_acl.resolve_principal(f"Bearer {token}")
        self.assertTrue(principal.get("authenticated"))
        self.assertEqual(principal.get("role"), "admin")
        self.assertEqual(principal.get("auth_via"), "irc_session")

    def test_mint_browser_session_admin_only(self):
        bad = mcp_auth.mint_browser_session("guestnick")
        self.assertFalse(bad.get("ok"))
        good = mcp_auth.mint_browser_session("clevertree")
        self.assertTrue(good.get("ok"), good)
        token = good.get("access_token")
        self.assertTrue(token and str(token).startswith("ctmcp_"))
        principal = mcp_acl.resolve_principal(f"Bearer {token}")
        self.assertTrue(principal.get("authenticated"))
        self.assertEqual(principal.get("role"), "admin")
        self.assertEqual(principal.get("auth_via"), "browser_unlock")
        # Admin-only fleet tool
        drift = mcp_curation.call_tool(
            "fleet_drift", {}, authorization=f"Bearer {token}"
        )
        # Public read: may be unreachable in unit env, but never an auth error
        self.assertNotIn("admin_only", str(drift.get("error") or ""), drift)

        # Write tool with session Bearer
        out = mcp_curation.call_tool(
            "propose_sot",
            {
                "summary": "mcp-auth-soak test",
                "writes": {"pages/web/notes/mcp-auth-soak-test.md": "# soak\n"},
            },
            authorization=f"Bearer {token}",
        )
        self.assertTrue(out.get("ok"), out)

    def test_deny_and_bad_code(self):
        begin = mcp_auth.begin_challenge(agent_label="x")
        cid = begin["challenge_id"]
        mcp_auth.deny_challenge(cid, account="clevertree")
        st = mcp_auth.challenge_status(cid)
        self.assertEqual(st.get("status"), "denied")

        begin2 = mcp_auth.begin_challenge(agent_label="y")
        cid2 = begin2["challenge_id"]
        allowed = mcp_auth.allow_challenge(cid2, account="clevertree")
        bad = mcp_auth.complete_challenge(cid2, "DEADBEEF")
        self.assertFalse(bad.get("ok"))
        self.assertEqual(bad.get("error"), "invalid_code")
        good = mcp_auth.complete_challenge(cid2, allowed["code"])
        self.assertTrue(good.get("ok"), good)

    def test_ops_token_still_works(self):
        with mock.patch.dict(
            os.environ,
            {"CLEVERTREE_MCP_WRITE_TOKEN": "ops-secret-token-xyz"},
            clear=False,
        ):
            p = mcp_acl.resolve_principal("Bearer ops-secret-token-xyz")
            self.assertTrue(p.get("authenticated"))
            self.assertEqual(p.get("auth_via"), "ops_token")


if __name__ == "__main__":
    unittest.main()

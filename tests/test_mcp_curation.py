"""Public-read / auth-write MCP curation tools."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clevertree_chat import mcp_acl, mcp_curation


class AclTests(unittest.TestCase):
    def test_anonymous_can_read(self):
        p = mcp_acl.resolve_principal(None)
        self.assertEqual(p["role"], "anonymous")
        gate = mcp_acl.authorize_tool("get_decide_context", p)
        self.assertTrue(gate["ok"])

    def test_anonymous_cannot_write(self):
        p = mcp_acl.resolve_principal(None)
        gate = mcp_acl.authorize_tool("propose_sot", p, repo="clevertree-chat-comments")
        self.assertFalse(gate["ok"])

    def test_inbox_admin_only(self):
        p = mcp_acl.resolve_principal(None)
        self.assertFalse(mcp_acl.authorize_tool("mail_list", p)["ok"])
        admin = {"role": "admin", "repos": ["*"], "authenticated": True, "subject": "a"}
        self.assertTrue(mcp_acl.authorize_tool("mail_list", admin)["ok"])

    def test_write_token_admin(self):
        with mock.patch.dict(
            os.environ,
            {"CLEVERTREE_MCP_WRITE_TOKEN": "secret-write", "CLEVERTREE_MCP_AUTO_AUTH": "0"},
            clear=False,
        ):
            p = mcp_acl.resolve_principal("Bearer secret-write")
            self.assertTrue(p["authenticated"])
            self.assertEqual(p["role"], "admin")
            self.assertTrue(mcp_acl.authorize_tool("ops_sync", p)["ok"])
            # Without Bearer and without AUTO_AUTH, stay anonymous
            p2 = mcp_acl.resolve_principal(None)
            self.assertEqual(p2["role"], "anonymous")

    def test_auto_auth_stdio_only(self):
        with mock.patch.dict(
            os.environ,
            {
                "CLEVERTREE_MCP_WRITE_TOKEN": "secret-write",
                "CLEVERTREE_MCP_AUTO_AUTH": "1",
            },
            clear=False,
        ):
            p = mcp_acl.resolve_principal(None)
            self.assertEqual(p["role"], "admin")

    def test_redact(self):
        self.assertIn("[REDACTED]", mcp_acl.redact_text("api_key=abc123xyz"))


class CheckUpdatesTests(unittest.TestCase):
    def test_check_updates_shape(self):
        out = mcp_curation.call_tool("check_updates", {"cursor": "0", "limit": 10})
        self.assertTrue(out.get("ok"))
        self.assertIn("cursor", out)
        self.assertIn("alerts", out)
        self.assertIn("needs_attention", out)
        self.assertIn("next_poll_hint_s", out)
        self.assertIn("alerts_channel", out)


class DecideContextTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        pages = root / "pages" / "web"
        pages.mkdir(parents=True)
        (pages / "listing.json").write_text("{}\n", encoding="utf-8")
        (pages / "position.md").write_text("# web\n", encoding="utf-8")
        (root / "rules.md").write_text("# rules\ncurate only\n", encoding="utf-8")
        self.env = mock.patch.dict(
            os.environ,
            {
                "CLEVERTREE_COMMENTS_PATH": str(root),
                "CLEVERTREE_LIVE_ROOT": str(root / "live"),
            },
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_get_decide_context_public(self):
        out = mcp_curation.call_tool(
            "get_decide_context",
            {"tip": "web"},
        )
        self.assertTrue(out.get("ok", True))
        self.assertEqual(out.get("tip"), "web")
        self.assertIn("rules", (out.get("rules_excerpt") or "").lower() + "curate")
        self.assertTrue(any("pages/web" in f or f.endswith("listing.json") for f in (out.get("files") or [])))

    def test_propose_requires_auth(self):
        out = mcp_curation.call_tool(
            "propose_sot",
            {"summary": "x", "writes": {"pages/web/x.md": "hi\n"}},
        )
        self.assertFalse(out.get("ok"))
        self.assertIn("auth", str(out.get("error")))


if __name__ == "__main__":
    unittest.main()

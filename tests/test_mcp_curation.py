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

    def test_fleet_observe_public_manage_granted(self):
        with tempfile.TemporaryDirectory() as tmp:
            perms = Path(tmp) / "permissions.json"
            perms.write_text(
                '{"schema":"relay.permissions.v1","users":{'
                '"manager":{"grants":["fleet.manage"],"mcp_role":"admin"},'
                '"plainadmin":{"mcp_role":"admin"}}}',
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"RELAY_PERMISSIONS_PATH": str(perms)}):
                anon = mcp_acl.resolve_principal(None)
                for tool in (
                    "fleet_snapshot",
                    "fleet_drift",
                    "mesh_log",
                    "mesh_repo_status",
                    "fleet_services",
                ):
                    self.assertTrue(mcp_acl.authorize_tool(tool, anon)["ok"], tool)
                self.assertFalse(mcp_acl.authorize_tool("irc_resync", anon)["ok"])

                plain = {"role": "admin", "repos": ["*"], "authenticated": True, "subject": "plainadmin"}
                gate = mcp_acl.authorize_tool("irc_resync", plain)
                self.assertFalse(gate["ok"])
                self.assertEqual(gate["error"], "fleet_manage_required")

                mgr = {"role": "admin", "repos": ["*"], "authenticated": True, "subject": "manager"}
                self.assertTrue(mcp_acl.authorize_tool("irc_resync", mgr)["ok"])

                aud = {"role": "auditor", "repos": [], "authenticated": True, "subject": "manager"}
                self.assertFalse(mcp_acl.authorize_tool("irc_resync", aud)["ok"])

                acl = mcp_acl.load_acl()
                self.assertEqual(acl["subjects"]["manager"]["role"], "admin")
        fleet = mcp_curation.list_fleet_tasks()
        self.assertIn("mesh_sync_loop", fleet)
        self.assertIn("irc_resync", fleet["admin_write_mesh"])
        self.assertIn("ops_sync", fleet["admin_write_ssh_advanced"])

    def test_fleet_actions_reads_one_snapshot_and_omits_operator_data(self):
        snapshot = {"fleet_status": "error", "nodes": [
            {"fqdn": "fixture.example.net", "healthy": True, "role": "replica",
             "drift": [{"repo": "private"}], "ssh_ok": False, "deploy_target": "internal"},
        ], "services": [{"name": "MCP", "ok": True, "target": "internal"}],
            "pending": {"token": "secret"}}
        with mock.patch.object(mcp_curation, "fleet_snapshot", return_value={"ok": True, "snapshot": snapshot}) as get:
            result = mcp_curation.call_tool("fleet_actions")
        get.assert_called_once_with()
        self.assertEqual(result["nodes"], [{"fqdn": "fixture.example.net", "healthy": True, "role": "replica"}])
        self.assertEqual(result["services"], [{"name": "MCP", "ok": True}])
        self.assertTrue(result["drifting"])
        self.assertEqual(result["actions"][0]["node"], "fixture.example.net")
        self.assertIsNone(result["pending"])
        tool = next(tool for tool in mcp_curation.tool_schemas() if tool["name"] == "fleet_actions")
        self.assertEqual(tool["annotations"], {"readOnlyHint": True, "destructiveHint": False, "scope": "public"})

    def test_fleet_actions_is_stable_when_upstream_fails(self):
        with mock.patch.object(mcp_curation, "fleet_snapshot", return_value={"ok": False, "detail": "internal"}):
            result = mcp_curation.call_tool("fleet_actions")
        self.assertEqual(result, {
            "ok": True, "available": False, "fleet_status": "unavailable",
            "nodes": [], "services": [], "actions": [], "drifting": False, "plan": [], "pending": None,
        })

    def test_subject_spoof_without_token_is_anonymous(self):
        with mock.patch.dict(
            os.environ,
            {
                "CLEVERTREE_MCP_WRITE_TOKEN": "secret-write",
                "CLEVERTREE_MCP_AUTO_AUTH": "0",
            },
            clear=False,
        ):
            spoof = mcp_acl.resolve_principal(None, subject="clevertree")
            self.assertEqual(spoof["role"], "anonymous")
            self.assertFalse(mcp_acl.authorize_tool("mail_list", spoof)["ok"])
            # ACL subject names as Bearer values must not authenticate
            named = mcp_acl.resolve_principal("Bearer clevertree")
            self.assertEqual(named["role"], "anonymous")
            self.assertFalse(mcp_acl.authorize_tool("drain_ready", named)["ok"])

    def test_write_token_admin(self):
        with mock.patch.dict(
            os.environ,
            {"CLEVERTREE_MCP_WRITE_TOKEN": "secret-write", "CLEVERTREE_MCP_AUTO_AUTH": "0"},
            clear=False,
        ):
            p = mcp_acl.resolve_principal("Bearer secret-write")
            self.assertTrue(p["authenticated"])
            self.assertEqual(p["role"], "admin")
            denied = mcp_acl.authorize_tool("ops_sync", p)
            self.assertFalse(denied["ok"])
            self.assertEqual(denied["error"], "ssh_ops_disabled")
            with mock.patch.dict(os.environ, {"CLEVERTREE_MCP_ALLOW_SSH": "1"}):
                self.assertTrue(mcp_acl.authorize_tool("ops_sync", p)["ok"])
            self.assertTrue(mcp_acl.authorize_tool("mail_list", p)["ok"])
            # Subject only narrows after token verifies
            reviewer = mcp_acl.resolve_principal(
                "Bearer secret-write", subject="reviewer@example.com"
            )
            # Without a host ACL file, unknown subject defaults to admin under token
            self.assertTrue(reviewer["authenticated"])
            # Without Bearer and without AUTO_AUTH, stay anonymous
            p2 = mcp_acl.resolve_principal(None)
            self.assertEqual(p2["role"], "anonymous")

    def test_no_token_configured_never_authenticates(self):
        with mock.patch.dict(
            os.environ,
            {
                "CLEVERTREE_MCP_WRITE_TOKEN": "",
                "CLEVERTREE_IRC_OPS_TOKEN": "",
                "CLEVERTREE_MCP_AUTO_AUTH": "1",
            },
            clear=False,
        ):
            p = mcp_acl.resolve_principal("Bearer clevertree", subject="clevertree")
            self.assertEqual(p["role"], "anonymous")
            self.assertFalse(mcp_acl.authorize_tool("mail_list", p)["ok"])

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
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        (root / "live").mkdir()
        self.env = mock.patch.dict(
            os.environ,
            {"CLEVERTREE_LIVE_ROOT": str(root / "live")},
            clear=False,
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_check_updates_shape(self):
        out = mcp_curation.call_tool("check_updates", {"cursor": "0", "limit": 10})
        self.assertTrue(out.get("ok"))
        self.assertIn("cursor", out)
        self.assertIn("alerts", out)
        self.assertIn("needs_attention", out)
        self.assertIn("next_poll_hint_s", out)
        self.assertIn("alerts_channel", out)
        self.assertIn("actionable_work", out)
        self.assertIn("audit_hint", out)
        counts = out.get("counts") or {}
        self.assertIn("claims_actionable", counts)
        self.assertIn("bot_topic_spam", counts)
        self.assertIn("assessments_open", counts)
        self.assertIn("assessment_ids_sample", out)
        if out.get("alerts"):
            prior = out["alerts"][0].get("prior_actions") or {}
            self.assertIn("count", prior)
            self.assertNotIn("ids", prior)
            self.assertNotIn("sample_ids", out["alerts"][0])

    def test_check_updates_fallback_prior_actions_are_count_only(self):
        """Legacy ring fallback must normalize prior_actions like the journal path."""
        from clevertree_chat import irc_log_cache

        tip_dir = Path(os.environ["CLEVERTREE_LIVE_ROOT"]) / "irc-logs" / "web"
        tip_dir.mkdir(parents=True)
        # Force journal-empty fallback with one IRC row
        with mock.patch.object(irc_log_cache, "recent", return_value=[
            {"body": "hello from ci", "ts": "2026-12-05T00:00:00Z", "_epoch": 1e12}
        ]):
            out = mcp_curation.call_tool("check_updates", {"cursor": "0", "limit": 10})
        self.assertTrue(out.get("ok"))
        self.assertTrue(out.get("fallback") or out.get("alerts"))
        if out.get("alerts"):
            prior = out["alerts"][0].get("prior_actions") or {}
            self.assertIsInstance(prior, dict)
            self.assertIn("count", prior)
            self.assertNotIsInstance(prior, list)

class QueueItemTests(unittest.TestCase):
    def setUp(self):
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

    def test_get_queue_item_resolves_spam_sample_ids(self):
        from clevertree_chat import claim_queue

        rec = claim_queue.enqueue_claim(
            topic="il-general",
            page="il-general",
            body="clevertree-si set the channel topic to: MyProblem Israel",
            visitor="HistServ",
            nick="HistServ",
            source="irc",
        )
        queues = mcp_curation.list_queues()
        self.assertEqual(queues["counts"]["claims_actionable"], 0)
        self.assertGreaterEqual(queues["counts"]["bot_topic_spam"], 1)
        sample_id = queues["bot_topic_spam_samples"][0]["id"]
        self.assertEqual(sample_id, rec["id"])
        # Must resolve even though actionable `claims` list is empty
        self.assertEqual(queues["claims"], [])
        out = mcp_curation.call_tool(
            "get_queue_item", {"kind": "claim", "id": sample_id}
        )
        self.assertTrue(out.get("ok"))
        self.assertTrue(out["item"]["bot_topic_spam"])
        self.assertEqual(out["item"]["id"], sample_id)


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

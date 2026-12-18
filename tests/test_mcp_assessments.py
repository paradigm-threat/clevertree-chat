"""Auditor assessments: ACL, append-only store, smart Bunny paths, allowlist."""

from __future__ import annotations

import base64
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clevertree_chat import mcp_acl, mcp_assessments, mcp_auth, mcp_curation


# 1x1 PNG
_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


class McpAssessmentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.live = root / "live"
        self.env = mock.patch.dict(
            os.environ,
            {
                "CLEVERTREE_LIVE_ROOT": str(self.live),
                "CLEVERTREE_MCP_WRITE_TOKEN": "test-ops-token",
                "CLEVERTREE_IRC_OPS_TOKEN": "",
                "CLEVERTREE_MCP_AUTO_AUTH": "0",
                "BUNNY_STORAGE_API_KEY": "fake-key",
                "BUNNY_STORAGE_ZONE": "test-zone",
                "BUNNY_CDN_BASE": "https://cdn.example.test",
            },
            clear=False,
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        self.live.mkdir(parents=True)
        perms = root / "permissions.json"
        perms.write_text(
            '{"schema":"relay.permissions.v1","users":{'
            '"grok-auditor":{"mcp_role":"auditor"},'
            '"clevertree":{"mcp_role":"admin","grants":["fleet.manage"]}}}\n',
            encoding="utf-8",
        )
        self.perms_env = mock.patch.dict(os.environ, {"RELAY_PERMISSIONS_PATH": str(perms)})
        self.perms_env.start()
        self.addCleanup(self.perms_env.stop)

    def _auditor_bearer(self) -> str:
        begin = mcp_auth.begin_challenge(
            agent_label="grok-auditor", requested_role="auditor"
        )
        self.assertTrue(begin.get("ok"), begin)
        allowed = mcp_auth.allow_challenge(begin["challenge_id"], account="clevertree")
        self.assertTrue(allowed.get("ok"), allowed)
        done = mcp_auth.complete_challenge(begin["challenge_id"], allowed["code"])
        self.assertTrue(done.get("ok"), done)
        self.assertEqual(done.get("role"), "auditor", done)
        return f"Bearer {done['access_token']}"

    def test_anonymous_cannot_submit(self) -> None:
        out = mcp_curation.call_tool(
            "submit_assessment",
            {"grade": "agree", "summary": "x"},
        )
        self.assertFalse(out.get("ok"))
        self.assertEqual(out.get("error"), "authentication_required_for_assessment")

    def test_auditor_cannot_propose_sot(self) -> None:
        auth = self._auditor_bearer()
        out = mcp_curation.call_tool(
            "propose_sot",
            {"summary": "nope", "writes": {"pages/web/x.md": "# x\n"}},
            authorization=auth,
        )
        self.assertFalse(out.get("ok"))
        self.assertEqual(out.get("error"), "write_denied")

    def test_auditor_cannot_fleet(self) -> None:
        auth = self._auditor_bearer()
        out = mcp_curation.call_tool("irc_resync", {"node": "*"}, authorization=auth)
        self.assertFalse(out.get("ok"))
        self.assertIn(out.get("error"), {"write_denied", "fleet_manage_required"})

    def test_submit_list_get(self) -> None:
        auth = self._auditor_bearer()
        out = mcp_curation.call_tool(
            "submit_assessment",
            {
                "grade": "low_quality",
                "summary": "duplicate-ish patch",
                "details_md": "See related approval.",
                "subject": {"type": "approval", "approval_id": "deadbeef1234"},
                "agent_label": "grok-auditor",
            },
            authorization=auth,
        )
        self.assertTrue(out.get("ok"), out)
        aid = out["id"]
        self.assertTrue(out.get("unresolved_ref"))
        self.assertIn("assessments/", out["assessment"]["bunny_prefix"])
        self.assertIn("/approval/deadbeef1234/", out["assessment"]["bunny_prefix"])

        listed = mcp_curation.call_tool(
            "list_assessments", {"approval_id": "deadbeef1234"}
        )
        self.assertTrue(listed.get("ok"))
        self.assertEqual(listed.get("count"), 1)
        self.assertEqual(listed["assessments"][0]["id"], aid)

        got = mcp_curation.call_tool("get_assessment", {"assessment_id": aid})
        self.assertTrue(got.get("ok"))
        self.assertEqual(got["assessment"]["grade"], "low_quality")

    def test_smart_path_and_allowlist(self) -> None:
        auth = self._auditor_bearer()
        sub = mcp_curation.call_tool(
            "submit_assessment",
            {
                "grade": "agree",
                "summary": "ok",
                "subject": {"type": "tip", "tip": "ga-savannah-cat-rescue"},
            },
            authorization=auth,
        )
        aid = sub["id"]
        prefix = sub["assessment"]["bunny_prefix"]
        self.assertRegex(
            prefix,
            r"^assessments/\d{4}/\d{2}/tip/ga-savannah-cat-rescue/" + aid + r"/$",
        )

        put_calls: list[dict] = []

        def fake_put(data, *, bunny_path, content_type):
            put_calls.append(
                {"path": bunny_path, "ctype": content_type, "n": len(data)}
            )
            return {
                "ok": True,
                "url": f"https://cdn.example.test/{bunny_path}",
                "path": bunny_path,
                "status": 201,
            }

        with mock.patch(
            "clevertree_chat.mcp_assessments.put_bytes", side_effect=fake_put
        ):
            md = mcp_curation.call_tool(
                "upload_assessment_artifact",
                {
                    "filename": "report.md",
                    "content": "# Report\n\nLooks fine.\n",
                    "assessment_id": aid,
                },
                authorization=auth,
            )
            self.assertTrue(md.get("ok"), md)
            self.assertTrue(md["path"].endswith("/report.md"))
            self.assertEqual(md["folder"], prefix)

            img = mcp_curation.call_tool(
                "upload_assessment_artifact",
                {
                    "filename": "shot.png",
                    "content_base64": base64.b64encode(_PNG).decode("ascii"),
                    "assessment_id": aid,
                },
                authorization=auth,
            )
            self.assertTrue(img.get("ok"), img)
            self.assertIn("_shot.png", img["path"])
            self.assertTrue(img["path"].startswith(prefix.rstrip("/")))

            z = mcp_curation.call_tool(
                "upload_assessment_artifact",
                {
                    "filename": "bundle.zip",
                    "content_base64": base64.b64encode(b"PK\x03\x04fake").decode(
                        "ascii"
                    ),
                    "assessment_id": aid,
                },
                authorization=auth,
            )
            self.assertFalse(z.get("ok"))
            self.assertEqual(z.get("error"), "file_type_not_allowed")

            pdf = mcp_curation.call_tool(
                "upload_assessment_artifact",
                {
                    "filename": "x.pdf",
                    "content_base64": base64.b64encode(b"%PDF-1.4").decode("ascii"),
                    "assessment_id": aid,
                },
                authorization=auth,
            )
            self.assertFalse(pdf.get("ok"))

        got = mcp_curation.call_tool("get_assessment", {"assessment_id": aid})
        urls = got["assessment"].get("evidence_urls") or []
        self.assertGreaterEqual(len(urls), 2)

    def test_path_traversal_filename_rejected(self) -> None:
        auth = self._auditor_bearer()
        sub = mcp_curation.call_tool(
            "submit_assessment",
            {"grade": "needs_human", "summary": "x", "subject": {"type": "misc"}},
            authorization=auth,
        )
        out = mcp_curation.call_tool(
            "upload_assessment_artifact",
            {
                "filename": "../etc/passwd.md",
                "content": "nope",
                "assessment_id": sub["id"],
            },
            authorization=auth,
        )
        self.assertFalse(out.get("ok"))
        self.assertEqual(out.get("error"), "invalid_filename")

    def test_ops_token_subject_auditor(self) -> None:
        prin = mcp_acl.resolve_principal("Bearer test-ops-token", "grok-auditor")
        self.assertEqual(prin.get("role"), "auditor")
        out = mcp_curation.call_tool(
            "submit_assessment",
            {
                "grade": "agree",
                "summary": "via ops",
                "subject": {"type": "rule"},
            },
            authorization="Bearer test-ops-token",
            subject="grok-auditor",
        )
        self.assertTrue(out.get("ok"), out)

    def test_durable_auditor_pair_reauth(self) -> None:
        begin = mcp_auth.begin_challenge(
            agent_label="grok-auditor",
            requested_role="auditor",
            durable=True,
        )
        self.assertTrue(begin.get("ok"), begin)
        self.assertTrue(begin.get("durable"))
        allowed = mcp_auth.allow_challenge(begin["challenge_id"], account="clevertree")
        self.assertTrue(allowed.get("ok"), allowed)
        done = mcp_auth.complete_challenge(begin["challenge_id"], allowed["code"])
        self.assertTrue(done.get("ok"), done)
        self.assertTrue(done.get("durable"))
        self.assertEqual(done.get("role"), "auditor")
        token = done.get("access_token")
        self.assertTrue(str(token).startswith("ctaud_"))
        prin = mcp_acl.resolve_principal(f"Bearer {token}")
        self.assertEqual(prin.get("auth_via"), "auditor_pair")
        self.assertEqual(prin.get("role"), "auditor")
        # submit works; propose denied
        ok = mcp_curation.call_tool(
            "submit_assessment",
            {"grade": "duplicate", "summary": "pair", "subject": {"type": "misc"}},
            authorization=f"Bearer {token}",
        )
        self.assertTrue(ok.get("ok"), ok)
        denied = mcp_curation.call_tool(
            "decide_approval",
            {"approval_id": "x", "decision": "deny"},
            authorization=f"Bearer {token}",
        )
        self.assertFalse(denied.get("ok"))
        # revoke pairing
        rev = mcp_auth.revoke_durable_auditor()
        self.assertTrue(rev.get("revoked"))
        dead = mcp_acl.resolve_principal(f"Bearer {token}")
        self.assertFalse(dead.get("authenticated"))

    def test_dedicated_auditor_token_never_admin(self) -> None:
        with mock.patch.dict(
            os.environ,
            {"CLEVERTREE_MCP_AUDITOR_TOKEN": "auditor-long-lived-test"},
            clear=False,
        ):
            prin = mcp_acl.resolve_principal("Bearer auditor-long-lived-test")
            self.assertTrue(prin.get("authenticated"))
            self.assertEqual(prin.get("role"), "auditor")
            self.assertEqual(prin.get("auth_via"), "auditor_token")
            denied = mcp_curation.call_tool(
                "propose_sot",
                {"summary": "x", "writes": {"pages/web/x.md": "# x\n"}},
                authorization="Bearer auditor-long-lived-test",
            )
            self.assertFalse(denied.get("ok"))
            ok = mcp_curation.call_tool(
                "submit_assessment",
                {
                    "grade": "ambiguous_rule",
                    "summary": "rule unclear",
                    "subject": {"type": "rule"},
                },
                authorization="Bearer auditor-long-lived-test",
            )
            self.assertTrue(ok.get("ok"), ok)

    def test_check_updates_includes_assessment_counts(self) -> None:
        auth = self._auditor_bearer()
        sub = mcp_curation.call_tool(
            "submit_assessment",
            {
                "grade": "needs_human",
                "summary": "poll me",
                "subject": {"type": "approval", "approval_id": "abc123def456"},
            },
            authorization=auth,
        )
        self.assertTrue(sub.get("ok"), sub)
        aid = sub["id"]
        poll = mcp_curation.call_tool("check_updates", {"cursor": "0", "limit": 5})
        self.assertTrue(poll.get("ok"), poll)
        self.assertGreaterEqual(int(poll["counts"].get("assessments_open") or 0), 1)
        self.assertIn(aid, poll.get("assessment_ids_sample") or [])
        self.assertTrue(poll.get("actionable_work") or poll.get("work_remaining"))


if __name__ == "__main__":
    unittest.main()

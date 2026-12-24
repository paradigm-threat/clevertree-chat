"""Regression tests for scoped service pairing and public lifecycle events."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clevertree_chat import inbox_mailbox, mcp_auth, mcp_curation, mcp_http


class ScopedInboxTests(unittest.TestCase):
    def _enter(self, context):
        value = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        return value

    def setUp(self):
        work = self._enter(tempfile.TemporaryDirectory())
        root = Path(work)
        self.queue = root / "triage"
        self.queue.mkdir()
        self.message = self.queue / "sample.json"
        self.original = json.dumps({
            "subject": "Sample", "received_at": "fixture-time", "body": "Approved excerpt",
            "private_note": "must not be returned",
        })
        self.message.write_text(self.original)
        outside = root / "other.json"
        outside.write_text(self.original)
        (self.queue / "outside.json").symlink_to(outside)
        self._enter(mock.patch.dict(os.environ, {
            "CLEVERTREE_LIVE_ROOT": str(root / "live"),
            "CLEVERTREE_GROKBOT_INBOX_DIR": str(self.queue),
            "CLEVERTREE_MCP_WRITE_TOKEN": "fixture-admin",
            "CLEVERTREE_MCP_AUTO_AUTH": "0",
            "CLEVERTREE_MCP_AUDITOR_TOKEN": "fixture-auditor",
            "RELAY_PERMISSIONS_PATH": str(root / "permissions.json"),
        }))

    def rpc(self, name, args=None, token=""):
        status, envelope = mcp_http.handle_jsonrpc({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": name, "arguments": args or {}},
        }, authorization=f"Bearer {token}" if token else "")
        self.assertEqual(status, 200)
        return json.loads(envelope["result"]["content"][0]["text"])

    def test_scoped_approval_to_mailbox_and_revocation(self):
        bridge = mock.Mock()
        with mock.patch("clevertree_chat.irc_bridge.get_bridge", return_value=bridge):
            begin = self.rpc("mcp_auth_begin", {
                "service_id": "grokbot-inbox", "agent_label": "fake label\r\n",
            })
            self.assertTrue(begin["ok"], begin)
            cid = begin["challenge_id"]
            code = mcp_auth.allow_challenge(cid, account="fixture-admin")["code"]
            self.assertNotIn("request_proof", self.rpc("mcp_auth_status", {"challenge_id": cid}))
            self.assertEqual(self.rpc("mcp_auth_complete", {
                "challenge_id": cid, "code": code,
            })["error"], "invalid_request_proof")
            done = self.rpc("mcp_auth_complete", {
                "challenge_id": cid, "code": code, "request_proof": begin["request_proof"],
            })
        token = done["access_token"]
        self.assertEqual(done["role"], "inbox_triage_reader")
        public = [message for _, _, message in mcp_auth._pending_receipts()]
        self.assertEqual([row.split()[2] for row in public], ["requested", "approved", "active"])
        for row in public:
            for private in (code, token, begin["request_proof"], "fake label", "Approved excerpt"):
                self.assertNotIn(private, row)

        self.assertEqual(self.rpc("inbox_triage_list", token=token)["messages"], [
            {"id": "sample", "subject": "Sample", "received_at": "fixture-time"},
        ])
        preview = self.rpc("inbox_triage_preview", {"id": "sample"}, token)
        self.assertEqual(preview["message"]["body"], "Approved excerpt")
        self.assertNotIn("private_note", preview["message"])
        self.assertEqual(self.message.read_text(), self.original)
        for id in ("../other", "outside"):
            self.assertEqual(self.rpc("inbox_triage_preview", {"id": id}, token)["error"], "not_found")
        for tool, args in (
            ("mail_list", {}), ("mail_mark_all_read", {}),
            ("mcp_auth_begin", {}),
        ):
            self.assertEqual(self.rpc(tool, args, token)["error"], "inbox_scope_required")
        self.assertEqual(self.rpc("mail_list", {"subject": "admin"}, token)["error"], "inbox_scope_required")
        self.assertEqual(mcp_auth.revoke_inbox_service()["revoked"], 1)
        self.assertEqual(self.rpc("inbox_triage_list", token=token)["error"], "inbox_scope_required")

    def test_private_catalog_keeps_mailbox_connectors_separate(self):
        root = self.queue.parent
        maildir = root / "Maildir"
        (maildir / "new").mkdir(parents=True)
        (maildir / "cur").mkdir()
        address = "first@example.test"
        secret = "second@example.test"
        for name, recipient in (("one", address), ("two", secret)):
            (maildir / "new" / name).write_text(f"Delivered-To: {recipient}\nSubject: Fixture\n\nBody")
        path = root / "private-mailboxes.json"
        policy = {
            "schema": "relay.private-mailboxes.v1",
            "connectors": {
                "clevertree-inbox": {"account": "admin", "addresses": [address]},
                "grokbot-mailbox": {"account": "admin", "addresses": [secret]},
            },
        }
        path.write_text(json.dumps(policy))
        path.chmod(0o600)
        with mock.patch.dict(os.environ, {
            "CLEVERTREE_PRIVATE_MAILBOX_CATALOG": str(path),
            "CLEVERTREE_PERSONAL_MAILDIR": str(maildir),
            "CLEVERTREE_PERSONAL_MAIL_ADDRESSES": f"{address} {secret}",
        }):
            service = "clevertree-inbox"
            assignment = inbox_mailbox.scoped_assignment(service)
            self.assertIsNotNone(assignment)
            principal = {
                "service_id": service, "mailbox_account": "admin",
                "mailbox_revision": inbox_mailbox.scoped_revision(service, assignment),
            }
            self.assertEqual([row["id"] for row in inbox_mailbox.list_messages(principal=principal)["messages"]], ["one"])
            self.assertEqual(inbox_mailbox.preview(id="two", principal=principal)["error"], "not_found")
            self.assertFalse(inbox_mailbox.list_messages(principal={**principal, "mailbox_account": "other"})["ok"])
            path.unlink()
            self.assertFalse(inbox_mailbox.list_messages(principal=principal)["ok"])

    def test_revoke_cancels_pending_grants(self):
        begin = self.rpc("mcp_auth_begin", {"service_id": "grokbot-inbox"})
        cid = begin["challenge_id"]
        code = mcp_auth.allow_challenge(cid, account="fixture-admin")["code"]
        self.assertEqual(mcp_auth.revoke_inbox_service()["canceled"], 1)
        self.assertEqual(self.rpc("mcp_auth_complete", {
            "challenge_id": cid, "code": code, "request_proof": begin["request_proof"],
        })["status"], "denied")

    def test_registry_and_existing_credentials(self):
        entries = {entry["id"]: entry for entry in self.rpc("list_mcp_services")["services"]}
        self.assertEqual(entries["quizgate"]["endpoint"], "https://api.quizgate.app/mcp")
        self.assertEqual(entries["grokbot-inbox"]["scope"], "inbox.triage.read")
        for token in ("", "fixture-admin", "fixture-auditor"):
            self.assertEqual(self.rpc("inbox_triage_list", token=token)["error"], "inbox_scope_required")
        self.assertEqual(self.rpc("mcp_auth_begin", {"service_id": "quizgate"})["error"], "unsupported_auth_service")
        self.assertEqual(self.rpc("mcp_auth_begin", {
            "service_id": "grokbot-inbox", "durable": True,
        })["error"], "scoped_grant_unavailable")

    def test_legacy_private_and_public_requests(self):
        bridge = mock.Mock()
        with mock.patch("clevertree_chat.irc_bridge.get_bridge", return_value=bridge):
            self.rpc("mcp_auth_begin")
            public = self.rpc("mcp_auth_begin", {"public": True})
            mcp_auth.allow_challenge(public["challenge_id"], account="fixture-admin")
        events = [message for _, _, message in mcp_auth._pending_receipts()]
        self.assertEqual([event.split()[2] for event in events], ["requested", "approved"])

    def test_discovery_marks_triage_tools_as_scoped(self):
        tools = {entry["name"]: entry for entry in mcp_curation.tool_schemas()}
        self.assertEqual(tools["inbox_triage_preview"]["annotations"]["scope"], "inbox.triage.read")

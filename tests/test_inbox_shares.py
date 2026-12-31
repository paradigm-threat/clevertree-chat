import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
import time
import unittest
from unittest.mock import patch

from clevertree_chat import inbox_shares, mcp_auth, mcp_http


class InboxSharesTest(unittest.TestCase):
    def setUp(self):
        contexts = ExitStack()
        self.addCleanup(contexts.close)
        root = Path(contexts.enter_context(tempfile.TemporaryDirectory()))
        contexts.enter_context(patch.dict(os.environ, {
            "CLEVERTREE_LIVE_ROOT": str(root / "live"),
            "CLEVERTREE_MCP_AUTO_AUTH": "0",
            "CLEVERTREE_MCP_WRITE_TOKEN": "test-ops-token",
        }))
        contexts.enter_context(patch("clevertree_chat.service_registry.account_allowed", return_value=True))
        contexts.enter_context(patch("clevertree_chat.mcp_passkeys.active_credential", return_value=True))
        self.first = self.session("sample-alice")
        self.second = self.session("sample-alice")
        self.other = self.session("sample-bob")
        self.key = "a" * 32

    @staticmethod
    def session(account):
        with mcp_auth._lock():
            return mcp_auth._mint_session_locked(
                "service:clevertree-inbox", role="inbox_mail_reader", repos=[],
                auth_via="mailbox_service", service_id="clevertree-inbox",
                approver_credential="sample-credential", inbox_account=account,
            )["access_token"]

    def rpc(self, token, action, **args):
        status, reply = mcp_http.handle_jsonrpc({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "inbox_share", "arguments": {"action": action, **args}}
        }, authorization=f"Bearer {token}" if token else None)
        self.assertEqual(status, 200)
        return json.loads(reply["result"]["content"][0]["text"])

    def test_same_account_sessions_and_private_files(self):
        data = base64.b64encode(b"\x00example\xff").decode()
        created = self.rpc(self.first, "create", id=self.key, kind="file", name="example.bin", data=data)
        self.assertTrue(created["ok"], created)
        self.assertEqual(self.rpc(self.second, "read", id=self.key)["item"]["data"], data)
        self.assertEqual(len(self.rpc(self.second, "list")["items"]), 1)
        self.assertEqual(self.rpc(self.other, "list")["items"], [])
        self.assertEqual(self.rpc(self.other, "read", id=self.key)["error"], "share_not_found")
        self.assertEqual(self.rpc(self.other, "keep", id=self.key, keep=True)["error"], "share_not_found")
        self.rpc(self.other, "delete", id=self.key)
        self.assertEqual(self.rpc(self.first, "read", id=self.key)["item"]["data"], data)
        for token in (None, "test-ops-token"):
            self.assertEqual(self.rpc(token, "list")["error"], "shares_account_required")

    def test_keep_restarts_expiry_and_sweep_removes_contents(self):
        now = int(time.time())
        with patch.object(inbox_shares, "time", SimpleNamespace(time=lambda: now)):
            create = self.rpc(self.first, "create", id=self.key, kind="markdown", text="**example**")
            self.assertEqual(create["item"]["expires_at"], now + inbox_shares.TTL)
            self.assertIsNone(self.rpc(self.first, "keep", id=self.key, keep=True)["item"]["expires_at"])
        later = now + 2 * inbox_shares.TTL
        with patch.object(inbox_shares, "time", SimpleNamespace(time=lambda: later)):
            inbox_shares.sweep()
            self.assertEqual(self.rpc(self.second, "read", id=self.key)["item"]["text"], "**example**")
            expires = later + inbox_shares.TTL
            self.assertEqual(self.rpc(self.second, "keep", id=self.key, keep=False)["item"]["expires_at"], expires)
        with patch.object(inbox_shares, "time", SimpleNamespace(time=lambda: expires)):
            inbox_shares.sweep()
            self.assertEqual(self.rpc(self.second, "list")["items"], [])
            with inbox_shares._database() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM shares").fetchone()[0], 0)

    def test_undo_and_retried_create(self):
        args = dict(id=self.key, kind="text", text="clipboard text")
        original = self.rpc(self.first, "create", **args)
        self.assertEqual(self.rpc(self.first, "create", **args), original)
        self.assertTrue(self.rpc(self.second, "delete", id=self.key)["ok"])
        self.assertEqual(self.rpc(self.first, "create", **args)["error"], "share_not_found")
        self.assertEqual(self.rpc(self.first, "list")["items"], [])

    def test_concurrent_upload_and_keep_share_account_limits(self):
        a, b, c = ("a" * 32, "b" * 32, "c" * 32)
        with patch.multiple(inbox_shares, ACCOUNT_BYTES=8, KEPT_BYTES=4), ThreadPoolExecutor(2) as pool:
            def create(token, key):
                return self.rpc(token, "create", id=key, kind="text", text="1234")

            self.assertTrue(create(self.first, a)["ok"])
            uploads = [pool.submit(create, token, key)
                       for token, key in ((self.first, b), (self.second, c))]
            results = [upload.result() for upload in uploads]
            self.assertEqual(sum(bool(r["ok"]) for r in results), 1)
            self.assertIn("shares_quota", [r.get("error") for r in results])
            second = next(r["item"] for r in results if r["ok"])
            keeps = [pool.submit(self.rpc, token, "keep", id=key, keep=True)
                     for token, key in ((self.first, a), (self.second, second["id"]))]
            results = [keep.result() for keep in keeps]
            self.assertEqual(sum(bool(r["ok"]) for r in results), 1)
            self.assertIn("shares_kept_quota", [r.get("error") for r in results])
            listing = self.rpc(self.second, "list")
            self.assertEqual(listing["usage"]["used_bytes"], 8)
            self.assertEqual(listing["usage"]["kept_bytes"], 4)
            temporary = next(item for item in listing["items"] if item["expires_at"] is not None)
            self.assertIsNotNone(temporary["expires_at"])
            self.assertEqual(self.rpc(self.other, "list")["usage"]["used_bytes"], 0)
            with patch.object(inbox_shares, "time", SimpleNamespace(time=lambda: temporary["expires_at"])):
                self.assertEqual(self.rpc(self.first, "list")["usage"]["used_bytes"], 4)

    def test_existing_kept_shares_are_grandfathered(self):
        self.rpc(self.first, "create", id=self.key, kind="text", text="old item")
        self.assertTrue(self.rpc(self.first, "keep", id=self.key, keep=True)["ok"])
        other = "b" * 32
        before = self.rpc(self.second, "create", id=other, kind="text", text="new item")["item"]
        with patch.object(inbox_shares, "KEPT_BYTES", 4):
            self.assertTrue(self.rpc(self.first, "keep", id=self.key, keep=True)["ok"])
            self.assertEqual(self.rpc(self.second, "keep", id=other, keep=True)["error"], "shares_kept_quota")
            self.assertEqual(self.rpc(self.first, "read", id=other)["item"]["expires_at"], before["expires_at"])
            self.assertEqual(self.rpc(self.first, "list")["usage"]["kept_bytes"], len("old item"))
            self.assertTrue(self.rpc(self.second, "delete", id=self.key)["ok"])
            self.assertEqual(self.rpc(self.first, "list")["usage"]["kept_bytes"], 0)

    def test_rejects_invalid_names_and_payload_sizes(self):
        for name in ("../readme", "folder\\file", "bad\nname"):
            result = self.rpc(self.first, "create", id=self.key, kind="file", name=name, data="ZA==")
            self.assertEqual(result["error"], "invalid_share_content")
        with patch.object(inbox_shares, "MAX_FILE", 1):
            result = self.rpc(self.first, "create", id=self.key, kind="file", name="two", data="ZGE=")
            self.assertEqual(result["error"], "invalid_share_content")

    def test_revoking_one_account_clears_its_two_sessions(self):
        self.assertEqual(mcp_auth.revoke_sessions(account="sample-alice")["revoked"], 2)
        self.assertEqual(self.rpc(self.first, "list")["error"], "shares_account_required")
        self.assertTrue(self.rpc(self.other, "list")["ok"])

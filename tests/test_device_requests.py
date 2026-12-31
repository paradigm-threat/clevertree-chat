from contextlib import ExitStack
import json
import os
from pathlib import Path
import stat
import tempfile
import time
import unittest
from unittest.mock import patch

from clevertree_chat import device_requests, mcp_auth, mcp_http

# Stands in for relay-trust: accepts "good <id>" and refuses everything else.
CHECK = """#!/bin/sh
read word id
[ "$1" = check-request ] && [ "$word" = good ] && echo "$id" && exit 0
exit 1
"""


class DeviceRequestsTest(unittest.TestCase):
    def setUp(self):
        contexts = ExitStack()
        self.addCleanup(contexts.close)
        self.root = Path(contexts.enter_context(tempfile.TemporaryDirectory()))
        for name in ("trust", "drop"):
            (self.root / name).mkdir()
        tool = self.root / "relay-trust"
        tool.write_text(CHECK)
        tool.chmod(tool.stat().st_mode | stat.S_IXUSR)
        contexts.enter_context(patch.dict(os.environ, {
            "CLEVERTREE_LIVE_ROOT": str(self.root / "live"),
            "CLEVERTREE_MCP_AUTO_AUTH": "0",
            "CLEVERTREE_MCP_WRITE_TOKEN": "test-ops-token",
            "RELAY_TRUST_BIN": str(tool),
            "RELAY_TRUST_DIR": str(self.root / "trust"),
            "RELAY_TRUST_DROP": str(self.root / "drop"),
            "RELAY_TRUST_ACCOUNTS": "sample-owner",
        }))
        contexts.enter_context(patch("clevertree_chat.service_registry.account_allowed", return_value=True))
        contexts.enter_context(patch("clevertree_chat.mcp_passkeys.active_credential", return_value=True))
        self.owner = self.session("sample-owner")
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
            "params": {"name": "device_request", "arguments": {"action": action, **args}}
        }, authorization=f"Bearer {token}" if token else None)
        self.assertEqual(status, 200)
        return json.loads(reply["result"]["content"][0]["text"])

    def test_request_reaches_the_owner_and_the_answer_comes_back(self):
        raw = f"good {self.key}"
        self.assertEqual(self.rpc(None, "send", request=raw), {"ok": True, "id": self.key})
        self.assertIsNone(self.rpc(None, "answer", id=self.key)["answer"])
        self.assertEqual(self.rpc(self.owner, "list")["requests"], [raw])
        self.assertTrue(self.rpc(self.owner, "respond", id=self.key, answer={"cert": "AAAA"})["ok"])
        self.assertEqual(self.rpc(None, "answer", id=self.key)["answer"], {"cert": "AAAA"})
        self.assertEqual(self.rpc(self.owner, "list")["requests"], [])
        again = self.rpc(self.owner, "respond", id=self.key, answer={"declined": True})
        self.assertEqual(again["error"], "request_not_found", "an answer can't be replaced")

    def test_only_the_owner_sees_answers_or_suspends(self):
        self.rpc(None, "send", request=f"good {self.key}")
        for token in (None, "test-ops-token", self.other):
            self.assertEqual(self.rpc(token, "list")["error"], "sign_in_required")
            self.assertEqual(self.rpc(token, "respond", id=self.key, answer={"cert": "AAAA"})["error"], "sign_in_required")
            self.assertEqual(self.rpc(token, "suspend", device="b" * 16)["error"], "sign_in_required")
        with patch.dict(os.environ, {"RELAY_TRUST_ACCOUNTS": ""}):
            self.assertEqual(self.rpc(self.owner, "list")["error"], "sign_in_required")
        self.assertEqual(os.listdir(self.root / "drop"), [])

    def test_untrusted_and_malformed_input_is_refused(self):
        self.assertEqual(self.rpc(None, "send", request=f"bad {self.key}")["error"], "request_not_trusted")
        self.assertEqual(self.rpc(None, "send", request="x" * 300000)["error"], "invalid_request")
        self.assertEqual(self.rpc(None, "answer", id="../x")["error"], "invalid_request_id")
        self.rpc(None, "send", request=f"good {self.key}")
        for answer in ({}, {"cert": "<b>"}, {"declined": "yes"}, {"cert": "AAAA", "key": "AAAA"}, {"note": "hi"}, "AAAA"):
            self.assertEqual(self.rpc(self.owner, "respond", id=self.key, answer=answer)["error"], "invalid_answer")
        self.assertEqual(self.rpc(self.owner, "suspend", device="../../etc")["error"], "invalid_device")

    def test_requests_expire_and_are_limited(self):
        self.rpc(None, "send", request=f"good {self.key}")
        with patch("clevertree_chat.device_requests.time.time", return_value=time.time() + 601):
            self.assertEqual(self.rpc(self.owner, "list")["requests"], [])
            self.assertEqual(self.rpc(self.owner, "respond", id=self.key, answer={"cert": "AAAA"})["error"], "request_not_found")
        for i in range(1, device_requests.MAX_PENDING):
            self.assertTrue(self.rpc(None, "send", request=f"good {i:032x}")["ok"])
        self.assertEqual(self.rpc(None, "send", request=f"good {99:032x}")["error"], "too_many_requests")

    def test_list_changes_and_suspensions_only_reach_the_drop_folder(self):
        self.assertEqual(self.rpc(None, "devices")["error"], "no_device_list")
        (self.root / "trust/devices.json").write_text("signed")
        (self.root / "trust/devices.d").mkdir()
        for version in (1, 2, 10):
            (self.root / f"trust/devices.d/{version}.json").write_text(f"list {version}")
        self.assertEqual(self.rpc(None, "devices"), {"ok": True, "lists": ["list 1", "list 2", "list 10"], "suspended": ""})
        self.assertEqual(self.rpc(None, "devices", after=2)["lists"], ["list 10"])
        self.assertEqual(self.rpc(None, "devices", after=-1)["error"], "invalid_version")
        self.assertTrue(self.rpc(self.owner, "suspend", device="b" * 16)["ok"])
        self.assertTrue(self.rpc(None, "update", devices="new list")["ok"])
        names = sorted(os.listdir(self.root / "drop"))
        self.assertEqual(len(names), 2)
        self.assertIn("b" * 16 + ".suspend", names)
        self.assertEqual((self.root / "trust/devices.json").read_text(), "signed")
        for _ in range(device_requests.MAX_DROPS):
            last = self.rpc(None, "update", devices="spam")
        self.assertEqual(last["error"], "too_many_changes")
        self.assertTrue(self.rpc(self.owner, "suspend", device="c" * 16)["ok"], "spam must not block a suspension")


if __name__ == "__main__":
    unittest.main()

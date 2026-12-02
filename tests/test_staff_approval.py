"""Staff roles, approval queue, and signed-commit argv."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clevertree_chat import SERVICE_ID
from clevertree_chat import staff_approval, staff_roles
from clevertree_chat.repo import git_commit_command


SAMPLE_STAFF = """# Staff roles

| Role | Nick | Notes |
|---|---|---|
| **administrator** | `clevertree` | First admin |

## Talk target

- **Channel:** `#staff`
"""


class StaffRolesTests(unittest.TestCase):
    def test_parse_staff_markdown(self):
        cfg = staff_roles.parse_staff_markdown(SAMPLE_STAFF, source="test")
        self.assertEqual(cfg.channel, "#staff")
        self.assertIn("clevertree", cfg.administrators)
        self.assertTrue(staff_roles.is_administrator_nick("CleverTree"))

    def test_account_auth_required(self):
        self.assertFalse(staff_roles.account_authenticated({}, "clevertree"))
        self.assertTrue(
            staff_roles.account_authenticated({"account": "clevertree"}, "clevertree")
        )
        self.assertFalse(
            staff_roles.is_authoritative_admin("clevertree", tags={})
        )
        self.assertTrue(
            staff_roles.is_authoritative_admin(
                "clevertree", tags={"account": "clevertree"}
            )
        )
        # Wire nick renamed after 433; services account still administrator.
        self.assertTrue(
            staff_roles.is_authoritative_admin(
                "clevertree_88", tags={"account": "clevertree"}
            )
        )
        self.assertFalse(
            staff_roles.is_authoritative_admin(
                "clevertree_88", tags={"account": "someoneelse"}
            )
        )
        self.assertFalse(
            staff_roles.is_authoritative_admin("clevertree_88", tags={})
        )

    def test_trust_nick_only_escape(self):
        with mock.patch.dict(os.environ, {"CLEVERTREE_STAFF_TRUST_NICK_ONLY": "1"}):
            self.assertTrue(
                staff_roles.is_authoritative_admin("clevertree", tags={})
            )


class StaffApprovalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = mock.patch.dict(
            os.environ,
            {
                "CLEVERTREE_LIVE_ROOT": self.tmp.name,
                "CLEVERTREE_STAFF_TRUST_NICK_ONLY": "1",
            },
            clear=False,
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        staff_roles._load_cached.cache_clear()

    def test_enqueue_and_deny(self):
        item = staff_approval.enqueue(
            kind="rules",
            summary="test rules fold",
            writes={"rules.md": "# hi\n"},
            announce=False,
        )
        self.assertTrue(item["id"])
        self.assertEqual(len(staff_approval.list_pending()), 1)
        result = staff_approval.decide(
            "clevertree",
            f"!deny {item['id']}",
            tags={"account": "clevertree"},
            apply_fn=lambda *_a: True,
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["denied"], [item["id"]])
        self.assertEqual(staff_approval.list_pending(), [])

    def test_approve_applies_writes(self):
        applied = {}

        def apply_fn(writes, deletes, message):
            applied["writes"] = writes
            applied["message"] = message
            return True

        item = staff_approval.enqueue(
            kind="protocol",
            summary="nudge backends",
            writes={"docs/ai-backends.md": "# x\n"},
            announce=False,
        )
        result = staff_approval.decide(
            "clevertree",
            "!approve all",
            tags={"account": "clevertree"},
            apply_fn=apply_fn,
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["applied"], [item["id"]])
        self.assertIn("docs/ai-backends.md", applied["writes"])
        self.assertIn("Approved-By: clevertree", applied["message"])
        self.assertIn(f"Approval-Id: {item['id']}", applied["message"])
        self.assertIn("Host:", applied["message"])

    def test_non_admin_ignored(self):
        item = staff_approval.enqueue(
            kind="ticket",
            summary="new ticket",
            writes={"pages/x/ticket.json": "{}\n"},
            announce=False,
        )
        result = staff_approval.decide(
            "random",
            f"!approve {item['id']}",
            tags={"account": "random"},
            apply_fn=lambda *_a: True,
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "not_authoritative")
        self.assertEqual(len(staff_approval.list_pending()), 1)

    def test_parse_decision(self):
        self.assertEqual(staff_approval.parse_decision("!approve abc"), ("approve", "abc"))
        self.assertEqual(staff_approval.parse_decision("deny all"), ("deny", "all"))
        self.assertIsNone(staff_approval.parse_decision("hello"))


class GitSigningArgvTests(unittest.TestCase):
    def test_unsigned_default(self):
        with mock.patch.dict(os.environ, {"CLEVERTREE_GIT_SIGNING_KEY": ""}, clear=False):
            cmd = git_commit_command("hello")
        self.assertIn(f"user.name={SERVICE_ID}", cmd)
        self.assertNotIn("commit.gpgsign=true", cmd)

    def test_signed_when_key_set(self):
        with mock.patch.dict(
            os.environ,
            {
                "CLEVERTREE_GIT_SIGNING_KEY": "/tmp/key",
                "CLEVERTREE_GIT_ALLOWED_SIGNERS": "/tmp/allowed",
            },
            clear=False,
        ):
            cmd = git_commit_command("hello")
        self.assertIn("gpg.format=ssh", cmd)
        self.assertIn("user.signingkey=/tmp/key", cmd)
        self.assertIn("commit.gpgsign=true", cmd)
        self.assertIn("gpg.ssh.allowedSignersFile=/tmp/allowed", cmd)


class ChannelStaffMappingTests(unittest.TestCase):
    def test_staff_channel_roundtrip(self):
        from clevertree_chat.irc_client import channel_for_topic, topic_for_channel

        self.assertEqual(channel_for_topic("pt", "staff"), "#staff")
        self.assertEqual(topic_for_channel("pt", "#staff"), "staff")


if __name__ == "__main__":
    unittest.main()

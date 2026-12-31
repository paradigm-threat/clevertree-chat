"""Exercise Relay phone approval with WebAuthn registration and signed assertions."""

import base64
import hashlib
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import cbor2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from webauthn.helpers.exceptions import InvalidAuthenticationResponse

from clevertree_chat import mcp_auth, mcp_http, mcp_passkeys


def b64(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def digest(data):
    return hashlib.sha256(data).digest()


class TestAuthenticator:
    def __init__(self):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.id = b"fixture-relay-credential"
        self.user_handle = None

    def _credential(self, options, ceremony, response, origin):
        client = json.dumps({
            "type": ceremony, "challenge": options["challenge"], "origin": origin, "crossOrigin": False,
        }).encode()
        return {
            "id": b64(self.id), "rawId": b64(self.id), "type": "public-key",
            "response": {"clientDataJSON": b64(client), **response(client)},
        }

    def register(self, options):
        self.user_handle = options["user"]["id"]
        pub = self.key.public_key().public_numbers()
        cose = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: pub.x.to_bytes(32, "big"), -3: pub.y.to_bytes(32, "big")})
        auth = digest(options["rp"]["id"].encode()) + bytes([0x45]) + bytes(4)
        auth += bytes(16) + len(self.id).to_bytes(2, "big") + self.id + cose
        attestation = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth})
        return self._credential(
            options, "webauthn.create", lambda _: {"attestationObject": b64(attestation)}, mcp_passkeys.ORIGIN,
        )

    def approve(self, options, *, origin=mcp_passkeys.ORIGIN, verified=True, count=1):
        auth = digest(options["rpId"].encode()) + bytes([0x05 if verified else 0x01]) + count.to_bytes(4, "big")

        def response(client):
            return {
                "authenticatorData": b64(auth), "userHandle": self.user_handle,
                "signature": b64(self.key.sign(auth + digest(client), ec.ECDSA(hashes.SHA256()))),
            }

        return self._credential(options, "webauthn.get", response, origin)


class PasskeyApprovalTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        root = Path(work.name)
        queue = root / "triage"
        queue.mkdir()
        (queue / "sample.json").write_text(json.dumps({
            "subject": "Sample", "received_at": "fixture-time", "body": "Approved excerpt",
        }))
        env = mock.patch.dict(os.environ, {
            "CLEVERTREE_LIVE_ROOT": str(root / "live"),
            "CLEVERTREE_GROKBOT_INBOX_DIR": str(queue),
            "CLEVERTREE_MCP_AUTO_AUTH": "0",
            "CLEVERTREE_MCP_PASSKEY_APPROVAL": "1",
        })
        env.start()
        self.addCleanup(env.stop)
        self.admins = {"relay-admin"}
        roles = mock.patch("clevertree_chat.staff_roles.is_administrator_nick", side_effect=self.admins.__contains__)
        roles.start()
        self.addCleanup(roles.stop)
        bridge = mock.patch("clevertree_chat.irc_bridge.get_bridge")
        self.bridge = bridge.start().return_value
        self.addCleanup(bridge.stop)

    def rpc(self, name, args=None, token=""):
        status, envelope = mcp_http.handle_jsonrpc({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": name, "arguments": args or {}},
        }, authorization=f"Bearer {token}" if token else "")
        self.assertEqual(status, 200)
        return json.loads(envelope["result"]["content"][0]["text"])

    def enroll(self, account="relay-admin"):
        link = mcp_passkeys.issue_enrollment(account)
        self.assertTrue(link.startswith(mcp_passkeys.PAGE_URL + "#enroll="))
        fields = {"enrollment": link.split("#enroll=", 1)[1]}
        options = mcp_passkeys.handle("enroll-options", fields)["options"]
        self.assertEqual(options["authenticatorSelection"]["residentKey"], "required")
        authenticator = TestAuthenticator()
        if account != "relay-admin":
            authenticator.id += account.encode()
        self.assertEqual(mcp_passkeys.handle("enroll-complete", {
            **fields, "credential": authenticator.register(options),
        }), {"ok": True})
        with self.assertRaisesRegex(mcp_passkeys.PasskeyError, "invalid_enrollment"):
            mcp_passkeys.handle("enroll-options", fields)
        return authenticator

    def begin(self):
        grant = self.rpc("mcp_auth_begin", {"service_id": "grokbot-inbox", "approval_method": "passkey"})
        self.assertTrue(grant["ok"], grant)
        self.assertEqual(grant["approval_url"], mcp_passkeys.PAGE_URL + "/" + grant["challenge_id"])
        self.assertRegex(grant["challenge_id"], r"^[a-f0-9]{6}$")
        return grant

    def test_playback_is_bound_to_the_approved_account_and_exact_command(self):
        from clevertree_chat import service_registry

        policy = Path(os.environ["CLEVERTREE_LIVE_ROOT"]).parent / "playback-policy.json"
        policy.write_text(json.dumps({
            "schema": "relay.playback-access.v1",
            "stations": {"nobiserv-lancast": "relay-admin", "other-station": "other-admin"},
        }))
        prepare = service_registry.PLAYBACK_PREPARE
        redeem = service_registry.PLAYBACK_REDEEM
        scope = {
            "station": "nobiserv-lancast", "generation": 12, "index": 4,
            "action": "seek", "position_ms": 5_000,
        }
        self.admins.add("other-admin")
        with mock.patch.dict(os.environ, {"RELAY_PLAYBACK_CATALOG_PATH": str(policy)}):
            def connect(account):
                authenticator = self.enroll(account)
                start = self.rpc("mcp_auth_begin", {
                    "service_id": service_registry.PLAYBACK_SERVICE, "approval_method": "passkey",
                })
                request = {"challenge_id": start["challenge_id"]}
                options = mcp_passkeys.handle("approve-options", request)["options"]
                mcp_passkeys.handle("approve-complete", {**request, "credential": authenticator.approve(options)})
                grant = self.rpc("mcp_auth_redeem", {**request, "request_proof": start["request_proof"]})
                self.assertEqual(grant["role"], service_registry.PLAYBACK_ROLE)
                self.assertEqual(grant["subject"], f"service:music-playback:{account}")
                return grant["access_token"]

            token = connect("relay-admin")
            other = connect("other-admin")
            self.assertFalse(self.rpc(prepare, scope)["ok"])
            self.assertFalse(self.rpc(prepare, scope, other)["ok"])
            self.assertFalse(self.rpc(prepare, {**scope, "action": "replace_queue"}, token)["ok"])
            self.assertFalse(self.rpc(prepare, {**scope, "account": "relay-admin"}, token)["ok"])
            ticket = self.rpc(prepare, scope, token)["ticket"]
            for field, changed in (("station", "other-station"), ("generation", 13), ("index", 5), ("position_ms", 6_000)):
                self.assertFalse(self.rpc(redeem, {**scope, field: changed, "ticket": ticket})["ok"])
            self.assertEqual(self.rpc(redeem, {**scope, "ticket": ticket}), {
                "ok": True, "active": True, "account": "relay-admin", **scope,
            })
            self.assertFalse(self.rpc(redeem, {**scope, "ticket": ticket})["ok"])

            stale = self.rpc(prepare, scope, token)["ticket"]
            with mock.patch("clevertree_chat.scoped_tickets.time.time", return_value=time.time() + 20):
                self.assertFalse(self.rpc(redeem, {**scope, "ticket": stale})["ok"])

            revoked = self.rpc(prepare, scope, token)["ticket"]
            principal = mcp_auth.resolve_session_token(token)
            with mcp_auth._lock():
                path = mcp_auth._session_path(principal["session_id"])
                data = mcp_auth._read_json(path)
                data["revoked"] = True
                mcp_auth._write_json(path, data)
            self.assertFalse(self.rpc(redeem, {**scope, "ticket": revoked})["ok"])

    def test_storage_uses_the_existing_account_and_issues_single_use_scoped_tickets(self):
        from clevertree_chat import remote_connections, service_registry

        policy = Path(os.environ["CLEVERTREE_LIVE_ROOT"]).parent / "storage-policy.json"
        policy.write_text(json.dumps({
            "schema": "relay.storage-access.v1",
            "accounts": {"relay-admin": {"replica": {"archive": ["read", "replicate"]}}},
        }))
        providers = policy.with_name("remote-mcp.json")
        providers.write_text(json.dumps({
            "schema": "relay.remote-mcp.v1",
            "providers": {
                "gitlab": {
                    "endpoint": remote_connections.GITLAB_ENDPOINT,
                    "accounts": {"relay-admin": ["get_project"]},
                },
            },
        }))
        policy_env = mock.patch.dict(os.environ, {
            "RELAY_STORAGE_CATALOG_PATH": str(policy),
            "RELAY_REMOTE_MCP_CATALOG_PATH": str(providers),
        })
        policy_env.start()
        self.addCleanup(policy_env.stop)
        self.assertTrue(mcp_passkeys.enabled())
        original = self.enroll()
        scope = {"replica": "replica", "collection": "archive", "action": "replicate"}
        names = service_registry.STORAGE_PREPARE, service_registry.STORAGE_REDEEM
        listing = self.rpc("list_mcp_services")
        service = next(item for item in listing["services"] if item["id"] == service_registry.STORAGE_SERVICE)
        self.assertNotIn("storage_accounts", service)
        self.assertNotIn("allowed_accounts", service)
        self.assertFalse(self.rpc(names[0], scope)["ok"])

        def pair(count):
            pending = self.rpc("mcp_auth_begin", {
                "service_id": service_registry.STORAGE_SERVICE, "approval_method": "passkey",
            })
            req = {"challenge_id": pending["challenge_id"]}
            options = mcp_passkeys.handle("approve-options", req)["options"]
            mcp_passkeys.handle("approve-complete", {**req, "credential": original.approve(options, count=count)})
            grant = self.rpc("mcp_auth_redeem", {**req, "request_proof": pending["request_proof"]})
            self.assertEqual(grant["expires_in"], mcp_auth.STORAGE_SESSION_TTL_S)
            return grant["access_token"]

        token = pair(1)
        second = pair(2)
        self.assertNotEqual(token, second)
        discovery = remote_connections.LIST_TOOL
        self.assertEqual(self.rpc(discovery)["error"], "storage_scope_required")
        approved_provider = {
            "id": "gitlab", "endpoint": remote_connections.GITLAB_ENDPOINT,
            "tools": ["get_project"],
        }
        for paired_device in (token, second):
            self.assertEqual(self.rpc(discovery, token=paired_device), {
                "ok": True, "providers": [approved_provider],
            })

        from clevertree_chat import mcp_totp
        enrolled = self.enroll_totp()
        pending_totp = self.rpc("mcp_auth_begin", {
            "service_id": service_registry.STORAGE_SERVICE, "approval_method": "passkey",
        })
        req = {"challenge_id": pending_totp["challenge_id"]}
        self.assertFalse(mcp_passkeys.handle("approve-options", req)["totp_available"])
        later = time.time() + 30
        with mock.patch("clevertree_chat.mcp_totp.time.time", return_value=later):
            for code in (mcp_totp.code_at(enrolled["secret"], int(later) // 30), enrolled["recovery_codes"][0]):
                refused = self.rpc("mcp_auth_approve_totp", {
                    **req, "request_proof": pending_totp["request_proof"], "account": "relay-admin", "code": code,
                })
                self.assertEqual(refused["error"], "passkey_required")
        ticket = self.rpc(names[0], scope, token)["ticket"]
        self.assertTrue(ticket.startswith("ctst_"))
        self.assertFalse(self.rpc(names[1], {**scope, "replica": "wrong", "ticket": ticket})["ok"])
        self.assertFalse(self.rpc(names[1], {**scope, "action": "read", "ticket": ticket})["ok"])
        self.assertEqual(self.rpc(names[1], {**scope, "ticket": ticket})["account"], "relay-admin")
        self.assertFalse(self.rpc(names[1], {**scope, "ticket": ticket})["ok"])
        self.assertFalse(self.rpc(names[0], {**scope, "collection": "different"}, second)["ok"])
        self.assertFalse(self.rpc("inbox_triage_list", token=token)["ok"])

        pending = self.rpc(names[0], scope, second)["ticket"]
        policy.write_text(json.dumps({
            "schema": "relay.storage-access.v1",
            "accounts": {"relay-admin": {"replica": {"archive": ["read"]}}},
        }))
        self.assertFalse(self.rpc(names[1], {**scope, "ticket": pending})["ok"])
        self.assertFalse(self.rpc(names[0], scope, second)["ok"])
        self.assertEqual(self.rpc(discovery, token=second)["error"], "storage_scope_required")

    def test_fleet_grant_only_resyncs_explicit_allowed_nodes(self):
        from clevertree_chat import mcp_curation, service_registry

        policy = Path(os.environ["CLEVERTREE_LIVE_ROOT"]).parent / "fleet-permissions.json"
        policy.write_text(json.dumps({"users": {
            "relay-admin": {"mcp_role": "admin", "grants": ["fleet.manage"]},
        }}))
        target = "fixture.example.net"
        env = {"RELAY_PERMISSIONS_PATH": str(policy), "RELAY_FLEET_RESYNC_NODES": target}
        with mock.patch.dict(os.environ, env), mock.patch.object(mcp_curation, "irc_resync", return_value={"ok": True}) as sync:
            original = self.enroll()
            pending = self.rpc("mcp_auth_begin", {
                "service_id": service_registry.FLEET_SERVICE, "approval_method": "passkey",
            })
            request = {"challenge_id": pending["challenge_id"]}
            options = mcp_passkeys.handle("approve-options", request)["options"]
            mcp_passkeys.handle("approve-complete", {**request, "credential": original.approve(options)})
            grant = self.rpc("mcp_auth_redeem", {**request, "request_proof": pending["request_proof"]})
            token = grant["access_token"]
            self.assertEqual(grant["fleet_targets"], [target])
            tool = service_registry.FLEET_RESYNC
            self.assertFalse(self.rpc(tool, {"node": target})["ok"])
            for invalid in ({}, {"node": "*"}, {"node": "other.example.net"}, {"node": target, "force": True}):
                self.assertFalse(self.rpc(tool, invalid, token)["ok"])
            self.assertFalse(self.rpc("irc_resync", {"node": target}, token)["ok"])
            result = self.rpc(tool, {"node": target}, token)
            self.assertTrue(result["ok"])
            audit = mcp_auth._read_json(mcp_auth.auth_root() / "fleet-resync" / (result["receipt"] + ".json"))
            self.assertEqual(audit["status"], "accepted")
            self.assertEqual(audit["account"], "relay-admin")
            sync.assert_called_once_with(node=target)
            session = mcp_auth.resolve_session_token(token)
            with mcp_auth._lock():
                path = mcp_auth._session_path(session["session_id"])
                mcp_auth._write_json(path, {**mcp_auth._read_json(path), "revoked": True})
            self.assertFalse(self.rpc(tool, {"node": target}, token)["ok"])
            sync.assert_called_once_with(node=target)

    def test_unreadable_webauthn_namespace_is_not_available(self):
        import sys
        from types import ModuleType

        with mock.patch.dict(sys.modules, {"webauthn": ModuleType("webauthn")}):
            self.assertFalse(mcp_passkeys.enabled())
            response = self.rpc("mcp_auth_begin", {
                "service_id": "grokbot-inbox", "approval_method": "passkey",
            })
        self.assertEqual(response["error"], "passkeys_unavailable")

    def test_phone_confirmation_delivers_only_one_scoped_bearer(self):
        authenticator = self.enroll()
        grant = self.begin()
        request = {"challenge_id": grant["challenge_id"]}
        redemption = {**request, "request_proof": grant["request_proof"]}
        self.assertEqual(self.rpc("mcp_auth_redeem", redemption)["status"], "awaiting_passkey")
        self.assertEqual(mcp_auth.allow_challenge(grant["challenge_id"], account="relay-admin")["error"], "invalid_status")
        self.assertFalse(self.rpc("mcp_auth_complete", {**redemption, "code": "FFFFFFFF"})["ok"])
        details = mcp_passkeys.handle("approve-options", request)
        self.assertEqual(details["service"], "Grokbot Inbox")
        self.assertEqual(details["options"]["userVerification"], "required")
        self.assertEqual(details["options"].get("allowCredentials") or [], [])
        self.assertEqual(details["options"]["timeout"], mcp_passkeys.CEREMONY_TIMEOUT_MS)
        assertion = authenticator.approve(details["options"])
        self.assertEqual(mcp_passkeys.handle("approve-complete", {
            **request, "credential": assertion,
        })["status"], "passkey_approved")
        state = self.rpc("mcp_auth_status", request)
        self.assertEqual(state["status"], "passkey_approved")
        self.assertFalse(state["code_issued"])
        self.assertNotIn("request_proof", state)
        self.assertEqual(self.rpc("mcp_auth_redeem", {
            **request, "request_proof": "wrong",
        })["error"], "invalid_request_proof")
        with self.assertRaisesRegex(mcp_passkeys.PasskeyError, "request_unavailable"):
            mcp_passkeys.handle("approve-complete", {**request, "credential": assertion})
        token = self.rpc("mcp_auth_redeem", redemption)["access_token"]
        self.assertFalse(self.rpc("mcp_auth_redeem", redemption)["ok"])
        self.assertEqual(self.rpc("inbox_triage_list", token=token)["messages"][0]["id"], "sample")
        self.assertEqual(
            self.rpc("inbox_triage_preview", {"id": "sample"}, token)["message"]["body"], "Approved excerpt",
        )
        self.assertEqual(self.rpc("mail_list", token=token)["error"], "inbox_scope_required")
        events = [message for _, _, message in mcp_auth._pending_receipts()]
        self.assertEqual([event.split()[2] for event in events], ["requested", "approved", "active"])
        for event in events:
            self.assertIn(grant["challenge_id"], event)
            for private in (token, grant["request_proof"], assertion["response"]["signature"]):
                self.assertNotIn(private, event)

    def test_approval_checks_origin_challenge_user_verification_and_membership(self):
        authenticator = self.enroll()
        request = {"challenge_id": self.begin()["challenge_id"]}
        another = {"challenge_id": self.begin()["challenge_id"]}
        options = mcp_passkeys.handle("approve-options", request)["options"]
        for fields, assertion in (
            (request, authenticator.approve(options, origin="https://example.com")),
            (request, authenticator.approve(options, verified=False)),
            (another, authenticator.approve(options)),
        ):
            with self.assertRaises(InvalidAuthenticationResponse):
                mcp_passkeys.handle("approve-complete", {**fields, "credential": assertion})
        self.admins.clear()
        with self.assertRaisesRegex(mcp_passkeys.PasskeyError, "invalid_credential"):
            mcp_passkeys.handle("approve-complete", {**request, "credential": authenticator.approve(options)})
        self.assertEqual(self.rpc("mcp_auth_status", request)["status"], "awaiting_passkey")

    def test_expired_or_revoked_grants_and_other_services(self):
        authenticator = self.enroll()
        for service in ("quizgate", ""):
            self.assertEqual(self.rpc("mcp_auth_begin", {
                "service_id": service, "approval_method": "passkey",
            })["error"], "passkeys_unavailable")
        grant = self.begin()
        request = {"challenge_id": grant["challenge_id"]}
        options = mcp_passkeys.handle("approve-options", request)["options"]
        mcp_passkeys.handle("approve-complete", {**request, "credential": authenticator.approve(options)})
        redemption = {**request, "request_proof": grant["request_proof"]}
        self.admins.clear()
        self.assertEqual(self.rpc("mcp_auth_redeem", redemption)["error"], "approval_revoked")
        record = mcp_auth.get_challenge(grant["challenge_id"])
        record["expires_epoch"] = time.time() - 1
        mcp_auth._write_json(mcp_auth._challenge_path(grant["challenge_id"]), record)
        self.assertEqual(self.rpc("mcp_auth_redeem", redemption)["status"], "expired")
        with mock.patch.dict(os.environ, {"CLEVERTREE_MCP_PASSKEY_APPROVAL": "0"}):
            self.assertEqual(self.rpc("mcp_auth_begin", {
                "service_id": "grokbot-inbox", "approval_method": "passkey",
            })["error"], "passkeys_unavailable")

    def test_personal_mail_uses_the_delivery_recipient_and_keeps_unread_state(self):
        root = Path(os.environ["CLEVERTREE_LIVE_ROOT"]) / "test-mail"
        (root / "new").mkdir(parents=True)
        own = root / "new" / "one"
        own.write_text(
            "Return-Path: <sender@example.net>\nDelivered-To: ari@example.org\n"
            "To: other@example.net\nSubject: Private sample\n\nAllowed excerpt"
        )
        (root / "new" / "other").write_text(
            "Delivered-To: someone@example.net\nDelivered-To: ari@example.org\n"
            "To: ari@example.org\nSubject: Other sample\n\nDo not return"
        )
        (root / "new" / "copy").symlink_to(own)
        with mock.patch.dict(os.environ, {
            "CLEVERTREE_PERSONAL_MAILDIR": str(root),
            "CLEVERTREE_PERSONAL_MAIL_ADDRESSES": "ari@example.org",
        }):
            authenticator = self.enroll()
            self.assertEqual(self.rpc("mcp_auth_begin", {
                "service_id": "grokbot-mailbox",
            })["error"], "passkey_required")
            for i, service in enumerate(("clevertree-inbox", "grokbot-mailbox"), 1):
                grant = self.rpc("mcp_auth_begin", {"service_id": service, "approval_method": "passkey"})
                request = {"challenge_id": grant["challenge_id"]}
                details = mcp_passkeys.handle("approve-options", request)
                self.assertNotIn("ari@example.org", json.dumps(details))
                mcp_passkeys.handle("approve-complete", {
                    **request, "credential": authenticator.approve(details["options"], count=i),
                })
                token = self.rpc("mcp_auth_redeem", {
                    **request, "request_proof": grant["request_proof"],
                })["access_token"]
                rows = self.rpc("inbox_mail_list", token=token)["messages"]
                self.assertEqual([row["id"] for row in rows], ["one"])
                self.assertEqual(self.rpc("inbox_mail_preview", {"id": "one"}, token)["message"]["body"], "Allowed excerpt")
                self.assertTrue(own.exists())
                for denied in ("other", "copy", "../one"):
                    self.assertEqual(self.rpc("inbox_mail_preview", {"id": denied}, token)["error"], "not_found")
                for tool in ("mail_list", "mail_mark_all_read", "inbox_triage_list"):
                    self.assertEqual(self.rpc(tool, token=token)["error"], "mailbox_scope_required")
                with mock.patch.dict(os.environ, {"CLEVERTREE_PERSONAL_MAIL_ADDRESSES": "ari@example.org second@example.org"}):
                    self.assertEqual(self.rpc("inbox_mail_list", token=token)["error"], "mailbox_access_unavailable")
            self.assertEqual(self.rpc("inbox_mail_list")["error"], "mailbox_scope_required")
            self.assertEqual(mcp_auth.revoke_inbox_service("grokbot-mailbox")["revoked"], 1)
            self.assertEqual(self.rpc("inbox_mail_list", token=token)["error"], "mailbox_scope_required")

    def test_first_enrollment_cuts_over_legacy_inbox_only_and_recovery_is_sticky(self):
        legacy = self.rpc("mcp_auth_begin", {"service_id": "grokbot-inbox"})
        legacy_id = legacy["challenge_id"]
        code = mcp_auth.allow_challenge(legacy_id, account="relay-admin")["code"]
        token = self.rpc("mcp_auth_complete", {
            "challenge_id": legacy_id, "code": code, "request_proof": legacy["request_proof"],
        })["access_token"]
        legacy_app = self.rpc("mcp_auth_begin", {"agent_label": "Clevertree Inbox"})
        curation = self.rpc("mcp_auth_begin", {"agent_label": "Curation"})
        with mcp_auth._lock():
            admin = mcp_auth._mint_session_locked("relay-admin", role="admin", repos=["*"])["access_token"]
        self.enroll()
        self.assertTrue(mcp_auth.inbox_cutover())
        self.assertEqual(mcp_auth.challenge_status(legacy_app["challenge_id"])["status"], "denied")
        self.assertTrue(mcp_auth.allow_challenge(curation["challenge_id"], account="relay-admin")["ok"])
        self.assertEqual(self.rpc("inbox_triage_list", token=token)["error"], "inbox_scope_required")
        self.assertEqual(self.rpc("mail_list", token=admin)["error"], "passkey_required")
        mcp_passkeys.issue_enrollment("relay-admin", recovery=True)
        mcp_passkeys.initialize_cutover()
        self.assertTrue(mcp_auth.inbox_cutover())
        self.assertEqual(self.rpc("mcp_auth_begin", {"service_id": "grokbot-inbox"})["error"], "passkey_required")
        self.assertEqual(self.rpc("mcp_auth_begin", {"agent_label": "Clevertree Inbox"})["error"], "passkey_required")

    def test_management_challenge_cannot_be_replayed_or_retargeted(self):
        authenticator = self.enroll()
        grant = self.begin()
        review = mcp_passkeys.handle("manage-options", {"operation": "list"})
        listed = mcp_passkeys.handle("manage-complete", {
            "ticket": review["ticket"], "credential": authenticator.approve(review["options"]),
        })
        self.assertEqual(listed["services"][0]["pending"], 1)
        with self.assertRaisesRegex(mcp_passkeys.PasskeyError, "request_unavailable"):
            mcp_passkeys.handle("manage-complete", {
                "ticket": review["ticket"], "credential": authenticator.approve(review["options"]),
            })
        revoke = mcp_passkeys.handle("manage-options", {"operation": "revoke", "service_id": "grokbot-inbox"})
        out = mcp_passkeys.handle("manage-complete", {
            "ticket": revoke["ticket"], "credential": authenticator.approve(revoke["options"], count=2),
            "service_id": "grokbot-mailbox",
        })
        self.assertEqual(out["canceled"], 1)
        self.assertEqual(mcp_auth.challenge_status(grant["challenge_id"])["status"], "denied")
        self.assertEqual([message.split()[2] for _, _, message in mcp_auth._pending_receipts()], ["requested", "denied"])

    def test_management_cancels_only_the_selected_receipt(self):
        authenticator = self.enroll()
        first, second = self.begin(), self.begin()
        revoke = mcp_passkeys.handle("manage-options", {
            "operation": "revoke", "service_id": "grokbot-inbox", "receipt": first["challenge_id"],
        })
        result = mcp_passkeys.handle("manage-complete", {
            "ticket": revoke["ticket"], "credential": authenticator.approve(revoke["options"]),
            "receipt": second["challenge_id"],
        })
        self.assertEqual(result["canceled"], 1)
        self.assertEqual(mcp_auth.challenge_status(first["challenge_id"])["status"], "denied")
        self.assertEqual(mcp_auth.challenge_status(second["challenge_id"])["status"], "awaiting_passkey")

    def test_audit_waits_for_bridge_echo_and_retries(self):
        self.begin()
        bridge = mock.Mock()
        bridge.can_publish_auth_receipt.return_value = False
        attempted = {}
        mcp_auth.publish_auth_receipt(bridge, attempted)
        bridge._client.privmsg.assert_not_called()
        bridge.can_publish_auth_receipt.return_value = True
        mcp_auth.publish_auth_receipt(bridge, attempted)
        _, key, message = mcp_auth._pending_receipts()[0]
        bridge._client.privmsg.assert_called_once_with("#staff", message)
        mcp_auth.publish_auth_receipt(bridge, attempted)
        bridge._client.privmsg.assert_called_once()
        attempted[key] -= 31
        mcp_auth.publish_auth_receipt(bridge, attempted)
        self.assertEqual(bridge._client.privmsg.call_count, 2)
        mcp_auth.acknowledge_receipt(message.replace("requested", "approved"))
        self.assertEqual(len(mcp_auth._pending_receipts()), 1)
        mcp_auth.acknowledge_receipt(message)
        self.assertEqual(mcp_auth._pending_receipts(), [])

    def test_second_enrollment_keeps_the_first_passkey(self):
        first = self.enroll()
        link = mcp_passkeys.issue_enrollment("relay-admin")
        fields = {"enrollment": link.split("#enroll=", 1)[1]}
        options = mcp_passkeys.handle("enroll-options", fields)["options"]
        self.assertTrue(options.get("excludeCredentials"))
        second = TestAuthenticator()
        second.id = b"second-relay-credential"
        self.assertEqual(mcp_passkeys.handle("enroll-complete", {
            **fields, "credential": second.register(options),
        }), {"ok": True})
        grant = self.begin()
        request = {"challenge_id": grant["challenge_id"]}
        approve = mcp_passkeys.handle("approve-options", request)["options"]
        self.assertEqual(approve.get("allowCredentials") or [], [])
        mcp_passkeys.handle("approve-complete", {**request, "credential": first.approve(approve, count=0)})
        again = self.begin()
        pending = {"challenge_id": again["challenge_id"]}
        options = mcp_passkeys.handle("approve-options", pending)["options"]
        mcp_passkeys.handle("approve-complete", {**pending, "credential": second.approve(options, count=0)})

    def test_recovery_revokes_the_lost_passkey_and_its_grants(self):
        authenticator = self.enroll()
        second = mcp_passkeys.issue_enrollment("relay-admin")
        self.assertTrue(second.startswith(mcp_passkeys.PAGE_URL + "#enroll="))
        grant = self.begin()
        request = {"challenge_id": grant["challenge_id"]}
        options = mcp_passkeys.handle("approve-options", request)["options"]
        mcp_passkeys.handle("approve-complete", {**request, "credential": authenticator.approve(options)})
        token = self.rpc("mcp_auth_redeem", {**request, "request_proof": grant["request_proof"]})["access_token"]
        self.assertTrue(self.rpc("inbox_triage_list", token=token)["ok"])
        another = self.begin()
        pending = {"challenge_id": another["challenge_id"]}
        options = mcp_passkeys.handle("approve-options", pending)["options"]
        mcp_passkeys.handle("approve-complete", {**pending, "credential": authenticator.approve(options, count=2)})
        mcp_passkeys.issue_enrollment("relay-admin", recovery=True)
        self.assertEqual(self.rpc("inbox_triage_list", token=token)["error"], "inbox_scope_required")
        self.assertEqual(mcp_auth.challenge_status(another["challenge_id"])["status"], "denied")
        self.assertTrue(mcp_auth.inbox_cutover())
        self.assertIn("revoked", [message.split()[2] for _, _, message in mcp_auth._pending_receipts()])

    def test_registered_coordinator_cannot_approve_redeem_or_use_mail(self):
        catalog = {
            "schema": "relay.mcp-services.v1",
            "services": {
                "grokbot-login-coordinator": {
                    "authority": "clevertree-chat", "endpoint": mcp_passkeys.ORIGIN + "/mcp",
                    "subject": "service:grokbot-login-coordinator", "scope": "login.request",
                    "authentication": "passkey-approval", "label": "Grokbot Login Coordinator",
                    "tools": ["mcp_login_request", "mcp_login_status"],
                },
            },
        }
        root = Path(os.environ["CLEVERTREE_LIVE_ROOT"])
        (root / "mail").mkdir(parents=True)
        path = root / "mcp-services.json"
        path.write_text(json.dumps(catalog))
        with mock.patch.dict(os.environ, {
            "RELAY_MCP_REGISTRY_PATH": str(path),
            "CLEVERTREE_PERSONAL_MAILDIR": str(root / "mail"),
            "CLEVERTREE_PERSONAL_MAIL_ADDRESSES": "ari@example.org",
        }):
            authenticator = self.enroll()
            coordinator = self.rpc("mcp_auth_begin", {
                "service_id": "grokbot-login-coordinator", "approval_method": "passkey",
            })
            request = {"challenge_id": coordinator["challenge_id"]}
            options = mcp_passkeys.handle("approve-options", request)["options"]
            mcp_passkeys.handle("approve-complete", {**request, "credential": authenticator.approve(options)})
            token = self.rpc("mcp_auth_redeem", {
                **request, "request_proof": coordinator["request_proof"],
            })["access_token"]
            proof = "A" * 43
            fields = {"service_id": "clevertree-inbox", "device_proof_hash": digest(proof.encode()).hex()}
            pending = self.rpc("mcp_login_request", fields, token)
            self.assertNotIn("request_proof", pending)
            self.assertEqual(self.rpc("mcp_login_request", {
                **fields, "service_id": "grokbot-mailbox",
            }, token)["error"], "invalid_device_request")
            self.assertTrue(self.rpc("mcp_login_status", {"challenge_id": pending["challenge_id"]}, token)["ok"])
            request = {"challenge_id": pending["challenge_id"]}
            for tool, args in (
                ("inbox_mail_list", {}), ("mcp_auth_redeem", {**request, "request_proof": proof}),
            ):
                self.assertEqual(self.rpc(tool, args, token)["error"], "login_scope_required")
            options = mcp_passkeys.handle("approve-options", request)["options"]
            mcp_passkeys.handle("approve-complete", {**request, "credential": authenticator.approve(options, count=2)})
            self.assertEqual(self.rpc("mcp_auth_redeem", {
                **request, "request_proof": fields["device_proof_hash"],
            })["error"], "invalid_request_proof")
            device = self.rpc("mcp_auth_redeem", {**request, "request_proof": proof})
            self.assertEqual(device["role"], "inbox_mail_reader")
            self.assertNotIn("remember_credential", device)

    def test_remembered_mac_renews_expired_access_and_is_revocable_by_receipt(self):
        root = Path(os.environ["CLEVERTREE_LIVE_ROOT"])
        for folder in ("new", "cur"):
            (root / "mail" / folder).mkdir(parents=True)
        catalog = root / "mcp-services.json"
        catalog.write_text(json.dumps({"schema": "relay.mcp-services.v1", "services": {}}))
        with mock.patch.dict(os.environ, {
            "RELAY_MCP_REGISTRY_PATH": str(catalog),
            "CLEVERTREE_PERSONAL_MAILDIR": str(root / "mail"),
            "CLEVERTREE_PERSONAL_MAIL_ADDRESSES": "ari@example.org",
        }):
            authenticator = self.enroll()
            grant = self.rpc("mcp_auth_begin", {
                "service_id": "clevertree-inbox", "approval_method": "passkey", "allow_mark_read": True, "allow_mark_unread": True,
            })
            request = {"challenge_id": grant["challenge_id"]}
            approval = mcp_passkeys.handle("approve-options", request)
            self.assertIn("mark individual messages as read or unread", approval["scope"])
            options = approval["options"]
            mcp_passkeys.handle("approve-complete", {**request, "credential": authenticator.approve(options)})
            session = self.rpc("mcp_auth_redeem", {
                **request, "request_proof": grant["request_proof"], "remember_mac": True,
            })
            credential = session["remember_credential"]
            args = {"remember_credential": credential}
            self.assertIsNone(mcp_auth.resolve_session_token(credential))
            record = mcp_auth._session_path(session["session_id"])
            self.assertNotIn(credential, record.read_text())
            self.assertNotIn(credential, str(mcp_auth._pending_receipts()))
            row = mcp_auth._read_json(record)
            deadline = row["remember_until_epoch"]
            row["expires_epoch"] = 0
            mcp_auth._write_json(record, row)
            self.assertIsNone(mcp_auth.resolve_session_token(session["access_token"]))
            summary = next(s for s in mcp_passkeys._grant_summary() if s["id"] == "clevertree-inbox")
            self.assertEqual(summary["requests"][0]["receipt"], grant["challenge_id"])
            renewed = self.rpc("mcp_auth_resume_inbox", args)
            self.assertEqual(renewed["session_id"], session["session_id"])
            self.assertEqual(mcp_auth._read_json(record)["remember_until_epoch"], deadline)
            self.assertNotIn("remember_credential", renewed)
            self.assertTrue(mcp_auth.resolve_session_token(renewed["access_token"])["mail_mark_read"])
            self.assertTrue(self.rpc("inbox_mail_list", token=renewed["access_token"])["ok"])
            (root / "mail" / "new" / "fixture").write_text("Delivered-To: ari@example.org\nSubject: Fixture\n\nMessage")
            marked = self.rpc("inbox_mail_mark_read", {"id": "fixture"}, renewed["access_token"])
            self.assertEqual(marked, {"ok": True, "id": "fixture:2,S", "unread": False})
            unread = self.rpc("inbox_mail_mark_unread", {"id": marked["id"]}, renewed["access_token"])
            self.assertEqual(unread, {"ok": True, "id": "fixture:2,", "unread": True})
            self.assertFalse(self.rpc("mail_list", token=renewed["access_token"])["ok"])

            manage = mcp_passkeys.handle("manage-options", {
                "operation": "revoke", "service_id": "clevertree-inbox", "receipt": grant["challenge_id"],
            })
            self.assertEqual(mcp_passkeys.handle("manage-complete", {
                "ticket": manage["ticket"], "credential": authenticator.approve(manage["options"], count=2),
            })["revoked"], 1)
            self.assertIsNone(mcp_auth.resolve_session_token(renewed["access_token"]))
            self.assertEqual(self.rpc("mcp_auth_resume_inbox", args)["error"], "remembered_mac_unavailable")
            self.assertTrue(self.rpc("mcp_auth_forget_inbox", args)["ok"])

    def test_disputed_curriculum_question_needs_two_distinct_educators(self):
        from clevertree_chat.curriculum_curation import review_state

        approved = {"mode": "unlock", "educator": True, "question_digest": "digest",
                    "pack_version": 1, "decision": "approved", "actor": "teacher-a"}
        dispute = {**approved, "decision": "needs_revision", "actor": "teacher-b"}
        self.assertEqual(review_state([approved, approved, dispute], "digest", 1),
                         {"unlock": "pending_second_review"})
        confirmed = {**approved, "actor": "teacher-b"}
        self.assertEqual(review_state([confirmed, approved, dispute], "digest", 1),
                         {"unlock": "approved"})
        self.assertEqual(review_state([approved], "digest", 1, double_review=True),
                         {"unlock": "pending_second_review"})

    def test_curriculum_scoped_review_and_edit_with_relay_passkeys(self):
        from http.server import ThreadingHTTPServer
        from threading import Thread
        from urllib.error import HTTPError
        from urllib.request import Request, urlopen

        from clevertree_chat import curriculum_curation as curation, mcp_totp, service_registry
        from scripts.chat_host import ChatHandler

        class FixtureHandler(ChatHandler):
            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def post(path, body, *, bearer=None, origin=None):
            headers = {"Content-Type": "application/json"}
            if origin:
                headers["Origin"] = origin
            if bearer:
                headers["Authorization"] = f"Bearer {bearer}"
            req = Request(f"http://127.0.0.1:{server.server_port}{path}",
                          headers=headers, data=json.dumps(body).encode())
            try:
                response = urlopen(req, timeout=10)
            except HTTPError as err:
                response = err
            with response:
                return response.status, json.load(response)

        def rpc(name, args=None, token=""):
            status, envelope = post("/mcp", {
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": name, "arguments": args or {}},
            }, bearer=token)
            self.assertEqual(status, 200)
            return json.loads(envelope["result"]["content"][0]["text"])

        root = Path(os.environ["CLEVERTREE_LIVE_ROOT"]).parent / "quizgate-fixture"
        root.mkdir()
        def git(*args):
            return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()

        git("init", "-b", "curation/mcp")
        git("config", "user.name", "Fixture reviewer")
        git("config", "user.email", "fixture@example.invalid")
        pack = root / "curricula" / "first-access"
        pack.mkdir(parents=True)
        question = {
            "id": "fixture.1", "type": "math", "spoken": "What is one plus one?",
            "choices": ["2", "3", "4"], "correct": "2",
        }
        source = json.dumps({"items": [question]}).encode()
        (pack / "curriculum.json").write_bytes(source)
        (pack / "manifest.json").write_text(json.dumps({"version": 4, "contentSha256": digest(source).hex()}))
        (pack / "asks.json").write_text(json.dumps({
            "content_sha256": digest(source).hex(), "asks": [{"question_id": "fixture.1", "config_id": "fixture-a"}],
        }))
        git("add", ".")
        git("-c", "commit.gpgsign=false", "commit", "-m", "Synthetic curriculum")
        catalog = {}
        endpoint = mcp_passkeys.ORIGIN + "/mcp"
        for service, scope in service_registry.CURRICULUM_SERVICES.items():
            catalog[service] = {
                "authority": "clevertree-chat", "issuer": endpoint, "endpoint": endpoint,
                "authentication": "passkey-approval", "subject": "service:" + service,
                "audience": "quizgate-curriculum", "repository": "quizgate", "branch": "curation/mcp",
                "scope": scope, "tools": list(service_registry.CURRICULUM_TOOLS[:-1]
                    if service == "curriculum-educator" else service_registry.CURRICULUM_TOOLS), "label": service,
                "allowed_accounts": [service + "-test"], "packs": ["first-access"],
            }
        catalog["curriculum-curator"]["approval_factors"] = ["passkey", "totp"]
        catalog["curriculum-curator"]["allowed_accounts"].append("relay-admin")
        path = root.parent / "quizgate-services.json"
        path.write_text(json.dumps({"schema": "relay.mcp-services.v1", "services": catalog}))
        remote = root.parent / "gitlab-writer-fixture.git"
        subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
        git("remote", "add", "origin", str(remote))
        git("push", "origin", "HEAD:refs/heads/curation/mcp")
        signing_key = root.parent / "fixture-signing-key"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(signing_key)],
                       check=True, capture_output=True)
        signers = root.parent / "allowed-signers"
        signers.write_text("fixture@example.invalid " + signing_key.with_suffix(".pub").read_text())
        git("config", "gpg.format", "ssh")
        git("config", "user.signingkey", str(signing_key))
        git("config", "gpg.ssh.allowedSignersFile", str(signers))

        def pair(service):
            account = service + "-test"
            enrollment = mcp_passkeys.issue_enrollment(account, curriculum_service=service).split("#enroll=")[1]
            authenticator = TestAuthenticator()
            authenticator.id += account.encode()
            options = mcp_passkeys.handle("enroll-options", {"enrollment": enrollment})["options"]
            mcp_passkeys.handle("enroll-complete", {
                "enrollment": enrollment, "credential": authenticator.register(options),
            })
            grant = rpc("mcp_auth_begin", {"service_id": service, "approval_method": "passkey"})
            request = {"challenge_id": grant["challenge_id"]}
            options = mcp_passkeys.handle("approve-options", request)["options"]
            mcp_passkeys.handle("approve-complete", {**request, "credential": authenticator.approve(options)})
            token = rpc("mcp_auth_redeem", {**request, "request_proof": grant["request_proof"]})["access_token"]
            return token, authenticator

        with mock.patch.dict(os.environ, {
            "RELAY_CURRICULUM_GIT_DIR": str(root / ".git"),
            "RELAY_CURRICULUM_REGISTRY_PATH": str(path),
        }), mock.patch.object(curation, "REMOTE_URLS", {str(remote)}):
            profiles = {row["id"]: row for row in rpc("list_mcp_services")["services"]}
            discovery = profiles["curriculum-curator"]
            self.assertEqual(discovery["transport"]["type"], "streamable-http")
            self.assertEqual(discovery["pairing"]["begin"]["expires_in"], 600)
            self.assertEqual(discovery["pairing"]["redeem"]["expires_in"], 14400)
            self.assertNotIn("allowed_accounts", discovery)
            status, response = post("/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
            self.assertEqual(status, 200)
            tools = {row["name"]: row for row in response["result"]["tools"]}
            for name in ("mcp_auth_status", "mcp_auth_redeem"):
                for state in mcp_auth.CHALLENGE_STATES:
                    self.assertIn(state, tools[name]["description"])
                self.assertIn("ready_to_redeem", tools[name]["description"])
            self.assertIn("rotating authenticator code", tools["mcp_auth_begin"]["description"])
            curriculum_requirements = {
                "list_curriculum_questions": {"pack"},
                "get_curriculum_question": {"pack", "question_id"},
                "record_curriculum_decision": {
                    "pack", "question_id", "revision", "request_id", "rationale", "decision", "mode",
                },
                "edit_curriculum_question": {"pack", "question_id", "revision", "request_id", "rationale", "changes"},
            }
            for name, fields in curriculum_requirements.items():
                tool = tools[name]
                self.assertEqual(set(tool["inputSchema"]["required"]), fields)
                self.assertEqual(tool["annotations"]["readOnlyHint"], "revision" not in fields)
                self.assertIn("curriculum_pack_out_of_scope", tool["description"])
                if "revision" in fields:
                    self.assertIn("stale_revision", tool["description"])
            self.assertEqual(tools["list_curriculum_questions"]["inputSchema"]["properties"]["limit"]["maximum"], 100)
            target = {"pack": "first-access", "question_id": "fixture.1"}
            self.assertEqual(rpc("get_curriculum_question", target)["error"], "curriculum_scope_required")
            curator, curator_passkey = pair("curriculum-curator")
            educator, _ = pair("curriculum-educator")
            self.assertFalse(mcp_auth.inbox_cutover())
            self.assertEqual(rpc("get_curriculum_question", {**target, "pack": "basic-math"}, curator)["error"],
                             "curriculum_pack_out_of_scope")
            self.assertEqual(rpc("list_mcp_services", token=curator)["error"], "gateway_audience_required")
            wrong = rpc("mcp_auth_begin", {"service_id": "curriculum-educator", "approval_method": "passkey"})
            wrong_target = {"challenge_id": wrong["challenge_id"]}
            options = mcp_passkeys.handle("approve-options", wrong_target)["options"]
            with self.assertRaisesRegex(mcp_passkeys.PasskeyError, "invalid_credential"):
                mcp_passkeys.handle("approve-complete", {
                    **wrong_target, "credential": curator_passkey.approve(options, count=2),
                })
            enrolled = self.enroll_totp()
            label = "Grokbot QuizGate curator"
            grant = rpc("mcp_auth_begin", {
                "service_id": "curriculum-curator", "approval_method": "passkey",
                "agent_label": "  Grokbot\r\nQuizGate\u202e curator  ",
            })
            self.assertEqual(grant["agent_label"], label)
            self.assertNotIn("request_id", grant)
            self.assertEqual(grant["approval_url"], mcp_passkeys.PAGE_URL + "/" + grant["challenge_id"])
            req = {"challenge_id": grant["challenge_id"]}
            redeem = {**req, "request_proof": grant["request_proof"]}
            options = mcp_passkeys.handle("approve-options", req)
            self.assertTrue(options["totp_available"])
            self.assertTrue(options["totp_rotating_only"])
            self.assertEqual(options["agent_label"], label)
            pending_status = rpc("mcp_auth_status", req)
            self.assertEqual(pending_status["agent_label"], label)
            self.assertFalse(pending_status["ready_to_redeem"])
            self.assertFalse(mcp_passkeys.handle("approve-options", wrong_target)["totp_available"])
            self.assertEqual(rpc("mcp_auth_redeem", redeem)["status"], "awaiting_passkey")
            future = time.time() + 30
            code = mcp_totp.code_at(enrolled["secret"], int(future) // 30)
            factor = {"account": "relay-admin", "code": code}
            self.assertEqual(rpc("mcp_auth_approve_totp", {
                **redeem, **factor,
            })["error"], "approve_on_relay_page")
            with mock.patch("clevertree_chat.mcp_totp.time.time", return_value=future):
                with self.assertRaisesRegex(mcp_passkeys.PasskeyError, "passkey_required"):
                    mcp_passkeys.handle("approve-totp", {**wrong_target, **factor})
                with self.assertRaisesRegex(mcp_passkeys.PasskeyError, "invalid_totp"):
                    mcp_passkeys.handle("approve-totp", {**req, **factor, "code": enrolled["recovery_codes"][0]})
                status, approval = post("/mcp/passkey/approve-totp", {
                    **req, **factor,
                }, origin="https://example.invalid")
                self.assertEqual((status, approval["error"]), (403, "invalid_origin"))
                status, approval = post("/mcp/passkey/approve-totp", {
                    **req, **factor,
                }, origin=mcp_passkeys.ORIGIN)
                self.assertEqual((status, approval["status"]), (200, "passkey_approved"))
                replay = rpc("mcp_auth_begin", {"service_id": "curriculum-curator", "approval_method": "passkey"})
                with self.assertRaisesRegex(mcp_passkeys.PasskeyError, "invalid_totp"):
                    mcp_passkeys.handle("approve-totp", {
                        "challenge_id": replay["challenge_id"], **factor,
                    })
            denied = rpc("mcp_auth_redeem", {**req, "request_proof": "x" * 43})
            self.assertEqual(denied["error"], "invalid_request_proof")
            approved_status = rpc("mcp_auth_status", req)
            self.assertEqual(approved_status["status"], "passkey_approved")
            self.assertTrue(approved_status["ready_to_redeem"])
            self.assertEqual(approved_status["expires_at"], grant["expires_at"])
            self.assertNotIn("request_proof", approved_status)
            session = rpc("mcp_auth_redeem", redeem)
            self.assertEqual(session["status"], "completed")
            self.assertEqual(session["role"], "relay_gateway_writer")
            self.assertEqual(session["expires_in"], 14400)
            self.assertFalse(rpc("mcp_auth_status", req)["ready_to_redeem"])
            self.assertEqual(rpc("mcp_auth_redeem", redeem)["status"], "completed")
            totp_curator = session["access_token"]

            expired_req = {"challenge_id": replay["challenge_id"]}
            expired_options = mcp_passkeys.handle("approve-options", expired_req)["options"]
            mcp_passkeys.handle("approve-complete", {
                **expired_req, "credential": curator_passkey.approve(expired_options, count=3),
            })
            deadline = mcp_auth.get_challenge(replay["challenge_id"])["expires_epoch"]
            with mock.patch("clevertree_chat.mcp_auth.time.time", return_value=deadline + 1):
                expired = rpc("mcp_auth_status", expired_req)
                self.assertEqual(expired["status"], "expired")
                self.assertFalse(expired["ready_to_redeem"])
                rejected = rpc("mcp_auth_redeem", {**expired_req, "request_proof": replay["request_proof"]})
                self.assertEqual((rejected["error"], rejected["status"]), ("invalid_status", "expired"))
                self.assertNotIn("access_token", rejected)
            self.assertEqual(rpc("list_mcp_services", token=totp_curator)["error"], "gateway_audience_required")
            self.assertEqual(rpc("get_curriculum_question", {
                **target, "pack": "basic-math",
            }, totp_curator)["error"], "curriculum_pack_out_of_scope")
            listing = rpc("list_curriculum_questions", {"pack": "first-access"}, totp_curator)
            self.assertEqual(listing["questions"][0]["id"], "fixture.1")
            base = listing["revision"]
            question_result = rpc("get_curriculum_question", target, curator)
            self.assertEqual(question_result["rendered_configurations"][0]["config_id"], "fixture-a")
            approve = {**target, "revision": base, "request_id": "approval-1",
                       "rationale": "Fixture question is correct.", "decision": "approved", "mode": "unlock"}
            self.assertEqual(rpc("record_curriculum_decision", approve, totp_curator)["error"], "educator_scope_required")
            receipt = rpc("record_curriculum_decision", approve, educator)
            self.assertTrue(receipt["ok"], receipt)
            self.assertEqual(git("diff", "--name-only", base, receipt["commit"]), "")
            git("verify-commit", receipt["commit"])
            self.assertEqual(rpc("record_curriculum_decision", approve, educator)["commit"], receipt["commit"])
            self.assertEqual(rpc("get_curriculum_question", target, educator)["review"], {"unlock": "approved"})
            patch = {**target, "revision": base, "request_id": "edit-1",
                     "rationale": "Clarify the example.", "changes": {"spoken": "Add one and one."}}
            self.assertEqual(rpc("edit_curriculum_question", patch, curator)["error"], "stale_revision")
            patch["revision"] = receipt["commit"]
            self.assertEqual(rpc("list_curriculum_questions", {
                "pack": "first-access", "mode": "unlock", "review_status": "approved",
            }, educator)["questions"][0]["id"], "fixture.1")
            invalid = {**patch, "changes": {"correct": "5"}}
            self.assertEqual(rpc("edit_curriculum_question", invalid, curator)["error"], "correct_answer_not_in_choices")
            self.assertEqual(rpc("edit_curriculum_question", patch, educator)["error"], "curriculum_scope_required")
            self.assertEqual(rpc("edit_curriculum_question", {
                **patch, "changes": {"promptMedia": "missing_asset"},
            }, curator)["error"], "prompt_media_not_found")
            edit = rpc("edit_curriculum_question", patch, totp_curator)
            self.assertTrue(edit["ok"], edit)
            self.assertIn("relay-admin", git("show", "-s", "--format=%B", edit["commit"]))
            git("verify-commit", edit["commit"])
            self.assertEqual(git("ls-remote", "origin", "refs/heads/curation/mcp").split()[0], edit["commit"])
            after = rpc("get_curriculum_question", target, educator)
            self.assertEqual(after["review"], {})
            self.assertTrue(after["renderings_need_regeneration"])
            self.assertEqual(git("diff", "--name-only", base, edit["commit"]),
                             "curricula/first-access/curriculum.json")
            self.assertIn("curriculum-educator-test", git("show", "-s", "--format=%B", receipt["commit"]))
            self.assertEqual(rpc("record_curriculum_decision", {
                **approve, "revision": edit["commit"], "request_id": "approval-2",
            }, educator)["error"], "regenerate_rendered_questions_before_approval")
            reverted = rpc("edit_curriculum_question", {
                **patch, "revision": edit["commit"], "request_id": "edit-2",
                "changes": {"spoken": question["spoken"]},
            }, curator)
            self.assertTrue(reverted["ok"], reverted)
            self.assertEqual(rpc("get_curriculum_question", target, educator)["review"], {})
            mcp_totp.issue_enrollment("relay-admin", recovery=True)
            self.assertEqual(rpc("get_curriculum_question", target, totp_curator)["error"], "curriculum_scope_required")
            catalog["curriculum-curator"]["allowed_accounts"] = []
            path.write_text(json.dumps({"schema": "relay.mcp-services.v1", "services": catalog}))
            self.assertEqual(rpc("get_curriculum_question", target, curator)["error"], "curriculum_scope_required")

    def test_gateway_grant_has_one_repo_tool_actor_and_immutable_policy(self):
        profile = {
            "authority": "relay-gateway", "issuer": mcp_passkeys.ORIGIN + "/mcp",
            "authentication": "passkey-approval", "subject": "service:music-ratings",
            "endpoint": "https://pub1.relaygateway.net/api/mcp/clevos-music-taste",
            "audience": "clevos-music-taste", "branch": "main", "label": "Music ratings",
            "scope": "music.ratings.write", "tools": ["batch_feedback"],
        }
        path = Path(os.environ["CLEVERTREE_LIVE_ROOT"]) / "mcp-services.json"
        path.parent.mkdir(parents=True)
        catalog = {"schema": "relay.mcp-services.v1", "services": {"music-ratings": profile}}
        path.write_text(json.dumps(catalog))
        with mock.patch.dict(os.environ, {"RELAY_MCP_REGISTRY_PATH": str(path), "RELAY_GATEWAY_GRANT_KEY": "fixture"}):
            authenticator = self.enroll()
            grant = self.rpc("mcp_auth_begin", {"service_id": "music-ratings", "approval_method": "passkey"})
            request = {"challenge_id": grant["challenge_id"]}
            options = mcp_passkeys.handle("approve-options", request)["options"]
            mcp_passkeys.handle("approve-complete", {**request, "credential": authenticator.approve(options)})
            token = self.rpc("mcp_auth_redeem", {**request, "request_proof": grant["request_proof"]})["access_token"]
            self.assertEqual(mcp_auth.gateway_grant(token, "clevos-music-taste"), {
                "active": True, "account": "relay-admin", "repo": "clevos-music-taste", "branch": "main",
                "tool": "batch_feedback", "scope": "music.ratings.write",
            })
            self.assertFalse(mcp_auth.gateway_grant(token, "clevos-music")["active"])
            self.assertEqual(self.rpc("list_mcp_services", token=token)["error"], "gateway_audience_required")
            profile.update(branch="other")
            path.write_text(json.dumps(catalog))
            self.assertFalse(mcp_auth.gateway_grant(token, "clevos-music-taste")["active"])

    def test_radio_code_issues_only_the_owner_georgia_grant_and_revokes(self):
        from clevertree_chat import mcp_totp, service_registry

        self.admins.add("clevertree")
        service = service_registry.RADIO_SERVICE
        profile = {
            "authority": "relay-radio", "issuer": mcp_passkeys.ORIGIN + "/mcp",
            "authentication": "passkey-approval", "approval_factors": ["passkey", "totp"],
            "subject": "service:" + service, "endpoint": "https://pub1.relaygateway.net/radio/source.mp3",
            "audience": "georgia", "station": "georgia", "branch": "main", "label": "Georgia Radio",
            "scope": "radio.station.publish", "tools": ["publish_radio_source"],
            "allowed_accounts": ["clevertree"],
        }
        path = Path(os.environ["CLEVERTREE_LIVE_ROOT"]) / "mcp-services.json"
        path.parent.mkdir(parents=True)
        registry = {"schema": "relay.mcp-services.v1", "services": {service: profile}}
        path.write_text(json.dumps(registry))
        with mock.patch.dict(os.environ, {"RELAY_MCP_REGISTRY_PATH": str(path), "RELAY_RADIO_GRANT_KEY": "fixture"}):
            owner = self.enroll_totp("clevertree")
            other = self.enroll_totp()
            grant = self.rpc("mcp_auth_begin", {"service_id": service, "approval_method": "passkey"})
            request = {"challenge_id": grant["challenge_id"]}
            self.assertTrue(mcp_passkeys.handle("approve-options", request)["totp_available"])
            later = time.time() + 30
            with mock.patch("clevertree_chat.mcp_totp.time.time", return_value=later):
                with self.assertRaisesRegex(mcp_passkeys.PasskeyError, "invalid_totp"):
                    mcp_passkeys.handle("approve-totp", {
                        **request, "account": "relay-admin",
                        "code": mcp_totp.code_at(other["secret"], int(later) // 30),
                    })
                mcp_passkeys.handle("approve-totp", {
                    **request, "account": "clevertree",
                    "code": mcp_totp.code_at(owner["secret"], int(later) // 30),
                })
            token = self.rpc("mcp_auth_redeem", {**request, "request_proof": grant["request_proof"]})["access_token"]
            self.assertEqual(mcp_auth.gateway_grant(token, "georgia", authority="relay-radio"), {
                "active": True, "account": "clevertree", "repo": "georgia", "branch": "main",
                "tool": "publish_radio_source", "scope": "radio.station.publish",
            })
            self.assertFalse(mcp_auth.gateway_grant(token, "georgia")["active"])
            self.assertFalse(mcp_auth.gateway_grant(token, "video-game", authority="relay-radio")["active"])
            profile["allowed_accounts"] = ["relay-admin"]
            path.write_text(json.dumps(registry))
            self.assertFalse(mcp_auth.gateway_grant(token, "georgia", authority="relay-radio")["active"])

    def test_music_import_requires_the_catalog_admin_and_dies_when_policy_changes(self):
        profile = {
            "authority": "relay-gateway", "issuer": mcp_passkeys.ORIGIN + "/mcp",
            "authentication": "passkey-approval", "subject": "service:music-import",
            "endpoint": "https://pub1.relaygateway.net/api/mcp/clevos-music",
            "audience": "clevos-music", "branch": "main", "label": "Import into Clevertree Music",
            "scope": "music.import.write", "allowed_accounts": ["clevertree"],
            "tools": ["music_import_sources", "music_import_prepare", "music_import_batch", "music_import_status"],
        }
        path = Path(os.environ["CLEVERTREE_LIVE_ROOT"]) / "mcp-services.json"
        path.parent.mkdir(parents=True)
        catalog = {"schema": "relay.mcp-services.v1", "services": {"music-import": profile}}
        path.write_text(json.dumps(catalog))
        with mock.patch.dict(os.environ, {"RELAY_MCP_REGISTRY_PATH": str(path), "RELAY_GATEWAY_GRANT_KEY": "fixture"}):
            self.admins.add("clevertree")
            wrong_admin = self.enroll()
            authorized_admin = self.enroll("clevertree")
            grant = self.rpc("mcp_auth_begin", {"service_id": "music-import", "approval_method": "passkey"})
            request = {"challenge_id": grant["challenge_id"]}
            options = mcp_passkeys.handle("approve-options", request)["options"]
            with self.assertRaisesRegex(mcp_passkeys.PasskeyError, "account_not_allowed"):
                mcp_passkeys.handle("approve-complete", {**request, "credential": wrong_admin.approve(options)})
            mcp_passkeys.handle("approve-complete", {**request, "credential": authorized_admin.approve(options)})
            token = self.rpc("mcp_auth_redeem", {**request, "request_proof": grant["request_proof"]})["access_token"]
            access = mcp_auth.gateway_grant(token, "clevos-music")
            self.assertEqual(access["account"], "clevertree")
            self.assertEqual(access["tools"], profile["tools"])
            self.assertFalse(mcp_auth.gateway_grant(token, "clevos-music-taste")["active"])
            profile["allowed_accounts"] = []
            path.write_text(json.dumps(catalog))
            self.assertFalse(mcp_auth.gateway_grant(token, "clevos-music")["active"])

    def test_myproblem_grant_has_its_own_consumer_and_tool(self):
        profile = {
            "authority": "myproblem-intake", "issuer": mcp_passkeys.ORIGIN + "/mcp",
            "authentication": "passkey-approval", "subject": "service:myproblem-ticket-write",
            "endpoint": "https://intake.myproblem.app/mcp", "audience": "myproblem-intake",
            "repository": "myproblem-tickets", "label": "MyProblem draft ticket writer",
            "scope": "myproblem.tickets.write", "tools": ["create_draft_ticket"],
        }
        path = Path(os.environ["CLEVERTREE_LIVE_ROOT"]) / "mcp-services.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"schema": "relay.mcp-services.v1", "services": {"myproblem-ticket-write": profile}}))
        with mock.patch.dict(os.environ, {"RELAY_MCP_REGISTRY_PATH": str(path), "RELAY_MYPROBLEM_GRANT_KEY": "fixture"}):
            auth = self.enroll()
            grant = self.rpc("mcp_auth_begin", {"service_id": "myproblem-ticket-write", "approval_method": "passkey"})
            request = {"challenge_id": grant["challenge_id"]}
            opts = mcp_passkeys.handle("approve-options", request)["options"]
            mcp_passkeys.handle("approve-complete", {**request, "credential": auth.approve(opts)})
            token = self.rpc("mcp_auth_redeem", {**request, "request_proof": grant["request_proof"]})["access_token"]
            self.assertFalse(mcp_auth.gateway_grant(token, "myproblem-intake")["active"])
            self.assertFalse(mcp_auth.gateway_grant(token, "clevos-music", authority="myproblem-intake")["active"])
            self.assertEqual(mcp_auth.gateway_grant(token, "myproblem-intake", authority="myproblem-intake"), {
                "active": True, "account": "relay-admin", "repo": "myproblem-intake",
                "branch": None, "tool": "create_draft_ticket", "scope": "myproblem.tickets.write",
            })

    def test_personal_mail_pages_by_delivery_time_and_only_counts_authorized_items(self):
        from datetime import datetime, timedelta, timezone

        root = Path(os.environ["CLEVERTREE_LIVE_ROOT"]) / "page-mail"
        for folder in ("new", "cur"):
            (root / folder).mkdir(parents=True)
        now = datetime.now(timezone.utc).replace(microsecond=0)
        samples = [
            ("new", "older", "ari@example.org", now - timedelta(hours=3)),
            ("new", "spoof", "someone@example.org", now),
            ("cur", "same-a", "ari@example.org", now - timedelta(hours=1)),
            ("new", "same-b", "ari@example.org", now - timedelta(hours=1)),
            ("cur", "newest", "ari@example.org", now - timedelta(minutes=20)),
        ]
        for folder, id, recipient, timestamp in samples:
            path = root / folder / id
            path.write_text(f"Delivered-To: {recipient}\nTo: ari@example.org\nSubject: {id}\n\nBody")
            ns = int(timestamp.timestamp()) * 1_000_000_000
            os.utime(path, ns=(ns, ns))
        with mock.patch.dict(os.environ, {
            "CLEVERTREE_PERSONAL_MAILDIR": str(root),
            "CLEVERTREE_PERSONAL_MAIL_ADDRESSES": "ari@example.org",
        }):
            authenticator = self.enroll()
            grant = self.rpc("mcp_auth_begin", {"service_id": "grokbot-mailbox", "approval_method": "passkey"})
            req = {"challenge_id": grant["challenge_id"]}
            options = mcp_passkeys.handle("approve-options", req)["options"]
            mcp_passkeys.handle("approve-complete", {**req, "credential": authenticator.approve(options)})
            token = self.rpc("mcp_auth_redeem", {**req, "request_proof": grant["request_proof"]})["access_token"]
            after = (now - timedelta(hours=2)).isoformat()
            first = self.rpc("inbox_mail_list", {"limit": 2, "received_after": after}, token)
            self.assertEqual([row["id"] for row in first["messages"]], ["newest", "same-b"])
            self.assertEqual(first["messages"][0]["received_at"], (now - timedelta(minutes=20)).isoformat().replace("+00:00", "Z"))
            params = {"cursor": first["next_cursor"], "received_after": after}
            second = self.rpc("inbox_mail_list", params, token)
            self.assertEqual([row["id"] for row in second["messages"]], ["same-a"])
            self.assertIsNone(second["next_cursor"])
            self.assertEqual(self.rpc("inbox_mail_list", {"cursor": params["cursor"]}, token)["error"], "invalid_cursor")
            self.assertEqual(self.rpc("inbox_mail_list", {"cursor": "bad_base64"}, token)["error"], "invalid_cursor")
            self.assertEqual(self.rpc("inbox_mail_list", {"limit": True}, token)["error"], "invalid_limit")
            self.assertEqual(self.rpc("inbox_mail_list", {"received_after": "yesterday"}, token)["error"], "invalid_received_after")

    def enroll_totp(self, account="relay-admin"):
        from clevertree_chat import mcp_totp

        link = mcp_totp.issue_enrollment(account)
        self.assertTrue(link.startswith(mcp_passkeys.PAGE_URL + "#totp="))
        fields = {"enrollment": link.split("#totp=", 1)[1]}
        options = mcp_passkeys.handle("totp-enroll-options", fields)
        code = mcp_totp.code_at(options["secret"], int(time.time()) // 30)
        self.assertEqual(mcp_passkeys.handle("totp-enroll-complete", {**fields, "code": code})["account"], account)
        with self.assertRaisesRegex(mcp_passkeys.PasskeyError, "invalid_enrollment"):
            mcp_passkeys.handle("totp-enroll-options", fields)
        return options

    def test_totp_matches_rfc6238_sha1_vector(self):
        from clevertree_chat import mcp_totp

        secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
        self.assertEqual(mcp_totp.code_at(secret, 59 // 30), "287082")

    def test_authenticator_code_approves_inbox_and_cannot_be_replayed(self):
        from clevertree_chat import mcp_totp

        enrolled = self.enroll_totp()
        self.enroll()
        grant = self.begin()
        request = {"challenge_id": grant["challenge_id"]}
        details = mcp_passkeys.handle("approve-options", request)
        self.assertTrue(details["totp_available"])
        with self.assertRaisesRegex(mcp_passkeys.PasskeyError, "invalid_totp"):
            mcp_passkeys.handle("approve-totp", {**request, "account": "relay-admin", "code": "000000"})
        later = time.time() + 30
        code = mcp_totp.code_at(enrolled["secret"], int(later) // 30)
        with mock.patch("clevertree_chat.mcp_totp.time.time", return_value=later):
            self.assertEqual(mcp_passkeys.handle("approve-totp", {
                **request, "account": "relay-admin", "code": code,
            })["status"], "passkey_approved")
        token = self.rpc("mcp_auth_redeem", {**request, "request_proof": grant["request_proof"]})["access_token"]
        self.assertEqual(self.rpc("inbox_triage_list", token=token)["messages"][0]["id"], "sample")
        again = self.begin()
        with mock.patch("clevertree_chat.mcp_totp.time.time", return_value=later):
            with self.assertRaisesRegex(mcp_passkeys.PasskeyError, "invalid_totp"):
                mcp_passkeys.handle("approve-totp", {
                    "challenge_id": again["challenge_id"], "account": "relay-admin", "code": code,
                })

    def test_wrong_codes_count_against_the_account_across_requests(self):
        from clevertree_chat import mcp_totp

        enrolled = self.enroll_totp()
        base = time.time() + 30

        def attempt(at, code=None):
            with mock.patch("clevertree_chat.mcp_totp.time.time", return_value=at):
                request = {"challenge_id": self.begin()["challenge_id"], "account": "relay-admin"}
                code = code or mcp_totp.code_at(enrolled["secret"], int(at) // 30)
                return mcp_passkeys.handle("approve-totp", {**request, "code": code})

        with mock.patch.object(mcp_auth, "BEGIN_RATE_MAX", 1000):
            for _ in range(5):
                with self.assertRaisesRegex(mcp_passkeys.PasskeyError, "invalid_totp"):
                    attempt(base, "wrong")
            for code in (None, enrolled["recovery_codes"][0]):
                with self.assertRaisesRegex(mcp_passkeys.PasskeyError, "rate_limited"):
                    attempt(base, code)
            for window in range(1, 4):
                for _ in range(5):
                    with self.assertRaisesRegex(mcp_passkeys.PasskeyError, "invalid_totp"):
                        attempt(base + window * 900, "wrong")
            with self.assertRaisesRegex(mcp_passkeys.PasskeyError, "rate_limited"):
                attempt(base + 4 * 900)
            self.assertEqual(attempt(base + 86400 + 900)["status"], "passkey_approved")

    def test_recovery_code_approves_once_and_totp_recovery_revokes_the_session(self):
        from clevertree_chat import mcp_totp

        enrolled = self.enroll_totp()
        grant = self.begin()
        request = {"challenge_id": grant["challenge_id"]}
        recovery = enrolled["recovery_codes"][0]
        mcp_passkeys.handle("approve-totp", {**request, "account": "relay-admin", "code": recovery})
        token = self.rpc("mcp_auth_redeem", {**request, "request_proof": grant["request_proof"]})["access_token"]
        self.assertTrue(self.rpc("inbox_triage_list", token=token)["ok"])
        again = self.begin()
        with self.assertRaisesRegex(mcp_passkeys.PasskeyError, "invalid_totp"):
            mcp_passkeys.handle("approve-totp", {
                "challenge_id": again["challenge_id"], "account": "relay-admin", "code": recovery,
            })
        mcp_totp.issue_enrollment("relay-admin", recovery=True)
        self.assertIsNone(mcp_auth.resolve_session_token(token))

    def test_in_app_authenticator_requires_the_requester_proof(self):
        from clevertree_chat import mcp_totp

        enrolled = self.enroll_totp()
        grant = self.begin()
        later = time.time() + 30
        request = {
            "challenge_id": grant["challenge_id"],
            "account": "relay-admin",
            "code": mcp_totp.code_at(enrolled["secret"], int(later) // 30),
        }
        denied = self.rpc("mcp_auth_approve_totp", {**request, "request_proof": "x" * 43})
        self.assertEqual(denied["error"], "invalid_request_proof")
        self.assertEqual(self.rpc("mcp_auth_status", {"challenge_id": grant["challenge_id"]})["status"], "awaiting_passkey")
        with mock.patch("clevertree_chat.mcp_totp.time.time", return_value=later):
            approved = self.rpc("mcp_auth_approve_totp", {**request, "request_proof": grant["request_proof"]})
        self.assertEqual(approved["status"], "passkey_approved")
        self.assertNotIn("secret", approved)
        self.assertNotIn("code", approved)
        token = self.rpc("mcp_auth_redeem", {
            "challenge_id": grant["challenge_id"], "request_proof": grant["request_proof"],
        })["access_token"]
        self.assertEqual(self.rpc("inbox_triage_list", token=token)["messages"][0]["id"], "sample")
        rejected = self.begin()
        wrong = self.rpc("mcp_auth_approve_totp", {
            "challenge_id": rejected["challenge_id"],
            "request_proof": rejected["request_proof"],
            "account": "relay-admin",
            "code": "000000",
        })
        self.assertEqual(wrong["error"], "invalid_totp")

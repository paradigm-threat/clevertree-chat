import os
import socket
import tempfile
import unittest
from email.message import EmailMessage
from pathlib import Path
from unittest.mock import patch

from clevertree_chat import inbox_asset, inbox_mailbox, mcp_acl


class InboxReaderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "new").mkdir()
        (root / "cur").mkdir()
        env = patch.dict(os.environ, {
            "CLEVERTREE_LIVE_ROOT": str(root / "relay-state"),
            "CLEVERTREE_PERSONAL_MAILDIR": str(root),
            "CLEVERTREE_PERSONAL_MAIL_ADDRESSES": "reader@example.test",
        })
        env.start()
        self.addCleanup(env.stop)
        self.root = root
        self.url = "https://media.example.test/image.png"
        self.html = f'<p>HTML body<img src="{self.url}"></p>'
        self.write_message("multipart", text="Text body")
        self.write_message("html-only")
        self.write_message("other", recipient="other@example.test")
        self.service = "clevertree-inbox"
        self.principal = self.principal_for(self.service)

    def write_message(self, id, *, text=None, recipient="reader@example.test"):
        message = EmailMessage()
        message["Delivered-To"] = recipient
        message["Subject"] = "Fixture"
        if text:
            message.set_content(text)
            message.add_alternative(self.html, subtype="html")
        else:
            message.set_content(self.html, subtype="html")
        (self.root / "new" / id).write_bytes(message.as_bytes())

    def principal_for(self, service):
        return {
            "service_id": service, "subject": f"service:{service}",
            "role": "inbox_mail_reader", "authenticated": True, "auth_via": "mailbox_service",
            "mailbox_revision": inbox_mailbox.scoped_revision(service, inbox_mailbox.scoped_assignment(service)),
        }

    def test_html_is_optional_and_preserves_text_and_unread(self):
        plain = inbox_mailbox.preview(id="multipart", principal=self.principal)["message"]
        self.assertEqual(plain["body"].strip(), "Text body")
        self.assertNotIn("html", plain)
        for id in ("multipart", "html-only"):
            rich = inbox_mailbox.preview(id=id, include_html=True, principal=self.principal)["message"]
            self.assertEqual(rich["html"].strip(), self.html)
            self.assertTrue(rich["unread"])
        bot = self.principal_for("grokbot-mailbox")
        bot_preview = inbox_mailbox.preview(id="multipart", include_html=True, principal=bot)["message"]
        self.assertNotIn("html", bot_preview)

    def test_asset_requires_the_right_mailbox_and_a_referenced_url(self):
        with patch.object(inbox_asset, "fetch", return_value={"ok": True}) as fetch:
            for args in (
                {"id": "other", "url": self.url},
                {"id": "multipart", "url": self.url + "?unreferenced"},
            ):
                self.assertFalse(inbox_mailbox.preview_asset(kind="image", principal=self.principal, **args)["ok"])
            fetch.assert_not_called()
            self.assertTrue(inbox_mailbox.preview_asset(
                id="multipart", url=self.url, kind="image", principal=self.principal,
            )["ok"])
            fetch.assert_called_once_with(self.url, "image")
        self.assertFalse(mcp_acl.authorize_tool(
            "inbox_mail_asset", self.principal_for("grokbot-mailbox"), repo="fixture",
        )["ok"])

    def test_proxy_rejects_private_and_mixed_dns_answers_before_connecting(self):
        public = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))
        for forbidden in ("127.0.0.1", "169.254.169.254", "10.0.0.1", "224.0.0.5"):
            private = (socket.AF_INET, socket.SOCK_STREAM, 6, "", (forbidden, 443))
            with patch.object(inbox_asset.socket, "getaddrinfo", return_value=[public, private]), \
                    patch.object(inbox_asset.socket, "create_connection") as connect:
                self.assertFalse(inbox_asset.fetch(self.url, "image")["ok"])
                connect.assert_not_called()

    def test_proxy_blocks_redirects_and_non_display_mime_types(self):
        with patch.object(inbox_asset, "_PublicHTTPSConnection") as connect:
            response = connect.return_value.getresponse.return_value
            for status, mime in ((302, "image/png"), (200, "text/html"), (200, "image/svg+xml")):
                response.status = status
                response.headers.get_content_type.return_value = mime
                self.assertFalse(inbox_asset.fetch(self.url, "image")["ok"])
            response.read.assert_not_called()


    def test_mark_read_moves_only_the_authorized_message_and_is_retryable(self):
        source = self.root / "new" / "multipart"
        original = source.read_bytes()
        self.assertEqual(inbox_mailbox.mark_read(id="multipart", principal=self.principal)["error"],
                         "mail_mark_read_approval_required")
        with_permission = {**self.principal, "mail_mark_read": True}
        self.assertFalse(mcp_acl.authorize_tool("inbox_mail_mark_read", self.principal, repo="fixture")["ok"])
        self.assertTrue(mcp_acl.authorize_tool("inbox_mail_mark_read", with_permission, repo="fixture")["ok"])
        bot = {**self.principal_for("grokbot-mailbox"), "mail_mark_read": True}
        self.assertFalse(mcp_acl.authorize_tool("inbox_mail_mark_read", bot, repo="fixture")["ok"])
        self.assertEqual(inbox_mailbox.mark_read(id="other", principal=with_permission)["error"], "not_found")
        self.assertEqual(inbox_mailbox.mark_read(id="../multipart", principal=with_permission)["error"], "not_found")

        with patch.object(inbox_mailbox, "_move_if_absent", side_effect=FileExistsError):
            result = inbox_mailbox.mark_read(id="multipart", principal=with_permission)
            self.assertEqual(result["error"], "mail_mark_read_conflict")
        self.assertEqual(source.read_bytes(), original)

        result = inbox_mailbox.mark_read(id="multipart", principal=with_permission)
        self.assertEqual(result, {"ok": True, "id": "multipart:2,S", "unread": False})
        destination = self.root / "cur" / result["id"]
        self.assertEqual(destination.read_bytes(), original)
        self.assertFalse(source.exists())
        self.assertTrue((self.root / "new" / "other").exists())
        self.assertEqual(inbox_mailbox.mark_read(id="multipart", principal=with_permission), result)
        self.assertEqual(inbox_mailbox.mark_read(id=result["id"], principal=with_permission), result)
        self.assertFalse(inbox_mailbox.preview(id=result["id"], principal=with_permission)["message"]["unread"])


    def test_unread_toggle_keeps_other_flags_and_requires_its_own_permission(self):
        original = (self.root / "new" / "multipart").read_bytes()
        seen = self.root / "cur" / "multipart:2,RS"
        (self.root / "new" / "multipart").rename(seen)
        read_only = {**self.principal, "mail_mark_read": True}
        self.assertFalse(mcp_acl.authorize_tool("inbox_mail_mark_unread", read_only, repo="fixture")["ok"])
        self.assertEqual(inbox_mailbox.mark_unread(id=seen.name, principal=read_only)["error"],
                         "mail_mark_read_approval_required")
        approved = {**read_only, "mail_mark_unread": True}
        self.assertTrue(mcp_acl.authorize_tool("inbox_mail_mark_unread", approved, repo="fixture")["ok"])
        unmarked = inbox_mailbox.mark_unread(id=seen.name, principal=approved)
        self.assertEqual(unmarked, {"ok": True, "id": "multipart:2,R", "unread": True})
        self.assertEqual(inbox_mailbox.mark_unread(id=seen.name, principal=approved), unmarked)
        self.assertTrue(inbox_mailbox.preview(id=unmarked["id"], principal=approved)["message"]["unread"])
        remade = inbox_mailbox.mark_read(id=unmarked["id"], principal=approved)
        self.assertEqual(remade, {"ok": True, "id": seen.name, "unread": False})
        self.assertEqual(seen.read_bytes(), original)

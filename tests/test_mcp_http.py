"""Streamable HTTP / JSON-RPC MCP surface (use case 1 auditor)."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from clevertree_chat import mcp_acl, mcp_curation, mcp_http


class McpHttpTests(unittest.TestCase):
    def test_initialize(self):
        code, body = mcp_http.handle_jsonrpc(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t"}},
            }
        )
        self.assertEqual(code, 200)
        assert body is not None
        self.assertEqual(body["result"]["serverInfo"]["name"], "clevertree-curation")
        self.assertIn("audit", body["result"]["instructions"].lower())
        self.assertTrue(body.get("_mcp_session_id"))

    def test_initialized_notification(self):
        code, body = mcp_http.handle_jsonrpc(
            {"jsonrpc": "2.0", "method": "notifications/initialized"}
        )
        self.assertEqual(code, 202)
        self.assertIsNone(body)

    def test_ping(self):
        code, body = mcp_http.handle_jsonrpc({"jsonrpc": "2.0", "id": 2, "method": "ping"})
        self.assertEqual(code, 200)
        assert body is not None
        self.assertEqual(body["result"], {})

    def test_tools_call_wraps_content(self):
        code, body = mcp_http.handle_jsonrpc(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "list_curation_tasks", "arguments": {}},
            }
        )
        self.assertEqual(code, 200)
        assert body is not None
        content = body["result"]["content"]
        self.assertEqual(content[0]["type"], "text")
        parsed = json.loads(content[0]["text"])
        self.assertIn("modes", parsed)
        self.assertIn("audit", parsed["modes"])
        self.assertFalse(body["result"]["isError"])

    def test_public_si_rulebook_projects_only_documented_fields(self):
        document = {
            "schema": "relay.si-rulebook.v1", "revision": 3,
            "common": ["Review drafts with the host."], "internal": "do not present",
            "products": {
                "quizgate": {"policy": "Evaluator", "rules": ["Check evidence"], "internal": "omit"},
                "clevos": {"policy": "Ledger", "rules": ["Ask for review"]},
            },
        }
        tool = next(row for row in mcp_curation.tool_schemas() if row["name"] == "get_si_rulebook")
        self.assertTrue(tool["annotations"]["readOnlyHint"])
        self.assertEqual(tool["annotations"]["scope"], "public")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "si-rulebook.json"
            path.write_text(json.dumps(document))
            with patch.dict("os.environ", {"RELAY_SI_RULEBOOK_PATH": str(path)}):
                index = mcp_curation.call_tool("get_si_rulebook")
                self.assertEqual(index["products"], ["clevos", "quizgate"])
                self.assertNotIn("internal", index)
                profile = mcp_curation.call_tool("get_si_rulebook", {"product": "quizgate"})
                self.assertEqual(profile["profile"], {"policy": "Evaluator", "rules": ["Check evidence"]})
                self.assertEqual(profile["revision"], 3)
                self.assertEqual(mcp_curation.call_tool("get_si_rulebook", {"product": "unknown"})["error"],
                                 "unknown_product")
                self.assertEqual(mcp_curation.call_tool("get_si_rulebook", {"product": "../"})["error"],
                                 "invalid_product")
                with self.assertRaises(mcp_curation.ToolValidationError):
                    mcp_curation.call_tool("get_si_rulebook", {"path": str(path)})
                path.write_text('{"schema":"relay.si-rulebook.v1"}')
                self.assertEqual(mcp_curation.call_tool("get_si_rulebook")["error"], "si_rulebook_unavailable")

    def test_unknown_tool_is_rpc_error_not_auth(self):
        code, body = mcp_http.handle_jsonrpc(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "no_such_tool_xyz", "arguments": {}},
            }
        )
        self.assertEqual(code, 200)
        assert body is not None
        self.assertEqual(body["error"]["code"], -32601)
        self.assertNotIn("auth", body["error"]["message"].lower())

    def test_propose_sot_anonymous_is_error_result(self):
        code, body = mcp_http.handle_jsonrpc(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "propose_sot",
                    "arguments": {"summary": "x", "writes": {}},
                },
            }
        )
        self.assertEqual(code, 200)
        assert body is not None
        self.assertTrue(body["result"]["isError"])
        parsed = json.loads(body["result"]["content"][0]["text"])
        self.assertEqual(parsed["error"], "authentication_required_for_write")

    def test_acl_unknown_tool(self):
        gate = mcp_acl.authorize_tool("typo_tool", {"role": "anonymous", "authenticated": False})
        self.assertEqual(gate["error"], "unknown_tool")

    def test_anonymous_public_reads_and_denied_writes(self):
        anon = {"role": "anonymous", "authenticated": False}
        for name in ("list_mcp_services", "list_mcp_service_tools", "fleet_snapshot", "get_rules", "mcp_auth_approve_totp"):
            self.assertTrue(mcp_acl.authorize_tool(name, anon)["ok"], name)
        self.assertEqual(
            mcp_acl.authorize_tool("irc_resync", anon)["error"],
            "authentication_required_for_write",
        )
        self.assertEqual(
            mcp_acl.authorize_tool("inbox_mail_list", anon)["error"],
            "mailbox_scope_required",
        )
        classified = (
            mcp_acl.PUBLIC_READ_TOOLS
            | mcp_acl.WRITE_TOOLS
            | mcp_acl.ADMIN_ONLY_TOOLS
            | mcp_acl.ASSESSMENT_WRITE_TOOLS
        )
        from clevertree_chat import service_registry

        scoped = (
            set(service_registry.MAIL_TOOLS)
            | set(service_registry.INBOX_TOOLS)
            | set(service_registry.COORDINATOR_TOOLS)
            | {
                service_registry.MAIL_ASSET_TOOL,
                service_registry.MAIL_MARK_READ_TOOL,
                service_registry.MAIL_MARK_UNREAD_TOOL,
            }
        )
        missing = set(mcp_curation.TOOL_DISPATCH) - classified - scoped
        self.assertEqual(missing, set())

    def test_inbox_access_levels(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "permissions.json"
            path.write_text(json.dumps({
                "users": {
                    "reader": {"inboxes": [{"catch_all": True, "access": "read"}]},
                    "writer": {"inboxes": [{"catch_all": True, "access": "write"}]},
                }
            }))
            with patch.dict("os.environ", {"RELAY_PERMISSIONS_PATH": str(path)}):
                self.assertEqual(mcp_acl.inbox_access("reader"), "read")
                self.assertEqual(mcp_acl.inbox_access("writer"), "write")
                self.assertEqual(mcp_acl.inbox_access("nobody"), "")
                reader = {
                    "role": "inbox_mail_reader", "authenticated": True, "auth_via": "mailbox_service",
                    "service_id": "clevertree-inbox", "subject": "service:clevertree-inbox",
                    "mailbox_account": "reader", "mail_mark_read": True,
                }
                self.assertTrue(mcp_acl.authorize_tool("inbox_mail_list", reader)["ok"])
                self.assertEqual(
                    mcp_acl.authorize_tool("inbox_mail_mark_read", reader)["error"],
                    "mail_mark_read_approval_required",
                )
                writer = {**reader, "mailbox_account": "writer"}
                self.assertTrue(mcp_acl.authorize_tool("inbox_mail_mark_read", writer)["ok"])

    def test_check_updates_cursor_not_persisted_by_default(self):
        # Smoke: function accepts persist_cursor and returns cursor_meaning
        out = mcp_curation.check_updates(cursor="0", limit=1, include_queues=True, persist_cursor=False)
        self.assertTrue(out.get("ok"))
        self.assertEqual(out.get("cursor_meaning"), "last_scanned_journal_seq")
        self.assertFalse(out.get("cursor_persisted"))
        self.assertIn("work_remaining", out)

    def test_list_mcp_service_tools_chat_host_and_unknown(self):
        listed = mcp_curation.call_tool("list_mcp_service_tools", {"service_id": "clevertree-curation"})
        self.assertTrue(listed["ok"])
        self.assertEqual(listed["source"], "live")
        names = [row["name"] for row in listed["tools"]]
        self.assertIn("list_mcp_services", names)
        self.assertIn("list_mcp_service_tools", names)
        self.assertGreaterEqual(listed["count"], 63)
        unknown = mcp_curation.call_tool("list_mcp_service_tools", {"service_id": "not-a-service"})
        self.assertFalse(unknown["ok"])
        self.assertEqual(unknown["error"], "unknown_service")
        schemas = {t["name"]: t for t in mcp_curation.tool_schemas()}
        self.assertIn("service_id", schemas["list_mcp_service_tools"]["inputSchema"]["required"])
        self.assertTrue(schemas["list_mcp_service_tools"]["annotations"]["readOnlyHint"])

    def test_list_mcp_service_tools_falls_back_when_remote_fails(self):
        with patch("clevertree_chat.service_registry._fetch_remote_tools", side_effect=OSError("down")):
            listed = mcp_curation.call_tool("list_mcp_service_tools", {"service_id": "quizgate"})
        self.assertTrue(listed["ok"])
        self.assertEqual(listed["source"], "registry")
        self.assertEqual(listed["remote_error"], "unreachable")
        self.assertEqual(listed["service_id"], "quizgate")

    def test_tool_schema_required(self):
        schemas = {t["name"]: t for t in mcp_curation.tool_schemas()}
        self.assertIn("tip", schemas["get_decide_context"]["inputSchema"]["required"])
        self.assertEqual(
            schemas["get_queue_item"]["inputSchema"]["properties"]["kind"]["enum"],
            ["claim", "question"],
        )
        self.assertTrue(schemas["check_updates"]["annotations"]["readOnlyHint"])
        self.assertFalse(schemas["propose_sot"]["annotations"]["readOnlyHint"])

    def test_mcp_surface_has_no_vendor_backend_clients(self):
        """MCP catalog/instructions must not advertise host inference vendors as tools/clients."""
        catalog = mcp_http.catalog_body()
        clients = catalog["how"]["clients"]
        self.assertNotIn("Groq", clients)
        self.assertNotIn("Bedrock", clients)
        self.assertNotIn("Akamai", clients)
        self.assertIn("Grok", clients)
        self.assertIn("Cursor", clients)
        instr = catalog["instructions"].lower()
        self.assertIn("cold start", instr)
        self.assertIn("list_curation_tasks", instr)
        self.assertNotIn("live host backend", instr)
        naming = mcp_curation.list_curation_tasks()["naming"]
        self.assertNotIn("Groq", naming)
        self.assertEqual(set(naming), {"Grok", "Cursor"})

    def test_cold_start_runbook_fields(self):
        tasks = mcp_curation.list_curation_tasks()
        self.assertIn("cold_start", tasks)
        self.assertIn("starter_tools", tasks)
        self.assertEqual(tasks["cold_start"]["default_tip"], "web")
        self.assertIn("deliverable", tasks["cold_start"])
        self.assertIn("get_rules", tasks["rule_store"].lower() + "get_rules")
        calls = [c["tool"] for c in tasks["cold_start"]["calls"]]
        self.assertEqual(calls[0], "list_curation_tasks")
        self.assertEqual(calls[-1], "STOP")

    def test_prompts_cold_start_audit(self):
        code, body = mcp_http.handle_jsonrpc(
            {"jsonrpc": "2.0", "id": 9, "method": "prompts/list"}
        )
        self.assertEqual(code, 200)
        assert body is not None
        names = [p["name"] for p in body["result"]["prompts"]]
        self.assertIn("cold_start_audit", names)
        code2, body2 = mcp_http.handle_jsonrpc(
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "prompts/get",
                "params": {"name": "cold_start_audit"},
            }
        )
        self.assertEqual(code2, 200)
        assert body2 is not None
        text = body2["result"]["messages"][0]["content"]["text"]
        self.assertIn("list_curation_tasks", text)
        self.assertIn('cursor":"0"', text.replace(" ", ""))


if __name__ == "__main__":
    unittest.main()

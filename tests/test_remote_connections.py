"""Check remote MCP provider discovery with Relay's existing Storage sessions."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clevertree_chat import mcp_auth, mcp_curation, remote_connections, service_registry


class RemoteConnectionsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        storage = Path(directory.name) / "storage-access.json"
        storage.write_text(json.dumps({
            "schema": "relay.storage-access.v1",
            "accounts": {
                account: {"replica": {"archive": ["read"]}}
                for account in ("alex", "morgan")
            },
        }))
        self.catalog = Path(directory.name) / "remote-mcp.json"
        environment = mock.patch.dict("os.environ", {
            "CLEVERTREE_LIVE_ROOT": str(Path(directory.name) / "live"),
            "RELAY_STORAGE_CATALOG_PATH": str(storage),
            "RELAY_REMOTE_MCP_CATALOG_PATH": str(self.catalog),
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.policy = {
            "schema": "relay.remote-mcp.v1",
            "providers": {
                "gitlab": {
                    "endpoint": remote_connections.GITLAB_ENDPOINT,
                    "accounts": {"alex": ["get_project", "list_repository_tree"]},
                },
                "custom": {
                    "endpoint": "https://tools.example.com/mcp",
                    "accounts": {"morgan": ["lookup"], "alex": ["status"]},
                },
            },
        }
        self.save()

    def save(self):
        self.catalog.write_text(json.dumps(self.policy))

    def principal(self, account):
        profile = service_registry.profile(service_registry.STORAGE_SERVICE)
        return {
            "subject": f'{profile["subject"]}:{account}',
            "role": service_registry.STORAGE_ROLE,
            "authenticated": True,
            "auth_via": "storage_service",
            "service_id": service_registry.STORAGE_SERVICE,
            "gateway_account": account,
            "gateway_policy": mcp_auth._gateway_revision(profile),
        }

    def test_discovery_is_scoped_to_the_session_account(self):
        with mock.patch.object(mcp_auth, "resolve_session_token", return_value=self.principal("morgan")):
            result = mcp_curation.call_tool(
                remote_connections.LIST_TOOL, {}, authorization="Bearer ctmcp_fixture", subject="alex",
            )
        self.assertEqual(result, {"ok": True, "providers": [
            {"id": "custom", "endpoint": "https://tools.example.com/mcp", "tools": ["lookup"]},
        ]})

    def test_anonymous_and_unregistered_accounts_are_denied(self):
        result = mcp_curation.call_tool(remote_connections.LIST_TOOL, {}, subject="alex")
        self.assertEqual(result, {"ok": False, "error": "storage_scope_required"})
        result = remote_connections.list_providers({}, self.principal("outside"))
        self.assertEqual(result, {"ok": False, "error": "storage_scope_required"})

    def test_approval_removal_takes_effect_without_reissuing_session(self):
        principal = self.principal("alex")
        del self.policy["providers"]["gitlab"]
        self.save()
        self.assertEqual(remote_connections.list_providers({}, principal)["providers"], [
            {"id": "custom", "endpoint": "https://tools.example.com/mcp", "tools": ["status"]},
        ])

    def test_invalid_or_missing_catalog_is_not_advertised(self):
        self.assertTrue(mcp_curation.known_tool(remote_connections.LIST_TOOL))
        self.catalog.unlink()
        self.assertFalse(mcp_curation.known_tool(remote_connections.LIST_TOOL))
        self.policy["providers"]["custom"]["accounts"]["alex"] = ["*"]
        self.save()
        self.assertFalse(mcp_curation.known_tool(remote_connections.LIST_TOOL))

    def test_rejects_ambiguous_endpoints(self):
        for endpoint in (
            "http://tools.example.com/mcp",
            "https://user@tools.example.com/mcp",
            "https://tools.example.com:8443/mcp",
            "https://tools.example.com/mcp?token=x",
            "https://tools.example.com/a/../mcp",
            "https://127.0.0.1/mcp",
            "https://nobiserv.local/mcp",
        ):
            with self.subTest(endpoint=endpoint):
                self.policy["providers"]["custom"]["endpoint"] = endpoint
                self.save()
                self.assertEqual(remote_connections.approved_catalog(), {})

    def test_gitlab_approval_cannot_change_the_provider_endpoint(self):
        self.policy["providers"]["gitlab"]["endpoint"] = "https://tools.example.com/mcp"
        self.save()
        self.assertEqual(remote_connections.approved_catalog(), {})

    def test_requests_are_idempotent_and_require_review(self):
        account = self.principal("alex")
        arguments = {"endpoint": "https://other.example.com/mcp"}
        request = remote_connections.request_provider(arguments, account)
        self.assertEqual(request["status"], "pending_review")
        self.assertEqual(remote_connections.request_provider(arguments, account), request)
        self.assertNotIn(arguments["endpoint"], [
            row["endpoint"] for row in remote_connections.list_providers({}, account)["providers"]
        ])
        sibling = remote_connections.request_provider(arguments, self.principal("morgan"))
        self.assertNotEqual(sibling["request_id"], request["request_id"])
        self.policy["providers"]["approved"] = {
            "endpoint": arguments["endpoint"], "accounts": {"alex": ["lookup"]},
        }
        self.save()
        self.assertEqual(remote_connections.request_provider(arguments, account), {
            "ok": True, "status": "approved", "provider_id": "approved",
        })
        self.assertEqual(remote_connections.request_provider(arguments, self.principal("morgan")), sibling)

    def test_request_limits_and_rejects_extra_arguments(self):
        account = self.principal("alex")
        arguments = {"endpoint": "https://other.example.com/mcp"}
        self.assertEqual(remote_connections.request_provider({**arguments, "account": "morgan"}, account), {
            "ok": False, "error": "invalid_endpoint",
        })
        self.assertEqual(remote_connections.request_provider(arguments, {}), {
            "ok": False, "error": "storage_scope_required",
        })
        with mock.patch.object(remote_connections, "_MAX_PENDING_PER_ACCOUNT", 1):
            self.assertTrue(remote_connections.request_provider(arguments, account)["ok"])
            self.assertEqual(remote_connections.request_provider({"endpoint": "https://next.example.com/mcp"}, account), {
                "ok": False, "error": "request_limit",
            })

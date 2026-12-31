"""Catalog approvals for remote MCP providers available to a Relay account."""

import ipaddress
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from clevertree_chat import mcp_auth, storage_access

LIST_TOOL = "list_remote_mcp_providers"
REQUEST_TOOL = "request_remote_mcp_provider"
TOOLS = frozenset({LIST_TOOL, REQUEST_TOOL})
GITLAB_ENDPOINT = "https://gitlab.com/api/v4/mcp"
_PROVIDER_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
_TOOL_NAME = re.compile(r"[A-Za-z0-9_.-]{1,128}")
_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_PATH = re.compile(r"/[A-Za-z0-9_./~-]{0,511}")
_MAX_CATALOG_SIZE = 128 * 1024
_MAX_PENDING_PER_ACCOUNT = 16


def _valid_endpoint(endpoint):
    if not isinstance(endpoint, str) or not endpoint.isascii() or len(endpoint) > 800:
        return False
    try:
        url = urlsplit(endpoint)
        host = url.hostname or ""
    except ValueError:
        return False
    try:
        ipaddress.ip_address(host)
    except ValueError:
        # A syntactically valid DNS name is eligible for review. An eventual
        # transport must also enforce outbound network policy at connection time.
        return (
            url.scheme == "https"
            and url.netloc == host
            and len(host) <= 253
            and "." in host
            and not host.endswith((".localhost", ".local", ".internal", ".test"))
            and all(_DNS_LABEL.fullmatch(label) for label in host.split("."))
            and not host.rsplit(".", 1)[-1].isdigit()
            and bool(_PATH.fullmatch(url.path))
            and all(part not in {".", "..", ""} for part in url.path[1:].split("/"))
            and endpoint == f"https://{host}{url.path}"
        )
    return False


def _object_without_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate catalog key")
        result[key] = value
    return result


def _valid_provider(provider_id, row):
    if (
        not _PROVIDER_ID.fullmatch(provider_id)
        or not isinstance(row, dict)
        or row.keys() != {"endpoint", "accounts"}
    ):
        return False
    endpoint = row["endpoint"]
    if provider_id == "gitlab":
        if endpoint != GITLAB_ENDPOINT:
            return False
    elif endpoint == GITLAB_ENDPOINT or not _valid_endpoint(endpoint):
        return False
    accounts = row["accounts"]
    return isinstance(accounts, dict) and bool(accounts) and all(
        _PROVIDER_ID.fullmatch(account)
        and isinstance(tools, list)
        and 0 < len(tools) <= 64
        and all(isinstance(tool, str) and _TOOL_NAME.fullmatch(tool) for tool in tools)
        and len(tools) == len(set(tools))
        for account, tools in accounts.items()
    )


def approved_catalog():
    """Read the operator-managed policy. Missing or invalid policy grants nothing."""
    path = os.environ.get("RELAY_REMOTE_MCP_CATALOG_PATH")
    if not path:
        return {}
    try:
        with Path(path).open("rb") as catalog:
            raw = catalog.read(_MAX_CATALOG_SIZE + 1)
        if len(raw) > _MAX_CATALOG_SIZE:
            return {}
        data = json.loads(raw, object_pairs_hook=_object_without_duplicates)
    except (OSError, ValueError, RecursionError):
        return {}
    if not isinstance(data, dict) or data.keys() != {"schema", "providers"}:
        return {}
    providers = data["providers"]
    if data["schema"] != "relay.remote-mcp.v1" or not isinstance(providers, dict):
        return {}
    return providers if all(_valid_provider(key, row) for key, row in providers.items()) else {}


def schemas():
    return [
        {
            "name": LIST_TOOL,
            "description": "List remote MCP providers and tools approved for the signed-in Relay account.",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            "annotations": {"readOnlyHint": True, "scope": "relay.connections.read"},
        },
        {
            "name": REQUEST_TOOL,
            "description": "Submit a custom HTTPS MCP endpoint for administrator review.",
            "inputSchema": {
                "type": "object",
                "properties": {"endpoint": {"type": "string", "maxLength": 800}},
                "required": ["endpoint"],
                "additionalProperties": False,
            },
            "annotations": {"readOnlyHint": False, "scope": "relay.connections.request"},
        },
    ]


def list_providers(arguments, principal):
    account = storage_access.authenticated_account(principal)
    if account is None:
        return {"ok": False, "error": "storage_scope_required"}
    if arguments:
        return {"ok": False, "error": "invalid_arguments"}
    providers = [
        {"id": key, "endpoint": row["endpoint"], "tools": sorted(row["accounts"][account])}
        for key, row in sorted(approved_catalog().items())
        if account in row["accounts"]
    ]
    return {"ok": True, "providers": providers}


def request_provider(arguments, principal):
    account = storage_access.authenticated_account(principal)
    if account is None:
        return {"ok": False, "error": "storage_scope_required"}
    endpoint = arguments.get("endpoint")
    if arguments.keys() != {"endpoint"} or not _valid_endpoint(endpoint) or endpoint == GITLAB_ENDPOINT:
        return {"ok": False, "error": "invalid_endpoint"}

    request_id = mcp_auth._hash(f"{account}:{endpoint}")
    with mcp_auth._lock():
        for provider_id, row in approved_catalog().items():
            if row["endpoint"] == endpoint and account in row["accounts"]:
                return {"ok": True, "status": "approved", "provider_id": provider_id}

        requests = mcp_auth.auth_root() / "remote-connection-requests" / account
        path = requests / f"{request_id}.json"
        if not path.exists():
            if sum(1 for _ in requests.glob("*.json")) >= _MAX_PENDING_PER_ACCOUNT:
                return {"ok": False, "error": "request_limit"}
            mcp_auth._write_json(path, {
                "request_id": request_id,
                "account": account,
                "endpoint": endpoint,
                "requested_at": mcp_auth._utc_iso(),
            })
    return {"ok": True, "status": "pending_review", "request_id": request_id}

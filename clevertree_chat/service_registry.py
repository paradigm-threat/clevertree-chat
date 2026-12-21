"""Canonical MCP services and the grants this host can issue."""

from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import urlsplit

SERVICES = {
    "quizgate": {
        "endpoint": "https://api.quizgate.app/mcp",
        "authority": "quizgate-intake",
        "authentication": "linked-family",
    },
    "clevertree-curation": {
        "endpoint": "https://api.clevertree.chat/mcp",
        "authority": "clevertree-chat",
        "authentication": "irc-approval",
    },
    "grokbot-inbox": {
        "endpoint": "https://api.clevertree.chat/mcp",
        "authority": "clevertree-chat",
        "authentication": "irc-approval",
        "subject": "service:grokbot-inbox",
        "scope": "inbox.triage.read",
        "tools": ("inbox_triage_list", "inbox_triage_preview"),
    },
}

INBOX_SERVICE = "grokbot-inbox"
INBOX_ROLE = "inbox_triage_reader"
INBOX_TOOLS = frozenset(SERVICES[INBOX_SERVICE]["tools"])
MAIL_ROLE = "inbox_mail_reader"
MAIL_TOOLS = frozenset({"inbox_mail_list", "inbox_mail_preview"})
MAIL_SERVICES = {
    "grokbot-mailbox": "Grokbot Mailbox",
    "clevertree-inbox": "Clevertree Inbox",
}
for service_id, label in MAIL_SERVICES.items():
    SERVICES[service_id] = {
        "endpoint": "https://api.clevertree.chat/mcp",
        "authority": "clevertree-chat",
        "authentication": "passkey-approval",
        "subject": f"service:{service_id}",
        "label": label,
        "scope": "inbox.mail.read",
        "tools": tuple(sorted(MAIL_TOOLS)),
    }
COORDINATOR = "grokbot-login-coordinator"
COORDINATOR_ROLE = "login_coordinator"
COORDINATOR_TOOLS = frozenset({"mcp_login_request", "mcp_login_status"})
COORDINATED_SERVICES = ("clevertree-inbox",)
MUSIC_STAGING = os.environ.get("RELAY_MUSIC_STAGING") == "1"
MUSIC_STAGE_HOST = "music-stage.pub1.relaygateway.net"
MUSIC_IMPORT_SERVICE = "music-import"
MUSIC_IMPORT_TOOLS = ["music_import_sources", "music_import_prepare", "music_import_batch", "music_import_status"]
GATEWAY_SERVICES = ("music-ratings", "music-index", MUSIC_IMPORT_SERVICE)
GATEWAY_ROLE = "relay_gateway_writer"
MYPROBLEM_SERVICE = "myproblem-ticket-write"
PRODUCT_WRITE_SERVICES = (*GATEWAY_SERVICES, MYPROBLEM_SERVICE)


def write_key_env(service: str) -> str:
    return "RELAY_MYPROBLEM_GRANT_KEY" if service == MYPROBLEM_SERVICE else "RELAY_GATEWAY_GRANT_KEY"


def _catalog() -> dict:
    path = Path(os.environ.get("RELAY_MCP_REGISTRY_PATH", "/opt/relay/src/relay-master/catalog/mcp-services.json"))
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or data.get("schema") != "relay.mcp-services.v1":
        return {}
    services = data.get("services")
    if not isinstance(services, dict):
        return {}
    return {key: row for key, row in services.items() if isinstance(row, dict)}


def scoped_services() -> tuple[str, ...]:
    if MUSIC_STAGING:
        return (MUSIC_IMPORT_SERVICE,) if profile(MUSIC_IMPORT_SERVICE) else ()
    extra = tuple(id for id in (COORDINATOR, *PRODUCT_WRITE_SERVICES) if profile(id))
    return (INBOX_SERVICE, *MAIL_SERVICES, *extra)


def profile(service: str) -> dict | None:
    if service in SERVICES:
        return SERVICES[service]
    row = _catalog().get(service, {})
    if service == COORDINATOR:
        if (
            row.get("authority") == "clevertree-chat" and row.get("scope") == "login.request"
            and row.get("endpoint") == SERVICES[INBOX_SERVICE]["endpoint"]
            and row.get("subject") == "service:" + service
            and isinstance(row.get("tools"), list) and sorted(str(tool) for tool in row["tools"]) == sorted(COORDINATOR_TOOLS)
        ):
            return row
    elif service == MYPROBLEM_SERVICE:
        if (
            row.get("authority") == "myproblem-intake"
            and row.get("issuer") == SERVICES[INBOX_SERVICE]["endpoint"]
            and row.get("endpoint") == "https://intake.myproblem.app/mcp"
            and row.get("authentication") == "passkey-approval"
            and row.get("subject") == "service:" + service
            and row.get("audience") == "myproblem-intake"
            and row.get("repository") == "myproblem-tickets"
            and row.get("scope") == "myproblem.tickets.write"
            and row.get("tools") == ["create_draft_ticket"]
            and isinstance(row.get("label"), str)
        ):
            return row
    elif service == MUSIC_IMPORT_SERVICE:
        accounts = row.get("allowed_accounts")
        if (
            row.get("authority") == "relay-gateway"
            and row.get("issuer") == SERVICES[INBOX_SERVICE]["endpoint"]
            and row.get("endpoint") == "https://pub1.relaygateway.net/api/mcp/clevos-music"
            and row.get("audience") == "clevos-music"
            and row.get("branch") == "main"
            and row.get("authentication") == "passkey-approval"
            and row.get("subject") == "service:" + service
            and row.get("scope") == "music.import.write"
            and row.get("tools") == MUSIC_IMPORT_TOOLS
            and isinstance(accounts, list)
            and len(accounts) == 1
            and accounts[0] == "clevertree"
            and isinstance(row.get("label"), str)
        ):
            if MUSIC_STAGING:
                return {
                    **row, "issuer": f"https://{MUSIC_STAGE_HOST}/mcp",
                    "endpoint": f"https://{MUSIC_STAGE_HOST}/api/mcp/clevos-music",
                    "label": "Import tracks into Clevertree Music staging",
                }
            return row
    elif service in GATEWAY_SERVICES:
        audience = row.get("audience")
        tools = row.get("tools")
        endpoint = row.get("endpoint")
        if (
            row.get("authority") == "relay-gateway" and row.get("issuer") == SERVICES[INBOX_SERVICE]["endpoint"]
            and row.get("authentication") == "passkey-approval"
            and row.get("subject") == "service:" + service
            and isinstance(row.get("scope"), str) and isinstance(row.get("label"), str)
            and isinstance(audience, str) and isinstance(row.get("branch"), str)
            and isinstance(tools, list) and len(tools) == 1 and isinstance(tools[0], str)
            and isinstance(endpoint, str)
        ):
            try:
                target = urlsplit(endpoint)
            except ValueError:
                return None
            if target.scheme == "https" and target.netloc == "pub1.relaygateway.net" and target.path == f"/api/mcp/{audience}" and not target.query and not target.fragment:
                return row
    return None


def account_allowed(service: str, account: str) -> bool:
    if service != MUSIC_IMPORT_SERVICE:
        return True
    row = profile(service)
    return row is not None and account in row["allowed_accounts"]


def role(service: str) -> str:
    if service == INBOX_SERVICE:
        return INBOX_ROLE
    if service == COORDINATOR:
        return COORDINATOR_ROLE
    if service in PRODUCT_WRITE_SERVICES:
        return GATEWAY_ROLE
    return MAIL_ROLE


def list_mcp_services() -> dict:
    from clevertree_chat.mcp_auth import inbox_cutover

    if MUSIC_STAGING:
        row = profile(MUSIC_IMPORT_SERVICE)
        services = [{"id": MUSIC_IMPORT_SERVICE, **{key: value for key, value in row.items()
                     if key != "allowed_accounts"}}] if row else []
        return {"ok": True, "services": services}
    catalog = _catalog()
    entries = {key: {**catalog.get(key, {}), **entry} for key, entry in SERVICES.items()}
    for key, row in catalog.items():
        if key not in (*PRODUCT_WRITE_SERVICES, COORDINATOR) or profile(key):
            entries.setdefault(key, row)
    if inbox_cutover():
        entries[INBOX_SERVICE]["authentication"] = "passkey-approval"
    return {"ok": True, "services": [
        {"id": key, **{field: value for field, value in entry.items() if field != "allowed_accounts"}}
        for key, entry in entries.items()
    ]}

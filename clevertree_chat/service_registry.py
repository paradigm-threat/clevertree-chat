"""Canonical MCP services and the grants this host can issue."""

from __future__ import annotations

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
SCOPED_SERVICES = (INBOX_SERVICE, *MAIL_SERVICES)


def list_mcp_services() -> dict:
    from clevertree_chat.mcp_auth import inbox_cutover

    entries = [{"id": key, **entry} for key, entry in SERVICES.items()]
    if inbox_cutover():
        next(entry for entry in entries if entry["id"] == INBOX_SERVICE)["authentication"] = "passkey-approval"
    return {"ok": True, "services": entries}

"""MCP ACL: public read / authenticated write (+ admin-only inbox).

Posted ACL: comments SoT ``staff/mcp-acl.md`` or host ``var/…/mcp-acl.json``.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

ROLES = frozenset({"anonymous", "repo_reviewer", "all_repos_reviewer", "admin"})

# Tools anyone may call without auth (read-only).
PUBLIC_READ_TOOLS = frozenset(
    {
        "list_curation_tasks",
        "list_fleet_tasks",
        "check_updates",
        "get_alert",
        "set_agent_cursor",  # public watermark only — no secrets
        "get_decide_context",
        "read_repo_file",
        "get_rules",
        "list_tips",
        "get_tip",
        "read_irc_history",
        "list_queues",
        "get_queue_item",
        "list_approvals",  # summaries only; payloads stripped for anon
        "fleet_snapshot",
        "fleet_drift",
        "ops_drift",
        "mesh_log",
        "mesh_repo_status",
        "get_drain_report",
    }
)

# Write / mutate — require auth + role.
WRITE_TOOLS = frozenset(
    {
        "submit_claim",
        "propose_sot",
        "decide_approval",
        "drain_ready",
        "write_drain_report",
        "ops_sync",
        "ops_index_warm",
        "ops_point_dns",
        "fleet_dns",
        "ops_update",
        "ops_repair",
        "ops_fix_repo_ownership",
        "ops_known_hosts_reset",
        "irc_resync",
    }
)

# Never public; never reviewer — admin only.
ADMIN_ONLY_TOOLS = frozenset(
    {
        "mail_list",
        "mail_read",
        "mail_mark_read",
        "mail_mark_all_read",
    }
)

_SECRET_RE = re.compile(
    r"(?i)(api[_-]?key|secret|token|password|authorization|bearer)\s*[:=]\s*\S+"
)
_BEARER_RE = re.compile(r"(?i)bearer\s+[a-z0-9._\-]{12,}")


def redact_text(text: str) -> str:
    body = text or ""
    body = _SECRET_RE.sub(r"\1=[REDACTED]", body)
    body = _BEARER_RE.sub("Bearer [REDACTED]", body)
    return body


def redact_obj(value: Any) -> Any:
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, list):
        return [redact_obj(v) for v in value]
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            kl = str(k).lower()
            if any(s in kl for s in ("token", "secret", "password", "authorization", "api_key")):
                out[k] = "[REDACTED]"
            else:
                out[k] = redact_obj(v)
        return out
    return value

def comments_root() -> Path:
    raw = (os.environ.get("CLEVERTREE_COMMENTS_PATH") or "").strip()
    if raw:
        return Path(raw)
    sibling = Path(__file__).resolve().parents[1].parent / "clevertree-chat-comments"
    if sibling.is_dir():
        return sibling
    return Path(__file__).resolve().parents[1] / "var" / "clevertree-live" / "comments"


def live_root() -> Path:
    raw = (os.environ.get("CLEVERTREE_LIVE_ROOT") or "").strip()
    if raw:
        return Path(raw)
    return Path(__file__).resolve().parents[1] / "var" / "clevertree-live"


def default_acl() -> dict[str, Any]:
    """Bootstrap ACL — admin maps to nick clevertree / env override."""
    admin_subjects = [
        s.strip()
        for s in (
            os.environ.get("CLEVERTREE_MCP_ADMIN_SUBJECTS")
            or "clevertree,admin@clevertree.chat"
        ).split(",")
        if s.strip()
    ]
    return {
        "version": 1,
        "subjects": {
            sub: {"role": "admin", "repos": ["*"]} for sub in admin_subjects
        },
    }


def load_acl() -> dict[str, Any]:
    host = live_root() / "mcp-acl.json"
    if host.is_file():
        try:
            data = json.loads(host.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    posted = comments_root() / "staff" / "mcp-acl.json"
    if posted.is_file():
        try:
            data = json.loads(posted.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    # Optional markdown front table is ignored for MVP; JSON only
    return default_acl()


def resolve_principal(authorization: str | None = None, subject: str | None = None) -> dict[str, Any]:
    """Return {subject, role, repos, authenticated}."""
    sub = (subject or "").strip()
    token = (authorization or "").strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    # Shared ops / MCP write token maps to admin unless subject claim provided
    ops = (os.environ.get("CLEVERTREE_MCP_WRITE_TOKEN") or os.environ.get("CLEVERTREE_IRC_OPS_TOKEN") or "").strip()
    # Stdio/Cursor only: set CLEVERTREE_MCP_AUTO_AUTH=1 so the process env token
    # authenticates writes without a Bearer header. Never enable on public HTTP hosts.
    if not token and ops and (os.environ.get("CLEVERTREE_MCP_AUTO_AUTH") or "").strip().lower() in {
        "1",
        "true",
        "on",
        "yes",
    }:
        token = ops
    if token and ops and token == ops:
        acl = load_acl()
        if sub:
            row = (acl.get("subjects") or {}).get(sub) or {}
            role = str(row.get("role") or "admin")
            repos = list(row.get("repos") or ["*"])
            return {"subject": sub or "ops-token", "role": role, "repos": repos, "authenticated": True}
        return {"subject": "ops-token", "role": "admin", "repos": ["*"], "authenticated": True}
    if not sub and token:
        # Treat bare token as subject key lookup in ACL (dev keys)
        sub = token
    if not sub:
        return {"subject": "", "role": "anonymous", "repos": [], "authenticated": False}
    acl = load_acl()
    row = (acl.get("subjects") or {}).get(sub) or {}
    role = str(row.get("role") or "").strip() or "anonymous"
    if role not in ROLES:
        role = "anonymous"
    repos = list(row.get("repos") or [])
    authenticated = role != "anonymous"
    return {
        "subject": sub,
        "role": role if authenticated else "anonymous",
        "repos": repos,
        "authenticated": authenticated,
    }


def repo_allowed(principal: dict[str, Any], repo: str) -> bool:
    role = principal.get("role") or "anonymous"
    if role == "admin" or role == "all_repos_reviewer":
        return True
    if role != "repo_reviewer":
        return False
    repos = principal.get("repos") or []
    if "*" in repos:
        return True
    r = (repo or "").strip()
    return r in repos


def authorize_tool(
    tool: str,
    principal: dict[str, Any],
    *,
    repo: str = "",
) -> dict[str, Any]:
    """Return {ok, error}."""
    name = (tool or "").strip()
    role = principal.get("role") or "anonymous"

    if name in ADMIN_ONLY_TOOLS:
        if role != "admin":
            return {"ok": False, "error": "admin_only: email inbox is not public"}
        return {"ok": True, "error": ""}

    if name in PUBLIC_READ_TOOLS:
        return {"ok": True, "error": ""}

    if name not in WRITE_TOOLS:
        # Unknown tools: deny writes by default; allow if listed public
        if not principal.get("authenticated"):
            return {"ok": False, "error": "authentication_required"}
        if role == "admin":
            return {"ok": True, "error": ""}
        return {"ok": False, "error": "unknown_tool_denied"}

    if not principal.get("authenticated"):
        return {"ok": False, "error": "authentication_required_for_write"}

    if name == "decide_approval":
        if role != "admin":
            return {"ok": False, "error": "admin_required_for_approve"}
        return {"ok": True, "error": ""}

    if name in {
        "ops_sync",
        "ops_point_dns",
        "fleet_dns",
        "ops_update",
        "ops_repair",
        "ops_fix_repo_ownership",
        "ops_known_hosts_reset",
        "irc_resync",
        "drain_ready",
    }:
        if role != "admin":
            return {"ok": False, "error": "admin_required_for_fleet_mutate"}
        return {"ok": True, "error": ""}

    if name == "ops_index_warm":
        if role == "admin" or role == "all_repos_reviewer":
            return {"ok": True, "error": ""}
        if role == "repo_reviewer" and repo_allowed(principal, repo):
            return {"ok": True, "error": ""}
        return {"ok": False, "error": "repo_not_allowed"}

    # propose_sot, submit_claim, write_drain_report
    if role == "admin" or role == "all_repos_reviewer":
        return {"ok": True, "error": ""}
    if role == "repo_reviewer":
        if repo and not repo_allowed(principal, repo):
            return {"ok": False, "error": "repo_not_allowed"}
        return {"ok": True, "error": ""}
    return {"ok": False, "error": "write_denied"}

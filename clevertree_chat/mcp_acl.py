"""MCP ACL: public read / authenticated write (+ admin-only inbox).

Roles and grants come from ``relay-master/catalog/permissions.json`` (single
source for all users). Fleet observe tools are public read (sanitized); fleet
mutation (``irc_resync``, SSH ``ops_*``) requires the ``fleet.manage`` grant.
Prefer ``irc_resync`` over SSH ops for tip catch-up.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from clevertree_chat import service_registry

ROLES = frozenset(
    {"anonymous", "auditor", "repo_reviewer", "all_repos_reviewer", "admin"}
)

# Tools anyone may call without auth (read-only).
PUBLIC_READ_TOOLS = frozenset(
    {
        "list_curation_tasks",
        "get_si_rulebook",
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
        "get_drain_report",
        "get_translation_status",
        "list_pending_translations",
        "list_assessments",
        "get_assessment",
        "list_mcp_services",
        "list_mcp_service_tools",
        "mcp_auth_begin",
        "mcp_auth_status",
        "mcp_auth_complete",
        "mcp_auth_approve_totp",
        "mcp_auth_redeem",
        "mcp_auth_resume_inbox",
        "mcp_auth_forget_inbox",
        # Fleet observe (sanitized for anonymous callers).
        "fleet_snapshot",
        "fleet_actions",
        "fleet_drift",
        "ops_drift",
        "mesh_log",
        "mesh_repo_status",
        "fleet_services",
    }
)

# Append-only AI-on-AI feedback — auditor (or admin); never SoT commit.
ASSESSMENT_WRITE_TOOLS = frozenset(
    {
        "submit_assessment",
        "upload_assessment_artifact",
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
        "flag_translations",
        # Advanced SSH-backed fleet jobs (not the default mesh sync path).
        "ops_sync",
        "ops_index_warm",
        "ops_point_dns",
        "fleet_dns",
        "ops_update",
        "ops_repair",
        "ops_fix_repo_ownership",
        "ops_known_hosts_reset",
        # Primary mesh catch-up (IRC RESYNC — no SSH).
        "irc_resync",
    }
)

# Never public; never reviewer — admin only (inbox).
ADMIN_ONLY_TOOLS = frozenset(
    {
        "mail_list",
        "mail_read",
        "mail_mark_read",
        "mail_mark_all_read",
    }
)

_SECRET_RE = re.compile(
    r"(?i)(api[_-]?key|request[_-]?proof|remember[_-]?credential|secret|token|password|authorization|bearer)\s*[:=]\s*\S+"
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
            if any(s in kl for s in ("token", "secret", "password", "authorization", "api_key", "request_proof", "remember_credential")):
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


GRANT_FLEET_READ = "fleet.read"
GRANT_FLEET_MANAGE = "fleet.manage"


def permissions_path() -> Path | None:
    """``relay-master/catalog/permissions.json`` — single source of user grants."""
    explicit = (os.environ.get("RELAY_PERMISSIONS_PATH") or "").strip()
    if explicit:
        return Path(explicit)
    candidates = []
    master = (os.environ.get("RELAY_MASTER_DIR") or "").strip()
    if master:
        candidates.append(Path(master) / "catalog" / "permissions.json")
    candidates.append(Path("/opt/relay/relay-master/catalog/permissions.json"))
    candidates.append(
        Path(__file__).resolve().parents[2] / "relay" / "relay-master" / "catalog" / "permissions.json"
    )
    for c in candidates:
        if c.is_file():
            return c
    return None


def load_permissions() -> dict[str, Any]:
    path = permissions_path()
    if not path or not path.is_file():
        return {"users": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"users": {}}
    users = data.get("users") if isinstance(data, dict) else None
    if not isinstance(users, dict):
        return {"users": {}}
    norm = {str(k).strip().lower(): v for k, v in users.items() if isinstance(v, dict)}
    return {"users": norm}


def load_acl() -> dict[str, Any]:
    """MCP role subjects derived from ``permissions.json`` ``users.*.mcp_role``."""
    subjects: dict[str, Any] = {}
    for acct, row in load_permissions()["users"].items():
        role = str(row.get("mcp_role") or "").strip().lower()
        if role in ROLES and role != "anonymous":
            subjects[acct] = {"role": role, "repos": list(row.get("repos") or ["*"])}
    return {"version": 1, "subjects": subjects}


def inbox_access(account: str | None) -> str:
    """Return ``read``, ``write``, or ``""`` for one permissions.json inbox assignment.

    ``access`` is the explicit level. A legacy ``readonly`` flag maps to ``read``.
    An admin catch-all with no level stays ``write`` so the current administrator
    mailbox keeps mark-read until the catalog is rewritten.
    """
    acct = str(account or "").strip().lower()
    if not acct:
        return ""
    row = load_permissions()["users"].get(acct) or {}
    best = ""
    for spec in row.get("inboxes") or []:
        if not isinstance(spec, dict):
            continue
        access = str(spec.get("access") or "").strip().lower()
        if access not in {"read", "write"}:
            if spec.get("readonly") is True:
                access = "read"
            elif str(row.get("mcp_role") or "").strip().lower() == "admin":
                access = "write"
            else:
                access = "read"
        if access == "write":
            return "write"
        if access == "read":
            best = "read"
    return best


def mailbox_account_allowed(principal: dict[str, Any], *, write: bool = False) -> bool:
    account = principal.get("mailbox_account")
    if not account:
        return True
    access = inbox_access(str(account))
    return access == "write" if write else access in {"read", "write"}


def has_grant(principal: dict[str, Any], grant: str) -> bool:
    """True when the principal's account holds ``grant`` in ``permissions.json``.

    ``fleet.read`` is implied for everyone. Auditors never hold write grants; the
    break-glass ops token holds every grant.
    """
    g = (grant or "").strip().lower()
    if g == GRANT_FLEET_READ:
        return True
    if principal.get("auth_via") == "ops_token":
        return True
    if not principal.get("authenticated") or principal.get("role") == "auditor":
        return False
    sub = str(principal.get("subject") or "").strip().lower()
    row = load_permissions()["users"].get(sub) or {}
    grants = {str(x).strip().lower() for x in (row.get("grants") or [])}
    return g in grants


def resolve_principal(authorization: str | None = None, subject: str | None = None) -> dict[str, Any]:
    """Return {subject, role, repos, authenticated}.

    Auth paths (first match wins):
    1. Shared ops Bearer ``CLEVERTREE_MCP_WRITE_TOKEN`` / ``CLEVERTREE_IRC_OPS_TOKEN``
       (break-glass / Cursor stdio with AUTO_AUTH) — role admin unless subject narrows.
    2. Long-lived auditor Bearer ``CLEVERTREE_MCP_AUDITOR_TOKEN`` (Grokbot etc.) —
       **always** role=auditor; never escalate.
    3. IRC-minted session Bearer from ``mcp_auth`` (``ctmcp_…``, ~4h).

    A bare ``subject`` claim never authenticates by itself.
    """
    sub = (subject or "").strip()
    token = (authorization or "").strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    ops = (
        os.environ.get("CLEVERTREE_MCP_WRITE_TOKEN")
        or os.environ.get("CLEVERTREE_IRC_OPS_TOKEN")
        or ""
    ).strip()
    auditor_tok = (os.environ.get("CLEVERTREE_MCP_AUDITOR_TOKEN") or "").strip()
    # Stdio/Cursor only: set CLEVERTREE_MCP_AUTO_AUTH=1 so the process env token
    # authenticates writes without a Bearer header. Never enable on public HTTP hosts.
    auto = (os.environ.get("CLEVERTREE_MCP_AUTO_AUTH") or "").strip().lower() in {
        "1",
        "true",
        "on",
        "yes",
    }
    if not token and ops and auto:
        token = ops

    # 1) Shared ops token (break-glass)
    if ops and token and token == ops:
        acl = load_acl()
        if sub:
            row = (acl.get("subjects") or {}).get(sub) or {}
            role = str(row.get("role") or "admin").strip() or "admin"
            if role not in ROLES:
                role = "admin"
            repos = list(row.get("repos") or ["*"])
            return {
                "subject": sub,
                "role": role,
                "repos": repos,
                "authenticated": True,
                "auth_via": "ops_token",
            }
        return {
            "subject": "ops-token",
            "role": "admin",
            "repos": ["*"],
            "authenticated": True,
            "auth_via": "ops_token",
        }

    # 2) Env bootstrap auditor token (never admin / never SoT write)
    if auditor_tok and token and token == auditor_tok:
        label = sub or (os.environ.get("CLEVERTREE_MCP_AUDITOR_SUBJECT") or "grok-auditor").strip()
        return {
            "subject": label or "grok-auditor",
            "role": "auditor",
            "repos": [],
            "authenticated": True,
            "auth_via": "auditor_token",
            "agent_label": label or "grok-auditor",
        }

    # 3) IRC-paired durable auditor Bearer (ctaud_…, ~30d; rotate via re-pair)
    if token:
        try:
            from clevertree_chat import mcp_auth

            paired = mcp_auth.resolve_durable_auditor_token(token)
            if paired and paired.get("authenticated"):
                return paired
        except Exception:
            pass

    # 4) IRC session Bearer (~4h)
    if token:
        try:
            from clevertree_chat import mcp_auth

            session = mcp_auth.resolve_session_token(token)
            if session and session.get("authenticated"):
                if sub:
                    # Optional subject may narrow role but not escalate
                    acl = load_acl()
                    row = (acl.get("subjects") or {}).get(sub) or {}
                    want = str(row.get("role") or session.get("role") or "admin").strip()
                    order = ["auditor", "repo_reviewer", "all_repos_reviewer", "admin"]
                    cur = session.get("role") or "admin"
                    if want in order and cur in order and order.index(want) <= order.index(cur):
                        session = dict(session)
                        session["subject"] = sub
                        session["role"] = want
                        if row.get("repos"):
                            session["repos"] = list(row.get("repos") or session.get("repos") or ["*"])
                return session
        except Exception:
            pass

    return {"subject": "", "role": "anonymous", "repos": [], "authenticated": False}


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

    known = (
        PUBLIC_READ_TOOLS | WRITE_TOOLS | ADMIN_ONLY_TOOLS | ASSESSMENT_WRITE_TOOLS
    )
    if name in service_registry.CURRICULUM_TOOLS:
        from clevertree_chat import mcp_auth

        service = principal.get("service_id", "")
        account = principal.get("gateway_account")
        profile = service_registry.profile(service) if service in service_registry.CURRICULUM_SERVICES else None
        allowed = (
            profile is not None
            and name in profile["tools"]
            and role == service_registry.GATEWAY_ROLE
            and principal.get("authenticated") is True
            and principal.get("auth_via") == "gateway_service"
            and isinstance(account, str)
            and account in profile["allowed_accounts"]
            and principal.get("subject") == f'{profile["subject"]}:{account}'
            and principal.get("gateway_policy") == mcp_auth._gateway_revision(profile)
        )
        return {"ok": allowed, "error": "" if allowed else "curriculum_scope_required"}
    if role in (service_registry.GATEWAY_ROLE, *service_registry.TICKET_ROLES):
        return {"ok": False, "error": "gateway_audience_required"}
    if name in service_registry.COORDINATOR_TOOLS or role == service_registry.COORDINATOR_ROLE:
        allowed = (
            name in service_registry.COORDINATOR_TOOLS
            and role == service_registry.COORDINATOR_ROLE
            and principal.get("authenticated") is True
            and principal.get("auth_via") == "coordinator_service"
            and principal.get("subject") == f"service:{service_registry.COORDINATOR}"
            and service_registry.profile(service_registry.COORDINATOR) is not None
        )
        return {"ok": allowed, "error": "" if allowed else "login_scope_required"}
    if name in {service_registry.MAIL_ASSET_TOOL, service_registry.MAIL_MARK_READ_TOOL, service_registry.MAIL_MARK_UNREAD_TOOL}:
        allowed = (
            role == service_registry.MAIL_ROLE
            and principal.get("authenticated") is True
            and principal.get("auth_via") == "mailbox_service"
            and principal.get("service_id") == "clevertree-inbox"
            and principal.get("subject") == "service:clevertree-inbox"
        )
        permission = {
            service_registry.MAIL_MARK_READ_TOOL: "mail_mark_read",
            service_registry.MAIL_MARK_UNREAD_TOOL: "mail_mark_unread",
        }.get(name)
        if allowed and not mailbox_account_allowed(principal, write=bool(permission)):
            return {"ok": False, "error": "mailbox_scope_required" if not permission else "mail_mark_read_approval_required"}
        if allowed and permission and principal.get(permission) is not True:
            return {"ok": False, "error": "mail_mark_read_approval_required"}
        return {"ok": allowed, "error": "" if allowed else "mailbox_scope_required"}
    if name in service_registry.MAIL_TOOLS or role == service_registry.MAIL_ROLE:
        allowed = (
            name in service_registry.MAIL_TOOLS
            and role == service_registry.MAIL_ROLE
            and principal.get("authenticated") is True
            and principal.get("auth_via") == "mailbox_service"
            and principal.get("subject") in {f"service:{id}" for id in service_registry.MAIL_SERVICES}
            and mailbox_account_allowed(principal)
        )
        return {"ok": allowed, "error": "" if allowed else "mailbox_scope_required"}
    if name in service_registry.INBOX_TOOLS or role == service_registry.INBOX_ROLE:
        allowed = (
            name in service_registry.INBOX_TOOLS
            and role == service_registry.INBOX_ROLE
            and principal.get("authenticated") is True
            and principal.get("auth_via") == "inbox_service"
            and principal.get("subject") == service_registry.SERVICES[service_registry.INBOX_SERVICE]["subject"]
        )
        return {"ok": allowed, "error": "" if allowed else "inbox_scope_required"}
    if name not in known:
        # Typos must not look like auth failures
        return {"ok": False, "error": "unknown_tool"}

    if name in ADMIN_ONLY_TOOLS:
        from clevertree_chat.mcp_auth import inbox_cutover

        if inbox_cutover() and principal.get("auth_via") in {"irc_session", "browser_unlock"}:
            return {"ok": False, "error": "passkey_required"}
        if role != "admin":
            return {
                "ok": False,
                "error": "admin_only: inbox requires admin Bearer",
                "hint": (
                    "Authorization Bearer from mcp_auth_complete "
                    "(or CLEVERTREE_MCP_WRITE_TOKEN)."
                ),
            }
        return {"ok": True, "error": ""}

    if name in PUBLIC_READ_TOOLS:
        return {"ok": True, "error": ""}

    if name in ASSESSMENT_WRITE_TOOLS:
        if not principal.get("authenticated"):
            return {
                "ok": False,
                "error": "authentication_required_for_assessment",
                "hint": (
                    "Request auditor Bearer: mcp_auth_begin requested_role=auditor "
                    "→ admin !mcp allow → mcp_auth_complete"
                ),
            }
        if role in {"auditor", "admin"}:
            return {"ok": True, "error": ""}
        return {
            "ok": False,
            "error": "auditor_required",
            "hint": "submit_assessment / upload_assessment_artifact need role=auditor (or admin)",
        }

    if not principal.get("authenticated"):
        return {
            "ok": False,
            "error": "authentication_required_for_write",
            "hint": (
                "Use case 1 (audit) is read-only. For use case 2 set "
                "Authorization: Bearer $CLEVERTREE_MCP_WRITE_TOKEN"
            ),
        }

    # Auditors cannot use SoT write / fleet mutate tools
    if role == "auditor":
        return {
            "ok": False,
            "error": "write_denied",
            "hint": "auditor may only submit_assessment / upload_assessment_artifact",
        }

    if name == "decide_approval":
        if role != "admin":
            return {"ok": False, "error": "admin_required_for_approve"}
        return {"ok": True, "error": ""}

    # SSH-backed fleet mutate — development-only unless CLEVERTREE_MCP_ALLOW_SSH=1.
    _SSH_TOOLS = {
        "ops_sync",
        "ops_point_dns",
        "fleet_dns",
        "ops_update",
        "ops_repair",
        "ops_fix_repo_ownership",
        "ops_known_hosts_reset",
    }
    if name in _SSH_TOOLS:
        if not has_grant(principal, GRANT_FLEET_MANAGE):
            return {
                "ok": False,
                "error": "fleet_manage_required",
                "hint": "Grant fleet.manage in relay-master/catalog/permissions.json",
            }
        allow_ssh = (os.environ.get("CLEVERTREE_MCP_ALLOW_SSH") or "").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        if not allow_ssh:
            return {
                "ok": False,
                "error": "ssh_ops_disabled",
                "hint": (
                    "SSH MCP ops are development-only. Prefer irc_resync (IRC #relay). "
                    "Set CLEVERTREE_MCP_ALLOW_SSH=1 to enable."
                ),
            }
        return {"ok": True, "error": ""}

    if name == "irc_resync":
        if not has_grant(principal, GRANT_FLEET_MANAGE):
            return {
                "ok": False,
                "error": "fleet_manage_required",
                "hint": "Grant fleet.manage in relay-master/catalog/permissions.json",
            }
        return {"ok": True, "error": ""}

    if name == "drain_ready":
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

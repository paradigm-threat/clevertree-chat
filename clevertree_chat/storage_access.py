"""Use live Relay sessions to authorize single-use private Storage transfers."""

import re
import secrets
import time

from clevertree_chat import mcp_auth, service_registry

_TICKET = re.compile(r"ctst_[a-zA-Z0-9_-]{43}")
_TTL = 60
_SCOPE = {
    "replica": {"type": "string"},
    "collection": {"type": "string"},
    "action": {"enum": ["read", "replicate"]},
}
_DENIED = {"ok": False, "active": False, "error": "storage_scope_required"}


def schemas():
    operations = (
        (service_registry.STORAGE_PREPARE, "Issue a one-time ticket for a private Storage transfer.", _SCOPE),
        (service_registry.STORAGE_REDEEM, "Redeem a ticket at the designated Storage replica.", {
            **_SCOPE, "ticket": {"type": "string"},
        }),
    )
    return [{
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object", "properties": properties, "required": list(properties), "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "scope": "storage.private"},
    } for name, description, properties in operations]


def _valid_scope(scope):
    return scope.keys() == _SCOPE.keys() and all(
        isinstance(value, str) and service_registry._STORAGE_ID.fullmatch(value) for value in scope.values()
    )


def _allowed(scope, principal):
    if (
        principal.get("service_id") != service_registry.STORAGE_SERVICE
        or principal.get("role") != service_registry.STORAGE_ROLE
        or principal.get("auth_via") != "storage_service"
        or principal.get("authenticated") is not True
    ):
        return False
    account = principal.get("gateway_account")
    profile = service_registry.profile(service_registry.STORAGE_SERVICE)
    if (
        not isinstance(account, str)
        or not profile
        or principal.get("subject") != f'{profile["subject"]}:{account}'
        or principal.get("gateway_policy") != mcp_auth._gateway_revision(profile)
    ):
        return False
    actions = profile["storage_accounts"].get(account, {}).get(scope["replica"], {}).get(scope["collection"], [])
    return scope["action"] in actions


def _directory():
    return mcp_auth.auth_root() / "storage-tickets"


def prepare(scope, principal):
    if not _valid_scope(scope) or not _allowed(scope, principal):
        return _DENIED
    with mcp_auth._lock():
        session_id = principal["session_id"]
        session = mcp_auth._session_principal(mcp_auth._read_json(mcp_auth._session_path(session_id)) or {})
        if not session or not _allowed(scope, session):
            return _DENIED
        now = time.time()
        pending = 0
        total = 0
        directory = _directory()
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        for path in directory.glob("*.json"):
            record = mcp_auth._read_json(path) or {}
            if record.get("expires_epoch", 0) <= now:
                path.unlink(missing_ok=True)
            else:
                total += 1
                pending += record.get("session_id") == session_id
        if pending >= 16 or total >= 256:
            return {"ok": False, "error": "storage_transfer_busy"}
        ticket = "ctst_" + secrets.token_urlsafe(32)
        mcp_auth._write_json(directory / (mcp_auth._hash(ticket) + ".json"), {
            "scope": scope, "session_id": session_id, "expires_epoch": now + _TTL,
        })
    return {"ok": True, "ticket": ticket, "expires_in": _TTL}


def redeem(arguments):
    scope = dict(arguments)
    ticket = scope.pop("ticket", None)
    if not isinstance(ticket, str) or not _TICKET.fullmatch(ticket) or not _valid_scope(scope):
        return _DENIED
    path = _directory() / (mcp_auth._hash(ticket) + ".json")
    with mcp_auth._lock():
        record = mcp_auth._read_json(path) or {}
        if record.get("expires_epoch", 0) <= time.time() or record.get("scope") != scope:
            return _DENIED
        session = mcp_auth._session_principal(mcp_auth._read_json(mcp_auth._session_path(record["session_id"])) or {})
        if not session or not _allowed(scope, session):
            return _DENIED
        path.unlink()
    return {"ok": True, "active": True, "account": session["gateway_account"], **scope}

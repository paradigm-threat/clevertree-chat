"""Use live Relay sessions to authorize single-use private Storage transfers."""

from clevertree_chat import mcp_auth, service_registry
from clevertree_chat.scoped_tickets import ScopedTickets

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


def prepare(scope, principal):
    return _tickets.prepare(scope, principal)


def redeem(arguments):
    return _tickets.redeem(arguments)


_tickets = ScopedTickets("storage-tickets", "ctst_", _TTL, _valid_scope, _allowed, _DENIED, "storage_transfer_busy")

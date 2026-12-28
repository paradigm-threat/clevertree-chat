"""Authorize an exact LANcast playback command with the station owner's Relay session."""

from clevertree_chat import mcp_auth, service_registry
from clevertree_chat.scoped_tickets import ScopedTickets

_FIELDS = {
    "station": {"type": "string"},
    "generation": {"type": "integer", "minimum": 0},
    "index": {"type": "integer", "minimum": 0},
    "action": {"enum": ["seek", "next", "previous"]},
}
_POSITION = {"type": "integer", "minimum": 0}
_DENIED = {"ok": False, "active": False, "error": "playback_scope_required"}


def schemas():
    operations = (
        (service_registry.PLAYBACK_PREPARE, "Authorize a single LANcast playback command.", {}),
        (service_registry.PLAYBACK_REDEEM, "Redeem the ticket for the exact playback command.", {"ticket": {"type": "string"}}),
    )
    return [{
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object", "properties": {**_FIELDS, **extra, "position_ms": _POSITION},
            "required": [*_FIELDS, *extra], "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "scope": "music.playback.control"},
    } for name, description, extra in operations]


def _valid(scope):
    action = scope.get("action")
    if action not in ("seek", "next", "previous"):
        return False
    expected = set(_FIELDS) | ({"position_ms"} if action == "seek" else set())
    return (
        scope.keys() == expected
        and isinstance(scope["station"], str)
        and bool(service_registry._STORAGE_ID.fullmatch(scope["station"]))
        and all(type(scope[key]) is int and 0 <= scope[key] < 2**53 for key in expected - {"station", "action"})
    )


def _allowed(scope, principal):
    if (
        principal.get("service_id") != service_registry.PLAYBACK_SERVICE
        or principal.get("role") != service_registry.PLAYBACK_ROLE
        or principal.get("auth_via") != "playback_service"
        or principal.get("authenticated") is not True
    ):
        return False
    profile = service_registry.profile(service_registry.PLAYBACK_SERVICE)
    account = principal.get("gateway_account")
    return (
        isinstance(account, str)
        and profile is not None
        and principal.get("subject") == f'{profile["subject"]}:{account}'
        and principal.get("gateway_policy") == mcp_auth._gateway_revision(profile)
        and profile["playback_stations"].get(scope["station"]) == account
    )


tickets = ScopedTickets("playback-tickets", "ctpc_", 15, _valid, _allowed, _DENIED, "playback_command_busy")

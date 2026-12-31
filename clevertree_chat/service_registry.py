"""Canonical MCP services and the grants this host can issue."""

from __future__ import annotations

import json
import os
import re
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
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
MAIL_ASSET_TOOL = "inbox_mail_asset"
MAIL_MARK_READ_TOOL = "inbox_mail_mark_read"
MAIL_MARK_UNREAD_TOOL = "inbox_mail_mark_unread"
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
        "tools": tuple(sorted(MAIL_TOOLS | ({MAIL_ASSET_TOOL, MAIL_MARK_READ_TOOL, MAIL_MARK_UNREAD_TOOL} if service_id == "clevertree-inbox" else set()))),
    }
COORDINATOR = "grokbot-login-coordinator"
COORDINATOR_ROLE = "login_coordinator"
COORDINATOR_TOOLS = frozenset({"mcp_login_request", "mcp_login_status"})
COORDINATED_SERVICES = ("clevertree-inbox",)
MUSIC_STAGING = os.environ.get("RELAY_MUSIC_STAGING") == "1"
MUSIC_STAGE_HOST = "music-stage.pub1.relaygateway.net"
MUSIC_IMPORT_SERVICE = "music-import"
MUSIC_SONG_CONFIG_SERVICE = "music-song-config"
MUSIC_SONG_CONFIG_TOOLS = ["music_song_config_get", "music_song_config_update"]
MUSIC_IMPORT_TOOLS = ["music_import_sources", "music_import_prepare", "music_import_batch", "music_import_status"]
GATEWAY_SERVICES = ("music-ratings", "music-index", MUSIC_IMPORT_SERVICE, MUSIC_SONG_CONFIG_SERVICE)
GATEWAY_ROLE = "relay_gateway_writer"
RADIO_SERVICE = "radio-georgia-publish"
MYPROBLEM_SERVICE = "myproblem-ticket-write"
CURRICULUM_TOTP_SERVICE = "curriculum-curator"
CURRICULUM_SERVICES = {
    "curriculum-curator": "curriculum.curator",
    "curriculum-educator": "curriculum.educator",
}
CURRICULUM_TOOLS = (
    "list_curriculum_questions", "get_curriculum_question",
    "record_curriculum_decision", "edit_curriculum_question",
)
STORAGE_SERVICE = "clevertree-storage"
STORAGE_ROLE = "relay_storage_device"
STORAGE_PREPARE = "prepare_storage_transfer"
STORAGE_REDEEM = "redeem_storage_transfer"
STORAGE_TOOLS = frozenset({STORAGE_PREPARE, STORAGE_REDEEM})
PLAYBACK_SERVICE = "music-playback"
PLAYBACK_ROLE = "relay_playback_controller"
PLAYBACK_PREPARE = "prepare_playback_command"
PLAYBACK_REDEEM = "redeem_playback_command"
PLAYBACK_TOOLS = frozenset({PLAYBACK_PREPARE, PLAYBACK_REDEEM})
FLEET_SERVICE = "clevertree-fleet"
FLEET_ROLE = "fleet_manager"
FLEET_RESYNC = "fleet_resync_node"
TICKET_SERVICES = (STORAGE_SERVICE, PLAYBACK_SERVICE, FLEET_SERVICE)
# Pairing one of these adds a trusted device, which an authenticator code can't approve.
PASSKEY_ONLY_SERVICES = (STORAGE_SERVICE,)
TICKET_ROLES = (STORAGE_ROLE, PLAYBACK_ROLE, FLEET_ROLE)
_STORAGE_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")

PRODUCT_WRITE_SERVICES = (*GATEWAY_SERVICES, MYPROBLEM_SERVICE, RADIO_SERVICE, *CURRICULUM_SERVICES)


def write_key_env(service: str) -> str:
    if service == RADIO_SERVICE:
        return "RELAY_RADIO_GRANT_KEY"
    if service in CURRICULUM_SERVICES:
        return "RELAY_CURRICULUM_GIT_DIR"
    return "RELAY_MYPROBLEM_GRANT_KEY" if service == MYPROBLEM_SERVICE else "RELAY_GATEWAY_GRANT_KEY"


def _catalog() -> dict:
    path = Path(os.environ.get("RELAY_MCP_REGISTRY_PATH", "/opt/relay/src/relay-master/catalog/mcp-services.json"))
    services = _read_registry(path)
    curriculum_path = Path(os.environ.get(
        "RELAY_CURRICULUM_REGISTRY_PATH",
        "/opt/relay/src/relay-master/catalog/quizgate-mcp-services.json",
    ))
    curriculum = _read_registry(curriculum_path)
    return {
        **{key: row for key, row in services.items() if key not in CURRICULUM_SERVICES},
        **{key: row for key, row in curriculum.items() if key in CURRICULUM_SERVICES},
    }


def _read_registry(path: Path) -> dict:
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


def _storage_profile() -> dict | None:
    path = Path(os.environ.get("RELAY_STORAGE_CATALOG_PATH", "/opt/relay/src/relay-master/catalog/storage-access.json"))
    try:
        row = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(row, dict) or row.keys() != {"schema", "accounts"} or row["schema"] != "relay.storage-access.v1":
        return None
    accounts = row["accounts"]
    if not isinstance(accounts, dict) or not accounts:
        return None
    for account, replicas in accounts.items():
        if not _STORAGE_ID.fullmatch(account) or not isinstance(replicas, dict) or not replicas:
            return None
        for replica, collections in replicas.items():
            if not _STORAGE_ID.fullmatch(replica) or not isinstance(collections, dict) or not collections:
                return None
            for collection, actions in collections.items():
                if not _STORAGE_ID.fullmatch(collection) or actions not in (["read"], ["replicate"], ["read", "replicate"]):
                    return None
    return {
        "authority": "clevertree-chat",
        "endpoint": SERVICES[INBOX_SERVICE]["endpoint"],
        "authentication": "passkey-approval",
        "subject": f"service:{STORAGE_SERVICE}",
        "label": "CleverTree Storage",
        "scope": "storage.private",
        "tools": sorted(STORAGE_TOOLS),
        "allowed_accounts": sorted(accounts),
        "storage_accounts": accounts,
    }


def _playback_profile() -> dict | None:
    path = Path(os.environ.get("RELAY_PLAYBACK_CATALOG_PATH", "/opt/relay/src/relay-master/catalog/playback-access.json"))
    try:
        row = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(row, dict) or row.keys() != {"schema", "stations"} or row["schema"] != "relay.playback-access.v1":
        return None
    stations = row["stations"]
    if not isinstance(stations, dict) or not stations or any(
        not _STORAGE_ID.fullmatch(station)
        or not isinstance(owner, str)
        or not _STORAGE_ID.fullmatch(owner)
        for station, owner in stations.items()
    ):
        return None
    return {
        "authority": "clevertree-chat",
        "endpoint": SERVICES[INBOX_SERVICE]["endpoint"],
        "authentication": "passkey-approval",
        "subject": f"service:{PLAYBACK_SERVICE}",
        "label": "Clevertree Music playback control",
        "scope": "music.playback.control",
        "tools": sorted(PLAYBACK_TOOLS),
        "allowed_accounts": sorted(set(stations.values())),
        "playback_stations": stations,
    }


def _fleet_profile() -> dict | None:
    from clevertree_chat import mcp_acl

    nodes = sorted(set(os.environ.get("RELAY_FLEET_RESYNC_NODES", "").split()))
    hostname = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?")
    if not nodes or any(len(node) > 253 or not hostname.fullmatch(node) for node in nodes):
        return None

    accounts = sorted(
        account for account, row in mcp_acl.load_permissions()["users"].items()
        if _STORAGE_ID.fullmatch(account)
        and isinstance(row.get("grants"), list)
        and mcp_acl.GRANT_FLEET_MANAGE in row["grants"]
    )
    if not accounts:
        return None
    return {
        "authority": "clevertree-chat",
        "endpoint": SERVICES[INBOX_SERVICE]["endpoint"],
        "authentication": "passkey-approval",
        "subject": f"service:{FLEET_SERVICE}",
        "label": "Clevertree Fleet",
        "scope": "fleet.resync",
        "tools": [FLEET_RESYNC],
        "allowed_accounts": accounts,
        "fleet_targets": nodes,
    }


def scoped_services() -> tuple[str, ...]:
    if MUSIC_STAGING:
        return (MUSIC_IMPORT_SERVICE,) if profile(MUSIC_IMPORT_SERVICE) else ()
    extra = tuple(id for id in (COORDINATOR, *TICKET_SERVICES, *PRODUCT_WRITE_SERVICES) if profile(id))
    return (INBOX_SERVICE, *MAIL_SERVICES, *extra)


def profile(service: str) -> dict | None:
    if service == FLEET_SERVICE:
        return _fleet_profile()
    if service == STORAGE_SERVICE:
        return _storage_profile()
    if service == PLAYBACK_SERVICE:
        return _playback_profile()
    if service in SERVICES:
        return SERVICES[service]
    row = _catalog().get(service, {})
    if service in CURRICULUM_SERVICES:
        accounts = row.get("allowed_accounts")
        packs = row.get("packs")
        double_review = row.get("double_review_packs", [])
        factors = row.get("approval_factors", ["passkey"])
        endpoint = SERVICES[INBOX_SERVICE]["endpoint"]
        expected = {
            "authority": "clevertree-chat",
            "issuer": endpoint,
            "endpoint": endpoint,
            "authentication": "passkey-approval",
            "subject": "service:" + service,
            "audience": "quizgate-curriculum",
            "repository": "quizgate",
            "branch": "curation/mcp",
            "scope": CURRICULUM_SERVICES[service],
            "tools": list(CURRICULUM_TOOLS[:-1] if service == "curriculum-educator" else CURRICULUM_TOOLS),
        }
        if (
            os.environ.get("RELAY_CURRICULUM_GIT_DIR")
            and all(row.get(key) == value for key, value in expected.items())
            and isinstance(accounts, list) and accounts
            and all(isinstance(account, str) and re.fullmatch(r"[a-z0-9_-]{1,64}", account) for account in accounts)
            and isinstance(packs, list) and packs
            and all(isinstance(pack, str) and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", pack) for pack in packs)
            and isinstance(double_review, list) and all(isinstance(pack, str) and pack in packs for pack in double_review)
            and (factors == ["passkey"] or (service == CURRICULUM_TOTP_SERVICE and factors == ["passkey", "totp"]))
            and isinstance(row.get("label"), str)
        ):
            return row
    elif service == COORDINATOR:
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
    elif service == RADIO_SERVICE:
        expected = {
            "authority": "relay-radio",
            "authentication": "passkey-approval",
            "approval_factors": ["passkey", "totp"],
            "issuer": SERVICES[INBOX_SERVICE]["endpoint"],
            "endpoint": "https://pub1.relaygateway.net/radio/source.mp3",
            "subject": "service:" + service,
            "audience": "georgia",
            "station": "georgia",
            "branch": "main",
            "scope": "radio.station.publish",
            "tools": ["publish_radio_source"],
        }
        owner = row.get("allowed_accounts")
        if (all(row.get(k) == v for k, v in expected.items())
                and isinstance(owner, list) and len(owner) == 1
                and isinstance(owner[0], str) and _STORAGE_ID.fullmatch(owner[0])
                and isinstance(row.get("label"), str)):
            return row
    elif service == MUSIC_SONG_CONFIG_SERVICE:
        expected = {
            "authority": "relay-gateway",
            "authentication": "passkey-approval",
            "issuer": SERVICES[INBOX_SERVICE]["endpoint"],
            "endpoint": "https://pub1.relaygateway.net/api/mcp/clevos-music",
            "subject": "service:" + service,
            "label": "Clevertree Music song configuration",
            "audience": "clevos-music",
            "branch": "main",
            "scope": "music.song-config.write",
            "tools": MUSIC_SONG_CONFIG_TOOLS,
            "allowed_accounts": ["clevertree"],
        }
        return row if row == expected else None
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
    if service not in (*CURRICULUM_SERVICES, MUSIC_IMPORT_SERVICE, MUSIC_SONG_CONFIG_SERVICE, RADIO_SERVICE, *TICKET_SERVICES):
        return True
    row = profile(service)
    return row is not None and account in row["allowed_accounts"]


def curriculum_totp_allowed(service: str, account: str) -> bool:
    row = profile(service) if service == CURRICULUM_TOTP_SERVICE else None
    return bool(row and "totp" in row.get("approval_factors", ()) and account in row["allowed_accounts"])


def role(service: str) -> str:
    if service == FLEET_SERVICE:
        return FLEET_ROLE
    if service == STORAGE_SERVICE:
        return STORAGE_ROLE
    if service == PLAYBACK_SERVICE:
        return PLAYBACK_ROLE
    if service == INBOX_SERVICE:
        return INBOX_ROLE
    if service == COORDINATOR:
        return COORDINATOR_ROLE
    if service in PRODUCT_WRITE_SERVICES:
        return GATEWAY_ROLE
    return MAIL_ROLE


def list_mcp_services() -> dict:
    from clevertree_chat.mcp_auth import CHALLENGE_PENDING_TTL_S, SESSION_TTL_S, inbox_cutover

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
    if CURRICULUM_TOTP_SERVICE in entries:
        entry = entries[CURRICULUM_TOTP_SERVICE]
        entries[CURRICULUM_TOTP_SERVICE] = {
            **entry,
            "transport": {
                "type": "streamable-http",
                "initialize": "Send initialize, then notifications/initialized. Use the returned Mcp-Session-Id "
                "on subsequent requests and send MCP-Protocol-Version with the negotiated version.",
                "accept": "application/json, text/event-stream",
            },
            "pairing": {
                "begin": {
                    "tool": "mcp_auth_begin",
                    "arguments": {
                        "service_id": CURRICULUM_TOTP_SERVICE, "approval_method": "passkey",
                        "agent_label": "Grokbot QuizGate curator", "public": True,
                    },
                    "expires_in": CHALLENGE_PENDING_TTL_S,
                    "instructions": "Show only approval_url, challenge_id and expires_at. Keep request_proof "
                    "private. The user chooses an enabled approval factor on the Relay page.",
                },
                "poll": {
                    "tool": "mcp_auth_status", "argument": "challenge_id",
                    "instructions": "Poll every few seconds. Redeem immediately before expires_at "
                    "when ready_to_redeem is true (passkey_approved for either factor).",
                },
                "redeem": {
                    "tool": "mcp_auth_redeem", "arguments": ["challenge_id", "request_proof"],
                    "role": GATEWAY_ROLE, "expires_in": SESSION_TTL_S,
                    "instructions": "Store access_token privately. Send Authorization: Bearer <token> on "
                    "curriculum calls. Keep the authenticator code, proof and bearer out of chat and logs.",
                },
            },
        }
    for service in TICKET_SERVICES:
        if entry := profile(service):
            entries[service] = entry
    if inbox_cutover():
        entries[INBOX_SERVICE]["authentication"] = "passkey-approval"
    return {"ok": True, "services": [
        {"id": key, **{field: value for field, value in entry.items() if field not in {"allowed_accounts", "storage_accounts", "playback_stations", "fleet_targets"}}}
        for key, entry in entries.items()
    ]}


_DISCOVERY_TIMEOUT = 6
_MAX_TOOLS = 400
_MAX_BODY = 1_000_000
_CHAT_HOST = "api.clevertree.chat"
_CHAT_HOST_PATHS = frozenset({"/mcp", "/api/mcp"})


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _is_chat_host(endpoint: str) -> bool:
    parsed = urlsplit(endpoint)
    return (
        parsed.scheme == "https"
        and parsed.netloc == _CHAT_HOST
        and parsed.path.rstrip("/") in _CHAT_HOST_PATHS
        and not parsed.query
        and not parsed.fragment
    )


def _access(tool: dict[str, Any], authentication: str) -> str:
    annotations = tool.get("annotations") if isinstance(tool.get("annotations"), dict) else {}
    read_only = bool(annotations.get("readOnlyHint"))
    scope = str(annotations.get("scope") or "")
    if read_only and scope in {"", "public"}:
        return "public"
    if read_only:
        return "read-only"
    if authentication == "anonymous" and not annotations:
        return "public"
    return "auth"


def _normalize_tool(tool: Any, authentication: str) -> dict[str, str] | None:
    if isinstance(tool, str) and tool.strip():
        access = "public" if authentication == "anonymous" else "auth"
        return {"name": tool.strip()[:128], "description": "", "access": access}
    if not isinstance(tool, dict) or not str(tool.get("name") or "").strip():
        return None
    return {
        "name": str(tool["name"]).strip()[:128],
        "description": str(tool.get("description") or "")[:400],
        "access": _access(tool, authentication),
    }


def _fallback_tools(entry: dict[str, Any]) -> list[dict[str, str]]:
    authentication = str(entry.get("authentication") or "")
    rows: list[dict[str, str]] = []
    for item in entry.get("tools") or []:
        row = _normalize_tool(item, authentication)
        if row:
            rows.append(row)
    return rows


def _parse_mcp_payload(raw: bytes) -> dict[str, Any]:
    text = raw.decode("utf-8", "replace").strip()
    if text.startswith("{"):
        data = json.loads(text)
        if isinstance(data, dict):
            return data
        raise ValueError("invalid_tools_list")
    for line in text.splitlines():
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload.startswith("{"):
            data = json.loads(payload)
            if isinstance(data, dict):
                return data
    raise ValueError("invalid_tools_list")


def _fetch_remote_tools(endpoint: str) -> list[Any]:
    parsed = urlsplit(endpoint)
    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("invalid_endpoint")
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}).encode()
    request = urllib.request.Request(
        endpoint,
        data=payload,
        method="POST",
        headers={
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(request, timeout=_DISCOVERY_TIMEOUT) as response:
        final = urlsplit(response.geturl())
        if final.scheme != "https" or final.netloc != parsed.netloc:
            raise ValueError("redirect_blocked")
        raw = response.read(_MAX_BODY + 1)
    if len(raw) > _MAX_BODY:
        raise ValueError("response_too_large")
    body = _parse_mcp_payload(raw)
    tools = (body.get("result") or {}).get("tools") if isinstance(body.get("result"), dict) else None
    if not isinstance(tools, list):
        raise ValueError("invalid_tools_list")
    return tools


def list_mcp_service_tools(service_id: str = "") -> dict[str, Any]:
    """Public read: live tools/list for one registered endpoint. Never forwards credentials."""
    service_id = str(service_id or "").strip()
    entries = {
        str(row["id"]): row
        for row in list_mcp_services().get("services") or []
        if isinstance(row, dict) and row.get("id")
    }
    entry = entries.get(service_id)
    if not entry:
        return {"ok": False, "error": "unknown_service", "service_id": service_id}
    endpoint = str(entry.get("endpoint") or "").strip()
    authentication = str(entry.get("authentication") or "")
    fallback = _fallback_tools(entry)
    source = "registry"
    remote_error = ""
    tools = fallback
    try:
        if not endpoint:
            raise ValueError("invalid_endpoint")
        if _is_chat_host(endpoint):
            from clevertree_chat import mcp_curation

            live = mcp_curation.tool_schemas()
        else:
            live = _fetch_remote_tools(endpoint)
        normalized = [
            row
            for row in (_normalize_tool(tool, authentication) for tool in live)
            if row
        ][:_MAX_TOOLS]
        tools = normalized
        source = "live"
    except (OSError, TimeoutError, ValueError, urllib.error.URLError, json.JSONDecodeError):
        remote_error = "unreachable"
        tools = fallback
        source = "registry"
    out: dict[str, Any] = {
        "ok": True,
        "service_id": service_id,
        "label": str(entry.get("label") or service_id),
        "endpoint": endpoint,
        "authentication": authentication,
        "source": source,
        "tools": tools,
        "count": len(tools),
        "updated_at": _utc_now(),
    }
    if remote_error:
        out["remote_error"] = remote_error
    return out

"""IRC-gated MCP write sessions (challenge → allow → one-time code → Bearer).

Secrets are stored as sha256 only under ``var/clevertree-live/mcp-auth/``.
"""

from __future__ import annotations

import base64
import fcntl
import hashlib
import json
import logging
import os
import secrets
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from clevertree_chat import inbox_mailbox, inbox_triage, mcp_acl, service_registry

_thread_lock = threading.RLock()
_lock_depth = threading.local()
_log = logging.getLogger(__name__)


@contextmanager
def _lock():
    """Serialize live grant changes, including privileged SSH recovery."""
    with _thread_lock:
        if getattr(_lock_depth, "held", False):
            yield
            return
        fd = os.open(auth_root() / ".lock", os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            _lock_depth.held = True
            yield
        finally:
            _lock_depth.held = False
            os.close(fd)

CHALLENGE_PENDING_TTL_S = 10 * 60
CODE_ISSUED_TTL_S = 5 * 60
SESSION_TTL_S = 4 * 60 * 60
STORAGE_SESSION_TTL_S = 30 * 24 * 60 * 60
# IRC-paired durable auditor Bearer for connectors (Grokbot). Re-pair to rotate.
AUDITOR_DURABLE_TTL_S = 30 * 24 * 60 * 60
BEGIN_RATE_WINDOW_S = 60
BEGIN_RATE_MAX = 8

STATUS_AWAITING = "awaiting_irc"
STATUS_PASSKEY_PENDING = "awaiting_passkey"
STATUS_PASSKEY_APPROVED = "passkey_approved"
STATUS_CODE = "code_issued"
STATUS_COMPLETED = "completed"
STATUS_DENIED = "denied"
STATUS_EXPIRED = "expired"
CHALLENGE_STATES = (
    STATUS_AWAITING, STATUS_PASSKEY_PENDING, STATUS_PASSKEY_APPROVED, STATUS_CODE,
    STATUS_COMPLETED, STATUS_DENIED, STATUS_EXPIRED,
)
AGENT_LABEL_MAX = 64


def _utc_iso(ts: float | None = None) -> str:
    import datetime as dt

    t = ts if ts is not None else time.time()
    return dt.datetime.fromtimestamp(t, tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def auth_root() -> Path:
    root = mcp_acl.live_root() / "mcp-auth"
    root.mkdir(parents=True, exist_ok=True)
    (root / "challenges").mkdir(exist_ok=True)
    (root / "sessions").mkdir(exist_ok=True)
    return root


def _base64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _hash(value: str) -> str:
    return hashlib.sha256((value or "").encode("utf-8")).hexdigest()


def _challenge_path(challenge_id: str) -> Path:
    cid = (challenge_id or "").strip()
    if not cid or "/" in cid or ".." in cid:
        raise ValueError("invalid challenge_id")
    return auth_root() / "challenges" / f"{cid}.json"


def _new_challenge_id() -> str:
    for _ in range(16):
        cid = secrets.token_hex(3)
        if not _challenge_path(cid).exists():
            return cid
    raise RuntimeError("challenge_id_unavailable")


def _session_path(session_id: str) -> Path:
    sid = (session_id or "").strip()
    if not sid or "/" in sid or ".." in sid:
        raise ValueError("invalid session_id")
    return auth_root() / "sessions" / f"{sid}.json"


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, sort_keys=True)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    tmp.replace(path)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def _rate_ok() -> bool:
    path = auth_root() / "begin_rate.json"
    now = time.time()
    with _lock():
        data = _read_json(path) or {"hits": []}
        hits = [float(x) for x in (data.get("hits") or []) if now - float(x) < BEGIN_RATE_WINDOW_S]
        if len(hits) >= BEGIN_RATE_MAX:
            _write_json(path, {"hits": hits})
            return False
        hits.append(now)
        _write_json(path, {"hits": hits})
        return True


def _role_for_account(account: str, requested_role: str = "") -> tuple[str, list[str]]:
    acct = (account or "").strip().lower()
    acl = mcp_acl.load_acl()
    subjects = acl.get("subjects") or {}
    row = subjects.get(acct) or subjects.get(account) or {}
    role = str(row.get("role") or "").strip()
    repos = list(row.get("repos") or ["*"])
    if not role:
        # staff.md administrators default to admin
        try:
            from clevertree_chat.staff_roles import is_administrator_nick

            if is_administrator_nick(acct):
                role = "admin"
                repos = ["*"]
        except Exception:
            pass
    if not role:
        role = "admin"
        repos = ["*"]
    want = (requested_role or "").strip().lower()
    order = ["auditor", "repo_reviewer", "all_repos_reviewer", "admin"]
    if want in order and want in mcp_acl.ROLES:
        # Narrow only (never escalate above ACL row)
        cur = role if role in order else "admin"
        if order.index(want) <= order.index(cur):
            role = want
    if role not in mcp_acl.ROLES or role == "anonymous":
        role = "admin"
    return role, repos


def _audit(record: dict[str, Any], event: str, *, source_id: str = "") -> None:
    if not record.get("public"):
        return
    receipt = record.get("challenge_id")
    service = record.get("service_id") or "clevertree-curation"
    role = record.get("requested_role")
    key = f"{source_id or receipt}.{event}"
    events = record.setdefault("audit_pending", {})
    events[key] = {
        "message": f"MCP auth {event} id={receipt} service={service} role={role} event={key}",
        "at": time.time(),
    }


def _store_challenge(path: Path, record: dict[str, Any], event: str) -> None:
    _audit(record, event)
    _write_json(path, record)


def _pending_receipts() -> list[tuple[float, str, str]]:
    result = []
    for folder in ("challenges", "sessions"):
        for path in (auth_root() / folder).glob("*.json"):
            row = _read_json(path) or {}
            result.extend((event["at"], key, event["message"]) for key, event in row.get("audit_pending", {}).items())
    return sorted(result)


def acknowledge_receipt(message: str) -> None:
    # Called only for an IRC echo from the connected bridge's own nick.
    key = message.rpartition(" event=")[2]
    if not key:
        return
    source, _, _ = key.partition(".")
    if len(source) not in (6, 12, 32) or any(ch not in "0123456789abcdef" for ch in source):
        return
    path = _challenge_path(source) if len(source) in (6, 12) else _session_path(source)
    with _lock():
        row = _read_json(path) or {}
        events = row.get("audit_pending", {})
        if events.get(key, {}).get("message") == message:
            del events[key]
            _write_json(path, row)


def publish_auth_receipt(bridge, attempted: dict[str, float]) -> None:
    if not bridge or not bridge.can_publish_auth_receipt():
        return
    with _lock():
        receipts = _pending_receipts()
    now = time.monotonic()
    for key, at in list(attempted.items()):
        if now - at >= 30:
            del attempted[key]
    # Rate-limit reconnect backlogs and wait for an echo before retrying.
    for _, key, message in receipts:
        if key not in attempted:
            client = bridge._client
            if client:
                client.privmsg("#staff", message)
                attempted[key] = now
            break


def start_audit_worker() -> None:
    def work():
        from clevertree_chat.irc_bridge import get_bridge

        attempted: dict[str, float] = {}
        while True:
            try:
                publish_auth_receipt(get_bridge(), attempted)
            except Exception:
                _log.warning("Could not publish Relay authentication receipts")
            time.sleep(2)

    threading.Thread(target=work, name="mcp-auth-audit", daemon=True).start()


def _notify_admins_pending(challenge: dict[str, Any]) -> None:
    """Best-effort IRC PM to administrators (no code yet)."""
    try:
        from clevertree_chat.irc_bridge import get_bridge
        from clevertree_chat.staff_roles import load_staff_config

        bridge = get_bridge()
        if bridge is None or bridge._client is None:  # noqa: SLF001
            return
        cfg = load_staff_config()
        cid = challenge.get("challenge_id")
        label = challenge.get("agent_label") or "agent"
        durable = " DURABLE-auditor-pair(~30d)" if challenge.get("durable") else ""
        msg = (
            f"MCP auth request id={cid} agent={label} role={challenge.get('requested_role')}"
            f"{durable}. "
            f"PM me: !mcp allow {cid}   or   !mcp deny {cid} "
            f"(SASL administrator required). Code appears here + Fleet UI after allow."
        )
        for nick in cfg.administrators:
            try:
                bridge._client.privmsg(nick, msg)  # noqa: SLF001
            except Exception:
                pass
    except Exception:
        pass


def _notify_admin_code(account: str, challenge: dict[str, Any], code: str) -> None:
    try:
        from clevertree_chat.irc_bridge import get_bridge

        bridge = get_bridge()
        if bridge is None or bridge._client is None:  # noqa: SLF001
            return
        cid = challenge.get("challenge_id")
        msg = (
            f"MCP auth code for id={cid}: {code}  "
            f"(paste to agent via mcp_auth_complete; also Staff MCP Auth panel). "
            f"Expires soon; single use."
        )
        bridge._client.privmsg(account, msg)  # noqa: SLF001
    except Exception:
        pass


def _durable_auditor_path() -> Path:
    return auth_root() / "durable-auditor.json"


def load_durable_auditor() -> dict[str, Any] | None:
    with _lock():
        data = _read_json(_durable_auditor_path())
    if not data:
        return None
    exp = float(data.get("expires_epoch") or 0)
    if exp and time.time() > exp:
        return None
    if data.get("revoked"):
        return None
    return data


def resolve_durable_auditor_token(token: str) -> dict[str, Any] | None:
    """Match a paired durable auditor Bearer (hash compare)."""
    raw = (token or "").strip()
    if not raw.startswith("ctaud_"):
        return None
    data = load_durable_auditor()
    if not data:
        return None
    if data.get("token_hash") != _hash(raw):
        return None
    label = str(data.get("agent_label") or data.get("subject") or "grok-auditor")
    return {
        "subject": label,
        "role": "auditor",
        "repos": [],
        "authenticated": True,
        "auth_via": "auditor_pair",
        "agent_label": label,
        "expires_at": data.get("expires_at"),
        "paired_by": data.get("paired_by"),
    }


def revoke_durable_auditor() -> dict[str, Any]:
    with _lock():
        path = _durable_auditor_path()
        data = _read_json(path) or {}
        if not data:
            return {"ok": True, "revoked": False, "hint": "no durable auditor paired"}
        data["revoked"] = True
        data["revoked_at"] = _utc_iso()
        data["token_hash"] = None
        _write_json(path, data)
    return {"ok": True, "revoked": True}


def durable_auditor_status() -> dict[str, Any]:
    data = load_durable_auditor()
    if not data:
        # Distinguish revoked/expired file
        raw = _read_json(_durable_auditor_path()) or {}
        if raw.get("revoked"):
            return {"ok": True, "paired": False, "status": "revoked"}
        if raw:
            return {"ok": True, "paired": False, "status": "expired"}
        return {"ok": True, "paired": False, "status": "none"}
    return {
        "ok": True,
        "paired": True,
        "status": "active",
        "agent_label": data.get("agent_label"),
        "expires_at": data.get("expires_at"),
        "paired_by": data.get("paired_by"),
        "paired_at": data.get("paired_at"),
    }


def _mint_durable_auditor_locked(
    *,
    agent_label: str,
    paired_by: str,
    challenge_id: str = "",
) -> dict[str, Any]:
    """Create/rotate durable auditor Bearer. Caller holds ``_lock``."""
    label = (agent_label or "grok-auditor").strip()[:64] or "grok-auditor"
    token = "ctaud_" + secrets.token_urlsafe(32)
    now = time.time()
    row = {
        "token_hash": _hash(token),
        "agent_label": label,
        "subject": label,
        "role": "auditor",
        "paired_by": (paired_by or "").strip().lower(),
        "challenge_id": challenge_id or None,
        "paired_at": _utc_iso(now),
        "expires_at": _utc_iso(now + AUDITOR_DURABLE_TTL_S),
        "expires_epoch": now + AUDITOR_DURABLE_TTL_S,
        "revoked": False,
    }
    _write_json(_durable_auditor_path(), row)
    return {
        "ok": True,
        "access_token": token,
        "token_type": "Bearer",
        "expires_in": AUDITOR_DURABLE_TTL_S,
        "expires_at": row["expires_at"],
        "role": "auditor",
        "subject": label,
        "agent_label": label,
        "auth_via": "auditor_pair",
        "durable": True,
        "how": (
            "Store this Bearer on the Grok connector as the auditor token. "
            "Re-pair before expiry (or after !mcp revoke-auditor) with "
            "mcp_auth_begin durable=true requested_role=auditor."
        ),
    }


def _agent_label(value: object, service_id: str) -> str:
    if service_id and service_id not in (*service_registry.CURRICULUM_SERVICES, *service_registry.TICKET_SERVICES):
        return service_id
    if not isinstance(value, str):
        return service_id or "agent"
    printable = "".join(char if char.isprintable() else " " for char in value)
    return " ".join(printable.split())[:AGENT_LABEL_MAX].rstrip() or service_id or "agent"


def begin_challenge(
    *,
    agent_label: str = "",
    requested_role: str = "admin",
    durable: bool = False,
    service_id: str = "",
    public: bool = False,
    approval_method: str = "irc",
    device_proof_hash: str = "",
    coordinator_session: str = "",
    allow_mark_read: bool = False,
    allow_mark_unread: bool = False,
) -> dict[str, Any]:
    if not isinstance(allow_mark_unread, bool) or (allow_mark_unread and allow_mark_read is not True):
        return {"ok": False, "error": "invalid_mail_mark_read_request"}
    if not isinstance(allow_mark_read, bool) or (
        allow_mark_read and (service_id != "clevertree-inbox" or approval_method != "passkey" or coordinator_session)
    ):
        return {"ok": False, "error": "invalid_mail_mark_read_request"}
    if approval_method not in ("irc", "passkey"):
        return {"ok": False, "error": "invalid_approval_method"}
    if approval_method == "passkey":
        from clevertree_chat import mcp_passkeys

        if service_id not in service_registry.scoped_services() or not mcp_passkeys.enabled():
            return {"ok": False, "error": "passkeys_unavailable"}
    if requested_role in (service_registry.INBOX_ROLE, service_registry.MAIL_ROLE) and not service_id:
        return {"ok": False, "error": "service_id_required"}
    if service_id and service_id not in service_registry.scoped_services():
        return {"ok": False, "error": "unsupported_auth_service"}
    if service_id in (service_registry.COORDINATOR, *service_registry.TICKET_SERVICES, *service_registry.PRODUCT_WRITE_SERVICES):
        if approval_method != "passkey" or durable:
            return {"ok": False, "error": "passkey_required"}
        if service_id in service_registry.PRODUCT_WRITE_SERVICES and not os.environ.get(service_registry.write_key_env(service_id)):
            return {"ok": False, "error": "scoped_grant_unavailable"}
    if coordinator_session and (
        service_id not in service_registry.COORDINATED_SERVICES
        or len(device_proof_hash) != 64
        or any(ch not in "0123456789abcdef" for ch in device_proof_hash)
    ):
        return {"ok": False, "error": "invalid_device_request"}
    mailbox_revision = None
    if service_id in service_registry.MAIL_SERVICES:
        if approval_method != "passkey" or durable:
            return {"ok": False, "error": "passkey_required"}
        config = inbox_mailbox.scoped_assignment(service_id)
        if config is None:
            return {"ok": False, "error": "scoped_grant_unavailable"}
        mailbox_revision = inbox_mailbox.scoped_revision(service_id, config)
    if service_id == service_registry.INBOX_SERVICE and (durable or inbox_triage.queue() is None):
        return {"ok": False, "error": "scoped_grant_unavailable"}
    if not _rate_ok():
        return {"ok": False, "error": "rate_limited", "hint": "Wait before mcp_auth_begin again"}
    now = time.time()
    role = (requested_role or "admin").strip().lower() or "admin"
    want_durable = bool(durable)
    if want_durable:
        # Durable pairing is auditor-only (long-lived connector secret).
        role = "auditor"
    if role not in {"admin", "repo_reviewer", "all_repos_reviewer", "auditor"}:
        role = "admin"
    proof = secrets.token_urlsafe(32) if service_id and not coordinator_session else ""
    if service_id:
        role = service_registry.role(service_id)
    challenge = {
        "challenge_id": "",
        "service_id": service_id,
        "public": bool(public or service_id),
        "request_proof_hash": device_proof_hash if coordinator_session else (_hash(proof) if proof else None),
        "coordinator_session": coordinator_session or None,
        "status": STATUS_PASSKEY_PENDING if approval_method == "passkey" else STATUS_AWAITING,
        "approval_method": approval_method,
        "mail_mark_read": allow_mark_read,
        "mail_mark_unread": allow_mark_unread,
        "mailbox_revision": mailbox_revision,
        "gateway_policy": _gateway_revision(service_registry.profile(service_id)) if service_id in (*service_registry.PRODUCT_WRITE_SERVICES, *service_registry.TICKET_SERVICES) else None,
        "passkey_challenge": secrets.token_urlsafe(32) if approval_method == "passkey" else None,
        "agent_label": _agent_label(agent_label, service_id),
        "requested_role": role,
        "durable": want_durable,
        "created_at": _utc_iso(now),
        "expires_at": _utc_iso(now + CHALLENGE_PENDING_TTL_S),
        "expires_epoch": now + CHALLENGE_PENDING_TTL_S,
        "allowed_by": None,
        "code_hash": None,
        "code_expires_epoch": None,
    }
    with _lock():
        if approval_method == "irc" and inbox_cutover() and _legacy_inbox(challenge):
            return {"ok": False, "error": "passkey_required"}
        try:
            cid = _new_challenge_id()
        except RuntimeError:
            return {"ok": False, "error": "rate_limited", "hint": "Wait before mcp_auth_begin again"}
        challenge["challenge_id"] = cid
        _store_challenge(_challenge_path(cid), challenge, "requested")
    if approval_method == "irc":
        _notify_admins_pending(challenge)
    how = (
        "Administrator must PM the IRC bridge: !mcp allow "
        f"{cid}  then paste the Fleet UI / IRC code into mcp_auth_complete."
    )
    if approval_method == "passkey":
        how = (
            "Approve this request in Inbox with an enrolled authenticator code, or on the trusted "
            "Relay approval page with a passkey or authenticator code, then redeem with mcp_auth_redeem."
        )
    if service_id == service_registry.CURRICULUM_TOTP_SERVICE:
        how = (
            "Share only approval_url, challenge_id and expires_at. The user chooses an enrolled passkey "
            "or enters a rotating authenticator code on the Relay page. Keep request_proof private. "
            "Poll mcp_auth_status with challenge_id every few seconds. When ready_to_redeem is true "
            "(passkey_approved), call mcp_auth_redeem immediately with challenge_id and request_proof."
        )
    if want_durable:
        how += (
            " This is a DURABLE auditor pair (~30d). "
            "Complete returns a long-lived ctaud_ Bearer for the Grok connector."
        )
    return {
        "ok": True,
        "challenge_id": cid,
        "status": challenge["status"],
        **({"approval_url": f"{mcp_passkeys.PAGE_URL}/{cid}"} if approval_method == "passkey" else {}),
        "expires_at": challenge["expires_at"],
        "agent_label": challenge["agent_label"],
        "requested_role": role,
        "durable": want_durable,
        "how": how,
        **({"service_id": service_id, "request_proof": proof} if proof else {}),
    }


def _expire_challenge(ch: dict[str, Any]) -> dict[str, Any]:
    now = time.time()
    status = ch.get("status")
    if status in {STATUS_COMPLETED, STATUS_DENIED, STATUS_EXPIRED}:
        return ch
    exp = float(ch.get("expires_epoch") or 0)
    code_exp = ch.get("code_expires_epoch")
    if status in {STATUS_AWAITING, STATUS_PASSKEY_PENDING, STATUS_PASSKEY_APPROVED} and exp and now > exp:
        ch["status"] = STATUS_EXPIRED
    elif status == STATUS_CODE and code_exp and now > float(code_exp):
        ch["status"] = STATUS_EXPIRED
    return ch


def get_challenge(challenge_id: str) -> dict[str, Any] | None:
    try:
        path = _challenge_path(challenge_id)
    except ValueError:
        return None
    with _lock():
        ch = _read_json(path)
        if not ch:
            return None
        before = ch.get("status")
        _expire_challenge(ch)
        if before != ch.get("status"):
            _write_json(path, ch)
        return ch


def challenge_status(challenge_id: str) -> dict[str, Any]:
    ch = get_challenge(challenge_id)
    if not ch:
        return {"ok": False, "error": "not_found", "challenge_id": challenge_id}
    # Never return code or hashes to MCP clients
    return {
        "ok": True,
        "challenge_id": ch.get("challenge_id"),
        "status": ch.get("status"),
        "ready_to_redeem": ch.get("status") == STATUS_PASSKEY_APPROVED,
        "agent_label": ch.get("agent_label"),
        "requested_role": ch.get("requested_role"),
        "expires_at": ch.get("expires_at"),
        "allowed_by": ch.get("allowed_by"),
        "durable": bool(ch.get("durable")),
        "code_issued": ch.get("status") == STATUS_CODE,
    }


def allow_challenge(challenge_id: str, *, account: str) -> dict[str, Any]:
    acct = (account or "").strip().lower()
    if not acct:
        return {"ok": False, "error": "account_required"}
    with _lock():
        ch = get_challenge(challenge_id)
        if not ch:
            return {"ok": False, "error": "not_found", "challenge_id": challenge_id}
        if ch.get("status") == STATUS_EXPIRED:
            return {"ok": False, "error": "expired", "challenge_id": challenge_id}
        if inbox_cutover() and _legacy_inbox(ch):
            return {"ok": False, "error": "passkey_required"}
        if ch.get("status") != STATUS_AWAITING:
            return {
                "ok": False,
                "error": "invalid_status",
                "status": ch.get("status"),
                "challenge_id": challenge_id,
            }
        code = secrets.token_hex(4).upper()  # 8 hex chars
        now = time.time()
        ch["status"] = STATUS_CODE
        ch["allowed_by"] = acct
        ch["code_hash"] = _hash(code)
        ch["fleet_code"] = code  # Fleet UI banner (loopback); cleared on complete
        ch["code_expires_epoch"] = now + CODE_ISSUED_TTL_S
        ch["expires_at"] = _utc_iso(now + CODE_ISSUED_TTL_S)
        ch["expires_epoch"] = now + CODE_ISSUED_TTL_S
        _store_challenge(_challenge_path(challenge_id), ch, "approved")
    _notify_admin_code(acct, ch, code)
    return {
        "ok": True,
        "challenge_id": challenge_id,
        "status": STATUS_CODE,
        "code": code,
        "expires_at": ch["expires_at"],
    }


def deny_challenge(challenge_id: str, *, account: str) -> dict[str, Any]:
    acct = (account or "").strip().lower()
    with _lock():
        ch = get_challenge(challenge_id)
        if not ch:
            return {"ok": False, "error": "not_found"}
        if ch.get("status") not in {STATUS_AWAITING, STATUS_CODE, STATUS_PASSKEY_PENDING, STATUS_PASSKEY_APPROVED}:
            return {"ok": False, "error": "invalid_status", "status": ch.get("status")}
        if inbox_cutover() and ch.get("service_id") in service_registry.scoped_services():
            return {"ok": False, "error": "passkey_required"}
        ch["status"] = STATUS_DENIED
        ch["denied_by"] = acct
        _store_challenge(_challenge_path(challenge_id), ch, "denied")
    return {"ok": True, "challenge_id": challenge_id, "status": STATUS_DENIED}


def _mint_session_locked(
    account: str,
    *,
    role: str,
    repos: list[str],
    agent_label: str = "",
    challenge_id: str = "",
    auth_via: str = "irc_session",
    mailbox_revision: str | None = None,
    mailbox_account: str | None = None,
    inbox_account: str | None = None,
    approver_credential: str | None = None,
    service_id: str | None = None,
    gateway_account: str | None = None,
    gateway_policy: str | None = None,
    remember_mac: bool = False,
    mail_mark_read: bool = False,
    mail_mark_unread: bool = False,
) -> dict[str, Any]:
    """Create a live Bearer session. Caller holds ``_lock``."""
    acct = (account or "").strip().lower()
    if service_id not in (*service_registry.TICKET_SERVICES, "clevertree-inbox"):
        _revoke_account_sessions_locked(acct, include_inbox=False)
    ttl = STORAGE_SESSION_TTL_S if service_id == service_registry.STORAGE_SERVICE else SESSION_TTL_S
    token = "ctmcp_" + secrets.token_urlsafe(32)
    sid = uuid.uuid4().hex
    now = time.time()
    session = {
        "session_id": sid,
        "token_hash": _hash(token),
        "subject": acct,
        "role": role,
        "repos": repos,
        "challenge_id": challenge_id or None,
        "agent_label": agent_label or None,
        "auth_via": auth_via,
        "mailbox_revision": mailbox_revision,
        "mailbox_account": mailbox_account,
        "inbox_account": inbox_account,
        "mail_mark_read": mail_mark_read,
        "mail_mark_unread": mail_mark_unread,
        "created_at": _utc_iso(now),
        "expires_at": _utc_iso(now + ttl),
        "expires_epoch": now + ttl,
        "revoked": False,
        "approver_credential": approver_credential,
        "service_id": service_id,
        "gateway_account": gateway_account,
        "gateway_policy": gateway_policy,
    }
    remembered = {}
    if remember_mac:
        credential = "ctinbox_" + secrets.token_urlsafe(32)
        session.update(remember_hash=_hash(credential), remember_until_epoch=now + INBOX_REMEMBER_TTL_S)
        remembered["remember_credential"] = credential
    _write_json(_session_path(sid), session)
    return {
        **remembered,
        "ok": True,
        "access_token": token,
        "token_type": "Bearer",
        "expires_in": ttl,
        "expires_at": session["expires_at"],
        "role": role,
        "subject": acct,
        "session_id": sid,
        "auth_via": auth_via,
        "how": "Pass Authorization: Bearer <access_token> on write tools. Do not publish the token.",
    }


def mint_browser_session(
    account: str,
    *,
    agent_label: str = "browser",
) -> dict[str, Any]:
    """Mint MCP Bearer after room Identity unlock (admin NickServ / reclaim).

    No ``!mcp allow`` UI — unlock already proved the administrator account.
    Soft-claim / non-admin nicks are rejected.
    """
    acct = (account or "").strip().lower()
    if not acct:
        return {"ok": False, "error": "account_required"}
    try:
        from clevertree_chat.staff_roles import is_administrator_nick

        if not is_administrator_nick(acct):
            return {"ok": False, "error": "admin_required"}
    except Exception:
        if acct != "clevertree":
            return {"ok": False, "error": "admin_required"}
    role, repos = _role_for_account(acct, "admin")
    if role != "admin":
        return {"ok": False, "error": "admin_required"}
    with _lock():
        out = _mint_session_locked(
            acct,
            role=role,
            repos=repos,
            agent_label=agent_label or "browser",
            auth_via="browser_unlock",
        )
    return out


def complete_challenge(challenge_id: str, code: str, *, request_proof: str = "") -> dict[str, Any]:
    raw_code = (code or "").strip().upper()
    if not raw_code:
        return {"ok": False, "error": "code_required"}
    with _lock():
        ch = get_challenge(challenge_id)
        if not ch:
            return {"ok": False, "error": "not_found", "challenge_id": challenge_id}
        if ch.get("status") == STATUS_EXPIRED:
            return {"ok": False, "error": "expired"}
        if inbox_cutover() and _legacy_inbox(ch):
            return {"ok": False, "error": "passkey_required"}
        if ch.get("status") != STATUS_CODE:
            return {"ok": False, "error": "invalid_status", "status": ch.get("status")}
        if ch.get("service_id") and (
            not request_proof or not secrets.compare_digest(
                _hash(request_proof), str(ch.get("request_proof_hash") or "")
            )
        ):
            return {"ok": False, "error": "invalid_request_proof"}
        if not secrets.compare_digest(_hash(raw_code), str(ch.get("code_hash") or "")):
            return {"ok": False, "error": "invalid_code"}
        account = str(ch.get("allowed_by") or "").strip().lower()
        role, repos = _role_for_account(account, str(ch.get("requested_role") or "admin"))
        if ch.get("service_id") == service_registry.INBOX_SERVICE:
            entry = service_registry.SERVICES[service_registry.INBOX_SERVICE]
            minted = _mint_session_locked(
                entry["subject"],
                role=service_registry.INBOX_ROLE,
                repos=[],
                challenge_id=challenge_id,
                auth_via="inbox_service",
            )
            ch.update(
                status=STATUS_COMPLETED,
                completed_at=_utc_iso(),
                session_id=minted["session_id"],
                code_hash=None,
                fleet_code=None,
                request_proof_hash=None,
            )
            _store_challenge(_challenge_path(challenge_id), ch, "active")
        elif ch.get("durable") and role == "auditor":
            minted = _mint_durable_auditor_locked(
                agent_label=str(ch.get("agent_label") or "grok-auditor"),
                paired_by=account,
                challenge_id=challenge_id,
            )
            ch["status"] = STATUS_COMPLETED
            ch["completed_at"] = _utc_iso()
            ch["session_id"] = None
            ch["durable"] = True
            ch["code_hash"] = None  # single use
            ch["fleet_code"] = None
            _store_challenge(_challenge_path(challenge_id), ch, "active")
        else:
            minted = _mint_session_locked(
                account,
                role=role,
                repos=repos,
                agent_label=str(ch.get("agent_label") or ""),
                challenge_id=challenge_id,
                auth_via="irc_session",
            )
            ch["status"] = STATUS_COMPLETED
            ch["completed_at"] = _utc_iso()
            ch["session_id"] = minted.get("session_id")
            ch["code_hash"] = None  # single use
            ch["fleet_code"] = None
            _store_challenge(_challenge_path(challenge_id), ch, "active")
    out = dict(minted)
    out["challenge_id"] = challenge_id
    return out


INBOX_REMEMBER_TTL_S = 30 * 24 * 60 * 60


def redeem_passkey_challenge(challenge_id: str, request_proof: str, *, remember_mac: bool = False) -> dict[str, Any]:
    from clevertree_chat import mcp_passkeys

    if not mcp_passkeys.enabled():
        return {"ok": False, "error": "passkeys_unavailable"}
    if not isinstance(challenge_id, str) or not mcp_passkeys.CHALLENGE_ID.fullmatch(challenge_id):
        return {"ok": False, "error": "not_found"}
    with _lock():
        ch = get_challenge(challenge_id) or {}
        if ch.get("status") != STATUS_PASSKEY_APPROVED or ch.get("service_id") not in service_registry.scoped_services():
            return {"ok": False, "error": "invalid_status", "status": ch.get("status")}
        if not isinstance(request_proof, str) or not secrets.compare_digest(
            _hash(request_proof), ch.get("request_proof_hash") or ""
        ):
            return {"ok": False, "error": "invalid_request_proof"}
        service_id = ch["service_id"]
        if service_id in service_registry.CURRICULUM_SERVICES:
            active = mcp_passkeys.active_credential(ch.get("approver_credential"), curriculum_service=service_id)
        else:
            active = mcp_passkeys._administrator(ch.get("allowed_by", "")) and mcp_passkeys.active_credential(ch.get("approver_credential"))
        if not active:
            return {"ok": False, "error": "approval_revoked"}
        if not isinstance(remember_mac, bool) or (remember_mac and service_id != "clevertree-inbox"):
            return {"ok": False, "error": "invalid_remember_request"}
        mailbox_revision = ch.get("mailbox_revision")
        is_mailbox = service_id in service_registry.MAIL_SERVICES
        mailbox_account = None
        if is_mailbox:
            config = inbox_mailbox.scoped_assignment(service_id)
            if config is None or inbox_mailbox.scoped_revision(service_id, config) != mailbox_revision:
                return {"ok": False, "error": "mailbox_access_unavailable"}
            mailbox_account = config[0]
            if mailbox_account is not None and mailbox_account != ch.get("allowed_by"):
                return {"ok": False, "error": "approval_revoked"}
        profile = service_registry.profile(service_id)
        if not profile or not service_registry.account_allowed(service_id, ch.get("allowed_by", "")):
            return {"ok": False, "error": "scoped_grant_unavailable"}
        role = service_registry.role(service_id)
        gateway = role in (service_registry.GATEWAY_ROLE, *service_registry.TICKET_ROLES)
        account = ch["allowed_by"] if gateway else None
        if gateway and ch.get("gateway_policy") != _gateway_revision(profile):
            return {"ok": False, "error": "gateway_policy_changed"}
        subject = f'{profile["subject"]}:{account}' if gateway else profile["subject"]
        source = {
            service_registry.INBOX_ROLE: "inbox_service",
            service_registry.MAIL_ROLE: "mailbox_service",
            service_registry.COORDINATOR_ROLE: "coordinator_service",
            service_registry.GATEWAY_ROLE: "gateway_service",
            service_registry.STORAGE_ROLE: "storage_service",
            service_registry.PLAYBACK_ROLE: "playback_service",
            service_registry.FLEET_ROLE: "fleet_service",
        }[role]
        from clevertree_chat.mcp_acl import inbox_access

        access = inbox_access(mailbox_account) if mailbox_account else "write"
        if is_mailbox and mailbox_account and access not in {"read", "write"}:
            return {"ok": False, "error": "mailbox_access_unavailable"}
        can_write = access == "write"
        minted = _mint_session_locked(
            subject, role=role, repos=[], challenge_id=challenge_id, auth_via=source,
            mailbox_revision=mailbox_revision, mailbox_account=mailbox_account, approver_credential=ch["approver_credential"],
            service_id=service_id, gateway_account=account, gateway_policy=ch.get("gateway_policy"),
            inbox_account=ch.get("allowed_by") if service_id == "clevertree-inbox" else None,
            remember_mac=remember_mac,
            mail_mark_read=can_write and service_id == "clevertree-inbox" and ch.get("mail_mark_read") is True,
            mail_mark_unread=can_write and service_id == "clevertree-inbox" and ch.get("mail_mark_unread") is True,
        )
        minted["inbox_access"] = access if is_mailbox else ""
        if service_id == service_registry.FLEET_SERVICE:
            minted["fleet_targets"] = profile["fleet_targets"]
        if can_write and service_id == "clevertree-inbox" and ch.get("mail_mark_read") is True:
            minted["mail_mark_read"] = True
        if can_write and service_id == "clevertree-inbox" and ch.get("mail_mark_unread") is True:
            minted["mail_mark_unread"] = True
        ch.update(
            status=STATUS_COMPLETED, completed_at=_utc_iso(), session_id=minted["session_id"],
            request_proof_hash=None,
        )
        _store_challenge(_challenge_path(challenge_id), ch, "active")
    return {**minted, "challenge_id": challenge_id, "status": STATUS_COMPLETED}


def _remembered_inbox_session(remember_credential: str):
    if (
        not isinstance(remember_credential, str)
        or len(remember_credential) != 51
        or not remember_credential.startswith("ctinbox_")
    ):
        return None
    digest = _hash(remember_credential)
    for path in (auth_root() / "sessions").glob("*.json"):
        row = _read_json(path) or {}
        if (
            row.get("service_id") == "clevertree-inbox"
            and row.get("role") == service_registry.MAIL_ROLE
            and not row.get("revoked")
            and secrets.compare_digest(row.get("remember_hash") or "", digest)
        ):
            return path, row
    return None


def resume_inbox(remember_credential: str) -> dict[str, Any]:
    from clevertree_chat import mcp_passkeys

    denied = {"ok": False, "error": "remembered_mac_unavailable"}
    with _lock():
        match = _remembered_inbox_session(remember_credential)
        if match is None:
            return denied
        path, row = match
        now = time.time()
        service = row["service_id"]
        assignment = inbox_mailbox.scoped_assignment(service)
        challenge = _read_json(_challenge_path(row["challenge_id"])) or {}
        approver = challenge.get("allowed_by", "")
        if not mcp_passkeys.enabled():
            return {"ok": False, "error": "passkeys_unavailable"}
        if (
            row["remember_until_epoch"] <= now
            or not mcp_passkeys.active_credential(row.get("approver_credential"))
            or not mcp_passkeys._administrator(approver)
            or not service_registry.account_allowed(service, approver)
            or assignment is None
            or inbox_mailbox.scoped_revision(service, assignment) != row.get("mailbox_revision")
        ):
            _revoke_session(path, row)
            return denied
        token = "ctmcp_" + secrets.token_urlsafe(32)
        lifetime = min(SESSION_TTL_S, row["remember_until_epoch"] - now)
        row.update(token_hash=_hash(token), expires_epoch=now + lifetime,
                   expires_at=_utc_iso(now + lifetime), inbox_account=approver)
        _write_json(path, row)
        from clevertree_chat.mcp_acl import inbox_access

        access = inbox_access(row.get("mailbox_account")) if row.get("mailbox_account") else "write"
        can_write = access == "write"
        return {
            "ok": True, "access_token": token, "role": row["role"], "session_id": row["session_id"],
            "expires_in": lifetime, "expires_at": row["expires_at"],
            "inbox_access": access,
            **({"mail_mark_read": True} if can_write and row.get("mail_mark_read") is True else {}),
            **({"mail_mark_unread": True} if can_write and row.get("mail_mark_unread") is True else {}),
        }


def forget_inbox(remember_credential: str) -> dict[str, Any]:
    with _lock():
        match = _remembered_inbox_session(remember_credential)
        if match is not None:
            _revoke_session(*match)
    return {"ok": True}


def _gateway_revision(profile: dict | None) -> str:
    return _hash(json.dumps(profile, sort_keys=True))


def gateway_grant(token: str, audience: str, *, authority: str = "relay-gateway") -> dict:
    principal = resolve_session_token(token) or {}
    service_id = principal.get("service_id")
    if principal.get("role") != service_registry.GATEWAY_ROLE or service_id not in service_registry.PRODUCT_WRITE_SERVICES:
        return {"active": False}
    profile = service_registry.profile(service_id)
    account = principal.get("gateway_account")
    if (
        not profile or not account or not service_registry.account_allowed(service_id, account)
        or profile.get("audience") != audience or profile.get("authority") != authority
        or principal.get("gateway_policy") != _gateway_revision(profile)
    ):
        return {"active": False}
    return {
        "active": True, "account": account, "repo": audience, "branch": profile.get("branch"),
        **({"tools": profile["tools"]} if service_id in (
            service_registry.MUSIC_IMPORT_SERVICE, service_registry.MUSIC_SONG_CONFIG_SERVICE,
        )
           else {"tool": profile["tools"][0]}),
        "scope": profile["scope"],
    }


def inbox_cutover() -> bool:
    return (auth_root() / "inbox-passkey-required.json").is_file()


def _legacy_inbox(record: dict[str, Any]) -> bool:
    return record.get("approval_method", "irc") != "passkey" and (
        record.get("service_id") in service_registry.scoped_services()
        or str(record.get("agent_label") or "").casefold() == "clevertree inbox"
    )


def enforce_inbox_cutover() -> None:
    """The marker is sticky and authorization checks enforce it even during cleanup."""
    with _lock():
        if not inbox_cutover():
            _write_json(auth_root() / "inbox-passkey-required.json", {"enabled_at": _utc_iso()})
        for path in (auth_root() / "challenges").glob("*.json"):
            ch = _expire_challenge(_read_json(path) or {})
            if _legacy_inbox(ch) and ch.get("status") in {STATUS_AWAITING, STATUS_CODE}:
                _cancel(path, ch)
        for path in (auth_root() / "sessions").glob("*.json"):
            row = _read_json(path) or {}
            if row.get("revoked") or not row:
                continue
            if row.get("subject") == service_registry.SERVICES[service_registry.INBOX_SERVICE]["subject"]:
                if not row.get("approver_credential"):
                    _revoke_session(path, row)


def _cancel(path: Path, challenge: dict[str, Any]) -> None:
    challenge.update(status=STATUS_DENIED, code_hash=None, fleet_code=None,
                     request_proof_hash=None, passkey_challenge=None)
    _store_challenge(path, challenge, "denied")


def _revoke_session(path: Path, row: dict[str, Any]) -> None:
    row["revoked"] = True
    cid = row.get("challenge_id")
    if cid:
        challenge = _read_json(_challenge_path(cid)) or {}
        if challenge.get("public"):
            event = {**challenge, "audit_pending": row.setdefault("audit_pending", {})}
            _audit(event, "revoked", source_id=row["session_id"])
    _write_json(path, row)


def _revoke_account_sessions_locked(account: str, *, include_inbox: bool = True) -> int:
    acct = (account or "").strip().lower()
    n = 0
    root = auth_root() / "sessions"
    for path in root.glob("*.json"):
        data = _read_json(path)
        if not data:
            continue
        same_subject = str(data.get("subject") or "").lower() == acct
        inbox_account = data.get("inbox_account") or data.get("mailbox_account")
        same_inbox = include_inbox and bool(acct) and inbox_account == acct
        if not (same_subject or same_inbox):
            continue
        if data.get("revoked"):
            continue
        _revoke_session(path, data)
        n += 1
    return n


def revoke_sessions(*, account: str) -> dict[str, Any]:
    with _lock():
        n = _revoke_account_sessions_locked(account)
    return {"ok": True, "revoked": n, "subject": (account or "").strip().lower()}


def revoke_inbox_service(service_id: str = service_registry.INBOX_SERVICE) -> dict[str, Any]:
    entry = service_registry.profile(service_id)
    if not entry:
        return {"ok": False, "error": "unsupported_auth_service"}
    with _lock():
        revoked = _revoke_account_sessions_locked(entry["subject"])
        if service_id in (*service_registry.PRODUCT_WRITE_SERVICES, *service_registry.TICKET_SERVICES):
            for path in (auth_root() / "sessions").glob("*.json"):
                row = _read_json(path) or {}
                if row.get("service_id") == service_id and not row.get("revoked"):
                    _revoke_session(path, row)
                    revoked += 1
        canceled = 0
        for path in (auth_root() / "challenges").glob("*.json"):
            challenge = _read_json(path)
            if not challenge or challenge.get("service_id") != service_id:
                continue
            if _expire_challenge(challenge).get("status") not in {STATUS_AWAITING, STATUS_CODE, STATUS_PASSKEY_PENDING, STATUS_PASSKEY_APPROVED}:
                continue
            _cancel(path, challenge)
            canceled += 1
    return {"ok": True, "revoked": revoked, "canceled": canceled}


def list_admin_status(*, account: str) -> dict[str, Any]:
    """Pending challenges + active sessions for IRC !mcp status (no secrets)."""
    acct = (account or "").strip().lower()
    pending = []
    with _lock():
        for path in (auth_root() / "challenges").glob("*.json"):
            ch = _expire_challenge(_read_json(path) or {})
            if not ch:
                continue
            if ch.get("status") in {STATUS_AWAITING, STATUS_CODE, STATUS_PASSKEY_PENDING, STATUS_PASSKEY_APPROVED}:
                pending.append(
                    {
                        "challenge_id": ch.get("challenge_id"),
                        "status": ch.get("status"),
                        "agent_label": ch.get("agent_label"),
                        "durable": bool(ch.get("durable")),
                        "expires_at": ch.get("expires_at"),
                        "allowed_by": ch.get("allowed_by"),
                    }
                )
                _write_json(path, ch)
        sessions = []
        now = time.time()
        for path in (auth_root() / "sessions").glob("*.json"):
            s = _read_json(path)
            if not s or s.get("revoked"):
                continue
            if str(s.get("subject") or "").lower() != acct:
                continue
            if float(s.get("expires_epoch") or 0) < now:
                continue
            sessions.append(
                {
                    "session_id": s.get("session_id"),
                    "role": s.get("role"),
                    "expires_at": s.get("expires_at"),
                    "agent_label": s.get("agent_label"),
                }
            )
    return {"ok": True, "pending": pending, "sessions": sessions}


def resolve_session_token(token: str) -> dict[str, Any] | None:
    """Return principal dict if token matches a live session."""
    raw = (token or "").strip()
    if not raw.startswith("ctmcp_"):
        return None
    th = _hash(raw)
    with _lock():
        for path in (auth_root() / "sessions").glob("*.json"):
            s = _read_json(path)
            if not s or s.get("revoked"):
                continue
            if s.get("token_hash") != th:
                continue
            return _session_principal(s)
    return None


def _session_principal(s: dict[str, Any]) -> dict[str, Any] | None:
    if s.get("revoked") or float(s.get("expires_epoch") or 0) < time.time():
        return None
    if s.get("role") in (service_registry.COORDINATOR_ROLE, service_registry.GATEWAY_ROLE, *service_registry.TICKET_ROLES) or (
        s.get("role") in (service_registry.INBOX_ROLE, service_registry.MAIL_ROLE) and inbox_cutover()
    ):
        from clevertree_chat.mcp_passkeys import active_credential

        service_id = s.get("service_id")
        if service_id in service_registry.CURRICULUM_SERVICES:
            active = active_credential(s.get("approver_credential"), curriculum_service=service_id)
        else:
            active = active_credential(s.get("approver_credential"))
        if not active:
            return None
    return {
        "subject": s.get("subject") or "",
        "role": s.get("role") or "admin",
        "repos": list(s.get("repos") or ["*"]),
        "authenticated": True,
        "auth_via": s.get("auth_via") or "irc_session",
        "mailbox_revision": s.get("mailbox_revision"),
        "mailbox_account": s.get("mailbox_account"),
        "inbox_account": s.get("inbox_account") or s.get("mailbox_account"),
        **({"mail_mark_read": True} if s.get("mail_mark_read") is True else {}),
        **({"mail_mark_unread": True} if s.get("mail_mark_unread") is True else {}),
        "session_id": s.get("session_id"),
        "service_id": s.get("service_id"),
        "gateway_account": s.get("gateway_account"),
        "gateway_policy": s.get("gateway_policy"),
        "agent_label": s.get("agent_label") or "",
    }


def fleet_snapshot() -> dict[str, Any]:
    """Rows for Staff/Fleet auth panels (includes code only while code_issued)."""
    rows = []
    with _lock():
        for path in sorted((auth_root() / "challenges").glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            ch = _expire_challenge(_read_json(path) or {})
            if not ch:
                continue
            status = ch.get("status")
            if status not in {STATUS_AWAITING, STATUS_CODE, STATUS_PASSKEY_PENDING, STATUS_PASSKEY_APPROVED}:
                continue
            _write_json(path, ch)
            row = {
                "challenge_id": ch.get("challenge_id"),
                "status": status,
                "agent_label": ch.get("agent_label"),
                "requested_role": ch.get("requested_role"),
                "durable": bool(ch.get("durable")),
                "expires_at": ch.get("expires_at"),
                "allowed_by": ch.get("allowed_by"),
            }
            # Fleet UI / room panel — plaintext code only while issued.
            # Never expose code_hash or other challenge internals.
            if status == STATUS_CODE and ch.get("fleet_code"):
                row["code"] = ch.get("fleet_code")
            rows.append(row)
            if len(rows) >= 10:
                break
    return {"ok": True, "challenges": rows, "ts": _utc_iso()}


def room_auth_codes_snapshot() -> dict[str, Any]:
    """Allowlisted challenge rows for room ``mcp_auth_codes`` (no internal fields)."""
    snap = fleet_snapshot()
    allowed = {
        "challenge_id",
        "status",
        "agent_label",
        "requested_role",
        "durable",
        "expires_at",
        "allowed_by",
        "code",
    }
    clean = []
    for row in snap.get("challenges") or []:
        if not isinstance(row, dict):
            continue
        out = {k: row[k] for k in allowed if k in row}
        # Code only for code_issued rows; strip if status drifted.
        if out.get("status") != STATUS_CODE:
            out.pop("code", None)
        elif "code" in out and not str(out.get("code") or "").strip():
            out.pop("code", None)
        clean.append(out)
    return {"ok": True, "challenges": clean, "ts": snap.get("ts") or _utc_iso()}


def handle_room_command(
    *,
    visitor: str,
    nick: str,
    body: str,
    topic: str = "",
) -> dict[str, Any] | None:
    """Handle ``!mcp …`` from the Fleet/room WS path for an unlocked admin.

    IRC bridge auth uses SASL account-tags; room posts often lack those tags
    (visitor nick races). After Identity unlock the host claim is enough.
    Returns a result dict (with ``reply``) when consumed, else None.
    """
    text = (body or "").strip()
    lower = text.lower()
    if not lower.startswith("!mcp"):
        return None
    from clevertree_chat.nick_claims import (
        is_administrator_display_nick,
        load_claim,
        sanitize_nick,
    )

    try:
        clean = sanitize_nick(nick, allow_reserved_admin=True)
    except ValueError:
        return {
            "ok": False,
            "handled": True,
            "reply": "mcp auth: invalid nick.",
        }
    if not is_administrator_display_nick(clean):
        return {
            "ok": False,
            "handled": True,
            "reply": "mcp auth: SASL administrator required.",
        }
    claim = load_claim(clean)
    if (
        not claim
        or not claim.get("locked")
        or str(claim.get("visitor") or "") != str(visitor or "")
    ):
        return {
            "ok": False,
            "handled": True,
            "reply": "mcp auth: unlock Identity as administrator first.",
        }
    account = clean.lower()
    parts = text.split()
    cmd = (parts[1].lower() if len(parts) > 1 else "status").strip()
    arg = parts[2].strip() if len(parts) > 2 else ""

    if cmd in {"allow", "a"}:
        if not arg:
            return {
                "ok": False,
                "handled": True,
                "reply": "usage: !mcp allow <challenge_id>",
            }
        out = allow_challenge(arg, account=account)
        if out.get("ok"):
            code = str(out.get("code") or "").strip()
            # Channel-safe text — never include code (copy via Staff MCP Auth panel).
            reply = (
                f"allowed {arg} — one-time code in Staff MCP Auth panel "
                f"(and PM). Expires {out.get('expires_at')}."
            )
            if code and code in reply:
                reply = reply.replace(code, "[redacted]")
            return {
                "ok": True,
                "handled": True,
                "challenge_id": arg,
                "code": code,
                "expires_at": out.get("expires_at"),
                "reply": reply,
                "private_reply": (
                    f"allowed {arg} — code={code} "
                    f"(also Staff MCP Auth panel). Expires {out.get('expires_at')}."
                    if code
                    else None
                ),
            }
        return {
            "ok": False,
            "handled": True,
            "reply": f"allow failed: {out.get('error')} status={out.get('status')}",
        }
    if cmd in {"deny", "d"}:
        if not arg:
            return {
                "ok": False,
                "handled": True,
                "reply": "usage: !mcp deny <challenge_id>",
            }
        out = deny_challenge(arg, account=account)
        return {
            "ok": bool(out.get("ok")),
            "handled": True,
            "reply": f"deny: ok={out.get('ok')} error={out.get('error')}",
        }
    if cmd in {"revoke", "r"}:
        if arg in service_registry.scoped_services():
            if inbox_cutover():
                return {"ok": False, "handled": True, "reply": "Use Relay passkey grant management."}
            out = revoke_inbox_service(arg)
            return {"ok": True, "handled": True, "reply": f"revoked {out['revoked']} {arg} session(s), canceled {out['canceled']} request(s)"}
        if arg in {"auditor", "durable", "pair"}:
            out = revoke_durable_auditor()
            return {
                "ok": True,
                "handled": True,
                "reply": (
                    "revoked durable auditor pair"
                    if out.get("revoked")
                    else "no durable auditor paired"
                ),
            }
        out = revoke_sessions(account=account)
        return {
            "ok": True,
            "handled": True,
            "reply": f"revoked {out.get('revoked')} session(s) for {account}",
        }
    if cmd in {"revoke-auditor", "revoke_auditor"}:
        out = revoke_durable_auditor()
        return {
            "ok": True,
            "handled": True,
            "reply": (
                "revoked durable auditor pair"
                if out.get("revoked")
                else "no durable auditor paired"
            ),
        }
    out = list_admin_status(account=account)
    pending = out.get("pending") or []
    sessions = out.get("sessions") or []
    dur = durable_auditor_status()
    lines = [f"mcp status: pending={len(pending)} sessions={len(sessions)}"]
    if dur.get("paired"):
        lines.append(
            f"  durable-auditor agent={dur.get('agent_label')} "
            f"exp={dur.get('expires_at')} by={dur.get('paired_by')}"
        )
    else:
        lines.append(f"  durable-auditor status={dur.get('status')}")
    for p in pending[:5]:
        lines.append(
            f"  challenge {p.get('challenge_id')} {p.get('status')} "
            f"agent={p.get('agent_label')} exp={p.get('expires_at')}"
        )
    for s_row in sessions[:5]:
        lines.append(
            f"  session {s_row.get('session_id')} role={s_row.get('role')} "
            f"exp={s_row.get('expires_at')}"
        )
    if len(lines) == 1:
        lines.append("  (none)")
    return {"ok": True, "handled": True, "reply": "\n".join(lines), "topic": topic}

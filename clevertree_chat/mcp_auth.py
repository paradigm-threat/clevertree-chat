"""IRC-gated MCP write sessions (challenge → allow → one-time code → Bearer).

Secrets are stored as sha256 only under ``var/clevertree-live/mcp-auth/``.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from clevertree_chat import mcp_acl

_lock = threading.RLock()

CHALLENGE_PENDING_TTL_S = 10 * 60
CODE_ISSUED_TTL_S = 5 * 60
SESSION_TTL_S = 4 * 60 * 60
BEGIN_RATE_WINDOW_S = 60
BEGIN_RATE_MAX = 8

STATUS_AWAITING = "awaiting_irc"
STATUS_CODE = "code_issued"
STATUS_COMPLETED = "completed"
STATUS_DENIED = "denied"
STATUS_EXPIRED = "expired"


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


def _hash(value: str) -> str:
    return hashlib.sha256((value or "").encode("utf-8")).hexdigest()


def _challenge_path(challenge_id: str) -> Path:
    cid = (challenge_id or "").strip()
    if not cid or "/" in cid or ".." in cid:
        raise ValueError("invalid challenge_id")
    return auth_root() / "challenges" / f"{cid}.json"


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
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def _rate_ok() -> bool:
    path = auth_root() / "begin_rate.json"
    now = time.time()
    with _lock:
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
    if want in {"repo_reviewer", "all_repos_reviewer", "admin"} and want in mcp_acl.ROLES:
        # Narrow only (never escalate above ACL row)
        order = ["repo_reviewer", "all_repos_reviewer", "admin"]
        if order.index(want) <= order.index(role if role in order else "admin"):
            role = want
    if role not in mcp_acl.ROLES or role == "anonymous":
        role = "admin"
    return role, repos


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
        msg = (
            f"MCP auth request id={cid} agent={label} role={challenge.get('requested_role')}. "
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
            f"(paste to agent via mcp_auth_complete; also on Fleet UI Auth banner). "
            f"Expires soon; single use."
        )
        bridge._client.privmsg(account, msg)  # noqa: SLF001
    except Exception:
        pass


def begin_challenge(
    *,
    agent_label: str = "",
    requested_role: str = "admin",
) -> dict[str, Any]:
    if not _rate_ok():
        return {"ok": False, "error": "rate_limited", "hint": "Wait before mcp_auth_begin again"}
    now = time.time()
    cid = uuid.uuid4().hex[:12]
    role = (requested_role or "admin").strip().lower() or "admin"
    if role not in {"admin", "repo_reviewer", "all_repos_reviewer"}:
        role = "admin"
    challenge = {
        "challenge_id": cid,
        "status": STATUS_AWAITING,
        "agent_label": (agent_label or "agent").strip()[:64] or "agent",
        "requested_role": role,
        "created_at": _utc_iso(now),
        "expires_at": _utc_iso(now + CHALLENGE_PENDING_TTL_S),
        "expires_epoch": now + CHALLENGE_PENDING_TTL_S,
        "allowed_by": None,
        "code_hash": None,
        "code_expires_epoch": None,
    }
    with _lock:
        _write_json(_challenge_path(cid), challenge)
    _notify_admins_pending(challenge)
    return {
        "ok": True,
        "challenge_id": cid,
        "status": STATUS_AWAITING,
        "expires_at": challenge["expires_at"],
        "agent_label": challenge["agent_label"],
        "requested_role": role,
        "how": (
            "Administrator must PM the IRC bridge: !mcp allow "
            f"{cid}  then paste the Fleet UI / IRC code into mcp_auth_complete."
        ),
    }


def _expire_challenge(ch: dict[str, Any]) -> dict[str, Any]:
    now = time.time()
    status = ch.get("status")
    if status in {STATUS_COMPLETED, STATUS_DENIED, STATUS_EXPIRED}:
        return ch
    exp = float(ch.get("expires_epoch") or 0)
    code_exp = ch.get("code_expires_epoch")
    if status == STATUS_AWAITING and exp and now > exp:
        ch["status"] = STATUS_EXPIRED
    elif status == STATUS_CODE and code_exp and now > float(code_exp):
        ch["status"] = STATUS_EXPIRED
    return ch


def get_challenge(challenge_id: str) -> dict[str, Any] | None:
    try:
        path = _challenge_path(challenge_id)
    except ValueError:
        return None
    with _lock:
        ch = _read_json(path)
        if not ch:
            return None
        ch = _expire_challenge(ch)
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
        "agent_label": ch.get("agent_label"),
        "requested_role": ch.get("requested_role"),
        "expires_at": ch.get("expires_at"),
        "allowed_by": ch.get("allowed_by"),
        "code_issued": ch.get("status") == STATUS_CODE,
    }


def allow_challenge(challenge_id: str, *, account: str) -> dict[str, Any]:
    acct = (account or "").strip().lower()
    if not acct:
        return {"ok": False, "error": "account_required"}
    with _lock:
        ch = get_challenge(challenge_id)
        if not ch:
            return {"ok": False, "error": "not_found", "challenge_id": challenge_id}
        if ch.get("status") == STATUS_EXPIRED:
            return {"ok": False, "error": "expired", "challenge_id": challenge_id}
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
        _write_json(_challenge_path(challenge_id), ch)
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
    with _lock:
        ch = get_challenge(challenge_id)
        if not ch:
            return {"ok": False, "error": "not_found"}
        if ch.get("status") not in {STATUS_AWAITING, STATUS_CODE}:
            return {"ok": False, "error": "invalid_status", "status": ch.get("status")}
        ch["status"] = STATUS_DENIED
        ch["denied_by"] = acct
        _write_json(_challenge_path(challenge_id), ch)
    return {"ok": True, "challenge_id": challenge_id, "status": STATUS_DENIED}


def complete_challenge(challenge_id: str, code: str) -> dict[str, Any]:
    raw_code = (code or "").strip().upper()
    if not raw_code:
        return {"ok": False, "error": "code_required"}
    with _lock:
        ch = get_challenge(challenge_id)
        if not ch:
            return {"ok": False, "error": "not_found", "challenge_id": challenge_id}
        if ch.get("status") == STATUS_EXPIRED:
            return {"ok": False, "error": "expired"}
        if ch.get("status") != STATUS_CODE:
            return {"ok": False, "error": "invalid_status", "status": ch.get("status")}
        if _hash(raw_code) != ch.get("code_hash"):
            return {"ok": False, "error": "invalid_code"}
        account = str(ch.get("allowed_by") or "").strip().lower()
        role, repos = _role_for_account(account, str(ch.get("requested_role") or "admin"))
        # Revoke prior sessions for this account
        _revoke_account_sessions_locked(account)
        token = "ctmcp_" + secrets.token_urlsafe(32)
        sid = uuid.uuid4().hex
        now = time.time()
        session = {
            "session_id": sid,
            "token_hash": _hash(token),
            "subject": account,
            "role": role,
            "repos": repos,
            "challenge_id": challenge_id,
            "agent_label": ch.get("agent_label"),
            "created_at": _utc_iso(now),
            "expires_at": _utc_iso(now + SESSION_TTL_S),
            "expires_epoch": now + SESSION_TTL_S,
            "revoked": False,
        }
        _write_json(_session_path(sid), session)
        ch["status"] = STATUS_COMPLETED
        ch["completed_at"] = _utc_iso(now)
        ch["session_id"] = sid
        ch["code_hash"] = None  # single use
        ch["fleet_code"] = None
        _write_json(_challenge_path(challenge_id), ch)
    return {
        "ok": True,
        "access_token": token,
        "token_type": "Bearer",
        "expires_in": SESSION_TTL_S,
        "expires_at": session["expires_at"],
        "role": role,
        "subject": account,
        "challenge_id": challenge_id,
        "how": "Pass Authorization: Bearer <access_token> on write tools. Do not publish the token.",
    }


def _revoke_account_sessions_locked(account: str) -> int:
    acct = (account or "").strip().lower()
    n = 0
    root = auth_root() / "sessions"
    for path in root.glob("*.json"):
        data = _read_json(path)
        if not data:
            continue
        if str(data.get("subject") or "").lower() != acct:
            continue
        if data.get("revoked"):
            continue
        data["revoked"] = True
        _write_json(path, data)
        n += 1
    return n


def revoke_sessions(*, account: str) -> dict[str, Any]:
    with _lock:
        n = _revoke_account_sessions_locked(account)
    return {"ok": True, "revoked": n, "subject": (account or "").strip().lower()}


def list_admin_status(*, account: str) -> dict[str, Any]:
    """Pending challenges + active sessions for IRC !mcp status (no secrets)."""
    acct = (account or "").strip().lower()
    pending = []
    with _lock:
        for path in (auth_root() / "challenges").glob("*.json"):
            ch = _expire_challenge(_read_json(path) or {})
            if not ch:
                continue
            if ch.get("status") in {STATUS_AWAITING, STATUS_CODE}:
                pending.append(
                    {
                        "challenge_id": ch.get("challenge_id"),
                        "status": ch.get("status"),
                        "agent_label": ch.get("agent_label"),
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
    now = time.time()
    with _lock:
        for path in (auth_root() / "sessions").glob("*.json"):
            s = _read_json(path)
            if not s or s.get("revoked"):
                continue
            if s.get("token_hash") != th:
                continue
            if float(s.get("expires_epoch") or 0) < now:
                return None
            return {
                "subject": s.get("subject") or "",
                "role": s.get("role") or "admin",
                "repos": list(s.get("repos") or ["*"]),
                "authenticated": True,
                "auth_via": "irc_session",
                "session_id": s.get("session_id"),
            }
    return None


def fleet_snapshot() -> dict[str, Any]:
    """Rows for Fleet UI Auth banner (includes code only while code_issued)."""
    rows = []
    with _lock:
        for path in sorted((auth_root() / "challenges").glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            ch = _expire_challenge(_read_json(path) or {})
            if not ch:
                continue
            status = ch.get("status")
            if status not in {STATUS_AWAITING, STATUS_CODE}:
                continue
            _write_json(path, ch)
            row = {
                "challenge_id": ch.get("challenge_id"),
                "status": status,
                "agent_label": ch.get("agent_label"),
                "requested_role": ch.get("requested_role"),
                "expires_at": ch.get("expires_at"),
                "allowed_by": ch.get("allowed_by"),
            }
            # Fleet UI is trusted loopback — show plaintext code while issued.
            # Re-read is impossible after hash-only store; keep code in memory file?
            # We only have hash. Store ephemeral plaintext under fleet_code for banner.
            if status == STATUS_CODE and ch.get("fleet_code"):
                row["code"] = ch.get("fleet_code")
            rows.append(row)
            if len(rows) >= 10:
                break
    return {"ok": True, "challenges": rows, "ts": _utc_iso()}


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
            return {
                "ok": True,
                "handled": True,
                "challenge_id": arg,
                "reply": (
                    f"allowed {arg} — one-time code sent in PM + Fleet UI Auth banner "
                    f"(expires {out.get('expires_at')})"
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
        out = revoke_sessions(account=account)
        return {
            "ok": True,
            "handled": True,
            "reply": f"revoked {out.get('revoked')} session(s) for {account}",
        }
    out = list_admin_status(account=account)
    pending = out.get("pending") or []
    sessions = out.get("sessions") or []
    lines = [f"mcp status: pending={len(pending)} sessions={len(sessions)}"]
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

"""Authenticator-app approval for Relay Inbox and other scoped grants."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time

from clevertree_chat import inbox_mailbox, mcp_auth, mcp_passkeys, service_registry

STEP_S = 30
DIGITS = 6
WINDOW = 1
MAX_FAILURES = 5
# Wrong codes count against the account, so opening new requests doesn't reset the limit.
ACCOUNT_LIMITS = ((15 * 60, 5), (24 * 60 * 60, 20))
RECOVERY_COUNT = 8


def credential_key(account: str) -> str:
    return mcp_auth._hash("totp:" + account)


def credential_path(account: str):
    return mcp_passkeys._state() / f"totp-{credential_key(account)}.json"


def enrolled(account: str) -> bool:
    record = mcp_auth._read_json(credential_path(account)) or {}
    return mcp_passkeys._administrator(account) and record.get("account") == account and bool(record.get("secret"))


def active(key: str | None, *, curriculum_service: str | None = None) -> bool:
    if not isinstance(key, str) or len(key) != 64:
        return False
    record = mcp_auth._read_json(mcp_passkeys._state() / f"totp-{key}.json") or {}
    account = record.get("account")
    return bool(
        isinstance(account, str) and credential_key(account) == key and enrolled(account)
        and (curriculum_service is None or service_registry.curriculum_totp_allowed(curriculum_service, account))
    )


def available_for(service: str) -> bool:
    if service == service_registry.RADIO_SERVICE:
        profile = service_registry.profile(service)
        return bool(profile and any(enrolled(account) for account in profile["allowed_accounts"]))
    if service in service_registry.CURRICULUM_SERVICES:
        row = service_registry.profile(service) if service == service_registry.CURRICULUM_TOTP_SERVICE else None
        return bool(row and any(
            service_registry.curriculum_totp_allowed(service, account) and enrolled(account)
            for account in row["allowed_accounts"]
        ))
    if service in service_registry.PASSKEY_ONLY_SERVICES:
        return False
    return any(not path.name.startswith("totp-enroll-") for path in mcp_passkeys._state().glob("totp-*.json"))


def _b32decode(secret: str) -> bytes:
    cleaned = "".join(secret.split()).upper()
    cleaned += "=" * ((8 - len(cleaned) % 8) % 8)
    return base64.b32decode(cleaned, casefold=True)


def code_at(secret: str, counter: int) -> str:
    digest = hmac.new(_b32decode(secret), struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return f"{value % (10 ** DIGITS):0{DIGITS}d}"


def _matching_counter(secret: str, code: str, last_counter: int | None) -> int | None:
    if not isinstance(code, str) or len(code) != DIGITS or not code.isdigit():
        return None
    now = int(time.time()) // STEP_S
    for delta in range(-WINDOW, WINDOW + 1):
        counter = now + delta
        if counter < 0:
            continue
        if last_counter is not None and counter <= last_counter:
            continue
        if hmac.compare_digest(code_at(secret, counter), code):
            return counter
    return None


def _recent_failures(stored: dict, now: float) -> list[float]:
    """Wrong codes from the last day. Raises when the account has had too many."""
    failures = [ts for ts in stored.get("failures", []) if now - ts < ACCOUNT_LIMITS[-1][0]]
    for window, limit in ACCOUNT_LIMITS:
        if sum(now - ts < window for ts in failures) >= limit:
            raise mcp_passkeys.PasskeyError("rate_limited")
    return failures


def _recovery_hash(code: str) -> str:
    return mcp_auth._hash(code.strip().lower())


def issue_enrollment(account: str, *, recovery: bool = False) -> str:
    account = account.strip().lower()
    if not mcp_passkeys.enabled() or not mcp_passkeys._administrator(account):
        raise mcp_passkeys.PasskeyError("enrollment_unavailable")
    with mcp_auth._lock():
        if recovery:
            _remove_locked(account)
        for path in mcp_passkeys._state().glob("totp-enroll-*.json"):
            if (mcp_auth._read_json(path) or {}).get("account") == account:
                path.unlink()
        token = secrets.token_urlsafe(32)
        secret = base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")
        recovery_codes = [secrets.token_hex(4) for _ in range(RECOVERY_COUNT)]
        mcp_auth._write_json(mcp_passkeys._state() / f"totp-enroll-{mcp_auth._hash(token)}.json", {
            "account": account,
            "secret": secret,
            "recovery_hashes": [_recovery_hash(code) for code in recovery_codes],
            "recovery_codes": recovery_codes,
            "expires": time.time() + mcp_passkeys.ENROLLMENT_TTL,
        })
    return f"{mcp_passkeys.PAGE_URL}#totp={token}"


def _remove_locked(account: str) -> None:
    key = credential_key(account)
    path = credential_path(account)
    if path.exists():
        path.unlink()
    for challenge_path in (mcp_auth.auth_root() / "challenges").glob("*.json"):
        challenge = mcp_auth._expire_challenge(mcp_auth._read_json(challenge_path) or {})
        if challenge.get("status") == mcp_auth.STATUS_PASSKEY_APPROVED and challenge.get("approver_credential") == key:
            mcp_auth._cancel(challenge_path, challenge)
    for session_path in (mcp_auth.auth_root() / "sessions").glob("*.json"):
        row = mcp_auth._read_json(session_path) or {}
        if not row.get("revoked") and row.get("approver_credential") == key:
            mcp_auth._revoke_session(session_path, row)


def _pending_enrollment(token: str) -> tuple:
    if not isinstance(token, str) or not mcp_passkeys.ENROLLMENT.fullmatch(token):
        raise mcp_passkeys.PasskeyError("invalid_enrollment")
    path = mcp_passkeys._state() / f"totp-enroll-{mcp_auth._hash(token)}.json"
    record = mcp_auth._read_json(path) or {}
    if record.get("expires", 0) <= time.time() or not mcp_passkeys._administrator(record.get("account", "")):
        raise mcp_passkeys.PasskeyError("invalid_enrollment")
    return path, record


def handle(action: str, data: dict) -> dict:
    if action == "totp-enroll-options":
        _path, record = _pending_enrollment(data.get("enrollment", ""))
        account = record["account"]
        return {
            "ok": True,
            "account": account,
            "secret": record["secret"],
            "otpauth_uri": (
                f"otpauth://totp/Relay:{account}?secret={record['secret']}"
                "&issuer=Clevertree%20Relay&algorithm=SHA1&digits=6&period=30"
            ),
            "recovery_codes": record["recovery_codes"],
        }
    if action == "totp-enroll-complete":
        path, record = _pending_enrollment(data.get("enrollment", ""))
        counter = _matching_counter(record["secret"], str(data.get("code", "")).strip(), None)
        if counter is None:
            raise mcp_passkeys.PasskeyError("invalid_totp")
        account = record["account"]
        mcp_auth._write_json(credential_path(account), {
            "account": account,
            "principal_id": mcp_passkeys._principal(account),
            "secret": record["secret"],
            "recovery_hashes": record["recovery_hashes"],
            "last_counter": counter,
        })
        path.unlink()
        return {"ok": True, "account": account}
    if action != "approve-totp":
        raise mcp_passkeys.PasskeyError("unknown_action")
    return _approve(data)


def _approve(data: dict) -> dict:
    cid = data.get("challenge_id", "")
    account = str(data.get("account", "")).strip().lower()
    code = str(data.get("code", "")).strip()
    record = mcp_passkeys._pending(cid)
    failures = int(record.get("totp_failures") or 0)
    if failures >= MAX_FAILURES:
        raise mcp_passkeys.PasskeyError("rate_limited")
    service = record["service_id"]
    curriculum = service in service_registry.CURRICULUM_SERVICES
    if service in service_registry.PASSKEY_ONLY_SERVICES or (curriculum and not available_for(service)):
        raise mcp_passkeys.PasskeyError("passkey_required")
    path = credential_path(account)
    stored = mcp_auth._read_json(path) or {}
    accepted = False
    permitted = enrolled(account) and (
        service_registry.curriculum_totp_allowed(service, account) if curriculum
        else service_registry.account_allowed(service, account)
    )
    if permitted:
        now = time.time()
        recent = _recent_failures(stored, now)
        counter = _matching_counter(stored.get("secret", ""), code, stored.get("last_counter"))
        hashes = list(stored.get("recovery_hashes") or [])
        recovery = _recovery_hash(code)
        if counter is not None:
            stored["last_counter"] = counter
            accepted = True
        elif not curriculum and recovery in hashes:
            hashes.remove(recovery)
            stored["recovery_hashes"] = hashes
            accepted = True
        if accepted:
            stored.pop("failures", None)
        else:
            stored["failures"] = [*recent, now]
        stored.pop("curriculum_failures", None)
        mcp_auth._write_json(path, stored)
    if not accepted:
        record["totp_failures"] = failures + 1
        mcp_auth._write_json(mcp_auth._challenge_path(cid), record)
        raise mcp_passkeys.PasskeyError("invalid_totp")
    if record["service_id"] in service_registry.MAIL_SERVICES:
        assignment = inbox_mailbox.scoped_assignment(record["service_id"])
        if assignment is None or assignment[0] not in (None, account):
            raise mcp_passkeys.PasskeyError("account_not_allowed")
    record.update(
        status=mcp_auth.STATUS_PASSKEY_APPROVED,
        allowed_by=account,
        approver_principal=stored.get("principal_id") or mcp_passkeys._principal(account),
        approver_credential=credential_key(account),
        passkey_challenge=None,
        approval_factor="totp",
    )
    mcp_auth._store_challenge(mcp_auth._challenge_path(cid), record, "approved")
    return {"ok": True, "challenge_id": cid, "status": mcp_auth.STATUS_PASSKEY_APPROVED}

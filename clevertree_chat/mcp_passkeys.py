"""WebAuthn step-up for the registered Inbox connector."""

from __future__ import annotations

import json
import os
import re
import secrets
import time
import uuid
from pathlib import Path

from clevertree_chat import inbox_mailbox, mcp_auth, service_registry, staff_roles

RP_ID = service_registry.MUSIC_STAGE_HOST if service_registry.MUSIC_STAGING else "api.clevertree.chat"
ORIGIN = "https://" + RP_ID
PAGE_URL = ORIGIN + "/approve"
CEREMONY_TIMEOUT_MS = 180000
ENROLLMENT_TTL = 600
CHALLENGE_ID = re.compile(r"[a-f0-9]{6}|[a-f0-9]{12}")
ENROLLMENT = re.compile(r"[A-Za-z0-9_-]{43}")


class PasskeyError(ValueError):
    """An error safe to return to the approval page."""


def _state() -> Path:
    root = mcp_auth.auth_root() / "passkeys"
    root.mkdir(mode=0o700, exist_ok=True)
    return root


def _credential(id: str) -> Path:
    return _state() / f"credential-{mcp_auth._hash(id)}.json"


def _principal(account: str) -> str:
    path = _state() / f"administrator-{mcp_auth._hash(account)}.json"
    data = mcp_auth._read_json(path)
    if data is None:
        data = {"principal_id": uuid.uuid4().hex, "account": account}
        mcp_auth._write_json(path, data)
    return data["principal_id"]


def _account_permitted(account: str, service: str | None) -> bool:
    if service is None:
        return _administrator(account)
    return service in service_registry.CURRICULUM_SERVICES and service_registry.account_allowed(service, account)


def active_credential(key: str | None, *, curriculum_service: str | None = None) -> bool:
    if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{64}", key):
        return False
    enrolled = mcp_auth._read_json(_state() / f"credential-{key}.json") or {}
    bound_service = enrolled.get("curriculum_service")
    if curriculum_service is not None or bound_service is not None:
        if enrolled:
            return bound_service == curriculum_service and _account_permitted(
                enrolled.get("account", ""), curriculum_service,
            )
        from clevertree_chat import mcp_totp

        return mcp_totp.active(key, curriculum_service=curriculum_service)
    if _administrator(enrolled.get("account", "")):
        return True
    from clevertree_chat import mcp_totp

    return mcp_totp.active(key)


def initialize_cutover() -> None:
    with mcp_auth._lock():
        # Also recognizes passkeys created by the previous release.
        administrator_passkey = any(
            not record.get("curriculum_service")
            for path in _state().glob("credential-*.json")
            if (record := mcp_auth._read_json(path))
        )
        if mcp_auth.inbox_cutover() or administrator_passkey:
            mcp_auth.enforce_inbox_cutover()


def _enrollment(token: str) -> Path:
    if not isinstance(token, str) or not ENROLLMENT.fullmatch(token):
        raise PasskeyError("invalid_enrollment")
    return _state() / f"enroll-{mcp_auth._hash(token)}.json"


def _administrator(account: str) -> bool:
    return bool(account) and staff_roles.is_administrator_nick(account)


def enabled() -> bool:
    if os.environ.get("CLEVERTREE_MCP_PASSKEY_APPROVAL") != "1":
        return False
    try:
        # A directory without a readable __init__.py can import as an empty namespace.
        from webauthn import generate_registration_options  # noqa: F401
        from webauthn.helpers.structs import UserVerificationRequirement  # noqa: F401
    except ImportError:
        return False
    return True


def _account_credentials(account: str) -> list[Path]:
    return [
        path for path in _state().glob("credential-*.json")
        if (mcp_auth._read_json(path) or {}).get("account") == account
    ]


def _user_handle(account: str) -> str:
    for path in _account_credentials(account):
        handle = (mcp_auth._read_json(path) or {}).get("user_handle")
        if isinstance(handle, str) and handle:
            return handle
    return secrets.token_urlsafe(32)


def _exclude_credentials(account: str) -> list:
    from webauthn.helpers.structs import PublicKeyCredentialDescriptor

    excluded = []
    for path in _account_credentials(account):
        credential_id = (mcp_auth._read_json(path) or {}).get("credential_id")
        if isinstance(credential_id, str) and credential_id:
            excluded.append(PublicKeyCredentialDescriptor(id=webauthn_bytes(credential_id)))
    return excluded


def webauthn_bytes(value: str) -> bytes:
    import webauthn

    return webauthn.base64url_to_bytes(value)


def issue_enrollment(account: str, *, recovery: bool = False, curriculum_service: str | None = None) -> str:
    account = account.strip().lower()
    if not enabled() or not _account_permitted(account, curriculum_service):
        raise PasskeyError("enrollment_unavailable")
    with mcp_auth._lock():
        credentials = [
            path for path in _account_credentials(account)
            if (mcp_auth._read_json(path) or {}).get("curriculum_service") == curriculum_service
        ]
        if recovery:
            # Remove the credentials first so that tokens bound to them fail closed.
            keys = {path.stem.removeprefix("credential-") for path in credentials}
            for path in credentials:
                path.unlink()
            for path in (mcp_auth.auth_root() / "challenges").glob("*.json"):
                ch = mcp_auth._expire_challenge(mcp_auth._read_json(path) or {})
                if ch.get("status") == mcp_auth.STATUS_PASSKEY_APPROVED and ch.get("approver_credential") in keys:
                    mcp_auth._cancel(path, ch)
            for path in (mcp_auth.auth_root() / "sessions").glob("*.json"):
                row = mcp_auth._read_json(path) or {}
                if not row.get("revoked") and row.get("approver_credential") in keys:
                    mcp_auth._revoke_session(path, row)
        for path in _state().glob("enroll-*.json"):
            pending = mcp_auth._read_json(path) or {}
            if pending.get("account") == account and pending.get("curriculum_service") == curriculum_service:
                path.unlink()
        token = secrets.token_urlsafe(32)
        mcp_auth._write_json(_enrollment(token), {
            "account": account,
            "curriculum_service": curriculum_service,
            "principal_id": _principal(account),
            "user_handle": _user_handle(account),
            "challenge": secrets.token_urlsafe(32),
            "expires": time.time() + ENROLLMENT_TTL,
        })
    return f"{PAGE_URL}#enroll={token}"


def _registration(token: str) -> tuple[Path, dict]:
    path = _enrollment(token)
    record = mcp_auth._read_json(path) or {}
    if record.get("expires", 0) <= time.time() or not _account_permitted(
        record.get("account", ""), record.get("curriculum_service"),
    ):
        raise PasskeyError("invalid_enrollment")
    return path, record


def _pending(cid: str) -> dict:
    if not isinstance(cid, str) or not CHALLENGE_ID.fullmatch(cid):
        raise PasskeyError("request_unavailable")
    record = mcp_auth.get_challenge(cid) or {}
    if (
        record.get("status") != mcp_auth.STATUS_PASSKEY_PENDING
        or record.get("service_id") not in service_registry.scoped_services()
        or not record.get("request_proof_hash")
    ):
        raise PasskeyError("request_unavailable")
    if record["service_id"] in (*service_registry.PRODUCT_WRITE_SERVICES, *service_registry.TICKET_SERVICES) and (
        record.get("gateway_policy") != mcp_auth._gateway_revision(service_registry.profile(record["service_id"]))
    ):
        raise PasskeyError("request_unavailable")
    if record["service_id"] in service_registry.MAIL_SERVICES:
        config = inbox_mailbox.scoped_assignment(record["service_id"])
        if config is None or inbox_mailbox.scoped_revision(record["service_id"], config) != record.get("mailbox_revision"):
            raise PasskeyError("request_unavailable")
    return record


def _verify(credential, challenge: bytes, *, curriculum_service: str | None = None) -> tuple[str, str, str]:
    import webauthn

    if not isinstance(credential, dict) or not isinstance(credential.get("id"), str):
        raise PasskeyError("invalid_credential")
    key = mcp_auth._hash(credential["id"])
    path = _credential(credential["id"])
    enrolled = mcp_auth._read_json(path) or {}
    account = enrolled.get("account", "")
    response = credential.get("response")
    if (
        enrolled.get("curriculum_service") != curriculum_service
        or not _account_permitted(account, curriculum_service) or not isinstance(response, dict)
        or response.get("userHandle") != enrolled.get("user_handle")
    ):
        raise PasskeyError("invalid_credential")
    verified = webauthn.verify_authentication_response(
        credential=credential, expected_challenge=challenge, expected_rp_id=RP_ID,
        expected_origin=ORIGIN,
        credential_public_key=webauthn.base64url_to_bytes(enrolled["public_key"]),
        credential_current_sign_count=enrolled["sign_count"], require_user_verification=True,
    )
    principal_id = enrolled.get("principal_id") or _principal(account)
    mcp_auth._write_json(path, {**enrolled, "principal_id": principal_id, "sign_count": verified.new_sign_count})
    return account, principal_id, key


def _grant_summary() -> list[dict]:
    rows = {}
    for service in service_registry.scoped_services():
        profile = service_registry.profile(service)
        rows[service] = {
            "id": service, "label": profile.get("label", "Grokbot Inbox"),
            "scope": profile["scope"], "active": 0, "pending": 0, "requests": [],
        }
    subjects = {service_registry.profile(id)["subject"]: id for id in rows}
    for path in (mcp_auth.auth_root() / "sessions").glob("*.json"):
        row = mcp_auth._read_json(path) or {}
        service = row.get("service_id") or subjects.get(row.get("subject"))
        expiry = max(row.get("expires_epoch", 0), row.get("remember_until_epoch", 0))
        if service in rows and not row.get("revoked") and expiry > time.time():
            credential = row.get("approver_credential")
            scope = service if service in service_registry.CURRICULUM_SERVICES else None
            if active_credential(credential, curriculum_service=scope):
                rows[service]["active"] += 1
                receipt = row.get("challenge_id") or ""
                if CHALLENGE_ID.fullmatch(receipt):
                    rows[service]["requests"].append({
                        "receipt": receipt, "state": "active", "expires_at": mcp_auth._utc_iso(expiry),
                    })
    for path in (mcp_auth.auth_root() / "challenges").glob("*.json"):
        row = mcp_auth._expire_challenge(mcp_auth._read_json(path) or {})
        service = row.get("service_id")
        if service in rows and row.get("status") in {mcp_auth.STATUS_PASSKEY_PENDING, mcp_auth.STATUS_PASSKEY_APPROVED}:
            rows[service]["pending"] += 1
            rows[service]["requests"].append({
                "receipt": row["challenge_id"], "state": "pending", "expires_at": row.get("expires_at"),
            })
    return list(rows.values())


def _manage(action: str, data: dict) -> dict:
    import webauthn
    from webauthn.helpers.structs import UserVerificationRequirement

    if action == "manage-options":
        operation = data.get("operation")
        service = data.get("service_id", "")
        receipt = data.get("receipt", "")
        if not isinstance(receipt, str) or (receipt and not CHALLENGE_ID.fullmatch(receipt)):
            raise PasskeyError("invalid_request")
        if (operation, service, receipt) != ("list", "", "") and (
            operation != "revoke" or service not in service_registry.scoped_services()
        ):
            raise PasskeyError("invalid_request")
        now = time.time()
        pending = 0
        for path in _state().glob("manage-*.json"):
            if (mcp_auth._read_json(path) or {}).get("expires", 0) <= now:
                path.unlink()
            else:
                pending += 1
        if pending >= 64:
            raise PasskeyError("rate_limited")
        ticket = secrets.token_urlsafe(32)
        challenge = secrets.token_bytes(32)
        mcp_auth._write_json(_state() / f"manage-{mcp_auth._hash(ticket)}.json", {
            "operation": operation, "service_id": service, "receipt": receipt,
            "challenge": mcp_auth._base64url(challenge),
            "expires": now + 120,
        })
        options = webauthn.generate_authentication_options(
            rp_id=RP_ID, challenge=challenge, user_verification=UserVerificationRequirement.REQUIRED,
            timeout=CEREMONY_TIMEOUT_MS,
        )
        return {"ok": True, "ticket": ticket, "options": json.loads(webauthn.options_to_json(options))}

    ticket = data.get("ticket")
    if not isinstance(ticket, str) or not ENROLLMENT.fullmatch(ticket):
        raise PasskeyError("invalid_request")
    path = _state() / f"manage-{mcp_auth._hash(ticket)}.json"
    row = mcp_auth._read_json(path) or {}
    if row.get("expires", 0) <= time.time():
        raise PasskeyError("request_unavailable")
    _verify(data.get("credential"), webauthn.base64url_to_bytes(row["challenge"]))
    if row["expires"] <= time.time():
        raise PasskeyError("request_unavailable")
    path.unlink()
    if row["operation"] == "revoke":
        if row.get("receipt"):
            receipt = row["receipt"]
            with mcp_auth._lock():
                pending = mcp_auth.get_challenge(receipt) or {}
                if pending.get("service_id") != row["service_id"]:
                    raise PasskeyError("request_unavailable")
                canceled = revoked = 0
                if pending.get("status") in {mcp_auth.STATUS_PASSKEY_PENDING, mcp_auth.STATUS_PASSKEY_APPROVED}:
                    mcp_auth._cancel(mcp_auth._challenge_path(receipt), pending)
                    canceled = 1
                else:
                    session_id = pending.get("session_id") or ""
                    if re.fullmatch(r"[a-f0-9]{32}", session_id):
                        session_path = mcp_auth._session_path(session_id)
                        session = mcp_auth._read_json(session_path) or {}
                        if session.get("challenge_id") == receipt and not session.get("revoked"):
                            mcp_auth._revoke_session(session_path, session)
                            revoked = 1
            return {"ok": True, "revoked": revoked, "canceled": canceled, "services": _grant_summary()}
        revoked = mcp_auth.revoke_inbox_service(row["service_id"])
        return {**revoked, "services": _grant_summary()}
    return {"ok": True, "services": _grant_summary()}


def handle(action: str, data: dict) -> dict:
    if not enabled():
        raise PasskeyError("passkeys_unavailable")
    import webauthn
    from webauthn.helpers.structs import (
        AuthenticatorSelectionCriteria, ResidentKeyRequirement, UserVerificationRequirement,
    )

    uv = UserVerificationRequirement.REQUIRED
    with mcp_auth._lock():
        if action in {"manage-options", "manage-complete"}:
            return _manage(action, data)
        if action in {"enroll-options", "enroll-complete"}:
            path, record = _registration(data.get("enrollment", ""))
            challenge = webauthn.base64url_to_bytes(record["challenge"])
            if action == "enroll-options":
                opts = webauthn.generate_registration_options(
                    rp_id=RP_ID, rp_name="Clevertree Relay",
                    user_name=record["account"],
                    user_id=webauthn.base64url_to_bytes(record["user_handle"]),
                    challenge=challenge,
                    timeout=CEREMONY_TIMEOUT_MS,
                    exclude_credentials=_exclude_credentials(record["account"]),
                    authenticator_selection=AuthenticatorSelectionCriteria(
                        resident_key=ResidentKeyRequirement.REQUIRED,
                        user_verification=uv,
                    ),
                )
                return {"ok": True, "options": json.loads(webauthn.options_to_json(opts))}
            verified = webauthn.verify_registration_response(
                credential=data.get("credential"), expected_challenge=challenge,
                expected_rp_id=RP_ID, expected_origin=ORIGIN, require_user_verification=True,
            )
            credential_id = mcp_auth._base64url(verified.credential_id)
            target = _credential(credential_id)
            if target.exists():
                raise PasskeyError("credential_already_registered")
            transports = []
            response = data.get("credential") if isinstance(data.get("credential"), dict) else {}
            raw_transports = (response.get("response") or {}).get("transports") if isinstance(response.get("response"), dict) else None
            if isinstance(raw_transports, list):
                transports = [item for item in raw_transports if isinstance(item, str)]
            mcp_auth._write_json(target, {
                "account": record["account"],
                "curriculum_service": record.get("curriculum_service"),
                "principal_id": record.get("principal_id") or _principal(record["account"]),
                "user_handle": record["user_handle"],
                "credential_id": credential_id,
                "public_key": mcp_auth._base64url(verified.credential_public_key),
                "sign_count": verified.sign_count,
                "transports": transports,
            })
            if not record.get("curriculum_service"):
                mcp_auth.enforce_inbox_cutover()
            path.unlink()
            return {"ok": True}

        if action in {"totp-enroll-options", "totp-enroll-complete", "approve-totp"}:
            from clevertree_chat import mcp_totp

            return mcp_totp.handle(action, data)
        if action not in {"approve-options", "approve-complete"}:
            raise PasskeyError("unknown_action")
        cid = data.get("challenge_id", "")
        record = _pending(cid)
        challenge = webauthn.base64url_to_bytes(record["passkey_challenge"])
        if action == "approve-options":
            opts = webauthn.generate_authentication_options(
                rp_id=RP_ID, challenge=challenge, user_verification=uv, timeout=CEREMONY_TIMEOUT_MS,
            )
            service = record["service_id"]
            profile = service_registry.profile(service)
            scope = {
                service_registry.INBOX_ROLE: "List and preview one triage inbox",
                service_registry.MAIL_ROLE: "List and preview the configured personal mailbox addresses",
                service_registry.COORDINATOR_ROLE: "Start and track Inbox sign-in requests",
                service_registry.STORAGE_ROLE: "Read and replicate approved private Storage collections",
                service_registry.PLAYBACK_ROLE: "Seek or skip tracks on stations owned by this account",
                service_registry.FLEET_ROLE: "Request resync for one approved Relay node at a time",
                service_registry.GATEWAY_ROLE: (
                    f'Import audio into {profile["audience"]} ({profile["branch"]})'
                    if service == service_registry.MUSIC_IMPORT_SERVICE
                    else f'Write {profile.get("audience", "")} via {", ".join(profile["tools"])}'
                ),
            }[service_registry.role(service)]
            if service == "clevertree-inbox" and record.get("mail_mark_read") is True:
                scope += "; mark individual messages as read"
                if record.get("mail_mark_unread") is True:
                    scope += " or unread"
            from clevertree_chat import mcp_totp

            return {
                "ok": True, "challenge_id": cid, "service": profile.get("label", "Grokbot Inbox"),
                "scope": scope,
                **({"agent_label": mcp_auth._agent_label(record.get("agent_label"), service)}
                   if service in (*service_registry.CURRICULUM_SERVICES, *service_registry.TICKET_SERVICES) else {}),
                "expires_at": record.get("expires_at"),
                "totp_available": mcp_totp.available_for(service),
                "totp_rotating_only": service == service_registry.CURRICULUM_TOTP_SERVICE,
                "options": json.loads(webauthn.options_to_json(opts)),
            }
        service = record["service_id"]
        curriculum_service = service if service in service_registry.CURRICULUM_SERVICES else None
        account, principal_id, key = _verify(
            data.get("credential"), challenge, curriculum_service=curriculum_service,
        )
        record = _pending(cid)  # Recheck expiry after signature verification.
        if not service_registry.account_allowed(record["service_id"], account):
            raise PasskeyError("account_not_allowed")
        if record["service_id"] in service_registry.MAIL_SERVICES:
            assignment = inbox_mailbox.scoped_assignment(record["service_id"])
            if assignment is None or assignment[0] not in (None, account):
                raise PasskeyError("account_not_allowed")
        record.update(
            status=mcp_auth.STATUS_PASSKEY_APPROVED, allowed_by=account,
            approver_principal=principal_id, approver_credential=key, passkey_challenge=None,
        )
        mcp_auth._store_challenge(mcp_auth._challenge_path(cid), record, "approved")
    return {"ok": True, "challenge_id": cid, "status": mcp_auth.STATUS_PASSKEY_APPROVED}


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Create a private, single-use Relay administrator enrollment link.")
    parser.add_argument("administrator", metavar="relay-account")
    parser.add_argument("--curriculum-service", choices=tuple(service_registry.CURRICULUM_SERVICES))
    parser.add_argument("--recover", action="store_true", help="Revoke this administrator’s lost credentials and grants.")
    parser.add_argument("--totp", action="store_true", help="Create a private authenticator-app enrollment link.")
    parser.add_argument("--recover-totp", action="store_true", help="Remove this administrator’s authenticator and grants it approved.")
    args = parser.parse_args()
    if args.curriculum_service and (args.totp or args.recover_totp):
        parser.error("curriculum enrollment requires a passkey")
    if os.geteuid() != 0:
        parser.exit(2, "Run this on the Relay host as the service administrator.\n")
    try:
        if args.totp or args.recover_totp:
            from clevertree_chat import mcp_totp

            print(mcp_totp.issue_enrollment(args.administrator, recovery=args.recover_totp))
        else:
            print(issue_enrollment(args.administrator, recovery=args.recover, curriculum_service=args.curriculum_service))
    except PasskeyError as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()

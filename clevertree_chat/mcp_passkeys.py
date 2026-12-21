"""WebAuthn step-up for the registered Inbox connector."""

from __future__ import annotations

import json
import os
import re
import secrets
import time
from pathlib import Path

from clevertree_chat import inbox_mailbox, mcp_auth, service_registry, staff_roles

ORIGIN = "https://api.clevertree.chat"
RP_ID = "api.clevertree.chat"
PAGE_URL = ORIGIN + "/mcp/approve"
ENROLLMENT_TTL = 600
CHALLENGE_ID = re.compile(r"[a-f0-9]{12}")
ENROLLMENT = re.compile(r"[A-Za-z0-9_-]{43}")


class PasskeyError(ValueError):
    """An error safe to return to the approval page."""


def _state() -> Path:
    root = mcp_auth.auth_root() / "passkeys"
    root.mkdir(mode=0o700, exist_ok=True)
    return root


def _credential(id: str) -> Path:
    return _state() / f"credential-{mcp_auth._hash(id)}.json"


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
        import webauthn  # noqa: F401
    except ImportError:
        return False
    return True


def issue_enrollment(account: str) -> str:
    account = account.strip().lower()
    if not enabled() or not _administrator(account):
        raise PasskeyError("enrollment_unavailable")
    token = secrets.token_urlsafe(32)
    mcp_auth._write_json(_enrollment(token), {
        "account": account,
        "user_handle": secrets.token_urlsafe(32),
        "challenge": secrets.token_urlsafe(32),
        "expires": time.time() + ENROLLMENT_TTL,
    })
    return f"{PAGE_URL}#enroll={token}"


def _registration(token: str) -> tuple[Path, dict]:
    path = _enrollment(token)
    record = mcp_auth._read_json(path) or {}
    if record.get("expires", 0) <= time.time() or not _administrator(record.get("account", "")):
        raise PasskeyError("invalid_enrollment")
    return path, record


def _pending(cid: str) -> dict:
    if not isinstance(cid, str) or not CHALLENGE_ID.fullmatch(cid):
        raise PasskeyError("request_unavailable")
    record = mcp_auth.get_challenge(cid) or {}
    if (
        record.get("status") != mcp_auth.STATUS_PASSKEY_PENDING
        or record.get("service_id") not in service_registry.SCOPED_SERVICES
        or not record.get("request_proof_hash")
    ):
        raise PasskeyError("request_unavailable")
    if record["service_id"] in service_registry.MAIL_SERVICES:
        config = inbox_mailbox.assignment()
        if config is None or inbox_mailbox.revision(config) != record.get("mailbox_revision"):
            raise PasskeyError("request_unavailable")
    return record


def handle(action: str, data: dict) -> dict:
    if not enabled():
        raise PasskeyError("passkeys_unavailable")
    import webauthn
    from webauthn.helpers.structs import (
        AuthenticatorSelectionCriteria, ResidentKeyRequirement, UserVerificationRequirement,
    )

    uv = UserVerificationRequirement.REQUIRED
    with mcp_auth._lock:
        if action in {"enroll-options", "enroll-complete"}:
            path, record = _registration(data.get("enrollment", ""))
            challenge = webauthn.base64url_to_bytes(record["challenge"])
            if action == "enroll-options":
                opts = webauthn.generate_registration_options(
                    rp_id=RP_ID, rp_name="Clevertree Relay",
                    user_name=record["account"],
                    user_id=webauthn.base64url_to_bytes(record["user_handle"]),
                    challenge=challenge,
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
            mcp_auth._write_json(target, {
                "account": record["account"],
                "user_handle": record["user_handle"],
                "public_key": mcp_auth._base64url(verified.credential_public_key),
                "sign_count": verified.sign_count,
            })
            path.unlink()
            return {"ok": True}

        if action not in {"approve-options", "approve-complete"}:
            raise PasskeyError("unknown_action")
        cid = data.get("challenge_id", "")
        record = _pending(cid)
        challenge = webauthn.base64url_to_bytes(record["passkey_challenge"])
        if action == "approve-options":
            opts = webauthn.generate_authentication_options(rp_id=RP_ID, challenge=challenge, user_verification=uv)
            label = service_registry.MAIL_SERVICES.get(record["service_id"])
            return {
                "ok": True, "challenge_id": cid, "service": label or "Grokbot Inbox",
                "scope": ("List and preview the configured personal mailbox addresses" if label
                          else "List and preview one triage inbox"),
                "options": json.loads(webauthn.options_to_json(opts)),
            }
        credential = data.get("credential")
        if not isinstance(credential, dict) or not isinstance(credential.get("id"), str):
            raise PasskeyError("invalid_credential")
        path = _credential(credential["id"])
        enrolled = mcp_auth._read_json(path) or {}
        approver = enrolled.get("account", "")
        response = credential.get("response")
        if (
            not _administrator(approver) or not isinstance(response, dict)
            or response.get("userHandle") != enrolled.get("user_handle")
        ):
            raise PasskeyError("invalid_credential")
        verified = webauthn.verify_authentication_response(
            credential=credential, expected_challenge=challenge,
            expected_rp_id=RP_ID, expected_origin=ORIGIN,
            credential_public_key=webauthn.base64url_to_bytes(enrolled["public_key"]),
            credential_current_sign_count=enrolled["sign_count"],
            require_user_verification=True,
        )
        # Recheck expiry after signature verification before committing the approval.
        record = _pending(cid)
        mcp_auth._write_json(path, {**enrolled, "sign_count": verified.new_sign_count})
        record.update(status=mcp_auth.STATUS_PASSKEY_APPROVED, allowed_by=approver, passkey_challenge=None)
        mcp_auth._write_json(mcp_auth._challenge_path(cid), record)
        mcp_auth._announce_public_auth(record, "approved")
    return {"ok": True, "challenge_id": cid, "status": mcp_auth.STATUS_PASSKEY_APPROVED}


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Create a private, single-use Relay administrator enrollment link.")
    parser.add_argument("administrator")
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.exit(2, "Run this on the Relay host as the service administrator.\n")
    try:
        print(issue_enrollment(args.administrator))
    except PasskeyError as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()

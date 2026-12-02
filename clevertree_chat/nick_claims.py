"""IRC-style display nick sanitize + host claim table.

Claims live under ``var/clevertree-live/nick-claims/{nick_lc}.json`` for fast
uniqueness without scanning the comments user index. Locked claims require
passkey session (or nick passphrase reclaim) to steal/rebind.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from clevertree_chat.irc_log_cache import live_root

_lock = threading.RLock()

# Ergo-ish nick charset; keep short for UI.
_NICK_RE = re.compile(r"^[A-Za-z\[\]\\`_^{|}][A-Za-z0-9\[\]\\`_^{|}-]{0,30}$")
_RESERVED = frozenset(
    {
        "you",
        "anon",
        "anonymous",
        "visitor",
        "clevertree",
        "clevertree-si",
        "si",
        "system",
        "nickserv",
        "chanserv",
        "admin",
        "root",
        "bot",
    }
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def claims_dir() -> Path:
    path = live_root() / "nick-claims"
    path.mkdir(parents=True, exist_ok=True)
    return path


def fold_nick(raw: str) -> str:
    """Fold display nick to IRC-ish form (no reserved check)."""
    cleaned = " ".join((raw or "").strip().split())
    if not cleaned:
        raise ValueError("name is empty")
    folded = cleaned.replace(" ", "-")
    if len(folded) > 32:
        folded = folded[:32]
    if not _NICK_RE.match(folded):
        first = re.sub(r"[^A-Za-z\[\]\\`_^{|}]", "", folded[:1]) or "n"
        rest = re.sub(r"[^A-Za-z0-9\[\]\\`_^{|}-]", "", folded[1:])
        folded = (first + rest)[:32]
    if not folded or not _NICK_RE.match(folded):
        raise ValueError("name has invalid characters")
    return folded


def is_administrator_display_nick(nick: str) -> bool:
    """True when nick is the staff.md administrator (e.g. clevertree)."""
    try:
        from clevertree_chat.staff_roles import is_administrator_nick

        return is_administrator_nick(fold_nick(nick))
    except Exception:
        return fold_nick(nick).lower() == "clevertree"


def sanitize_nick(raw: str, *, allow_reserved_admin: bool = False) -> str:
    """Normalize display nick; raises ValueError if empty/invalid/reserved.

    Administrator nick (staff.md) may pass when ``allow_reserved_admin`` is set —
    guests still cannot soft-claim reserved names.
    """
    folded = fold_nick(raw)
    if folded.lower() in _RESERVED:
        if allow_reserved_admin and is_administrator_display_nick(folded):
            return folded
        raise ValueError("name is reserved")
    return folded


def admin_nickserv_password_path() -> Path:
    """Durable override for administrator NickServ passphrase (survives restarts)."""
    override = (os.environ.get("CLEVERTREE_ADMIN_NICKSERV_PASSWORD_FILE") or "").strip()
    if override:
        return Path(override)
    return live_root() / "secrets" / "admin-nickserv.pass"


def admin_nickserv_password() -> str:
    """Administrator nick passphrase: secrets file first, then process env."""
    path = admin_nickserv_password_path()
    try:
        if path.is_file():
            val = path.read_text(encoding="utf-8").strip()
            if val:
                return val
    except OSError:
        pass
    return (os.environ.get("CLEVERTREE_ADMIN_NICKSERV_PASSWORD") or "").strip()


def persist_admin_nickserv_password(new_password: str) -> dict[str, Any]:
    """Write admin passphrase to secrets file + process env; best-effort env file patch.

    Returns ``{ok, file, env_file_patched}``. Raises ValueError on empty password.
    """
    pw = (new_password or "").strip()
    if not pw:
        raise ValueError("empty_password")
    path = admin_nickserv_password_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(pw + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    os.environ["CLEVERTREE_ADMIN_NICKSERV_PASSWORD"] = pw

    env_patched = False
    env_path_raw = (os.environ.get("CLEVERTREE_CHAT_HOST_ENV") or "").strip()
    candidates: list[Path] = []
    if env_path_raw:
        candidates.append(Path(env_path_raw))
    candidates.append(Path("/opt/clevertree-chat/chat-host.env"))
    key = "CLEVERTREE_ADMIN_NICKSERV_PASSWORD"
    for env_path in candidates:
        try:
            if not env_path.is_file() or not os.access(env_path, os.W_OK):
                continue
            lines = env_path.read_text(encoding="utf-8").splitlines()
            out: list[str] = []
            found = False
            for line in lines:
                stripped = line.strip()
                if stripped.startswith("#") or "=" not in line:
                    out.append(line)
                    continue
                k, _v = line.split("=", 1)
                if k.strip() == key:
                    out.append(f"{key}={pw}")
                    found = True
                else:
                    out.append(line)
            if not found:
                out.append(f"{key}={pw}")
            env_path.write_text("\n".join(out) + "\n", encoding="utf-8")
            env_patched = True
            break
        except OSError:
            continue
    return {"ok": True, "file": str(path), "env_file_patched": env_patched}


def claim_path(nick: str) -> Path:
    return claims_dir() / f"{fold_nick(nick).lower()}.json"


def load_claim(nick: str) -> dict[str, Any] | None:
    try:
        path = claim_path(nick)
    except ValueError:
        return None
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def write_claim(
    nick: str,
    *,
    visitor: str,
    locked: bool = False,
    passphrase_hash: str = "",
    irc: dict[str, Any] | None = None,
    allow_reserved_admin: bool = False,
) -> dict[str, Any]:
    clean = sanitize_nick(nick, allow_reserved_admin=allow_reserved_admin)
    prior = load_claim(clean) or {}
    record = {
        "nick": clean,
        "nick_lc": clean.lower(),
        "visitor": visitor,
        "locked": bool(locked),
        "passphrase_hash": passphrase_hash or "",
        "updated_at": _utc_now(),
    }
    # Preserve existing irc block unless explicitly replaced
    if irc is not None:
        record["irc"] = irc
    elif isinstance(prior.get("irc"), dict):
        record["irc"] = prior["irc"]
    path = claims_dir() / f"{clean.lower()}.json"
    with _lock:
        path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return record


def patch_claim_irc(nick: str, irc: dict[str, Any]) -> dict[str, Any] | None:
    """Merge irc metadata onto an existing claim."""
    try:
        allow = is_administrator_display_nick(nick)
        clean = sanitize_nick(nick, allow_reserved_admin=allow)
    except ValueError:
        return None
    prior = load_claim(clean)
    if not prior:
        return None
    merged = dict(prior.get("irc") or {})
    merged.update(irc or {})
    return write_claim(
        clean,
        visitor=str(prior.get("visitor") or ""),
        locked=bool(prior.get("locked")),
        passphrase_hash=str(prior.get("passphrase_hash") or ""),
        irc=merged,
        allow_reserved_admin=allow,
    )


def clear_visitor_claims(visitor: str, *, keep_nick_lc: str = "") -> None:
    """Drop other claim files owned by visitor when they rename."""
    keep = (keep_nick_lc or "").lower()
    root = claims_dir()
    with _lock:
        for path in root.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            if str(data.get("visitor") or "") != visitor:
                continue
            if str(data.get("nick_lc") or path.stem) == keep:
                continue
            try:
                path.unlink()
            except Exception:
                pass


def next_available_nick(desired: str) -> str:
    """IRC-like suffix when unlocked nick is already taken: bob, bob2, bob3…"""
    base = sanitize_nick(desired)
    candidate = base
    n = 2
    while True:
        prior = load_claim(candidate)
        if prior is None:
            return candidate
        if n > 99:
            raise ValueError("name is unavailable")
        # Preserve case of base + numeric suffix
        candidate = f"{base}{n}"
        if len(candidate) > 32:
            trimmed = base[: max(1, 32 - len(str(n)))]
            candidate = f"{trimmed}{n}"
        n += 1


def passphrase_hash(nick: str, passphrase: str, pepper: bytes | str) -> str:
    try:
        nick_lc = sanitize_nick(
            nick, allow_reserved_admin=is_administrator_display_nick(nick)
        ).lower()
    except ValueError:
        nick_lc = fold_nick(nick).lower()
    pep = pepper.encode() if isinstance(pepper, str) else pepper
    raw = f"{nick_lc}\0{passphrase}".encode()
    return hmac.new(pep, raw, hashlib.sha256).hexdigest()


def auth_pepper() -> bytes:
    raw = (os.environ.get("CLEVERTREE_AUTH_PEPPER") or "dev-nick-pepper").encode()
    return raw


class NickTakenError(PermissionError):
    """Locked nick owned by another visitor."""

    def __init__(self, nick: str):
        super().__init__("nick_taken")
        self.nick = nick


def claim_nick_for_visitor(
    nick: str,
    visitor: str,
    *,
    locked: bool = False,
    allow_suffix: bool = True,
) -> dict[str, Any]:
    """Reserve nick for visitor. Raises NickTakenError if locked by another."""
    desired = sanitize_nick(nick)
    prior = load_claim(desired)
    if prior and str(prior.get("visitor") or "") != visitor:
        if prior.get("locked"):
            raise NickTakenError(desired)
        if allow_suffix:
            desired = next_available_nick(desired)
        else:
            raise NickTakenError(desired)
    # Re-load after suffix
    prior = load_claim(desired)
    pass_hash = ""
    if prior and str(prior.get("visitor") or "") == visitor:
        pass_hash = str(prior.get("passphrase_hash") or "")
        locked = locked or bool(prior.get("locked"))
    clear_visitor_claims(visitor, keep_nick_lc=desired.lower())
    return write_claim(desired, visitor=visitor, locked=locked, passphrase_hash=pass_hash)


def set_passphrase(nick: str, visitor: str, passphrase: str) -> dict[str, Any]:
    allow = is_administrator_display_nick(nick)
    clean = sanitize_nick(nick, allow_reserved_admin=allow)
    prior = load_claim(clean)
    if prior and str(prior.get("visitor") or "") not in {"", visitor}:
        if prior.get("locked") and str(prior.get("visitor")) != visitor:
            raise NickTakenError(clean)
    # Admin nick: only lock with NickServ password (env) or prior owner
    if allow:
        admin_pw = admin_nickserv_password()
        if not admin_pw:
            raise PermissionError("admin_nickserv_password_unset")
        if not hmac.compare_digest(passphrase.strip(), admin_pw):
            raise PermissionError("bad_passphrase")
    h = passphrase_hash(clean, passphrase, auth_pepper()) if passphrase.strip() else ""
    clear_visitor_claims(visitor, keep_nick_lc=clean.lower())
    return write_claim(
        clean,
        visitor=visitor,
        locked=True,
        passphrase_hash=h,
        allow_reserved_admin=allow,
    )


def _passphrase_matches(nick: str, passphrase: str, *, prior: dict[str, Any] | None) -> bool:
    """True when passphrase matches claim hash and/or admin NickServ secret."""
    allow = is_administrator_display_nick(nick)
    try:
        clean = sanitize_nick(nick, allow_reserved_admin=allow)
    except ValueError:
        return False
    pw = (passphrase or "").strip()
    if not pw:
        return False
    stored = str((prior or {}).get("passphrase_hash") or "")
    if stored and hmac.compare_digest(
        stored, passphrase_hash(clean, pw, auth_pepper())
    ):
        return True
    if allow:
        admin_pw = admin_nickserv_password()
        if admin_pw and hmac.compare_digest(pw, admin_pw):
            return True
    return False


def reclaim_with_passphrase(nick: str, visitor: str, passphrase: str) -> dict[str, Any]:
    allow = is_administrator_display_nick(nick)
    clean = sanitize_nick(nick, allow_reserved_admin=allow)
    prior = load_claim(clean)
    admin_pw = admin_nickserv_password()
    pw = (passphrase or "").strip()
    stored = str((prior or {}).get("passphrase_hash") or "")

    if prior is None:
        if not allow:
            raise ValueError("nick_not_claimed")
        if not admin_pw:
            raise PermissionError("admin_nickserv_password_unset")
        if not hmac.compare_digest(pw, admin_pw):
            raise PermissionError("bad_passphrase")
        h = passphrase_hash(clean, pw, auth_pepper())
        clear_visitor_claims(visitor, keep_nick_lc=clean.lower())
        return write_claim(
            clean,
            visitor=visitor,
            locked=True,
            passphrase_hash=h,
            allow_reserved_admin=True,
        )

    if not _passphrase_matches(clean, pw, prior=prior):
        if not stored and not (allow and admin_pw):
            raise PermissionError("nick_has_no_passphrase")
        raise PermissionError("bad_passphrase")
    h = stored or passphrase_hash(clean, pw, auth_pepper())
    clear_visitor_claims(visitor, keep_nick_lc=clean.lower())
    return write_claim(
        clean,
        visitor=visitor,
        locked=True,
        passphrase_hash=h,
        allow_reserved_admin=allow,
    )


def unlock_bound_claim(nick: str, visitor: str) -> dict[str, Any]:
    """Re-activate a locked claim already bound to this visitor (passkey/session).

    Does not accept a passphrase — caller must prove device identity via
    ``clevertree_session`` (WebAuthn) before invoking.
    """
    allow = is_administrator_display_nick(nick)
    clean = sanitize_nick(nick, allow_reserved_admin=allow)
    prior = load_claim(clean)
    if prior is None:
        raise ValueError("nick_not_claimed")
    if str(prior.get("visitor") or "") != str(visitor or ""):
        raise PermissionError("nick_bound_elsewhere")
    if not prior.get("locked"):
        raise PermissionError("nick_not_locked")
    clear_visitor_claims(visitor, keep_nick_lc=clean.lower())
    return write_claim(
        clean,
        visitor=visitor,
        locked=True,
        passphrase_hash=str(prior.get("passphrase_hash") or ""),
        allow_reserved_admin=allow,
    )


_MIN_PASSPHRASE_LEN = 8


def validate_passphrase_change(
    nick: str, current_passphrase: str, new_passphrase: str
) -> str:
    """Check current/new passphrase rules; return sanitized nick. No writes."""
    allow = is_administrator_display_nick(nick)
    clean = sanitize_nick(nick, allow_reserved_admin=allow)
    prior = load_claim(clean)
    current = (current_passphrase or "").strip()
    new = (new_passphrase or "").strip()
    if len(new) < _MIN_PASSPHRASE_LEN:
        raise ValueError("passphrase_too_short")
    if current and new and hmac.compare_digest(current, new):
        raise ValueError("passphrase_unchanged")
    if prior is None and not allow:
        raise ValueError("nick_not_claimed")
    if not _passphrase_matches(clean, current, prior=prior):
        if allow and not admin_nickserv_password():
            raise PermissionError("admin_nickserv_password_unset")
        if not prior or not str(prior.get("passphrase_hash") or ""):
            if not (allow and admin_nickserv_password()):
                raise PermissionError("nick_has_no_passphrase")
        raise PermissionError("bad_passphrase")
    return clean


def change_passphrase(
    nick: str,
    visitor: str,
    current_passphrase: str,
    new_passphrase: str,
) -> dict[str, Any]:
    """Verify current passphrase, set a new one on the claim (admin also persists secret).

    Does not talk to NickServ — caller updates Ergo when needed.
    """
    clean = validate_passphrase_change(nick, current_passphrase, new_passphrase)
    allow = is_administrator_display_nick(clean)
    new = (new_passphrase or "").strip()

    if allow:
        persist_admin_nickserv_password(new)

    h = passphrase_hash(clean, new, auth_pepper())
    clear_visitor_claims(visitor, keep_nick_lc=clean.lower())
    return write_claim(
        clean,
        visitor=visitor,
        locked=True,
        passphrase_hash=h,
        allow_reserved_admin=allow,
    )

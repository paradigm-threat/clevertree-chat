"""Scoped access to explicitly assigned recipients of the local OpenSMTPD Maildir."""

from __future__ import annotations

import base64
import binascii
import ctypes
import errno
import hashlib
import json
import os
import re
import stat
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from email import policy
from email.parser import BytesHeaderParser, BytesParser
from pathlib import Path

ADDRESS = re.compile(r"[a-z0-9][a-z0-9._+%-]*@[a-z0-9][a-z0-9.-]*\.[a-z]{2,63}")
MESSAGE_ID = re.compile(r"[A-Za-z0-9_.=,:+-]{1,255}")
MAX_ROWS = 100
MAX_HEADERS = 65536
MAX_MESSAGE = 1024 * 1024
MAX_BODY = 16000
MAX_HTML = 200_000
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
RFC3339 = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})")


def assignment() -> tuple[Path, frozenset[str]] | None:
    root = Path(os.environ.get("CLEVERTREE_PERSONAL_MAILDIR", ""))
    addresses = frozenset(os.environ.get("CLEVERTREE_PERSONAL_MAIL_ADDRESSES", "").lower().split())
    if not root.is_absolute() or not root.is_dir() or not addresses:
        return None
    if len(addresses) > 32 or any(not ADDRESS.fullmatch(address) for address in addresses):
        return None
    return root.resolve(), addresses


def scoped_assignment(service: str) -> tuple[str | None, tuple[Path, frozenset[str]]] | None:
    """Resolve a connector's exact private catalog assignment, or the legacy migration mode."""
    policy_path = os.environ.get("CLEVERTREE_PRIVATE_MAILBOX_CATALOG")
    if policy_path is None:
        config = assignment()
        return (None, config) if config else None
    path = Path(policy_path)
    try:
        if not path.is_absolute() or path.stat().st_mode & 0o077:
            return None
        with path.open(encoding="utf-8") as source:
            policy = json.loads(source.read(65537))
        if policy["schema"] != "relay.private-mailboxes.v1":
            return None
        row = policy["connectors"][service]
        account, recipients = row["account"], row["addresses"]
        if not isinstance(account, str) or not re.fullmatch(r"[a-z0-9_-]{1,40}", account):
            return None
        if not isinstance(recipients, list) or not 1 <= len(recipients) <= 32:
            return None
        if any(not isinstance(address, str) or not ADDRESS.fullmatch(address) for address in recipients):
            return None
        root = Path(os.environ.get("CLEVERTREE_PERSONAL_MAILDIR", ""))
        if not root.is_absolute() or not root.is_dir():
            return None
        return account, (root.resolve(), frozenset(recipients))
    except (OSError, KeyError, TypeError, ValueError):
        return None


def scoped_revision(service: str, assignment: tuple[str | None, tuple[Path, frozenset[str]]]) -> str:
    account, config = assignment
    legacy = revision(config)
    if account is None:
        return legacy
    return hashlib.sha256(json.dumps([service, account, legacy]).encode()).hexdigest()


def revision(config: tuple[Path, frozenset[str]]) -> str:
    root, addresses = config
    data = json.dumps([str(root), sorted(addresses)]).encode()
    return hashlib.sha256(data).hexdigest()


def _recipient(stream) -> str:
    # OpenSMTPD MDA prepends Return-Path (for a nonempty sender), then Delivered-To
    # from the original envelope recipient. Ignore all subsequent Delivered-To headers.
    line = stream.readline(1024)
    if line.startswith(b"Return-Path: "):
        line = stream.readline(1024)
    if not line.startswith(b"Delivered-To: ") or not line.endswith(b"\n"):
        return ""
    return line[len(b"Delivered-To: "):].strip().decode("ascii", errors="replace").lower()


@contextmanager
def _maildir_fd(folder: Path):
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        yield fd
    finally:
        os.close(fd)


def _valid_name(name: str) -> bool:
    return isinstance(name, str) and MESSAGE_ID.fullmatch(name) is not None and name not in {".", ".."}


def _recipient_info(stream, recipients):
    info = os.fstat(stream.fileno())
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        return None
    recipient = _recipient(stream)
    return (info, recipient) if recipient in recipients else None


def _is_unread(folder: str, name: str) -> bool:
    _, marker, flags = name.partition(":2,")
    return folder == "new" or (bool(marker) and "S" not in flags)


def _read(
    folder: Path, name: str, config: tuple[Path, frozenset[str]], *,
    body: bool, expected_mtime: int | None = None, include_html: bool = False,
) -> dict | None:
    # Never accept path separators or dot pseudo-entries. Pin the directory descriptor too.
    if not _valid_name(name):
        return None
    try:
        with _maildir_fd(folder) as dir_fd:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
        with os.fdopen(fd, "rb") as stream:
            authorized = _recipient_info(stream, config[1])
            if authorized is None:
                return None
            info, recipient = authorized
            if expected_mtime is not None and info.st_mtime_ns != expected_mtime:
                return None
            stream.seek(0)
            raw = stream.read((MAX_MESSAGE + 1) if body else MAX_HEADERS)
        message = BytesHeaderParser(policy=policy.default).parsebytes(raw[:MAX_HEADERS])
        item = {
            "id": name, "recipient": recipient, "from": str(message.get("From", ""))[:1024],
            "subject": str(message.get("Subject", ""))[:1024], "date": str(message.get("Date", ""))[:128],
            "received_at": datetime.fromtimestamp(info.st_mtime_ns // 1000000000, timezone.utc)
            .replace(microsecond=info.st_mtime_ns // 1000 % 1000000).isoformat().replace("+00:00", "Z"),
            "unread": _is_unread(folder.name, name),
        }
        if body:
            item["body"], item["body_truncated"] = "", len(raw) > MAX_MESSAGE
            if len(raw) <= MAX_MESSAGE:
                parsed = BytesParser(policy=policy.default).parsebytes(raw)
                part = parsed.get_body(preferencelist=("plain",))
                if part is not None and part.get_content_maintype() == "text":
                    text = part.get_content()
                    item["body"] = text[:MAX_BODY]
                    item["body_truncated"] = len(text) > MAX_BODY
                if include_html:
                    html_part = parsed.get_body(preferencelist=("html",))
                    if html_part is not None and html_part.get_content_type() == "text/html":
                        html = html_part.get_content()
                        if len(html) <= MAX_HTML:
                            item["html"] = html
                        else:
                            item["html_omitted"] = True
        return item
    except (OSError, ValueError, LookupError, TypeError):
        return None


def _authorized(principal: dict) -> tuple[Path, frozenset[str]] | None:
    service = principal.get("service_id") or ""
    scoped = scoped_assignment(service)
    if scoped and principal.get("mailbox_revision") == scoped_revision(service, scoped):
        account, config = scoped
        if account is None or account == principal.get("mailbox_account"):
            return config
    return None


def _after_ns(value: str) -> int:
    if not isinstance(value, str) or not RFC3339.fullmatch(value):
        raise ValueError("invalid received_after")
    delta = datetime.fromisoformat(value.replace("Z", "+00:00")) - EPOCH
    return (delta.days * 86400 + delta.seconds) * 1000000000 + delta.microseconds * 1000


def _cursor(value: str, assignment_revision: str, cutoff: int | None) -> tuple[int, str]:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,650}", value):
        raise ValueError("invalid cursor")
    decoded = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    version, scope, since, mtime, name = json.loads(decoded)
    if (
        version != 1 or scope != assignment_revision or since != cutoff
        or type(mtime) is not int or not isinstance(name, str) or not MESSAGE_ID.fullmatch(name)
    ):
        raise ValueError("invalid cursor")
    return mtime, name


def _page_candidates(root: Path, cutoff: int | None, before: tuple[int, str] | None) -> list:
    found = {}
    opened = False
    for folder in (root / "new", root / "cur"):
        try:
            dir_fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except FileNotFoundError:
            continue
        try:
            with os.scandir(dir_fd) as entries:
                opened = True
                for entry in entries:
                    if entry.name in found or not MESSAGE_ID.fullmatch(entry.name):
                        continue
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                        continue
                    key = (info.st_mtime_ns, entry.name)
                    if (cutoff is not None and info.st_mtime_ns // 1000 <= cutoff // 1000) or (
                        before is not None and key >= before
                    ):
                        continue
                    found[entry.name] = (key, folder)
        finally:
            os.close(dir_fd)
    if not opened:
        raise FileNotFoundError("Maildir folders")
    return sorted(found.values(), reverse=True)


def list_messages(
    *, principal: dict, limit: int = MAX_ROWS, cursor: str | None = None, received_after: str | None = None,
) -> dict:
    config = _authorized(principal)
    if config is None:
        return {"ok": False, "error": "mailbox_access_unavailable"}
    if type(limit) is not int or not 1 <= limit <= MAX_ROWS:
        return {"ok": False, "error": "invalid_limit"}
    try:
        cutoff = _after_ns(received_after) if received_after is not None else None
    except (ValueError, OverflowError):
        return {"ok": False, "error": "invalid_received_after"}
    assignment_revision = principal["mailbox_revision"]
    try:
        before = _cursor(cursor, assignment_revision, cutoff) if cursor is not None else None
    except (ValueError, TypeError, binascii.Error):
        return {"ok": False, "error": "invalid_cursor"}
    try:
        candidates = _page_candidates(config[0], cutoff, before)
    except OSError:
        return {"ok": False, "error": "mailbox_access_unavailable"}
    rows = []
    next_cursor = None
    for key, folder in candidates:
        mtime, name = key
        entry = _read(folder, name, config, body=False, expected_mtime=mtime)
        if not entry:
            continue
        if len(rows) == limit:
            encoded = json.dumps([1, assignment_revision, cutoff, *last_key]).encode()
            next_cursor = base64.urlsafe_b64encode(encoded).decode().rstrip("=")
            break
        rows.append(entry)
        last_key = key
    return {"ok": True, "messages": rows, "next_cursor": next_cursor}


def preview(*, id: str, principal: dict, include_html: bool = False) -> dict:
    config = _authorized(principal)
    if config is None:
        return {"ok": False, "error": "mailbox_access_unavailable"}
    for folder in ("new", "cur"):
        rich = include_html is True and principal.get('service_id') == 'clevertree-inbox'
        item = _read(config[0] / folder, id, config, body=True, include_html=rich)
        if item:
            return {"ok": True, "message": item}
    return {"ok": False, "error": "not_found"}


def preview_asset(*, id: str, url: str, kind: str, principal: dict) -> dict:
    from clevertree_chat import inbox_asset

    if principal.get("service_id") != "clevertree-inbox":
        return {"ok": False, "error": "mailbox_scope_required"}
    if kind not in ("image", "stylesheet") or not isinstance(url, str) or len(url) > 4096:
        return {"ok": False, "error": "invalid_mail_asset"}
    result = preview(id=id, principal=principal, include_html=True)
    if not result["ok"]:
        return result
    if not inbox_asset.referenced(result["message"], url, kind):
        return {"ok": False, "error": "mail_asset_not_referenced"}
    return inbox_asset.fetch(url, kind)


def _move_if_absent(source_fd: int, name: str, target_fd: int, target: str) -> None:
    # Maildir changes the name when setting the Seen flag. Use an atomic move
    # that cannot overwrite another message when a destination already exists.
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "linux":
        rename, flags = getattr(libc, "renameat2", None), 1  # RENAME_NOREPLACE
    elif sys.platform == "darwin":
        rename, flags = getattr(libc, "renameatx_np", None), 4  # RENAME_EXCL
    else:
        rename = None
    if rename is None:
        raise OSError(errno.ENOTSUP, "Maildir move unavailable")
    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    if rename(source_fd, os.fsencode(name), target_fd, os.fsencode(target), flags) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))


def mark_read(*, id: str, principal: dict) -> dict:
    return _set_read_status(id, principal, unread=False)


def mark_unread(*, id: str, principal: dict) -> dict:
    return _set_read_status(id, principal, unread=True)


def _set_read_status(id: str, principal: dict, *, unread: bool) -> dict:
    from clevertree_chat import mcp_auth

    permission = "mail_mark_unread" if unread else "mail_mark_read"
    if principal.get("service_id") != "clevertree-inbox" or principal.get(permission) is not True:
        return {"ok": False, "error": "mail_mark_read_approval_required"}
    if not _valid_name(id):
        return {"ok": False, "error": "not_found"}
    config = _authorized(principal)
    if config is None:
        return {"ok": False, "error": "mailbox_access_unavailable"}

    root, recipients = config
    unique, _, existing_flags = id.partition(":2,")
    flags = set(existing_flags)
    if unread:
        flags.discard("S")
    else:
        flags.add("S")
    target = unique + ":2," + "".join(sorted(flags))
    if not _valid_name(target):
        return {"ok": False, "error": "mail_mark_read_unavailable"}

    with mcp_auth._lock():
        try:
            with _maildir_fd(root / "new") as new_fd, _maildir_fd(root / "cur") as cur_fd:
                for folder, directory in (("new", new_fd), ("cur", cur_fd)):
                    try:
                        fd = os.open(id, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
                    except FileNotFoundError:
                        continue
                    with os.fdopen(fd, "rb") as stream:
                        authorized = _recipient_info(stream, recipients)
                        if authorized is None:
                            return {"ok": False, "error": "not_found"}
                        if _is_unread(folder, id) == unread:
                            return {"ok": True, "id": id, "unread": unread}
                        original, _ = authorized
                        current = os.stat(id, dir_fd=directory, follow_symlinks=False)
                        if not os.path.samestat(original, current):
                            return {"ok": False, "error": "mail_mark_read_unavailable"}
                        _move_if_absent(directory, id, cur_fd, target)
                        return {"ok": True, "id": target, "unread": unread}
                # A retried request can still carry the preceding flag-bearing ID.
                updated = _read(root / "cur", target, config, body=False)
                if updated and updated["unread"] == unread:
                    return {"ok": True, "id": target, "unread": unread}
                return {"ok": False, "error": "not_found"}
        except FileExistsError:
            return {"ok": False, "error": "mail_mark_read_conflict"}
        except OSError as error:
            if error.errno in (errno.ENOENT, errno.ELOOP):
                return {"ok": False, "error": "not_found"}
            return {"ok": False, "error": "mail_mark_read_unavailable"}

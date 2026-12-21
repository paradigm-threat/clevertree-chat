"""Read-only access to explicitly assigned recipients of the local OpenSMTPD Maildir."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from email import policy
from email.parser import BytesHeaderParser, BytesParser
from pathlib import Path

ADDRESS = re.compile(r"[a-z0-9][a-z0-9._+%-]*@[a-z0-9][a-z0-9.-]*\.[a-z]{2,63}")
MESSAGE_ID = re.compile(r"[A-Za-z0-9_.=,:+-]{1,255}")
MAX_ROWS = 100
MAX_HEADERS = 65536
MAX_MESSAGE = 1024 * 1024
MAX_BODY = 16000


def assignment() -> tuple[Path, frozenset[str]] | None:
    root = Path(os.environ.get("CLEVERTREE_PERSONAL_MAILDIR", ""))
    addresses = frozenset(os.environ.get("CLEVERTREE_PERSONAL_MAIL_ADDRESSES", "").lower().split())
    if not root.is_absolute() or not root.is_dir() or not addresses:
        return None
    if len(addresses) > 32 or any(not ADDRESS.fullmatch(address) for address in addresses):
        return None
    return root.resolve(), addresses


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


def _read(folder: Path, name: str, config: tuple[Path, frozenset[str]], *, body: bool) -> dict | None:
    # Never accept path separators or dot pseudo-entries. Pin the directory descriptor too.
    if not isinstance(name, str) or not MESSAGE_ID.fullmatch(name) or name in {".", ".."}:
        return None
    try:
        dir_fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
        finally:
            os.close(dir_fd)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                return None
            recipient = _recipient(stream)
            if recipient not in config[1]:
                return None
            stream.seek(0)
            raw = stream.read((MAX_MESSAGE + 1) if body else MAX_HEADERS)
        message = BytesHeaderParser(policy=policy.default).parsebytes(raw[:MAX_HEADERS])
        item = {
            "id": name, "recipient": recipient, "from": str(message.get("From", ""))[:1024],
            "subject": str(message.get("Subject", ""))[:1024], "date": str(message.get("Date", ""))[:128],
            "unread": folder.name == "new",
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
        return item
    except (OSError, ValueError, LookupError, TypeError):
        return None


def _authorized(principal: dict) -> tuple[Path, frozenset[str]] | None:
    config = assignment()
    if config and principal.get("mailbox_revision") == revision(config):
        return config
    return None


def list_messages(*, principal: dict) -> dict:
    config = _authorized(principal)
    if config is None:
        return {"ok": False, "error": "mailbox_access_unavailable"}
    rows = []
    seen = set()
    for folder in ("new", "cur"):
        directory = config[0] / folder
        try:
            names = sorted(os.listdir(directory), reverse=True)
        except OSError:
            continue
        for name in names:
            if name in seen:
                continue
            entry = _read(directory, name, config, body=False)
            if entry:
                rows.append(entry)
                seen.add(name)
                if len(rows) >= MAX_ROWS:
                    return {"ok": True, "messages": rows}
    return {"ok": True, "messages": rows}


def preview(*, id: str, principal: dict) -> dict:
    config = _authorized(principal)
    if config is None:
        return {"ok": False, "error": "mailbox_access_unavailable"}
    for folder in ("new", "cur"):
        item = _read(config[0] / folder, id, config, body=True)
        if item:
            return {"ok": True, "message": item}
    return {"ok": False, "error": "not_found"}

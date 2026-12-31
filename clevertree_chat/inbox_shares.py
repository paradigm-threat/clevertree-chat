"""Account-private Inbox clipboard and file transfers."""

import base64
import binascii
from contextlib import contextmanager
import os
from pathlib import Path
import re
import sqlite3
import time

from clevertree_chat import mcp_acl, service_registry

StoreError = (OSError, sqlite3.Error)
TOOL = "inbox_share"
MAX_FILE = 5 * 1024 * 1024
MAX_TEXT = 64 * 1024
MAX_ITEMS = 100
ACCOUNT_BYTES = 100 * 1024 * 1024
KEPT_BYTES = 20 * 1024 * 1024
HOUR = 3600
TTL = 24 * HOUR
ID = re.compile(r"[a-f0-9]{32}")
COLUMNS = "id, kind, name, size, created_at, expires_at, preview"


def schema():
    return {
        "name": TOOL,
        "description": "List, create, download, keep, or delete private shares for the signed-in Inbox account.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "create", "read", "keep", "delete"]},
                "id": {"type": "string"},
                "kind": {"type": "string", "enum": ["text", "markdown", "file"]},
                "name": {"type": "string"},
                "text": {"type": "string"},
                "data": {"type": "string", "description": "Base64 file bytes, up to 5 MiB decoded."},
                "keep": {"type": "boolean"},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": True, "scope": "inbox.shares"},
    }


@contextmanager
def _database():
    folder = mcp_acl.live_root() / "inbox-shares"
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    db = sqlite3.connect(folder / "shares.sqlite3", timeout=5)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA secure_delete = ON")
        db.execute("""CREATE TABLE IF NOT EXISTS shares (
            account TEXT NOT NULL, id TEXT NOT NULL,
            kind TEXT NOT NULL, name TEXT NOT NULL, size INTEGER NOT NULL,
            created_at INTEGER NOT NULL, expires_at INTEGER, preview TEXT NOT NULL,
            payload BLOB NOT NULL, PRIMARY KEY (account, id)
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS shares_expiry ON shares (expires_at)")
        db.execute("""CREATE TABLE IF NOT EXISTS deleted_shares (
            account TEXT NOT NULL, id TEXT NOT NULL, purge_at INTEGER NOT NULL,
            PRIMARY KEY (account, id)
        )""")
        yield db
    finally:
        db.close()


def _purge(db, now):
    db.execute(
        "INSERT OR IGNORE INTO deleted_shares SELECT account, id, ? FROM shares WHERE expires_at <= ?",
        (now + TTL, now),
    )
    db.execute("DELETE FROM shares WHERE expires_at <= ?", (now,))
    db.execute("DELETE FROM deleted_shares WHERE purge_at <= ?", (now,))


def sweep():
    if not (mcp_acl.live_root() / "inbox-shares" / "shares.sqlite3").is_file():
        return
    with _database() as db, db:
        _purge(db, int(time.time()))


def _error(code):
    return {"ok": False, "error": code}


def _payload(args):
    kind = args.get("kind")
    if kind in ("text", "markdown"):
        text = args.get("text")
        if isinstance(text, str) and text.strip() and len(text) <= MAX_TEXT:
            try:
                data = text.encode("utf-8")
            except UnicodeError:
                return None
            if len(data) <= MAX_TEXT:
                return kind, "", data, text[:256]
    if kind == "file":
        name, data = args.get("name"), args.get("data")
        if not isinstance(name, str) or not re.fullmatch(r"[^/\\\x00-\x1f\x7f]{1,180}", name) or name in (".", ".."):
            return None
        if not isinstance(data, str) or len(data) > (MAX_FILE + 2) // 3 * 4:
            return None
        try:
            payload = base64.b64decode(data, validate=True)
        except (ValueError, binascii.Error):
            return None
        if len(payload) <= MAX_FILE:
            return kind, name, payload, ""
    return None


def call(args, principal):
    account = principal.get("inbox_account")
    if not (
        isinstance(account, str) and account
        and principal.get("authenticated") is True
        and principal.get("auth_via") == "mailbox_service"
        and principal.get("service_id") == "clevertree-inbox"
        and principal.get("role") == service_registry.MAIL_ROLE
        and service_registry.account_allowed("clevertree-inbox", account)
        and mcp_acl.mailbox_account_allowed(principal)
    ):
        return _error("shares_account_required")

    action, key = args.get("action"), args.get("id")
    if action not in ("list", "create", "read", "keep", "delete"):
        return _error("invalid_share_action")
    if action != "list" and (not isinstance(key, str) or not ID.fullmatch(key)):
        return _error("invalid_share_id")
    if action == "keep" and not isinstance(args.get("keep"), bool):
        return _error("invalid_keep_value")
    payload = _payload(args) if action == "create" else None
    if action == "create" and payload is None:
        return _error("invalid_share_content")

    now = int(time.time())
    try:
        with _database() as db, db:
            _purge(db, now)  # Starts the transaction before checking quota and ownership.
            return _operate(db, action, account, key, args, payload, now)
    except StoreError:
        return _error("shares_unavailable")


def _usage(db, account):
    count, used, kept = db.execute(
        """SELECT count(*), coalesce(sum(size), 0),
                  coalesce(sum(CASE WHEN expires_at IS NULL THEN size ELSE 0 END), 0)
           FROM shares WHERE account = ?""", (account,),
    ).fetchone()
    return {
        "item_count": count,
        "item_limit": MAX_ITEMS,
        "used_bytes": used,
        "limit_bytes": ACCOUNT_BYTES,
        "kept_bytes": kept,
        "kept_limit_bytes": KEPT_BYTES,
        "ttl_seconds": TTL,
    }


def _operate(db, action, account, key, args, payload, now):
    where = (account, key)
    if action == "list":
        rows = db.execute(f"SELECT {COLUMNS} FROM shares WHERE account = ? ORDER BY created_at DESC, rowid DESC", (account,))
        return {"ok": True, "items": [dict(row) for row in rows], "usage": _usage(db, account)}

    row = db.execute(f"SELECT {COLUMNS} FROM shares WHERE account = ? AND id = ?", where).fetchone()
    if action == "create":
        if row:
            return {"ok": True, "item": dict(row)}
        if db.execute("SELECT 1 FROM deleted_shares WHERE account = ? AND id = ?", where).fetchone():
            return _error("share_not_found")
        kind, name, data, preview = payload
        usage = _usage(db, account)
        if usage["item_count"] >= MAX_ITEMS or usage["used_bytes"] + len(data) > ACCOUNT_BYTES:
            return _error("shares_quota")
        db.execute("INSERT INTO shares VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   (account, key, kind, name, len(data), now, now + TTL, preview, data))
        item = db.execute(f"SELECT {COLUMNS} FROM shares WHERE account = ? AND id = ?", where).fetchone()
        return {"ok": True, "item": dict(item)}

    if action == "delete":
        if row:
            db.execute("DELETE FROM shares WHERE account = ? AND id = ?", where)
            db.execute("INSERT INTO deleted_shares VALUES (?, ?, ?)", (*where, now + TTL))
        return {"ok": True}
    if row is None:
        return _error("share_not_found")
    if action == "keep":
        expires = row["expires_at"]
        if args["keep"]:
            if expires is not None and _usage(db, account)["kept_bytes"] + row["size"] > KEPT_BYTES:
                return _error("shares_kept_quota")
            expires = None
        elif expires is None:
            expires = now + TTL
        db.execute("UPDATE shares SET expires_at = ? WHERE account = ? AND id = ?", (expires, *where))
        return {"ok": True, "item": {**dict(row), "expires_at": expires}}

    data = db.execute("SELECT payload FROM shares WHERE account = ? AND id = ?", where).fetchone()[0]
    field = {"data": base64.b64encode(data).decode("ascii")} if row["kind"] == "file" else {"text": data.decode("utf-8")}
    return {"ok": True, "item": {**dict(row), **field}}

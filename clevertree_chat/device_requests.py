"""Carry approval requests between a computer and the trusted phone.

This service decides nothing. A computer signs its request, the phone signs its answer, and the servers and the
computer check those signatures with `relay-trust`. Requests from unlisted devices are refused so they never reach
the phone. Changes to the device list go to a drop folder, where a root service checks and applies them.
"""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess
import time

from clevertree_chat import mcp_acl, service_registry

TOOL = "device_request"
StoreError = (OSError, sqlite3.Error, subprocess.SubprocessError)
MAX_REQUEST = 256 * 1024
MAX_ANSWER = 16 * 1024
MAX_LIST = 64 * 1024
MAX_PENDING = 20
MAX_DROPS = 50
MAX_VERSIONS = 20
TTL = 600          # matches REQUEST_SECS in ct-trust
KEEP_ANSWER = 900
ID = re.compile(r"[a-f0-9]{32}")
DEVICE = re.compile(r"[a-f0-9]{16}")


def _trust_dir():
    return Path(os.environ.get("RELAY_TRUST_DIR", "/etc/relay/push-guard"))


def _drop_dir():
    return Path(os.environ.get("RELAY_TRUST_DROP", "/var/lib/relay-trust/drop"))


def schema():
    return {
        "name": TOOL,
        "description": "Pass a signed approval request to the trusted phone and return its signed answer.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["send", "answer", "list", "respond", "devices", "suspend", "update"]},
                "id": {"type": "string"},
                "request": {"type": "string", "description": "A request signed by a listed device."},
                "answer": {"type": "object"},
                "device": {"type": "string"},
                "after": {"type": "integer", "description": "The device list version the caller already has."},
                "devices": {"type": "string", "description": "A signed device list."},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "scope": "device.requests"},
    }


def _error(code):
    return {"ok": False, "error": code}


@contextmanager
def _database():
    folder = mcp_acl.live_root() / "device-requests"
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    db = sqlite3.connect(folder / "requests.sqlite3", timeout=5)
    try:
        db.execute("PRAGMA secure_delete = ON")
        db.execute("""CREATE TABLE IF NOT EXISTS requests (
            id TEXT PRIMARY KEY, created_at INTEGER NOT NULL, request TEXT NOT NULL, answer TEXT
        )""")
        yield db
    finally:
        db.close()


def _owner_signed_in(principal):
    """Other people have Inbox accounts too. Only the owner's may see, answer or suspend."""
    account = principal.get("inbox_account")
    owners = {name.strip() for name in os.environ.get("RELAY_TRUST_ACCOUNTS", "").split(",") if name.strip()}
    return bool(
        isinstance(account, str) and account in owners
        and principal.get("authenticated") is True
        and principal.get("auth_via") == "mailbox_service"
        and principal.get("service_id") == "clevertree-inbox"
        and principal.get("role") == service_registry.MAIL_ROLE
        and service_registry.account_allowed("clevertree-inbox", account)
        and mcp_acl.mailbox_account_allowed(principal)
    )


def _check_request(raw):
    """The request's ID, if a listed device signed it and it is current."""
    done = subprocess.run(
        [os.environ.get("RELAY_TRUST_BIN", "/usr/local/bin/relay-trust"), "check-request", str(_trust_dir())],
        input=raw.encode("utf-8"), capture_output=True, timeout=10,
    )
    key = done.stdout.decode("ascii", "replace").strip()
    return key if done.returncode == 0 and ID.fullmatch(key) else None


def _drop(name, text):
    folder = _drop_dir()
    # Anyone can offer a list, so only those are limited. A suspension always gets through.
    if name.endswith(".list") and sum(entry.endswith(".list") for entry in os.listdir(folder)) >= MAX_DROPS:
        return _error("too_many_changes")
    temp = folder / f".{secrets.token_hex(8)}"
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, folder / name)
    return {"ok": True}


def _devices(after):
    """Every signed version after the one the caller has, oldest first, and all suspensions."""
    if isinstance(after, bool) or not isinstance(after, int) or after < 0:
        return _error("invalid_version")
    folder = _trust_dir()
    if not (folder / "devices.json").is_file():
        return _error("no_device_list")
    versions = sorted(int(path.stem) for path in (folder / "devices.d").glob("*.json") if path.stem.isdigit())
    signed = [
        (folder / "devices.d" / f"{version}.json").read_text(encoding="utf-8")
        for version in versions if version > after
    ][:MAX_VERSIONS]
    try:
        suspended = (folder / "suspended").read_text(encoding="utf-8")
    except FileNotFoundError:
        suspended = ""
    return {"ok": True, "lists": signed, "suspended": suspended}


def _valid_answer(answer):
    if not isinstance(answer, dict) or len(answer) != 1:
        return False
    (field, value), = answer.items()
    if field == "declined":
        return value is True
    return field in ("cert", "key") and isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9+/=]{1,16000}", value) is not None


def call(args, principal):
    try:
        return _call(args, principal)
    except StoreError:
        return _error("requests_unavailable")


def _call(args, principal):
    action = args.get("action")
    now = int(time.time())

    if action == "devices":
        return _devices(args.get("after", 0))

    if action == "update":
        # Anyone may offer a list. The root service installs it only if its signature follows from the current one.
        text = args.get("devices")
        if not isinstance(text, str) or len(text) > MAX_LIST:
            return _error("invalid_device_list")
        return _drop(f"{secrets.token_hex(8)}.list", text)

    if action == "send":
        raw = args.get("request")
        if not isinstance(raw, str) or len(raw) > MAX_REQUEST:
            return _error("invalid_request")
        key = _check_request(raw)
        if key is None:
            return _error("request_not_trusted")
        with _database() as db, db:
            _purge(db, now)
            if db.execute("SELECT count(*) FROM requests WHERE answer IS NULL").fetchone()[0] >= MAX_PENDING:
                return _error("too_many_requests")
            db.execute("INSERT OR IGNORE INTO requests VALUES (?, ?, ?, NULL)", (key, now, raw))
        return {"ok": True, "id": key}

    key = args.get("id")
    if action in ("answer", "respond") and (not isinstance(key, str) or not ID.fullmatch(key)):
        return _error("invalid_request_id")

    if action == "answer":
        # The ID is 128 random bits known only to the computer that asked, and the answer is useless without its key.
        with _database() as db, db:
            _purge(db, now)
            row = db.execute("SELECT answer FROM requests WHERE id = ?", (key,)).fetchone()
        if row is None:
            return _error("request_not_found")
        return {"ok": True, "answer": json.loads(row[0]) if row[0] else None}

    if action not in ("list", "respond", "suspend"):
        return _error("invalid_action")
    if not _owner_signed_in(principal):
        return _error("sign_in_required")

    if action == "suspend":
        device = args.get("device")
        if not isinstance(device, str) or not DEVICE.fullmatch(device):
            return _error("invalid_device")
        return _drop(f"{device}.suspend", "")

    with _database() as db, db:
        _purge(db, now)
        if action == "list":
            rows = db.execute("SELECT request FROM requests WHERE answer IS NULL AND created_at > ? ORDER BY created_at", (now - TTL,))
            return {"ok": True, "requests": [row[0] for row in rows]}
        answer = args.get("answer")
        if not _valid_answer(answer):
            return _error("invalid_answer")
        done = db.execute(
            "UPDATE requests SET answer = ? WHERE id = ? AND answer IS NULL AND created_at > ?",
            (json.dumps(answer), key, now - TTL),
        )
        return {"ok": True} if done.rowcount else _error("request_not_found")


def _purge(db, now):
    db.execute("DELETE FROM requests WHERE created_at <= ?", (now - KEEP_ANSWER,))

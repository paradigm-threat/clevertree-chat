"""Read-only access to messages explicitly exported to Grokbot's triage queue."""

from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path

MESSAGE_ID = re.compile(r"[a-zA-Z0-9_-]{1,96}")
MAX_BYTES = 65536
MAX_ROWS = 100


def queue() -> Path | None:
    value = os.environ.get("CLEVERTREE_GROKBOT_INBOX_DIR", "").strip()
    if not value:
        return None
    path = Path(value)
    return path if path.is_absolute() and path.is_dir() else None


def _load(root: Path, message_id: str) -> dict | None:
    if not isinstance(message_id, str) or not MESSAGE_ID.fullmatch(message_id):
        return None
    try:
        fd = os.open(root / f"{message_id}.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                return None
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            return None
        entry = json.loads(raw)
    except (OSError, ValueError):
        return None
    if not isinstance(entry, dict) or not all(
        isinstance(entry.get(key), str) for key in ("subject", "received_at", "body")
    ):
        return None
    # Attachments, addresses, and arbitrary export metadata are outside the tool contract.
    return {"id": message_id, **{key: entry[key] for key in ("subject", "received_at", "body")}}


def list_messages() -> dict:
    root = queue()
    if root is None:
        return {"ok": False, "error": "triage_queue_unavailable"}
    try:
        rows = []
        for path in sorted(root.glob("*.json"), reverse=True):
            item = _load(root, path.stem)
            if item:
                rows.append({key: item[key] for key in ("id", "subject", "received_at")})
                if len(rows) >= MAX_ROWS:
                    break
    except OSError:
        return {"ok": False, "error": "triage_queue_unavailable"}
    return {"ok": True, "messages": rows}


def preview(*, id: str) -> dict:
    root = queue()
    if root is None:
        return {"ok": False, "error": "triage_queue_unavailable"}
    item = _load(root, id)
    if item is None:
        return {"ok": False, "error": "not_found"}
    return {"ok": True, "message": item}

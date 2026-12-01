"""Human approval queue for permanent SoT writes.

AI / governor propose → announce in #staff or PM → administrator approves →
``clevertree-chat-ai`` commits (optionally SSH-signed) with approval trailers.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from clevertree_chat import SERVICE_ID
from clevertree_chat.staff_roles import (
    DEFAULT_STAFF_CHANNEL,
    is_authoritative_admin,
    load_staff_config,
)

log = logging.getLogger("clevertree.staff_approval")

_lock = threading.RLock()

KINDS = frozenset(
    {
        "repo_write",
        "rules",
        "collection",
        "ticket",
        "topic",
        "protocol",
        "staff",
        "faq",
        "channel_request",
    }
)


def _live_root() -> Path:
    raw = (os.environ.get("CLEVERTREE_LIVE_ROOT") or "").strip()
    if raw:
        return Path(raw)
    return Path.cwd() / "var" / "clevertree-live"


def approvals_dir() -> Path:
    path = _live_root() / "approvals"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _pending_path() -> Path:
    return approvals_dir() / "pending.json"


def _load_pending() -> list[dict[str, Any]]:
    path = _pending_path()
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    return data if isinstance(data, list) else []


def _save_pending(rows: list[dict[str, Any]]) -> None:
    path = _pending_path()
    path.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")


def host_label() -> str:
    return (os.environ.get("CLEVERTREE_GIT_HOST_LABEL") or "pub1").strip() or "pub1"


def format_commit_message(
    summary: str,
    *,
    approved_by: str,
    approval_id: str,
) -> str:
    body = (summary or "staff-approved write").strip()
    trailers = (
        f"\n\nApproved-By: {approved_by.strip()}\n"
        f"Approval-Id: {approval_id.strip()}\n"
        f"Host: {host_label()}\n"
    )
    return body + trailers


def enqueue(
    *,
    kind: str,
    summary: str,
    writes: dict[str, str] | None = None,
    deletes: list[str] | None = None,
    source: str = "",
    meta: dict[str, Any] | None = None,
    announce: bool = True,
) -> dict[str, Any]:
    """Queue a proposed permanent change. Does not write the SoT."""
    kind_l = (kind or "repo_write").strip().lower()
    if kind_l not in KINDS:
        kind_l = "repo_write"
    item = {
        "id": uuid.uuid4().hex[:12],
        "kind": kind_l,
        "summary": (summary or "").strip()[:500],
        "writes": writes or {},
        "deletes": list(deletes or []),
        "source": (source or "")[:200],
        "meta": meta or {},
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "status": "pending",
    }
    with _lock:
        rows = _load_pending()
        rows.append(item)
        _save_pending(rows)
    if announce:
        try:
            announce_pending([item])
        except Exception as exc:
            log.warning("approval announce failed: %s", exc)
    return item


def list_pending() -> list[dict[str, Any]]:
    with _lock:
        return [r for r in _load_pending() if r.get("status") == "pending"]


def _announce_text(items: list[dict[str, Any]]) -> str:
    lines = [
        "Staff approval needed — permanent SoT change(s). "
        "Only authenticated administrator may !approve / !deny.",
        "",
    ]
    for it in items:
        lines.append(
            f"- id={it.get('id')} kind={it.get('kind')} :: {it.get('summary')}"
        )
        writes = it.get("writes") or {}
        if isinstance(writes, dict) and writes:
            paths = ", ".join(list(writes.keys())[:8])
            lines.append(f"  files: {paths}")
    lines.append("")
    lines.append("Commands: !approve <id|all>   !deny <id|all>")
    return "\n".join(lines)


def announce_pending(items: list[dict[str, Any]] | None = None) -> None:
    rows = items if items is not None else list_pending()
    if not rows:
        return
    text = _announce_text(rows)
    cfg = load_staff_config(_repo_root())
    channel = cfg.channel or DEFAULT_STAFF_CHANNEL
    try:
        from clevertree_chat.irc_bridge import get_bridge

        bridge = get_bridge()
        if not bridge or not bridge._client or not bridge._client.ready:
            log.info("approval pending (no IRC): %s", text.replace("\n", " | "))
            return
        client = bridge._client
        ch = channel if channel.startswith("#") else f"#{channel}"
        if ch not in bridge._joined:
            client.join(ch)
            bridge._joined.add(ch)
        # Split long messages
        for chunk in _chunk_irc(text):
            client.privmsg(ch, chunk)
        # Optional PM to first administrator
        if cfg.administrators:
            admin = cfg.administrators[0]
            for chunk in _chunk_irc(text):
                client.privmsg(admin, chunk)
    except Exception as exc:
        log.warning("announce_pending: %s", exc)


def _chunk_irc(text: str, limit: int = 350) -> list[str]:
    lines = text.splitlines() or [text]
    out: list[str] = []
    buf = ""
    for line in lines:
        if len(buf) + len(line) + 1 > limit and buf:
            out.append(buf)
            buf = line
        else:
            buf = f"{buf}\n{line}" if buf else line
    if buf:
        out.append(buf)
    return out


def _repo_root() -> Path | None:
    try:
        from clevertree_chat import live_runtime as live

        return Path(live.open_service().debate.repo.path)
    except Exception:
        comments = (os.environ.get("CLEVERTREE_COMMENTS_PATH") or "").strip()
        return Path(comments) if comments else None


def parse_decision(text: str) -> tuple[str, str] | None:
    """Return (approve|deny, id|all) or None."""
    body = (text or "").strip()
    if not body:
        return None
    lower = body.lower()
    m = re.match(r"^!(approve|deny)\s+(\S+)\s*$", lower)
    if m:
        return m.group(1), m.group(2)
    m = re.match(r"^(approve|deny)\s+(\S+)\s*$", lower)
    if m:
        return m.group(1), m.group(2)
    m = re.match(r"^(approve|deny)\s+all\b", lower)
    if m:
        return m.group(1), "all"
    return None


ApplyFn = Callable[[dict[str, str], list[str], str], bool]


def _default_apply(writes: dict[str, str], deletes: list[str], message: str) -> bool:
    from clevertree_chat import live_runtime as live

    service = live.open_service()
    ok = service.debate.repo.commit_changes(writes, deletes, message, SERVICE_ID)
    live._persist()
    return bool(ok)


def decide(
    nick: str,
    text: str,
    *,
    tags: dict[str, Any] | None = None,
    apply_fn: ApplyFn | None = None,
) -> dict[str, Any]:
    """Handle an approve/deny from IRC if the speaker is authoritative."""
    parsed = parse_decision(text)
    if not parsed:
        return {"ok": False, "error": "not_a_decision"}
    if not is_authoritative_admin(nick, tags, repo_root=_repo_root()):
        return {"ok": False, "error": "not_authoritative", "nick": nick}
    action, target = parsed
    apply = apply_fn or _default_apply
    applied: list[str] = []
    denied: list[str] = []
    errors: list[str] = []
    with _lock:
        rows = _load_pending()
        keep: list[dict[str, Any]] = []
        for row in rows:
            if row.get("status") != "pending":
                continue
            rid = str(row.get("id") or "")
            match = target == "all" or rid == target or rid.startswith(target)
            if not match:
                keep.append(row)
                continue
            if action == "deny":
                denied.append(rid)
                continue
            # approve
            writes = row.get("writes") if isinstance(row.get("writes"), dict) else {}
            deletes = row.get("deletes") if isinstance(row.get("deletes"), list) else []
            msg = format_commit_message(
                str(row.get("summary") or f"approve {row.get('kind')}"),
                approved_by=nick,
                approval_id=rid,
            )
            try:
                if writes or deletes:
                    apply(writes, [str(d) for d in deletes], msg)
                applied.append(rid)
            except Exception as exc:
                errors.append(f"{rid}:{exc}")
                keep.append(row)
        _save_pending(keep)
    result = {
        "ok": True,
        "action": action,
        "applied": applied,
        "denied": denied,
        "errors": errors,
        "by": nick,
    }
    _ack_decision(result)
    return result


def _ack_decision(result: dict[str, Any]) -> None:
    try:
        from clevertree_chat.irc_bridge import get_bridge

        bridge = get_bridge()
        cfg = load_staff_config(_repo_root())
        ch = cfg.channel or DEFAULT_STAFF_CHANNEL
        parts = [f"Staff {result.get('action')} by {result.get('by')}."]
        if result.get("applied"):
            parts.append("applied=" + ",".join(result["applied"]))
        if result.get("denied"):
            parts.append("denied=" + ",".join(result["denied"]))
        if result.get("errors"):
            parts.append("errors=" + ";".join(result["errors"])[:200])
        text = " ".join(parts)
        if bridge and bridge._client and bridge._client.ready:
            bridge._client.privmsg(ch, text)
    except Exception as exc:
        log.debug("ack_decision: %s", exc)


def handle_staff_message(
    nick: str,
    target: str,
    text: str,
    *,
    tags: dict[str, Any] | None = None,
) -> bool:
    """Return True if the message was consumed as a staff decision (or staff channel noise gate)."""
    cfg = load_staff_config(_repo_root())
    staff_ch = (cfg.channel or DEFAULT_STAFF_CHANNEL).lower()
    target_l = (target or "").strip().lower()
    is_staff_ch = target_l == staff_ch
    is_pm = target_l and not target_l.startswith("#")
    if not (is_staff_ch or is_pm):
        return False
    if parse_decision(text):
        decide(nick, text, tags=tags)
        return True
    # Staff channel non-decision lines: do not fold into debate SoT.
    return is_staff_ch

"""Ephemeral IRC/WS chat log cache + batch enqueue for durable transcript jobs.

Server cache under var/clevertree-live/irc-logs/ may vanish. Durable SoT writes
happen only when the batch accepts an irc_log job into pages/<page>/chat/.
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid as uuidlib
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from clevertree_chat.irc_client import channel_for_topic

ROOT = Path(__file__).resolve().parents[1]

RING_MAX_LINES = 500
RING_MAX_AGE_S = 48 * 3600
SEGMENT_MAX_BYTES = 256 * 1024
SEGMENT_MAX_AGE_S = 3600

_lock = threading.RLock()
_rings: dict[str, deque[dict[str, Any]]] = {}
_segment_started: dict[str, float] = {}
_segment_bytes: dict[str, int] = {}


def live_root() -> Path:
    env = (os.environ.get("CLEVERTREE_LIVE_ROOT") or "").strip()
    if env:
        path = Path(env)
        path.mkdir(parents=True, exist_ok=True)
        return path
    path = ROOT / "var" / "clevertree-live"
    path.mkdir(parents=True, exist_ok=True)
    return path


def irc_logs_dir(topic: str | None = None) -> Path:
    base = live_root() / "irc-logs"
    base.mkdir(parents=True, exist_ok=True)
    if not topic:
        return base
    safe = _safe_topic(topic)
    path = base / safe
    path.mkdir(parents=True, exist_ok=True)
    return path


def queue_dir() -> Path:
    path = live_root() / "queue" / "irc_log"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _safe_topic(topic: str) -> str:
    t = (topic or "").strip().lower().replace("/", "-")
    t = "".join(ch for ch in t if ch.isalnum() or ch in "-_")[:64]
    return t or "general"


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ring(topic: str) -> deque[dict[str, Any]]:
    key = _safe_topic(topic)
    if key not in _rings:
        _rings[key] = deque()
    return _rings[key]


def _hydrate_ring_from_disk(topic: str) -> None:
    """Load current.jsonl (+ newest seg) into memory after process restart."""
    t = _safe_topic(topic)
    ring = _ring(t)
    if ring:
        return
    topic_dir = irc_logs_dir(t)
    paths: list[Path] = []
    segs = sorted(topic_dir.glob("seg-*.jsonl"))
    if segs:
        paths.append(segs[-1])
    current = topic_dir / "current.jsonl"
    if current.is_file():
        paths.append(current)
    hydrated_rows: list[dict[str, Any]] = []
    for path in paths:
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except Exception:
                    continue
                if not isinstance(row, dict):
                    continue
                body = str(row.get("body") or "").strip()
                if not body:
                    continue
                if is_service_noise_line(body, nick=str(row.get("nick") or ""), row=row):
                    continue
                # Approximate epoch from ts when missing
                epoch = float(row.get("_epoch") or 0) or time.time()
                ts = str(row.get("ts") or "")
                if ts and not row.get("_epoch"):
                    try:
                        epoch = datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
                    except Exception:
                        pass
                row = {**row, "topic": t, "_epoch": epoch, "_hydrated": True}
                ring.append(row)
                hydrated_rows.append(row)
        except Exception:
            continue
    _prune_ring(ring)
    if hydrated_rows:
        try:
            from clevertree_chat import history_db

            history_db.upsert_messages_bulk(list(ring))
        except Exception:
            pass


def _content_key(row: dict[str, Any]) -> str:
    """Stable identity for one logical log line (ignores distinct IRC msgids)."""
    nick = str(row.get("nick") or "").strip().lower()
    ts = str(row.get("ts") or "").strip()
    body = str(row.get("body") or row.get("text") or "").strip()
    return f"{nick}\0{ts}\0{body}"


def _msgid_key(row: dict[str, Any]) -> str:
    return str(row.get("msgid") or row.get("id") or "").strip()


def is_service_noise_line(
    body: str = "",
    *,
    nick: str = "",
    row: dict[str, Any] | None = None,
) -> bool:
    """HistServ / bridge topic notices — not human chat; never show in room history."""
    if isinstance(row, dict):
        body = str(row.get("body") or row.get("text") or body or "")
        nick = str(row.get("nick") or nick or "")
    b = (body or "").strip().lower()
    n = (nick or "").strip().lower()
    if "set the channel topic" in b:
        return True
    if n.startswith("histserv"):
        return True
    return False


def dedupe_log_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep one row per msgid and per nick+ts+body (first wins, oldest-first order)."""
    out: list[dict[str, Any]] = []
    seen_mid: set[str] = set()
    seen_content: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        body = str(row.get("body") or row.get("text") or "").strip()
        if not body:
            continue
        if is_service_noise_line(body, nick=str(row.get("nick") or ""), row=row):
            continue
        mid = _msgid_key(row)
        ck = _content_key(row)
        if mid and mid in seen_mid:
            continue
        if ck in seen_content:
            continue
        if mid:
            seen_mid.add(mid)
        seen_content.add(ck)
        out.append(row)
    return out


def _find_ring_duplicate(
    ring: deque[dict[str, Any]], *, msgid: str = "", content_key: str = ""
) -> dict[str, Any] | None:
    """Newest-first scan for an existing line with the same msgid or content."""
    mid = (msgid or "").strip()
    ck = (content_key or "").strip()
    if not mid and not ck:
        return None
    for row in reversed(ring):
        if mid and _msgid_key(row) == mid:
            return row
        if ck and _content_key(row) == ck:
            return row
    return None


def _prune_ring(ring: deque[dict[str, Any]]) -> None:
    """Drop oldest lines past the size/age caps, then content-dedupe.

    Seeded demo lines (``source=seed``) skip the age cutoff so the #web
    front-door conversation survives process restarts; they still count
    toward ``RING_MAX_LINES``.
    """
    cutoff = time.time() - RING_MAX_AGE_S
    kept: deque[dict[str, Any]] = deque()
    for row in ring:
        if str(row.get("source") or "").strip().lower() == "seed":
            kept.append(row)
            continue
        if float(row.get("_epoch") or 0) >= cutoff:
            kept.append(row)
    deduped = dedupe_log_rows(list(kept))
    ring.clear()
    ring.extend(deduped)
    while len(ring) > RING_MAX_LINES:
        ring.popleft()


def recent(
    topic: str,
    *,
    limit: int | None = None,
    target_lang: str = "",
) -> list[dict[str, Any]]:
    """Recent cached lines for WS replay (newest last). Strips internal _epoch."""
    t = _safe_topic(topic)
    with _lock:
        _hydrate_ring_from_disk(t)
        _prune_ring(_ring(t))
        ring = list(_ring(t))
    cap = limit if limit is not None else RING_MAX_LINES
    out = []
    missing_db: list[dict[str, Any]] = []
    for row in ring[-cap:]:
        if not row.get("id"):
            missing_db.append(row)
        clean = {k: v for k, v in row.items() if not str(k).startswith("_")}
        out.append(clean)
    out = dedupe_log_rows(out)
    if missing_db:
        try:
            from clevertree_chat import history_db

            history_db.upsert_messages_bulk(missing_db)
            out = dedupe_log_rows(
                [
                    {k: v for k, v in row.items() if not str(k).startswith("_")}
                    for row in ring[-cap:]
                ]
            )
        except Exception:
            pass
    try:
        from clevertree_chat import history_db

        out = history_db.attach_translations(out, target_lang=target_lang)
    except Exception:
        pass
    return out


def find_by_msgid(topic: str, msgid: str) -> dict[str, Any] | None:
    """Look up a cached line by IRC msgid (newest match wins)."""
    mid = (msgid or "").strip()
    if not mid:
        return None
    for row in reversed(recent(topic, limit=RING_MAX_LINES)):
        if str(row.get("msgid") or "") == mid:
            return row
    return None


def append_line(
    topic: str,
    *,
    body: str,
    visitor: str,
    source: str = "web",
    nick: str = "",
    channel: str = "",
    msgid: str = "",
    ts: str = "",
    rotate: bool = True,
) -> dict[str, Any] | None:
    """Append one chat line to ring + current JSONL segment. Returns the row.

    ``ts`` (UTC ISO8601) sets a backdated timestamp for seed scripts.
    ``rotate=False`` (and ``source=seed``) skips segment enqueue so demo
    lines never become claim/transcript jobs.
    """
    text = (body or "").strip()
    if not text:
        return None
    if is_service_noise_line(text, nick=nick):
        return None
    t = _safe_topic(topic)
    prefix = (os.environ.get("CLEVERTREE_IRC_PREFIX") or "pt").strip() or "pt"
    ch = channel or channel_for_topic(prefix, t)
    src = (source or "web").strip() or "web"
    epoch = time.time()
    ts_out = (ts or "").strip() or _utc_now()
    if ts:
        try:
            epoch = datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
        except Exception:
            epoch = time.time()
            ts_out = _utc_now()
    row: dict[str, Any] = {
        "ts": ts_out,
        "topic": t,
        "channel": ch,
        "visitor": (visitor or "").strip(),
        "nick": (nick or "").strip(),
        "body": text,
        "source": src,
        "_epoch": epoch,
    }
    mid = (msgid or "").strip()
    if mid:
        row["msgid"] = mid
    ck = _content_key(row)

    with _lock:
        _hydrate_ring_from_disk(t)
        ring = _ring(t)
        existing = _find_ring_duplicate(ring, msgid=mid, content_key=ck)
        if existing is not None:
            return {
                k: v for k, v in existing.items() if not str(k).startswith("_")
            }

        try:
            from clevertree_chat import history_db

            history_db.upsert_message(row)
        except Exception:
            if not row.get("id"):
                row["id"] = mid or (
                    f"msg-{int(row['_epoch'] * 1000)}-{uuidlib.uuid4().hex[:8]}"
                )
        line = json.dumps(
            {k: v for k, v in row.items() if not str(k).startswith("_")},
            separators=(",", ":"),
        )
        raw = (line + "\n").encode("utf-8")
        # Seeded demo lines stay in current.jsonl; never rotate into the claim queue.
        allow_rotate = rotate and src.lower() != "seed"

        ring.append(row)
        _prune_ring(ring)

        topic_dir = irc_logs_dir(t)
        current = topic_dir / "current.jsonl"
        if t not in _segment_started:
            _segment_started[t] = time.time()
            _segment_bytes[t] = 0
            if current.is_file():
                _segment_bytes[t] = current.stat().st_size

        with current.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        _segment_bytes[t] = int(_segment_bytes.get(t) or 0) + len(raw)

        should_rotate = allow_rotate and (
            _segment_bytes[t] >= SEGMENT_MAX_BYTES
            or (
                time.time() - float(_segment_started.get(t) or time.time())
                >= SEGMENT_MAX_AGE_S
            )
        )
        if should_rotate:
            _rotate_locked(t)

    return {k: v for k, v in row.items() if not str(k).startswith("_")}


def _rotate_locked(topic: str) -> Path | None:
    """Close current.jsonl → seg-*.jsonl and enqueue irc_log job. Caller holds _lock."""
    t = _safe_topic(topic)
    topic_dir = irc_logs_dir(t)
    current = topic_dir / "current.jsonl"
    if not current.is_file() or current.stat().st_size == 0:
        _segment_started[t] = time.time()
        _segment_bytes[t] = 0
        return None

    seg_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuidlib.uuid4().hex[:8]
    dest = topic_dir / f"seg-{seg_id}.jsonl"
    current.replace(dest)
    _segment_started[t] = time.time()
    _segment_bytes[t] = 0
    _enqueue_segment_locked(t, dest, seg_id)
    return dest


def _enqueue_segment_locked(topic: str, segment: Path, seg_id: str) -> Path:
    t = _safe_topic(topic)
    prefix = (os.environ.get("CLEVERTREE_IRC_PREFIX") or "pt").strip() or "pt"
    job_id = str(uuidlib.uuid4())
    job = {
        "id": job_id,
        "site": "clevertree",
        "kind": "irc_log",
        "topic": t,
        "channel": channel_for_topic(prefix, t),
        "payload_ref": f"intake://irc-logs/{t}/{segment.name}",
        "payload_path": str(segment),
        "segment_id": seg_id,
        "enqueued_at": _utc_now(),
        "rules_ref": "comments:rules.md",
        "status": "pending",
    }
    path = queue_dir() / f"{job_id}.json"
    path.write_text(json.dumps(job, indent=2) + "\n", encoding="utf-8")
    marker = segment.with_suffix(segment.suffix + ".enqueued")
    marker.write_text(job_id + "\n", encoding="utf-8")
    return path


def rotate_if_needed(topic: str | None = None) -> list[Path]:
    """Rotate current segments that exceed size/age. topic=None → all open topics."""
    rotated: list[Path] = []
    with _lock:
        topics = [_safe_topic(topic)] if topic else list(_segment_started.keys())
        # also scan disk for current.jsonl without in-memory state
        if topic is None:
            base = irc_logs_dir()
            if base.is_dir():
                for child in base.iterdir():
                    if child.is_dir() and (child / "current.jsonl").is_file():
                        topics.append(child.name)
            topics = sorted(set(topics))
        for t in topics:
            cur = irc_logs_dir(t) / "current.jsonl"
            if not cur.is_file() or cur.stat().st_size == 0:
                continue
            started = float(_segment_started.get(t) or cur.stat().st_mtime)
            size = int(_segment_bytes.get(t) or cur.stat().st_size)
            if size >= SEGMENT_MAX_BYTES or (time.time() - started) >= SEGMENT_MAX_AGE_S:
                path = _rotate_locked(t)
                if path:
                    rotated.append(path)
    return rotated


def flush_topic(topic: str) -> Path | None:
    """Force-rotate current segment for a topic (drain / shutdown)."""
    with _lock:
        return _rotate_locked(_safe_topic(topic))


def list_pending_jobs() -> list[dict[str, Any]]:
    jobs = []
    q = queue_dir()
    for path in sorted(q.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if str(data.get("status") or "pending") == "pending":
                data["_job_path"] = str(path)
                jobs.append(data)
        except Exception:
            continue
    return jobs


def mark_job(job_path: str | Path, status: str, **extra: Any) -> None:
    path = Path(job_path)
    if not path.is_file():
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return
    data["status"] = status
    data.update(extra)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

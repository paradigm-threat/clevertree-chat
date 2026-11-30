"""Ring buffer of provider request/response context for the public inspector.

Stored under ``var/clevertree-live/provider_traces/`` (host disk, not git).
Cap ~50 per topic and ~200 global. Never stores API keys.
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from clevertree_chat.irc_log_cache import live_root

log = logging.getLogger("clevertree.provider_trace")

PER_TOPIC_CAP = 50
GLOBAL_CAP = 200
RESPONSE_MAX_CHARS = 12000
MESSAGE_CONTENT_MAX = 24000

_lock = threading.RLock()


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def traces_dir() -> Path:
    path = live_root() / "provider_traces"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _safe_topic(topic: str) -> str:
    t = (topic or "").strip().lstrip("#").lower() or "unknown"
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in t)[:80]


def _topic_path(topic: str) -> Path:
    return traces_dir() / f"{_safe_topic(topic)}.jsonl"


def _index_path() -> Path:
    return traces_dir() / "_index.jsonl"


def _truncate(text: str, limit: int) -> str:
    s = text or ""
    if len(s) <= limit:
        return s
    return s[: limit - 1] + "…"


def _sanitize_messages(messages: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not isinstance(messages, list):
        return out
    for m in messages:
        if not isinstance(m, dict):
            continue
        role = str(m.get("role") or "user")
        content = m.get("content")
        if isinstance(content, list):
            # Vision multimodal — redact image payloads.
            parts = []
            for part in content:
                if not isinstance(part, dict):
                    continue
                if part.get("type") == "image_url":
                    url = ""
                    iu = part.get("image_url")
                    if isinstance(iu, dict):
                        url = str(iu.get("url") or "")
                    if url.startswith("data:"):
                        parts.append({"type": "image_url", "image_url": {"url": "[data-uri redacted]"}})
                    elif url:
                        parts.append({"type": "image_url", "image_url": {"url": _truncate(url, 200)}})
                    else:
                        parts.append({"type": "image_url", "image_url": {"url": "[omitted]"}})
                elif part.get("type") == "text":
                    parts.append(
                        {
                            "type": "text",
                            "text": _truncate(str(part.get("text") or ""), MESSAGE_CONTENT_MAX),
                        }
                    )
                else:
                    parts.append({"type": str(part.get("type") or "unknown")})
            out.append({"role": role, "content": parts})
        else:
            out.append(
                {
                    "role": role,
                    "content": _truncate(str(content or ""), MESSAGE_CONTENT_MAX),
                }
            )
    return out


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict):
                rows.append(row)
    except Exception as exc:
        log.warning("provider_trace read failed %s: %s", path, exc)
    return rows


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    body = "\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in rows)
    if body:
        body += "\n"
    tmp.write_text(body, encoding="utf-8")
    tmp.replace(path)


def record(
    *,
    kind: str,
    topic: str,
    messages: list[dict[str, Any]] | None,
    recipe: dict[str, Any] | None = None,
    provider: str = "",
    model: str = "",
    failover: bool = False,
    response_text: str = "",
    error: str = "",
    latency_ms: float | None = None,
    usage: dict[str, Any] | None = None,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Append one provider call trace. Returns the stored record (summary+body)."""
    topic_slug = _safe_topic(topic)
    entry: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "ts": _utc_now(),
        "kind": (kind or "unknown").strip().lower() or "unknown",
        "topic": topic_slug,
        "provider": (provider or "").strip(),
        "model": (model or "").strip(),
        "failover": bool(failover),
        "recipe": dict(recipe or {}),
        "request": {"messages": _sanitize_messages(messages)},
        "response": {
            "text": _truncate(response_text or "", RESPONSE_MAX_CHARS),
            "error": _truncate(error or "", 800),
        },
        "latency_ms": latency_ms,
        "usage": usage if isinstance(usage, dict) else {},
        "meta": dict(meta or {}),
    }
    with _lock:
        tpath = _topic_path(topic_slug)
        rows = _read_jsonl(tpath)
        rows.append(entry)
        if len(rows) > PER_TOPIC_CAP:
            rows = rows[-PER_TOPIC_CAP:]
        _write_jsonl(tpath, rows)

        ipath = _index_path()
        index = _read_jsonl(ipath)
        index.append(
            {
                "id": entry["id"],
                "ts": entry["ts"],
                "kind": entry["kind"],
                "topic": topic_slug,
                "provider": entry["provider"],
                "model": entry["model"],
                "failover": entry["failover"],
                "error": bool(error),
                "recipe_keys": sorted((entry.get("recipe") or {}).keys()),
            }
        )
        if len(index) > GLOBAL_CAP:
            # Drop oldest; also prune orphaned topic files lightly by rewriting.
            drop = index[:-GLOBAL_CAP]
            index = index[-GLOBAL_CAP:]
            # Best-effort: remove dropped ids from their topic files.
            by_topic: dict[str, set[str]] = {}
            for d in drop:
                by_topic.setdefault(str(d.get("topic") or ""), set()).add(str(d.get("id") or ""))
            for t, ids in by_topic.items():
                if not t or not ids:
                    continue
                tp = _topic_path(t)
                kept = [r for r in _read_jsonl(tp) if str(r.get("id") or "") not in ids]
                _write_jsonl(tp, kept[-PER_TOPIC_CAP:])
        _write_jsonl(ipath, index)
    return entry


def list_for_topic(
    topic: str,
    *,
    limit: int = 20,
    include_bodies: bool = True,
) -> list[dict[str, Any]]:
    """Newest-first traces for a topic."""
    lim = max(1, min(PER_TOPIC_CAP, int(limit or 20)))
    with _lock:
        rows = _read_jsonl(_topic_path(topic))
    rows = list(reversed(rows[-lim:]))
    if include_bodies:
        return rows
    out = []
    for r in rows:
        out.append(
            {
                "id": r.get("id"),
                "ts": r.get("ts"),
                "kind": r.get("kind"),
                "topic": r.get("topic"),
                "provider": r.get("provider"),
                "model": r.get("model"),
                "failover": r.get("failover"),
                "recipe": r.get("recipe") or {},
                "response": {
                    "error": (r.get("response") or {}).get("error") or "",
                    "has_text": bool((r.get("response") or {}).get("text")),
                },
                "redacted": True,
            }
        )
    return out


def get(trace_id: str) -> dict[str, Any] | None:
    tid = (trace_id or "").strip()
    if not tid:
        return None
    with _lock:
        index = _read_jsonl(_index_path())
        topic = ""
        for row in reversed(index):
            if str(row.get("id") or "") == tid:
                topic = str(row.get("topic") or "")
                break
        if not topic:
            # Slow path: scan topic files.
            for path in traces_dir().glob("*.jsonl"):
                if path.name.startswith("_"):
                    continue
                for row in _read_jsonl(path):
                    if str(row.get("id") or "") == tid:
                        return row
            return None
        for row in reversed(_read_jsonl(_topic_path(topic))):
            if str(row.get("id") or "") == tid:
                return row
    return None


def summary_for_list(row: dict[str, Any]) -> dict[str, Any]:
    """Compact list row (always safe to show when not private)."""
    resp = row.get("response") if isinstance(row.get("response"), dict) else {}
    return {
        "id": row.get("id"),
        "ts": row.get("ts"),
        "kind": row.get("kind"),
        "topic": row.get("topic"),
        "provider": row.get("provider"),
        "model": row.get("model"),
        "failover": row.get("failover"),
        "recipe": row.get("recipe") or {},
        "error": bool(resp.get("error")),
        "latency_ms": row.get("latency_ms"),
    }

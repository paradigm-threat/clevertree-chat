"""SQLite history cache + on-demand universal translation store.

**Not** the durable live-chat SoT — Ergo CHATHISTORY is. This DB is a host-local
read/search cache (and translation store) so the room host can hydrate and
translate without round-tripping Ergo for every visitor.

Lives at ``var/clevertree-live/history.sqlite`` (override via
``CLEVERTREE_HISTORY_SQLITE``). Every chat log row gets a stable primary-key
``id`` in ``messages``, while ``message_translations`` and
``translation_feedback`` associate directly with ``messages(id)`` so each
``(message_id, target_lang)`` pair is queued and cached at most once across
all visitors.
"""

from __future__ import annotations

import atexit
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
import uuid as uuidlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

FEEDBACK_MAX_PER_USER = 5

_MARKER_RE = re.compile(
    r"\[\[(?:mp:[a-z0-9_-]+|inbox|[a-z]{1,8})(?:[:\s][^\]]*)?\]\]",
    re.IGNORECASE,
)
_TRAILING_MARKERS_RE = re.compile(
    r"(?:\s*\[\[(?:mp:[a-z0-9_-]+|inbox|[a-z]{1,8})(?:[:\s][^\]]*)?\]\])+\s*$",
    re.IGNORECASE,
)
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_HANDLE_RE = re.compile(r"(?:^|\s)[#@][\w.-]+")
_NICK_PREFIX_RE = re.compile(r"^<[^>\r\n]{1,40}>\s+")

_lock = threading.RLock()
_conns: dict[str, sqlite3.Connection] = {}
_priority_counter = 0

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    ts TEXT NOT NULL,
    topic TEXT NOT NULL,
    channel TEXT NOT NULL,
    nick TEXT NOT NULL DEFAULT '',
    visitor TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'web',
    body TEXT NOT NULL,
    detected_lang TEXT NOT NULL DEFAULT 'und',
    epoch REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_messages_topic_epoch ON messages(topic, epoch);
CREATE INDEX IF NOT EXISTS idx_messages_channel_ts ON messages(channel, ts);

CREATE TABLE IF NOT EXISTS message_translations (
    message_id TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    target_lang TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    translated_text TEXT NOT NULL DEFAULT '',
    source_lang TEXT NOT NULL DEFAULT '',
    provider TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    thumbs_up INTEGER NOT NULL DEFAULT 0,
    thumbs_down INTEGER NOT NULL DEFAULT 0,
    attempts INTEGER NOT NULL DEFAULT 0,
    not_before REAL NOT NULL DEFAULT 0,
    priority_seq INTEGER NOT NULL DEFAULT 0,
    updated_epoch REAL NOT NULL DEFAULT 0,
    last_error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (message_id, target_lang)
);
CREATE INDEX IF NOT EXISTS idx_trans_pending
    ON message_translations(status, not_before, priority_seq DESC);

CREATE TABLE IF NOT EXISTS translation_feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id TEXT NOT NULL,
    target_lang TEXT NOT NULL,
    user_key TEXT NOT NULL,
    vote INTEGER NOT NULL CHECK (vote IN (1, -1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (message_id, target_lang, user_key),
    FOREIGN KEY (message_id, target_lang)
        REFERENCES message_translations(message_id, target_lang)
        ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_feedback_user ON translation_feedback(user_key);
"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _live_root() -> Path:
    env = (os.environ.get("CLEVERTREE_LIVE_ROOT") or "").strip()
    if env:
        path = Path(env)
        path.mkdir(parents=True, exist_ok=True)
        return path
    path = ROOT / "var" / "clevertree-live"
    path.mkdir(parents=True, exist_ok=True)
    return path


def db_path() -> Path:
    override = (os.environ.get("CLEVERTREE_HISTORY_SQLITE") or "").strip()
    if override:
        path = Path(override)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path
    return _live_root() / "history.sqlite"


def _conn() -> sqlite3.Connection:
    target = str(db_path().resolve())
    with _lock:
        existing = _conns.get(target)
        if existing is not None:
            return existing
        if len(_conns) >= 12:
            oldest_key = next(iter(_conns))
            old_conn = _conns.pop(oldest_key, None)
            if old_conn is not None:
                try:
                    old_conn.close()
                except Exception:
                    pass
        conn = sqlite3.connect(target, timeout=15.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(_SCHEMA_SQL)
        conn.commit()
        _conns[target] = conn
        return conn


def close_all() -> None:
    with _lock:
        for conn in _conns.values():
            try:
                conn.close()
            except Exception:
                pass
        _conns.clear()


atexit.register(close_all)


def _next_priority() -> int:
    global _priority_counter
    with _lock:
        _priority_counter += 1
        return int(time.time() * 1000) * 1000 + (_priority_counter % 1000)


def normalize_lang(raw: str | None) -> str:
    code = str(raw or "").strip().lower().replace("_", "-")
    if not code:
        return ""
    primary = code.split("-", 1)[0]
    if primary == "iw":
        return "he"
    if primary == "ji":
        return "yi"
    if primary == "in":
        return "id"
    return primary if primary.isalpha() and len(primary) <= 8 else ""


def supported_langs() -> set[str]:
    """Registered room i18n pack codes (defaults to {'en', 'he'})."""
    index_path = ROOT / "fronts" / "room" / "i18n" / "index.json"
    out = {"en", "he"}
    try:
        rows = json.loads(index_path.read_text(encoding="utf-8"))
        if isinstance(rows, list):
            for item in rows:
                if isinstance(item, dict):
                    code = normalize_lang(str(item.get("code") or ""))
                    if code:
                        out.add(code)
    except Exception:
        pass
    return out


def split_trailing_markers(body: str) -> tuple[str, str, list[str]]:
    """Return (core_text, trailing_suffix, all_markers_in_order)."""
    raw = str(body or "")
    all_markers = [m.group(0) for m in _MARKER_RE.finditer(raw)]
    m = _TRAILING_MARKERS_RE.search(raw)
    if not m:
        return raw.strip(), "", all_markers
    core = raw[: m.start()].strip()
    suffix = m.group(0).strip()
    return core, suffix, all_markers


def reattach_markers(translated_core: str, original_body: str) -> str:
    """Combine translated prose with any trailing/inline markers from original_body."""
    _, trailing_suffix, all_markers = split_trailing_markers(original_body)
    out = str(translated_core or "").strip()
    # Strip any duplicate trailing markers the model echoed before re-attaching canonical ones.
    if trailing_suffix:
        out = _TRAILING_MARKERS_RE.sub("", out).strip()
        out = f"{out} {trailing_suffix}".strip() if out else trailing_suffix
    for marker in all_markers:
        if marker not in out:
            out = f"{out} {marker}".strip()
    return out


def _prose_for_lang_check(body: str) -> str:
    text = _MARKER_RE.sub(" ", str(body or ""))
    text = _NICK_PREFIX_RE.sub("", text.strip())
    text = _URL_RE.sub(" ", text)
    text = _HANDLE_RE.sub(" ", text)
    return text.strip()


def _script_counts(prose: str) -> tuple[int, int, int]:
    he_count = 0
    latin_count = 0
    other_alpha = 0
    for ch in prose:
        code = ord(ch)
        if 0x0590 <= code <= 0x05FF:
            he_count += 1
        elif ("A" <= ch <= "Z") or ("a" <= ch <= "z"):
            latin_count += 1
        elif ch.isalpha():
            other_alpha += 1
    return he_count, latin_count, other_alpha


def detect_script_lang(body: str) -> str:
    """Fast CPU script/language tag ('he' | 'en' | 'und' | 'none')."""
    prose = _prose_for_lang_check(body)
    if not prose or prose.startswith("!"):
        return "none"
    he_count, latin_count, other_alpha = _script_counts(prose)
    total = he_count + latin_count + other_alpha
    if total < 2:
        return "none"
    if he_count >= 2 and latin_count <= he_count * 2:
        return "he"
    if he_count == 0 and other_alpha == 0 and latin_count >= 2:
        return "en"
    if he_count > latin_count:
        return "he"
    return "und"


def needs_translation(body: str, target_lang: str, *, channel_lang: str = "") -> bool:
    """Return True when body has translatable prose not already in target_lang."""
    target = normalize_lang(target_lang)
    if not target:
        return False
    prose = _prose_for_lang_check(body)
    if not prose or prose.startswith("!"):
        return False
    he_count, latin_count, other_alpha = _script_counts(prose)
    total = he_count + latin_count + other_alpha
    if total < 2:
        return False
    # Script already matches the UI language → never spend provider quota.
    # (Do not use channel_lang alone to force Latin→en or Hebrew→he; that
    # burned Free-tier RPD translating English topic lines in #il-general.)
    if target == "en":
        return he_count >= 2 or other_alpha >= 2
    if target == "he":
        if he_count >= 2 and latin_count <= he_count * 2 and other_alpha == 0:
            return False
        return (latin_count + other_alpha) >= 2
    detected = detect_script_lang(body)
    return detected not in {"none", "und", target}


def mint_row_id(
    topic: str,
    *,
    ts: str = "",
    nick: str = "",
    body: str = "",
    msgid: str = "",
    deterministic: bool = False,
) -> str:
    mid = str(msgid or "").strip()
    if mid:
        return mid
    if deterministic:
        digest = hashlib.sha1(
            f"{topic}\0{ts}\0{nick}\0{body}".encode("utf-8")
        ).hexdigest()[:16]
        return f"msg-{digest}"
    ms = int(time.time() * 1000)
    return f"msg-{ms}-{uuidlib.uuid4().hex[:8]}"


def get_message(message_id: str) -> dict[str, Any] | None:
    """Return one history row by id, or None."""
    mid = (message_id or "").strip()
    if not mid:
        return None
    with _lock:
        conn = _conn()
        cur = conn.execute(
            """
            SELECT id, ts, topic, channel, nick, visitor, source, body, detected_lang, epoch
            FROM messages WHERE id = ?
            """,
            (mid,),
        )
        row = cur.fetchone()
    if not row:
        return None
    keys = [
        "id",
        "ts",
        "topic",
        "channel",
        "nick",
        "visitor",
        "source",
        "body",
        "detected_lang",
        "epoch",
    ]
    return {k: row[i] for i, k in enumerate(keys)}


def upsert_message(row: dict[str, Any]) -> dict[str, Any]:
    """Ensure row has an ``id`` + ``detected_lang`` and persist to SQLite."""
    topic = str(row.get("topic") or "general").strip() or "general"
    ts = str(row.get("ts") or _utc_now())
    nick = str(row.get("nick") or "").strip()
    body = str(row.get("body") or "").strip()
    msgid = str(row.get("msgid") or "").strip()
    row_id = str(row.get("id") or "").strip() or mint_row_id(
        topic,
        ts=ts,
        nick=nick,
        body=body,
        msgid=msgid,
        deterministic=bool(row.get("_hydrated")),
    )
    detected = str(row.get("detected_lang") or "").strip() or detect_script_lang(body)
    epoch = float(row.get("_epoch") or 0)
    if not epoch:
        try:
            epoch = datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
        except Exception:
            epoch = time.time()
    channel = str(row.get("channel") or f"#{topic}").strip()
    visitor = str(row.get("visitor") or "").strip()
    source = str(row.get("source") or "web").strip() or "web"

    with _lock:
        conn = _conn()
        conn.execute(
            """
            INSERT INTO messages (id, ts, topic, channel, nick, visitor, source, body, detected_lang, epoch)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                ts = excluded.ts,
                topic = excluded.topic,
                channel = excluded.channel,
                nick = CASE WHEN excluded.nick != '' THEN excluded.nick ELSE messages.nick END,
                body = excluded.body,
                detected_lang = excluded.detected_lang,
                epoch = excluded.epoch
            """,
            (row_id, ts, topic, channel, nick, visitor, source, body, detected, epoch),
        )
        conn.commit()
    row["id"] = row_id
    row["detected_lang"] = detected
    return row


def upsert_messages_bulk(rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    params: list[tuple[Any, ...]] = []
    for row in rows:
        topic = str(row.get("topic") or "general").strip() or "general"
        ts = str(row.get("ts") or _utc_now())
        nick = str(row.get("nick") or "").strip()
        body = str(row.get("body") or "").strip()
        if not body:
            continue
        msgid = str(row.get("msgid") or "").strip()
        row_id = str(row.get("id") or "").strip() or mint_row_id(
            topic,
            ts=ts,
            nick=nick,
            body=body,
            msgid=msgid,
            deterministic=True,
        )
        detected = str(row.get("detected_lang") or "").strip() or detect_script_lang(body)
        epoch = float(row.get("_epoch") or 0) or time.time()
        channel = str(row.get("channel") or f"#{topic}").strip()
        visitor = str(row.get("visitor") or "").strip()
        source = str(row.get("source") or "web").strip() or "web"
        row["id"] = row_id
        row["detected_lang"] = detected
        params.append(
            (row_id, ts, topic, channel, nick, visitor, source, body, detected, epoch)
        )
    if not params:
        return
    with _lock:
        conn = _conn()
        conn.executemany(
            """
            INSERT INTO messages (id, ts, topic, channel, nick, visitor, source, body, detected_lang, epoch)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                body = excluded.body,
                detected_lang = excluded.detected_lang
            """,
            params,
        )
        conn.commit()


def attach_translations(
    rows: list[dict[str, Any]],
    *,
    target_lang: str = "",
) -> list[dict[str, Any]]:
    """Attach ready translations (and same_lang flags) onto history rows."""
    if not rows:
        return rows
    ids = [str(r.get("id") or "") for r in rows if r.get("id")]
    if not ids:
        return rows
    lang = normalize_lang(target_lang)
    placeholders = ",".join("?" for _ in ids)
    sql = (
        f"SELECT message_id, target_lang, status, translated_text, provider, model, "
        f"thumbs_up, thumbs_down FROM message_translations "
        f"WHERE message_id IN ({placeholders}) AND status IN ('ready', 'same_lang')"
    )
    args: list[Any] = list(ids)
    if lang:
        sql += " AND target_lang = ?"
        args.append(lang)
    with _lock:
        conn = _conn()
        fetched = conn.execute(sql, args).fetchall()
    by_msg: dict[str, dict[str, Any]] = {}
    same_by_msg: dict[str, list[str]] = {}
    for tr_row in fetched:
        mid = str(tr_row["message_id"])
        tl = str(tr_row["target_lang"])
        st = str(tr_row["status"])
        if st == "same_lang":
            same_by_msg.setdefault(mid, []).append(tl)
            continue
        txt = str(tr_row["translated_text"] or "").strip()
        if not txt:
            continue
        by_msg.setdefault(mid, {})[tl] = {
            "text": txt,
            "thumbs_up": int(tr_row["thumbs_up"] or 0),
            "thumbs_down": int(tr_row["thumbs_down"] or 0),
            "provider": str(tr_row["provider"] or ""),
            "model": str(tr_row["model"] or ""),
        }
    out: list[dict[str, Any]] = []
    for r in rows:
        mid = str(r.get("id") or "")
        copy = dict(r)
        if mid in by_msg:
            copy["translations"] = by_msg[mid]
        if mid in same_by_msg:
            copy["same_lang"] = same_by_msg[mid]
        out.append(copy)
    return out


def translation_status(
    message_ids: list[str],
    target_lang: str,
) -> dict[str, Any]:
    """Per-id status for reconnect/backup — never enqueues."""
    lang = normalize_lang(target_lang)
    if not lang:
        return {"statuses": {}, "target_lang": ""}
    clean: list[str] = []
    seen: set[str] = set()
    for raw in message_ids or []:
        mid = str(raw or "").strip()
        if mid and mid not in seen:
            seen.add(mid)
            clean.append(mid)
        if len(clean) >= 32:
            break
    if not clean:
        return {"statuses": {}, "target_lang": lang}
    ph = ",".join("?" for _ in clean)
    with _lock:
        conn = _conn()
        rows = conn.execute(
            f"""
            SELECT message_id, status, translated_text, provider, model, last_error,
                   thumbs_up, thumbs_down
            FROM message_translations
            WHERE target_lang = ? AND message_id IN ({ph})
            """,
            [lang, *clean],
        ).fetchall()
    by_id = {str(r["message_id"]): dict(r) for r in rows}
    statuses: dict[str, Any] = {}
    for mid in clean:
        row = by_id.get(mid)
        if not row:
            statuses[mid] = {"status": "missing"}
            continue
        st = str(row.get("status") or "")
        entry: dict[str, Any] = {"status": st}
        if st == "ready" and str(row.get("translated_text") or "").strip():
            entry["text"] = str(row["translated_text"]).strip()
            entry["provider"] = str(row.get("provider") or "")
            entry["model"] = str(row.get("model") or "")
            entry["thumbs_up"] = int(row.get("thumbs_up") or 0)
            entry["thumbs_down"] = int(row.get("thumbs_down") or 0)
        if st == "same_lang":
            entry["same_lang"] = True
        if row.get("last_error"):
            entry["error"] = str(row["last_error"])[:200]
        statuses[mid] = entry
    return {"statuses": statuses, "target_lang": lang}


def enqueue_or_get_translations(
    topic: str,
    message_ids: list[str],
    target_lang: str,
    *,
    channel_lang: str = "",
) -> dict[str, Any]:
    """Return cached translations immediately and enqueue only uncached misses.

    Preserves the caller's ``message_ids`` priority order so visible viewport
    lines are leased ahead of older scrollback lines.
    """
    lang = normalize_lang(target_lang)
    if not lang or lang not in supported_langs():
        raise ValueError("unsupported_lang")
    clean_ids: list[str] = []
    seen: set[str] = set()
    for raw_id in message_ids:
        mid = str(raw_id or "").strip()
        if mid and len(mid) <= 128 and mid not in seen:
            seen.add(mid)
            clean_ids.append(mid)
        if len(clean_ids) >= 25:
            break
    if not clean_ids:
        return {"cached": {}, "queued": [], "same_lang": [], "newly_enqueued": 0}

    t = str(topic or "").strip().lower()
    placeholders = ",".join("?" for _ in clean_ids)
    now = time.time()
    stamp = _utc_now()
    cached: dict[str, dict[str, Any]] = {}
    queued: list[str] = []
    same_lang: list[str] = []
    newly_enqueued = 0

    with _lock:
        conn = _conn()
        msg_rows = conn.execute(
            f"SELECT id, topic, body, detected_lang FROM messages "
            f"WHERE topic = ? AND id IN ({placeholders})",
            [t, *clean_ids],
        ).fetchall()
        msg_by_id = {str(r["id"]): dict(r) for r in msg_rows}
        if not msg_by_id:
            return {"cached": {}, "queued": [], "same_lang": [], "newly_enqueued": 0}

        found_ids = [mid for mid in clean_ids if mid in msg_by_id]
        ph2 = ",".join("?" for _ in found_ids)
        tr_rows = conn.execute(
            f"SELECT * FROM message_translations "
            f"WHERE target_lang = ? AND message_id IN ({ph2})",
            [lang, *found_ids],
        ).fetchall()
        tr_by_id = {str(r["message_id"]): dict(r) for r in tr_rows}

        # Assign higher priority_seq to earlier items in clean_ids (newest visible first).
        base_prio = _next_priority() + len(found_ids)
        for offset, mid in enumerate(found_ids):
            prio = base_prio - offset
            msg = msg_by_id[mid]
            existing = tr_by_id.get(mid)
            if existing is not None:
                st = str(existing.get("status") or "")
                if st == "ready" and str(existing.get("translated_text") or "").strip():
                    cached[mid] = {
                        "text": str(existing["translated_text"]),
                        "thumbs_up": int(existing.get("thumbs_up") or 0),
                        "thumbs_down": int(existing.get("thumbs_down") or 0),
                        "provider": str(existing.get("provider") or ""),
                        "model": str(existing.get("model") or ""),
                    }
                    continue
                if st == "same_lang":
                    same_lang.append(mid)
                    continue
                if st in {"pending", "leased"}:
                    if st == "pending":
                        # Bump priority if a viewer is actively looking at this line now.
                        conn.execute(
                            "UPDATE message_translations SET priority_seq = MAX(priority_seq, ?) "
                            "WHERE message_id = ? AND target_lang = ?",
                            (prio, mid, lang),
                        )
                    queued.append(mid)
                    continue
                if st == "failed" and (
                    int(existing.get("attempts") or 0) >= 3
                    or float(existing.get("not_before") or 0) > now
                ):
                    continue

            body = str(msg.get("body") or "")
            if not needs_translation(body, lang, channel_lang=channel_lang):
                conn.execute(
                    """
                    INSERT INTO message_translations (
                        message_id, target_lang, status, source_lang,
                        updated_epoch, created_at, updated_at
                    ) VALUES (?, ?, 'same_lang', ?, ?, ?, ?)
                    ON CONFLICT(message_id, target_lang) DO UPDATE SET
                        status = 'same_lang',
                        updated_epoch = excluded.updated_epoch,
                        updated_at = excluded.updated_at
                    """,
                    (mid, lang, str(msg.get("detected_lang") or ""), now, stamp, stamp),
                )
                same_lang.append(mid)
                continue

            conn.execute(
                """
                INSERT INTO message_translations (
                    message_id, target_lang, status, source_lang,
                    priority_seq, not_before, updated_epoch, created_at, updated_at
                ) VALUES (?, ?, 'pending', ?, ?, 0, ?, ?, ?)
                ON CONFLICT(message_id, target_lang) DO UPDATE SET
                    status = 'pending',
                    priority_seq = excluded.priority_seq,
                    not_before = 0,
                    updated_epoch = excluded.updated_epoch,
                    updated_at = excluded.updated_at
                """,
                (mid, lang, str(msg.get("detected_lang") or ""), prio, now, stamp, stamp),
            )
            queued.append(mid)
            newly_enqueued += 1

        conn.commit()
    return {
        "cached": cached,
        "queued": queued,
        "same_lang": same_lang,
        "newly_enqueued": newly_enqueued,
    }


def lease_pending_batch(
    *,
    limit: int = 8,
    lease_ttl_s: float = 90.0,
) -> tuple[str, str, list[dict[str, Any]]] | None:
    """Atomically lease up to ``limit`` due rows for one ``(topic, target_lang)``."""
    cap = max(1, min(20, int(limit or 8)))
    now = time.time()
    stamp = _utc_now()
    with _lock:
        conn = _conn()
        # Reclaim stale leases if a worker crashed mid-flight.
        conn.execute(
            """
            UPDATE message_translations
            SET status = 'pending', updated_epoch = ?, updated_at = ?
            WHERE status = 'leased' AND updated_epoch < ?
            """,
            (now, stamp, now - lease_ttl_s),
        )
        head = conn.execute(
            """
            SELECT m.topic, mt.target_lang
            FROM message_translations mt
            JOIN messages m ON m.id = mt.message_id
            WHERE mt.status = 'pending' AND mt.not_before <= ?
            ORDER BY mt.priority_seq DESC
            LIMIT 1
            """,
            (now,),
        ).fetchone()
        if head is None:
            conn.commit()
            return None
        topic = str(head["topic"])
        target_lang = str(head["target_lang"])
        rows = conn.execute(
            """
            SELECT m.id, m.ts, m.topic, m.channel, m.nick, m.body, m.detected_lang,
                   mt.attempts
            FROM message_translations mt
            JOIN messages m ON m.id = mt.message_id
            WHERE m.topic = ? AND mt.target_lang = ?
              AND mt.status = 'pending' AND mt.not_before <= ?
            ORDER BY mt.priority_seq DESC
            LIMIT ?
            """,
            (topic, target_lang, now, cap),
        ).fetchall()
        if not rows:
            conn.commit()
            return None
        ids = [str(r["id"]) for r in rows]
        ph = ",".join("?" for _ in ids)
        conn.execute(
            f"""
            UPDATE message_translations
            SET status = 'leased',
                attempts = attempts + 1,
                updated_epoch = ?,
                updated_at = ?
            WHERE target_lang = ? AND message_id IN ({ph})
            """,
            [now, stamp, target_lang, *ids],
        )
        conn.commit()
        return topic, target_lang, [dict(r) for r in rows]


def complete_translations(
    target_lang: str,
    translated_by_id: dict[str, str],
    *,
    provider: str,
    model: str,
) -> dict[str, dict[str, Any]]:
    """Persist completed translations and return broadcast-ready payload per id."""
    lang = normalize_lang(target_lang)
    if not lang or not translated_by_id:
        return {}
    now = time.time()
    stamp = _utc_now()
    saved: dict[str, dict[str, Any]] = {}
    with _lock:
        conn = _conn()
        for mid, raw_text in translated_by_id.items():
            orig = conn.execute(
                "SELECT body FROM messages WHERE id = ?", (mid,)
            ).fetchone()
            if orig is None:
                continue
            final_text = reattach_markers(raw_text, str(orig["body"] or ""))
            if not final_text:
                continue
            conn.execute(
                """
                UPDATE message_translations
                SET status = 'ready',
                    translated_text = ?,
                    provider = ?,
                    model = ?,
                    last_error = '',
                    updated_epoch = ?,
                    updated_at = ?
                WHERE message_id = ? AND target_lang = ?
                """,
                (final_text, provider, model, now, stamp, mid, lang),
            )
            cur = conn.execute(
                "SELECT thumbs_up, thumbs_down FROM message_translations "
                "WHERE message_id = ? AND target_lang = ?",
                (mid, lang),
            ).fetchone()
            saved[mid] = {
                "text": final_text,
                "thumbs_up": int(cur["thumbs_up"] or 0) if cur else 0,
                "thumbs_down": int(cur["thumbs_down"] or 0) if cur else 0,
                "provider": provider,
                "model": model,
            }
        conn.commit()
    return saved


def defer_leased(
    message_ids: list[str],
    target_lang: str,
    *,
    retry_after_s: float = 15.0,
    error: str = "",
) -> None:
    """Return leased rows to pending with a backoff timestamp (e.g. on 429 / soft cap)."""
    lang = normalize_lang(target_lang)
    ids = [str(m) for m in message_ids if m]
    if not lang or not ids:
        return
    now = time.time()
    not_before = now + max(1.0, float(retry_after_s or 15.0))
    stamp = _utc_now()
    ph = ",".join("?" for _ in ids)
    with _lock:
        conn = _conn()
        conn.execute(
            f"""
            UPDATE message_translations
            SET status = 'pending',
                attempts = MAX(0, attempts - 1),
                not_before = ?,
                last_error = ?,
                updated_epoch = ?,
                updated_at = ?
            WHERE target_lang = ? AND message_id IN ({ph})
            """,
            [not_before, str(error or "")[:240], now, stamp, lang, *ids],
        )
        conn.commit()


def fail_leased(
    message_ids: list[str],
    target_lang: str,
    *,
    error: str,
) -> None:
    """Retry transient failures up to 3 attempts; mark failed afterwards."""
    lang = normalize_lang(target_lang)
    ids = [str(m) for m in message_ids if m]
    if not lang or not ids:
        return
    now = time.time()
    stamp = _utc_now()
    err = str(error or "translation_failed")[:240]
    ph = ",".join("?" for _ in ids)
    with _lock:
        conn = _conn()
        conn.execute(
            f"""
            UPDATE message_translations
            SET status = CASE WHEN attempts < 3 THEN 'pending' ELSE 'failed' END,
                not_before = CASE WHEN attempts < 3 THEN ? ELSE not_before END,
                last_error = ?,
                updated_epoch = ?,
                updated_at = ?
            WHERE target_lang = ? AND message_id IN ({ph})
            """,
            [now + 25.0, err, now, stamp, lang, *ids],
        )
        conn.commit()


def derive_user_key(visitor: str = "", client_ip: str = "", pepper: bytes = b"") -> str:
    raw_vis = str(visitor or "").strip()
    if raw_vis:
        try:
            return f"visitor:{uuidlib.UUID(raw_vis)}"
        except ValueError:
            pass
    ip = str(client_ip or "anon").strip() or "anon"
    salt = pepper or (os.environ.get("CLEVERTREE_AUTH_PEPPER") or "clevertree-local-pepper").encode()
    digest = hashlib.sha256(salt + b":" + ip.encode("utf-8")).hexdigest()[:16]
    return f"ip:{digest}"


def record_feedback(
    *,
    topic: str = "",
    message_id: str,
    target_lang: str,
    user_key: str,
    vote: int,
    max_per_user: int = FEEDBACK_MAX_PER_USER,
) -> dict[str, Any]:
    """Store thumbs-up (+1) / thumbs-down (-1) / clear (0) statistic in SQLite.

    Enforces a soft cap of ``max_per_user`` distinct feedback entries per
    ``user_key``. Updating or clearing an existing vote on the same
    ``(message_id, target_lang)`` is always allowed.
    """
    mid = str(message_id or "").strip()
    lang = normalize_lang(target_lang)
    ukey = str(user_key or "").strip()
    if not mid or not lang or not ukey:
        raise ValueError("message_id_and_lang_required")
    if vote not in (1, -1, 0):
        raise ValueError("vote_must_be_1_or_neg1_or_0")

    stamp = _utc_now()
    now = time.time()
    with _lock:
        conn = _conn()
        tr_row = conn.execute(
            """
            SELECT mt.status, m.topic
            FROM message_translations mt
            JOIN messages m ON m.id = mt.message_id
            WHERE mt.message_id = ? AND mt.target_lang = ?
            """,
            (mid, lang),
        ).fetchone()
        if tr_row is None or str(tr_row["status"]) != "ready":
            return {"ok": False, "error": "translation_not_found"}
        if topic and str(tr_row["topic"]) != str(topic).strip().lower():
            return {"ok": False, "error": "translation_not_found"}

        existing = conn.execute(
            "SELECT id, vote FROM translation_feedback "
            "WHERE message_id = ? AND target_lang = ? AND user_key = ?",
            (mid, lang, ukey),
        ).fetchone()

        if vote == 0:
            if existing is not None:
                conn.execute(
                    "DELETE FROM translation_feedback WHERE id = ?",
                    (int(existing["id"]),),
                )
        elif existing is not None:
            conn.execute(
                "UPDATE translation_feedback SET vote = ?, updated_at = ? WHERE id = ?",
                (int(vote), stamp, int(existing["id"])),
            )
        else:
            used_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM translation_feedback WHERE user_key = ?",
                (ukey,),
            ).fetchone()
            used_now = int(used_row["cnt"] or 0) if used_row else 0
            if max_per_user > 0 and used_now >= max_per_user:
                agg = conn.execute(
                    "SELECT thumbs_up, thumbs_down FROM message_translations "
                    "WHERE message_id = ? AND target_lang = ?",
                    (mid, lang),
                ).fetchone()
                return {
                    "ok": False,
                    "error": "feedback_limit_reached",
                    "limit": max_per_user,
                    "used_feedback": used_now,
                    "remaining_feedback": 0,
                    "thumbs_up": int(agg["thumbs_up"] or 0) if agg else 0,
                    "thumbs_down": int(agg["thumbs_down"] or 0) if agg else 0,
                }
            conn.execute(
                """
                INSERT INTO translation_feedback
                    (message_id, target_lang, user_key, vote, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (mid, lang, ukey, int(vote), stamp, stamp),
            )

        counts = conn.execute(
            """
            SELECT
                COALESCE(SUM(CASE WHEN vote = 1 THEN 1 ELSE 0 END), 0) AS up_cnt,
                COALESCE(SUM(CASE WHEN vote = -1 THEN 1 ELSE 0 END), 0) AS down_cnt
            FROM translation_feedback
            WHERE message_id = ? AND target_lang = ?
            """,
            (mid, lang),
        ).fetchone()
        up_cnt = int(counts["up_cnt"] or 0) if counts else 0
        down_cnt = int(counts["down_cnt"] or 0) if counts else 0
        conn.execute(
            """
            UPDATE message_translations
            SET thumbs_up = ?, thumbs_down = ?, updated_epoch = ?, updated_at = ?
            WHERE message_id = ? AND target_lang = ?
            """,
            (up_cnt, down_cnt, now, stamp, mid, lang),
        )
        used_after_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM translation_feedback WHERE user_key = ?",
            (ukey,),
        ).fetchone()
        used_after = int(used_after_row["cnt"] or 0) if used_after_row else 0
        conn.commit()
    return {
        "ok": True,
        "message_id": mid,
        "target_lang": lang,
        "vote": int(vote),
        "thumbs_up": up_cnt,
        "thumbs_down": down_cnt,
        "used_feedback": used_after,
        "remaining_feedback": max(0, max_per_user - used_after),
    }


def pending_count() -> int:
    with _lock:
        conn = _conn()
        row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM message_translations WHERE status = 'pending'"
        ).fetchone()
        return int(row["cnt"] or 0) if row else 0

"""Ephemeral alert journal + digest aggregator for MCP check_updates / #alerts.

Host disk only (gitignored). Rules from docs/alerts.md or var/…/alerts.md.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from clevertree_chat.irc_log_cache import live_root

ROOT = Path(__file__).resolve().parents[1]
_lock = threading.RLock()

_DEFAULTS = {
    "digest_interval_s": 60,
    "catchup_gap_s": 600,
    "historic_bucket": "hour",
    "max_lines": 500,
    "max_age_hours": 48,
    "repo_mtime_scan": True,
    "repo_mtime_tips_cap": 40,
    "alerts_channel": "#alerts",
}

_BOT_NICKS_DEFAULT = frozenset(
    {"clevertree-si", "clevertree-ai", "relay-bot", "clevertree"}
)


def bundled_alerts_path() -> Path:
    return ROOT / "docs" / "alerts.md"


def host_alerts_path() -> Path:
    return live_root() / "alerts.md"


def alerts_dir() -> Path:
    path = live_root() / "alerts"
    path.mkdir(parents=True, exist_ok=True)
    return path


def journal_path() -> Path:
    return alerts_dir() / "journal.jsonl"


def state_path() -> Path:
    return alerts_dir() / "digest_state.json"


def cursors_dir() -> Path:
    path = alerts_dir() / "cursors"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_int_key(text: str, key: str, default: int) -> int:
    # e.g. digest_interval_s: 60  or  **60** seconds
    pat = re.compile(rf"(?im)^\s*(?:[-*]\s*)?(?:\*\*)?{re.escape(key)}(?:\*\*)?\s*[:=]\s*(\d+)")
    m = pat.search(text or "")
    if m:
        try:
            return max(0, int(m.group(1)))
        except ValueError:
            pass
    return default


def _parse_bool_key(text: str, key: str, default: bool) -> bool:
    pat = re.compile(
        rf"(?im)^\s*(?:[-*]\s*)?(?:\*\*)?{re.escape(key)}(?:\*\*)?\s*[:=]\s*(true|false|1|0|yes|no|on|off)\b"
    )
    m = pat.search(text or "")
    if not m:
        return default
    return m.group(1).lower() in {"true", "1", "yes", "on"}


def load_alerts_text() -> str:
    override = host_alerts_path()
    if override.is_file():
        try:
            text = override.read_text(encoding="utf-8")
            if text.strip():
                return text
        except OSError:
            pass
    bundled = bundled_alerts_path()
    if bundled.is_file():
        try:
            return bundled.read_text(encoding="utf-8")
        except OSError:
            pass
    return ""


def load_rules() -> dict[str, Any]:
    text = load_alerts_text()
    rules = dict(_DEFAULTS)
    if not text:
        return rules
    rules["digest_interval_s"] = _parse_int_key(
        text, "digest_interval_s", int(rules["digest_interval_s"])
    )
    rules["max_lines"] = _parse_int_key(text, "max_lines", int(rules["max_lines"]))
    rules["max_age_hours"] = _parse_int_key(
        text, "max_age_hours", int(rules["max_age_hours"])
    )
    rules["repo_mtime_tips_cap"] = _parse_int_key(
        text, "repo_mtime_tips_cap", int(rules["repo_mtime_tips_cap"])
    )
    rules["repo_mtime_scan"] = _parse_bool_key(
        text, "repo_mtime_scan", bool(rules["repo_mtime_scan"])
    )
    rules["catchup_gap_s"] = _parse_int_key(
        text, "catchup_gap_s", int(rules["catchup_gap_s"])
    )
    m_bucket = re.search(
        r"(?im)^\s*(?:[-*]\s*)?historic_bucket\s*[:=]\s*([a-z0-9_-]+)", text
    )
    if m_bucket:
        rules["historic_bucket"] = m_bucket.group(1).strip().lower() or "hour"
    m = re.search(r"(?im)^\s*(?:[-*]\s*)?alerts_channel\s*[:=]\s*#?([a-z0-9_-]+)", text)
    if m:
        rules["alerts_channel"] = "#" + m.group(1).lstrip("#")
    return rules


def _bot_nicks() -> set[str]:
    raw = os.environ.get(
        "CLEVERTREE_IRC_BOT_NICKS",
        "clevertree-si,clevertree-ai,relay-bot",
    )
    nicks = {n.strip().lower() for n in raw.split(",") if n.strip()} | set(_BOT_NICKS_DEFAULT)
    nick = (os.environ.get("CLEVERTREE_IRC_NICK") or "").strip().lower()
    if nick:
        nicks.add(nick)
    return nicks


def _is_noise_line(row: dict[str, Any], bots: set[str]) -> bool:
    nick = str(row.get("nick") or row.get("visitor") or "").strip().lower()
    if nick in bots:
        return True
    body = str(row.get("body") or "").strip()
    low = body.lower()
    if low.startswith("si:") or low.startswith("si question"):
        return True
    if low.startswith("alert seq=") or low.startswith("alert historic"):
        return True
    return False


def _load_state() -> dict[str, Any]:
    path = state_path()
    if not path.is_file():
        return {
            "last_seq": 0,
            "last_digest_ts": 0.0,
            "tip_hwm": {},
            "claim_ids": [],
            "approval_ids": [],
            "tip_mtimes": {},
        }
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_state(state: dict[str, Any]) -> None:
    state_path().write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def _read_journal_lines() -> list[dict[str, Any]]:
    path = journal_path()
    if not path.is_file():
        return []
    out: list[dict[str, Any]] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict) and row.get("seq") is not None:
                out.append(row)
    except OSError:
        return []
    return out


def _write_journal_lines(rows: list[dict[str, Any]]) -> None:
    path = journal_path()
    text = "".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows)
    path.write_text(text, encoding="utf-8")


def prune_journal(*, max_lines: int | None = None, max_age_hours: float | None = None) -> int:
    """Prune journal; return number of rows dropped."""
    rules = load_rules()
    cap = int(max_lines if max_lines is not None else rules["max_lines"])
    age_h = float(max_age_hours if max_age_hours is not None else rules["max_age_hours"])
    cutoff = time.time() - max(0.0, age_h) * 3600.0
    with _lock:
        rows = _read_journal_lines()
        before = len(rows)
        kept: list[dict[str, Any]] = []
        for row in rows:
            ep = _row_epoch(row)
            # historic_hour survives age prune (until max_lines) so MCP can walk backfill
            if (
                age_h > 0
                and ep
                and ep < cutoff
                and str(row.get("kind") or "") != "historic_hour"
            ):
                continue
            kept.append(row)
        if cap > 0 and len(kept) > cap:
            kept = kept[-cap:]
        if len(kept) != before:
            _write_journal_lines(kept)
        return before - len(kept)


def _row_epoch(row: dict[str, Any]) -> float:
    if row.get("_epoch"):
        try:
            return float(row["_epoch"])
        except (TypeError, ValueError):
            pass
    ts = str(row.get("ts") or "")
    if not ts:
        return 0.0
    try:
        if ts.isdigit():
            return float(ts)
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return 0.0


def journal_head_seq() -> int:
    rows = _read_journal_lines()
    if not rows:
        return 0
    try:
        return int(rows[0].get("seq") or 0)
    except (TypeError, ValueError):
        return 0


def journal_tail_seq() -> int:
    rows = _read_journal_lines()
    if not rows:
        return 0
    try:
        return int(rows[-1].get("seq") or 0)
    except (TypeError, ValueError):
        return 0


def append_record(
    *,
    kind: str,
    summary: str,
    pointers: dict[str, Any] | None = None,
    sample_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Append one journal line; prune afterward. Returns the record."""
    rules = load_rules()
    with _lock:
        state = _load_state()
        seq = int(state.get("last_seq") or 0) + 1
        # Prefer max(journal tail, state) if journal exists
        tail = journal_tail_seq()
        if tail >= seq:
            seq = tail + 1
        rec = {
            "seq": seq,
            "ts": _utc_now(),
            "kind": (kind or "irc_digest").strip()[:40],
            "summary": (summary or "").strip()[:500],
            "pointers": pointers or {},
        }
        if sample_ids:
            rec["sample_ids"] = [str(x)[:80] for x in sample_ids[:20]]
        rows = _read_journal_lines()
        rows.append(rec)
        _write_journal_lines(rows)
        state["last_seq"] = seq
        state["last_digest_ts"] = time.time()
        _save_state(state)
    prune_journal(
        max_lines=int(rules["max_lines"]),
        max_age_hours=float(rules["max_age_hours"]),
    )
    return rec


def read_from_seq(cursor: int | str | None, *, limit: int = 50) -> tuple[list[dict[str, Any]], int]:
    """Return (alerts after cursor, next_cursor).

    cursor 0 / missing / invalid → start at oldest retained (journal head).
    next_cursor = last seq consumed (or head-1 if empty journal → 0).
    """
    prune_journal()
    rows = _read_journal_lines()
    if not rows:
        return [], 0

    head = int(rows[0].get("seq") or 0)
    try:
        if cursor is None or cursor == "" or str(cursor).strip() in {"0", "null", "none"}:
            cur = 0
        else:
            cur = int(str(cursor).strip())
    except (TypeError, ValueError):
        cur = 0

    # Clamp: if cursor below retained head, agent walks from head
    if cur > 0 and cur < head - 1:
        # still include from head (cursor means "last consumed")
        pass

    out: list[dict[str, Any]] = []
    last = cur
    for row in rows:
        try:
            seq = int(row.get("seq") or 0)
        except (TypeError, ValueError):
            continue
        if cur > 0 and seq <= cur:
            continue
        # cur==0 → include all retained
        out.append(row)
        last = seq
        if len(out) >= max(1, min(int(limit or 50), 200)):
            break
    if not out and cur > 0:
        # Nothing new — keep cursor
        return [], cur
    if not out and cur == 0:
        return [], journal_tail_seq()
    return out, last


def get_alert(seq: int | str) -> dict[str, Any] | None:
    try:
        want = int(str(seq).strip())
    except (TypeError, ValueError):
        return None
    for row in _read_journal_lines():
        try:
            if int(row.get("seq") or 0) == want:
                return row
        except (TypeError, ValueError):
            continue
    return None


def _safe_agent_id(agent_id: str) -> str:
    a = (agent_id or "").strip().lower()
    a = "".join(ch for ch in a if ch.isalnum() or ch in "-_.")[:64]
    return a or "default"


def get_agent_cursor(agent_id: str) -> int:
    path = cursors_dir() / f"{_safe_agent_id(agent_id)}.json"
    if not path.is_file():
        return 0
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return int(data.get("cursor") or 0)
    except Exception:
        return 0


def set_agent_cursor(agent_id: str, cursor: int | str) -> dict[str, Any]:
    aid = _safe_agent_id(agent_id)
    try:
        cur = int(str(cursor).strip())
    except (TypeError, ValueError):
        cur = 0
    cur = max(0, cur)
    path = cursors_dir() / f"{aid}.json"
    payload = {"agent_id": aid, "cursor": cur, "updated_at": _utc_now()}
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, **payload}


def assess_handling(alert: dict[str, Any]) -> dict[str, Any]:
    """Soft heuristics: unhandled | handled | needs_review + prior_actions."""
    pointers = alert.get("pointers") if isinstance(alert.get("pointers"), dict) else {}
    tips = [str(t) for t in (pointers.get("tips") or []) if str(t).strip()]
    channels = [str(c) for c in (pointers.get("channels") or []) if str(c).strip()]
    if not tips and channels:
        tips = [c.lstrip("#") for c in channels]
    prior: list[dict[str, Any]] = []
    status = "unhandled"
    alert_ep = _row_epoch(alert)

    claim_pending_tips: set[str] = set()
    try:
        from clevertree_chat import claim_queue

        for row in claim_queue.list_pending(limit=50):
            tip = str(row.get("topic") or row.get("page") or "").strip().lower()
            if tip:
                claim_pending_tips.add(tip)
                if tip in {t.lower() for t in tips}:
                    prior.append(
                        {
                            "kind": "claim_pending",
                            "id": row.get("id"),
                            "tip": tip,
                            "summary": str(row.get("body") or "")[:120],
                        }
                    )
    except Exception:
        pass

    try:
        from clevertree_chat import staff_approval

        for row in staff_approval.list_pending():
            meta = row.get("meta") if isinstance(row.get("meta"), dict) else {}
            tip = str(meta.get("topic") or meta.get("tip") or "").strip().lower()
            prior.append(
                {
                    "kind": "approval_pending",
                    "id": row.get("id"),
                    "tip": tip,
                    "summary": str(row.get("summary") or "")[:120],
                }
            )
            if tip and tip in {t.lower() for t in tips}:
                status = "needs_review"
    except Exception:
        pass

    # Standing tip files newer than alert → something was written
    try:
        from clevertree_chat import mcp_acl

        root = mcp_acl.comments_root()
        for tip in tips[:12]:
            page = root / "pages" / tip.lstrip("#").lower()
            if not page.is_dir():
                continue
            newest = 0.0
            for p in page.rglob("*"):
                if p.is_file():
                    try:
                        newest = max(newest, p.stat().st_mtime)
                    except OSError:
                        pass
            if newest and alert_ep and newest > alert_ep:
                prior.append(
                    {
                        "kind": "tip_files_newer",
                        "tip": tip,
                        "mtime": datetime.fromtimestamp(
                            newest, tz=timezone.utc
                        ).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    }
                )
                if status == "unhandled":
                    status = "handled"
    except Exception:
        pass

    # Claim backlog for tips cleared while alert mentioned claims
    kind = str(alert.get("kind") or "")
    counts = pointers.get("counts") if isinstance(pointers.get("counts"), dict) else {}
    if kind in {"claim_backlog", "irc_digest"} and tips:
        still = any(t.lower() in claim_pending_tips for t in tips)
        if counts.get("claims", 0) and not still and status == "unhandled":
            status = "handled"
            prior.append({"kind": "claims_cleared", "tips": tips[:8]})
        elif still and status == "unhandled":
            status = "unhandled"

    if kind == "approval_backlog" and not any(
        p.get("kind") == "approval_pending" for p in prior
    ):
        status = "handled"
        prior.append({"kind": "approvals_cleared"})

    return {
        "handling": status,
        "prior_actions": prior[:20],
    }


def _comments_pages_root() -> Path | None:
    try:
        from clevertree_chat import mcp_acl

        root = mcp_acl.comments_root() / "pages"
        return root if root.is_dir() else None
    except Exception:
        return None


def _scan_repo_mtimes(
    state: dict[str, Any], *, cap: int
) -> tuple[list[str], dict[str, float]]:
    """Return (changed tip slugs, updated mtime map)."""
    pages = _comments_pages_root()
    if not pages:
        return [], dict(state.get("tip_mtimes") or {})
    prev = dict(state.get("tip_mtimes") or {})
    changed: list[str] = []
    updated: dict[str, float] = {}
    tips = sorted(p.name for p in pages.iterdir() if p.is_dir())[: max(1, cap)]
    for tip in tips:
        page = pages / tip
        newest = 0.0
        try:
            for p in page.iterdir():
                if p.is_file():
                    newest = max(newest, p.stat().st_mtime)
        except OSError:
            continue
        updated[tip] = newest
        old = float(prev.get(tip) or 0)
        if old and newest > old + 0.5:
            changed.append(tip)
        elif not old and newest:
            # First scan — seed only, don't alert
            pass
    # Keep previous tips not rescanned
    for k, v in prev.items():
        if k not in updated:
            updated[k] = float(v)
    return changed, updated


def build_digest(*, force: bool = False) -> dict[str, Any] | None:
    """Build and optionally append a digest if activity since last tick.

    Returns the journal record when appended, else None.
    """
    from clevertree_chat import irc_log_cache

    rules = load_rules()
    interval = float(rules["digest_interval_s"] or 60)
    now = time.time()
    bots = _bot_nicks()

    with _lock:
        state = _load_state()
        last_ts = float(state.get("last_digest_ts") or 0)
        if not force and last_ts and (now - last_ts) < interval:
            return None

        tip_hwm = dict(state.get("tip_hwm") or {})
        logs_root = irc_log_cache.irc_logs_dir()
        topics: list[str] = []
        if logs_root.is_dir():
            topics = sorted(p.name for p in logs_root.iterdir() if p.is_dir())
        # Always consider common network tips even if empty dirs
        for extra in ("web", "ga-general", "il-general", "staff", "general"):
            if extra not in topics:
                topics.append(extra)

        irc_count = 0
        tip_hits: list[str] = []
        sample_ids: list[str] = []
        new_hwm = dict(tip_hwm)

        for tip in topics:
            if tip.lower() in {"alerts"}:
                continue
            try:
                rows = irc_log_cache.recent(tip, limit=80)
            except Exception:
                continue
            hwm = float(tip_hwm.get(tip) or 0)
            tip_new = 0
            newest = hwm
            # Cold tip: ignore history older than one interval; still catch fresh lines
            seeding = hwm <= 0
            seed_cutoff = now - max(interval, 90.0)
            for row in rows:
                ep = 0.0
                try:
                    ts = str(row.get("ts") or row.get("at") or "")
                    if ts:
                        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                        if dt.tzinfo is None:
                            dt = dt.replace(tzinfo=timezone.utc)
                        ep = dt.timestamp()
                except ValueError:
                    ep = 0.0
                if ep > newest:
                    newest = ep
                if seeding and ep and ep < seed_cutoff:
                    continue
                if hwm and ep and ep <= hwm:
                    continue
                if not hwm and last_ts and ep and ep <= last_ts:
                    continue
                if _is_noise_line(row, bots):
                    continue
                tip_new += 1
                irc_count += 1
                mid = str(row.get("id") or row.get("msgid") or "")
                if mid and len(sample_ids) < 12:
                    sample_ids.append(mid)
            if tip_new:
                tip_hits.append(tip)
            if newest > hwm:
                new_hwm[tip] = newest
            elif tip not in new_hwm and newest:
                new_hwm[tip] = newest

        claim_count = 0
        claim_tips: list[str] = []
        claim_ids: list[str] = []
        try:
            from clevertree_chat import claim_queue

            pending_claims = claim_queue.list_pending(limit=40)
            claim_count = len(pending_claims)
            prev_ids = set(str(x) for x in (state.get("claim_ids") or []))
            for row in pending_claims:
                cid = str(row.get("id") or "")
                claim_ids.append(cid)
                tip = str(row.get("topic") or row.get("page") or "").strip()
                if tip and tip not in claim_tips:
                    claim_tips.append(tip)
            new_claims = [c for c in claim_ids if c and c not in prev_ids]
        except Exception:
            new_claims = []
            claim_ids = list(state.get("claim_ids") or [])

        approval_count = 0
        approval_ids: list[str] = []
        try:
            from clevertree_chat import staff_approval

            pending_appr = staff_approval.list_pending()
            approval_count = len(pending_appr)
            prev_a = set(str(x) for x in (state.get("approval_ids") or []))
            for row in pending_appr:
                aid = str(row.get("id") or "")
                approval_ids.append(aid)
            new_approvals = [a for a in approval_ids if a and a not in prev_a]
        except Exception:
            new_approvals = []
            approval_ids = list(state.get("approval_ids") or [])

        repo_changed: list[str] = []
        tip_mtimes = dict(state.get("tip_mtimes") or {})
        if rules.get("repo_mtime_scan"):
            repo_changed, tip_mtimes = _scan_repo_mtimes(
                state, cap=int(rules.get("repo_mtime_tips_cap") or 40)
            )

        activity = (
            irc_count > 0
            or bool(new_claims)
            or bool(new_approvals)
            or bool(repo_changed)
            or (claim_count > 0 and not last_ts)  # first digest surfaces backlog
            or (approval_count > 0 and not last_ts)
        )
        # Quiet skip when only standing backlog unchanged
        if not activity:
            state["last_digest_ts"] = now
            state["tip_hwm"] = new_hwm
            state["tip_mtimes"] = tip_mtimes
            state["claim_ids"] = claim_ids
            state["approval_ids"] = approval_ids
            _save_state(state)
            return None

        tips = sorted(set(tip_hits + claim_tips + repo_changed))[:24]
        channels = [f"#{t}" if not t.startswith("#") else t for t in tips]
        parts = [f"alert"]
        # seq filled after append
        if irc_count:
            parts.append(f"irc+{irc_count}")
        if tips:
            parts.append("tips=" + ",".join(tips[:8]))
        if claim_count:
            parts.append(f"claims={claim_count}")
        if approval_count:
            parts.append(f"approvals={approval_count}")
        if repo_changed:
            parts.append("repos=" + ",".join(repo_changed[:6]))

        kind = "irc_digest"
        if irc_count == 0 and new_claims and not new_approvals and not repo_changed:
            kind = "claim_backlog"
        elif irc_count == 0 and new_approvals and not new_claims and not repo_changed:
            kind = "approval_backlog"
        elif irc_count == 0 and repo_changed and not new_claims and not new_approvals:
            kind = "repo_digest"

        pointers = {
            "tips": tips,
            "channels": channels,
            "repos": list(repo_changed)[:12],
            "counts": {
                "irc": irc_count,
                "claims": claim_count,
                "approvals": approval_count,
                "repos": len(repo_changed),
            },
        }
        summary_core = " ".join(parts)

        # Append without nested lock — we're already holding _lock; use internal path
        seq = int(state.get("last_seq") or 0) + 1
        tail = journal_tail_seq()
        if tail >= seq:
            seq = tail + 1
        summary = f"alert seq={seq} " + " ".join(parts[1:]) if len(parts) > 1 else f"alert seq={seq}"
        rec = {
            "seq": seq,
            "ts": _utc_now(),
            "kind": kind,
            "summary": summary[:500],
            "pointers": pointers,
            "sample_ids": sample_ids[:20],
            "irc_line": summary[:400],
        }
        rows = _read_journal_lines()
        rows.append(rec)
        _write_journal_lines(rows)
        state["last_seq"] = seq
        state["last_digest_ts"] = now
        state["tip_hwm"] = new_hwm
        state["tip_mtimes"] = tip_mtimes
        state["claim_ids"] = claim_ids
        state["approval_ids"] = approval_ids
        _save_state(state)

    prune_journal(
        max_lines=int(rules["max_lines"]),
        max_age_hours=float(rules["max_age_hours"]),
    )
    # silence unused
    _ = summary_core
    return rec


def post_digest_to_irc(rec: dict[str, Any]) -> bool:
    """PRIVMSG #alerts with digest line. Returns True if sent."""
    rules = load_rules()
    channel = str(rules.get("alerts_channel") or "#alerts")
    line = str(rec.get("irc_line") or rec.get("summary") or "").strip()
    if not line:
        return False
    ch = channel if channel.startswith("#") else f"#{channel}"
    try:
        from clevertree_chat import irc_bridge

        bridge = irc_bridge.get_bridge()
        if bridge and getattr(bridge, "_client", None):
            client = bridge._client
            if client and getattr(client, "ready", False):
                try:
                    bridge.ensure_channel("alerts")
                except Exception:
                    if ch not in getattr(bridge, "_joined", set()):
                        client.join(ch)
                        bridge._joined.add(ch)
                client.privmsg(ch, line[:420])
                return True
    except Exception:
        pass
    # Operator / CLI fallback (no in-process bridge): short-lived client
    return _post_digest_standalone(ch, line[:420])


_standalone_client = None
_standalone_lock = threading.RLock()


def _post_digest_standalone(channel: str, line: str) -> bool:
    """Reuse one short-lived IRC client for backfill bursts."""
    global _standalone_client
    from clevertree_chat.irc_client import IrcClient

    host = os.environ.get("CLEVERTREE_IRC_HOST", "127.0.0.1").strip() or "127.0.0.1"
    port = int(os.environ.get("CLEVERTREE_IRC_PORT", "6667") or "6667")
    tls = os.environ.get("CLEVERTREE_IRC_TLS", "0").strip().lower() not in {
        "0",
        "false",
        "no",
        "off",
    }
    nick = (os.environ.get("CLEVERTREE_ALERTS_IRC_NICK") or "ct-alerts").strip()[:24]
    with _standalone_lock:
        try:
            client = _standalone_client
            if client is None or not getattr(client, "ready", False):
                client = IrcClient(
                    host=host,
                    port=port,
                    nick=nick,
                    user="alerts",
                    real="Clevertree alerts backfill",
                    tls=tls,
                )
                client.connect(timeout=20.0)
                client.join(channel)
                time.sleep(0.4)
                _standalone_client = client
            client.privmsg(channel, line)
            return True
        except Exception:
            _standalone_client = None
            return False


def close_standalone_irc() -> None:
    global _standalone_client
    with _standalone_lock:
        if _standalone_client is not None:
            try:
                _standalone_client.close()
            except Exception:
                pass
            _standalone_client = None


def digest_tick(*, force: bool = False) -> dict[str, Any] | None:
    """Run one digest cycle: catch-up hourly if gap, else live minute digest."""
    rules = load_rules()
    gap = float(rules.get("catchup_gap_s") or 600)
    state = _load_state()
    last_ts = float(state.get("last_digest_ts") or 0)
    now = time.time()
    if last_ts > 0 and (now - last_ts) >= gap:
        catchup = catchup_hourly(since_epoch=last_ts, until_epoch=now, post_irc=True)
        if catchup.get("records"):
            return {
                "mode": "catchup",
                "records": catchup["records"],
                "hours": catchup.get("hours") or [],
                "posted_irc": catchup.get("posted_irc"),
            }
        # Gap but nothing to say — advance watermark and fall through to live
    rec = build_digest(force=force)
    if not rec:
        return None
    posted = post_digest_to_irc(rec)
    rec = dict(rec)
    rec["posted_irc"] = posted
    rec["mode"] = "live"
    return rec


def hour_key_from_epoch(epoch: float) -> str:
    """UTC hour key like 2026-11-30T15."""
    dt = datetime.fromtimestamp(float(epoch), tz=timezone.utc)
    return dt.strftime("%Y-%m-%dT%H")


def hour_end_iso(hour_key: str) -> str:
    """End-of-hour timestamp for room cache backdating."""
    try:
        dt = datetime.strptime(hour_key, "%Y-%m-%dT%H").replace(tzinfo=timezone.utc)
        # 59:59 within the hour
        end = dt.replace(minute=59, second=59)
        return end.strftime("%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return _utc_now()


def _parse_row_epoch(row: dict[str, Any]) -> float:
    return _row_epoch(row) or 0.0


def existing_historic_hours() -> set[str]:
    out: set[str] = set()
    for row in _read_journal_lines():
        if str(row.get("kind") or "") != "historic_hour":
            continue
        pointers = row.get("pointers") if isinstance(row.get("pointers"), dict) else {}
        hour = str(pointers.get("hour") or "").strip()
        if hour:
            out.add(hour)
            continue
        # Fallback: parse from summary
        m = re.search(r"hour=([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2})", str(row.get("summary") or ""))
        if m:
            out.add(m.group(1))
    return out


def iter_disk_irc_rows(
    *,
    since_epoch: float = 0.0,
    until_epoch: float | None = None,
    exclude_tips: set[str] | None = None,
) -> list[tuple[str, dict[str, Any], float]]:
    """Load IRC jsonl rows from host disk (current + segs + archive)."""
    from clevertree_chat import irc_log_cache

    bots = _bot_nicks()
    skip = {t.lower() for t in (exclude_tips or {"alerts"})}
    until = until_epoch if until_epoch is not None else time.time() + 1
    logs_root = irc_log_cache.irc_logs_dir()
    if not logs_root.is_dir():
        return []
    out: list[tuple[str, dict[str, Any], float]] = []
    for tip_dir in sorted(logs_root.iterdir()):
        if not tip_dir.is_dir():
            continue
        tip = tip_dir.name
        if tip.lower() in skip:
            continue
        files: list[Path] = []
        for p in tip_dir.rglob("*.jsonl"):
            if not p.is_file():
                continue
            files.append(p)
        for path in sorted(files):
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for line in text.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(row, dict):
                    continue
                ep = _parse_row_epoch(row)
                if not ep:
                    continue
                if ep < since_epoch or ep > until:
                    continue
                if _is_noise_line(row, bots):
                    continue
                out.append((tip, row, ep))
    out.sort(key=lambda x: x[2])
    return out


def bucket_by_hour(
    rows: list[tuple[str, dict[str, Any], float]],
) -> dict[str, dict[str, Any]]:
    """Group (tip, row, epoch) into UTC hour buckets with counts/tips."""
    buckets: dict[str, dict[str, Any]] = {}
    for tip, row, ep in rows:
        key = hour_key_from_epoch(ep)
        b = buckets.get(key)
        if not b:
            b = {"hour": key, "irc": 0, "tips": [], "sample_ids": []}
            buckets[key] = b
        b["irc"] = int(b["irc"]) + 1
        tips: list[str] = list(b["tips"])
        if tip not in tips:
            tips.append(tip)
            b["tips"] = tips
        mid = str(row.get("id") or row.get("msgid") or "")
        samples: list[str] = list(b["sample_ids"])
        if mid and mid not in samples and len(samples) < 12:
            samples.append(mid)
            b["sample_ids"] = samples
    return buckets


def _append_hour_record(
    *,
    hour: str,
    irc: int,
    tips: list[str],
    sample_ids: list[str] | None = None,
    kind: str = "historic_hour",
    update_state_hwm: bool = True,
) -> dict[str, Any]:
    tips_s = sorted({t for t in tips if t})[:24]
    channels = [f"#{t}" if not t.startswith("#") else t for t in tips_s]
    summary = (
        f"alert historic hour={hour}Z irc+{irc}"
        + (f" tips={','.join(tips_s[:8])}" if tips_s else "")
    )
    # Fix double Z if hour already ends oddly — hour key has no Z
    summary = summary.replace("ZZ", "Z")
    pointers = {
        "hour": hour,
        "tips": tips_s,
        "channels": channels,
        "repos": [],
        "counts": {"irc": int(irc), "claims": 0, "approvals": 0, "repos": 0},
    }
    with _lock:
        state = _load_state()
        seq = int(state.get("last_seq") or 0) + 1
        tail = journal_tail_seq()
        if tail >= seq:
            seq = tail + 1
        rec = {
            "seq": seq,
            "ts": hour_end_iso(hour),
            "kind": kind,
            "summary": summary[:500],
            "pointers": pointers,
            "sample_ids": list(sample_ids or [])[:20],
            "irc_line": summary[:400],
        }
        rows = _read_journal_lines()
        rows.append(rec)
        _write_journal_lines(rows)
        state["last_seq"] = seq
        if update_state_hwm:
            tip_hwm = dict(state.get("tip_hwm") or {})
            try:
                end_ep = datetime.strptime(hour_end_iso(hour), "%Y-%m-%dT%H:%M:%SZ").replace(
                    tzinfo=timezone.utc
                ).timestamp()
            except ValueError:
                end_ep = time.time()
            for tip in tips_s:
                tip_hwm[tip] = max(float(tip_hwm.get(tip) or 0), end_ep)
            state["tip_hwm"] = tip_hwm
            state["last_digest_ts"] = max(float(state.get("last_digest_ts") or 0), end_ep)
        _save_state(state)
    rules = load_rules()
    prune_journal(
        max_lines=int(rules["max_lines"]),
        max_age_hours=float(rules["max_age_hours"]),
    )
    return rec


def _post_and_cache_hour(
    rec: dict[str, Any],
    *,
    post_irc: bool,
    cache_room: bool,
    rate_sleep_s: float = 0.25,
) -> dict[str, Any]:
    out = dict(rec)
    posted = False
    if post_irc:
        posted = post_digest_to_irc(rec)
        if rate_sleep_s > 0:
            time.sleep(rate_sleep_s)
    out["posted_irc"] = posted
    if cache_room:
        try:
            from clevertree_chat import irc_log_cache

            hour = ""
            pointers = rec.get("pointers") if isinstance(rec.get("pointers"), dict) else {}
            hour = str(pointers.get("hour") or "")
            irc_log_cache.append_line(
                "alerts",
                body=str(rec.get("irc_line") or rec.get("summary") or "")[:420],
                visitor="alerts-backfill",
                nick="clevertree-si",
                source="alert_historic",
                ts=hour_end_iso(hour) if hour else str(rec.get("ts") or ""),
                rotate=False,
            )
            out["cached_room"] = True
        except Exception:
            out["cached_room"] = False
    return out


def catchup_hourly(
    *,
    since_epoch: float,
    until_epoch: float | None = None,
    post_irc: bool = True,
) -> dict[str, Any]:
    """Emit UTC-hour digests for a downtime gap. Skips empty hours."""
    until = until_epoch if until_epoch is not None else time.time()
    rows = iter_disk_irc_rows(since_epoch=since_epoch, until_epoch=until)
    buckets = bucket_by_hour(rows)
    already = existing_historic_hours()
    records: list[dict[str, Any]] = []
    hours: list[str] = []
    posted_any = False
    for hour in sorted(buckets.keys()):
        if hour in already:
            continue
        b = buckets[hour]
        rec = _append_hour_record(
            hour=hour,
            irc=int(b["irc"]),
            tips=list(b["tips"]),
            sample_ids=list(b.get("sample_ids") or []),
            kind="historic_hour",
            update_state_hwm=True,
        )
        enriched = _post_and_cache_hour(
            rec, post_irc=post_irc, cache_room=True, rate_sleep_s=0.2
        )
        if enriched.get("posted_irc"):
            posted_any = True
        records.append(enriched)
        hours.append(hour)
    # Advance last_digest even if no hours (quiet gap)
    with _lock:
        state = _load_state()
        state["last_digest_ts"] = until
        _save_state(state)
    return {
        "ok": True,
        "mode": "catchup",
        "hours": hours,
        "records": records,
        "posted_irc": posted_any,
    }


def historic_hourly_backfill(
    *,
    since_epoch: float = 0.0,
    until_epoch: float | None = None,
    dry_run: bool = False,
    post_irc: bool = True,
    cache_room: bool = True,
    rate_sleep_s: float = 0.3,
) -> dict[str, Any]:
    """One-shot historic backfill: one journal+#alerts line per non-empty UTC hour."""
    until = until_epoch if until_epoch is not None else time.time()
    rows = iter_disk_irc_rows(since_epoch=since_epoch, until_epoch=until)
    buckets = bucket_by_hour(rows)
    already = existing_historic_hours()
    planned = [h for h in sorted(buckets.keys()) if h not in already]
    preview = []
    for hour in planned[:20]:
        b = buckets[hour]
        preview.append(
            {
                "hour": hour,
                "irc": b["irc"],
                "tips": b["tips"][:8],
                "line": (
                    f"alert historic hour={hour}Z irc+{b['irc']}"
                    + (f" tips={','.join(b['tips'][:8])}" if b["tips"] else "")
                ),
            }
        )
    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "hours_total": len(planned),
            "hours_skipped_existing": len(already),
            "span": {
                "since": since_epoch,
                "until": until,
                "first_hour": planned[0] if planned else None,
                "last_hour": planned[-1] if planned else None,
            },
            "preview": preview,
        }

    records: list[dict[str, Any]] = []
    for hour in planned:
        b = buckets[hour]
        rec = _append_hour_record(
            hour=hour,
            irc=int(b["irc"]),
            tips=list(b["tips"]),
            sample_ids=list(b.get("sample_ids") or []),
            kind="historic_hour",
            update_state_hwm=True,
        )
        enriched = _post_and_cache_hour(
            rec,
            post_irc=post_irc,
            cache_room=cache_room,
            rate_sleep_s=rate_sleep_s,
        )
        records.append(enriched)

    # Final standing backlog orientation line (claims/approvals now)
    claim_n = 0
    approval_n = 0
    claim_tips: list[str] = []
    try:
        from clevertree_chat import claim_queue

        pending = claim_queue.list_pending(limit=50)
        claim_n = len(pending)
        for row in pending:
            tip = str(row.get("topic") or row.get("page") or "").strip()
            if tip and tip not in claim_tips:
                claim_tips.append(tip)
    except Exception:
        pass
    try:
        from clevertree_chat import staff_approval

        approval_n = len(staff_approval.list_pending())
    except Exception:
        pass
    if claim_n or approval_n:
        now_hour = hour_key_from_epoch(time.time())
        if now_hour not in already and now_hour not in planned:
            tips = claim_tips[:12]
            summary = (
                f"alert historic hour={now_hour}Z backlog"
                + (f" claims={claim_n}" if claim_n else "")
                + (f" approvals={approval_n}" if approval_n else "")
                + (f" tips={','.join(tips[:8])}" if tips else "")
            )
            with _lock:
                state = _load_state()
                seq = int(state.get("last_seq") or 0) + 1
                tail = journal_tail_seq()
                if tail >= seq:
                    seq = tail + 1
                rec = {
                    "seq": seq,
                    "ts": _utc_now(),
                    "kind": "historic_hour",
                    "summary": summary[:500],
                    "pointers": {
                        "hour": now_hour,
                        "tips": tips,
                        "channels": [f"#{t}" for t in tips],
                        "repos": [],
                        "counts": {
                            "irc": 0,
                            "claims": claim_n,
                            "approvals": approval_n,
                            "repos": 0,
                        },
                    },
                    "irc_line": summary[:400],
                }
                jrows = _read_journal_lines()
                jrows.append(rec)
                _write_journal_lines(jrows)
                state["last_seq"] = seq
                state["last_digest_ts"] = time.time()
                _save_state(state)
            records.append(
                _post_and_cache_hour(
                    rec, post_irc=post_irc, cache_room=cache_room, rate_sleep_s=rate_sleep_s
                )
            )

    with _lock:
        state = _load_state()
        state["last_digest_ts"] = until
        _save_state(state)

    close_standalone_irc()
    return {
        "ok": True,
        "dry_run": False,
        "hours_total": len(planned),
        "records": len(records),
        "posted_irc": sum(1 for r in records if r.get("posted_irc")),
        "first_hour": planned[0] if planned else None,
        "last_hour": planned[-1] if planned else None,
    }

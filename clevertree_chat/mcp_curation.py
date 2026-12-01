"""Curation + fleet MCP tool handlers (public read / auth write)."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from clevertree_chat import mcp_acl

DEFAULT_REPO = "clevertree-chat-comments"


def _comments() -> Path:
    return mcp_acl.comments_root()


def _bundled_rules() -> str:
    path = Path(__file__).resolve().parents[1] / "docs" / "default-rules.md"
    if path.is_file():
        return path.read_text(encoding="utf-8")
    return "(default rules missing)"


def list_curation_tasks() -> dict[str, Any]:
    return {
        "auth_model": "public_read_authenticated_write",
        "decide_pack": [
            "repo context (SoT + tip)",
            "optional collection context",
            "recent chat log",
            "repo file access",
        ],
        "steps": [
            {
                "step": 0,
                "tool": "check_updates",
                "why": "poll alert journal from cursor (0=retained head); digests also in #alerts",
            },
            {
                "step": 1,
                "tool": "get_alert",
                "why": "optional: one journal seq with pointers + handling hints",
            },
            {"step": 2, "tool": "get_decide_context", "why": "load rules + chat + files for a tip"},
            {"step": 3, "tool": "read_repo_file", "why": "pull any standing file by path"},
            {
                "step": 4,
                "tool": "propose_sot",
                "why": "auth reviewer: queue permanent patch for staff",
                "auth": "repo_reviewer+",
            },
            {
                "step": 5,
                "tool": "decide_approval",
                "why": "admin: approve → host commit",
                "auth": "admin",
            },
        ],
        "donts": [
            "no votes/winners/sides",
            "no topic-index or channel mint",
            "no secrets in public channels",
            "email inbox is admin-only",
            "do not push from the agent; host commits after approve",
        ],
        "naming": {"Grok": "MCP client", "Groq": "live host backend", "Cursor": "MCP client"},
    }


def list_fleet_tasks() -> dict[str, Any]:
    return {
        "public_read": [
            "fleet_snapshot",
            "fleet_drift",
            "mesh_log",
            "mesh_repo_status",
        ],
        "admin_write": [
            "ops_sync",
            "ops_point_dns",
            "fleet_dns",
            "ops_update",
            "ops_repair",
            "ops_fix_repo_ownership",
            "ops_known_hosts_reset",
            "irc_resync",
        ],
        "reviewer_or_admin_write": ["ops_index_warm"],
        "admin_only": ["mail_list", "mail_read", "mail_mark_read", "mail_mark_all_read"],
        "note": "Fleet status is public (sanitized). Inbox is admin-only. Mutations need auth.",
    }


def get_rules(*, tip: str = "") -> dict[str, Any]:
    root = _comments()
    posted = root / "rules.md"
    text = posted.read_text(encoding="utf-8") if posted.is_file() else _bundled_rules()
    tip_rules = ""
    if tip:
        for cand in (
            root / "pages" / tip / "rules.md",
            root / "pages" / tip / "README.md",
        ):
            if cand.is_file():
                tip_rules = cand.read_text(encoding="utf-8")[:8000]
                break
    return mcp_acl.redact_obj(
        {
            "repo": DEFAULT_REPO,
            "rules_path": str(posted) if posted.is_file() else "docs/default-rules.md",
            "rules": text[:20000],
            "tip": tip or None,
            "tip_rules": tip_rules or None,
        }
    )


def list_tips(*, limit: int = 200) -> dict[str, Any]:
    root = _comments() / "pages"
    tips: list[dict[str, Any]] = []
    if root.is_dir():
        for path in sorted(root.iterdir()):
            if not path.is_dir():
                continue
            tips.append(
                {
                    "id": path.name,
                    "has_listing": (path / "listing.json").is_file(),
                    "has_position": (path / "position.md").is_file(),
                }
            )
            if len(tips) >= max(1, limit):
                break
    return {"repo": DEFAULT_REPO, "count": len(tips), "tips": tips}


def get_tip(*, tip: str) -> dict[str, Any]:
    t = (tip or "").strip()
    page = _comments() / "pages" / t
    if not page.is_dir():
        return {"ok": False, "error": "tip_not_found", "tip": t}
    files = sorted(
        str(p.relative_to(_comments()))
        for p in page.rglob("*")
        if p.is_file() and p.stat().st_size < 2_000_000
    )[:400]
    return {"ok": True, "tip": t, "files": files}


def read_repo_file(*, path: str, repo: str = DEFAULT_REPO) -> dict[str, Any]:
    rel = (path or "").lstrip("/")
    if ".." in rel.split("/"):
        return {"ok": False, "error": "invalid_path"}
    full = _comments() / rel
    if not full.is_file():
        return {"ok": False, "error": "not_found", "path": rel}
    if full.stat().st_size > 1_500_000:
        return {"ok": False, "error": "too_large"}
    text = full.read_text(encoding="utf-8", errors="replace")
    return mcp_acl.redact_obj(
        {"ok": True, "repo": repo or DEFAULT_REPO, "path": rel, "content": text[:200000]}
    )


def read_irc_history(*, tip: str, limit: int = 80) -> dict[str, Any]:
    from clevertree_chat.irc_log_cache import recent

    rows = recent(tip, limit=max(1, min(int(limit), 200)))
    cleaned = []
    for row in rows:
        cleaned.append(
            {
                "nick": row.get("nick") or row.get("visitor") or "?",
                "body": mcp_acl.redact_text(str(row.get("body") or "")),
                "ts": row.get("ts") or row.get("at"),
            }
        )
    return {"tip": tip, "lines": cleaned, "count": len(cleaned)}


def get_decide_context(
    *,
    repo: str = DEFAULT_REPO,
    tip: str,
    collection: str = "",
    chat_limit: int = 60,
) -> dict[str, Any]:
    t = (tip or "").strip() or "web"
    rules = get_rules(tip=t)
    tip_info = get_tip(tip=t)
    chat = read_irc_history(tip=t, limit=chat_limit)
    collection_ctx = None
    if (collection or "").strip():
        coll = collection.strip()
        coll_paths = [
            f"pages/{t}/collections/{coll}.md",
            f"pages/{t}/collections/{coll}/panel.md",
            f"collections/{coll}/panel.md",
        ]
        bits = []
        for p in coll_paths:
            got = read_repo_file(path=p, repo=repo)
            if got.get("ok"):
                bits.append({"path": p, "content": got.get("content")})
        collection_ctx = {"id": coll, "files": bits}
    return mcp_acl.redact_obj(
        {
            "repo": repo or DEFAULT_REPO,
            "tip": t,
            "collection": collection_ctx,
            "rules_excerpt": (rules.get("rules") or "")[:12000],
            "tip_rules": rules.get("tip_rules"),
            "recent_chat": chat.get("lines") or [],
            "files": tip_info.get("files") or [],
            "how_to_read": "Use read_repo_file with any path from files[]",
            "decide_pack": list_curation_tasks()["decide_pack"],
        }
    )


def _parse_since(since: str) -> float:
    """Return epoch seconds for cursor; 0 = beginning of window."""
    raw = (since or "").strip()
    if not raw:
        return 0.0
    # Opaque cursor may be "ts=<iso>" or plain ISO
    if raw.startswith("ts="):
        raw = raw[3:]
    try:
        # Allow epoch float/int
        return float(raw)
    except ValueError:
        pass
    from datetime import datetime, timezone

    body = raw.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(body)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return 0.0


def _row_epoch(row: dict[str, Any]) -> float:
    if row.get("_epoch"):
        try:
            return float(row["_epoch"])
        except (TypeError, ValueError):
            pass
    ts = str(row.get("ts") or row.get("at") or row.get("enqueued_at") or row.get("created_at") or "")
    return _parse_since(ts) if ts else 0.0


def _legacy_ring_fallback(
    *,
    since_epoch: float,
    tip_filter: list[str] | None,
    limit: int,
) -> list[dict[str, Any]]:
    """Cold-start fallback when journal is empty: light IRC/queue scan (no bodies duplicated into journal)."""
    from clevertree_chat import irc_log_cache

    logs_root = irc_log_cache.irc_logs_dir()
    topics: list[str] = []
    if logs_root.is_dir():
        topics = sorted(p.name for p in logs_root.iterdir() if p.is_dir())
    if tip_filter:
        want = {t.lstrip("#").lower() for t in tip_filter}
        topics = [t for t in topics if t.lower() in want]
        for t in tip_filter:
            key = t.lstrip("#").lower()
            if key not in {x.lower() for x in topics}:
                topics.append(key)
    max_alerts = max(1, min(int(limit or 40), 100))
    alerts: list[dict[str, Any]] = []
    per_tip = max(3, max_alerts // max(1, len(topics) or 1))
    for tip in topics:
        if tip.lower() == "alerts":
            continue
        try:
            rows = irc_log_cache.recent(tip, limit=min(40, per_tip + 10))
        except Exception:
            continue
        for row in rows:
            ep = _row_epoch(row)
            if ep and ep <= since_epoch:
                continue
            body = mcp_acl.redact_text(str(row.get("body") or "")).strip()
            if not body:
                continue
            low = body.lower()
            if low.startswith("si:") or low.startswith("si question") or low.startswith("alert seq="):
                continue
            alerts.append(
                {
                    "kind": "irc_fallback",
                    "seq": None,
                    "tip": tip,
                    "ts": row.get("ts") or row.get("at"),
                    "summary": f"irc {tip}: {body[:120]}",
                    "pointers": {"tips": [tip], "channels": [f"#{tip}"], "counts": {"irc": 1}},
                    "handling": "unhandled",
                    "prior_actions": [],
                    "priority": "normal",
                }
            )
            if len(alerts) >= max_alerts:
                break
        if len(alerts) >= max_alerts:
            break
    try:
        from clevertree_chat import claim_queue

        for row in claim_queue.list_pending(limit=15):
            tip = str(row.get("topic") or row.get("page") or "")
            alerts.append(
                {
                    "kind": "claim_backlog",
                    "seq": None,
                    "tip": tip,
                    "ts": row.get("enqueued_at"),
                    "summary": f"claim pending {row.get('id')}",
                    "pointers": {
                        "tips": [tip] if tip else [],
                        "counts": {"claims": 1},
                    },
                    "handling": "unhandled",
                    "prior_actions": [{"kind": "claim_pending", "id": row.get("id")}],
                    "priority": "high",
                }
            )
            if len(alerts) >= max_alerts:
                break
    except Exception:
        pass
    return alerts[:max_alerts]


def check_updates(
    *,
    agent_id: str = "",
    cursor: str | int = "",
    since: str = "",
    tips: list[str] | str | None = None,
    limit: int = 40,
    include_queues: bool = True,
) -> dict[str, Any]:
    """Poll ephemeral alert journal from cursor (0 = retained head).

    Digests are also PRIVMSG'd to ``#alerts``. Fallback ring scan only if journal empty.
    """
    from clevertree_chat import alerts_journal

    tip_filter: list[str] | None = None
    if isinstance(tips, str) and tips.strip():
        tip_filter = [t.strip() for t in tips.split(",") if t.strip()]
    elif isinstance(tips, list):
        tip_filter = [str(t).strip() for t in tips if str(t).strip()]

    raw_cursor = cursor if cursor not in (None, "") else since
    if raw_cursor in (None, ""):
        # Prefer host-stored cursor when agent_id given
        if (agent_id or "").strip():
            raw_cursor = alerts_journal.get_agent_cursor(agent_id)
        else:
            raw_cursor = 0

    max_alerts = max(1, min(int(limit or 40), 100))
    rows, next_cur = alerts_journal.read_from_seq(raw_cursor, limit=max_alerts)

    alerts: list[dict[str, Any]] = []
    for row in rows:
        enriched = dict(row)
        assessment = alerts_journal.assess_handling(row)
        enriched["handling"] = assessment.get("handling")
        enriched["prior_actions"] = assessment.get("prior_actions") or []
        pointers = enriched.get("pointers") if isinstance(enriched.get("pointers"), dict) else {}
        tip_list = [str(t) for t in (pointers.get("tips") or []) if str(t).strip()]
        if tip_filter:
            want = {t.lstrip("#").lower() for t in tip_filter}
            if tip_list and not any(t.lower() in want for t in tip_list):
                continue
        enriched["tip"] = tip_list[0] if tip_list else ""
        enriched["priority"] = (
            "high"
            if enriched.get("kind") in {"claim_backlog", "approval_backlog"}
            else "normal"
        )
        # Drop bulky sample bodies — pointers only
        alerts.append(mcp_acl.redact_obj(enriched))

    fallback_used = False
    if not alerts and alerts_journal.journal_tail_seq() == 0:
        fallback_used = True
        since_epoch = time.time() - 15 * 60
        alerts = _legacy_ring_fallback(
            since_epoch=since_epoch, tip_filter=tip_filter, limit=max_alerts
        )
        # Keep cursor at 0 so first real journal digest is still consumed
        next_cur = 0

    if include_queues:
        # Standing queue counts always attached for orientation
        queue_counts = {"claims": 0, "approvals": 0, "questions": 0}
        try:
            from clevertree_chat import claim_queue

            queue_counts["claims"] = len(claim_queue.list_pending(limit=50))
        except Exception:
            pass
        try:
            from clevertree_chat import staff_approval

            queue_counts["approvals"] = len(staff_approval.list_pending())
        except Exception:
            pass
        try:
            from clevertree_chat.question import list_pending_jobs

            queue_counts["questions"] = len(list_pending_jobs()[:20])
        except Exception:
            pass
    else:
        queue_counts = {}

    needs = any(
        a.get("handling") in {"unhandled", "needs_review"} or a.get("kind")
        for a in alerts
    ) and len(alerts) > 0

    # Persist convenience cursor when agent_id provided
    if (agent_id or "").strip() and not fallback_used:
        try:
            alerts_journal.set_agent_cursor(agent_id, next_cur)
        except Exception:
            pass

    rules = alerts_journal.load_rules()
    return mcp_acl.redact_obj(
        {
            "ok": True,
            "needs_attention": bool(alerts),
            "cursor": str(next_cur),
            "agent_id": (agent_id or "").strip() or None,
            "alerts_channel": rules.get("alerts_channel") or "#alerts",
            "alerts_tip": "alerts",
            "journal_head": alerts_journal.journal_head_seq(),
            "journal_tail": alerts_journal.journal_tail_seq(),
            "fallback": fallback_used,
            "counts": {
                "alerts": len(alerts),
                **queue_counts,
            },
            "alerts": alerts,
            "next_poll_hint_s": 30 if needs else 90,
            "how": (
                "Pass cursor back on the next check_updates (0 = retained journal head). "
                "Use get_alert(seq) or get_decide_context(tip=…). Digests also in #alerts."
            ),
        }
    )


def get_alert(*, seq: str | int = 0) -> dict[str, Any]:
    from clevertree_chat import alerts_journal

    row = alerts_journal.get_alert(seq)
    if not row:
        return {"ok": False, "error": "not_found", "seq": seq}
    assessment = alerts_journal.assess_handling(row)
    out = dict(row)
    out.update(assessment)
    return mcp_acl.redact_obj({"ok": True, "alert": out})


def set_agent_cursor(*, agent_id: str = "", cursor: str | int = 0) -> dict[str, Any]:
    """Public OK — stores only a seq watermark, no secrets."""
    from clevertree_chat import alerts_journal

    if not (agent_id or "").strip():
        return {"ok": False, "error": "agent_id_required"}
    return alerts_journal.set_agent_cursor(agent_id, cursor)


def list_queues() -> dict[str, Any]:
    from clevertree_chat import claim_queue
    from clevertree_chat.question import list_pending_jobs as question_jobs

    claims = []
    try:
        for row in claim_queue.list_pending()[:50]:
            claims.append(
                {
                    "id": row.get("id"),
                    "topic": row.get("topic") or row.get("page"),
                    "body": mcp_acl.redact_text(str(row.get("body") or row.get("text") or ""))[:500],
                    "status": row.get("status"),
                }
            )
    except Exception as exc:
        claims = [{"error": str(exc)[:200]}]
    questions = []
    try:
        for row in question_jobs()[:30]:
            questions.append(
                {
                    "id": row.get("id"),
                    "topic": row.get("topic"),
                    "focus": mcp_acl.redact_text(str(row.get("focus") or ""))[:300],
                    "status": row.get("status"),
                }
            )
    except Exception:
        pass
    return {"claims": claims, "questions": questions}


def get_queue_item(*, kind: str = "claim", id: str = "") -> dict[str, Any]:
    # Minimal: scan list
    queues = list_queues()
    key = "claims" if kind == "claim" else "questions"
    for row in queues.get(key) or []:
        if str(row.get("id")) == str(id):
            return {"ok": True, "item": row}
    return {"ok": False, "error": "not_found"}


def list_approvals(*, include_payloads: bool = False, principal: dict | None = None) -> dict[str, Any]:
    from clevertree_chat import staff_approval

    rows = staff_approval.list_pending()
    out = []
    admin = (principal or {}).get("role") == "admin"
    for row in rows:
        item = {
            "id": row.get("id"),
            "kind": row.get("kind"),
            "summary": row.get("summary"),
            "source": row.get("source"),
            "status": row.get("status"),
            "created_at": row.get("created_at"),
        }
        if include_payloads and admin:
            item["writes"] = list((row.get("writes") or {}).keys())
            item["deletes"] = row.get("deletes") or []
        out.append(item)
    return {"pending": out, "count": len(out)}


def propose_sot(
    *,
    summary: str,
    writes: dict[str, str] | None = None,
    kind: str = "repo_write",
    repo: str = DEFAULT_REPO,
    source: str = "mcp",
) -> dict[str, Any]:
    from clevertree_chat import staff_approval

    item = staff_approval.enqueue(
        kind=kind or "repo_write",
        summary=summary or "MCP propose",
        writes=writes or {},
        source=source,
        meta={"repo": repo},
        announce=True,
    )
    return {"ok": True, "id": item.get("id"), "summary": item.get("summary")}


def decide_approval(
    *,
    approval_id: str,
    decision: str,
    actor: str = "mcp-admin",
) -> dict[str, Any]:
    """ACL already enforced; apply approve/deny without re-checking IRC SASL."""
    from clevertree_chat import staff_approval

    action = "approve" if (decision or "").strip().lower() in {
        "approve",
        "approved",
        "yes",
        "ok",
        "!approve",
    } else "deny"
    target = (approval_id or "all").strip() or "all"
    # Bypass IRC auth: call apply path via temporary is_authoritative monkeypatch-free helper
    text = f"!{action} {target}"
    # Use decide with tags marking MCP admin (staff_roles checks nick)
    # Prefer direct apply when actor is ops-token / configured admin subject.
    parsed = staff_approval.parse_decision(text)
    if not parsed:
        return {"ok": False, "error": "not_a_decision"}
    act, tgt = parsed
    apply = staff_approval._default_apply
    applied: list[str] = []
    denied: list[str] = []
    errors: list[str] = []
    with staff_approval._lock:
        rows = staff_approval._load_pending()
        keep: list[dict] = []
        for row in rows:
            if row.get("status") != "pending":
                continue
            rid = str(row.get("id") or "")
            match = tgt == "all" or rid == tgt or rid.startswith(tgt)
            if not match:
                keep.append(row)
                continue
            if act == "deny":
                denied.append(rid)
                continue
            writes = row.get("writes") if isinstance(row.get("writes"), dict) else {}
            deletes = row.get("deletes") if isinstance(row.get("deletes"), list) else []
            msg = staff_approval.format_commit_message(
                str(row.get("summary") or f"approve {row.get('kind')}"),
                approved_by=actor,
                approval_id=rid,
            )
            try:
                if writes or deletes:
                    apply(writes, [str(d) for d in deletes], msg)
                applied.append(rid)
            except Exception as exc:
                errors.append(f"{rid}:{exc}")
                keep.append(row)
        staff_approval._save_pending(keep)
    return {
        "ok": True,
        "action": act,
        "applied": applied,
        "denied": denied,
        "errors": errors,
        "by": actor,
    }


def submit_claim(*, tip: str, body: str, nick: str = "mcp") -> dict[str, Any]:
    from clevertree_chat import claim_queue

    t = (tip or "web").strip()
    job = claim_queue.enqueue_claim(
        topic=t,
        page=t,
        body=body or "",
        visitor=nick or "mcp",
        nick=nick or "mcp",
        source="mcp",
    )
    return {"ok": True, "job_id": job.get("id"), "claim": {"id": job.get("id"), "topic": t}}


def drain_ready(*, limit: int = 3) -> dict[str, Any]:
    from clevertree_chat.live_runtime import drain_claim_jobs

    rows = drain_claim_jobs(limit=max(1, min(int(limit), 10)))
    return {"ok": True, "results": rows}

def _relay_ops_url() -> str:
    return (os.environ.get("RELAY_OPS_URL") or "http://127.0.0.1:7780").rstrip("/")


def fleet_snapshot() -> dict[str, Any]:
    url = _relay_ops_url() + "/api/snapshot"
    try:
        with urllib.request.urlopen(url, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        return {
            "ok": False,
            "error": str(exc)[:200],
            "hint": "relay-ops not reachable; public status unavailable from this host",
        }
    # Sanitize: drop mail, tokens, known_hosts
    if isinstance(data, dict):
        data = dict(data)
        data.pop("mail", None)
        data.pop("inbox", None)
        data.pop("known_hosts", None)
        data.pop("admin_ready", None)
    return mcp_acl.redact_obj({"ok": True, "snapshot": data})


def fleet_drift() -> dict[str, Any]:
    snap = fleet_snapshot()
    if not snap.get("ok"):
        return snap
    # Pass through; UI embeds drift in snapshot
    return {"ok": True, "drift": (snap.get("snapshot") or {}).get("drift") or snap.get("snapshot")}


def mesh_log(*, limit: int = 40) -> dict[str, Any]:
    url = _relay_ops_url() + "/api/irc/log"
    try:
        with urllib.request.urlopen(url, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:200]}
    if isinstance(data, list):
        data = data[-max(1, int(limit)) :]
    return mcp_acl.redact_obj({"ok": True, "log": data})


def mesh_repo_status(*, repo: str = DEFAULT_REPO) -> dict[str, Any]:
    snap = fleet_snapshot()
    if not snap.get("ok"):
        return snap
    nodes = (snap.get("snapshot") or {}).get("nodes") or []
    hits = []
    for node in nodes if isinstance(nodes, list) else []:
        repos = node.get("repos") or node.get("status", {}).get("repos") or {}
        if isinstance(repos, dict) and repo in repos:
            hits.append({"fqdn": node.get("fqdn") or node.get("host"), "repo": repos.get(repo)})
    return {"ok": True, "repo": repo, "nodes": hits}


def _ops_job(kind: str, **payload: Any) -> dict[str, Any]:
    url = _relay_ops_url() + "/api/job"
    body = json.dumps({"kind": kind, **payload}).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return {"ok": True, "result": json.loads(resp.read().decode("utf-8"))}
    except urllib.error.HTTPError as exc:
        return {"ok": False, "error": f"http_{exc.code}", "body": exc.read()[:500].decode("utf-8", "replace")}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:300]}


def ops_sync(*, fqdn: str | None = None) -> dict[str, Any]:
    return _ops_job("sync", fqdn=fqdn)


def ops_index_warm(*, fqdn: str | None = None, repo: str = "") -> dict[str, Any]:
    return _ops_job("index-warm", fqdn=fqdn, repo=repo or None)


def ops_point_dns(*, fqdn: str) -> dict[str, Any]:
    url = _relay_ops_url() + "/api/point-dns"
    body = json.dumps({"fqdn": fqdn}).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return {"ok": True, "result": json.loads(resp.read().decode())}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:300]}


def fleet_dns() -> dict[str, Any]:
    return _ops_job("fleet-dns")


def ops_update(*, fqdn: str | None = None) -> dict[str, Any]:
    return _ops_job("update", fqdn=fqdn)


def ops_repair(*, fqdn: str | None = None) -> dict[str, Any]:
    return _ops_job("repair", fqdn=fqdn)


def ops_fix_repo_ownership(*, fqdn: str | None = None) -> dict[str, Any]:
    return _ops_job("fix-repo-ownership", fqdn=fqdn)


def ops_known_hosts_reset() -> dict[str, Any]:
    url = _relay_ops_url() + "/api/known-hosts-reset"
    req = urllib.request.Request(url, data=b"{}", headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return {"ok": True, "result": json.loads(resp.read().decode())}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:300]}


def irc_resync(*, node: str = "*") -> dict[str, Any]:
    url = _relay_ops_url() + "/api/irc/resync"
    body = json.dumps({"node": node}).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return {"ok": True, "result": json.loads(resp.read().decode())}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:300]}


def mail_list(**_kwargs: Any) -> dict[str, Any]:
    url = _relay_ops_url() + "/api/mail/list"
    try:
        with urllib.request.urlopen(url, timeout=15) as resp:
            return {"ok": True, "mail": json.loads(resp.read().decode())}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:300]}


def mail_read(*, id: str = "", **_kwargs: Any) -> dict[str, Any]:
    # Same contract as relay-ops Inbox UI: GET /api/mail/message?id=
    q = urllib.parse.urlencode({"id": id})
    url = _relay_ops_url() + f"/api/mail/message?{q}"
    try:
        with urllib.request.urlopen(url, timeout=15) as resp:
            return {"ok": True, "message": json.loads(resp.read().decode())}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:300]}


def mail_mark_read(*, id: str = "", **_kwargs: Any) -> dict[str, Any]:
    url = _relay_ops_url() + "/api/mail/mark-read"
    body = json.dumps({"id": id}).encode()
    req = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return {"ok": True, "result": json.loads(resp.read().decode())}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:300]}


def mail_mark_all_read(**_kwargs: Any) -> dict[str, Any]:
    url = _relay_ops_url() + "/api/mail/mark-read-all"
    req = urllib.request.Request(url, data=b"{}", headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return {"ok": True, "result": json.loads(resp.read().decode())}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:300]}


def write_drain_report(*, date: str = "", body: str = "") -> dict[str, Any]:
    day = date or time.strftime("%Y-%m-%d", time.gmtime())
    root = Path(__file__).resolve().parents[1] / "docs" / "ops"
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"batch-drain-{day}.md"
    text = body if body.endswith("\n") else body + "\n"
    path.write_text(text, encoding="utf-8")
    return {"ok": True, "path": str(path.relative_to(Path(__file__).resolve().parents[1]))}


def get_drain_report(*, date: str = "") -> dict[str, Any]:
    day = date or time.strftime("%Y-%m-%d", time.gmtime())
    path = Path(__file__).resolve().parents[1] / "docs" / "ops" / f"batch-drain-{day}.md"
    if not path.is_file():
        return {"ok": False, "error": "not_found", "date": day}
    return {"ok": True, "date": day, "content": path.read_text(encoding="utf-8")[:100000]}


TOOL_DISPATCH: dict[str, Any] = {
    "list_curation_tasks": lambda **a: list_curation_tasks(),
    "list_fleet_tasks": lambda **a: list_fleet_tasks(),
    "check_updates": check_updates,
    "get_alert": get_alert,
    "set_agent_cursor": set_agent_cursor,
    "get_decide_context": get_decide_context,
    "read_repo_file": read_repo_file,
    "get_rules": get_rules,
    "list_tips": list_tips,
    "get_tip": get_tip,
    "read_irc_history": read_irc_history,
    "list_queues": lambda **a: list_queues(),
    "get_queue_item": get_queue_item,
    "list_approvals": list_approvals,
    "propose_sot": propose_sot,
    "decide_approval": decide_approval,
    "submit_claim": submit_claim,
    "drain_ready": drain_ready,
    "fleet_snapshot": lambda **a: fleet_snapshot(),
    "fleet_drift": lambda **a: fleet_drift(),
    "ops_drift": lambda **a: fleet_drift(),
    "mesh_log": mesh_log,
    "mesh_repo_status": mesh_repo_status,
    "ops_sync": ops_sync,
    "ops_index_warm": ops_index_warm,
    "ops_point_dns": ops_point_dns,
    "fleet_dns": lambda **a: fleet_dns(),
    "ops_update": ops_update,
    "ops_repair": ops_repair,
    "ops_fix_repo_ownership": ops_fix_repo_ownership,
    "ops_known_hosts_reset": lambda **a: ops_known_hosts_reset(),
    "irc_resync": irc_resync,
    "mail_list": mail_list,
    "mail_read": mail_read,
    "mail_mark_read": mail_mark_read,
    "mail_mark_all_read": mail_mark_all_read,
    "write_drain_report": write_drain_report,
    "get_drain_report": get_drain_report,
}


def tool_schemas() -> list[dict[str, Any]]:
    """MCP tools/list style schemas (abbreviated inputSchema)."""
    desc = {
        "list_curation_tasks": "Ordered curation procedure + tool map (public).",
        "list_fleet_tasks": "Fleet/mesh tool map and auth (public).",
        "check_updates": (
            "Poll ephemeral alert journal from cursor (0=retained head). Digests also in #alerts. "
            "Returns handling hints. Pass returned cursor next time. Public."
        ),
        "get_alert": "One journal alert by seq + handling assessment (public).",
        "set_agent_cursor": "Persist agent cursor seq on host (public; watermark only).",
        "get_decide_context": "Repo + optional collection + recent chat + file list for SI decide (public).",
        "read_repo_file": "Read a file from comments SoT by relative path (public).",
        "get_rules": "Posted rules.md or defaults (public).",
        "list_tips": "List pages/ tips (public).",
        "get_tip": "List files under a tip (public).",
        "read_irc_history": "Recent IRC/room lines for a tip (public).",
        "list_queues": "Pending claim/question queue summaries (public).",
        "get_queue_item": "One queue row (public summary).",
        "list_approvals": "Pending staff approvals (summaries public; payloads admin).",
        "propose_sot": "Queue permanent SoT patch for staff (auth write).",
        "decide_approval": "Approve/deny pending item → host commit (admin).",
        "submit_claim": "Enqueue a claim (auth write).",
        "drain_ready": "Drain accepted claims on host (admin).",
        "fleet_snapshot": "Sanitized relay-ops snapshot (public read).",
        "fleet_drift": "Tip drift from fleet snapshot (public).",
        "ops_drift": "Alias of fleet_drift.",
        "mesh_log": "Mesh IRC log chips (public).",
        "mesh_repo_status": "Per-repo tip status across nodes (public).",
        "ops_sync": "Synchronize catalog on node(s) (admin).",
        "ops_index_warm": "Warm search indexes (reviewer scoped / admin).",
        "ops_point_dns": "Point DNS to node (admin).",
        "fleet_dns": "Fleet DNS reconcile (admin).",
        "ops_update": "Repair/update seed (admin).",
        "ops_repair": "Repair alias (admin).",
        "ops_fix_repo_ownership": "chown relay repos (admin).",
        "ops_known_hosts_reset": "Reset known_hosts (admin).",
        "irc_resync": "IRC mesh resync (admin).",
        "mail_list": "Email inbox list (admin only).",
        "mail_read": "Read one mail (admin only).",
        "mail_mark_read": "Mark mail read (admin only).",
        "mail_mark_all_read": "Mark all mail read (admin only).",
        "write_drain_report": "Write docs/ops batch drain report (auth write).",
        "get_drain_report": "Read drain report (public).",
    }
    props: dict[str, dict] = {
        "check_updates": {
            "agent_id": {"type": "string", "description": "Optional agent identity for host cursor store"},
            "cursor": {
                "type": "string",
                "description": "Journal seq last consumed; 0 or omit = start of retained journal",
            },
            "since": {"type": "string", "description": "Alias for cursor"},
            "tips": {"type": "string", "description": "Optional comma-separated tip filter"},
            "limit": {"type": "integer"},
            "include_queues": {"type": "boolean"},
        },
        "get_alert": {"seq": {"type": "string", "description": "Journal sequence number"}},
        "set_agent_cursor": {
            "agent_id": {"type": "string"},
            "cursor": {"type": "string", "description": "Seq to store"},
        },
        "get_decide_context": {
            "repo": {"type": "string"},
            "tip": {"type": "string"},
            "collection": {"type": "string"},
            "chat_limit": {"type": "integer"},
        },
        "read_repo_file": {"path": {"type": "string"}, "repo": {"type": "string"}},
        "get_rules": {"tip": {"type": "string"}},
        "get_tip": {"tip": {"type": "string"}},
        "read_irc_history": {"tip": {"type": "string"}, "limit": {"type": "integer"}},
        "get_queue_item": {"kind": {"type": "string"}, "id": {"type": "string"}},
        "propose_sot": {
            "summary": {"type": "string"},
            "writes": {"type": "object"},
            "kind": {"type": "string"},
            "repo": {"type": "string"},
        },
        "decide_approval": {
            "approval_id": {"type": "string"},
            "decision": {"type": "string"},
            "actor": {"type": "string"},
        },
        "submit_claim": {"tip": {"type": "string"}, "body": {"type": "string"}, "nick": {"type": "string"}},
        "mesh_repo_status": {"repo": {"type": "string"}},
        "ops_sync": {"fqdn": {"type": "string"}},
        "ops_index_warm": {"fqdn": {"type": "string"}, "repo": {"type": "string"}},
        "ops_point_dns": {"fqdn": {"type": "string"}},
        "irc_resync": {"node": {"type": "string"}},
        "mail_read": {"id": {"type": "string"}},
        "mail_mark_read": {"id": {"type": "string"}},
        "write_drain_report": {"date": {"type": "string"}, "body": {"type": "string"}},
        "get_drain_report": {"date": {"type": "string"}},
    }
    tools = []
    for name, description in desc.items():
        schema_props = props.get(name) or {}
        tools.append(
            {
                "name": name,
                "description": description,
                "inputSchema": {
                    "type": "object",
                    "properties": schema_props,
                    "additionalProperties": True,
                },
            }
        )
    return tools


def call_tool(
    name: str,
    arguments: dict[str, Any] | None = None,
    *,
    authorization: str | None = None,
    subject: str | None = None,
) -> dict[str, Any]:
    args = dict(arguments or {})
    principal = mcp_acl.resolve_principal(authorization, subject or args.pop("subject", None))
    repo = str(args.get("repo") or DEFAULT_REPO)
    gate = mcp_acl.authorize_tool(name, principal, repo=repo)
    if not gate["ok"]:
        return {"ok": False, "error": gate["error"], "tool": name, "role": principal.get("role")}
    fn = TOOL_DISPATCH.get(name)
    if not fn:
        return {"ok": False, "error": "unknown_tool", "tool": name}
    # Inject principal for list_approvals
    if name == "list_approvals":
        args["principal"] = principal
        args["include_payloads"] = principal.get("role") == "admin"
    if name == "decide_approval" and "actor" not in args:
        args["actor"] = principal.get("subject") or "mcp-admin"
    try:
        result = fn(**{k: v for k, v in args.items() if k != "subject"})
    except TypeError:
        # Drop unexpected kwargs
        import inspect

        sig = inspect.signature(fn)
        filtered = {k: v for k, v in args.items() if k in sig.parameters}
        result = fn(**filtered)
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:400], "tool": name}
    if isinstance(result, dict):
        result = mcp_acl.redact_obj(result)
        result.setdefault("ok", True)
        return result
    return {"ok": True, "result": mcp_acl.redact_obj(result)}

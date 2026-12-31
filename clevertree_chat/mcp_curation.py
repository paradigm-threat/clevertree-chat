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

from clevertree_chat import inbox_mailbox, inbox_triage, mcp_acl, service_registry, si_rulebook

DEFAULT_REPO = "clevertree-chat-comments"

# Tools that require named args (validated in call_tool).
TOOL_REQUIRED_ARGS: dict[str, tuple[str, ...]] = {
    "get_decide_context": ("tip",),
    "read_repo_file": ("path",),
    "get_tip": ("tip",),
    "read_irc_history": ("tip",),
    "get_queue_item": ("id",),
    "get_alert": ("seq",),
    "propose_sot": ("summary",),
    "decide_approval": ("approval_id", "decision"),
    "mail_read": ("id",),
    "inbox_triage_preview": ("id",),
    "inbox_mail_preview": ("id",),
    "inbox_mail_asset": ("id", "url", "kind"),
    "inbox_mail_mark_read": ("id",),
    "inbox_mail_mark_unread": ("id",),
    "mail_mark_read": ("id",),
    "set_agent_cursor": ("agent_id", "cursor"),
    "mcp_auth_status": ("challenge_id",),
    "mcp_auth_complete": ("challenge_id", "code"),
    "mcp_auth_approve_totp": ("challenge_id", "request_proof", "account", "code"),
    "mcp_auth_redeem": ("challenge_id", "request_proof"),
    "mcp_auth_resume_inbox": ("remember_credential",),
    "mcp_auth_forget_inbox": ("remember_credential",),
    "mcp_login_request": ("service_id", "device_proof_hash"),
    "mcp_login_status": ("challenge_id",),
    "list_mcp_service_tools": ("service_id",),
    "flag_translations": ("target_lang", "message_ids"),
    "get_translation_status": ("target_lang", "message_ids"),
    "submit_assessment": ("grade",),
    "upload_assessment_artifact": ("filename",),
}


class ToolValidationError(ValueError):
    """Invalid or missing tool arguments (maps to JSON-RPC -32602 / HTTP 400)."""


def _comments() -> Path:
    return mcp_acl.comments_root()


def _bundled_rules() -> str:
    path = Path(__file__).resolve().parents[1] / "docs" / "default-rules.md"
    if path.is_file():
        return path.read_text(encoding="utf-8")
    return "(default rules missing)"


def list_curation_tasks() -> dict[str, Any]:
    return {
        "product": (
            "Clevertree Chat: IRC debate rooms + SI panel backed by comments SoT. "
            "SI organizes tips/keys/notes only — never votes, winners, or channel mint."
        ),
        "endpoint": "https://api.clevertree.chat/mcp",
        "auth_model": "public_read_authenticated_write",
        "use_case_1": "anonymous_audit_read_only",
        "use_case_2": "bearer_write_and_admin",
        "rule_store": (
            "Posted filing rules are returned by get_rules (comments SoT rules.md, "
            "else bundled defaults). That is the schema/location for standing rules."
        ),
        "starter_tools": [
            "list_curation_tasks",
            si_rulebook.TOOL,
            "get_rules",
            "check_updates",
            "list_queues",
            "list_approvals",
            "get_decide_context",
            "read_repo_file",
            "read_irc_history",
            "list_tips",
            "get_alert",
            "fleet_snapshot",
        ],
        "cold_start": {
            "goal": "Understand backlog + rules + one tip; produce findings; stop.",
            "default_tip": "web",
            "calls": [
                {"tool": "list_curation_tasks", "arguments": {}},
                {"tool": si_rulebook.TOOL, "arguments": {"product": "clevertree-chat"}},
                {"tool": "get_rules", "arguments": {}},
                {
                    "tool": "check_updates",
                    "arguments": {"cursor": "0", "limit": 20},
                    "note": "Read counts.claims_actionable vs bot_topic_spam",
                },
                {
                    "tool": "list_queues",
                    "arguments": {},
                    "note": "Skip bot_topic_spam=true; sample a few actionable claims only",
                },
                {"tool": "list_approvals", "arguments": {}},
                {
                    "tool": "get_decide_context",
                    "arguments": {"tip": "web"},
                    "note": "Or first tip from alerts[].pointers.tips",
                },
                {
                    "tool": "fleet_snapshot",
                    "arguments": {},
                    "note": "Optional; relay_ops_unreachable is OK — note and continue",
                },
                {"tool": "STOP", "arguments": {}, "note": "Write audit report; no writes"},
            ],
            "deliverable": {
                "format": "markdown",
                "sections": [
                    "rules_summary (from get_rules)",
                    "backlog (claims_actionable, bot_topic_spam, approvals, questions)",
                    "alerts_sample (seq + tip + handling)",
                    "tip_spotcheck (tip id + what decide_context showed)",
                    "fleet_note",
                    "blockers_for_write_mode (auth only — do not request keys in public)",
                    "recommended_next_actions_for_staff",
                ],
            },
        },
        "glossary": {
            "tip": "A comments SoT page under pages/<tip>/ (also often an IRC channel topic).",
            "collection": "Optional sub-context under a tip (collections/).",
            "SoT": "Source of truth git tree (clevertree-chat-comments); agents never push.",
            "SI": "Room AI / system intelligence; proposes only — staff approve permanence.",
            "claim": "Queued visitor/assertion awaiting batch/staff handling.",
            "question": "Queued !question / investigate job.",
            "fleet": "Relay mesh nodes + tips managed via relay-ops (when RELAY_OPS_URL reachable).",
            "alert": "Ephemeral journal row from digests / backlog; also mirrored in #alerts.",
            "approval": "Staff queue item for propose_sot (host commits after admin approve).",
            "assessment": (
                "Append-only AI-on-AI grade of an approval/alert/tip (submit_assessment). "
                "Does not commit SoT. Evidence: md+images via upload_assessment_artifact."
            ),
            "bot_topic_spam": (
                "HistServ/clevertree-si 'set the channel topic' claim noise — summarize, do not file."
            ),
            "claims_actionable": "Pending claims that are not bot_topic_spam.",
        },
        "decide_pack": [
            "repo context (SoT + tip)",
            "optional collection context",
            "recent chat log",
            "repo file access",
        ],
        "modes": {
            "audit": {
                "auth": "none",
                "steps": [
                    {"step": 0, "tool": "get_rules", "why": "standing filing rules before judging SoT"},
                    {
                        "step": 1,
                        "tool": "check_updates",
                        "arguments": {"cursor": "0", "limit": 20},
                        "why": "journal + counts; prefer claims_actionable over raw claims",
                    },
                    {"step": 2, "tool": "get_alert", "why": "optional deep dive on one seq"},
                    {
                        "step": 3,
                        "tool": "list_queues",
                        "why": "pending claims/questions; skip bot_topic_spam",
                    },
                    {
                        "step": 4,
                        "tool": "list_approvals",
                        "why": "what would be approved (redacted summary)",
                    },
                    {
                        "step": 5,
                        "tool": "get_decide_context",
                        "arguments": {"tip": "web"},
                        "why": "rules + chat + files for a tip under review",
                    },
                    {"step": 6, "tool": "list_tips", "why": "enumerate tips + updated watermarks"},
                    {"step": 7, "tool": "read_repo_file", "why": "inspect standing paths"},
                    {
                        "step": 8,
                        "tool": "STOP",
                        "why": "produce audit findings only — no propose/approve/mutate/mail/fleet",
                    },
                ],
            },
            "auditor": {
                "auth": "Bearer role=auditor (mcp_auth_begin requested_role=auditor)",
                "steps": [
                    {
                        "step": 0,
                        "tool": "list_approvals",
                        "why": "pick approval_id to grade (public)",
                    },
                    {
                        "step": 1,
                        "tool": "submit_assessment",
                        "why": "append-only grade; no SoT write",
                        "auth": "auditor",
                    },
                    {
                        "step": 2,
                        "tool": "upload_assessment_artifact",
                        "why": "optional report.md / PNG into smart Bunny folder",
                        "auth": "auditor",
                    },
                    {
                        "step": 3,
                        "tool": "STOP",
                        "why": (
                            "Instruction/AGENTS/rules text changes → GitLab Issue/MR "
                            "(labels ai-audit); do not propose_sot unless a human asks"
                        ),
                    },
                ],
            },
            "write": {
                "auth": "Bearer CLEVERTREE_MCP_WRITE_TOKEN + ACL role",
                "steps": [
                    {
                        "step": 0,
                        "tool": "propose_sot",
                        "why": "queue permanent patch for staff",
                        "auth": "repo_reviewer+",
                    },
                    {
                        "step": 1,
                        "tool": "decide_approval",
                        "why": "admin approve → host commit as clevertree-chat-ai",
                        "auth": "admin",
                    },
                    {
                        "step": 2,
                        "tool": "list_fleet_tasks",
                        "why": "mesh heads+sync first; SSH ops_* only when told",
                    },
                ],
                "propose_sot_writes_schema": {
                    "type": "object",
                    "description": "Map of relative SoT path → full file body (utf-8 text).",
                    "additionalProperties": {"type": "string"},
                    "example": {
                        "summary": "File visitor note under ga-general topic key privacy",
                        "writes": {
                            "pages/ga-general/topics/privacy/notes/2026-12-01-mcp.md": (
                                "# Note\n\nVisitor argument about privacy cameras.\n"
                            )
                        },
                        "repo": "clevertree-chat-comments",
                    },
                },
            },
        },
        "legacy_policy": (
            "Do not mass-refile historical topics/*/uncategorized/ or slug-matching keys. "
            "Auditors report; new writes follow rules.md. Refile only when an alert/job "
            "explicitly targets those paths."
        ),
        "bot_topic_spam": (
            "Claims whose body looks like 'clevertree-si set the channel topic' are noise; "
            "dedup/skip in audit findings unless they block a real tip. "
            "When counts.claims_actionable=0, summarize spam once and move on."
        ),
        "donts": [
            "no votes/winners/sides",
            "no topic-index or channel mint",
            "no secrets in public channels",
            "email inbox is admin-only",
            "do not push from the agent; host commits after approve",
            "use case 1: never call write/admin tools",
            "auditor: only submit_assessment / upload_assessment_artifact — never propose_sot/approve/fleet/inbox",
            "instruction edits (AGENTS.md, skills, cold-start) → GitLab Issue/MR, not MCP write",
            "assessment evidence: .md + images only (no zip)",
            "ignore host-inference / governor / ASR ops in old docs; curation is SoT+queues via these tools",
            "other connectors (Gmail, GitHub, …) are not this MCP — do not mix them into the audit",
        ],
        "naming": {
            "Grok": "MCP client (xAI)",
            "Cursor": "MCP client",
        },
        "host_inference": (
            "paused (CLEVERTREE_LIVE_AI=0). Isolated peers may later call this MCP "
            "as clients — they are not tools on this endpoint."
        ),
    }


def list_fleet_tasks() -> dict[str, Any]:
    return {
        "mesh_sync_loop": {
            "auth": "admin Bearer",
            "steps": [
                {"tool": "fleet_drift", "why": "tip heads behind/ahead/ok"},
                {
                    "tool": "mesh_repo_status",
                    "arguments": {"repo": "relay-master"},
                    "why": "optional per-repo heads",
                },
                {
                    "tool": "irc_resync",
                    "arguments": {"node": "*"},
                    "why": "IRC RESYNC → nodes git fetch (no SSH)",
                },
                {"tool": "fleet_drift", "why": "confirm catch-up"},
            ],
            "do_not": [
                "ops_sync",
                "ops_repair",
                "ops_update",
                "ops_fix_repo_ownership",
                "ops_known_hosts_reset",
            ],
            "do_not_why": "SSH-backed; use only when IRC resync cannot clear drift",
        },
        "public_read": [
            "fleet_snapshot",
            "fleet_drift",
            "mesh_log",
            "mesh_repo_status",
            "fleet_services",
        ],
        "admin_write_mesh": ["irc_resync"],
        "admin_write_ssh_advanced": [
            "ops_sync",
            "ops_point_dns",
            "fleet_dns",
            "ops_update",
            "ops_repair",
            "ops_fix_repo_ownership",
            "ops_known_hosts_reset",
        ],
        "reviewer_or_admin_write": ["ops_index_warm"],
        "admin_only_inbox": [
            "mail_list",
            "mail_read",
            "mail_mark_read",
            "mail_mark_all_read",
        ],
        "note": (
            "Fleet observe is public read. irc_resync and ops_* need the fleet.manage "
            "grant (relay-master/catalog/permissions.json); inbox needs admin Bearer. "
            "Default sync path is IRC (irc_resync), not SSH ops_sync. "
            "Host uses RELAY_OPS_URL (colocated relay-ops on pub1; no laptop tunnel)."
        ),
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
    rules_path = "rules.md" if posted.is_file() else "docs/default-rules.md"
    return mcp_acl.redact_obj(
        {
            "repo": DEFAULT_REPO,
            "rules_path": rules_path,
            "rules": text[:20000],
            "tip": tip or None,
            "tip_rules": tip_rules or None,
        }
    )


def list_tips(*, limit: int = 200) -> dict[str, Any]:
    root = _comments() / "pages"
    tips: list[dict[str, Any]] = []
    # Virtual tip for #alerts channel history (not a pages/ directory).
    tips.append(
        {
            "id": "alerts",
            "virtual": True,
            "channel": "#alerts",
            "updated": None,
            "note": "Use read_irc_history(tip=alerts); digests also via check_updates",
        }
    )
    if root.is_dir():
        for path in sorted(root.iterdir()):
            if not path.is_dir():
                continue
            try:
                mtime = path.stat().st_mtime
            except OSError:
                mtime = 0.0
            tips.append(
                {
                    "id": path.name,
                    "has_listing": (path / "listing.json").is_file(),
                    "has_position": (path / "position.md").is_file(),
                    "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(mtime)),
                    "updated_epoch": mtime,
                }
            )
            if len(tips) >= max(1, limit):
                break
    return {"repo": DEFAULT_REPO, "count": len(tips), "tips": tips}


def get_tip(*, tip: str) -> dict[str, Any]:
    t = (tip or "").strip().lstrip("#")
    if t.lower() == "alerts":
        return {
            "ok": True,
            "tip": "alerts",
            "virtual": True,
            "channel": "#alerts",
            "files": [],
            "how": "read_irc_history(tip='alerts') or check_updates / get_alert",
        }
    page = _comments() / "pages" / t
    if not page.is_dir():
        return {"ok": False, "error": "tip_not_found", "tip": t}
    files = sorted(
        str(p.relative_to(_comments()))
        for p in page.rglob("*")
        if p.is_file() and p.stat().st_size < 2_000_000
    )[:400]
    try:
        mtime = page.stat().st_mtime
    except OSError:
        mtime = 0.0
    return {
        "ok": True,
        "tip": t,
        "files": files,
        "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(mtime)),
        "updated_epoch": mtime,
    }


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


def read_irc_history(
    *,
    tip: str,
    limit: int = 80,
    since: str = "",
    cursor: str = "",
) -> dict[str, Any]:
    from clevertree_chat.irc_log_cache import recent

    t = (tip or "").strip().lstrip("#") or "web"
    rows = recent(t, limit=max(1, min(int(limit), 200)))
    watermark = (since or cursor or "").strip()
    cleaned = []
    for row in rows:
        ts = str(row.get("ts") or row.get("at") or "")
        mid = str(row.get("id") or "")
        if watermark:
            # Keep lines at/after watermark when ts/id sorts >= (best-effort string compare).
            if ts and ts < watermark and mid != watermark:
                if not mid or mid < watermark:
                    continue
        cleaned.append(
            {
                "id": mid or None,
                "nick": row.get("nick") or row.get("visitor") or "?",
                "body": mcp_acl.redact_text(str(row.get("body") or "")),
                "ts": ts or None,
            }
        )
    next_cursor = cleaned[-1].get("ts") or cleaned[-1].get("id") if cleaned else watermark or None
    return {
        "tip": t,
        "lines": cleaned,
        "count": len(cleaned),
        "cursor": next_cursor,
        "how": "Pass cursor/since as last seen ts or message id for incremental reads",
    }


def get_decide_context(
    *,
    repo: str = DEFAULT_REPO,
    tip: str,
    collection: str = "",
    chat_limit: int = 60,
) -> dict[str, Any]:
    t = (tip or "").strip().lstrip("#")
    if not t:
        raise ToolValidationError("tip is required")
    tip_info = get_tip(tip=t)
    if not tip_info.get("ok"):
        return {"ok": False, "error": "tip_not_found", "tip": t}
    rules = get_rules(tip=t)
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
            "ok": True,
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
    persist_cursor: bool = False,
) -> dict[str, Any]:
    """Poll ephemeral alert journal from cursor (0 = retained head).

    Digests are also PRIVMSG'd to ``#alerts``. Fallback ring scan only if journal empty.

    ``cursor`` is the **last scanned** journal seq after this window (not last returned
    alert seq). Does **not** persist watermarks unless ``persist_cursor=true``.
    """
    from clevertree_chat import alerts_journal

    tip_filter: list[str] | None = None
    if isinstance(tips, str) and tips.strip():
        tip_filter = [t.strip() for t in tips.split(",") if t.strip()]
    elif isinstance(tips, list):
        tip_filter = [str(t).strip() for t in tips if str(t).strip()]

    raw_cursor = cursor if cursor not in (None, "") else since
    if raw_cursor in (None, ""):
        # Prefer host-stored cursor when agent_id given (read of watermark only)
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
        prior = assessment.get("prior_actions") or []
        # Count only — ids belong in list_queues / list_approvals (keeps cold start lean)
        if isinstance(prior, list):
            enriched["prior_actions"] = {"count": len(prior)}
        else:
            enriched["prior_actions"] = {"count": 0}
        enriched.pop("sample_ids", None)
        pointers = enriched.get("pointers") if isinstance(enriched.get("pointers"), dict) else {}
        tip_list = []
        for t in pointers.get("tips") or []:
            s = str(t).strip()
            # Drop mangled tip ids (e.g. dm…clevertree-si)
            if not s or "clevertree-si" in s.lower():
                continue
            if len(s) > 64:
                continue
            tip_list.append(s)
        pointers = dict(pointers)
        pointers["tips"] = tip_list
        # Drop sample_ids without a fetch tool — keep count if present
        if "sample_ids" in pointers:
            samples = pointers.pop("sample_ids")
            pointers["sample_count"] = len(samples) if isinstance(samples, list) else 0
        enriched["pointers"] = pointers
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
        alerts.append(mcp_acl.redact_obj(enriched))

    fallback_used = False
    if not alerts and alerts_journal.journal_tail_seq() == 0:
        fallback_used = True
        since_epoch = time.time() - 15 * 60
        alerts = _legacy_ring_fallback(
            since_epoch=since_epoch, tip_filter=tip_filter, limit=max_alerts
        )
        next_cur = 0
        # Match journal path: prior_actions is count-only (list → {count:N})
        for row in alerts:
            prior = row.get("prior_actions")
            if isinstance(prior, list):
                row["prior_actions"] = {"count": len(prior)}
            elif not isinstance(prior, dict) or "count" not in prior:
                row["prior_actions"] = {"count": 0}

    queue_counts: dict[str, int] = {}
    if include_queues:
        queue_counts = {
            "claims": 0,
            "claims_actionable": 0,
            "bot_topic_spam": 0,
            "approvals": 0,
            "questions": 0,
        }
        try:
            from clevertree_chat import claim_queue

            pending = claim_queue.list_pending(limit=100)
            spam_n = 0
            for row in pending:
                body = str(row.get("body") or row.get("text") or "")
                if _is_bot_topic_spam(body):
                    spam_n += 1
            queue_counts["claims"] = len(pending)
            queue_counts["bot_topic_spam"] = spam_n
            queue_counts["claims_actionable"] = max(0, len(pending) - spam_n)
        except Exception:
            pass
        try:
            from clevertree_chat import staff_approval

            queue_counts["approvals"] = len(staff_approval.list_pending())
        except Exception:
            pass
        try:
            from clevertree_chat.question import list_pending_jobs

            queue_counts["questions"] = len(list_pending_jobs()[:50])
        except Exception:
            pass

    # Always cheap to include — keeps the single poll complete for auditor feedback.
    assessments_open = 0
    assessment_ids_sample: list[str] = []
    try:
        from clevertree_chat import mcp_assessments

        tallied = mcp_assessments.count_open_assessments(sample_limit=5)
        assessments_open = int(tallied.get("open") or 0)
        assessment_ids_sample = [str(x) for x in (tallied.get("sample_ids") or [])]
    except Exception:
        pass
    if include_queues:
        queue_counts["assessments_open"] = assessments_open

    alert_needs = any(
        a.get("handling") in {"unhandled", "needs_review"} for a in alerts
    ) or any(a.get("kind") in {"claim_backlog", "approval_backlog"} for a in alerts)
    actionable_backlog = (
        int(queue_counts.get("claims_actionable") or 0)
        + int(queue_counts.get("approvals") or 0)
        + int(queue_counts.get("questions") or 0)
        + assessments_open
    )
    spam_only = int(queue_counts.get("bot_topic_spam") or 0) > 0 and actionable_backlog == 0
    # True when journal/actionable work exists; spam-only still flags attention but is labeled
    work_remaining = bool(alert_needs or actionable_backlog > 0 or alerts or spam_only)

    # Opt-in only — no silent write when agent_id alone is set
    persisted = False
    if persist_cursor and (agent_id or "").strip() and not fallback_used:
        try:
            alerts_journal.set_agent_cursor(agent_id, next_cur)
            persisted = True
        except Exception:
            pass

    rules = alerts_journal.load_rules()
    if assessments_open > 0:
        audit_hint = (
            f"{assessments_open} open assessment(s) — get_assessment on "
            f"assessment_ids_sample, or list_assessments. "
            "Prefer counts.claims_actionable for claim backlog."
        )
    elif spam_only or int(queue_counts.get("bot_topic_spam") or 0) > 0:
        audit_hint = (
            "Prefer counts.claims_actionable. If claims_actionable=0 and bot_topic_spam>0, "
            "summarize topic-spam once via list_queues — do not inspect every spam claim."
        )
    else:
        audit_hint = (
            "Use get_decide_context(tip=…) for tips that need review; digests also in #alerts."
        )
    counts_out = {"alerts": len(alerts), **queue_counts}
    if "assessments_open" not in counts_out:
        counts_out["assessments_open"] = assessments_open
    return mcp_acl.redact_obj(
        {
            "ok": True,
            "needs_attention": work_remaining,
            "work_remaining": work_remaining,
            "actionable_work": bool(alert_needs or actionable_backlog > 0),
            "spam_backlog_only": spam_only,
            "cursor": str(next_cur),
            "cursor_meaning": "last_scanned_journal_seq",
            "agent_id": (agent_id or "").strip() or None,
            "cursor_persisted": persisted,
            "alerts_channel": rules.get("alerts_channel") or "#alerts",
            "alerts_tip": "alerts",
            "journal_head": alerts_journal.journal_head_seq(),
            "journal_tail": alerts_journal.journal_tail_seq(),
            "journal_retention_max_age_hours": rules.get("max_age_hours"),
            "journal_retention_max_lines": rules.get("max_lines"),
            "fallback": fallback_used,
            "counts": counts_out,
            "assessment_ids_sample": assessment_ids_sample,
            "alerts": alerts,
            "next_poll_hint_s": 30 if (alert_needs or actionable_backlog > 0) else 90,
            "audit_hint": audit_hint,
            "how": (
                "cursor is last scanned seq (not last returned). Pass it back next poll; "
                "0 = retained journal head. counts.claims_actionable excludes bot_topic_spam. "
                "counts.assessments_open + assessment_ids_sample: auditor feedback to review "
                "(get_assessment). persist_cursor=true opt-in to store watermark for agent_id. "
                "Use list_queues / get_decide_context(tip=…). Digests also in #alerts."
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
    out["handling"] = assessment.get("handling")
    prior = assessment.get("prior_actions") or []
    # Match check_updates: count only. Use list_queues / list_approvals for ids.
    out["prior_actions"] = {"count": len(prior) if isinstance(prior, list) else 0}
    out.pop("sample_ids", None)
    pointers = out.get("pointers") if isinstance(out.get("pointers"), dict) else {}
    pointers = dict(pointers)
    if "sample_ids" in pointers:
        samples = pointers.pop("sample_ids")
        pointers["sample_count"] = len(samples) if isinstance(samples, list) else 0
    out["pointers"] = pointers
    out["how"] = (
        "prior_actions is a count only. Use list_queues / list_approvals for ids; "
        "get_decide_context(tip=…) for tip review."
    )
    return mcp_acl.redact_obj({"ok": True, "alert": out})


def set_agent_cursor(*, agent_id: str = "", cursor: str | int = 0) -> dict[str, Any]:
    """Public OK — stores only a seq watermark, no secrets."""
    from clevertree_chat import alerts_journal

    if not (agent_id or "").strip():
        return {"ok": False, "error": "agent_id_required"}
    return alerts_journal.set_agent_cursor(agent_id, cursor)


def _is_bot_topic_spam(body: str) -> bool:
    b = (body or "").lower()
    return "set the channel topic" in b and "clevertree-si" in b


def list_queues() -> dict[str, Any]:
    from clevertree_chat import claim_queue
    from clevertree_chat.question import list_pending_jobs as question_jobs

    actionable: list[dict[str, Any]] = []
    spam_samples: list[dict[str, Any]] = []
    spam = 0
    total_claims = 0
    try:
        for row in claim_queue.list_pending(limit=100)[:100]:
            total_claims += 1
            body = mcp_acl.redact_text(str(row.get("body") or row.get("text") or ""))[:500]
            item = {
                "id": row.get("id"),
                "kind": "claim",
                "topic": row.get("topic") or row.get("page"),
                "body": body,
                "status": row.get("status"),
                "nick": row.get("nick") or row.get("visitor") or row.get("from"),
                "url": row.get("url") or row.get("href"),
                "created_at": row.get("created_at") or row.get("ts") or row.get("updated_at"),
                "bot_topic_spam": _is_bot_topic_spam(body),
            }
            if item["bot_topic_spam"]:
                spam += 1
                if len(spam_samples) < 3:
                    spam_samples.append(item)
            elif len(actionable) < 40:
                actionable.append(item)
    except Exception as exc:
        actionable = [{"error": str(exc)[:200]}]
    questions = []
    try:
        for row in question_jobs()[:50]:
            questions.append(
                {
                    "id": row.get("id"),
                    "kind": "question",
                    "topic": row.get("topic"),
                    "focus": mcp_acl.redact_text(str(row.get("focus") or ""))[:300],
                    "status": row.get("status"),
                    "nick": row.get("nick") or row.get("visitor"),
                    "created_at": row.get("created_at") or row.get("ts"),
                }
            )
    except Exception:
        pass
    # Prefer actionable rows in `claims`; keep a tiny spam sample separately.
    return {
        "ok": True,
        "claims": actionable,
        "bot_topic_spam_samples": spam_samples,
        "questions": questions,
        "counts": {
            "claims": total_claims,
            "claims_actionable": max(0, total_claims - spam),
            "claims_returned": len(actionable),
            "questions": len(questions),
            "bot_topic_spam": spam,
        },
        "how": (
            "`claims` lists actionable rows only (cap 40). "
            "`bot_topic_spam_samples` shows up to 3 noise examples — summarize, do not file. "
            "get_queue_item(kind='claim'|'question', id=…) for one row."
        ),
    }


def get_queue_item(*, kind: str = "claim", id: str = "") -> dict[str, Any]:
    k = (kind or "claim").strip().lower()
    if k in {"claims", "claim"}:
        k = "claim"
    elif k in {"questions", "question"}:
        k = "question"
    else:
        return {
            "ok": False,
            "error": "invalid_kind",
            "hint": "kind must be 'claim' or 'question'",
        }
    if not str(id or "").strip():
        raise ToolValidationError("id is required")
    want = str(id).strip()
    if k == "claim":
        from clevertree_chat import claim_queue

        row = claim_queue.get_claim(want)
        if not row:
            return {"ok": False, "error": "not_found", "kind": k, "id": want}
        body = mcp_acl.redact_text(str(row.get("body") or row.get("text") or ""))[:500]
        item = {
            "id": row.get("id") or want,
            "kind": "claim",
            "topic": row.get("topic") or row.get("page"),
            "body": body,
            "status": row.get("status"),
            "nick": row.get("nick") or row.get("visitor") or row.get("from"),
            "url": row.get("url") or row.get("href"),
            "created_at": row.get("created_at")
            or row.get("enqueued_at")
            or row.get("ts")
            or row.get("updated_at"),
            "bot_topic_spam": _is_bot_topic_spam(body),
        }
        return {"ok": True, "kind": k, "item": item}
    # question
    from clevertree_chat.question import list_pending_jobs as question_jobs

    for row in question_jobs()[:200]:
        if str(row.get("id")) == want:
            item = {
                "id": row.get("id"),
                "kind": "question",
                "topic": row.get("topic"),
                "focus": mcp_acl.redact_text(str(row.get("focus") or ""))[:300],
                "status": row.get("status"),
                "nick": row.get("nick") or row.get("visitor"),
                "created_at": row.get("created_at") or row.get("ts"),
            }
            return {"ok": True, "kind": k, "item": item}
    return {"ok": False, "error": "not_found", "kind": k, "id": want}


def list_approvals(*, include_payloads: bool = False, principal: dict | None = None) -> dict[str, Any]:
    from clevertree_chat import staff_approval

    rows = staff_approval.list_pending()
    out = []
    admin = (principal or {}).get("role") == "admin"
    for row in rows:
        writes = row.get("writes") or {}
        write_keys = list(writes.keys()) if isinstance(writes, dict) else []
        item = {
            "id": row.get("id"),
            "kind": row.get("kind"),
            "summary": row.get("summary"),
            "source": row.get("source"),
            "status": row.get("status"),
            "created_at": row.get("created_at"),
            # Audit-friendly: paths that would be written (not full bodies unless admin)
            "write_paths": write_keys[:40],
            "write_path_count": len(write_keys),
            "delete_count": len(row.get("deletes") or []),
        }
        if include_payloads and admin:
            item["writes"] = write_keys
            item["deletes"] = row.get("deletes") or []
            # Small body previews for review
            previews = {}
            if isinstance(writes, dict):
                for path, body in list(writes.items())[:10]:
                    previews[path] = mcp_acl.redact_text(str(body)[:400])
            item["write_previews"] = previews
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


def _relay_ops_headers() -> dict[str, str]:
    """JSON headers plus the relay-ops service token for fleet write routes.

    relay-ops trusts ``X-Relay-Ops-Service`` because this host has already checked
    the caller's ``fleet.manage`` grant in ``mcp_acl.authorize_tool``.
    """
    headers = {"Content-Type": "application/json"}
    token = (os.environ.get("RELAY_OPS_SERVICE_TOKEN") or "").strip()
    if token:
        headers["X-Relay-Ops-Service"] = token
    return headers


def _relay_ops_unreachable(exc: BaseException) -> dict[str, Any]:
    return {
        "ok": False,
        "error": "relay_ops_unreachable",
        "relay_ops_url": _relay_ops_url(),
        "detail": str(exc)[:200],
        "hint": (
            "Set RELAY_OPS_URL on the chat host to a reachable relay-ops "
            "(e.g. SSH reverse tunnel to laptop :7780). Comment curation still works."
        ),
    }


def fleet_snapshot() -> dict[str, Any]:
    url = _relay_ops_url() + "/api/snapshot"
    try:
        with urllib.request.urlopen(url, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        return _relay_ops_unreachable(exc)
    return mcp_acl.redact_obj({"ok": True, "snapshot": _public_snapshot(data)})


# Public fleet read: operator-only detail never leaves the host.
_PUBLIC_SNAPSHOT_DROP = (
    "mail",
    "inbox",
    "known_hosts",
    "admin_ready",
    "inventory",
    "credit",
    "jobs",
    "job",
    "gitlab_url",
)
_PUBLIC_NODE_DROP = (
    "tcp22",
    "ssh_ok",
    "host_key_changed",
    "install_present",
    "recommendation",
    "visible_actions",
    "deploy_target",
    "ownership_bad_repos",
    "rum",
)


def _public_snapshot(data: Any) -> Any:
    if not isinstance(data, dict):
        return data
    out = {k: v for k, v in data.items() if k not in _PUBLIC_SNAPSHOT_DROP}
    nodes = out.get("nodes")
    if isinstance(nodes, list):
        out["nodes"] = [
            {k: v for k, v in n.items() if k not in _PUBLIC_NODE_DROP}
            if isinstance(n, dict)
            else n
            for n in nodes
        ]
    return out


def fleet_actions() -> dict[str, Any]:
    """Read-only compatibility summary for signed-out Fleet clients."""
    result = fleet_snapshot()
    snapshot = result.get("snapshot")
    summary: dict[str, Any] = {
        "ok": True, "available": False, "fleet_status": "unavailable",
        "nodes": [], "services": [], "actions": [], "drifting": False,
        "plan": [], "pending": None,
    }
    if not result.get("ok") or not isinstance(snapshot, dict):
        return summary

    summary["available"] = True
    status = snapshot.get("fleet_status")
    summary["fleet_status"] = (
        "stale" if snapshot.get("last_error")
        else status if status in ("ok", "error") else "unknown"
    )
    nodes = snapshot.get("nodes")
    for item in nodes if isinstance(nodes, list) else []:
        if not isinstance(item, dict) or not isinstance(item.get("fqdn"), str) or not item["fqdn"]:
            continue
        node = {"fqdn": item["fqdn"]}
        if isinstance(item.get("healthy"), bool):
            node["healthy"] = item["healthy"]
        if isinstance(item.get("role"), str):
            node["role"] = item["role"]
        summary["nodes"].append(node)
        if item.get("drift") or item.get("missing_repos") or item.get("sync_anomalies"):
            summary["drifting"] = True
            summary["actions"].append({
                "node": node["fqdn"], "state": "attention",
                "why": "Review this node’s repository sync status.",
            })
    services = snapshot.get("services")
    for item in services if isinstance(services, list) else []:
        if isinstance(item, dict) and isinstance(item.get("name"), str):
            summary["services"].append({"name": item["name"], "ok": item.get("ok") is True})
    return summary


def _scoped_fleet_resync(arguments, principal):
    from clevertree_chat import mcp_auth

    profile = service_registry.profile(service_registry.FLEET_SERVICE)
    account = principal.get("gateway_account")
    if (
        not profile
        or principal.get("authenticated") is not True
        or principal.get("role") != service_registry.FLEET_ROLE
        or principal.get("service_id") != service_registry.FLEET_SERVICE
        or principal.get("auth_via") != "fleet_service"
        or account not in profile["allowed_accounts"]
        or principal.get("subject") != f'{profile["subject"]}:{account}'
        or principal.get("gateway_policy") != mcp_auth._gateway_revision(profile)
    ):
        return {"ok": False, "error": "fleet_resync_scope_required"}

    node = arguments.get("node")
    if arguments.keys() != {"node"} or not isinstance(node, str) or node not in profile["fleet_targets"]:
        return {"ok": False, "error": "fleet_resync_target_not_allowed"}

    from uuid import uuid4

    receipt = uuid4().hex
    audit_path = mcp_auth.auth_root() / "fleet-resync" / f"{receipt}.json"
    audit = {"account": account, "node": node, "receipt": receipt, "requested_at": mcp_auth._utc_iso()}
    mcp_auth._write_json(audit_path, {**audit, "status": "requested"})
    result = irc_resync(node=node)
    mcp_auth._write_json(audit_path, {**audit, "status": "accepted" if result.get("ok") is True else "unavailable"})
    if result.get("ok") is not True:
        return {"ok": False, "error": "fleet_resync_unavailable", "receipt": receipt}
    return {"ok": True, "node": node, "receipt": receipt}


def fleet_services() -> dict[str, Any]:
    """Public service health (Ergo IRC, chat API, MCP, gateways, MX) from relay-ops."""
    snap = fleet_snapshot()
    if not snap.get("ok"):
        return snap
    services = (snap.get("snapshot") or {}).get("services") or []
    if not isinstance(services, list):
        services = []
    return {
        "ok": True,
        "services": services,
        "all_ok": all(bool(s.get("ok")) for s in services if isinstance(s, dict)),
    }


def fleet_drift() -> dict[str, Any]:
    snap = fleet_snapshot()
    if not snap.get("ok"):
        return snap
    # Pass through; UI embeds drift in snapshot
    return {"ok": True, "drift": (snap.get("snapshot") or {}).get("drift") or snap.get("snapshot")}


def mesh_log(*, limit: int = 40) -> dict[str, Any]:
    """IRC-backed only: recent #relay lines (cache mirror of the sole mesh-log channel).

    Prefer joining IRC ``#relay`` in ClevOS for live view. ``POST /api/irc/log``
    appends into that channel — it is not a separate log store.
    """
    snap = fleet_snapshot()
    if not snap.get("ok"):
        return snap
    raw = (snap.get("snapshot") or {}).get("mesh_log") or {}
    lines = raw.get("lines") if isinstance(raw, dict) else raw
    if not isinstance(lines, list):
        lines = []
    n = max(1, min(int(limit or 40), 400))
    meta = {
        k: raw.get(k)
        for k in ("connected", "account", "channel", "last_error")
        if isinstance(raw, dict) and k in raw
    }
    meta["source"] = "irc"
    meta.setdefault("channel", "#relay")
    return mcp_acl.redact_obj({"ok": True, "log": lines[-n:], "mesh_log_meta": meta})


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
        url, data=body, headers=_relay_ops_headers(), method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return {"ok": True, "result": json.loads(resp.read().decode("utf-8"))}
    except urllib.error.HTTPError as exc:
        return {"ok": False, "error": f"http_{exc.code}", "body": exc.read()[:500].decode("utf-8", "replace")}
    except Exception as exc:
        return _relay_ops_unreachable(exc)


def ops_sync(*, fqdn: str | None = None) -> dict[str, Any]:
    return _ops_job("sync", fqdn=fqdn)


def ops_index_warm(*, fqdn: str | None = None, repo: str = "") -> dict[str, Any]:
    return _ops_job("index-warm", fqdn=fqdn, repo=repo or None)


def ops_point_dns(*, fqdn: str) -> dict[str, Any]:
    url = _relay_ops_url() + "/api/point-dns"
    body = json.dumps({"fqdn": fqdn}).encode()
    req = urllib.request.Request(url, data=body, headers=_relay_ops_headers(), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return {"ok": True, "result": json.loads(resp.read().decode())}
    except Exception as exc:
        return _relay_ops_unreachable(exc)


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
    req = urllib.request.Request(url, data=b"{}", headers=_relay_ops_headers(), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return {"ok": True, "result": json.loads(resp.read().decode())}
    except Exception as exc:
        return _relay_ops_unreachable(exc)


def irc_resync(*, node: str = "*") -> dict[str, Any]:
    url = _relay_ops_url() + "/api/irc/resync"
    body = json.dumps({"node": node or "*"}).encode()
    req = urllib.request.Request(
        url, data=body, headers=_relay_ops_headers(), method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read().decode("utf-8", "replace")
            status = getattr(resp, "status", None) or 200
            try:
                parsed: Any = json.loads(raw) if raw.strip() else {}
            except json.JSONDecodeError:
                parsed = {"message": raw.strip()}
            return {
                "ok": True,
                "http_status": status,
                "node": node or "*",
                "result": parsed,
            }
    except Exception as exc:
        return _relay_ops_unreachable(exc)


def mail_list(**_kwargs: Any) -> dict[str, Any]:
    url = _relay_ops_url() + "/api/mail/list"
    try:
        with urllib.request.urlopen(url, timeout=15) as resp:
            return {"ok": True, "mail": json.loads(resp.read().decode())}
    except Exception as exc:
        return _relay_ops_unreachable(exc)


def mail_read(*, id: str = "", **_kwargs: Any) -> dict[str, Any]:
    # Same contract as relay-ops Inbox UI: GET /api/mail/message?id=
    q = urllib.parse.urlencode({"id": id})
    url = _relay_ops_url() + f"/api/mail/message?{q}"
    try:
        with urllib.request.urlopen(url, timeout=15) as resp:
            return {"ok": True, "message": json.loads(resp.read().decode())}
    except Exception as exc:
        return _relay_ops_unreachable(exc)


def mail_mark_read(*, id: str = "", **_kwargs: Any) -> dict[str, Any]:
    url = _relay_ops_url() + "/api/mail/mark-read"
    body = json.dumps({"id": id}).encode()
    req = urllib.request.Request(
        url, data=body, headers=_relay_ops_headers(), method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return {"ok": True, "result": json.loads(resp.read().decode())}
    except Exception as exc:
        return _relay_ops_unreachable(exc)


def mail_mark_all_read(**_kwargs: Any) -> dict[str, Any]:
    url = _relay_ops_url() + "/api/mail/mark-read-all"
    req = urllib.request.Request(url, data=b"{}", headers=_relay_ops_headers(), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return {"ok": True, "result": json.loads(resp.read().decode())}
    except Exception as exc:
        return _relay_ops_unreachable(exc)

def write_drain_report(*, date: str = "", body: str = "") -> dict[str, Any]:
    day = date or time.strftime("%Y-%m-%d", time.gmtime())
    root = Path(__file__).resolve().parents[1] / "docs" / "ops"
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"batch-drain-{day}.md"
    text = body if body.endswith("\n") else body + "\n"
    path.write_text(text, encoding="utf-8")
    return {"ok": True, "path": str(path.relative_to(Path(__file__).resolve().parents[1]))}


def mcp_auth_begin(
    *,
    agent_label: str = "",
    requested_role: str = "admin",
    durable: bool = False,
    service_id: str = "",
    public: bool = False,
    approval_method: str = "irc",
    allow_mark_read: bool = False,
    allow_mark_unread: bool = False,
) -> dict[str, Any]:
    from clevertree_chat import mcp_auth

    return mcp_auth.begin_challenge(
        agent_label=agent_label,
        requested_role=requested_role or "admin",
        durable=bool(durable),
        service_id=service_id,
        public=public is True,
        approval_method=approval_method,
        allow_mark_read=allow_mark_read,
        allow_mark_unread=allow_mark_unread,
    )


def mcp_auth_status(*, challenge_id: str = "") -> dict[str, Any]:
    from clevertree_chat import mcp_auth

    if not str(challenge_id or "").strip():
        raise ToolValidationError("challenge_id is required")
    return mcp_auth.challenge_status(challenge_id)


def mcp_auth_complete(*, challenge_id: str = "", code: str = "", request_proof: str = "") -> dict[str, Any]:
    from clevertree_chat import mcp_auth

    if not str(challenge_id or "").strip():
        raise ToolValidationError("challenge_id is required")
    if not str(code or "").strip():
        raise ToolValidationError("code is required")
    return mcp_auth.complete_challenge(challenge_id, code, request_proof=request_proof)


def mcp_login_request(*, service_id: str, device_proof_hash: str, principal: dict) -> dict[str, Any]:
    from clevertree_chat import mcp_auth

    if not isinstance(device_proof_hash, str):
        return {"ok": False, "error": "invalid_device_request"}
    return mcp_auth.begin_challenge(
        service_id=service_id, approval_method="passkey", device_proof_hash=device_proof_hash,
        coordinator_session=principal["session_id"],
    )


def mcp_login_status(*, challenge_id: str, principal: dict) -> dict[str, Any]:
    from clevertree_chat import mcp_auth

    if not isinstance(challenge_id, str):
        return {"ok": False, "error": "not_found"}
    challenge = mcp_auth.get_challenge(challenge_id) or {}
    if challenge.get("coordinator_session") != principal["session_id"]:
        return {"ok": False, "error": "not_found"}
    return {
        "ok": True, "challenge_id": challenge_id, "status": challenge["status"],
        "expires_at": challenge["expires_at"],
    }


def mcp_auth_approve_totp(
    *, challenge_id: str, request_proof: str, account: str, code: str
) -> dict[str, Any]:
    import secrets

    from clevertree_chat import mcp_auth, mcp_passkeys, mcp_totp

    if not mcp_passkeys.enabled():
        return {"ok": False, "error": "passkeys_unavailable"}
    if not isinstance(challenge_id, str) or not mcp_passkeys.CHALLENGE_ID.fullmatch(challenge_id):
        return {"ok": False, "error": "not_found"}
    if not isinstance(request_proof, str) or not request_proof.strip():
        return {"ok": False, "error": "invalid_request_proof"}
    with mcp_auth._lock():
        challenge = mcp_auth.get_challenge(challenge_id) or {}
        if challenge.get("service_id") in service_registry.CURRICULUM_SERVICES:
            return {"ok": False, "error": "approve_on_relay_page"}
        expected = challenge.get("request_proof_hash")
        if not isinstance(expected, str) or not secrets.compare_digest(mcp_auth._hash(request_proof), expected):
            return {"ok": False, "error": "invalid_request_proof"}
    try:
        return mcp_totp.handle("approve-totp", {
            "challenge_id": challenge_id,
            "account": account,
            "code": code,
        })
    except mcp_passkeys.PasskeyError as exc:
        return {"ok": False, "error": str(exc)}


def mcp_auth_redeem(*, challenge_id: str, request_proof: str, remember_mac: bool = False) -> dict[str, Any]:
    from clevertree_chat import mcp_auth

    return mcp_auth.redeem_passkey_challenge(challenge_id, request_proof, remember_mac=remember_mac)


def mcp_auth_resume_inbox(*, remember_credential: str) -> dict[str, Any]:
    from clevertree_chat import mcp_auth

    return mcp_auth.resume_inbox(remember_credential)


def mcp_auth_forget_inbox(*, remember_credential: str) -> dict[str, Any]:
    from clevertree_chat import mcp_auth

    return mcp_auth.forget_inbox(remember_credential)


def get_drain_report(*, date: str = "") -> dict[str, Any]:
    day = date or time.strftime("%Y-%m-%d", time.gmtime())
    path = Path(__file__).resolve().parents[1] / "docs" / "ops" / f"batch-drain-{day}.md"
    if not path.is_file():
        return {"ok": False, "error": "not_found", "date": day}
    return {"ok": True, "date": day, "content": path.read_text(encoding="utf-8")[:100000]}


def flag_translations(
    *,
    tip: str = "",
    topic: str = "",
    target_lang: str = "",
    message_ids: list | str | None = None,
) -> dict[str, Any]:
    """Enqueue translations into the shared SQLite queue (host worker drains)."""
    from clevertree_chat import translate

    t = (tip or topic or "").strip().lstrip("#") or "web"
    ids = message_ids
    if isinstance(ids, str):
        ids = [s.strip() for s in ids.split(",") if s.strip()]
    if not isinstance(ids, list):
        raise ToolValidationError("message_ids must be a list or comma-separated string")
    try:
        return translate.request_translations(
            t,
            message_ids=ids,
            target_lang=target_lang,
            client_ip="mcp",
        )
    except ValueError as exc:
        raise ToolValidationError(str(exc)) from exc


def get_translation_status(
    *,
    tip: str = "",
    topic: str = "",
    target_lang: str = "",
    message_ids: list | str | None = None,
) -> dict[str, Any]:
    """Status-only — does not enqueue."""
    from clevertree_chat import translate

    ids = message_ids
    if isinstance(ids, str):
        ids = [s.strip() for s in ids.split(",") if s.strip()]
    if not isinstance(ids, list):
        raise ToolValidationError("message_ids must be a list or comma-separated string")
    try:
        out = translate.translation_status(message_ids=ids, target_lang=target_lang)
    except ValueError as exc:
        raise ToolValidationError(str(exc)) from exc
    t = (tip or topic or "").strip().lstrip("#")
    if t:
        out["tip"] = t
    return out


def list_pending_translations(*, tip: str = "", topic: str = "", limit: int = 20) -> dict[str, Any]:
    """Sample pending translation rows for a tip (ops/debug)."""
    from clevertree_chat import history_db

    t = (tip or topic or "").strip().lstrip("#")
    lim = max(1, min(int(limit or 20), 50))
    with history_db._lock:
        conn = history_db._conn()
        if t:
            rows = conn.execute(
                """
                SELECT mt.message_id, mt.target_lang, mt.status, mt.updated_at, mt.last_error,
                       m.topic, m.nick, substr(m.body, 1, 120) AS body_preview
                FROM message_translations mt
                JOIN messages m ON m.id = mt.message_id
                WHERE mt.status = 'pending' AND m.topic = ?
                ORDER BY mt.priority_seq DESC, mt.updated_epoch DESC
                LIMIT ?
                """,
                (t, lim),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT mt.message_id, mt.target_lang, mt.status, mt.updated_at, mt.last_error,
                       m.topic, m.nick, substr(m.body, 1, 120) AS body_preview
                FROM message_translations mt
                JOIN messages m ON m.id = mt.message_id
                WHERE mt.status = 'pending'
                ORDER BY mt.priority_seq DESC, mt.updated_epoch DESC
                LIMIT ?
                """,
                (lim,),
            ).fetchall()
    return {
        "ok": True,
        "tip": t or None,
        "pending": [dict(r) for r in rows],
        "count": len(rows),
        "enabled": __import__("clevertree_chat.translate", fromlist=["enabled"]).enabled(),
    }


TOOL_DISPATCH: dict[str, Any] = {
    "list_curation_tasks": lambda **a: list_curation_tasks(),
    si_rulebook.TOOL: si_rulebook.get_si_rulebook,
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
    "fleet_actions": lambda **a: fleet_actions(),
    "fleet_drift": lambda **a: fleet_drift(),
    "ops_drift": lambda **a: fleet_drift(),
    "mesh_log": mesh_log,
    "mesh_repo_status": mesh_repo_status,
    "fleet_services": lambda **a: fleet_services(),
    "ops_sync": ops_sync,
    "ops_index_warm": ops_index_warm,
    "ops_point_dns": ops_point_dns,
    "fleet_dns": lambda **a: fleet_dns(),
    "ops_update": ops_update,
    "ops_repair": ops_repair,
    "ops_fix_repo_ownership": ops_fix_repo_ownership,
    "ops_known_hosts_reset": lambda **a: ops_known_hosts_reset(),
    "irc_resync": irc_resync,
    "list_mcp_services": service_registry.list_mcp_services,
    "list_mcp_service_tools": service_registry.list_mcp_service_tools,
    "inbox_triage_list": inbox_triage.list_messages,
    "inbox_mail_list": inbox_mailbox.list_messages,
    "inbox_mail_preview": inbox_mailbox.preview,
    "inbox_mail_asset": inbox_mailbox.preview_asset,
    "inbox_mail_mark_read": inbox_mailbox.mark_read,
    "inbox_mail_mark_unread": inbox_mailbox.mark_unread,
    "inbox_triage_preview": inbox_triage.preview,
    "mail_list": mail_list,
    "mail_read": mail_read,
    "mail_mark_read": mail_mark_read,
    "mail_mark_all_read": mail_mark_all_read,
    "write_drain_report": write_drain_report,
    "get_drain_report": get_drain_report,
    "flag_translations": flag_translations,
    "get_translation_status": get_translation_status,
    "list_pending_translations": list_pending_translations,
    "mcp_auth_begin": mcp_auth_begin,
    "mcp_auth_status": mcp_auth_status,
    "mcp_auth_complete": mcp_auth_complete,
    "mcp_auth_approve_totp": mcp_auth_approve_totp,
    "mcp_auth_redeem": mcp_auth_redeem,
    "mcp_auth_resume_inbox": mcp_auth_resume_inbox,
    "mcp_auth_forget_inbox": mcp_auth_forget_inbox,
    "mcp_login_request": mcp_login_request,
    "mcp_login_status": mcp_login_status,
}


def _submit_assessment(**kwargs: Any) -> dict[str, Any]:
    from clevertree_chat import mcp_assessments

    return mcp_assessments.submit_assessment(**kwargs)


def _upload_assessment_artifact(**kwargs: Any) -> dict[str, Any]:
    from clevertree_chat import mcp_assessments

    return mcp_assessments.upload_assessment_artifact(**kwargs)


def _list_assessments(**kwargs: Any) -> dict[str, Any]:
    from clevertree_chat import mcp_assessments

    return mcp_assessments.list_assessments(**kwargs)


def _get_assessment(**kwargs: Any) -> dict[str, Any]:
    from clevertree_chat import mcp_assessments

    return mcp_assessments.get_assessment(**kwargs)


TOOL_DISPATCH["submit_assessment"] = _submit_assessment
TOOL_DISPATCH["upload_assessment_artifact"] = _upload_assessment_artifact
TOOL_DISPATCH["list_assessments"] = _list_assessments
TOOL_DISPATCH["get_assessment"] = _get_assessment


def tool_schemas() -> list[dict[str, Any]]:
    from clevertree_chat import mcp_auth

    states = ", ".join(mcp_auth.CHALLENGE_STATES)
    challenge_id_schema = {
        "type": "string",
        "description": "The challenge_id returned by mcp_auth_begin and used in /approve/<challenge_id>.",
    }
    """MCP tools/list style schemas (abbreviated inputSchema)."""
    write = mcp_acl.WRITE_TOOLS
    admin = mcp_acl.ADMIN_ONLY_TOOLS
    assess_write = mcp_acl.ASSESSMENT_WRITE_TOOLS
    desc = {
        "list_curation_tasks": (
            "Cold-start runbook: product, starter_tools, cold_start calls, "
            "audit deliverable, glossary, audit vs write modes (public)."
        ),
        si_rulebook.TOOL: "Read the public Relay SI rules. Omit product for the index or provide a product ID for its profile.",
        "list_fleet_tasks": "Fleet/mesh tool map and auth (public).",
        "check_updates": (
            "Poll alert journal. cursor=last scanned seq (0=retained head). "
            "counts.claims_actionable excludes bot_topic_spam. persist_cursor opt-in. Public."
        ),
        "get_alert": "One journal alert by seq + handling assessment (public).",
        "set_agent_cursor": "Persist agent cursor seq on host (public; watermark only).",
        "get_decide_context": "Repo + chat + files for a tip (public). tip required.",
        "read_repo_file": "Read comments SoT file by relative path (public).",
        "get_rules": "Posted rules.md or defaults (public).",
        "list_tips": "List pages/ tips + updated watermarks; includes virtual alerts (public).",
        "get_tip": "List files under a tip; tip=alerts is virtual (public).",
        "read_irc_history": "Recent IRC/room lines; tip + optional since/cursor (public).",
        "list_queues": "Pending claims/questions with ts/nick/spam flags (public).",
        "get_queue_item": "One queue row; kind=claim|question (public).",
        "list_approvals": "Pending approvals with write_paths for audit (public).",
        "propose_sot": "[write] Queue permanent SoT patch for staff (repo_reviewer+).",
        "decide_approval": "[admin] Approve/deny → host commit.",
        "submit_claim": "[write] Enqueue a claim.",
        "drain_ready": "[admin] Drain accepted claims on host.",
        "fleet_actions": "Public Fleet health and read-only sync recommendations.",
        "fleet_snapshot": "Sanitized relay-ops snapshot (public; may be unreachable).",
        "fleet_services": "Service health: Ergo IRC, chat API, MCP, gateways, MX (public).",
        "fleet_drift": "Tip drift / heads (prefer before irc_resync).",
        "ops_drift": "Alias of fleet_drift (public).",
        "mesh_log": "Recent IRC #relay lines (sole realtime mesh log; IRC-backed cache only).",
        "mesh_repo_status": "Per-repo tip status across nodes (public).",
        "ops_sync": "[fleet.manage][ssh-dev-only] SSH ensure-bare + peer-fetch — needs CLEVERTREE_MCP_ALLOW_SSH=1.",
        "ops_index_warm": "[write] Warm search indexes (reviewer scoped / admin).",
        "ops_point_dns": "[fleet.manage][ssh-dev-only] Point DNS to node — needs CLEVERTREE_MCP_ALLOW_SSH=1.",
        "fleet_dns": "[fleet.manage][ssh-dev-only] Fleet DNS reconcile — needs CLEVERTREE_MCP_ALLOW_SSH=1.",
        "ops_update": "[fleet.manage][ssh-dev-only] Repair/update seed — needs CLEVERTREE_MCP_ALLOW_SSH=1.",
        "ops_repair": "[fleet.manage][ssh-dev-only] Repair alias — needs CLEVERTREE_MCP_ALLOW_SSH=1.",
        "ops_fix_repo_ownership": "[fleet.manage][ssh-dev-only] chown relay repos — needs CLEVERTREE_MCP_ALLOW_SSH=1.",
        "ops_known_hosts_reset": "[fleet.manage][ssh-dev-only] Reset known_hosts — needs CLEVERTREE_MCP_ALLOW_SSH=1.",
        "irc_resync": "[fleet.manage] IRC mesh RESYNC on #relay (default tip catch-up; no SSH).",
        "list_mcp_services": (
            "Discover registered endpoints and scopes before adding a bearer. The curriculum-curator "
            "entry describes its Streamable HTTP transport, approval sequence, packs, GitLab branch, and tools."
        ),
        "list_mcp_service_tools": (
            "List live tools/list commands for one registered MCP service. Public. "
            "Does not invoke tools or forward credentials. Unknown ids are rejected. "
            "If the remote list fails, returns the registry tools fallback plus remote_error."
        ),
        "inbox_mail_list": "List the newest messages delivered to your assigned personal mailbox addresses.",
        "inbox_mail_preview": "Read an assigned message without marking it read.",
        "inbox_mail_asset": "Load an approved display resource referenced in a personal Inbox message.",
        "inbox_mail_mark_read": "Mark one assigned Inbox message as read after passkey approval.",
        "inbox_mail_mark_unread": "Mark one assigned Inbox message as unread after passkey approval.",
        "inbox_triage_list": "List metadata in the assigned Grokbot triage inbox.",
        "inbox_triage_preview": "Preview an assigned triage message without changing read state.",
        "mail_list": "[admin] Email inbox list.",
        "mail_read": "[admin] Read one mail.",
        "mail_mark_read": "[admin] Mark mail read.",
        "mail_mark_all_read": "[admin] Mark all mail read.",
        "write_drain_report": "[write] Write docs/ops batch drain report.",
        "get_drain_report": "Read drain report (public).",
        "flag_translations": (
            "[write] Enqueue message_ids for target_lang into shared translate queue "
            "(host Groq→Bedrock worker; same cache/UI as room)."
        ),
        "get_translation_status": (
            "Per-id translate status from SQLite (cached/queued/failed); no enqueue. Public."
        ),
        "list_pending_translations": "Sample pending translate rows for a tip (public).",
        "mcp_auth_begin": (
            "Start public authentication. For curriculum-curator, send service_id=curriculum-curator, "
            "approval_method=passkey, agent_label and public=true. The Relay page supports either a passkey "
            "or a rotating authenticator code, when enrolled. Both lead to passkey_approved. "
            "The only pairing identifier is challenge_id. Use it in /approve/<challenge_id>, "
            "mcp_auth_status and mcp_auth_redeem. Show the user only approval_url, challenge_id and "
            "expires_at (about 10 minutes). Keep request_proof private and out of chat and logs."
        ),
        "mcp_auth_status": (
            f"Poll every few seconds using challenge_id. Status values: {states}. "
            "When ready_to_redeem is true (passkey_approved), immediately call mcp_auth_redeem "
            "before expires_at. Both Relay page approval factors have the same status. "
            "For legacy IRC only, code_issued requires mcp_auth_complete instead. Unknown challenges "
            "return not_found. The response contains no code or requester proof."
        ),
        "mcp_login_request": "Start an approved client login with a digest supplied by the receiving device.",
        "mcp_login_status": "Check an Inbox request started by this coordinator session.",
        "mcp_auth_approve_totp": (
            "Approve a pending Inbox request with an enrolled authenticator or recovery code "
            "and the private requester proof. For curriculum-curator, enter the rotating code "
            "only on the Relay approval page."
        ),
        "mcp_auth_redeem": (
            "Redeem immediately on ready_to_redeem=true (passkey_approved), before expires_at, using "
            "challenge_id and the private request_proof from mcp_auth_begin. "
            f"Challenge states: {states}. Only passkey_approved is redeemable here. "
            "Other states return invalid_status with the current state when known. "
            "Success returns completed and an access_token. Curriculum-curator receives a scoped "
            f"relay_gateway_writer bearer (expires_in={mcp_auth.SESSION_TTL_S} seconds). Send it in "
            "Authorization: Bearer <token> on curriculum tools. Keep credentials out of chat and logs."
        ),
        "mcp_auth_resume_inbox": "Renew personal Inbox access using a remembered Mac credential.",
        "mcp_auth_forget_inbox": "Revoke a remembered Mac and its Inbox session.",
        "mcp_auth_complete": (
            "Exchange challenge_id + Fleet/IRC code for short-lived Bearer. Public."
        ),
        "submit_assessment": (
            "[auditor] Append-only grade of an approval/alert/tip/rule. Never commits SoT. "
            "Grades: agree|disagree|duplicate|low_quality|ambiguous_rule|needs_human."
        ),
        "upload_assessment_artifact": (
            "[auditor] Upload .md or image (.jpg/.png/.gif/.webp) into server smart folder "
            "assessments/{YYYY}/{MM}/{type}/{key}/{assessment_id}/. No zip."
        ),
        "list_assessments": (
            "List recent assessments (public). Filter by approval_id, alert_seq, tip, grade, status."
        ),
        "get_assessment": "Fetch one assessment by assessment_id (public).",
    }
    props: dict[str, dict] = {
        "check_updates": {
            "agent_id": {"type": "string", "description": "Optional; used to *read* stored cursor"},
            "cursor": {
                "type": "string",
                "description": "Last scanned journal seq; 0 or omit = retained head",
            },
            "since": {"type": "string", "description": "Alias for cursor"},
            "tips": {"type": "string", "description": "Optional comma-separated tip filter"},
            "limit": {"type": "integer"},
            "include_queues": {"type": "boolean", "description": "Include backlog counts (default true)"},
            "persist_cursor": {
                "type": "boolean",
                "description": "Opt-in: store watermark for agent_id (default false)",
            },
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
        si_rulebook.TOOL: {"product": {"type": "string", "maxLength": 64}},
        "get_rules": {"tip": {"type": "string"}},
        "get_tip": {"tip": {"type": "string"}},
        "read_irc_history": {
            "tip": {"type": "string"},
            "limit": {"type": "integer"},
            "since": {"type": "string", "description": "Watermark ts or message id"},
            "cursor": {"type": "string", "description": "Alias for since"},
        },
        "get_queue_item": {
            "kind": {"type": "string", "enum": ["claim", "question"]},
            "id": {"type": "string"},
        },
        "propose_sot": {
            "summary": {"type": "string"},
            "writes": {
                "type": "object",
                "description": "Map relative SoT path → file body text",
                "additionalProperties": {"type": "string"},
            },
            "kind": {"type": "string"},
            "repo": {"type": "string"},
        },
        "decide_approval": {
            "approval_id": {"type": "string"},
            "decision": {"type": "string", "enum": ["approve", "deny"]},
            "actor": {"type": "string"},
        },
        "submit_claim": {"tip": {"type": "string"}, "body": {"type": "string"}, "nick": {"type": "string"}},
        "mesh_repo_status": {"repo": {"type": "string"}},
        "ops_sync": {"fqdn": {"type": "string"}},
        "ops_index_warm": {"fqdn": {"type": "string"}, "repo": {"type": "string"}},
        "ops_point_dns": {"fqdn": {"type": "string"}},
        "irc_resync": {"node": {"type": "string"}},
        "mail_read": {"id": {"type": "string"}},
        "inbox_triage_preview": {"id": {"type": "string"}},
        "inbox_mail_list": {
            "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            "cursor": {"type": "string", "description": "The next_cursor from the previous page."},
            "received_after": {"type": "string", "format": "date-time", "description": "Exclusive delivery time. Reuse this filter for subsequent pages."},
        },
        "inbox_mail_preview": {"id": {"type": "string"}, "include_html": {"type": "boolean"}},
        "inbox_mail_asset": {
            "id": {"type": "string"}, "url": {"type": "string"},
            "kind": {"type": "string", "enum": ["image", "stylesheet"]},
        },
        "inbox_mail_mark_read": {"id": {"type": "string"}},
        "inbox_mail_mark_unread": {"id": {"type": "string"}},
        "mail_mark_read": {"id": {"type": "string"}},
        "write_drain_report": {"date": {"type": "string"}, "body": {"type": "string"}},
        "get_drain_report": {"date": {"type": "string"}},
        "flag_translations": {
            "tip": {"type": "string"},
            "topic": {"type": "string", "description": "Alias for tip"},
            "target_lang": {"type": "string"},
            "message_ids": {
                "type": "array",
                "items": {"type": "string"},
                "description": "History message ids (max 16)",
            },
        },
        "get_translation_status": {
            "tip": {"type": "string"},
            "target_lang": {"type": "string"},
            "message_ids": {"type": "array", "items": {"type": "string"}},
        },
        "list_pending_translations": {
            "tip": {"type": "string"},
            "limit": {"type": "integer"},
        },
        "mcp_auth_begin": {
            "approval_method": {
                "type": "string", "enum": ["irc", "passkey"],
                "description": "passkey selects Relay page approval, including the enrolled authenticator option.",
            },
            "allow_mark_unread": {"type": "boolean", "description": "Allow marking individual messages unread in an Inbox passkey grant."},
            "allow_mark_read": {"type": "boolean", "description": "Request permission to mark one assigned Inbox message at a time as read."},
            "service_id": {"type": "string", "enum": list(service_registry.scoped_services())},
            "public": {"type": "boolean", "description": "Publish lifecycle metadata to #staff."},
            "agent_label": {
                "type": "string",
                "description": "Display label for curriculum pairing, shown on the approval page. "
                "Keep it public-safe. Relay normalizes whitespace and truncates to 64 characters.",
            },
            "requested_role": {
                "type": "string",
                "enum": ["admin", "repo_reviewer", "all_repos_reviewer", "auditor"],
            },
            "durable": {
                "type": "boolean",
                "description": (
                    "If true, forces auditor role and mints a ~30d paired Bearer "
                    "(Grokbot connector). Admin !mcp allow → mcp_auth_complete."
                ),
            },
        },
        "mcp_auth_status": {
            "challenge_id": challenge_id_schema,
        },
        "mcp_login_request": {
            "service_id": {"type": "string", "enum": list(service_registry.COORDINATED_SERVICES)},
            "device_proof_hash": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
        },
        "mcp_login_status": {"challenge_id": {"type": "string"}},
        "mcp_auth_approve_totp": {
            "challenge_id": {"type": "string"},
            "request_proof": {"type": "string"},
            "account": {"type": "string", "description": "Relay administrator account enrolled for the authenticator."},
            "code": {"type": "string", "description": "Current authenticator code or a one-time recovery code."},
        },
        "mcp_auth_redeem": {
            "challenge_id": challenge_id_schema,
            "request_proof": {"type": "string", "description": "Private proof from mcp_auth_begin. Never display or log it."},
            "remember_mac": {"type": "boolean", "description": "Issue a remembered credential for Clevertree Inbox."},
        },
        "mcp_auth_resume_inbox": {"remember_credential": {"type": "string"}},
        "mcp_auth_forget_inbox": {"remember_credential": {"type": "string"}},
        "mcp_auth_complete": {
            "request_proof": {"type": "string", "description": "Private proof returned when a scoped request was created."},
            "challenge_id": {"type": "string"},
            "code": {"type": "string", "description": "One-time code from Fleet UI / IRC PM"},
        },
        "submit_assessment": {
            "grade": {
                "type": "string",
                "enum": [
                    "agree",
                    "disagree",
                    "duplicate",
                    "low_quality",
                    "ambiguous_rule",
                    "needs_human",
                ],
            },
            "summary": {"type": "string"},
            "details_md": {"type": "string"},
            "subject": {
                "type": "object",
                "description": "type + approval_id | alert_seq | tip",
            },
            "score": {"type": "number"},
            "evidence_urls": {"type": "array", "items": {"type": "string"}},
            "agent_label": {"type": "string"},
        },
        "upload_assessment_artifact": {
            "filename": {"type": "string", "description": "report.md or image name (no path)"},
            "content": {"type": "string", "description": "utf-8 markdown body"},
            "content_base64": {"type": "string", "description": "image bytes as base64"},
            "assessment_id": {
                "type": "string",
                "description": "Preferred: nest under existing assessment smart folder",
            },
            "subject_type": {"type": "string"},
            "approval_id": {"type": "string"},
            "alert_seq": {"type": "string"},
            "tip": {"type": "string"},
            "agent_label": {"type": "string"},
        },
        "list_assessments": {
            "approval_id": {"type": "string"},
            "alert_seq": {"type": "string"},
            "tip": {"type": "string"},
            "grade": {"type": "string"},
            "status": {"type": "string"},
            "limit": {"type": "integer"},
            "include_details": {"type": "boolean"},
        },
        "get_assessment": {
            "assessment_id": {"type": "string"},
        },
        "list_mcp_service_tools": {
            "service_id": {"type": "string", "description": "Registered MCP service id"},
        },
    }
    changes_state = {
        "mcp_auth_approve_totp", "mcp_auth_resume_inbox", "mcp_auth_forget_inbox",
        service_registry.MAIL_MARK_READ_TOOL, service_registry.MAIL_MARK_UNREAD_TOOL,
    }
    required_map = {k: list(v) for k, v in TOOL_REQUIRED_ARGS.items()}
    tools = []
    for name, description in desc.items():
        schema_props = props.get(name) or {}
        annotations: dict[str, Any] = {
            "readOnlyHint": name not in write | admin | assess_write | changes_state,
            "destructiveHint": name in write or name in admin or name == "mcp_auth_forget_inbox",
        }
        if name in service_registry.INBOX_TOOLS:
            annotations["scope"] = "inbox.triage.read"
        elif name in service_registry.COORDINATOR_TOOLS:
            annotations["scope"] = "login.request"
        elif name == service_registry.MAIL_MARK_READ_TOOL:
            annotations["scope"] = "inbox.mail.mark_read"
        elif name == service_registry.MAIL_MARK_UNREAD_TOOL:
            annotations["scope"] = "inbox.mail.mark_unread"
        elif name in service_registry.MAIL_TOOLS or name == service_registry.MAIL_ASSET_TOOL:
            annotations["scope"] = "inbox.mail.read"
        elif name in admin:
            annotations["scope"] = "admin"
        elif name in assess_write:
            annotations["scope"] = "auditor"
        elif name in write:
            annotations["scope"] = "write"
        else:
            annotations["scope"] = "public"
        tools.append(
            {
                "name": name,
                "description": description,
                "inputSchema": {
                    "type": "object",
                    "properties": schema_props,
                    "required": required_map.get(name) or [],
                    "additionalProperties": name != si_rulebook.TOOL,
                },
                "annotations": annotations,
            }
        )
    from clevertree_chat import curriculum_curation, device_requests, inbox_shares, playback_access, remote_connections, storage_access
    tools.append(inbox_shares.schema())
    tools.append(device_requests.schema())
    if service_registry.profile(service_registry.STORAGE_SERVICE):
        tools.extend(storage_access.schemas())
        if remote_connections.approved_catalog():
            tools.extend(remote_connections.schemas())
    if service_registry.profile(service_registry.PLAYBACK_SERVICE):
        tools.extend(playback_access.schemas())
    if any(service_registry.profile(service) for service in service_registry.CURRICULUM_SERVICES):
        tools.extend(curriculum_curation.schemas())
    if service_registry.profile(service_registry.FLEET_SERVICE):
        tools.append({
            "name": service_registry.FLEET_RESYNC,
            "description": "Request mesh resync for one approved Relay node.",
            "inputSchema": {
                "type": "object", "properties": {"node": {"type": "string"}},
                "required": ["node"], "additionalProperties": False,
            },
            "annotations": {"readOnlyHint": False, "destructiveHint": False, "scope": "fleet.resync"},
        })
    return tools


def known_tool(name: str) -> bool:
    from clevertree_chat import device_requests, inbox_shares, remote_connections

    if name in (inbox_shares.TOOL, device_requests.TOOL):
        return True
    if name == service_registry.FLEET_RESYNC:
        return service_registry.profile(service_registry.FLEET_SERVICE) is not None
    if name in remote_connections.TOOLS:
        return bool(remote_connections.approved_catalog() and service_registry.profile(service_registry.STORAGE_SERVICE))
    if name in service_registry.PLAYBACK_TOOLS:
        return service_registry.profile(service_registry.PLAYBACK_SERVICE) is not None
    if name in service_registry.STORAGE_TOOLS:
        return service_registry.profile(service_registry.STORAGE_SERVICE) is not None
    return name in TOOL_DISPATCH or (
        name in service_registry.CURRICULUM_TOOLS
        and any(service_registry.profile(service) for service in service_registry.CURRICULUM_SERVICES)
    )


def call_tool(
    name: str,
    arguments: dict[str, Any] | None = None,
    *,
    authorization: str | None = None,
    subject: str | None = None,
) -> dict[str, Any]:
    args = dict(arguments or {})
    name = (name or "").strip()
    from clevertree_chat import device_requests, inbox_shares, remote_connections

    if name == inbox_shares.TOOL:
        return inbox_shares.call(args, mcp_acl.resolve_principal(authorization, None))
    if name == device_requests.TOOL:
        return device_requests.call(args, mcp_acl.resolve_principal(authorization, None))
    if name == service_registry.FLEET_RESYNC and known_tool(name):
        return _scoped_fleet_resync(args, mcp_acl.resolve_principal(authorization, None))
    if name in remote_connections.TOOLS and known_tool(name):
        principal = mcp_acl.resolve_principal(authorization, None)
        if name == remote_connections.LIST_TOOL:
            return remote_connections.list_providers(args, principal)
        return remote_connections.request_provider(args, principal)
    if name in service_registry.PLAYBACK_TOOLS and known_tool(name):
        from clevertree_chat import playback_access

        if name == service_registry.PLAYBACK_PREPARE:
            return playback_access.tickets.prepare(args, mcp_acl.resolve_principal(authorization, None))
        return playback_access.tickets.redeem(args)
    if name in service_registry.STORAGE_TOOLS and known_tool(name):
        from clevertree_chat import storage_access

        if name == service_registry.STORAGE_PREPARE:
            return storage_access.prepare(args, mcp_acl.resolve_principal(authorization, None))
        return storage_access.redeem(args)
    if name in service_registry.CURRICULUM_TOOLS and known_tool(name):
        from clevertree_chat import curriculum_curation

        principal = mcp_acl.resolve_principal(authorization, subject)
        if not mcp_acl.authorize_tool(name, principal)["ok"]:
            return {"ok": False, "error": "curriculum_scope_required"}
        return curriculum_curation.call(name, args, principal)
    if name not in TOOL_DISPATCH:
        return {"ok": False, "error": "unknown_tool", "tool": name}
    if name == si_rulebook.TOOL and (args.keys() - {"product"} or ("product" in args and args["product"] is None)):
        raise ToolValidationError("get_si_rulebook accepts only an optional product ID")
    if name == "get_assessment" and not args.get("assessment_id") and args.get("id"):
        args["assessment_id"] = args.get("id")
    for req in TOOL_REQUIRED_ARGS.get(name, ()):
        val = args.get(req)
        if val is None or (isinstance(val, str) and not str(val).strip()):
            raise ToolValidationError(f"missing required argument: {req}")
    if name == "get_assessment" and not str(args.get("assessment_id") or "").strip():
        raise ToolValidationError("missing required argument: assessment_id")
    # ACL subject claim is a string; assessment tools use subject={} for the graded target.
    acl_subject = subject
    if acl_subject is None:
        raw_sub = args.get("subject")
        if isinstance(raw_sub, str):
            acl_subject = args.pop("subject")
    principal = mcp_acl.resolve_principal(authorization, acl_subject)
    repo = str(args.get("repo") or DEFAULT_REPO)
    gate = mcp_acl.authorize_tool(name, principal, repo=repo)
    if not gate["ok"]:
        out = {
            "ok": False,
            "error": gate["error"],
            "tool": name,
            "role": principal.get("role"),
        }
        if gate.get("hint"):
            out["hint"] = gate["hint"]
        return out
    fn = TOOL_DISPATCH[name]
    if name in service_registry.MAIL_TOOLS | service_registry.COORDINATOR_TOOLS | {
        service_registry.MAIL_ASSET_TOOL, service_registry.MAIL_MARK_READ_TOOL, service_registry.MAIL_MARK_UNREAD_TOOL,
    }:
        args["principal"] = principal
    if name == "list_approvals":
        args["principal"] = principal
        args["include_payloads"] = principal.get("role") == "admin"
    if name == "decide_approval" and "actor" not in args:
        args["actor"] = principal.get("subject") or "mcp-admin"
    if name in mcp_acl.ASSESSMENT_WRITE_TOOLS:
        args["principal"] = principal
        if not args.get("agent_label"):
            args["agent_label"] = (
                principal.get("agent_label")
                or principal.get("subject")
                or "auditor"
            )
    try:
        result = fn(**args)
    except ToolValidationError:
        raise
    except TypeError:
        import inspect

        sig = inspect.signature(fn)
        filtered = {k: v for k, v in args.items() if k in sig.parameters}
        for req in TOOL_REQUIRED_ARGS.get(name, ()):
            if req in sig.parameters and (
                filtered.get(req) is None
                or (isinstance(filtered.get(req), str) and not str(filtered.get(req)).strip())
            ):
                raise ToolValidationError(f"missing required argument: {req}") from None
        try:
            result = fn(**filtered)
        except TypeError as exc:
            raise ToolValidationError(str(exc)) from exc
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:400], "tool": name}
    if isinstance(result, dict):
        # Return pairing credentials only from their issuing operation.
        if name == "mcp_auth_begin" and result.get("request_proof"):
            proof = result["request_proof"]
            safe = mcp_acl.redact_obj(result)
            safe["request_proof"] = proof
            return safe
        preserve_token = None
        if name in {"mcp_auth_complete", "mcp_auth_redeem", "mcp_auth_resume_inbox"} and result.get("access_token"):
            preserve_token = result.get("access_token")
        remember_credential = result.get("remember_credential") if name == "mcp_auth_redeem" else None
        result = mcp_acl.redact_obj(result)
        if remember_credential:
            result["remember_credential"] = remember_credential
        if preserve_token:
            result["access_token"] = preserve_token
        result.setdefault("ok", True)
        return result
    return {"ok": True, "result": mcp_acl.redact_obj(result)}

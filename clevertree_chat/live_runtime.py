"""Long-lived realtime AI server: DebateService on a comments checkout.

Always-on lightweight path (preview/submit/WS). Heuristic batch drain runs in
a background thread — no GPU, no scripted peers.
"""

from __future__ import annotations

import hashlib
import os
import threading
import time
import uuid as uuidlib
from pathlib import Path
from urllib.parse import urlparse

from clevertree_chat import SERVICE_ID
from clevertree_chat.associations import ASSOCIATIONS_FILE, dump_graph, ensure_page, load_graph
from clevertree_chat.auth import Session
from clevertree_chat.chat_hub import HUB, activity_from_view
from clevertree_chat.pt_seed import REVIEW_TITLES, REVIEW_TOPICS
from clevertree_chat.service import DebateService, PAGE as DEFAULT_PAGE
from clevertree_chat.store import GitHubStore, materialize_auth, materialize_comments
from clevertree_chat.urls import normalize_url

ROOT = Path(__file__).resolve().parents[1]

STARTER_TOPICS = ("flock-cameras", "thc-legalization")
STARTER_TITLES = {
    "flock-cameras": "Should cities use camera networks?",
    "thc-legalization": "Should adult-use cannabis be legal?",
    **REVIEW_TITLES,
}

_lock = threading.RLock()
_service: DebateService | None = None
_store: GitHubStore | None = None
_visitors: set[str] = set()
_drain_thread: threading.Thread | None = None
_drain_stop = threading.Event()
_pages: dict[str, dict] = {}  # topic -> {url, normalized, title}


def _pepper() -> bytes:
    raw = os.environ.get("CLEVERTREE_AUTH_PEPPER", "")
    if raw:
        return raw.encode()
    return b"clevertree-local-pepper"


def _env_flag(name: str, *, default: bool) -> bool:
    raw = (os.environ.get(name) or "").strip().lower()
    if not raw:
        return default
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    return default


def _mcp_browser_token_fields(nick: str) -> dict:
    """Auto-mint MCP Bearer after admin Identity unlock (no extra UI)."""
    from clevertree_chat import nick_claims

    if not nick_claims.is_administrator_display_nick(nick):
        return {}
    try:
        from clevertree_chat import mcp_auth

        minted = mcp_auth.mint_browser_session(nick_claims.fold_nick(nick))
        if not minted.get("ok") or not minted.get("access_token"):
            return {}
        return {
            "mcp_access_token": minted["access_token"],
            "mcp_token_type": minted.get("token_type") or "Bearer",
            "mcp_expires_in": minted.get("expires_in"),
            "mcp_expires_at": minted.get("expires_at"),
            "mcp_role": minted.get("role"),
            "mcp_subject": minted.get("subject"),
        }
    except Exception:
        return {}


def live_ai_enabled() -> bool:
    """Host provider automation (Groq/Bedrock/Akamai jobs). Default off — MCP curates."""
    return _env_flag("CLEVERTREE_LIVE_AI", default=False)


def auto_drain_claims_enabled() -> bool:
    """Background heuristic claim → SoT. Default off; MCP ``drain_ready`` still works."""
    if not live_ai_enabled():
        # Explicit override only when live AI is on, unless forced
        if (os.environ.get("CLEVERTREE_AUTO_DRAIN_CLAIMS") or "").strip():
            return _env_flag("CLEVERTREE_AUTO_DRAIN_CLAIMS", default=False)
        return False
    return _env_flag("CLEVERTREE_AUTO_DRAIN_CLAIMS", default=False)


def comments_path() -> Path:
    for key in ("CLEVERTREE_COMMENTS_PATH", "CLEVERTREE_PT_COMMENTS"):
        env = (os.environ.get(key) or "").strip()
        if env:
            path = Path(env)
            path.mkdir(parents=True, exist_ok=True)
            return path
    sibling = ROOT.parent / "clevertree-chat-comments"
    if (
        os.environ.get("CLEVERTREE_USE_SIBLING", "").strip() in {"1", "true", "yes"}
        and sibling.is_dir()
        and (sibling / "pages").is_dir()
    ):
        return sibling
    path = ROOT / "var" / "clevertree-live" / "comments"
    path.mkdir(parents=True, exist_ok=True)
    return path


def auth_path() -> Path:
    env = (os.environ.get("CLEVERTREE_AUTH_PATH") or "").strip()
    if env:
        return Path(env)
    path = ROOT / "var" / "clevertree-live" / "auth"
    path.mkdir(parents=True, exist_ok=True)
    return path


# Craft IRC rooms (per tip-repo / collection) — not URL debate pages.
CRAFT_TOPICS = frozenset({"ga-savannah-cat-rescue", "ga-general", "il-general"})


def page_for_topic(topic: str) -> str:
    """PT review rooms use page==topic; product/extension topics live under try."""
    t = (topic or "").strip()
    if t in REVIEW_TOPICS:
        return t
    if t in CRAFT_TOPICS:
        return t
    svc = _service
    if svc is not None:
        root = svc.debate.repo.path / "pages" / t / "topics" / t
        if root.is_dir():
            return t
    return DEFAULT_PAGE


def open_service() -> DebateService:
    global _service, _store
    with _lock:
        if _service is not None:
            return _service
        pepper = _pepper()
        cpath = comments_path()
        apath = auth_path()
        _maybe_seed_fixtures(cpath)
        token = os.environ.get("CLEVERTREE_GITHUB_TOKEN", "").strip()
        sync = os.environ.get("CLEVERTREE_COMMENTS_SYNC", "").strip() in {"1", "true", "yes"}
        if token and sync:
            store = GitHubStore(token, ROOT / "var" / "clevertree-live")
            debate, auth = store.load(pepper)
            _store = store
            _service = DebateService(debate, auth)
        else:
            debate = materialize_comments(cpath, {})
            auth = materialize_auth(apath, {}, pepper)
            debate.attach_auth(auth)
            _store = None
            _service = DebateService(debate, auth)
        return _service


def _maybe_seed_fixtures(cpath: Path) -> None:
    """One-shot light PT seed when the comments tree has no review pages yet."""
    if os.environ.get("CLEVERTREE_SEED_FIXTURES", "1").strip() in {"0", "false", "no"}:
        return
    # Full SoT mount (PVC bootstrap) — never overwrite with fixture seed.
    if (cpath / ".clevertree-full-sot").is_file():
        return
    marker = cpath / ".clevertree-seeded"
    if marker.is_file():
        return
    review = cpath / "pages" / "general" / "topics" / "general"
    if review.is_dir() and any(review.iterdir()):
        marker.write_text("ok\n")
        return
    try:
        import importlib.util

        seed_path = ROOT / "scripts" / "seed_live_comments_from_fixtures.py"
        spec = importlib.util.spec_from_file_location("seed_live_comments", seed_path)
        if spec and spec.loader:
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            mod.seed(cpath)
            marker.write_text("ok\n")
    except Exception:
        # Fixtures optional in slim checkouts
        pass


def _persist() -> None:
    if _store is None or _service is None:
        return
    with _lock:
        _store.save(_service.debate, _service.auth)
    _publish_mesh()


def _publish_mesh() -> None:
    """Best-effort push of the comments tip to catalog remotes (pub1 / forge)."""
    raw = os.environ.get("CLEVERTREE_PUBLISH_REMOTES", "").strip()
    if not raw or _service is None:
        return
    remotes = [r for r in raw.replace(",", " ").split() if r]
    if not remotes:
        return
    try:
        _service.debate.publish(remotes)
    except Exception:
        # Mesh publish must never fail the live submit/drain path.
        pass


def identify(visitor: str = "") -> dict:
    raw = (visitor or "").strip()
    if raw:
        try:
            parsed = str(uuidlib.UUID(raw))
            _visitors.add(parsed)
            return {"visitor": parsed, "created": False}
        except ValueError as exc:
            raise ValueError("visitor must be a UUID") from exc
    minted = str(uuidlib.uuid4())
    _visitors.add(minted)
    return {"visitor": minted, "created": True}


def _page_title(norm: str, href: str = "") -> str:
    raw = href or norm
    try:
        if "://" in raw:
            parts = urlparse(raw)
            host = (parts.hostname or "").lower().removeprefix("www.")
            path = parts.path or ""
        else:
            bits = norm.split("/", 2)
            host = bits[1] if len(bits) > 1 else norm
            path = "/" + bits[2].split("?", 1)[0] if len(bits) > 2 else ""
        path = path.rstrip("/") if path not in ("", "/") else ""
        label = host + path
        return label[:64] + ("…" if len(label) > 64 else "")
    except Exception:
        return (norm or "This page")[:64]


def resolve_page(
    url: str = "",
    normalized: str = "",
    visitor: str = "",
    page_scope: str = "",
) -> dict:
    ident = identify(visitor)
    raw = (url or "").strip()
    norm_in = (normalized or "").strip()
    scope = (page_scope or "").strip().lower()
    hay = f"{raw} {norm_in}".lower()
    for slug, title in STARTER_TITLES.items():
        if slug in hay:
            _pages[slug] = {"url": raw, "normalized": slug, "title": title}
            view = view_topic(slug, ident["visitor"])
            return {
                "visitor": ident["visitor"],
                "visitor_created": ident["created"],
                "topic": slug,
                "guided": False,
                "url": raw,
                "normalized": slug,
                "title": title,
                "exists": bool(view.get("exists")),
                "view": view,
                "page_scope": scope or "path",
            }

    norm = norm_in
    if not norm and raw:
        try:
            if raw.startswith("http://") or raw.startswith("https://"):
                norm = normalize_url(raw)
            else:
                norm = "local/unparsed/"
        except Exception:
            norm = "local/unparsed/"
    if not norm:
        norm = "local/new-tab/"

    # Extension: whole registrable domain → one debate (collapse path + query).
    if scope in {"domain", "site", "host"}:
        norm = _domain_only_norm(norm, raw)

    topic = "u-" + hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]
    title = _page_title(norm, raw)
    _pages[topic] = {"url": raw, "normalized": norm, "title": title}
    view = view_topic(topic, ident["visitor"])
    return {
        "visitor": ident["visitor"],
        "visitor_created": ident["created"],
        "topic": topic,
        "guided": False,
        "url": raw,
        "normalized": norm,
        "title": title,
        "exists": bool(view.get("exists")),
        "view": view,
        "page_scope": scope or "path",
    }


def _domain_only_norm(norm: str, raw: str = "") -> str:
    """Collapse a normalized URL (or href) to suffix/host/ only."""
    try:
        if raw.startswith("http://") or raw.startswith("https://"):
            parts = urlparse(raw)
            host = (parts.hostname or "").lower().removeprefix("www.")
            if host:
                # Re-normalize via full URL with path /
                return normalize_url(f"{parts.scheme}://{host}/")
        # norm shape: publicSuffix/host/path?...
        bits = norm.split("/", 2)
        if len(bits) >= 2:
            return f"{bits[0]}/{bits[1]}/"
    except Exception:
        pass
    return norm


def view_topic(topic: str, visitor: str = "", focus: str = "") -> dict:
    service = open_service()
    with _lock:
        view = service.view_for_page(page_for_topic(topic), topic, focus=focus, visitor=visitor)
    page = _pages.get(topic) or {}
    view = dict(view)
    view["guided"] = False
    page_title = page.get("title") or STARTER_TITLES.get(topic, topic)
    view["page"] = {
        "url": page.get("url") or "",
        "normalized": page.get("normalized") or topic,
        "title": page_title,
    }
    visitor_row = dict(view.get("visitor") or {})
    visitor_row.setdefault("uuid", visitor or "")
    view["visitor"] = visitor_row
    _apply_room_chrome(topic, view, fallback_title=str(page_title or "Public IRC room"))
    try:
        from clevertree_chat.tracked_problems import tracked_problems_for_topic

        view["tracked_problems"] = tracked_problems_for_topic(topic)
    except Exception:
        view.setdefault("tracked_problems", [])
    view["pending_claims"] = _pending_claims_for_topic(topic)
    return view


def _pending_claims_for_topic(topic: str, *, limit: int = 100) -> list[dict]:
    """Provisional rows for board.snapshot — room queue not yet filed to SoT."""
    try:
        from clevertree_chat.claim_queue import list_pending, room_queue_only

        if not room_queue_only():
            return []
        topic_key = (topic or "").strip().lstrip("#")
        out: list[dict] = []
        for claim in list_pending(limit=limit * 2):
            ct = str(claim.get("topic") or "").strip().lstrip("#")
            if ct != topic_key:
                continue
            out.append(
                {
                    "id": claim.get("id"),
                    "body": claim.get("body") or "",
                    "nick": claim.get("nick") or "",
                    "visitor": claim.get("visitor") or "",
                    "source": claim.get("source") or "",
                    "enqueued_at": claim.get("enqueued_at") or "",
                    "inbox_refs": claim.get("inbox_refs") or [],
                    "status": "pending",
                    "coach": "Pending batch review",
                }
            )
            if len(out) >= limit:
                break
        return out
    except Exception:
        return []


def _apply_room_chrome(topic: str, view: dict, *, fallback_title: str) -> None:
    """SI rail chrome from IRC TOPIC + pin METADATA (via irc_chrome cache)."""
    from clevertree_chat.irc_client import channel_for_topic

    try:
        from clevertree_chat import irc_chrome

        chrome = irc_chrome.snapshot_for_hello(topic)
    except Exception:
        chrome = {}
    topic_text = str(chrome.get("topic_text") or "").strip()
    pin = chrome.get("pin") if isinstance(chrome.get("pin"), dict) else None
    pin_body = str((pin or {}).get("body") or "").strip()
    try:
        ch = channel_for_topic("ct", topic)
    except Exception:
        ch = f"#{topic}" if topic else "#web"
    # Title = IRC TOPIC (fallback only when TOPIC not yet known).
    title = topic_text or (fallback_title or "").strip()
    if not title or title == (topic or "").strip():
        title = "Public IRC room" if (topic or "").strip() in {"", "web"} else title or ch
    # Subtitle = pinned PRIVMSG body, else #channel.
    subtitle = pin_body or ch
    view["title"] = title
    view["subtitle"] = subtitle
    view["topic_text"] = topic_text
    view["pin"] = pin
    view["channel"] = chrome.get("channel") or ch


def _idempotency_path() -> Path:
    env = (os.environ.get("CLEVERTREE_LIVE_ROOT") or "").strip()
    root = Path(env) if env else (ROOT / "var" / "clevertree-live")
    root.mkdir(parents=True, exist_ok=True)
    return root / "submit-idempotency.json"


def _load_idempotency() -> dict:
    path = _idempotency_path()
    if not path.is_file():
        return {}
    try:
        import json

        data = json.loads(path.read_text(encoding="utf-8") or "{}")
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_idempotency(data: dict) -> None:
    import json

    path = _idempotency_path()
    keys = list(data.keys())
    if len(keys) > 2000:
        for old in keys[: len(keys) - 2000]:
            data.pop(old, None)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def dispatch(
    payload: dict, query: dict, cookie: str = "", headers: dict | None = None
) -> tuple[int, dict]:
    action = payload.get("action") or query.get("action") or "view"
    visitor = str(payload.get("visitor") or query.get("visitor") or "")
    topic = str(payload.get("topic") or query.get("topic") or "").strip()

    if action == "identify":
        return 200, identify(visitor)
    if action == "resolve":
        return 200, resolve_page(
            url=str(payload.get("url") or query.get("url") or ""),
            normalized=str(payload.get("normalized") or query.get("normalized") or ""),
            visitor=visitor,
            page_scope=str(payload.get("page_scope") or query.get("page_scope") or ""),
        )
    if action == "topics":
        return 200, {
            "topics": list(STARTER_TOPICS) + list(REVIEW_TOPICS),
        }
    if action in {"channels", "list_channels"}:
        return 200, {"channels": list_known_channels()}
    if action in {"search_channels", "channel_search"}:
        q = str(payload.get("q") or query.get("q") or "").strip()
        return 200, {"channels": search_known_channels(q), "q": q}
    if action in {"search_irc", "irc_search"}:
        from clevertree_chat import visitor_irc

        kind = str(payload.get("kind") or query.get("kind") or "channels").strip()
        q = str(payload.get("q") or query.get("q") or "").strip()
        nick = str(payload.get("nick") or payload.get("name") or "").strip()
        try:
            result = visitor_irc.search_irc(
                kind=kind, q=q, visitor_id=visitor, nick=nick
            )
            return 200, result
        except Exception as exc:
            return 500, {"ok": False, "error": str(exc)[:200]}
    if action == "channel_info":
        info = channel_info(str(payload.get("channel") or query.get("channel") or ""))
        if info is None:
            return 404, {"error": "unknown channel"}
        return 200, info

    if action == "provider_traces":
        from clevertree_chat import context_profile, provider_trace

        topic_q = str(payload.get("topic") or query.get("topic") or topic or "").strip()
        if not topic_q:
            return 400, {"ok": False, "error": "topic_required"}
        privacy = context_profile.privacy_for_topic(topic_q)
        limit = int(payload.get("limit") or query.get("limit") or 20)
        if privacy.get("private"):
            return 200, {
                "ok": True,
                "topic": topic_q.lstrip("#").lower(),
                "privacy": privacy,
                "traces": [],
                "redacted": True,
            }
        rows = provider_trace.list_for_topic(topic_q, limit=limit, include_bodies=True)
        return 200, {
            "ok": True,
            "topic": topic_q.lstrip("#").lower(),
            "privacy": privacy,
            "traces": [provider_trace.summary_for_list(r) for r in rows],
        }

    if action == "provider_trace":
        from clevertree_chat import context_profile, provider_trace

        tid = str(payload.get("id") or query.get("id") or "").strip()
        if not tid:
            return 400, {"ok": False, "error": "id_required"}
        row = provider_trace.get(tid)
        if row is None:
            return 404, {"ok": False, "error": "not_found"}
        privacy = context_profile.privacy_for_topic(str(row.get("topic") or ""))
        if privacy.get("private"):
            return 200, {
                "ok": True,
                "privacy": privacy,
                "trace": {
                    "id": row.get("id"),
                    "ts": row.get("ts"),
                    "kind": row.get("kind"),
                    "topic": row.get("topic"),
                    "redacted": True,
                },
                "redacted": True,
            }
        return 200, {"ok": True, "privacy": privacy, "trace": row}

    if action == "preview_context":
        from clevertree_chat import context_profile

        kind = str(payload.get("kind") or "").strip().lower()
        topic_q = str(payload.get("topic") or topic or "").strip()
        if not topic_q:
            return 400, {"ok": False, "error": "topic_required"}
        privacy = context_profile.privacy_for_topic(topic_q)
        if privacy.get("private"):
            return 200, {
                "ok": True,
                "privacy": privacy,
                "redacted": True,
                "messages": [],
                "recipe": {},
            }
        if kind == "investigate":
            from clevertree_chat import investigate

            messages, recipe = investigate.assemble_context(
                topic_q.lstrip("#").lower(),
                str(payload.get("focus") or ""),
            )
            return 200, {
                "ok": True,
                "kind": kind,
                "topic": topic_q.lstrip("#").lower(),
                "privacy": privacy,
                "messages": messages,
                "recipe": recipe,
                "profile": context_profile.resolve("investigate", topic_q),
            }
        if kind == "translate":
            from clevertree_chat import history_db, translate

            target_lang = str(payload.get("target_lang") or payload.get("lang") or "en")
            raw_ids = payload.get("message_ids") or payload.get("ids") or []
            rows: list = []
            if isinstance(raw_ids, list) and raw_ids:
                for mid in raw_ids[:8]:
                    got = history_db.get_message(str(mid))
                    if got:
                        rows.append(got)
            if not rows:
                # Synthetic preview rows so builders still show channel context.
                sample = str(payload.get("sample_text") or "Hello from the room.")
                rows = [
                    {
                        "id": "preview-1",
                        "nick": "preview",
                        "body": sample,
                    }
                ]
            messages, recipe = translate.assemble_context(
                topic_q.lstrip("#").lower(),
                target_lang,
                rows,
            )
            return 200, {
                "ok": True,
                "kind": kind,
                "topic": topic_q.lstrip("#").lower(),
                "privacy": privacy,
                "messages": messages,
                "recipe": recipe,
                "profile": context_profile.resolve("translate", topic_q),
            }
        return 400, {
            "ok": False,
            "error": "kind_must_be_investigate_or_translate",
        }
    if action in {"replay", "advance", "play"}:
        return 400, {"error": "scripted demo actions removed; use live submit"}

    if not topic:
        topic = STARTER_TOPICS[0]

    service = open_service()
    page = page_for_topic(topic)
    session = _session(cookie, visitor)

    if action == "preview":
        with _lock:
            result = service.preview_for_page(page, topic, str(payload.get("body") or ""))
        return 200, result

    if action == "submit":
        # Direct messages — no claim queue / SoT; IRC PM via visitor session.
        try:
            from clevertree_chat import visitor_irc

            dm_peer = visitor_irc.nick_from_dm_topic(topic)
            if dm_peer:
                raw_dm = str(
                    payload.get("body") or payload.get("text") or ""
                ).strip()
                if not raw_dm:
                    return 400, {"ok": False, "error": "empty"}
                nick_dm = str(payload.get("name") or "").strip() or "Visitor"
                if visitor and nick_dm:
                    from clevertree_chat.nick_claims import (
                        is_administrator_display_nick,
                    )

                    visitor_irc.ensure_for_claim(
                        visitor,
                        nick_dm,
                        locked=is_administrator_display_nick(nick_dm),
                    )
                result = {
                    "ok": True,
                    "dm": True,
                    "peer": dm_peer,
                    "queued": False,
                    "comment_id": "",
                    "id": "",
                    "body": raw_dm,
                    "starting": "dm",
                    "placed": False,
                    "view": {"topic": topic, "dm": True, "peer": dm_peer},
                }
                # Fan-out (IRC PM + private log) is done by chat_host HTTP/WS
                # after dispatch — pass nick via payload name/nick.
                return 200, result
        except Exception:
            pass
        # Manual !question / !investigate — read-only Q&A; never a debate claim.
        raw_body = str(payload.get("body") or payload.get("text") or "").strip()
        try:
            from clevertree_chat import question
            from clevertree_chat.channel_asr import default_channel_reply

            focus = question.parse_command(raw_body)
            if focus is not None:
                nick = str(payload.get("name") or "").strip()
                if not live_ai_enabled() or not question.enabled():
                    msg = (
                        "SI: host AI backends are paused (MCP-only curation). "
                        "Use Cursor/Grok MCP get_decide_context."
                    )
                    return 200, {
                        "ok": False,
                        "question": True,
                        "investigate": True,
                        "queued": False,
                        "reason": "live_ai_disabled",
                        "message": msg,
                        "view": view_topic(
                            topic,
                            visitor,
                            str(query.get("subtopic") or payload.get("subtopic") or ""),
                        ),
                    }
                cmd = (
                    "investigate"
                    if raw_body.lower().startswith("!investigate")
                    else "question"
                )
                try:
                    from clevertree_chat import irc_log_cache

                    irc_log_cache.append_line(
                        topic,
                        body=raw_body,
                        visitor=visitor,
                        source="web",
                        nick=nick,
                    )
                except Exception:
                    pass
                inv = question.request_question(
                    topic,
                    focus=focus,
                    nick=nick,
                    visitor=visitor,
                    source="web",
                    command=cmd,
                    reply=default_channel_reply,
                )
                if inv.get("ok") and not inv.get("deferred"):
                    try:
                        drain_question_jobs(limit=1)
                    except Exception:
                        pass
                return 200, {
                    "ok": True,
                    "question": True,
                    "investigate": True,
                    "queued": bool(inv.get("ok")),
                    "deferred": bool(inv.get("deferred")),
                    "reason": inv.get("reason") or "",
                    "message": inv.get("message") or "",
                    "job_id": inv.get("job_id"),
                    "view": view_topic(
                        topic,
                        visitor,
                        str(query.get("subtopic") or payload.get("subtopic") or ""),
                    ),
                }
        except Exception:
            pass
        chosen = payload.get("chosen")
        if chosen is not None:
            chosen = str(chosen).strip() or None
        hdrs = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        raw_idem = (hdrs.get("idempotency-key") or "").strip() or str(
            payload.get("client_post_id") or ""
        ).strip()
        idem = raw_idem[:128] if raw_idem else ""
        if idem:
            with _lock:
                prior = _load_idempotency().get(idem)
            if isinstance(prior, dict) and prior.get("topic") == topic:
                # Rebuild a fresh view for the same logical post; do not re-file.
                view = view_topic(
                    topic,
                    visitor,
                    str(query.get("subtopic") or payload.get("subtopic") or ""),
                )
                replay = {
                    **{k: v for k, v in prior.items() if k != "view"},
                    "view": view,
                    "idempotent_replay": True,
                }
                return 200, replay
        body_text = str(payload.get("body") or payload.get("text") or "")
        from clevertree_chat.claim_queue import enqueue_claim, room_queue_only

        if room_queue_only():
            # Room = claim queue: IRC/WS + ephemeral claim JSON only — no SoT commit.
            from clevertree_chat.channel_media import extract_inbox_refs

            inbox_refs = extract_inbox_refs(body_text)
            extra_refs = payload.get("inbox_refs")
            if isinstance(extra_refs, list):
                for ref in extra_refs:
                    s = str(ref or "").strip()
                    if s and s not in inbox_refs:
                        inbox_refs.append(s)
            claim = enqueue_claim(
                topic=topic,
                page=page,
                body=body_text,
                visitor=visitor,
                source=str(payload.get("source") or "web"),
                nick=str(payload.get("name") or "").strip(),
                chosen=chosen,
                inbox_refs=inbox_refs,
                client_post_id=idem,
            )
            with _lock:
                view = view_topic(
                    topic,
                    visitor,
                    str(query.get("subtopic") or payload.get("subtopic") or ""),
                )
                result = {
                    "ok": True,
                    "queued": True,
                    "room_queue": True,
                    "comment_id": claim["id"],
                    "id": claim["id"],
                    "starting": "uncategorized",
                    "placed": False,
                    "body": body_text,
                    "view": view,
                }
                _note_provisional_association(service, topic)
                if idem:
                    slim = {k: v for k, v in result.items() if k != "view"}
                    slim["topic"] = topic
                    slim["body"] = body_text
                    store = _load_idempotency()
                    store[idem] = slim
                    _save_idempotency(store)
            return 200, result

        with _lock:
            result = service.submit_for_page(
                page,
                visitor,
                topic,
                body_text,
                chosen=chosen,
                name=payload.get("name"),
                session=session,
            )
            _note_provisional_association(service, topic)
            if idem:
                slim = {
                    k: v
                    for k, v in result.items()
                    if k != "view"
                }
                slim["topic"] = topic
                slim["body"] = body_text
                store = _load_idempotency()
                store[idem] = slim
                _save_idempotency(store)
        _persist()
        _kick_drain()
        return 200, result

    if action == "drain":
        with _lock:
            result = service.drain_for_page(page, topic, visitor)
        _persist()
        return 200, result

    if action == "vote":
        with _lock:
            result = service.vote(
                visitor,
                topic=topic,
                level=str(payload.get("level") or ""),
                key=payload.get("key"),
                comment=payload.get("comment"),
                session=session,
            )
        # vote uses hardcoded PAGE in service — patch via vote_for_page below if needed
        _persist()
        return 200, result

    if action == "name":
        try:
            with _lock:
                result = service.set_name(
                    visitor, str(payload.get("name") or ""), topic, session=session
                )
            _persist()
            # Ensure Ergo NICK for this visitor (anonymous-but-trackable)
            try:
                from clevertree_chat import visitor_irc

                claimed = ""
                if isinstance(result, dict):
                    claimed = str(
                        (result.get("visitor") or {}).get("name")
                        or result.get("name")
                        or payload.get("name")
                        or ""
                    )
                if not claimed:
                    claimed = str(payload.get("name") or "")
                if claimed and visitor:
                    irc_info = visitor_irc.ensure_for_claim(
                        visitor,
                        claimed,
                        locked=bool(
                            isinstance(result, dict) and result.get("locked")
                        ),
                    )
                    if isinstance(result, dict):
                        result = dict(result)
                        result["irc"] = irc_info
            except Exception:
                pass
            return 200, result
        except PermissionError as exc:
            if str(exc) == "nick_taken":
                return 409, {"error": "nick_taken", "ok": False}
            return 403, {"error": str(exc), "ok": False}
        except ValueError as exc:
            return 400, {"error": str(exc), "ok": False}

    if action == "passkey":
        op = str(payload.get("op") or "options").strip().lower()
        if op == "register":
            if service.auth is None:
                return 503, {"error": "auth_unavailable"}
            try:
                with _lock:
                    result = service.register_passkey(
                        visitor,
                        str(payload.get("credential_id") or ""),
                        str(payload.get("public_key") or ""),
                        payload.get("email"),
                    )
            except ValueError as exc:
                return 400, {"error": str(exc), "ok": False}
            except RuntimeError as exc:
                return 503, {"error": str(exc), "ok": False}
            # Lock current nick claim when passkey is registered
            try:
                from clevertree_chat.nick_claims import load_claim, write_claim

                name = ""
                if isinstance(result, dict) and result.get("session"):
                    pass
                viewish = service.view(topic, visitor=visitor) if topic else {}
                name = str((viewish.get("visitor") or {}).get("name") or payload.get("name") or "")
                if name:
                    prior = load_claim(name)
                    if prior and str(prior.get("visitor") or "") == visitor:
                        write_claim(
                            name,
                            visitor=visitor,
                            locked=True,
                            passphrase_hash=str(prior.get("passphrase_hash") or ""),
                        )
            except Exception:
                pass
            _persist()
            session_obj = result.get("session") if isinstance(result, dict) else None
            out = {"saved": True, "ok": True}
            if session_obj is not None and hasattr(session_obj, "header"):
                out["session_cookie"] = session_obj.header()
                out["session_token"] = session_obj.token
            return 200, out
        if op in {"login", "authenticate"}:
            cred = str(payload.get("credential_id") or "").strip()
            if not cred:
                return 400, {"error": "credential_id_required"}
            if service.auth is None:
                return 503, {"error": "auth_unavailable"}
            try:
                session_obj = service.auth.begin_session(cred)
            except Exception as exc:
                return 400, {"error": str(exc)}
            return 200, {
                "ok": True,
                "visitor": session_obj.uuid,
                "session_cookie": session_obj.header(),
                "session_token": session_obj.token,
            }
        if service.auth is None:
            return 503, {"error": "auth_unavailable"}
        return 200, service.passkey_options(visitor)

    if action == "nick_passphrase":
        from clevertree_chat import nick_claims

        nick = str(payload.get("name") or payload.get("nick") or "").strip()
        passphrase = str(payload.get("passphrase") or "")
        try:
            with _lock:
                claim = nick_claims.set_passphrase(nick, visitor, passphrase)
                # Admin nick cannot soft-claim via set_name — bind display directly
                if nick_claims.is_administrator_display_nick(claim["nick"]):
                    service.debate.set_name(visitor, claim["nick"], session=session)
                else:
                    service.set_name(visitor, claim["nick"], topic, session=session)
            _persist()
            irc_info: dict = {}
            try:
                from clevertree_chat import visitor_irc

                irc_info = visitor_irc.ensure_for_claim(
                    visitor, claim["nick"], locked=True
                )
            except Exception:
                irc_info = {}
            return 200, {"ok": True, "claim": claim, "irc": irc_info}
        except nick_claims.NickTakenError:
            return 409, {"error": "nick_taken", "ok": False}
        except PermissionError as exc:
            return 403, {"error": str(exc), "ok": False}
        except ValueError as exc:
            return 400, {"error": str(exc), "ok": False}

    if action == "nick_reclaim":
        from clevertree_chat import nick_claims

        nick = str(payload.get("name") or payload.get("nick") or "").strip()
        passphrase = str(payload.get("passphrase") or "")
        try:
            with _lock:
                claim = nick_claims.reclaim_with_passphrase(nick, visitor, passphrase)
                service.debate.set_name(visitor, claim["nick"], session=session)
            _persist()
            irc_info: dict = {}
            try:
                from clevertree_chat import visitor_irc

                irc_info = visitor_irc.ensure_for_claim(
                    visitor, claim["nick"], locked=True
                )
            except Exception:
                irc_info = {}
            body: dict = {
                "ok": True,
                "claim": claim,
                "nick": claim["nick"],
                "irc": irc_info,
            }
            body.update(_mcp_browser_token_fields(claim["nick"]))
            return 200, body
        except nick_claims.NickTakenError:
            return 409, {"error": "nick_taken", "ok": False}
        except PermissionError as exc:
            return 403, {"error": str(exc), "ok": False}
        except ValueError as exc:
            return 400, {"error": str(exc), "ok": False}

    if action == "nick_unlock_session":
        # Device remember: WebAuthn session cookie proves the visitor; no passphrase.
        from clevertree_chat import nick_claims

        nick = str(payload.get("name") or payload.get("nick") or "").strip()
        if service.auth is None:
            return 503, {"error": "auth_unavailable", "ok": False}
        if session is None or not service.auth.session_matches(session):
            return 401, {"error": "session_required", "ok": False}
        try:
            with _lock:
                claim = nick_claims.unlock_bound_claim(nick, visitor)
                service.debate.set_name(visitor, claim["nick"], session=session)
            _persist()
            irc_info: dict = {}
            try:
                from clevertree_chat import visitor_irc

                irc_info = visitor_irc.ensure_for_claim(
                    visitor, claim["nick"], locked=True
                )
            except Exception:
                irc_info = {}
            body = {
                "ok": True,
                "claim": claim,
                "nick": claim["nick"],
                "irc": irc_info,
                "via": "session",
            }
            body.update(_mcp_browser_token_fields(claim["nick"]))
            return 200, body
        except nick_claims.NickTakenError:
            return 409, {"error": "nick_taken", "ok": False}
        except PermissionError as exc:
            return 403, {"error": str(exc), "ok": False}
        except ValueError as exc:
            return 400, {"error": str(exc), "ok": False}

    if action == "mcp_session_refresh":
        # Silent remint when already unlocked as administrator (no new UI).
        from clevertree_chat import nick_claims

        nick = str(payload.get("name") or payload.get("nick") or "").strip()
        if not nick_claims.is_administrator_display_nick(nick):
            return 403, {"error": "admin_required", "ok": False}
        claim = nick_claims.load_claim(nick)
        if not claim or not claim.get("locked"):
            return 403, {"error": "unlock_required", "ok": False}
        if str(claim.get("visitor") or "") != str(visitor or ""):
            return 403, {"error": "unlock_required", "ok": False}
        fields = _mcp_browser_token_fields(str(claim.get("nick") or nick))
        if not fields.get("mcp_access_token"):
            return 403, {"error": "admin_required", "ok": False}
        return 200, {"ok": True, "nick": claim.get("nick") or nick, **fields}

    if action == "mcp_auth_codes":
        # Fleet-equivalent auth banner for unlocked admin in the room UI.
        # Never expose /api/mcp-auth/fleet (fleet secret) to browsers.
        from clevertree_chat import mcp_auth, nick_claims

        nick = str(payload.get("name") or payload.get("nick") or "").strip()
        if not nick_claims.is_administrator_display_nick(nick):
            return 403, {"ok": False, "error": "admin_required"}
        claim = nick_claims.load_claim(nick)
        if not claim or not claim.get("locked"):
            return 403, {"ok": False, "error": "unlock_required"}
        if str(claim.get("visitor") or "") != str(visitor or ""):
            return 403, {"ok": False, "error": "unlock_required"}
        snap = mcp_auth.room_auth_codes_snapshot()
        return 200, {
            "ok": True,
            "nick": claim.get("nick") or nick,
            "challenges": snap.get("challenges") or [],
            "ts": snap.get("ts"),
        }

    if action == "nick_change_passphrase":
        from clevertree_chat import nick_claims

        nick = str(payload.get("name") or payload.get("nick") or "").strip()
        current = str(
            payload.get("current_passphrase")
            or payload.get("passphrase")
            or payload.get("current")
            or ""
        )
        new = str(
            payload.get("new_passphrase")
            or payload.get("new")
            or payload.get("passphrase_new")
            or ""
        )
        try:
            is_admin = nick_claims.is_administrator_display_nick(nick)
            # Pre-check current passphrase (and length) before any NickServ mutate.
            with _lock:
                nick_claims.validate_passphrase_change(nick, current, new)
            if is_admin:
                try:
                    from clevertree_chat import visitor_irc

                    sess = visitor_irc.ensure_session(visitor, nick)
                    if sess:
                        sess.nickserv_set_password(current, new)
                except Exception as exc:
                    return 502, {
                        "ok": False,
                        "error": "nickserv_password_change_failed",
                        "detail": str(exc)[:200],
                    }
            with _lock:
                claim = nick_claims.change_passphrase(
                    nick, visitor, current, new
                )
                if is_admin:
                    service.debate.set_name(visitor, claim["nick"], session=session)
                else:
                    service.set_name(
                        visitor, claim["nick"], topic, session=session
                    )
            _persist()
            irc_info: dict = {}
            try:
                from clevertree_chat import visitor_irc

                irc_info = visitor_irc.ensure_for_claim(
                    visitor, claim["nick"], locked=True
                )
            except Exception:
                irc_info = {}
            return 200, {
                "ok": True,
                "claim": claim,
                "nick": claim["nick"],
                "irc": irc_info,
            }
        except nick_claims.NickTakenError:
            return 409, {"error": "nick_taken", "ok": False}
        except PermissionError as exc:
            return 403, {"error": str(exc), "ok": False}
        except ValueError as exc:
            return 400, {"error": str(exc), "ok": False}

    if action == "chat_history":
        from clevertree_chat import irc_log_cache
        from clevertree_chat import visitor_irc

        limit = payload.get("limit") or query.get("limit")
        lang = str(
            payload.get("target_lang")
            or payload.get("lang")
            or query.get("target_lang")
            or query.get("lang")
            or ""
        )
        try:
            lim = int(limit) if limit is not None else None
        except (TypeError, ValueError):
            lim = None
        hist_topic = (
            visitor_irc.resolve_topic(topic, visitor)
            if visitor_irc.is_dm_topic(topic)
            else topic
        )
        return 200, {
            "topic": topic,
            "chat_history": irc_log_cache.recent(
                hist_topic, limit=lim, target_lang=lang
            ),
        }

    if action == "translate_lines":
        from clevertree_chat import translate

        hdrs_ip = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        client_ip = (hdrs_ip.get("x-client-ip") or "").strip()
        raw_ids = payload.get("message_ids")
        if raw_ids is None:
            raw_q = str(query.get("message_ids") or "").strip()
            raw_ids = [s.strip() for s in raw_q.split(",") if s.strip()] if raw_q else []
        if not isinstance(raw_ids, list):
            return 400, {"ok": False, "error": "message_ids_must_be_list"}
        target_lang = str(
            payload.get("target_lang")
            or payload.get("lang")
            or query.get("target_lang")
            or query.get("lang")
            or ""
        )
        raw_topic = str(payload.get("topic") or query.get("topic") or "").strip()
        if not raw_topic:
            ch = str(payload.get("channel") or query.get("channel") or "").strip()
            raw_topic = ch.lstrip("#") if ch else topic
        res = translate.request_translations(
            raw_topic,
            message_ids=raw_ids,
            target_lang=target_lang,
            client_ip=client_ip,
        )
        if not res.get("ok"):
            err = str(res.get("error") or "translate_failed")
            code = 429 if err == "rate_limited" else 503 if err == "translation_disabled" else 400
            return code, res
        return 200, res

    if action == "translate_status":
        from clevertree_chat import translate

        raw_ids = payload.get("message_ids")
        if raw_ids is None:
            raw_q = str(query.get("message_ids") or "").strip()
            raw_ids = [s.strip() for s in raw_q.split(",") if s.strip()] if raw_q else []
        if not isinstance(raw_ids, list):
            return 400, {"ok": False, "error": "message_ids_must_be_list"}
        target_lang = str(
            payload.get("target_lang")
            or payload.get("lang")
            or query.get("target_lang")
            or query.get("lang")
            or ""
        )
        try:
            res = translate.translation_status(
                message_ids=raw_ids,
                target_lang=target_lang,
            )
        except ValueError as exc:
            return 400, {"ok": False, "error": str(exc)}
        return 200, res

    if action == "translation_feedback":
        from clevertree_chat import translate

        hdrs_ip = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        client_ip = (hdrs_ip.get("x-client-ip") or "").strip()
        message_id = str(payload.get("message_id") or query.get("message_id") or "").strip()
        target_lang = str(
            payload.get("target_lang")
            or payload.get("lang")
            or query.get("target_lang")
            or query.get("lang")
            or ""
        )
        try:
            vote = int(payload.get("vote") if payload.get("vote") is not None else query.get("vote"))
        except (TypeError, ValueError) as exc:
            raise ValueError("vote_must_be_1_or_neg1_or_0") from exc
        raw_topic = str(payload.get("topic") or query.get("topic") or "").strip()
        if not raw_topic:
            ch = str(payload.get("channel") or query.get("channel") or "").strip()
            raw_topic = ch.lstrip("#") if ch else ""
        res = translate.submit_feedback(
            topic=raw_topic,
            message_id=message_id,
            target_lang=target_lang,
            vote=vote,
            visitor=visitor,
            client_ip=client_ip,
        )
        if not res.get("ok"):
            err = str(res.get("error") or "feedback_failed")
            code = 429 if err == "feedback_limit_reached" else 404 if err == "translation_not_found" else 400
            return code, res
        return 200, res

    if action == "drain_translations":
        from clevertree_chat import translate

        results = translate.drain_pending(max_batches=int(payload.get("limit") or 4))
        return 200, {"results": results, "count": len(results)}

    if action in {"irc_chrome", "channel_chrome"}:
        from clevertree_chat import irc_chrome

        return 200, {"ok": True, "topic": topic, **irc_chrome.snapshot_for_hello(topic)}

    if action in {"set_topic", "irc_set_topic"}:
        from clevertree_chat import irc_chrome

        return 200, irc_chrome.privileged_set_topic(
            topic,
            str(payload.get("topic_text") or payload.get("text") or ""),
            actor={
                "visitor": str(payload.get("visitor") or ""),
                "nick": str(payload.get("nick") or ""),
                "token": str(payload.get("ops_token") or payload.get("token") or ""),
            },
        )

    if action in {"set_pin", "irc_set_pin"}:
        from clevertree_chat import irc_chrome

        return 200, irc_chrome.privileged_set_pin(
            topic,
            str(payload.get("msgid") or ""),
            body=str(payload.get("body") or ""),
            actor={
                "visitor": str(payload.get("visitor") or ""),
                "nick": str(payload.get("nick") or ""),
                "token": str(payload.get("ops_token") or payload.get("token") or ""),
            },
        )

    if action == "drain_irc_logs":
        results = drain_irc_log_jobs(limit=int(payload.get("limit") or 20))
        return 200, {"results": results, "count": len(results)}

    if action == "drain_claims":
        results = drain_claim_jobs(
            limit=int(payload.get("limit") or 20),
            mode=str(payload.get("mode") or "heuristic"),
        )
        return 200, {"results": results, "count": len(results)}

    if action == "drain_channel_asr":
        results = drain_channel_asr_jobs(limit=int(payload.get("limit") or 5))
        return 200, {"results": results, "count": len(results)}

    if action == "drain_channel_media_review":
        results = drain_channel_media_review_jobs(limit=int(payload.get("limit") or 5))
        return 200, {"results": results, "count": len(results)}

    if action == "media_review_status":
        from clevertree_chat import channel_media_review

        url = str(payload.get("url") or query.get("url") or "")
        sha = str(payload.get("sha") or query.get("sha") or "")
        if not url and not sha:
            return 400, {"error": "url_or_sha_required"}
        if sha:
            stored = channel_media_review.read_review(sha)
            return 200, {"sha": sha, "review": stored}
        status = channel_media_review.get_review_status(url, sha=sha)
        return 200, {
            "url": url,
            "sha": channel_media_review.sha_for_url(url, sha),
            "status": status,
            "review": channel_media_review.read_review(
                channel_media_review.sha_for_url(url, sha)
            ),
        }

    if action in {"drain_investigate", "drain_question"}:
        results = drain_question_jobs(limit=int(payload.get("limit") or 3))
        return 200, {"results": results, "count": len(results)}

    if action in {"mcp_tools", "mcp_list"}:
        from clevertree_chat import mcp_curation

        return 200, {
            "name": "clevertree-curation",
            "tools": mcp_curation.tool_schemas(),
            "auth_model": "public_read_authenticated_write",
        }

    if action == "mcp_call":
        from clevertree_chat import mcp_curation

        tool = str(payload.get("tool") or payload.get("name") or "").strip()
        arguments = payload.get("arguments") or payload.get("args") or {}
        if not isinstance(arguments, dict):
            arguments = {}
        auth = ""
        if isinstance(headers, dict):
            auth = str(headers.get("Authorization") or "")
        auth = auth or str(payload.get("authorization") or "")
        result = mcp_curation.call_tool(
            tool,
            arguments,
            authorization=auth,
            subject=str(payload.get("subject") or "") or None,
        )
        code = 200
        err = str(result.get("error") or "")
        if err.startswith("authentication"):
            code = 401
        elif err.startswith("admin") or err in {"repo_not_allowed", "write_denied"}:
            code = 403
        return code, result

    if action == "drain_governor":
        from clevertree_chat import governor

        force = bool(payload.get("force"))
        return 200, governor.drain_governor(force=force)

    if action == "quota_status":
        from clevertree_chat import quota

        return 200, quota.status()

    if action == "provider_status":
        from clevertree_chat.providers import provider_status

        return 200, provider_status()

    if action == "text_complete":
        # Ops probe — disabled while MCP-only curation (CLEVERTREE_LIVE_AI=0).
        if not live_ai_enabled():
            return 503, {
                "ok": False,
                "error": "live_ai_disabled",
                "hint": "Curation is MCP-only (Cursor/Grok). Set CLEVERTREE_LIVE_AI=1 to re-enable host providers.",
            }
        from clevertree_chat.providers import ProviderError, complete_text

        messages = payload.get("messages")
        if not isinstance(messages, list) or not messages:
            prompt = str(payload.get("prompt") or payload.get("body") or "").strip()
            if not prompt:
                return 400, {"ok": False, "error": "messages_or_prompt_required"}
            messages = [{"role": "user", "content": prompt}]
        try:
            result = complete_text(
                [{"role": str(m.get("role") or "user"), "content": str(m.get("content") or "")} for m in messages if isinstance(m, dict)],
                temperature=float(payload.get("temperature") or 0.2),
                max_tokens=int(payload.get("max_tokens") or 1024),
                response_json=bool(payload.get("response_json")),
            )
        except ProviderError as exc:
            return 502, {
                "ok": False,
                "error": str(exc),
                "provider": exc.provider,
                "status": exc.status,
            }
        return 200, {
            "ok": True,
            "text": result.text,
            "provider": result.provider,
            "model": result.model,
            "failover": result.failover,
        }

    view = view_topic(
        topic, visitor, str(query.get("subtopic") or payload.get("subtopic") or "")
    )
    return 200, view


def _session(header: str, visitor: str):
    if not header or not visitor:
        return None
    token = ""
    for part in header.split(";"):
        name, _, value = part.strip().partition("=")
        if name == "clevertree_session":
            token = value
    if not token:
        return None
    return Session(token=token, uuid=visitor, http_only=True)


def _note_provisional_association(service: DebateService, topic: str) -> None:
    """On first words for a URL room, record provisional page id in associations.json.

    Batch later merges/links. Resolve/view never write this — only submit does.
    """
    meta = _pages.get(topic) or {}
    norm = str(meta.get("normalized") or "").strip()
    if not norm or not str(topic).startswith("u-"):
        return
    try:
        root = service.debate.repo.path
        graph = load_graph(root)
        row = ensure_page(graph, norm, kind="topic")
        row["topic"] = topic
        if meta.get("url"):
            row["url"] = meta["url"]
        before = (root / ASSOCIATIONS_FILE).read_text() if (root / ASSOCIATIONS_FILE).is_file() else ""
        after = dump_graph(graph)
        if after == before:
            return
        service.debate.repo.commit_changes(
            {ASSOCIATIONS_FILE: after},
            [],
            "note provisional url page",
            SERVICE_ID,
        )
    except Exception:
        # Association graph is best-effort; submit already succeeded.
        pass


def run_drain_once() -> dict | None:
    service = open_service()
    with _lock:
        result = service.debate.drain()
        hooks = {}
        if result.commits:
            try:
                from clevertree_chat.batch_hooks import after_drain

                hooks = after_drain(service.debate)
            except Exception:
                hooks = {"error": "hooks_failed"}
            _persist()
        return {
            "hardware_should_shut_down": result.hardware_should_shut_down,
            "message": result.message,
            "commits": result.commits,
            "hooks": hooks,
        }


def _kick_drain() -> None:
    """Wake the background worker promptly after submit."""
    # Worker polls; a short sleep interval handles this. Optional nudge via event.
    pass


def start_drain_worker(interval_s: float = 2.0) -> None:
    global _drain_thread
    if _drain_thread and _drain_thread.is_alive():
        return
    _drain_stop.clear()

    def loop() -> None:
        last_topics: set[str] = set()
        ticks = 0
        while not _drain_stop.is_set():
            try:
                service = open_service()
                ticks += 1
                # Non-provider: IRC log rotate / optional transcript accept
                try:
                    from clevertree_chat import irc_log_cache

                    irc_log_cache.rotate_if_needed()
                    if ticks % 15 == 0:  # ~30s at 2s interval
                        drain_irc_log_jobs(limit=10)
                except Exception:
                    pass

                # Alert journal digest — runs even when CLEVERTREE_LIVE_AI=0
                try:
                    from clevertree_chat import alerts_journal

                    # Interval enforced inside digest_tick via alerts.md rules
                    if ticks % 5 == 0:  # ~10s poll; digest_interval_s gates append
                        alerts_journal.digest_tick()
                except Exception:
                    pass

                live_ai = live_ai_enabled()
                if live_ai and auto_drain_claims_enabled():
                    dirty = _dirty_topics(service)
                    if dirty:
                        with _lock:
                            drained = service.debate.drain()
                        if drained.commits:
                            try:
                                from clevertree_chat.batch_hooks import after_drain

                                after_drain(service.debate, topics=list(dirty))
                            except Exception:
                                pass
                            _persist()
                            notice = drained.message or "Organized."
                            for topic in dirty:
                                view = view_topic(topic)
                                HUB.broadcast(
                                    topic,
                                    {
                                        "type": "batch.notice",
                                        "topic": topic,
                                        "notice": notice,
                                        "view": view,
                                    },
                                )
                                HUB.broadcast(
                                    topic,
                                    {
                                        "type": "board.snapshot",
                                        "topic": topic,
                                        "view": view,
                                    },
                                )
                                last_topics.add(topic)
                    try:
                        if ticks % 12 == 0:  # ~24s
                            drain_claim_jobs(limit=10)
                    except Exception:
                        pass

                if live_ai:
                    # Provider-backed backlog drains (ASR / media / question) —
                    # off when MCP-only. No host governor SI ticks.
                    try:
                        from clevertree_chat import governor as gov

                        if gov.should_run_drain("asr"):
                            drain_channel_asr_jobs(limit=2)
                            gov.mark_drain_ran("asr")
                        if gov.should_run_drain("media_review"):
                            drain_channel_media_review_jobs(limit=1)
                            gov.mark_drain_ran("media_review")
                        if gov.should_run_drain("investigate") or gov.should_run_drain(
                            "question"
                        ):
                            drain_question_jobs(limit=1)
                            gov.mark_drain_ran("investigate")
                    except Exception:
                        pass
            except Exception:
                pass
            _drain_stop.wait(interval_s)

    _drain_thread = threading.Thread(target=loop, name="clevertree-drain", daemon=True)
    _drain_thread.start()
    # On-demand translate worker: CLEVERTREE_TRANSLATE=1, independent of LIVE_AI /
    # governor. MCP + room share the same SQLite queue.
    try:
        from clevertree_chat import translate

        if translate.enabled():
            translate.start_translate_worker()
    except Exception:
        pass


def stop_drain_worker() -> None:
    _drain_stop.set()
    try:
        from clevertree_chat import translate

        translate.stop_translate_worker()
    except Exception:
        pass


def _dirty_topics(service: DebateService) -> list[str]:
    """Topics with a dirty job.json under pages/*/."""
    root = service.debate.repo.path / "pages"
    found: list[str] = []
    if not root.is_dir():
        return found
    for page_dir in root.iterdir():
        if not page_dir.is_dir():
            continue
        job = page_dir / "job.json"
        if not job.is_file():
            continue
        try:
            import json

            data = json.loads(job.read_text())
            if str(data.get("status") or "") != "dirty":
                continue
            topics = data.get("topics") or []
            if topics:
                found.extend(str(t) for t in topics)
            else:
                topics_root = page_dir / "topics"
                if topics_root.is_dir():
                    found.extend(p.name for p in topics_root.iterdir() if p.is_dir())
        except Exception:
            topics_root = page_dir / "topics"
            if topics_root.is_dir():
                found.extend(p.name for p in topics_root.iterdir() if p.is_dir())
    return sorted(set(found))


_CHANNEL_META_KEYS = (
    "title",
    "path",
    "lang",
    "region",
    "collection_id",
    "si_markdown_path",
    "si_tickets_json",
    "si_default_poster",
)


# Region-repo fields that a channel inherits unless its own entry overrides them.
_REGION_SI_KEYS = ("si_markdown_path", "si_tickets_json", "si_default_poster", "si_detail")


def _load_channel_policy() -> dict:
    import json

    try:
        data = json.loads((ROOT / "fronts" / "room" / "channel-policy.json").read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def channel_info(channel: str, policy: dict | None = None) -> dict | None:
    """Channel → repo record (the channel is the SoT for which repo backs it).

    Returns the owning product repo, its hosts / site origin, per-channel SI
    paths, and — for regional MyProblem channels — the private tip repo
    (e.g. #il-general → myproblem-tickets-israel). None when unknown.
    """
    from clevertree_chat.irc_client import normalize_channel

    ch = normalize_channel(channel or "")
    if not ch:
        return None
    if policy is None:
        policy = _load_channel_policy()
    repos = policy.get("repos") if isinstance(policy, dict) else None
    if not isinstance(repos, dict):
        return None
    for repo_key, repo in repos.items():
        if not isinstance(repo, dict):
            continue
        channels = repo.get("channels")
        meta: dict = {}
        matched = False
        if isinstance(channels, dict):
            for key, row in channels.items():
                if isinstance(row, dict):
                    irc = normalize_channel(str(row.get("irc_channel") or f"#{key}"))
                    if irc == ch:
                        meta = row
                        matched = True
                        break
                elif isinstance(row, str) and normalize_channel(row) == ch:
                    matched = True
                    break
        elif isinstance(channels, list):
            matched = any(isinstance(c, str) and normalize_channel(c) == ch for c in channels)
        if not matched and normalize_channel(str(repo.get("default_channel") or "")) != ch:
            continue
        hosts = [str(h) for h in (repo.get("hosts") or []) if h]
        out: dict = {
            k: v
            for k, v in repo.items()
            if k not in {"channels", "tip_repos", "demo_allowlist", "notes"}
        }
        # Prefer an explicit site_origin (e.g. public-web → clevertree.chat),
        # else first non-old. host (skip Next/SSR mirrors). Empty hosts stay "".
        origin = str(repo.get("site_origin") or "").strip().rstrip("/")
        if not origin and hosts:
            tip = next((h for h in hosts if h and not h.lower().startswith("old.")), hosts[0])
            origin = f"https://{tip}"
        out.update(
            {
                "channel": ch,
                "repo": repo_key,
                "hosts": hosts,
                "site_origin": origin,
            }
        )
        # SI cascade (later wins): product repo -> region repo -> collection/channel.
        region = str(meta.get("region") or "")
        tip_repos = repo.get("tip_repos") if isinstance(repo.get("tip_repos"), dict) else {}
        tip = tip_repos.get(region) if region else None
        if isinstance(tip, dict):
            for key in _REGION_SI_KEYS:
                if tip.get(key):
                    out[key] = tip[key]
            out["tip_repo"] = dict(tip)
        for key in _CHANNEL_META_KEYS:
            if meta.get(key):
                out[key] = meta[key]
        if meta.get("title"):
            out["seed_topic"] = meta["title"]
        if meta:
            out["channel_meta"] = meta
        # Premium privacy stub — public mesh is always private:false unless
        # ops mark the topic in context-profiles or CLEVERTREE_PRIVATE_TOPICS.
        try:
            from clevertree_chat import context_profile

            slug = ch.lstrip("#").lower()
            out["privacy"] = context_profile.privacy_for_topic(slug)
        except Exception:
            out["privacy"] = {"private": False}
        return out
    return None


def list_known_channels() -> list[dict]:
    """Channel titles for the room switcher.

    Returns network_channels from channel-policy.json (fallback: #web,
    #ga-general, #il-general) plus any listed:true product repos. Site-only
    products (listed:false — Flashback, PT, SongWalker, SNESology) and live
    log directories are omitted; the client picker never adds API rows as new
    channels, so this list is title fill only.
    """
    import json

    from clevertree_chat.irc_client import PUBLIC_WEB_CHANNEL

    titles = {
        "#web": "Clevertree Chat",
        "#ga-general": "MyProblem Georgia",
        "#il-general": "MyProblem Israel",
        "#ga-savannah-cat-rescue": "Savannah Cat Rescue",
        "#pt": "Paradigm Threat",
        "#flashback": "Flashback Repository",
        "#songwalker": "SongWalker",
        "#snesology": "SNESology",
        "#staff": "Staff",
        "#alerts": "Alerts",
    }
    by_ch: dict[str, dict] = {}

    def add(channel: str, *, topic: str = "", title: str = "", source: str = "") -> None:
        ch = (channel or "").strip()
        if not ch:
            return
        if not ch.startswith("#"):
            ch = "#" + ch
        slug = ch.lstrip("#").lower()
        topic_slug = (topic or slug).strip().lower() or slug
        row = by_ch.get(ch) or {
            "channel": ch,
            "topic": topic_slug,
            "title": titles.get(ch) or title or ch,
            "source": source or "known",
        }
        if title and (not row.get("title") or row["title"] == ch):
            row["title"] = title
        if source:
            row["source"] = source
        by_ch[ch] = row

    policy_path = ROOT / "fronts" / "room" / "channel-policy.json"
    try:
        policy = json.loads(policy_path.read_text(encoding="utf-8"))
    except Exception:
        policy = {}

    network = policy.get("network_channels") if isinstance(policy, dict) else None
    if not isinstance(network, list) or not network:
        network = [PUBLIC_WEB_CHANNEL, "#ga-general", "#il-general"]
    for ch in network:
        add(str(ch), source="network")

    repos = policy.get("repos") if isinstance(policy, dict) else {}
    if isinstance(repos, dict):
        for repo_name, repo in repos.items():
            if not isinstance(repo, dict):
                continue
            # Site-only products stay off the network catalog.
            if repo.get("listed") is False:
                continue
            # Titles for network entry rooms only — not product defaults or collections.
            channels = repo.get("channels") if isinstance(repo.get("channels"), dict) else {}
            network_slugs = {
                str(c).lstrip("#").lower()
                for c in list(network) + list(repo.get("network_entry_channels") or [])
            }
            for entry in repo.get("network_entry_channels") or []:
                slug = str(entry).lstrip("#")
                meta = channels.get(slug) if isinstance(channels, dict) else None
                title = ""
                if isinstance(meta, dict):
                    title = str(meta.get("title") or "")
                    irc = str(meta.get("irc_channel") or "").strip() or f"#{slug}"
                else:
                    irc = str(entry)
                add(irc, topic=slug, title=title, source=f"policy:{repo_name}")
            if isinstance(channels, dict):
                for key, meta in channels.items():
                    if key.lower() not in network_slugs and f"#{key}".lower() not in {
                        f"#{s}" for s in network_slugs
                    }:
                        continue
                    if isinstance(meta, dict):
                        irc = str(meta.get("irc_channel") or "").strip() or f"#{key}"
                        add(
                            irc,
                            topic=str(key),
                            title=str(meta.get("title") or ""),
                            source=f"policy:{repo_name}",
                        )

    preferred = [str(c) if str(c).startswith("#") else f"#{c}" for c in network]
    ordered: list[dict] = []
    seen: set[str] = set()
    for ch in preferred:
        if not ch.startswith("#"):
            ch = "#" + ch
        if ch in by_ch and ch not in seen:
            ordered.append(by_ch[ch])
            seen.add(ch)
    for ch in sorted(by_ch.keys()):
        if ch not in seen:
            ordered.append(by_ch[ch])
            seen.add(ch)
    return ordered


def search_known_channels(q: str = "") -> list[dict]:
    """Fuller channel catalog for the Search channels UI.

    Includes site-only product defaults (listed:false) so people can find
    #pt / #flashback / etc from any room. Optional ``q`` filters by channel
    or title substring.
    """
    import json

    friendly = {
        "#web": "Clevertree Chat",
        "#ga-general": "MyProblem Georgia",
        "#il-general": "MyProblem Israel",
        "#ga-savannah-cat-rescue": "Savannah Cat Rescue",
        "#pt": "Paradigm Threat",
        "#flashback": "Flashback Repository",
        "#songwalker": "SongWalker",
        "#snesology": "SNESology",
        "#staff": "Staff",
        "#alerts": "Alerts",
    }
    rows = {r["channel"]: dict(r) for r in list_known_channels() if r.get("channel")}
    policy_path = ROOT / "fronts" / "room" / "channel-policy.json"
    try:
        policy = json.loads(policy_path.read_text(encoding="utf-8"))
    except Exception:
        policy = {}
    repos = policy.get("repos") if isinstance(policy, dict) else {}
    if isinstance(repos, dict):
        for repo_name, repo in repos.items():
            if not isinstance(repo, dict):
                continue
            title = str(repo.get("title") or "").strip()
            default = str(repo.get("default_channel") or "").strip()
            if default:
                ch = default if default.startswith("#") else f"#{default}"
                ch_title = title or friendly.get(ch) or ch
                rows.setdefault(
                    ch,
                    {
                        "channel": ch,
                        "topic": ch.lstrip("#").lower(),
                        "title": ch_title,
                        "source": f"product:{repo_name}",
                    },
                )
                if ch_title and (
                    not rows[ch].get("title")
                    or rows[ch]["title"] in (ch, repo_name)
                ):
                    rows[ch]["title"] = ch_title
            channels = repo.get("channels") if isinstance(repo.get("channels"), dict) else {}
            for key, meta in channels.items():
                if not isinstance(meta, dict):
                    continue
                irc = str(meta.get("irc_channel") or "").strip() or f"#{key}"
                if not irc.startswith("#"):
                    irc = f"#{irc}"
                ch_title = (
                    str(meta.get("title") or "").strip()
                    or title
                    or friendly.get(irc)
                    or irc
                )
                rows.setdefault(
                    irc,
                    {
                        "channel": irc,
                        "topic": str(key).lower(),
                        "title": ch_title,
                        "source": f"product:{repo_name}",
                    },
                )
                if ch_title and (
                    not rows[irc].get("title")
                    or rows[irc]["title"] in (irc, repo_name, key)
                ):
                    rows[irc]["title"] = ch_title
    for ch, label in friendly.items():
        if ch in rows and (
            not rows[ch].get("title") or rows[ch]["title"] in (ch, ch.lstrip("#"))
        ):
            rows[ch]["title"] = label
    needle = (q or "").strip().lower().lstrip("#")
    out = sorted(rows.values(), key=lambda r: str(r.get("channel") or "").lower())
    if not needle:
        return out
    return [
        r
        for r in out
        if needle in str(r.get("channel") or "").lower().lstrip("#")
        or needle in str(r.get("title") or "").lower()
        or needle in str(r.get("topic") or "").lower()
    ]


def fanout_submit(
    topic: str,
    visitor: str,
    body: dict,
    *,
    source: str = "web",
    nick: str = "",
    msgid: str = "",
    client_id: str = "",
) -> None:
    """Broadcast post.live after a successful submit; mirror to IRC when bridged."""
    from clevertree_chat import visitor_irc

    raw_topic = str(topic or "").strip()
    dm_peer = visitor_irc.nick_from_dm_topic(raw_topic)
    client_topic = (
        visitor_irc.dm_topic_for_nick(dm_peer) if dm_peer else raw_topic
    )
    topic = (
        visitor_irc.resolve_topic(client_topic, str(visitor or ""))
        if dm_peer
        else raw_topic
    )
    view = body.get("view") or view_topic(client_topic, visitor)
    filed = str(body.get("comment_id") or body.get("id") or "")
    starting = body.get("starting") or "uncategorized"
    text = body.get("body") or ""
    author = (view.get("visitor") or {}).get("name") or "Visitor"
    speak_as = (nick or str(author) or "").strip()
    client_id = str(client_id or "").strip()
    # IRC bridge already appended the wire line (+ msgid) before submit.
    row_id = str(msgid or "").strip()
    if source != "irc":
        try:
            from clevertree_chat import irc_log_cache

            appended = irc_log_cache.append_line(
                topic,
                body=str(text),
                visitor=str(visitor or ""),
                source=source,
                nick=speak_as,
                channel=f"@{dm_peer}" if dm_peer else "",
                msgid=msgid,
                rotate=False if dm_peer else True,
            )
            if appended and appended.get("id"):
                row_id = str(appended["id"])
        except Exception:
            pass
    # Channel media → ASR queue (no tip mint). Drain posts transcript when keys exist.
    if not dm_peer:
        try:
            from clevertree_chat import channel_asr

            channel_asr.enqueue_from_body(
                topic,
                str(text),
                visitor=str(visitor or ""),
                source=source,
                nick=speak_as,
            )
        except Exception:
            pass
        # Visual media → review queue (cover until AI clear).
        try:
            from clevertree_chat import channel_media_review

            channel_media_review.enqueue_from_body(
                topic,
                str(text),
                visitor=str(visitor or ""),
                source=source,
                nick=speak_as,
            )
        except Exception:
            pass
    chat_line = {
        "id": row_id,
        "ts": None,
        "topic": client_topic if dm_peer else topic,
        "visitor": visitor,
        "nick": speak_as,
        "body": text,
        "source": source,
    }
    if dm_peer:
        chat_line["dm"] = True
        chat_line["peer"] = dm_peer
    if client_id:
        chat_line["client_id"] = client_id
    payload = {
        "type": "post.live",
        "topic": client_topic if dm_peer else topic,
        "id": row_id,
        "comment": {
            "id": filed,
            "author": author,
            "author_uuid": visitor,
            "body": text,
            "keys": [],
            "starting": starting,
            "placed": False,
            "mine": True,
            "injected": False,
            "kind": "post",
        },
        "view": view if not dm_peer else {"topic": client_topic, "dm": True, "peer": dm_peer},
        "activity": activity_from_view(view, visitor) if not dm_peer else {},
        "chat_line": chat_line,
    }
    if dm_peer:
        payload["dm"] = True
        payload["peer"] = dm_peer
    if client_id:
        payload["client_id"] = client_id
    HUB.broadcast(topic, payload)
    # Human egress: visitor IRC session (real NICK). SI bridge only for system.
    if source != "irc" and visitor and speak_as:
        try:
            if dm_peer:
                visitor_irc.send_dm(visitor, speak_as, dm_peer, str(text))
            else:
                sent = visitor_irc.send_channel(
                    visitor, speak_as, topic, str(text)
                )
                if not sent:
                    # Fallback to SI bridge if visitor IRC unavailable
                    from clevertree_chat.irc_bridge import get_bridge

                    bridge = get_bridge()
                    if bridge is not None:
                        bridge.announce_submit(topic, str(text), str(author))
        except Exception:
            try:
                if not dm_peer:
                    from clevertree_chat.irc_bridge import get_bridge

                    bridge = get_bridge()
                    if bridge is not None:
                        bridge.announce_submit(topic, str(text), str(author))
            except Exception:
                pass
        # Fleet/room !mcp allow — host claim unlock is authoritative when IRC
        # account-tags are missing on visitor sessions.
        try:
            from clevertree_chat import mcp_auth

            mcp_out = mcp_auth.handle_room_command(
                visitor=str(visitor),
                nick=speak_as,
                body=str(text),
                topic=topic,
            )
            if mcp_out and mcp_out.get("handled") and mcp_out.get("reply"):
                reply = str(mcp_out["reply"])
                private = str(mcp_out.get("private_reply") or "").strip()
                code = str(mcp_out.get("code") or "").strip()
                # Hard strip: never let a one-time code leak into channel ASR/chat.
                if code and code in reply:
                    reply = reply.replace(code, "[redacted]")
                if "code=" in reply.lower():
                    # Defensive: channel ack must stay code-free even if reply drifts.
                    reply = (
                        f"allowed {mcp_out.get('challenge_id')} — one-time code in "
                        "Staff MCP Auth panel (and PM)."
                    )
                try:
                    from clevertree_chat.channel_asr import default_channel_reply

                    default_channel_reply(
                        topic if not dm_peer else client_topic,
                        reply,
                        "clevertree-si",
                    )
                except Exception:
                    pass
                # Private PM with code (room admin) — mirrors IRC bridge PM path.
                if private or code:
                    try:
                        from clevertree_chat.irc_bridge import get_bridge

                        bridge = get_bridge()
                        if bridge is not None and bridge._client is not None:  # noqa: SLF001
                            bridge._client.privmsg(  # noqa: SLF001
                                speak_as,
                                private
                                or (
                                    f"mcp code={code} for {mcp_out.get('challenge_id')} "
                                    f"(Staff MCP Auth panel too)"
                                ),
                            )
                    except Exception:
                        pass
        except Exception:
            pass


def drain_irc_log_jobs(*, limit: int = 20) -> list[dict]:
    """Rotate aged segments and accept pending irc_log jobs into comments SoT."""
    from clevertree_chat import chat_transcript, irc_log_cache

    irc_log_cache.rotate_if_needed()
    service = open_service()
    results = []
    for job in irc_log_cache.list_pending_jobs()[:limit]:
        try:
            result = chat_transcript.accept_irc_log_job(
                service.debate,
                job,
                rules=service.debate.rules(),
            )
            job_path = job.get("_job_path")
            if job_path:
                status = "accepted" if result.get("ok") else "failed"
                if result.get("reason") == "chat_store:never":
                    status = "skipped"
                irc_log_cache.mark_job(job_path, status, result=result)
            results.append({"job": job.get("id"), **result})
            _persist()
        except Exception as exc:
            job_path = job.get("_job_path")
            if job_path:
                irc_log_cache.mark_job(job_path, "failed", error=str(exc))
            results.append({"job": job.get("id"), "ok": False, "reason": str(exc)})
    return results


def _claim_looks_like_spam(claim: dict) -> bool:
    """Phase-1 heuristic reject — never files SoT. Provider gray-zone can refine later."""
    body = str(claim.get("body") or "").strip()
    if not body:
        return True
    if len(body) > 20_000:
        return True
    lower = body.lower()
    # Empty-ish markers only
    if lower in {"ok", ".", "..", "…", "test"}:
        return True
    spam_needles = (
        "buy viagra",
        "crypto airdrop",
        "click here now",
        "free robux",
    )
    return any(n in lower for n in spam_needles)


def _mark_inbox_refs_status(refs: list, status: str) -> None:
    """Best-effort: mark matching inbox-index rows by object_id."""
    import json

    try:
        from clevertree_chat.irc_log_cache import live_root

        index_root = live_root() / "inbox-index"
    except Exception:
        return
    if not index_root.is_dir():
        return
    for ref in refs or []:
        ref_s = str(ref or "").strip()
        if not ref_s or ref_s.startswith("http"):
            continue
        for path in index_root.glob(f"*/{ref_s}.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    data["status"] = status
                    path.write_text(
                        json.dumps(data, indent=2, sort_keys=True) + "\n",
                        encoding="utf-8",
                    )
            except Exception:
                continue


def drain_claim_jobs(*, limit: int = 20, mode: str = "heuristic") -> list[dict]:
    """Consume queue/claims — accept files SoT; reject drops (never SoT).

    Phase 1: Cursor/manual ``action=drain_claims`` + light heuristic.
    Does not go through room_queue_only submit (that would re-enqueue).
    """
    from clevertree_chat import claim_queue

    service = open_service()
    results: list[dict] = []
    dirty_topics: set[str] = set()
    for claim in claim_queue.list_pending(limit=limit):
        claim_id = str(claim.get("id") or "")
        topic = str(claim.get("topic") or "").strip()
        body = str(claim.get("body") or "")
        if not claim_id or not topic:
            if claim_id:
                claim_queue.mark_status(claim_id, "rejected")
            results.append({"id": claim_id, "ok": False, "status": "rejected", "reason": "missing_fields"})
            continue
        # Seeded demo lines never become claims / SoT filings.
        if str(claim.get("source") or "").strip().lower() == "seed":
            claim_queue.mark_status(claim_id, "skipped")
            results.append({"id": claim_id, "ok": True, "status": "skipped", "topic": topic, "reason": "seed"})
            continue
        if mode == "reject_all" or _claim_looks_like_spam(claim):
            claim_queue.mark_status(claim_id, "rejected")
            _mark_inbox_refs_status(claim.get("inbox_refs") or [], "rejected")
            results.append({"id": claim_id, "ok": True, "status": "rejected", "topic": topic})
            dirty_topics.add(topic)
            continue
        try:
            page = str(claim.get("page") or page_for_topic(topic))
            with _lock:
                filed = service.submit_for_page(
                    page,
                    str(claim.get("visitor") or ""),
                    topic,
                    body,
                    chosen=claim.get("chosen"),
                    name=str(claim.get("nick") or "").strip() or None,
                )
            claim_queue.mark_status(claim_id, "accepted")
            _mark_inbox_refs_status(claim.get("inbox_refs") or [], "accepted")
            _persist()
            dirty_topics.add(topic)
            results.append(
                {
                    "id": claim_id,
                    "ok": True,
                    "status": "accepted",
                    "topic": topic,
                    "comment_id": filed.get("comment_id") or filed.get("id"),
                }
            )
        except Exception as exc:
            results.append(
                {"id": claim_id, "ok": False, "status": "failed", "topic": topic, "reason": str(exc)}
            )
    for topic in dirty_topics:
        try:
            view = view_topic(topic)
            HUB.broadcast(topic, {"type": "board.snapshot", "topic": topic, "view": view})
        except Exception:
            pass
    return results


def drain_channel_asr_jobs(*, limit: int = 5) -> list[dict]:
    """Drain pending [[mp:media]] ASR jobs; reply in-channel (no tip mint)."""
    from clevertree_chat import channel_asr

    return channel_asr.process_pending(
        limit=limit,
        reply=channel_asr.default_channel_reply,
    )


def drain_channel_media_review_jobs(*, limit: int = 5) -> list[dict]:
    """Drain pending media review jobs; broadcast media.review on clear/reject."""
    from clevertree_chat import channel_media_review

    return channel_media_review.process_pending(
        limit=limit,
        broadcast=channel_media_review.default_broadcast,
    )


def drain_investigate_jobs(*, limit: int = 3) -> list[dict]:
    """Alias: !investigate shares the !question queue."""
    return drain_question_jobs(limit=limit)


def drain_question_jobs(*, limit: int = 3) -> list[dict]:
    """Drain pending !question / !investigate jobs (Bunny + brief IRC; no tip mint)."""
    from clevertree_chat import channel_asr, question

    return question.process_pending(
        limit=limit,
        reply=channel_asr.default_channel_reply,
    )

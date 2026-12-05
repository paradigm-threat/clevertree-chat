"""Read-only ``!question`` / ``!investigate`` — Groq Q&A → Bunny MD + brief IRC.

Commands never force git commits. Default artifact is temporary Bunny upload.
The model may *recommend* permanent FAQ filing or a new-group request; those go
through ``staff_approval`` for human ``#staff`` approve → signed commit.
"""

from __future__ import annotations

import json
import logging
import os
import re
import uuid as uuidlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from clevertree_chat.irc_log_cache import live_root, recent
from clevertree_chat import quota

log = logging.getLogger("clevertree.question")

ReplyFn = Callable[[str, str, str], None]

_CMD_RE = re.compile(
    r"^!(?:question|investigate)(?:\s+(.*))?$",
    re.IGNORECASE | re.DOTALL,
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def enabled() -> bool:
    # MCP-only cutover: host live AI off ⇒ question path off (even if QUESTION=1).
    try:
        from clevertree_chat.live_runtime import live_ai_enabled

        if not live_ai_enabled():
            return False
    except Exception:
        pass
    raw = (
        os.environ.get("CLEVERTREE_QUESTION")
        or os.environ.get("CLEVERTREE_INVESTIGATE")
        or "0"
    )
    return raw.strip().lower() not in {"0", "false", "off", "no"}


def parse_command(text: str) -> str | None:
    """Return focus/question text if bang is question|investigate; else None."""
    body = (text or "").strip()
    if body.startswith("<") and "> " in body[:40]:
        body = body.split("> ", 1)[1].strip()
    m = _CMD_RE.match(body)
    if not m:
        return None
    return (m.group(1) or "").strip()


def queue_dir() -> Path:
    path = live_root() / "queue" / "questions"
    path.mkdir(parents=True, exist_ok=True)
    # Also accept legacy investigate jobs
    legacy = live_root() / "queue" / "investigate"
    legacy.mkdir(parents=True, exist_ok=True)
    return path


def _legacy_queue_dir() -> Path:
    path = live_root() / "queue" / "investigate"
    path.mkdir(parents=True, exist_ok=True)
    return path


def format_eta(seconds: int | None) -> str:
    if seconds is None:
        return "later (daily budget)"
    s = max(0, int(seconds))
    if s < 90:
        return f"about {max(1, s)} seconds"
    if s < 3600:
        return f"about {max(1, (s + 59) // 60)} minutes"
    return f"about {max(1, (s + 1799) // 3600)} hours"


def queue_position() -> int:
    return len(list_pending_jobs())


def _context_lines(topic: str, *, limit: int = 40) -> list[str]:
    rows = recent(topic, limit=limit)
    lines: list[str] = []
    for row in rows:
        nick = (row.get("nick") or row.get("visitor") or "?").strip() or "?"
        body = str(row.get("body") or "").strip()
        if not body:
            continue
        low = body.lower()
        if low.startswith("si:") or low.startswith("si question") or low.startswith(
            "si investigate"
        ):
            continue
        lines.append(f"<{nick}> {body}")
    return lines


def _known_groups() -> list[str]:
    groups = ["#web", "#ga-general", "#il-general", "#staff"]
    try:
        from clevertree_chat.live_runtime import list_known_channels

        for row in list_known_channels():
            ch = str(row.get("channel") or "").strip()
            if ch and ch not in groups:
                groups.append(ch)
    except Exception:
        pass
    return groups[:40]


def _faq_excerpt(topic: str, *, max_chars: int = 2500) -> str:
    bits: list[str] = []
    try:
        from clevertree_chat import live_runtime as live

        root = Path(live.open_service().debate.repo.path)
    except Exception:
        return "(none)"
    candidates = [
        root / "pages" / topic / "faq.md",
        root / "faq" / f"{topic}.md",
        root / "faq.md",
        root / "staff" / "channel-requests.md",
    ]
    for path in candidates:
        if path.is_file():
            try:
                text = path.read_text(encoding="utf-8")[:max_chars]
                bits.append(f"### {path.relative_to(root)}\n{text}")
            except Exception:
                continue
    # Recent question artifacts index on host (ephemeral)
    idx = live_root() / "question-index" / f"{topic}.jsonl"
    if idx.is_file():
        try:
            lines = idx.read_text(encoding="utf-8").splitlines()[-12:]
            bits.append("### recent_temp_answers\n" + "\n".join(lines))
        except Exception:
            pass
    return "\n\n".join(bits) if bits else "(none)"


def _append_question_index(topic: str, row: dict[str, Any]) -> None:
    path = live_root() / "question-index"
    path.mkdir(parents=True, exist_ok=True)
    dest = path / f"{(topic or 'general').strip().lower() or 'general'}.jsonl"
    with dest.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def assemble_context(topic: str, question: str = "") -> tuple[list[dict[str, str]], dict[str, Any]]:
    lines = _context_lines(topic, limit=36)
    context = "\n".join(lines[-28:])
    if len(context) > 5000:
        context = context[-5000:]
    groups = _known_groups()
    faq = _faq_excerpt(topic)
    q = (question or "").strip() or "(summarize / investigate the recent channel discussion)"
    system = (
        "You are Clevertree SI doing READ-ONLY Q&A for a public IRC channel. "
        "You must NOT perform or claim to have performed git commits, channel creation, "
        "or any side-effect actions. You may recommend permanence or a new group for staff.\n"
        "Reply with ONE JSON object only (no markdown fence) using this schema:\n"
        "{\n"
        '  "verdict": "on_topic" | "off_topic",\n'
        '  "irc_summary": "1-2 short sentences for IRC",\n'
        '  "markdown": "# Summary\\n...\\n\\n## Details\\n...",\n'
        '  "suggest_group": "#existing-channel or empty",\n'
        '  "recommend_new_group": null | {"name":"suggested-slug","reason":"..."},\n'
        '  "worth_permanent_faq": false,\n'
        '  "faq_title": "",\n'
        '  "faq_markdown": ""\n'
        "}\n"
        "If off_topic: set irc_summary to refuse + route; leave markdown brief; "
        "prefer suggest_group from the known list; only set recommend_new_group when no fit.\n"
        "If on_topic: write a useful markdown answer (Summary then Details). "
        "Set worth_permanent_faq true ONLY when this should update standing FAQ — "
        "otherwise keep temporary (Bunny only).\n"
        "Never invent standing exceptions."
    )
    try:
        from clevertree_chat import ai_backends

        shape = ai_backends.job_reply_shape("question") or ai_backends.job_reply_shape(
            "investigate"
        )
        if shape:
            system += "\nPosted reply shape: " + shape
    except Exception:
        pass
    user = (
        f"Channel topic slug: {topic}\n"
        f"Question / investigate focus: {q}\n"
        f"Known groups/channels: {', '.join(groups)}\n\n"
        f"Existing FAQ / prior answers excerpt:\n{faq}\n\n"
        f"Recent channel lines:\n{context or '(empty)'}\n"
    )
    recipe = {
        "topic": topic,
        "question": bool(q),
        "groups": len(groups),
        "faq_chars": len(faq),
        "context_lines": len(lines),
    }
    return (
        [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        recipe,
    )


def _extract_json(text: str) -> dict[str, Any] | None:
    body = (text or "").strip()
    if not body:
        return None
    if body.startswith("```"):
        body = re.sub(r"^```(?:json)?\s*", "", body)
        body = re.sub(r"\s*```$", "", body)
    try:
        data = json.loads(body)
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        pass
    start = body.find("{")
    end = body.rfind("}")
    if start >= 0 and end > start:
        try:
            data = json.loads(body[start : end + 1])
            return data if isinstance(data, dict) else None
        except json.JSONDecodeError:
            return None
    return None


def _fallback_parse(text: str) -> dict[str, Any]:
    body = (text or "").strip() or "(no answer)"
    summary = body.split("\n", 1)[0][:220]
    return {
        "verdict": "on_topic",
        "irc_summary": summary,
        "markdown": f"# Summary\n\n{summary}\n\n## Details\n\n{body}\n",
        "suggest_group": "",
        "recommend_new_group": None,
        "worth_permanent_faq": False,
        "faq_title": "",
        "faq_markdown": "",
    }


def enqueue(
    topic: str,
    *,
    focus: str = "",
    nick: str = "",
    visitor: str = "",
    source: str = "irc",
    command: str = "question",
) -> dict[str, Any]:
    job_id = str(uuidlib.uuid4())
    t = (topic or "").strip().lower() or "ga-general"
    job = {
        "id": job_id,
        "kind": "question",
        "command": (command or "question").strip().lower() or "question",
        "topic": t,
        "focus": (focus or "").strip(),
        "nick": (nick or "").strip(),
        "visitor": (visitor or "").strip(),
        "source": (source or "irc").strip() or "irc",
        "enqueued_at": _utc_now(),
        "status": "pending",
    }
    path = queue_dir() / f"{job_id}.json"
    path.write_text(json.dumps(job, indent=2) + "\n", encoding="utf-8")
    job["_job_path"] = str(path)
    log.info("enqueued question %s topic=%s cmd=%s", job_id, t, job["command"])
    return job


def mark_job(job_path: str, status: str, **extra: Any) -> None:
    path = Path(job_path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        data = {}
    data["status"] = status
    data["updated_at"] = _utc_now()
    for k, v in extra.items():
        data[k] = v
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def list_pending_jobs() -> list[dict[str, Any]]:
    jobs: list[dict[str, Any]] = []
    for directory in (queue_dir(), _legacy_queue_dir()):
        for path in sorted(directory.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if str(data.get("status") or "pending") != "pending":
                continue
            data["_job_path"] = str(path)
            jobs.append(data)
    # stable by enqueue time / path
    jobs.sort(key=lambda j: (str(j.get("enqueued_at") or ""), str(j.get("_job_path") or "")))
    return jobs


def request_question(
    topic: str,
    *,
    focus: str = "",
    nick: str = "",
    visitor: str = "",
    source: str = "irc",
    command: str = "question",
    reply: ReplyFn | None = None,
) -> dict[str, Any]:
    """Enqueue always; consume quota when a free slot exists. ETA when deferred."""
    if not enabled():
        msg = (
            "SI: host AI backends are paused (MCP-only curation). "
            "Use Cursor/Grok MCP get_decide_context — not !question on this host."
        )
        if reply is not None:
            try:
                reply(topic, msg, "clevertree-si")
            except Exception:
                pass
        return {"ok": False, "reason": "disabled", "message": msg}
    t = (topic or "").strip().lower() or "ga-general"
    # Enqueue first; consume a quota slot only when process_job actually starts
    # (avoids immediate-drain seeing a self-inflicted cooldown).
    gate = quota.check_investigate(t)
    job = enqueue(
        t,
        focus=focus,
        nick=nick,
        visitor=visitor,
        source=source,
        command=command,
    )
    pos = queue_position()
    if not gate["ok"]:
        eta = format_eta(gate.get("retry_after_s"))
        msg = (
            f"SI: question queued (#{pos}). We'll answer in {eta}. "
            f"{gate.get('message') or ''}"
        ).strip()
        if reply is not None:
            try:
                reply(topic, msg, "clevertree-si")
            except Exception:
                pass
        return {
            "ok": True,
            "deferred": True,
            "job_id": job.get("id"),
            "position": pos,
            "retry_after_s": gate.get("retry_after_s"),
            "message": msg,
        }

    msg = f"SI: question queued (#{pos}) — working…"
    if reply is not None:
        try:
            reply(topic, msg, "clevertree-si")
        except Exception:
            pass
    return {
        "ok": True,
        "deferred": False,
        "job_id": job.get("id"),
        "position": pos,
        "remaining_day": gate.get("remaining_day"),
        "message": msg,
    }


# Back-compat name used by chrome / live_runtime
def request_investigate(
    topic: str,
    *,
    focus: str = "",
    nick: str = "",
    visitor: str = "",
    source: str = "irc",
    reply: ReplyFn | None = None,
) -> dict[str, Any]:
    return request_question(
        topic,
        focus=focus,
        nick=nick,
        visitor=visitor,
        source=source,
        command="investigate",
        reply=reply,
    )


def _upload_markdown(markdown: str, *, topic: str, job_id: str) -> dict[str, Any]:
    from clevertree_chat import inbox

    return inbox.put_si_artifact(
        markdown if markdown.endswith("\n") else markdown + "\n",
        service="si:question",
        object_id=job_id,
        filename="answer.md",
        content_type="text/markdown; charset=utf-8",
        meta={"topic": topic, "kind": "question"},
    )


def _maybe_staff_proposes(
    *,
    topic: str,
    parsed: dict[str, Any],
    markdown: str,
    job_id: str,
) -> list[str]:
    from clevertree_chat import staff_approval

    proposed: list[str] = []
    if parsed.get("worth_permanent_faq"):
        title = str(parsed.get("faq_title") or parsed.get("irc_summary") or "FAQ")[:120]
        faq_body = str(parsed.get("faq_markdown") or markdown).strip()
        if not faq_body.endswith("\n"):
            faq_body += "\n"
        rel = f"pages/{topic}/faq.md"
        # Merge note: propose full replacement or append section
        try:
            from clevertree_chat import live_runtime as live

            root = Path(live.open_service().debate.repo.path)
            existing = ""
            path = root / rel
            if path.is_file():
                existing = path.read_text(encoding="utf-8")
            if existing and title and title not in existing:
                content = existing.rstrip() + f"\n\n## {title}\n\n{faq_body}"
            elif existing:
                content = existing
            else:
                content = f"# FAQ — {topic}\n\n## {title}\n\n{faq_body}"
        except Exception:
            content = f"# FAQ — {topic}\n\n## {title}\n\n{faq_body}"
        item = staff_approval.enqueue(
            kind="faq",
            summary=f"FAQ propose from !question on #{topic}: {title}",
            writes={rel: content if content.endswith("\n") else content + "\n"},
            source=f"question:{job_id}",
            meta={"topic": topic, "job_id": job_id},
            announce=True,
        )
        proposed.append(str(item.get("id") or ""))

    rec = parsed.get("recommend_new_group")
    if isinstance(rec, dict) and (rec.get("name") or rec.get("reason")):
        name = str(rec.get("name") or "new-channel").strip()[:48]
        reason = str(rec.get("reason") or "").strip()[:500]
        stamp = _utc_now()
        line = f"- ({stamp}) recommend `#{name.lstrip('#')}` — {reason} (from question {job_id})\n"
        rel = "staff/channel-requests.md"
        prev = "# Channel requests (staff)\n\nRecommendations only — humans create channels after approval.\n\n"
        try:
            from clevertree_chat import live_runtime as live

            root = Path(live.open_service().debate.repo.path)
            path = root / rel
            if path.is_file():
                prev = path.read_text(encoding="utf-8")
                if not prev.endswith("\n"):
                    prev += "\n"
        except Exception:
            pass
        item = staff_approval.enqueue(
            kind="channel_request",
            summary=f"New group recommendation: #{name.lstrip('#')}",
            writes={rel: prev + line},
            source=f"question:{job_id}",
            meta={"topic": topic, "suggested": name},
            announce=True,
        )
        proposed.append(str(item.get("id") or ""))
    return [p for p in proposed if p]


def _si_mcp_base() -> str:
    raw = (
        os.environ.get("CLEVERTREE_SI_MCP")
        or os.environ.get("CLEVOS_MCP_BASE")
        or os.environ.get("RELAY_SI_MCP")
        or "http://127.0.0.1:8080"
    ).strip()
    return raw.rstrip("/").removesuffix("/api/mcp/clevos-os")


def _mcp_tool(name: str, arguments: dict[str, Any], *, timeout: float = 1.5) -> dict[str, Any] | None:
    """Best-effort local clevos OS MCP call (prefer before remote backends)."""
    try:
        import urllib.error
        import urllib.request
    except Exception:
        return None
    base = _si_mcp_base()
    url = f"{base}/api/mcp/clevos-os"
    body = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"content-type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception as exc:
        log.debug("si mcp %s failed: %s", name, exc)
        return None
    try:
        text = raw["result"]["content"][0]["text"]
        data = json.loads(text)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def try_local_si_prefer(focus: str) -> dict[str, Any] | None:
    """Prefer local SI routine cache (+ mesh history signal) before remote backends.

    Returns a synthetic answer dict on HIT, else None.
    """
    ask = (focus or "").strip()
    if not ask:
        return None
    classified = _mcp_tool("si_classify", {"ask": ask})
    if not classified:
        return None
    if classified.get("kind") == "non_os" or not classified.get("template_id"):
        mesh = _mcp_tool("si_mesh_history", {"ask": ask, "limit": 16})
        if mesh and mesh.get("available") and mesh.get("events"):
            lines = []
            for ev in mesh.get("events") or []:
                if not isinstance(ev, dict):
                    continue
                text = str(ev.get("text") or "").strip()
                if text:
                    lines.append(f"{ev.get('account') or '?'}: {text}")
            if lines:
                summary = "Local mesh history (preferred before remote backends):\n" + "\n".join(
                    lines[:12]
                )
                return {
                    "verdict": "on_topic",
                    "irc_summary": "Answered from local mesh history (SI prefer).",
                    "markdown": "# Local mesh history\n\n" + summary,
                    "source": "mesh",
                    "prefer": "local",
                }
        return None
    lookup = _mcp_tool(
        "si_cache_lookup",
        {
            "template_id": classified.get("template_id"),
            "slots": classified.get("slots") or {},
        },
    )
    if not lookup or lookup.get("status") != "HIT":
        return None
    plan = lookup.get("plan") or {}
    summary = str(plan.get("summary") or lookup.get("summary") or "").strip()
    steps = plan.get("steps") if isinstance(plan, dict) else None
    md_steps = ""
    if isinstance(steps, list) and steps:
        md_steps = "\n".join(
            f"- `{s.get('tool')}`"
            + (" (confirm)" if s.get("confirm_required") else "")
            for s in steps
            if isinstance(s, dict)
        )
    return {
        "verdict": "on_topic",
        "irc_summary": summary or f"SI cache HIT ({lookup.get('source') or 'local'}).",
        "markdown": (
            f"# SI cache HIT ({lookup.get('source') or 'local'})\n\n"
            f"{summary or '(plan)'}\n\n"
            f"## MCP plan\n{md_steps or '_no steps_'}\n"
        ),
        "source": lookup.get("source") or "local",
        "prefer": "local",
        "template_id": classified.get("template_id"),
        "plan": plan,
        "confirm_required": bool(lookup.get("confirm_required")),
    }


def process_job(job: dict[str, Any], *, reply: ReplyFn | None = None) -> dict[str, Any]:
    job_path = job.get("_job_path")
    if not job_path:
        return {"ok": False, "reason": "no_job_path"}
    topic = str(job.get("topic") or "web")
    focus = str(job.get("focus") or "")
    try:
        from clevertree_chat import ai_backends

        if not ai_backends.job_enabled("question", default=True) and not ai_backends.job_enabled(
            "investigate", default=True
        ):
            mark_job(job_path, "skipped", error="job_disabled")
            return {"ok": False, "reason": "job_disabled"}
    except Exception:
        pass

    # Prefer local SI cache / mesh history before claiming remote backend quota.
    local_hit = try_local_si_prefer(focus)
    if local_hit:
        mark_job(job_path, "leased")
        irc_summary = str(local_hit.get("irc_summary") or "SI cache HIT.")
        markdown = str(local_hit.get("markdown") or irc_summary)
        if reply is not None:
            try:
                reply(topic, f"SI: {irc_summary}", "clevertree-si")
            except Exception:
                pass
        mark_job(
            job_path,
            "done",
            result={
                "prefer": "local",
                "source": local_hit.get("source"),
                "template_id": local_hit.get("template_id"),
                "irc_summary": irc_summary,
            },
        )
        return {
            "ok": True,
            "id": job.get("id"),
            "prefer": "local",
            "source": local_hit.get("source"),
            "irc_summary": irc_summary,
            "markdown": markdown,
            "skipped_remote_backend": True,
        }

    # Claim a soft Free-tier slot now (not at enqueue time).
    gate = quota.consume_investigate(topic)
    if not gate["ok"]:
        reason = str(gate.get("reason") or "budget")
        if reason == "daily_max" and reply is not None:
            try:
                reply(
                    topic,
                    f"SI: question {job.get('id')} waiting on daily budget — try again tomorrow UTC.",
                    "clevertree-si",
                )
            except Exception:
                pass
        mark_job(
            job_path,
            "pending",
            error=str(gate.get("message") or reason)[:200],
            last_error_at=_utc_now(),
        )
        return {
            "ok": False,
            "id": job.get("id"),
            "reason": reason,
            "pending": True,
            "retry_after_s": gate.get("retry_after_s"),
        }

    mark_job(job_path, "leased")
    try:
        import time as _time

        from clevertree_chat.providers import ProviderError, complete_on_provider
        from clevertree_chat import provider_trace

        messages, recipe = assemble_context(topic, focus)
        t0 = _time.monotonic()
        # Groq-first for this path (Bedrock deferred).
        try:
            result = complete_on_provider(
                "groq",
                messages,
                temperature=0.2,
                max_tokens=1800,
                response_json=True,
            )
        except ProviderError as exc:
            provider_trace.record(
                kind="question",
                topic=topic,
                messages=messages,
                recipe=recipe,
                provider=exc.provider or "groq",
                error=str(exc),
                latency_ms=round((_time.monotonic() - t0) * 1000, 1),
                meta={"job_id": job.get("id"), "focus": focus},
            )
            if exc.status == 429 or "rate" in str(exc).lower():
                mark_job(job_path, "pending", error=str(exc)[:200])
                return {"ok": False, "id": job.get("id"), "reason": str(exc), "pending": True}
            raise

        provider_trace.record(
            kind="question",
            topic=topic,
            messages=messages,
            recipe=recipe,
            provider=result.provider,
            model=result.model,
            failover=bool(result.failover),
            response_text=result.text or "",
            latency_ms=round((_time.monotonic() - t0) * 1000, 1),
            meta={"job_id": job.get("id"), "focus": focus},
        )

        parsed = _extract_json(result.text or "") or _fallback_parse(result.text or "")
        verdict = str(parsed.get("verdict") or "on_topic").strip().lower()
        irc_summary = str(parsed.get("irc_summary") or "").strip() or "Answer ready."
        markdown = str(parsed.get("markdown") or "").strip()
        if not markdown:
            markdown = f"# Summary\n\n{irc_summary}\n\n## Details\n\n(no details)\n"

        inbox_url = ""
        inbox_id = ""
        inbox_marker = ""
        if verdict != "off_topic" or len(markdown) > 80:
            try:
                from clevertree_chat import inbox

                stored = _upload_markdown(
                    markdown, topic=topic, job_id=str(job.get("id") or "")
                )
                if stored.get("ok"):
                    inbox_url = str(stored.get("url") or "")
                    inbox_id = str(stored.get("object_id") or "")
                    inbox_marker = inbox.format_inbox_marker(
                        object_id=inbox_id,
                        url=inbox_url,
                        kind="si",
                        source_user="si:question",
                    )
            except Exception as exc:
                log.warning("question bunny upload failed: %s", exc)

        if verdict == "off_topic":
            suggest = str(parsed.get("suggest_group") or "").strip()
            body = irc_summary
            if suggest and suggest not in body:
                body = f"{body} Try {suggest}."
            if inbox_marker:
                body = f"{body} {inbox_marker}"
        else:
            body = f"SI question ({result.provider}): {irc_summary}"
            if inbox_url:
                body = f"{body} {inbox_url}"
            elif inbox_marker:
                body = f"{body} {inbox_marker}"

        if len(body) > 380:
            body = body[:377] + "…"

        proposes: list[str] = []
        if verdict != "off_topic" or parsed.get("recommend_new_group"):
            try:
                proposes = _maybe_staff_proposes(
                    topic=topic,
                    parsed=parsed,
                    markdown=markdown,
                    job_id=str(job.get("id") or ""),
                )
            except Exception as exc:
                log.warning("question staff propose failed: %s", exc)

        if reply is not None:
            try:
                reply(topic, body, "clevertree-si")
            except Exception as exc:
                log.warning("question reply failed: %s", exc)

        try:
            _append_question_index(
                topic,
                {
                    "ts": _utc_now(),
                    "job_id": job.get("id"),
                    "focus": focus[:200],
                    "verdict": verdict,
                    "summary": irc_summary[:300],
                    "url": inbox_url,
                    "proposes": proposes,
                },
            )
        except Exception:
            pass

        mark_job(
            job_path,
            "done",
            reply_body=body,
            provider=result.provider,
            model=result.model,
            verdict=verdict,
            inbox_url=inbox_url,
            inbox_id=inbox_id,
            proposes=proposes,
        )
        return {
            "ok": True,
            "id": job.get("id"),
            "status": "done",
            "provider": result.provider,
            "model": result.model,
            "verdict": verdict,
            "inbox_url": inbox_url,
            "proposes": proposes,
        }
    except ProviderError as exc:
        msg = str(exc)[:200]
        mark_job(job_path, "error", error=msg)
        if reply is not None:
            try:
                reply(topic, f"SI question failed: {msg}", "clevertree-si")
            except Exception:
                pass
        return {"ok": False, "id": job.get("id"), "reason": msg}
    except Exception as exc:
        msg = str(exc)[:200]
        mark_job(job_path, "error", error=msg)
        return {"ok": False, "id": job.get("id"), "reason": msg}


def process_pending(*, limit: int = 3, reply: ReplyFn | None = None) -> list[dict[str, Any]]:
    """Drain ready jobs first; leave cooldown/daily-blocked topics for later ticks."""
    results: list[dict[str, Any]] = []
    skipped = 0
    for job in list_pending_jobs():
        if len(results) >= limit:
            break
        topic = str(job.get("topic") or "web")
        gate = quota.check_investigate(topic)
        if not gate["ok"]:
            skipped += 1
            continue
        results.append(process_job(job, reply=reply))
    if not results and skipped:
        # Surface one blocked job so callers see ETA / pending state.
        for job in list_pending_jobs()[:1]:
            results.append(process_job(job, reply=reply))
            break
    return results

"""Markdown-governed backend tick: interpret ai-backends.md → snapshot + capped ops.

Hard safety (cannot be waived by markdown):
- max ticks per UTC hour
- max peer completes / drains per tick
- min interval between ticks
- only allowed ops: complete | note | skip | drain | propose
- never invent secrets or unknown providers
- propose enqueues staff approval — never writes SoT directly
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any

from clevertree_chat import ai_backends, providers

log = logging.getLogger("clevertree.governor")

_lock = threading.RLock()
ALLOWED_OPS = frozenset({"complete", "note", "skip", "drain", "propose"})
ALLOWED_PROVIDERS = frozenset({"groq", "akamai", "bedrock"})
ALLOWED_DRAINS = frozenset({"asr", "media_review", "investigate", "question", "translate"})
ALLOWED_PROPOSE_KINDS = frozenset(
    {"repo_write", "rules", "collection", "ticket", "topic", "protocol", "staff"}
)
PROMPT_MAX = 2000
NOTE_MAX = 4000
PROPOSE_CONTENT_MAX = 12000


def _truthy(name: str, default: str = "1") -> bool:
    return (os.environ.get(name) or default).strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def governor_enabled() -> bool:
    # Default off — MCP governance only; no host governor SI.
    return _truthy("CLEVERTREE_GOVERNOR", "0")


def _int_env(name: str, default: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        return max(0, int(raw))
    except ValueError:
        return default


def min_interval_s() -> int:
    return max(60, _int_env("CLEVERTREE_GOVERNOR_MIN_INTERVAL_S", 600))


def max_ticks_per_hour() -> int:
    return max(1, _int_env("CLEVERTREE_GOVERNOR_MAX_TICKS_PER_HOUR", 6))


def max_calls_per_tick() -> int:
    return max(1, _int_env("CLEVERTREE_GOVERNOR_MAX_CALLS_PER_TICK", 4))


def governor_dir():
    return ai_backends.governor_dir()


def _state_path():
    return governor_dir() / "state.json"


def _notes_path():
    return governor_dir() / "notes.jsonl"


def _load_state() -> dict[str, Any]:
    path = _state_path()
    if not path.is_file():
        return {
            "ticks": [],
            "last_tick_at": 0,
            "last_cross_check_at": 0,
            "last_drain_at": {},
        }
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("ticks", [])
    data.setdefault("last_tick_at", 0)
    data.setdefault("last_cross_check_at", 0)
    data.setdefault("last_drain_at", {})
    return data


def _save_state(data: dict[str, Any]) -> None:
    path = _state_path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _utc_hour() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H")


def _append_note(record: dict[str, Any]) -> None:
    path = _notes_path()
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def status_snapshot() -> dict[str, Any]:
    """Compact status for the governor prompt — no secrets."""
    ps = providers.provider_status()
    state = _load_state()
    now = time.time()
    current = ai_backends.load_interpreted()
    return {
        "now_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "peers": {
            "groq": bool(ps.get("groq_key")),
            "akamai": bool(ps.get("akamai_key")),
            "bedrock": bool(ps.get("bedrock_configured")),
        },
        "models": {
            "groq": ps.get("groq_text_model"),
            "akamai": ps.get("akamai_text_model"),
            "bedrock": ps.get("bedrock_model_id"),
        },
        "failover_order": ps.get("failover_order"),
        "last_tick_at": state.get("last_tick_at") or 0,
        "last_cross_check_at": state.get("last_cross_check_at") or 0,
        "hours_since_cross_check": (
            round((now - float(state.get("last_cross_check_at") or 0)) / 3600.0, 2)
            if state.get("last_cross_check_at")
            else None
        ),
        "last_drain_at": state.get("last_drain_at") or {},
        "current_interpreted": current,
        "hard_caps": {
            "min_interval_s": min_interval_s(),
            "max_ticks_per_hour": max_ticks_per_hour(),
            "max_calls_per_tick": max_calls_per_tick(),
        },
    }


def extract_plan_json(text: str) -> dict[str, Any] | None:
    """Pull the first JSON object from a governor reply (fence or bare)."""
    raw = (text or "").strip()
    if not raw:
        return None
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.I | re.S)
    blob = fence.group(1) if fence else None
    if not blob:
        start = raw.find("{")
        end = raw.rfind("}")
        if start >= 0 and end > start:
            blob = raw[start : end + 1]
    if not blob:
        return None
    try:
        data = json.loads(blob)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _normalize_actions(plan: dict[str, Any]) -> list[dict[str, Any]]:
    actions = plan.get("actions")
    if not isinstance(actions, list):
        return []
    out: list[dict[str, Any]] = []
    for item in actions:
        if not isinstance(item, dict):
            continue
        op = str(item.get("op") or "").strip().lower()
        if op not in ALLOWED_OPS:
            continue
        out.append(item)
    return out


def _can_tick(state: dict[str, Any], now: float) -> tuple[bool, str]:
    last = float(state.get("last_tick_at") or 0)
    # Snapshot may ask for a longer poll; never below hard min_interval_s.
    poll = ai_backends.drain_every_s("governor", default=300)
    need = max(min_interval_s(), poll)
    if last and (now - last) < need:
        return False, "min_interval"
    hour = _utc_hour()
    ticks = [t for t in (state.get("ticks") or []) if isinstance(t, dict) and t.get("hour") == hour]
    if len(ticks) >= max_ticks_per_hour():
        return False, "hour_cap"
    return True, "ok"


def _governor_messages(backends_md: str, snapshot: dict[str, Any]) -> list[dict[str, str]]:
    system = (
        "You are the Clevertree backends governor. Interpret the posted ai-backends.md "
        "simplistically. Always publish a full `interpreted` object (models, rates, jobs, "
        "drain cadence, failover_order). Decide scheduled actions (cross-check completes, "
        "optional drain ops, propose patches for human approval, or skip). "
        "Reply with ONE JSON object only. "
        "Do not invent secrets, unknown ops, or extra backends. Prefer not wasting quota. "
        "Omit peers with no key from failover_order and from complete actions. "
        "Never write the comments SoT yourself — use op propose with kind/summary/path/content "
        "so an administrator can !approve in #staff."
    )
    user = (
        "## Posted ai-backends.md\n\n"
        + backends_md.strip()
        + "\n\n## Status snapshot (no secrets)\n\n"
        + json.dumps(snapshot, indent=2)
        + "\n\nEmit the plan JSON now."
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def _skip_plan(reason: str) -> dict[str, Any]:
    """Parse/brain failure: skip work; do not invent cross-check; keep last snapshot."""
    return {
        "due": False,
        "reason": reason,
        "actions": [{"op": "skip", "reason": reason}],
    }


def _run_drain(job: str, limit: int) -> dict[str, Any]:
    lim = max(1, min(20, int(limit)))
    if job == "asr":
        from clevertree_chat.live_runtime import drain_channel_asr_jobs

        rows = drain_channel_asr_jobs(limit=lim)
        return {"job": job, "count": len(rows), "results": rows[:5]}
    if job == "media_review":
        from clevertree_chat.live_runtime import drain_channel_media_review_jobs

        rows = drain_channel_media_review_jobs(limit=lim)
        return {"job": job, "count": len(rows), "results": rows[:5]}
    if job in {"investigate", "question"}:
        from clevertree_chat.live_runtime import drain_question_jobs

        rows = drain_question_jobs(limit=lim)
        return {"job": job, "count": len(rows), "results": rows[:5]}
    if job == "translate":
        from clevertree_chat import translate

        n = translate.drain_pending(max_batches=lim)
        return {"job": job, "count": int(n or 0)}
    return {"job": job, "error": "unknown_drain"}


def _run_propose(item: dict[str, Any]) -> dict[str, Any]:
    """Enqueue a SoT patch for human approval — never commit here."""
    from clevertree_chat import staff_approval

    kind = str(item.get("kind") or "protocol").strip().lower()
    if kind not in ALLOWED_PROPOSE_KINDS:
        return {"error": f"refuse_kind:{kind}"}
    summary = str(item.get("summary") or item.get("reason") or "governor propose")[:500]
    path = str(item.get("path") or "").strip().lstrip("/")
    content = str(item.get("content") or "")[:PROPOSE_CONTENT_MAX]
    writes: dict[str, str] = {}
    if path and ".." not in path and content:
        # Only allow markdown / json text protocol paths under repo root.
        if not path.endswith((".md", ".json", ".txt")):
            return {"error": f"refuse_path:{path}"}
        writes[path] = content if content.endswith("\n") else content + "\n"
    elif isinstance(item.get("writes"), dict):
        for rel, body in item["writes"].items():
            rel_s = str(rel).strip().lstrip("/")
            if not rel_s or ".." in rel_s:
                continue
            if not rel_s.endswith((".md", ".json", ".txt")):
                continue
            text = str(body)[:PROPOSE_CONTENT_MAX]
            writes[rel_s] = text if text.endswith("\n") else text + "\n"
    if not writes:
        return {"error": "propose_empty_writes"}
    row = staff_approval.enqueue(
        kind=kind,
        summary=summary,
        writes=writes,
        source="governor:propose",
        meta={"governor": True},
        announce=True,
    )
    return {"id": row.get("id"), "kind": kind, "summary": summary, "files": list(writes)}


def _execute_plan(plan: dict[str, Any]) -> dict[str, Any]:
    actions = _normalize_actions(plan)
    completes: list[dict[str, Any]] = []
    drains: list[dict[str, Any]] = []
    proposes: list[dict[str, Any]] = []
    notes: list[str] = []
    skips: list[str] = []
    call_budget = max_calls_per_tick()
    did_cross_check = False

    for item in actions:
        op = str(item.get("op") or "").strip().lower()
        if op == "skip":
            skips.append(str(item.get("reason") or "skip")[:500])
            continue
        if op == "note":
            notes.append(str(item.get("text") or "")[:NOTE_MAX])
            continue
        if op == "propose":
            try:
                proposes.append(_run_propose(item))
            except Exception as exc:
                proposes.append({"error": str(exc)[:300]})
            continue
        if op == "drain":
            if call_budget <= 0:
                skips.append("call_budget_exhausted")
                break
            job = str(item.get("job") or "").strip().lower()
            if job not in ALLOWED_DRAINS:
                skips.append(f"refuse_drain:{job}")
                continue
            if not ai_backends.job_enabled(
                "vision" if job == "media_review" else job, default=True
            ):
                skips.append(f"job_disabled:{job}")
                continue
            try:
                lim = int(item.get("limit") or 1)
            except (TypeError, ValueError):
                lim = 1
            try:
                drains.append(_run_drain(job, lim))
            except Exception as exc:
                drains.append({"job": job, "error": str(exc)[:300]})
            call_budget -= 1
            continue
        if op != "complete":
            continue
        if call_budget <= 0:
            skips.append("call_budget_exhausted")
            break
        provider = str(item.get("provider") or "").strip().lower()
        if provider not in ALLOWED_PROVIDERS:
            skips.append(f"refuse_provider:{provider}")
            continue
        prompt = str(item.get("prompt") or "").strip()[:PROMPT_MAX]
        if not prompt:
            skips.append(f"empty_prompt:{provider}")
            continue
        model = str(item.get("model") or "").strip() or None
        try:
            result = providers.complete_on_provider(
                provider,
                [{"role": "user", "content": prompt}],
                model=model,
                temperature=0.1,
                max_tokens=256,
            )
            completes.append(
                {
                    "provider": result.provider,
                    "model": result.model,
                    "text": (result.text or "")[:NOTE_MAX],
                }
            )
            did_cross_check = True
            call_budget -= 1
        except providers.ProviderError as exc:
            completes.append(
                {
                    "provider": provider,
                    "model": model or "",
                    "error": str(exc)[:400],
                    "status": exc.status,
                }
            )
            call_budget -= 1

    if not notes and completes:
        lines = []
        for c in completes:
            if c.get("error"):
                lines.append(f"- {c.get('provider')}: error {c.get('error')}")
            else:
                lines.append(f"- {c.get('provider')}: {c.get('text')}")
        notes.append("Cross-check:\n" + "\n".join(lines))
    if proposes:
        notes.append(
            "Proposals queued for #staff:\n"
            + "\n".join(
                f"- {p.get('id') or '?'}: {p.get('summary') or p.get('error')}"
                for p in proposes
            )
        )

    return {
        "due": bool(plan.get("due")),
        "reason": str(plan.get("reason") or "")[:500],
        "completes": completes,
        "drains": drains,
        "proposes": proposes,
        "notes": notes,
        "skips": skips,
        "did_cross_check": did_cross_check,
    }


def run_governor_tick(*, force: bool = False) -> dict[str, Any]:
    """One governor pass. Safe to call from the drain worker."""
    if not governor_enabled() and not force:
        return {"ok": False, "skipped": "disabled"}

    with _lock:
        now = time.time()
        state = _load_state()
        if not force:
            ok, why = _can_tick(state, now)
            if not ok:
                return {"ok": False, "skipped": why}

        backends_md = ai_backends.load_ai_backends_text()
        snapshot = status_snapshot()
        messages = _governor_messages(backends_md, snapshot)
        plan: dict[str, Any] | None = None
        governor_meta: dict[str, Any] = {}
        published = False

        try:
            brain = providers.complete_text(
                messages,
                temperature=0.1,
                max_tokens=1600,
                response_json=True,
            )
            governor_meta = {
                "provider": brain.provider,
                "model": brain.model,
                "failover": brain.failover,
            }
            plan = extract_plan_json(brain.text)
            if plan is None:
                log.warning("governor: could not parse plan JSON — skip only")
                plan = _skip_plan("parse_failed")
                governor_meta["parse"] = "failed"
            else:
                governor_meta["parse"] = "ok"
                if isinstance(plan.get("interpreted"), dict):
                    try:
                        ai_backends.save_interpreted(plan["interpreted"])
                        published = True
                    except OSError as exc:
                        log.warning("governor: could not save interpreted: %s", exc)
        except providers.ProviderError as exc:
            log.warning("governor: brain call failed (%s) — skip only", exc)
            plan = _skip_plan(f"brain_failed:{exc}")
            governor_meta = {"error": str(exc)[:300], "parse": "failed"}

        result = _execute_plan(plan or _skip_plan("empty_plan"))
        result["governor"] = governor_meta
        result["ok"] = True
        result["interpreted_published"] = published

        hour = _utc_hour()
        ticks = [t for t in (state.get("ticks") or []) if isinstance(t, dict)]
        ticks.append({"hour": hour, "at": now})
        state["ticks"] = ticks[-48:]
        state["last_tick_at"] = now
        if result.get("did_cross_check"):
            state["last_cross_check_at"] = now
        last_drain = state.get("last_drain_at")
        if not isinstance(last_drain, dict):
            last_drain = {}
        for d in result.get("drains") or []:
            if isinstance(d, dict) and d.get("job") and not d.get("error"):
                last_drain[str(d["job"])] = now
        state["last_drain_at"] = last_drain
        _save_state(state)

        note_rec = {
            "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "reason": result.get("reason"),
            "governor": governor_meta,
            "completes": result.get("completes"),
            "drains": result.get("drains"),
            "proposes": result.get("proposes"),
            "notes": result.get("notes"),
            "skips": result.get("skips"),
            "interpreted_published": published,
        }
        try:
            _append_note(note_rec)
        except OSError:
            pass

        try:
            from clevertree_chat import provider_trace

            provider_trace.record(
                kind="governor",
                topic="#ops",
                provider=str((governor_meta or {}).get("provider") or "governor"),
                model=str((governor_meta or {}).get("model") or ""),
                messages=messages,
                response_text=json.dumps(result, ensure_ascii=False)[:8000],
                recipe={"plan": plan, "caps": snapshot.get("hard_caps")},
            )
        except Exception:
            pass

        return result


def drain_governor(*, force: bool = False) -> dict[str, Any]:
    """Alias used by live_runtime drain worker / API."""
    return run_governor_tick(force=force)


def should_run_drain(job: str, *, now: float | None = None) -> bool:
    """Whether the worker should run a named backlog drain based on snapshot cadence."""
    t = time.time() if now is None else float(now)
    if job == "media_review":
        enabled = ai_backends.job_enabled("vision", default=True)
        every = ai_backends.drain_every_s("media_review", default=16)
    else:
        enabled = ai_backends.job_enabled(job, default=True)
        every = ai_backends.drain_every_s(job, default=10)
    if not enabled:
        return False
    state = _load_state()
    last_map = state.get("last_drain_at") or {}
    try:
        last = float(last_map.get(job) or 0)
    except (TypeError, ValueError):
        last = 0.0
    if last and (t - last) < every:
        return False
    return True


def mark_drain_ran(job: str, *, now: float | None = None) -> None:
    with _lock:
        state = _load_state()
        last_map = state.get("last_drain_at")
        if not isinstance(last_map, dict):
            last_map = {}
        last_map[job] = time.time() if now is None else float(now)
        state["last_drain_at"] = last_map
        _save_state(state)

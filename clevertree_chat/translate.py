"""Universal on-demand chat history translation (SQLite-cached, Groq->Bedrock).

Each ``(message_id, target_lang)`` pair is queued and cached once in
``history.sqlite`` across all visitors. Visible viewport lines are prioritized
first, drained in small JSON micro-batches with channel/SI context, and
broadcast over WebSocket (``type: "chat.translation"``).
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from clevertree_chat import history_db, quota
from clevertree_chat.chat_hub import HUB

log = logging.getLogger("clevertree.translate")

ROOT = Path(__file__).resolve().parents[1]

_LANG_NAMES = {
    "en": "English",
    "he": "Hebrew",
    "ar": "Arabic",
    "es": "Spanish",
    "fr": "French",
    "ru": "Russian",
}

_req_lock = threading.RLock()
_ip_hits: dict[str, list[float]] = {}
_si_cache: dict[str, tuple[float, str]] = {}

_worker_lock = threading.RLock()
_worker_thread: threading.Thread | None = None
_worker_stop = threading.Event()
_worker_wake = threading.Event()
_drain_mutex = threading.Lock()


def enabled() -> bool:
    raw = (os.environ.get("CLEVERTREE_TRANSLATE") or "1").strip().lower()
    return raw not in {"0", "false", "off", "no"}


def groq_translate_model() -> str:
    from clevertree_chat.providers import groq_text_model

    env = (os.environ.get("GROQ_TRANSLATE_MODEL") or groq_text_model()).strip()
    try:
        from clevertree_chat import ai_backends

        return ai_backends.model_for("translate", env_fallback=env) or env
    except Exception:
        return env


def batch_size() -> int:
    raw = (os.environ.get("CLEVERTREE_TRANSLATE_BATCH_SIZE") or "8").strip()
    try:
        return max(1, min(16, int(raw)))
    except ValueError:
        return 8


def _lang_display_name(code: str) -> str:
    c = history_db.normalize_lang(code)
    if c in _LANG_NAMES:
        return _LANG_NAMES[c]
    try:
        idx = json.loads(
            (ROOT / "fronts" / "room" / "i18n" / "index.json").read_text(encoding="utf-8")
        )
        if isinstance(idx, list):
            for row in idx:
                if isinstance(row, dict) and history_db.normalize_lang(row.get("code")) == c:
                    return str(row.get("name") or c)
    except Exception:
        pass
    return c or "English"


def check_request_rate(client_ip: str, *, limit: int = 90, window_s: float = 60.0) -> bool:
    """Per-IP guard against rapid endpoint flooding."""
    ip = (client_ip or "").strip()
    if not ip:
        return True
    now = time.time()
    cutoff = now - window_s
    with _req_lock:
        hits = [t for t in _ip_hits.get(ip, []) if t >= cutoff]
        if len(hits) >= limit:
            _ip_hits[ip] = hits
            return False
        hits.append(now)
        _ip_hits[ip] = hits
        if len(_ip_hits) > 512:
            stale = [k for k, v in _ip_hits.items() if not v or v[-1] < cutoff]
            for k in stale:
                _ip_hits.pop(k, None)
        return True


def _channel_lang_for_topic(topic: str) -> tuple[str, dict[str, Any]]:
    try:
        from clevertree_chat.irc_client import channel_for_topic
        from clevertree_chat.live_runtime import channel_info

        ch = channel_for_topic("pt", topic)
        info = channel_info(ch) or {}
        lang = history_db.normalize_lang(str(info.get("lang") or ""))
        return lang, info
    except Exception:
        return "", {}


def _fetch_si_excerpt(info: dict[str, Any], *, max_chars: int = 500) -> str:
    """Best-effort cached excerpt of the channel's SI panel markdown for terminology."""
    if os.environ.get("CLEVERTREE_TRANSLATE_FETCH_SI", "1").strip().lower() in {
        "0",
        "false",
        "no",
    }:
        return ""
    if max_chars <= 0:
        return ""
    md_path = str(info.get("si_markdown_path") or "").strip()
    origin = str(info.get("site_origin") or "").strip().rstrip("/")
    if not md_path:
        return ""
    url = md_path if md_path.startswith("http") else (f"{origin}/{md_path.lstrip('/')}" if origin else "")
    if not url.startswith("https://"):
        return ""
    now = time.time()
    with _req_lock:
        cached = _si_cache.get(url)
        if cached and (now - cached[0]) < 600:
            return cached[1][:max_chars]
    excerpt = ""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "clevertree-chat/1.0"})
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            raw = resp.read(4096).decode("utf-8", errors="replace")
            excerpt = re.sub(r"\s+", " ", raw).strip()[: max(max_chars, 500)]
    except Exception:
        excerpt = ""
    with _req_lock:
        _si_cache[url] = (now, excerpt)
    return excerpt[:max_chars]


def assemble_context(
    topic: str,
    target_lang: str,
    rows: list[dict[str, Any]],
    *,
    info: dict[str, Any] | None = None,
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Build translate messages + recipe (shared by live call and preview)."""
    from clevertree_chat import context_profile

    profile = context_profile.resolve("translate", topic)
    lang_code = history_db.normalize_lang(target_lang)
    lang_name = _lang_display_name(lang_code)
    ch_info = info if isinstance(info, dict) else (_channel_lang_for_topic(topic)[1] or {})
    ch_name = str(ch_info.get("channel") or f"#{topic}")
    ch_title = str(ch_info.get("title") or ch_info.get("seed_topic") or topic)
    repo_name = str(ch_info.get("repo") or "clevertree")

    pin_line = ""
    pin_used = False
    if profile.get("include_pin", True):
        try:
            from clevertree_chat import irc_chrome

            pin = (irc_chrome.snapshot_for_hello(topic) or {}).get("pin")
            if isinstance(pin, dict) and str(pin.get("body") or "").strip():
                pin_line = str(pin.get("body") or "").strip()[:240]
                pin_used = True
        except Exception:
            pin_line = ""

    si_max = int(profile.get("si_excerpt_chars") or 400)
    si_excerpt = _fetch_si_excerpt(ch_info, max_chars=si_max) if si_max > 0 else ""

    recent_n = int(profile.get("recent_context") or 5)
    recent_ctx: list[str] = []
    if recent_n > 0:
        try:
            from clevertree_chat import irc_log_cache

            batch_ids = {str(r.get("id") or "") for r in rows}
            fetch_n = max(recent_n + 4, 10)
            for r in irc_log_cache.recent(topic, limit=fetch_n)[-fetch_n:]:
                if str(r.get("id") or "") in batch_ids:
                    continue
                core, _, _ = history_db.split_trailing_markers(str(r.get("body") or ""))
                if core:
                    recent_ctx.append(f"<{r.get('nick') or 'anon'}> {core[:180]}")
            recent_ctx = recent_ctx[-recent_n:]
        except Exception:
            recent_ctx = []

    items = []
    for r in rows:
        core, _, _ = history_db.split_trailing_markers(str(r.get("body") or ""))
        items.append(
            {
                "id": str(r["id"]),
                "nick": str(r.get("nick") or "anon"),
                "text": core or str(r.get("body") or ""),
            }
        )

    system = (
        f"You are Clevertree SI's translator for public IRC chat rooms.\n"
        f"Translate each item's `text` accurately and naturally into {lang_name} ({lang_code}).\n"
        "Rules:\n"
        "- Preserve exact meaning, tone, questions, and practical details; never summarize, censor, or take sides.\n"
        "- Keep brand/product terms (`Clevertree`, `MyProblem`, `Networker`, `Flashback`, `IRC`, `SI`), "
        "usernames/nicks, `#channel` names, URLs, code snippets, and any `[[...]]` tags unchanged.\n"
        "- Do not add `<nick>` prefixes unless they already appear inside `text`.\n"
        f"- If an item is already natural {lang_name}, return it unchanged.\n"
        "- Respond ONLY with a valid JSON object of the exact shape:\n"
        '  {"translations": {"<id>": "<translated text>"}}\n'
        "Include every input `id` as a key in `translations`."
    )
    addendum = str(profile.get("system_addendum") or "").strip()
    if addendum:
        system = system + "\n" + addendum

    ctx_lines = [f"Channel: {ch_name} ({ch_title}) | Product: {repo_name}"]
    if pin_line:
        ctx_lines.append(f"Pinned context: {pin_line}")
    if si_excerpt:
        ctx_lines.append(f"SI panel context: {si_excerpt}")
    if recent_ctx:
        ctx_lines.append(
            "Recent room context (do not translate these):\n" + "\n".join(recent_ctx)
        )

    user = (
        "\n".join(ctx_lines)
        + f"\n\nTranslate these items into {lang_name} ({lang_code}):\n"
        + json.dumps(items, ensure_ascii=False)
    )
    recipe = {
        "profile_id": profile.get("_profile_id"),
        "pin": pin_used,
        "si_excerpt_chars": len(si_excerpt),
        "recent_n": len(recent_ctx),
        "batch_size": len(items),
        "target_lang": lang_code,
    }
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    return messages, recipe


def _build_messages(
    topic: str,
    target_lang: str,
    rows: list[dict[str, Any]],
    *,
    info: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    messages, _recipe = assemble_context(topic, target_lang, rows, info=info)
    return messages


def parse_translations_json(raw: str, expected_ids: list[str]) -> dict[str, str]:
    text = (raw or "").strip()
    if not text:
        return {}
    # Strip markdown code fences if a provider wrapped JSON.
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text).strip()
    data: Any = None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            try:
                data = json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                return {}
    if not isinstance(data, dict):
        return {}
    mapping = data.get("translations") if isinstance(data.get("translations"), dict) else data
    if not isinstance(mapping, dict):
        return {}
    out: dict[str, str] = {}
    for mid in expected_ids:
        val = mapping.get(mid)
        if isinstance(val, str) and val.strip():
            out[mid] = val.strip()
    return out


def request_translations(
    topic: str,
    *,
    message_ids: list[Any],
    target_lang: str,
    client_ip: str = "",
) -> dict[str, Any]:
    """Validate, return SQLite cache hits immediately, and enqueue misses."""
    if not enabled():
        return {"ok": False, "error": "translation_disabled"}
    if not check_request_rate(client_ip):
        return {"ok": False, "error": "rate_limited"}
    lang = history_db.normalize_lang(target_lang)
    if not lang or lang not in history_db.supported_langs():
        raise ValueError("unsupported_lang")
    ids = [str(x or "").strip() for x in (message_ids or []) if str(x or "").strip()]
    # Cap per request (room/MCP share this); worker still batches further.
    ids = ids[:16]
    t = str(topic or "").strip().lower() or "web"
    # Ensure ring is hydrated into SQLite before lookup.
    try:
        from clevertree_chat import irc_log_cache

        irc_log_cache.recent(t, limit=50)
    except Exception:
        pass
    ch_lang, _ = _channel_lang_for_topic(t)
    result = history_db.enqueue_or_get_translations(
        t,
        ids,
        lang,
        channel_lang=ch_lang,
    )
    if result.get("newly_enqueued") or result.get("queued"):
        kick_translate_drain()
    return {
        "ok": True,
        "topic": t,
        "target_lang": lang,
        "cached": result["cached"],
        "queued": result["queued"],
        "same_lang": result["same_lang"],
    }


def translation_status(
    *,
    message_ids: list[Any],
    target_lang: str,
) -> dict[str, Any]:
    """Status-only lookup for reconnect / MCP — never enqueues."""
    lang = history_db.normalize_lang(target_lang)
    if not lang or lang not in history_db.supported_langs():
        raise ValueError("unsupported_lang")
    ids = [str(x or "").strip() for x in (message_ids or []) if str(x or "").strip()]
    res = history_db.translation_status(ids, lang)
    cached: dict[str, Any] = {}
    same_lang: list[str] = []
    queued: list[str] = []
    failed: list[str] = []
    missing: list[str] = []
    for mid, entry in (res.get("statuses") or {}).items():
        st = str(entry.get("status") or "")
        if st == "ready" and entry.get("text"):
            cached[mid] = {
                "text": entry["text"],
                "provider": entry.get("provider") or "",
                "model": entry.get("model") or "",
                "thumbs_up": entry.get("thumbs_up") or 0,
                "thumbs_down": entry.get("thumbs_down") or 0,
            }
        elif st == "same_lang":
            same_lang.append(mid)
        elif st in {"pending", "leased"}:
            queued.append(mid)
        elif st == "failed":
            failed.append(mid)
        else:
            missing.append(mid)
    return {
        "ok": True,
        "target_lang": lang,
        "statuses": res.get("statuses") or {},
        "cached": cached,
        "same_lang": same_lang,
        "queued": queued,
        "failed": failed,
        "missing": missing,
        "enabled": enabled(),
    }


def submit_feedback(
    *,
    topic: str,
    message_id: str,
    target_lang: str,
    vote: int,
    visitor: str = "",
    client_ip: str = "",
) -> dict[str, Any]:
    ukey = history_db.derive_user_key(visitor=visitor, client_ip=client_ip)
    res = history_db.record_feedback(
        topic=str(topic or "").strip().lower(),
        message_id=message_id,
        target_lang=target_lang,
        user_key=ukey,
        vote=int(vote),
    )
    if res.get("ok") and topic:
        HUB.broadcast(
            topic,
            {
                "type": "chat.translation_feedback",
                "topic": topic,
                "message_id": res["message_id"],
                "target_lang": res["target_lang"],
                "thumbs_up": res["thumbs_up"],
                "thumbs_down": res["thumbs_down"],
            },
        )
    return res


def drain_one_batch() -> dict[str, Any] | None:
    """Lease and translate one ``(topic, target_lang)`` micro-batch."""
    from clevertree_chat import providers

    if not enabled():
        return None
    if history_db.pending_count() == 0:
        return None

    has_groq = bool(providers.groq_api_key())
    has_bedrock = providers.bedrock_configured()
    if not has_groq and not has_bedrock:
        return {"ok": False, "reason": "awaiting_provider", "pending": True}

    use_bedrock_direct = False
    if has_groq:
        gate = quota.consume_translate()
        if not gate["ok"]:
            if has_bedrock and providers.failover_enabled():
                use_bedrock_direct = True
            else:
                return {
                    "ok": False,
                    "reason": gate.get("reason") or "soft_cap",
                    "retry_after_s": gate.get("retry_after_s") or 15,
                    "pending": True,
                }

    leased = history_db.lease_pending_batch(limit=batch_size())
    if leased is None:
        return None
    topic, target_lang, rows = leased
    ids = [str(r["id"]) for r in rows]
    _, info = _channel_lang_for_topic(topic)
    messages, recipe = assemble_context(topic, target_lang, rows, info=info)
    char_budget = sum(len(str(r.get("body") or "")) for r in rows)
    max_toks = min(3200, max(700, char_budget * 3 + 450))

    from clevertree_chat import provider_trace

    t0 = time.monotonic()
    try:
        if use_bedrock_direct:
            completion = providers.complete_bedrock(
                messages,
                temperature=0.1,
                max_tokens=max_toks,
            )
        else:
            completion = providers.complete_text(
                messages,
                groq_model=groq_translate_model(),
                temperature=0.1,
                max_tokens=max_toks,
                response_json=True,
            )
    except providers.ProviderError as exc:
        err_str = str(exc)
        provider_trace.record(
            kind="translate",
            topic=topic,
            messages=messages,
            recipe=recipe,
            provider=exc.provider or "",
            error=err_str,
            latency_ms=round((time.monotonic() - t0) * 1000, 1),
            meta={"ids": ids, "target_lang": target_lang},
        )
        if providers.is_rate_limit_error(exc.status, err_str):
            wait = providers.parse_retry_after_s(err_str, default=15.0)
            quota.set_translate_cooldown(wait)
            history_db.defer_leased(ids, target_lang, retry_after_s=wait, error=err_str)
            return {
                "ok": False,
                "topic": topic,
                "target_lang": target_lang,
                "reason": "rate_limited",
                "retry_after_s": wait,
                "pending": True,
            }
        history_db.fail_leased(ids, target_lang, error=err_str)
        return {
            "ok": False,
            "topic": topic,
            "target_lang": target_lang,
            "reason": err_str[:200],
        }
    except Exception as exc:
        provider_trace.record(
            kind="translate",
            topic=topic,
            messages=messages,
            recipe=recipe,
            error=str(exc),
            latency_ms=round((time.monotonic() - t0) * 1000, 1),
            meta={"ids": ids, "target_lang": target_lang},
        )
        history_db.fail_leased(ids, target_lang, error=str(exc))
        return {
            "ok": False,
            "topic": topic,
            "target_lang": target_lang,
            "reason": str(exc)[:200],
        }

    provider_trace.record(
        kind="translate",
        topic=topic,
        messages=messages,
        recipe=recipe,
        provider=completion.provider,
        model=completion.model,
        failover=bool(getattr(completion, "failover", False)),
        response_text=completion.text or "",
        latency_ms=round((time.monotonic() - t0) * 1000, 1),
        meta={"ids": ids, "target_lang": target_lang},
    )

    parsed = parse_translations_json(completion.text, ids)
    # Single-line fallback if the model returned plain translated text instead of JSON for 1 item.
    if not parsed and len(ids) == 1:
        plain = (completion.text or "").strip()
        if plain and not plain.startswith("{"):
            parsed = {ids[0]: plain}

    saved = history_db.complete_translations(
        target_lang,
        parsed,
        provider=completion.provider,
        model=completion.model,
    )
    missing = [mid for mid in ids if mid not in saved]
    if missing:
        history_db.fail_leased(missing, target_lang, error="missing_in_provider_json")

    if saved:
        HUB.broadcast(
            topic,
            {
                "type": "chat.translation",
                "topic": topic,
                "target_lang": target_lang,
                "translations": saved,
            },
        )
    return {
        "ok": bool(saved),
        "topic": topic,
        "target_lang": target_lang,
        "translated": len(saved),
        "missing": len(missing),
        "provider": completion.provider,
        "model": completion.model,
        "failover": completion.failover,
    }


def drain_pending(*, max_batches: int = 4) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    try:
        from clevertree_chat import ai_backends

        if not ai_backends.job_enabled("translate", default=True):
            return results
    except Exception:
        pass
    if not _drain_mutex.acquire(blocking=False):
        return results
    try:
        for _ in range(max(1, int(max_batches or 1))):
            res = drain_one_batch()
            if res is None:
                break
            results.append(res)
            if res.get("pending"):
                break
    finally:
        _drain_mutex.release()
    return results


def kick_translate_drain() -> None:
    _worker_wake.set()


def start_translate_worker(coalesce_s: float = 0.18) -> None:
    global _worker_thread
    with _worker_lock:
        if _worker_thread and _worker_thread.is_alive():
            return
        _worker_stop.clear()

        def loop() -> None:
            while not _worker_stop.is_set():
                _worker_wake.wait(timeout=3.0)
                if _worker_stop.is_set():
                    break
                if _worker_wake.is_set():
                    # Short coalesce window so viewport line bursts merge into one Groq batch.
                    _worker_stop.wait(coalesce_s)
                    _worker_wake.clear()
                try:
                    if history_db.pending_count() > 0:
                        drain_pending(max_batches=4)
                except Exception as exc:
                    log.debug("translate worker error: %s", exc)

        _worker_thread = threading.Thread(
            target=loop, name="clevertree-translate", daemon=True
        )
        _worker_thread.start()


def stop_translate_worker() -> None:
    _worker_stop.set()
    _worker_wake.set()

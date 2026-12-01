"""Posted AI backends protocol (markdown) + interpreted runtime snapshot.

Default prose: docs/ai-backends.md. Host override: var/…/ai-backends.md.
Governor publishes var/…/governor/interpreted.json for runners.
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any

from clevertree_chat.irc_log_cache import live_root

log = logging.getLogger("clevertree.ai_backends")

INTERPRETED_VERSION = 1
STALE_TTL_S = 24 * 3600

_FALLBACK_TEXT = """# AI backends protocol (posted)

Prefer bedrock, then groq, then akamai for text. Governor replies with one JSON fence
including an interpreted object. Cross-check about twice per UTC day. Do not put API keys here.
"""

DEFAULT_INTERPRETED: dict[str, Any] = {
    "failover_order": ["bedrock", "groq", "akamai"],
    "models": {
        "text": "openai/gpt-oss-20b",
        "translate": "openai/gpt-oss-20b",
        "whisper": "whisper-large-v3-turbo",
        "vision": "qwen/qwen3.8-27b",
        "akamai": "qwen3.5-9b",
        "bedrock": "us.anthropic.claude-haiku-4-5-20251001-v1:0",
    },
    "rates": {
        "investigate_daily_max": 48,
        "investigate_cooldown_s": 600,
        "asr_soft_rpd": 1500,
        "asr_soft_rpm": 15,
        "vision_soft_rpd": 200,
        "vision_soft_rpm": 4,
        "translate_soft_rpd": 600,
        "translate_soft_rpm": 12,
    },
    "jobs": {
        "question": {
            "enabled": True,
            "reply_shape": (
                "Read-only Q&A JSON: on_topic/off_topic, brief irc_summary, "
                "markdown Summary+Details; recommend FAQ permanence or new group only when warranted."
            ),
        },
        "investigate": {
            "enabled": True,
            "reply_shape": (
                "Alias of question — same read-only Q&A JSON shape."
            ),
        },
        "translate": {
            "enabled": True,
            "reply_shape": "Faithful short translations only.",
        },
        "asr": {"enabled": True},
        "vision": {"enabled": True},
        "cross_check": {"enabled": True, "min_hours": 10},
    },
    "drain": {
        "asr_every_s": 10,
        "media_review_every_s": 16,
        "investigate_every_s": 14,
        "question_every_s": 14,
        "translate_every_s": 6,
        "governor_poll_s": 300,
    },
}


def bundled_ai_backends_path() -> Path:
    return Path(__file__).resolve().parent.parent / "docs" / "ai-backends.md"


def host_ai_backends_path() -> Path:
    return live_root() / "ai-backends.md"


def governor_dir() -> Path:
    path = live_root() / "governor"
    path.mkdir(parents=True, exist_ok=True)
    return path


def interpreted_path() -> Path:
    return governor_dir() / "interpreted.json"


def default_ai_backends_text() -> str:
    path = bundled_ai_backends_path()
    if path.is_file():
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            pass
    return _FALLBACK_TEXT


def load_ai_backends_text() -> str:
    """Host override wins; else bundled docs/ai-backends.md."""
    override = host_ai_backends_path()
    if override.is_file():
        try:
            text = override.read_text(encoding="utf-8")
            if text.strip():
                return text
        except OSError:
            pass
    return default_ai_backends_text()


def _int_env(name: str, default: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        return max(0, int(raw))
    except ValueError:
        return default


def env_rate_ceilings() -> dict[str, int]:
    """Hard ceilings — snapshot rates cannot exceed these."""
    return {
        "investigate_daily_max": _int_env("CLEVERTREE_INVESTIGATE_DAILY_MAX", 48),
        "investigate_cooldown_s": _int_env("CLEVERTREE_INVESTIGATE_COOLDOWN_S", 600),
        "asr_soft_rpd": _int_env("CLEVERTREE_ASR_SOFT_RPD", 1500),
        "asr_soft_rpm": _int_env("CLEVERTREE_ASR_SOFT_RPM", 15),
        "vision_soft_rpd": _int_env("CLEVERTREE_VISION_SOFT_RPD", 200),
        "vision_soft_rpm": _int_env("CLEVERTREE_VISION_SOFT_RPM", 4),
        "translate_soft_rpd": _int_env("CLEVERTREE_TRANSLATE_SOFT_RPD", 600),
        "translate_soft_rpm": _int_env("CLEVERTREE_TRANSLATE_SOFT_RPM", 12),
    }


def _clamp_int(value: Any, ceiling: int, default: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = default
    n = max(0, n)
    if ceiling > 0:
        n = min(n, ceiling)
    return n


def normalize_interpreted(raw: Any) -> dict[str, Any]:
    """Sanitize governor `interpreted` object; apply env ceilings to rates."""
    base = json.loads(json.dumps(DEFAULT_INTERPRETED))  # deep copy
    if not isinstance(raw, dict):
        return base
    ceilings = env_rate_ceilings()

    order = raw.get("failover_order")
    if isinstance(order, list):
        cleaned = []
        for p in order:
            name = str(p or "").strip().lower()
            if name in {"groq", "akamai", "bedrock"} and name not in cleaned:
                cleaned.append(name)
        if cleaned:
            base["failover_order"] = cleaned

    models = raw.get("models")
    if isinstance(models, dict):
        for key in base["models"]:
            val = models.get(key)
            if isinstance(val, str) and val.strip():
                base["models"][key] = val.strip()[:120]

    rates_in = raw.get("rates") if isinstance(raw.get("rates"), dict) else {}
    rates_out = dict(base["rates"])
    for key, default in list(rates_out.items()):
        ceiling = ceilings.get(key, default)
        rates_out[key] = _clamp_int(rates_in.get(key, default), ceiling, default)
    base["rates"] = rates_out

    jobs_in = raw.get("jobs") if isinstance(raw.get("jobs"), dict) else {}
    jobs_out = dict(base["jobs"])
    for job_name, job_default in list(jobs_out.items()):
        src = jobs_in.get(job_name)
        if not isinstance(src, dict):
            continue
        merged = dict(job_default)
        if "enabled" in src:
            merged["enabled"] = bool(src.get("enabled"))
        if isinstance(src.get("reply_shape"), str) and src["reply_shape"].strip():
            merged["reply_shape"] = src["reply_shape"].strip()[:2000]
        if "min_hours" in src:
            try:
                merged["min_hours"] = max(0, int(src.get("min_hours")))
            except (TypeError, ValueError):
                pass
        jobs_out[job_name] = merged
    base["jobs"] = jobs_out

    drain_in = raw.get("drain") if isinstance(raw.get("drain"), dict) else {}
    drain_out = dict(base["drain"])
    for key, default in list(drain_out.items()):
        try:
            n = int(drain_in.get(key, default))
        except (TypeError, ValueError):
            n = default
        # Bound cadence: at least 2s, at most 1 day.
        drain_out[key] = max(2, min(86400, n))
    base["drain"] = drain_out
    return base


def save_interpreted(interpreted: dict[str, Any]) -> dict[str, Any]:
    """Persist normalized snapshot. Returns the envelope written."""
    body = normalize_interpreted(interpreted)
    envelope = {
        "version": INTERPRETED_VERSION,
        "ts": time.time(),
        "ts_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "interpreted": body,
    }
    path = interpreted_path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(envelope, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    return envelope


def load_interpreted(*, max_age_s: float = STALE_TTL_S) -> dict[str, Any] | None:
    """Return normalized interpreted body if fresh; else None (use env defaults)."""
    path = interpreted_path()
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    ts = data.get("ts")
    try:
        age = time.time() - float(ts or 0)
    except (TypeError, ValueError):
        return None
    if age < 0 or age > float(max_age_s):
        log.info("interpreted snapshot stale age=%.0fs", age)
        return None
    body = data.get("interpreted")
    return normalize_interpreted(body)


def job_enabled(name: str, *, default: bool = True) -> bool:
    snap = load_interpreted()
    if not snap:
        return default
    job = (snap.get("jobs") or {}).get(name) or {}
    if "enabled" not in job:
        return default
    return bool(job.get("enabled"))


def job_reply_shape(name: str) -> str:
    snap = load_interpreted()
    if not snap:
        return str((DEFAULT_INTERPRETED["jobs"].get(name) or {}).get("reply_shape") or "")
    job = (snap.get("jobs") or {}).get(name) or {}
    return str(job.get("reply_shape") or "").strip()


def drain_every_s(name: str, *, default: int) -> int:
    """Seconds between named drains from snapshot (or default)."""
    snap = load_interpreted()
    key = {
        "asr": "asr_every_s",
        "media_review": "media_review_every_s",
        "investigate": "investigate_every_s",
        "question": "question_every_s",
        "translate": "translate_every_s",
        "governor": "governor_poll_s",
    }.get(name)
    if not key:
        return default
    if not snap:
        return int((DEFAULT_INTERPRETED["drain"].get(key) or default))
    try:
        return max(2, int((snap.get("drain") or {}).get(key) or default))
    except (TypeError, ValueError):
        return default


def rate_hint(name: str, *, env_ceiling: int, default: int) -> int:
    """min(snapshot rate, env ceiling)."""
    snap = load_interpreted()
    if not snap:
        return min(env_ceiling, default) if env_ceiling > 0 else default
    rates = snap.get("rates") or {}
    try:
        n = int(rates.get(name, default))
    except (TypeError, ValueError):
        n = default
    n = max(0, n)
    if env_ceiling > 0:
        n = min(n, env_ceiling)
    return n


def failover_order() -> list[str]:
    snap = load_interpreted()
    if snap and isinstance(snap.get("failover_order"), list) and snap["failover_order"]:
        return list(snap["failover_order"])
    return list(DEFAULT_INTERPRETED["failover_order"])


def model_for(kind: str, *, env_fallback: str) -> str:
    snap = load_interpreted()
    if snap:
        models = snap.get("models") or {}
        val = models.get(kind)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return (env_fallback or "").strip()

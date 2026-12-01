"""Soft Free-tier budgets in front of Groq hard limits.

Counters live under var/clevertree-live/quota/ (host disk, not git).
"""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from clevertree_chat.irc_log_cache import live_root

_lock = threading.RLock()


def _utc_day() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def quota_dir() -> Path:
    path = live_root() / "quota"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _day_path() -> Path:
    return quota_dir() / f"{_utc_day()}.json"


def _load() -> dict[str, Any]:
    path = _day_path()
    if not path.is_file():
        return {
            "day": _utc_day(),
            "investigate": {"total": 0, "channels": {}},
            "asr": {"total": 0, "minute": {}},
            "vision": {"total": 0, "minute": {}, "cooldown_until": 0},
            "translate": {"total": 0, "minute": {}, "cooldown_until": 0},
        }
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("day", _utc_day())
    data.setdefault("investigate", {"total": 0, "channels": {}})
    data.setdefault("asr", {"total": 0, "minute": {}})
    data.setdefault("vision", {"total": 0, "minute": {}, "cooldown_until": 0})
    data.setdefault("translate", {"total": 0, "minute": {}, "cooldown_until": 0})
    inv = data["investigate"]
    if not isinstance(inv, dict):
        inv = {"total": 0, "channels": {}}
        data["investigate"] = inv
    inv.setdefault("total", 0)
    inv.setdefault("channels", {})
    asr = data["asr"]
    if not isinstance(asr, dict):
        asr = {"total": 0, "minute": {}}
        data["asr"] = asr
    asr.setdefault("total", 0)
    asr.setdefault("minute", {})
    vision = data["vision"]
    if not isinstance(vision, dict):
        vision = {"total": 0, "minute": {}, "cooldown_until": 0}
        data["vision"] = vision
    vision.setdefault("total", 0)
    vision.setdefault("minute", {})
    vision.setdefault("cooldown_until", 0)
    translate = data["translate"]
    if not isinstance(translate, dict):
        translate = {"total": 0, "minute": {}, "cooldown_until": 0}
        data["translate"] = translate
    translate.setdefault("total", 0)
    translate.setdefault("minute", {})
    translate.setdefault("cooldown_until", 0)
    return data


def _save(data: dict[str, Any]) -> None:
    path = _day_path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _int_env(name: str, default: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        return max(0, int(raw))
    except ValueError:
        return default


def investigate_cooldown_s() -> int:
    ceiling = _int_env("CLEVERTREE_INVESTIGATE_COOLDOWN_S", 600)
    try:
        from clevertree_chat import ai_backends

        return ai_backends.rate_hint(
            "investigate_cooldown_s", env_ceiling=ceiling, default=600
        )
    except Exception:
        return ceiling


def investigate_daily_max() -> int:
    ceiling = _int_env("CLEVERTREE_INVESTIGATE_DAILY_MAX", 48)
    try:
        from clevertree_chat import ai_backends

        return ai_backends.rate_hint(
            "investigate_daily_max", env_ceiling=ceiling, default=48
        )
    except Exception:
        return ceiling


def asr_soft_rpd() -> int:
    ceiling = _int_env("CLEVERTREE_ASR_SOFT_RPD", 1500)
    try:
        from clevertree_chat import ai_backends

        return ai_backends.rate_hint("asr_soft_rpd", env_ceiling=ceiling, default=1500)
    except Exception:
        return ceiling


def asr_soft_rpm() -> int:
    ceiling = _int_env("CLEVERTREE_ASR_SOFT_RPM", 15)
    try:
        from clevertree_chat import ai_backends

        return ai_backends.rate_hint("asr_soft_rpm", env_ceiling=ceiling, default=15)
    except Exception:
        return ceiling


def vision_soft_rpd() -> int:
    # Free-tier qwen ITPM is tight (~7k); keep day volume modest.
    ceiling = _int_env("CLEVERTREE_VISION_SOFT_RPD", 200)
    try:
        from clevertree_chat import ai_backends

        return ai_backends.rate_hint(
            "vision_soft_rpd", env_ceiling=ceiling, default=200
        )
    except Exception:
        return ceiling


def vision_soft_rpm() -> int:
    ceiling = _int_env("CLEVERTREE_VISION_SOFT_RPM", 4)
    try:
        from clevertree_chat import ai_backends

        return ai_backends.rate_hint("vision_soft_rpm", env_ceiling=ceiling, default=4)
    except Exception:
        return ceiling


def vision_cooldown_floor_s() -> float:
    return float(_int_env("CLEVERTREE_VISION_COOLDOWN_FLOOR_S", 20))


def translate_soft_rpd() -> int:
    # Leave room under Groq Free-tier 1,000 RPD for !investigate and bursts.
    ceiling = _int_env("CLEVERTREE_TRANSLATE_SOFT_RPD", 600)
    try:
        from clevertree_chat import ai_backends

        return ai_backends.rate_hint(
            "translate_soft_rpd", env_ceiling=ceiling, default=600
        )
    except Exception:
        return ceiling


def translate_soft_rpm() -> int:
    # Leave room under Groq Free-tier 30 RPM (and 8K TPM).
    ceiling = _int_env("CLEVERTREE_TRANSLATE_SOFT_RPM", 12)
    try:
        from clevertree_chat import ai_backends

        return ai_backends.rate_hint(
            "translate_soft_rpm", env_ceiling=ceiling, default=12
        )
    except Exception:
        return ceiling


def translate_cooldown_floor_s() -> float:
    return float(_int_env("CLEVERTREE_TRANSLATE_COOLDOWN_FLOOR_S", 10))


def check_investigate(topic: str) -> dict[str, Any]:
    """Return {ok, reason, retry_after_s, remaining_day, message} without consuming."""
    t = (topic or "").strip().lower() or "ga-general"
    cooldown = investigate_cooldown_s()
    daily_max = investigate_daily_max()
    with _lock:
        data = _load()
        inv = data["investigate"]
        total = int(inv.get("total") or 0)
        channels = inv.get("channels") or {}
        if not isinstance(channels, dict):
            channels = {}
        ch = channels.get(t) if isinstance(channels.get(t), dict) else {}
        last_ts = float(ch.get("last_ts") or 0)
        now = time.time()
        remaining_day = max(0, daily_max - total)
        if daily_max and total >= daily_max:
            return {
                "ok": False,
                "reason": "daily_max",
                "retry_after_s": None,
                "remaining_day": 0,
                "message": (
                    f"SI: investigate daily Free-tier budget used ({daily_max}/day). "
                    "Try again tomorrow UTC."
                ),
            }
        if cooldown and last_ts and (now - last_ts) < cooldown:
            left = int(cooldown - (now - last_ts))
            mins = max(1, (left + 59) // 60)
            return {
                "ok": False,
                "reason": "cooldown",
                "retry_after_s": left,
                "remaining_day": remaining_day,
                "message": (
                    f"SI: investigate cooling down ({mins}m left) — Free-tier budget."
                ),
            }
        return {
            "ok": True,
            "reason": "",
            "retry_after_s": 0,
            "remaining_day": remaining_day,
            "message": "",
        }


def consume_investigate(topic: str) -> dict[str, Any]:
    """Atomically check + consume one investigate slot."""
    t = (topic or "").strip().lower() or "ga-general"
    with _lock:
        gate = check_investigate(t)
        if not gate["ok"]:
            return gate
        data = _load()
        inv = data["investigate"]
        channels = inv.setdefault("channels", {})
        if not isinstance(channels, dict):
            channels = {}
            inv["channels"] = channels
        ch = channels.get(t)
        if not isinstance(ch, dict):
            ch = {}
        now = time.time()
        ch["last_ts"] = now
        ch["count"] = int(ch.get("count") or 0) + 1
        channels[t] = ch
        inv["total"] = int(inv.get("total") or 0) + 1
        _save(data)
        remaining = max(0, investigate_daily_max() - int(inv["total"]))
        return {
            "ok": True,
            "reason": "",
            "retry_after_s": 0,
            "remaining_day": remaining,
            "message": "",
        }


def check_asr() -> dict[str, Any]:
    """Soft ASR gate (RPM + RPD). Does not consume."""
    rpd = asr_soft_rpd()
    rpm = asr_soft_rpm()
    minute_key = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")
    with _lock:
        data = _load()
        asr = data["asr"]
        total = int(asr.get("total") or 0)
        minute = asr.get("minute") or {}
        if not isinstance(minute, dict):
            minute = {}
        # prune old minute buckets
        keep = {k: v for k, v in minute.items() if str(k) >= minute_key[:-1]}  # rough
        # Keep only last 3 minute keys
        keys = sorted(str(k) for k in minute.keys())[-3:]
        minute = {k: minute[k] for k in keys if k in minute}
        asr["minute"] = minute
        cur = int(minute.get(minute_key) or 0)
        if rpd and total >= rpd:
            return {
                "ok": False,
                "reason": "asr_daily_soft",
                "message": f"ASR soft daily cap ({rpd})",
            }
        if rpm and cur >= rpm:
            return {
                "ok": False,
                "reason": "asr_rpm_soft",
                "message": f"ASR soft RPM cap ({rpm})",
            }
        return {"ok": True, "reason": "", "message": ""}


def consume_asr() -> dict[str, Any]:
    gate = check_asr()
    if not gate["ok"]:
        return gate
    minute_key = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")
    with _lock:
        data = _load()
        asr = data["asr"]
        minute = asr.setdefault("minute", {})
        if not isinstance(minute, dict):
            minute = {}
            asr["minute"] = minute
        minute[minute_key] = int(minute.get(minute_key) or 0) + 1
        asr["total"] = int(asr.get("total") or 0) + 1
        # prune
        keys = sorted(str(k) for k in minute.keys())[-5:]
        asr["minute"] = {k: minute[k] for k in keys if k in minute}
        _save(data)
        return {"ok": True, "reason": "", "message": ""}


def check_vision() -> dict[str, Any]:
    """Soft vision gate (cooldown + RPM + RPD). Does not consume."""
    rpd = vision_soft_rpd()
    rpm = vision_soft_rpm()
    minute_key = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")
    now = time.time()
    with _lock:
        data = _load()
        vision = data["vision"]
        cool = float(vision.get("cooldown_until") or 0)
        if cool and now < cool:
            left = int(cool - now)
            return {
                "ok": False,
                "reason": "vision_cooldown",
                "retry_after_s": left,
                "message": f"Vision cooling down ({left}s) after Groq rate-limit",
            }
        total = int(vision.get("total") or 0)
        minute = vision.get("minute") or {}
        if not isinstance(minute, dict):
            minute = {}
        keys = sorted(str(k) for k in minute.keys())[-3:]
        minute = {k: minute[k] for k in keys if k in minute}
        vision["minute"] = minute
        cur = int(minute.get(minute_key) or 0)
        if rpd and total >= rpd:
            return {
                "ok": False,
                "reason": "vision_daily_soft",
                "retry_after_s": None,
                "message": f"Vision soft daily cap ({rpd})",
            }
        if rpm and cur >= rpm:
            return {
                "ok": False,
                "reason": "vision_rpm_soft",
                "retry_after_s": 60 - int(now) % 60,
                "message": f"Vision soft RPM cap ({rpm})",
            }
        return {"ok": True, "reason": "", "retry_after_s": 0, "message": ""}


def consume_vision() -> dict[str, Any]:
    gate = check_vision()
    if not gate["ok"]:
        return gate
    minute_key = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")
    with _lock:
        data = _load()
        vision = data["vision"]
        minute = vision.setdefault("minute", {})
        if not isinstance(minute, dict):
            minute = {}
            vision["minute"] = minute
        minute[minute_key] = int(minute.get(minute_key) or 0) + 1
        vision["total"] = int(vision.get("total") or 0) + 1
        keys = sorted(str(k) for k in minute.keys())[-5:]
        vision["minute"] = {k: minute[k] for k in keys if k in minute}
        _save(data)
        return {"ok": True, "reason": "", "message": ""}


def set_vision_cooldown(retry_after_s: float) -> float:
    """Extend global vision cooldown (monotonic). Returns absolute until-ts."""
    floor = vision_cooldown_floor_s()
    wait = max(floor, float(retry_after_s or 0))
    until = time.time() + wait
    with _lock:
        data = _load()
        vision = data["vision"]
        prev = float(vision.get("cooldown_until") or 0)
        vision["cooldown_until"] = max(prev, until)
        _save(data)
        return float(vision["cooldown_until"])


def check_translate() -> dict[str, Any]:
    """Soft translation gate (cooldown + RPM + RPD). Does not consume."""
    rpd = translate_soft_rpd()
    rpm = translate_soft_rpm()
    minute_key = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")
    now = time.time()
    with _lock:
        data = _load()
        tr = data["translate"]
        cool = float(tr.get("cooldown_until") or 0)
        if cool and now < cool:
            left = max(1, int(cool - now))
            return {
                "ok": False,
                "reason": "translate_cooldown",
                "retry_after_s": left,
                "message": f"Translate cooling down ({left}s) after Groq rate-limit",
            }
        total = int(tr.get("total") or 0)
        minute = tr.get("minute") or {}
        if not isinstance(minute, dict):
            minute = {}
        keys = sorted(str(k) for k in minute.keys())[-3:]
        minute = {k: minute[k] for k in keys if k in minute}
        tr["minute"] = minute
        cur = int(minute.get(minute_key) or 0)
        if rpd and total >= rpd:
            return {
                "ok": False,
                "reason": "translate_daily_soft",
                "retry_after_s": 300,
                "message": f"Translate soft daily cap ({rpd})",
            }
        if rpm and cur >= rpm:
            return {
                "ok": False,
                "reason": "translate_rpm_soft",
                "retry_after_s": max(2, 60 - int(now) % 60),
                "message": f"Translate soft RPM cap ({rpm})",
            }
        return {"ok": True, "reason": "", "retry_after_s": 0, "message": ""}


def consume_translate() -> dict[str, Any]:
    gate = check_translate()
    if not gate["ok"]:
        return gate
    minute_key = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")
    with _lock:
        data = _load()
        tr = data["translate"]
        minute = tr.setdefault("minute", {})
        if not isinstance(minute, dict):
            minute = {}
            tr["minute"] = minute
        minute[minute_key] = int(minute.get(minute_key) or 0) + 1
        tr["total"] = int(tr.get("total") or 0) + 1
        keys = sorted(str(k) for k in minute.keys())[-5:]
        tr["minute"] = {k: minute[k] for k in keys if k in minute}
        _save(data)
        return {"ok": True, "reason": "", "retry_after_s": 0, "message": ""}


def set_translate_cooldown(retry_after_s: float) -> float:
    """Extend global translation cooldown (monotonic). Returns absolute until-ts."""
    floor = translate_cooldown_floor_s()
    wait = max(floor, float(retry_after_s or 0))
    until = time.time() + wait
    with _lock:
        data = _load()
        tr = data["translate"]
        prev = float(tr.get("cooldown_until") or 0)
        tr["cooldown_until"] = max(prev, until)
        _save(data)
        return float(tr["cooldown_until"])


def status() -> dict[str, Any]:
    with _lock:
        data = _load()
        inv = data.get("investigate") or {}
        asr = data.get("asr") or {}
        vision = data.get("vision") or {}
        tr = data.get("translate") or {}
        cool = float(vision.get("cooldown_until") or 0)
        tr_cool = float(tr.get("cooldown_until") or 0)
        now = time.time()
        return {
            "day": data.get("day") or _utc_day(),
            "investigate": {
                "total": int(inv.get("total") or 0),
                "daily_max": investigate_daily_max(),
                "cooldown_s": investigate_cooldown_s(),
                "channels": inv.get("channels") or {},
            },
            "asr": {
                "total": int(asr.get("total") or 0),
                "soft_rpd": asr_soft_rpd(),
                "soft_rpm": asr_soft_rpm(),
            },
            "vision": {
                "total": int(vision.get("total") or 0),
                "soft_rpd": vision_soft_rpd(),
                "soft_rpm": vision_soft_rpm(),
                "cooldown_until": cool,
                "cooldown_remaining_s": max(0, int(cool - now)) if cool else 0,
                "model_default": "qwen/qwen3.8-27b",
            },
            "translate": {
                "total": int(tr.get("total") or 0),
                "soft_rpd": translate_soft_rpd(),
                "soft_rpm": translate_soft_rpm(),
                "cooldown_until": tr_cool,
                "cooldown_remaining_s": max(0, int(tr_cool - now)) if tr_cool else 0,
            },
        }

"""Per-channel context profiles for SI provider prompts.

Resolution: built-in defaults → host-disk global overrides → per-topic overrides.
Ops edit files under ``var/clevertree-live/context-profiles/``; SI never auto-mints.
"""

from __future__ import annotations

import json
import logging
import os
from copy import deepcopy
from pathlib import Path
from typing import Any

from clevertree_chat.irc_log_cache import live_root

log = logging.getLogger("clevertree.context_profile")

DEFAULTS: dict[str, dict[str, Any]] = {
    "investigate": {
        "recent_lines": 30,
        "max_chars": 6000,
        "include_pin": True,
        "include_abuse_cues": True,
        "include_si_panel": False,
        "system_addendum": "",
    },
    "translate": {
        "recent_context": 5,
        "si_excerpt_chars": 400,
        "include_pin": True,
        "system_addendum": "",
    },
    "media_review": {
        "system_addendum": "",
    },
}


def profiles_dir() -> Path:
    path = live_root() / "context-profiles"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _safe_topic(topic: str) -> str:
    t = (topic or "").strip().lstrip("#").lower() or "ga-general"
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in t)[:80]


def _load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        log.warning("context_profile load failed %s: %s", path, exc)
        return {}
    return data if isinstance(data, dict) else {}


def _merge_kind(base: dict[str, Any], overlay: dict[str, Any] | None) -> dict[str, Any]:
    out = deepcopy(base)
    if not isinstance(overlay, dict):
        return out
    for key, val in overlay.items():
        if key in out or key == "system_addendum":
            out[key] = val
    return out


def resolve(kind: str, topic: str = "") -> dict[str, Any]:
    """Return merged profile for ``kind`` (investigate|translate|media_review)."""
    k = (kind or "").strip().lower() or "investigate"
    base = deepcopy(DEFAULTS.get(k) or {})
    global_path = profiles_dir() / "defaults.json"
    global_data = _load_json(global_path)
    base = _merge_kind(base, global_data.get(k) if isinstance(global_data.get(k), dict) else None)

    topic_slug = _safe_topic(topic)
    if topic_slug:
        channel_path = profiles_dir() / f"{topic_slug}.json"
        channel_data = _load_json(channel_path)
        base = _merge_kind(
            base, channel_data.get(k) if isinstance(channel_data.get(k), dict) else None
        )

    # Normalize types lightly.
    if "recent_lines" in base:
        try:
            base["recent_lines"] = max(1, min(80, int(base["recent_lines"])))
        except (TypeError, ValueError):
            base["recent_lines"] = DEFAULTS["investigate"]["recent_lines"]
    if "recent_context" in base:
        try:
            base["recent_context"] = max(0, min(20, int(base["recent_context"])))
        except (TypeError, ValueError):
            base["recent_context"] = DEFAULTS["translate"]["recent_context"]
    if "max_chars" in base:
        try:
            base["max_chars"] = max(500, min(20000, int(base["max_chars"])))
        except (TypeError, ValueError):
            base["max_chars"] = DEFAULTS["investigate"]["max_chars"]
    if "si_excerpt_chars" in base:
        try:
            base["si_excerpt_chars"] = max(0, min(2000, int(base["si_excerpt_chars"])))
        except (TypeError, ValueError):
            base["si_excerpt_chars"] = DEFAULTS["translate"]["si_excerpt_chars"]
    for flag in ("include_pin", "include_abuse_cues", "include_si_panel"):
        if flag in base:
            base[flag] = bool(base[flag])
    base["system_addendum"] = str(base.get("system_addendum") or "")
    base["_profile_id"] = f"{topic_slug or 'global'}:{k}"
    return base


def privacy_for_topic(topic: str = "") -> dict[str, Any]:
    """Premium privacy stub. Default public (``private: false``).

    Ops may set ``{"privacy": {"private": true}}`` in a channel profile JSON
    under ``var/clevertree-live/context-profiles/<topic>.json``.
    """
    topic_slug = _safe_topic(topic)
    private = False
    if topic_slug:
        data = _load_json(profiles_dir() / f"{topic_slug}.json")
        priv = data.get("privacy") if isinstance(data.get("privacy"), dict) else {}
        if priv.get("private") is True:
            private = True
    # Env override for tests / ops: CLEVERTREE_PRIVATE_TOPICS=il-secret,foo
    raw = (os.environ.get("CLEVERTREE_PRIVATE_TOPICS") or "").strip()
    if raw:
        listed = {p.strip().lstrip("#").lower() for p in raw.split(",") if p.strip()}
        if topic_slug in listed:
            private = True
    return {"private": private}

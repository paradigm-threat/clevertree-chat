"""Parse plain-spoken staff.md — roles, talk target, approval scope.

Standing designation lives in the comments SoT (``staff.md``) or the posted
default ``docs/default-staff.md``. SI never invents administrators.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any


DEFAULT_STAFF_CHANNEL = "#staff"
DEFAULT_ADMIN_NICK = "clevertree"
DEFAULT_ADMIN_ROLE = "administrator"


@dataclass(frozen=True)
class StaffConfig:
    channel: str = DEFAULT_STAFF_CHANNEL
    administrators: tuple[str, ...] = (DEFAULT_ADMIN_NICK,)
    roles: dict[str, tuple[str, ...]] = field(
        default_factory=lambda: {DEFAULT_ADMIN_ROLE: (DEFAULT_ADMIN_NICK,)}
    )
    source: str = "default"


def _normalize_nick(nick: str) -> str:
    return (nick or "").strip().lower().lstrip("@")


def _normalize_channel(ch: str) -> str:
    raw = (ch or "").strip()
    if not raw:
        return DEFAULT_STAFF_CHANNEL
    if not raw.startswith("#"):
        raw = "#" + raw
    return raw.lower()


def parse_staff_markdown(text: str, *, source: str = "inline") -> StaffConfig:
    """Best-effort parse of a staff.md body into channel + administrator nicks."""
    channel = DEFAULT_STAFF_CHANNEL
    roles: dict[str, list[str]] = {}
    admins: list[str] = []

    # Table rows: | **administrator** | `clevertree` | ...
    for m in re.finditer(
        r"\|\s*\*?\*?([a-zA-Z][a-zA-Z0-9_-]*)\*?\*?\s*\|\s*`?@?([A-Za-z0-9_\[\]\\`^{}|-]+)`?",
        text or "",
    ):
        role = m.group(1).strip().lower()
        nick = _normalize_nick(m.group(2))
        if role in {"role", "---"} or not nick or nick in {"nick", "notes"}:
            continue
        roles.setdefault(role, [])
        if nick not in roles[role]:
            roles[role].append(nick)
        if role == DEFAULT_ADMIN_ROLE and nick not in admins:
            admins.append(nick)

    # Prose: Channel: `#staff` / **Channel:** `#staff`
    ch_m = re.search(
        r"(?im)(?:^|\n)\s*(?:\*\*)?channel(?:\*\*)?\s*:\s*`?(#[A-Za-z0-9_-]+|staff)`?",
        text or "",
    )
    if ch_m:
        channel = _normalize_channel(ch_m.group(1))

    # Prose: administrator: clevertree / role administrator nick `clevertree`
    for m in re.finditer(
        r"(?im)administrator[^`\n]{0,40}`([A-Za-z0-9_\[\]\\`^{}|-]+)`",
        text or "",
    ):
        nick = _normalize_nick(m.group(1))
        if nick and nick not in admins:
            admins.append(nick)
        roles.setdefault(DEFAULT_ADMIN_ROLE, [])
        if nick and nick not in roles[DEFAULT_ADMIN_ROLE]:
            roles[DEFAULT_ADMIN_ROLE].append(nick)

    if not admins:
        admins = [DEFAULT_ADMIN_NICK]
        roles.setdefault(DEFAULT_ADMIN_ROLE, [DEFAULT_ADMIN_NICK])

    frozen_roles = {k: tuple(v) for k, v in roles.items() if v}
    return StaffConfig(
        channel=channel,
        administrators=tuple(admins),
        roles=frozen_roles or {DEFAULT_ADMIN_ROLE: tuple(admins)},
        source=source,
    )


def default_staff_md_path() -> Path:
    return Path(__file__).resolve().parent.parent / "docs" / "default-staff.md"


def staff_md_candidates(repo_root: Path | None = None) -> list[Path]:
    paths: list[Path] = []
    if repo_root is not None:
        paths.append(Path(repo_root) / "staff.md")
    # Host override next to ai-backends override
    live = (os.environ.get("CLEVERTREE_LIVE_ROOT") or "").strip()
    if live:
        paths.append(Path(live) / "staff.md")
    paths.append(default_staff_md_path())
    return paths


@lru_cache(maxsize=8)
def _load_cached(key: str) -> StaffConfig:
    path = Path(key)
    if path.is_file():
        try:
            return parse_staff_markdown(path.read_text(encoding="utf-8"), source=str(path))
        except Exception:
            pass
    return StaffConfig(source="fallback")


def load_staff_config(repo_root: Path | str | None = None) -> StaffConfig:
    """Load first readable staff.md (repo → live override → docs default)."""
    root = Path(repo_root) if repo_root else None
    for path in staff_md_candidates(root):
        if path.is_file():
            # bust cache when mtime changes
            key = f"{path.resolve()}:{path.stat().st_mtime_ns}"
            return _load_cached(key)
    return StaffConfig(source="fallback")


def is_administrator_nick(nick: str, *, repo_root: Path | str | None = None) -> bool:
    cfg = load_staff_config(repo_root)
    return _normalize_nick(nick) in {_normalize_nick(n) for n in cfg.administrators}


def account_from_tags(tags: dict[str, Any] | None) -> str:
    """IRCv3 account name from message tags (empty if unauthenticated)."""
    tags = tags or {}
    return (
        tags.get("account")
        or tags.get("account-tag")
        or tags.get("draft/account")
        or ""
    ).strip().lower()


def account_authenticated(tags: dict[str, Any] | None, nick: str) -> bool:
    """True when IRCv3 account tag matches the speaking nick (SASL / services).

    Ergo sets ``account`` on messages from logged-in users. Soft-claim display
    nicks without SASL have no account tag — not authoritative.
    """
    account = account_from_tags(tags)
    if not account:
        # Dev/test escape: CLEVERTREE_STAFF_TRUST_NICK_ONLY=1 (never on pub1 prod).
        if (os.environ.get("CLEVERTREE_STAFF_TRUST_NICK_ONLY") or "").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }:
            return bool(_normalize_nick(nick))
        return False
    return account == _normalize_nick(nick)


def is_authoritative_admin(
    nick: str,
    tags: dict[str, Any] | None = None,
    *,
    repo_root: Path | str | None = None,
) -> bool:
    """Administrator identity with services login.

    Prefers the IRCv3 ``account`` tag so a logged-in administrator remains
    authoritative even when the wire nick was renamed (e.g. ``clevertree_88``
    after a 433/REGAIN race). Falls back to nick + matching account tag.
    """
    account = account_from_tags(tags)
    if account and is_administrator_nick(account, repo_root=repo_root):
        return True
    if not is_administrator_nick(nick, repo_root=repo_root):
        return False
    return account_authenticated(tags, nick)

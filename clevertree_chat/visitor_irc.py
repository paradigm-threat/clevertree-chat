"""Per-visitor Ergo IRC sessions (egress + DMs + LIST/WHO).

Human channel speech and DMs go out as the visitor's real NICK. The SI bridge
(clevertree-si) remains the channel ingest observer and system speaker.
"""

from __future__ import annotations

import logging
import os
import re
import secrets
import threading
import time
from typing import Any

from clevertree_chat.irc_client import IrcClient, channel_for_topic, normalize_channel
from clevertree_chat.nick_claims import (
    admin_nickserv_password,
    is_administrator_display_nick,
    patch_claim_irc,
    sanitize_nick,
)

log = logging.getLogger("clevertree.visitor_irc")

IDLE_S = float(os.environ.get("CLEVERTREE_VISITOR_IRC_IDLE_S", "900") or "900")
SEARCH_CACHE_S = 30.0

_lock = threading.RLock()
# visitor_id -> session
_sessions: dict[str, "VisitorSession"] = {}
# nick_lc -> visitor_id (live only)
_nick_index: dict[str, str] = {}

_list_cache: dict[str, Any] = {"at": 0.0, "channels": []}
_who_cache: dict[str, Any] = {"at": 0.0, "users": []}

# Never surface as People hits (services).
_WHO_ALWAYS_HIDE = frozenset({"nickserv", "chanserv", "histserv"})
# Hide from empty browse only — include when the query matches (MCP bridge, etc.).
_WHO_BOT_BROWSE_HIDE = frozenset({"clevertree-si", "clevertree-ai", "relay-bot"})
# Exact WHO targets (Ergo does not expand nick masks like clevertre*).
_WHO_KNOWN_NICKS = (
    "clevertree",
    "clevertree-si",
    "clevertree-ai",
    "relay-bot",
)


def _who_browse_channels() -> list[str]:
    """Channels to WHO for People discovery (network_channels + #pt)."""
    channels: list[str] = []
    try:
        from clevertree_chat.live_runtime import _load_channel_policy

        policy = _load_channel_policy()
        net = policy.get("network_channels") if isinstance(policy, dict) else None
        if isinstance(net, list):
            for c in net:
                if isinstance(c, str) and c.strip():
                    channels.append(normalize_channel(c))
    except Exception:
        pass
    if not channels:
        channels = [
            "#web",
            "#ga-general",
            "#il-general",
            "#staff",
            "#alerts",
            "#inbox",
        ]
    pt = normalize_channel("#pt")
    if pt not in {c.lower() for c in channels}:
        channels.append(pt)
    # Preserve order, unique
    seen: set[str] = set()
    out: list[str] = []
    for c in channels:
        lc = c.lower()
        if lc in seen:
            continue
        seen.add(lc)
        out.append(c if c.startswith("#") else f"#{c}")
    return out


def filter_who_rows(
    rows: list[dict[str, Any]],
    needle: str = "",
) -> list[dict[str, Any]]:
    """Dedupe + denylist. Bots stay hidden on empty browse; matching query keeps them."""
    n = (needle or "").strip().lower().lstrip("@")
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for r in rows:
        nick = str(r.get("nick") or "")
        lc = nick.lower()
        if not lc or lc in seen:
            continue
        if lc in _WHO_ALWAYS_HIDE:
            continue
        if not n and lc in _WHO_BOT_BROWSE_HIDE:
            continue
        if n and n not in lc:
            continue
        seen.add(lc)
        out.append(r)
    return out[:80]


def enabled() -> bool:
    return os.environ.get("CLEVERTREE_VISITOR_IRC", "1").strip().lower() not in {
        "0",
        "false",
        "no",
        "off",
    }


def _irc_host() -> str:
    return os.environ.get("CLEVERTREE_IRC_HOST", "127.0.0.1").strip() or "127.0.0.1"


def _irc_port() -> int:
    return int(os.environ.get("CLEVERTREE_IRC_PORT", "6667") or "6667")


def _irc_tls() -> bool:
    return os.environ.get("CLEVERTREE_IRC_TLS", "0").strip().lower() not in {
        "0",
        "false",
        "no",
        "off",
    }


def _prefix() -> str:
    return (os.environ.get("CLEVERTREE_IRC_PREFIX") or "pt").strip() or "pt"


def dm_topic_for_nick(nick: str) -> str:
    """Client-facing DM topic (`dm:peer`) — not storage/broadcast key alone."""
    n = re.sub(r"[^A-Za-z0-9\[\]\\`_^{|}-]", "", (nick or "").strip())[:32]
    return f"dm:{n.lower()}" if n else "dm:unknown"


def dm_private_topic(visitor_id: str, peer: str) -> str:
    """Per-visitor storage/WS key so DMs are not shared across browsers."""
    vid = re.sub(r"[^a-zA-Z0-9_-]", "", (visitor_id or "").strip())[:16] or "anon"
    n = re.sub(r"[^A-Za-z0-9\[\]\\`_^{|}-]", "", (peer or "").strip())[:32].lower()
    return f"dm:{vid}:{n}" if n else f"dm:{vid}:unknown"


def nick_from_dm_topic(topic: str) -> str | None:
    t = (topic or "").strip()
    if t.startswith("@"):
        return t[1:].strip() or None
    if t.lower().startswith("dm:"):
        rest = t[3:].strip()
        if not rest:
            return None
        # Private form dm:<visitor>:<peer> → peer is last segment
        if ":" in rest:
            return rest.rsplit(":", 1)[-1].strip() or None
        return rest or None
    return None


def is_dm_topic(topic: str) -> bool:
    return nick_from_dm_topic(topic) is not None


def resolve_topic(topic: str, visitor_id: str = "") -> str:
    """Map client `dm:peer` (+ visitor) onto a private hub/log topic."""
    t = (topic or "").strip()
    peer = nick_from_dm_topic(t)
    if not peer:
        return t
    # Already private
    if t.lower().startswith("dm:") and t.count(":") >= 2:
        return t
    if not visitor_id:
        return dm_topic_for_nick(peer)
    return dm_private_topic(visitor_id, peer)


def active_nicks() -> set[str]:
    with _lock:
        return set(_nick_index.keys())


def visitor_for_nick(nick: str) -> str | None:
    with _lock:
        return _nick_index.get((nick or "").lower())


class VisitorSession:
    def __init__(self, visitor_id: str, nick: str) -> None:
        self.visitor_id = visitor_id
        # Desired display/account nick (may differ from wire nick after 433).
        self.desired_nick = nick
        self.nick = nick
        self.client: IrcClient | None = None
        self.last_used = time.time()
        self._lock = threading.RLock()
        self._search_buf: list[dict[str, Any]] = []
        self._search_done = threading.Event()
        self._search_kind = ""
        self._who_pending = 0
        self._await_join_end = False

    def touch(self) -> None:
        self.last_used = time.time()

    def connect(self) -> None:
        with self._lock:
            if self.client and self.client.ready:
                return
            if self.client:
                try:
                    self.client.close()
                except Exception:
                    pass
            nick = self.desired_nick[:24] or self.nick[:24]
            admin = is_administrator_display_nick(self.desired_nick)
            admin_pw = admin_nickserv_password() if admin else ""
            client = IrcClient(
                host=_irc_host(),
                port=_irc_port(),
                nick=nick,
                user="ctvis",
                real=f"Clevertree visitor {nick}",
                tls=_irc_tls(),
                # Ergo PASS account:password at connect so account-tag is present
                # on channel traffic (NickServ IDENTIFY alone was flaky for !mcp).
                account_password=admin_pw or None,
                on_privmsg=self._on_privmsg,
                on_numeric=self._on_numeric,
            )
            client.connect(timeout=25.0)
            # Use actual nick after possible 433 rename
            self.nick = client.nick
            self.client = client
            # Administrator: IDENTIFY + REGAIN even if 433 renamed the wire nick.
            if admin and admin_pw:
                try:
                    self.admin_nickserv_login(admin_pw)
                except Exception as exc:
                    log.warning("admin NickServ IDENTIFY failed: %s", exc)
            self.touch()
            log.info("visitor IRC ready visitor=%s nick=%s", self.visitor_id[:12], self.nick)

    def close(self) -> None:
        with self._lock:
            if self.client:
                try:
                    self.client.close()
                except Exception:
                    pass
                self.client = None

    def ensure_joined(self, channel: str) -> None:
        self.connect()
        assert self.client
        ch = normalize_channel(channel)
        if ch and ch not in self.client.channels:
            self.client.join(ch)
            time.sleep(0.15)
        self.touch()

    def privmsg(self, target: str, text: str) -> bool:
        self.connect()
        assert self.client
        if target.startswith("#"):
            self.ensure_joined(target)
        self.client.privmsg(target, text)
        self.touch()
        return True

    def change_nick(self, new_nick: str) -> str:
        self.connect()
        assert self.client
        allow = is_administrator_display_nick(new_nick)
        clean = sanitize_nick(new_nick, allow_reserved_admin=allow)[:24]
        self.desired_nick = clean
        self.client.raw(f"NICK {clean}")
        time.sleep(0.3)
        self.nick = self.client.nick
        self.touch()
        return self.nick

    def nickserv_identify(self, password: str, account: str | None = None) -> None:
        """NickServ IDENTIFY (sets Ergo account tag after success)."""
        self.connect()
        assert self.client
        pw = (password or "").strip()
        if not pw:
            return
        acct = (account or "").strip()
        if acct:
            self.client.privmsg("NickServ", f"IDENTIFY {acct} {pw}")
        else:
            self.client.privmsg("NickServ", f"IDENTIFY {pw}")
        time.sleep(0.5)
        self.touch()

    def admin_nickserv_login(self, password: str) -> None:
        """IDENTIFY as administrator account and REGAIN the reserved nick."""
        self.connect()
        assert self.client
        pw = (password or "").strip()
        account = sanitize_nick(
            self.desired_nick, allow_reserved_admin=True
        )
        if not pw or not account:
            return
        self.nickserv_identify(pw, account=account)
        # Free/take the reserved nick (Ergo: REGAIN <nick> [password])
        self.client.privmsg("NickServ", f"REGAIN {account} {pw}")
        time.sleep(0.6)
        if self.client.nick.lower() != account.lower():
            self.client.raw(f"NICK {account}")
            time.sleep(0.4)
        self.nick = self.client.nick
        self.desired_nick = account

    def nickserv_set_password(self, old_password: str, new_password: str) -> None:
        """Change NickServ password while identified (Ergo SET PASSWORD)."""
        self.connect()
        assert self.client
        old = (old_password or "").strip()
        new = (new_password or "").strip()
        if not old or not new:
            raise ValueError("empty_password")
        account = sanitize_nick(
            self.desired_nick, allow_reserved_admin=is_administrator_display_nick(
                self.desired_nick
            )
        )
        self.nickserv_identify(old, account=account)
        # Ergo: SET PASSWORD while logged in; PASSWD old new as fallback.
        self.client.privmsg("NickServ", f"SET PASSWORD {new}")
        time.sleep(0.5)
        self.client.privmsg("NickServ", f"PASSWD {old} {new}")
        time.sleep(0.5)
        self.touch()
        self.touch()

    def nickserv_register(self, password: str, email: str = "noreply@clevertree.chat") -> None:
        """Best-effort NickServ REGISTER for locked guest identities."""
        self.connect()
        assert self.client
        pw = (password or "").strip()
        if not pw:
            return
        self.client.privmsg("NickServ", f"REGISTER {pw} {email}")
        time.sleep(0.4)
        self.nickserv_identify(pw)

    def _on_privmsg(self, msg: dict[str, Any]) -> None:
        nick = (msg.get("nick") or "").strip()
        target = (msg.get("target") or "").strip()
        text = (msg.get("text") or "").strip()
        if not text or not nick:
            return
        # Ignore own echo
        if nick.lower() == self.nick.lower():
            return
        # Channel messages: SI bridge ingests; skip here to avoid dup
        if target.startswith("#"):
            return
        # PM to us — fan out to this visitor's dm topic
        self.touch()
        try:
            from clevertree_chat import irc_log_cache
            from clevertree_chat.live_runtime import HUB

            # Client still uses dm:<peer>; hub key is visitor-private.
            client_topic = dm_topic_for_nick(nick)
            topic = dm_private_topic(self.visitor_id, nick)
            row = irc_log_cache.append_line(
                topic,
                body=text,
                visitor=self.visitor_id,
                source="irc",
                nick=nick,
                channel=f"@{nick}",
                msgid=str(msg.get("msgid") or ""),
                rotate=False,
            )
            HUB.broadcast(
                topic,
                {
                    "type": "post.live",
                    "topic": client_topic,
                    "dm": True,
                    "peer": nick,
                    "chat_line": {
                        "id": (row or {}).get("id") or msg.get("msgid") or "",
                        "topic": client_topic,
                        "nick": nick,
                        "body": text,
                        "source": "irc",
                        "dm": True,
                        "peer": nick,
                    },
                },
            )
        except Exception as exc:
            log.debug("dm fanout: %s", exc)

    def _on_numeric(self, ev: dict[str, Any]) -> None:
        num = str(ev.get("numeric") or "")
        rest = str(ev.get("rest") or "")
        if self._search_kind == "channels" and num in {"322", "323"}:
            if num == "322":
                # RPL_LIST: <me> <channel> <usercount> :<topic>
                bits = rest.split(" ")
                channel = ""
                users = 0
                topic = ""
                for i, b in enumerate(bits):
                    if b.startswith("#"):
                        channel = b
                        if i + 1 < len(bits) and bits[i + 1].isdigit():
                            users = int(bits[i + 1])
                            joined = " ".join(bits[i + 2 :])
                        else:
                            joined = " ".join(bits[i + 1 :])
                        topic = joined[1:] if joined.startswith(":") else joined
                        break
                if channel:
                    self._search_buf.append(
                        {
                            "channel": channel.lower(),
                            "topic": topic,
                            "users": users,
                            "title": channel,
                        }
                    )
            elif num == "323":
                self._search_done.set()
        elif self._await_join_end and num == "366":
            self._await_join_end = False
            self._search_done.set()
        elif self._search_kind == "users" and num in {"352", "315", "353"}:
            if num == "353":
                # RPL_NAMREPLY: <me> <type> <channel> :[@@+]nick ...
                bits = rest.split(" ", 3)
                channel = ""
                names = ""
                for b in bits:
                    if b.startswith("#"):
                        channel = b
                if " :" in rest:
                    names = rest.split(" :", 1)[-1]
                elif rest.startswith(":"):
                    names = rest[1:]
                for tok in names.split():
                    nick = tok.lstrip("@%+~&")
                    if nick:
                        self._search_buf.append(
                            {"nick": nick, "channel": channel, "title": nick}
                        )
            elif num == "352":
                # RPL_WHOREPLY: <me> <chan> <user> <host> <server> <nick> <flags> :<hop> <real>
                # Chan may be "*" for nick-targeted WHO.
                bits = rest.split(" ")
                nick = ""
                channel = ""
                for i, b in enumerate(bits):
                    if b.startswith("#") and i + 4 < len(bits):
                        channel = b
                        nick = bits[i + 4]
                        break
                if not nick and len(bits) >= 6:
                    nick = bits[5]
                    channel = bits[1] if bits[1].startswith("#") else ""
                # Buffer everyone; filter_who_rows applies browse denylist.
                if nick:
                    self._search_buf.append(
                        {"nick": nick, "channel": channel, "title": nick}
                    )
            elif num == "315":
                self._who_pending = max(0, int(self._who_pending or 0) - 1)
                if self._who_pending <= 0:
                    self._search_done.set()

    def _who_one(self, target: str, timeout: float) -> None:
        assert self.client
        self._who_pending = 1
        self._search_done.clear()
        self.client.raw(f"WHO {target}")
        self._search_done.wait(timeout)

    def _join_channel(self, channel: str, timeout: float = 3.0) -> None:
        assert self.client
        ch = normalize_channel(channel)
        self._await_join_end = True
        self._search_done.clear()
        self.client.raw(f"JOIN {ch}")
        self._search_done.wait(timeout)
        self._await_join_end = False

    def list_channels(self, q: str = "", *, timeout: float = 8.0) -> list[dict[str, Any]]:
        self.connect()
        assert self.client
        self._search_kind = "channels"
        self._search_buf = []
        self._search_done.clear()
        self.client.raw("LIST")
        self._search_done.wait(timeout)
        self._search_kind = ""
        needle = (q or "").strip().lower().lstrip("#")
        rows = list(self._search_buf)
        if needle:
            rows = [
                r
                for r in rows
                if needle in str(r.get("channel") or "").lower().lstrip("#")
                or needle in str(r.get("topic") or "").lower()
            ]
        self.touch()
        return rows[:80]

    def who_users(self, q: str = "", *, timeout: float = 8.0) -> list[dict[str, Any]]:
        self.connect()
        assert self.client
        needle = (q or "").strip().lower().lstrip("@")
        mask = re.sub(r"[^A-Za-z0-9\[\]\\`_^{|}-]", "", needle)[:32]
        self._search_kind = "users"
        self._search_buf = []

        # Ergo: nick masks (clevertre*) do not expand. Exact WHO does.
        exact_targets: list[str] = []
        if len(mask) >= 2:
            exact_targets.append(mask)
        for known in _WHO_KNOWN_NICKS:
            if needle and needle not in known.lower():
                continue
            if known.lower() not in {t.lower() for t in exact_targets}:
                exact_targets.append(known)
        for target in exact_targets:
            self._who_one(target, min(3.0, timeout))

        # Channel WHO only works after JOIN on Ergo (non-members get empty 315).
        channels = _who_browse_channels()
        per = max(2.0, min(4.0, float(timeout) / max(1, len(channels))))
        for ch in channels:
            self._join_channel(ch, timeout=min(3.0, per))
            self._who_one(ch, timeout=per)

        self._search_kind = ""
        self._who_pending = 0
        self._await_join_end = False
        out = filter_who_rows(list(self._search_buf), needle)
        self.touch()
        return out


def _index_session(sess: VisitorSession) -> None:
    with _lock:
        # Drop old nick mappings for this visitor
        for n, vid in list(_nick_index.items()):
            if vid == sess.visitor_id:
                del _nick_index[n]
        _sessions[sess.visitor_id] = sess
        _nick_index[sess.nick.lower()] = sess.visitor_id


def get_session(visitor_id: str) -> VisitorSession | None:
    with _lock:
        return _sessions.get(visitor_id)


def ensure_session(visitor_id: str, nick: str) -> VisitorSession | None:
    """Connect (or reuse) a visitor IRC session for this nick."""
    if not enabled() or not visitor_id or not nick:
        return None
    try:
        allow = is_administrator_display_nick(nick)
        clean = sanitize_nick(nick, allow_reserved_admin=allow)
    except ValueError:
        return None
    with _lock:
        sess = _sessions.get(visitor_id)
        if sess and sess.client and sess.client.ready:
            sess.desired_nick = clean
            if sess.nick.lower() != clean.lower():
                try:
                    if allow:
                        # Admin: IDENTIFY+REGAIN rather than bare NICK (reserved).
                        pw = admin_nickserv_password()
                        if pw:
                            sess.admin_nickserv_login(pw)
                        else:
                            sess.change_nick(clean)
                    else:
                        sess.change_nick(clean)
                except Exception:
                    sess.close()
                    sess = None
            if sess:
                sess.touch()
                _index_session(sess)
                return sess
        if sess:
            try:
                sess.close()
            except Exception:
                pass
        sess = VisitorSession(visitor_id, clean)
    try:
        sess.connect()
    except Exception as exc:
        log.warning("visitor IRC connect failed: %s", exc)
        return None
    _index_session(sess)
    try:
        patch_claim_irc(
            sess.nick,
            {
                "nick": sess.nick,
                "registered": False,
                "connected_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            },
        )
    except Exception:
        pass
    return sess


def ensure_for_claim(visitor_id: str, nick: str, *, locked: bool = False) -> dict[str, Any]:
    """Called after soft-claim / first post. Optionally NickServ-register when locked."""
    sess = ensure_session(visitor_id, nick)
    if not sess:
        return {"ok": False, "error": "irc_unavailable"}
    registered = False
    # Use desired/claim nick — wire nick may be temporary after 433.
    admin = is_administrator_display_nick(nick) or is_administrator_display_nick(
        sess.desired_nick
    )
    if admin:
        pw = admin_nickserv_password()
        if pw:
            try:
                sess.admin_nickserv_login(pw)
                registered = True
                account = sanitize_nick(sess.desired_nick, allow_reserved_admin=True)
                patch_claim_irc(
                    account,
                    {
                        "nick": sess.nick,
                        "registered": True,
                        "account": account.lower(),
                        "identified": True,
                    },
                )
            except Exception as exc:
                log.debug("admin nickserv identify: %s", exc)
    elif locked:
        # Guest lock: best-effort REGISTER + IDENTIFY (random pw this session)
        pw = secrets.token_urlsafe(18)
        try:
            sess.nickserv_register(pw)
            registered = True
            patch_claim_irc(
                sess.nick,
                {
                    "nick": sess.nick,
                    "registered": True,
                    "account": sess.nick.lower(),
                },
            )
        except Exception as exc:
            log.debug("nickserv register: %s", exc)
    return {
        "ok": True,
        "nick": sess.nick,
        "registered": registered,
        "visitor": visitor_id,
        "admin": admin,
        "account": (
            sanitize_nick(sess.desired_nick, allow_reserved_admin=True).lower()
            if admin
            else ""
        ),
    }


def send_channel(
    visitor_id: str,
    nick: str,
    topic: str,
    text: str,
    *,
    author_prefix: bool = False,
) -> bool:
    """Egress a channel PRIVMSG as the visitor's IRC nick."""
    sess = ensure_session(visitor_id, nick)
    if not sess:
        return False
    ch = channel_for_topic(_prefix(), topic)
    body = (text or "").strip()
    if author_prefix and nick:
        # Prefer no prefix — nick is on the wire; keep flag for legacy tests
        body = f"<{nick}> {body}" if False else body
    return sess.privmsg(ch, body)


def send_dm(visitor_id: str, nick: str, peer: str, text: str) -> bool:
    sess = ensure_session(visitor_id, nick)
    if not sess:
        return False
    peer_n = re.sub(r"[^A-Za-z0-9\[\]\\`_^{|}-]", "", (peer or "").strip())[:32]
    if not peer_n:
        return False
    return sess.privmsg(peer_n, text)


def search_irc(
    *,
    kind: str,
    q: str = "",
    visitor_id: str = "",
    nick: str = "",
) -> dict[str, Any]:
    kind_l = (kind or "channels").strip().lower()
    now = time.time()
    if kind_l in {"channels", "channel", "list"}:
        if now - float(_list_cache.get("at") or 0) < SEARCH_CACHE_S and not q:
            return {
                "ok": True,
                "kind": "channels",
                "channels": list(_list_cache.get("channels") or []),
                "cached": True,
            }
        sess = ensure_session(visitor_id, nick) if visitor_id and nick else None
        if sess is None:
            # Ephemeral search connection
            tmp = VisitorSession("search", f"ctq{secrets.token_hex(3)}"[:12])
            try:
                rows = tmp.list_channels(q)
            finally:
                tmp.close()
        else:
            rows = sess.list_channels(q)
        if not q:
            _list_cache["at"] = now
            _list_cache["channels"] = rows
        return {"ok": True, "kind": "channels", "channels": rows, "q": q}
    # users
    if now - float(_who_cache.get("at") or 0) < SEARCH_CACHE_S and not q:
        return {
            "ok": True,
            "kind": "users",
            "users": list(_who_cache.get("users") or []),
            "cached": True,
        }
    sess = ensure_session(visitor_id, nick) if visitor_id and nick else None
    if sess is None:
        tmp = VisitorSession("search", f"ctq{secrets.token_hex(3)}"[:12])
        try:
            rows = tmp.who_users(q)
        finally:
            tmp.close()
    else:
        rows = sess.who_users(q)
    if not q:
        _who_cache["at"] = now
        _who_cache["users"] = rows
    return {"ok": True, "kind": "users", "users": rows, "q": q}


def prune_idle() -> int:
    cutoff = time.time() - IDLE_S
    dropped = 0
    with _lock:
        for vid, sess in list(_sessions.items()):
            if sess.last_used < cutoff:
                try:
                    sess.close()
                except Exception:
                    pass
                del _sessions[vid]
                for n, v in list(_nick_index.items()):
                    if v == vid:
                        del _nick_index[n]
                dropped += 1
    return dropped


def start_idle_worker() -> None:
    def loop() -> None:
        while True:
            try:
                prune_idle()
            except Exception:
                pass
            time.sleep(60)

    t = threading.Thread(target=loop, name="visitor-irc-idle", daemon=True)
    t.start()

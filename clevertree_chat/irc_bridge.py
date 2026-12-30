"""Cleverchat ↔ Ergo IRC sync: PRIVMSG ↔ durable submit; WS fans out via live_runtime."""

from __future__ import annotations

import hashlib
import logging
import os
import threading
import time
import uuid as uuidlib
from pathlib import Path
from typing import Any

from clevertree_chat.irc_client import (
    ALERTS_CHANNEL,
    IrcClient,
    PUBLIC_WEB_CHANNEL,
    STAFF_CHANNEL,
    channel_for_topic,
    ensure_trailing_tag,
    parse_context_tags,
    topic_for_channel,
)

log = logging.getLogger("clevertree.irc")

_bridge: "IrcBridge | None" = None
_lock = threading.RLock()


def enabled() -> bool:
    return os.environ.get("CLEVERTREE_IRC_ENABLE", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def get_bridge() -> "IrcBridge | None":
    return _bridge


def strip_matching_nick_prefix(text: str, nick: str = "") -> str:
    """Remove a leading ``<nick> `` wire wrapper when it matches the speaker.

    IRC PRIVMSG already carries the nick; Clevertree also stores nick as a
    separate field. Keeping ``<nick>`` in the body double-prints the name in
    the room UI.
    """
    body = (text or "").strip()
    if not body.startswith("<") or "> " not in body[:48]:
        return body
    prefix, rest = body.split("> ", 1)
    inner = prefix[1:].strip()
    if not inner or not rest:
        return body
    label = (nick or "").strip()
    if not label:
        # No speaker nick — still drop a board-format wrapper when it looks like one.
        if all(ch.isalnum() or ch in "-_[]\\`^{}|." for ch in inner):
            return rest
        return body
    label_l = label.lower()
    inner_l = inner.lower()
    if inner_l == label_l:
        return rest
    if inner_l.split("_", 1)[0] == label_l.split("_", 1)[0]:
        return rest
    return body


class IrcBridge:
    def __init__(self) -> None:
        # Linode Ergo hub (mesh1/mesh2 proxy the same network). Override if needed.
        self.host = os.environ.get("CLEVERTREE_IRC_HOST", "pub1.relaygateway.net").strip()
        self.port = int(os.environ.get("CLEVERTREE_IRC_PORT", "6697") or "6697")
        self.tls = os.environ.get("CLEVERTREE_IRC_TLS", "1").strip().lower() not in {
            "0",
            "false",
            "no",
        }
        self.nick = (os.environ.get("CLEVERTREE_IRC_NICK") or "clevertree-si").strip()[:24]
        self.prefix = (os.environ.get("CLEVERTREE_IRC_PREFIX") or "pt").strip() or "pt"
        # Nicks that must never re-trigger AI / bridge actions (own + future AI).
        raw_bots = os.environ.get(
            "CLEVERTREE_IRC_BOT_NICKS",
            "clevertree-si,clevertree-ai,relay-bot",
        )
        self._bot_nicks = {
            n.strip().lower() for n in raw_bots.split(",") if n.strip()
        } | {self.nick.lower()}
        self._client: IrcClient | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._echo_ids: set[str] = set()  # recent outbound fingerprints to skip echo
        self._joined: set[str] = set()
        self._seeded_topics: set[str] = set()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="irc-bridge", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._client:
            self._client.close()

    def can_publish_auth_receipt(self) -> bool:
        client = self._client
        return bool(client and client.ready and "#staff" in self._joined and "echo-message" in client.caps)

    def ensure_channel(self, topic: str) -> str:
        ch = channel_for_topic(self.prefix, topic)
        client = self._client
        if client and client.ready and ch not in self._joined:
            client.join(ch)
            self._joined.add(ch)
            self._seed_topic_once(topic, ch)
        return ch

    def _seed_topic_once(self, topic: str, channel: str) -> None:
        key = (topic or "").strip().lower()
        if key in self._seeded_topics:
            return
        self._seeded_topics.add(key)
        try:
            from clevertree_chat import irc_chrome

            irc_chrome.seed_topic_if_empty(topic, channel)
        except Exception as exc:
            log.debug("TOPIC seed skipped: %s", exc)

    def announce_submit(
        self,
        topic: str,
        body: str,
        author: str = "",
        *,
        topic_id: int | None = None,
        domain: str = "",
    ) -> None:
        """Room/API submit → IRC PRIVMSG (skip if we originated from IRC)."""
        text = (body or "").strip()
        if not text:
            return
        fp = _fingerprint(topic, text)
        if fp in self._echo_ids:
            self._echo_ids.discard(fp)
            return
        client = self._client
        if not client or not client.ready:
            return
        ch = self.ensure_channel(topic)
        tags = parse_context_tags(text)
        if ch == PUBLIC_WEB_CHANNEL:
            host = (domain or tags.get("domain") or "").strip()
            if host:
                text = ensure_trailing_tag(text, f"[[d:{host}]]")
        else:
            tid = topic_id if topic_id is not None else tags.get("topic_id")
            if tid is None and (topic or "").strip().lower() in {"", "general", "lobby"}:
                tid = 0
            if tid is not None and tags.get("topic_id") is None:
                text = ensure_trailing_tag(text, f"[[t:{tid}]]")
        label = (author or "").strip()
        wire = _irc_wire_body(text, author=label)
        out_fp = _fingerprint(topic, text)
        self._echo_ids.add(out_fp)
        client.privmsg(ch, wire)
        threading.Timer(30.0, lambda: self._echo_ids.discard(out_fp)).start()

    def _run(self) -> None:
        backoff = 2.0
        while not self._stop.is_set():
            try:
                nickserv_pw = (
                    os.environ.get("CLEVERTREE_IRC_NICKSERV_PASSWORD") or ""
                ).strip()
                client = IrcClient(
                    host=self.host,
                    port=self.port,
                    nick=self.nick,
                    user="clevertree",
                    real="Cleverchat durable bridge",
                    tls=self.tls,
                    account_password=nickserv_pw or None,
                    on_privmsg=self._on_privmsg,
                    on_topic=self._on_topic,
                    on_metadata=self._on_metadata,
                )
                self._client = client
                client.connect(timeout=25.0)
                backoff = 2.0
                log.info("IRC connected %s:%s as %s", self.host, self.port, client.nick)
                # PT #pt, MyProblem craft/region rooms, public #web, SongWalker, SNESology.
                for topic in (
                    "general",
                    "ga-general",
                    "ga-savannah-cat-rescue",
                    "il-general",
                    "web",
                    "staff",
                    "alerts",
                    "inbox",
                    "songwalker",
                    "snesology",
                ):
                    self.ensure_channel(topic)
                if os.environ.get("FF_PUBLIC_GIT_REPO"):
                    self.ensure_channel("forgotten-future")
                # Public-read / admin-only-speak for #staff and #inbox
                self._ensure_staff_modes()
                self._ensure_inbox_modes()
                lobby = channel_for_topic(self.prefix, "")
                client.join(lobby)
                self._joined.add(lobby)
                self._seed_topic_once("general", lobby)
                while not self._stop.is_set() and client.ready:
                    time.sleep(1.0)
                client.close()
            except Exception as exc:
                log.warning("IRC bridge reconnect: %s", exc)
            self._client = None
            self._joined.clear()
            self._seeded_topics.clear()
            if self._stop.wait(backoff):
                break
            backoff = min(backoff * 1.5, 60.0)

    def _on_topic(self, ev: dict[str, Any]) -> None:
        try:
            from clevertree_chat import irc_chrome

            irc_chrome.on_bridge_topic(ev)
        except Exception as exc:
            log.debug("topic handler: %s", exc)

    def _on_metadata(self, ev: dict[str, Any]) -> None:
        try:
            from clevertree_chat import irc_chrome

            irc_chrome.on_bridge_metadata(ev)
        except Exception as exc:
            log.debug("metadata handler: %s", exc)

    def _reply_mcp(self, *, nick: str, target: str, text: str) -> None:
        """Reply in-channel for #staff cmds, else PM. Never used for one-time codes."""
        client = self._client
        if client is None:
            return
        dest = target if (target or "").startswith("#") else nick
        client.privmsg(dest, text)

    def _flag_unauthorized_mcp(self, nick: str, body: str) -> None:
        client = self._client
        if client is None:
            return
        snippet = (body or "").strip().replace("\n", " ")[:80]
        try:
            client.privmsg(
                ALERTS_CHANNEL,
                f"unauthorized !mcp from {nick}: {snippet}",
            )
        except Exception:
            pass

    def _handle_mcp_auth(
        self,
        nick: str,
        body: str,
        *,
        target: str,
        tags: dict[str, Any] | None = None,
    ) -> bool:
        """Handle !mcp allow|deny|status|revoke in PM or #staff. Returns True if consumed."""
        text = (body or "").strip()
        lower = text.lower()
        if not lower.startswith("!mcp"):
            return False
        from clevertree_chat import mcp_auth
        from clevertree_chat.staff_roles import account_from_tags, is_authoritative_admin

        client = self._client
        if client is None:
            return True
        in_channel = (target or "").startswith("#")
        if not is_authoritative_admin(nick, tags):
            self._reply_mcp(
                nick=nick,
                target=target,
                text="mcp auth: SASL administrator required.",
            )
            self._flag_unauthorized_mcp(nick, text)
            return True
        parts = text.split()
        cmd = (parts[1].lower() if len(parts) > 1 else "status").strip()
        arg = parts[2].strip() if len(parts) > 2 else ""
        # Prefer services account (may differ from wire nick after 433/REGAIN).
        account = account_from_tags(tags) or nick.strip().lower()

        def say(msg: str) -> None:
            self._reply_mcp(nick=nick, target=target, text=msg)

        if cmd in {"allow", "a"}:
            if not arg:
                say("usage: !mcp allow <challenge_id>")
                return True
            out = mcp_auth.allow_challenge(arg, account=account)
            if out.get("ok"):
                # Code is PMed by mcp_auth (+ Staff panel). Never echo code in #staff.
                code = str(out.get("code") or "").strip()
                channel_ack = (
                    f"allowed {arg} — one-time code in Staff MCP Auth panel "
                    f"(and PM). Expires {out.get('expires_at')}."
                )
                if code and code in channel_ack:
                    channel_ack = channel_ack.replace(code, "[redacted]")
                say(channel_ack)
                if not in_channel:
                    # PM path: also show code here for convenience (private).
                    client.privmsg(
                        nick,
                        f"code={code} (Staff MCP Auth panel too). "
                        "Do not paste in #staff.",
                    )
                elif code:
                    # Channel allow: still PM the code privately.
                    client.privmsg(
                        nick,
                        f"code={code} (Staff MCP Auth panel too). "
                        "Do not paste in #staff.",
                    )
            else:
                say(f"allow failed: {out.get('error')} status={out.get('status')}")
            return True
        if cmd in {"deny", "d"}:
            if not arg:
                say("usage: !mcp deny <challenge_id>")
                return True
            out = mcp_auth.deny_challenge(arg, account=account)
            say(f"deny: ok={out.get('ok')} error={out.get('error')}")
            return True
        if cmd in {"revoke", "r"}:
            if arg in mcp_auth.service_registry.scoped_services():
                if mcp_auth.inbox_cutover():
                    say("Use Relay passkey grant management.")
                    return True
                out = mcp_auth.revoke_inbox_service(arg)
                say(f"revoked {out['revoked']} Inbox session(s), canceled {out['canceled']} request(s)")
                return True
            if arg in {"auditor", "durable", "pair"}:
                out = mcp_auth.revoke_durable_auditor()
                say(
                    "revoked durable auditor pair"
                    if out.get("revoked")
                    else "no durable auditor paired"
                )
                return True
            out = mcp_auth.revoke_sessions(account=account)
            say(f"revoked {out.get('revoked')} session(s) for {account}")
            return True
        if cmd in {"revoke-auditor", "revoke_auditor"}:
            out = mcp_auth.revoke_durable_auditor()
            say(
                "revoked durable auditor pair"
                if out.get("revoked")
                else "no durable auditor paired"
            )
            return True
        # status (default) — no tokens
        out = mcp_auth.list_admin_status(account=account)
        pending = out.get("pending") or []
        sessions = out.get("sessions") or []
        dur = mcp_auth.durable_auditor_status()
        lines = [f"mcp status: pending={len(pending)} sessions={len(sessions)}"]
        if dur.get("paired"):
            lines.append(
                f"  durable-auditor agent={dur.get('agent_label')} "
                f"exp={dur.get('expires_at')} by={dur.get('paired_by')}"
            )
        else:
            lines.append(f"  durable-auditor status={dur.get('status')}")
        for p in pending[:5]:
            lines.append(
                f"  challenge {p.get('challenge_id')} {p.get('status')} "
                f"agent={p.get('agent_label')} durable={p.get('durable')} "
                f"exp={p.get('expires_at')}"
            )
        for s_row in sessions[:5]:
            lines.append(
                f"  session {s_row.get('session_id')} role={s_row.get('role')} "
                f"exp={s_row.get('expires_at')}"
            )
        if len(lines) == 1:
            lines.append("  (none)")
        for line in lines:
            say(line)
        return True

    def _ensure_moderated_admin_speak(self, channel: str, *, label: str) -> None:
        """Best-effort: +ntm and voice/op administrators + bridge (when we have ops)."""
        client = self._client
        if client is None or not client.ready:
            return
        ch = (channel or "").strip()
        if not ch.startswith("#"):
            return
        try:
            client.mode(ch, "+ntm")
            from clevertree_chat.staff_roles import load_staff_config

            cfg = load_staff_config()
            for admin in cfg.administrators:
                client.mode(ch, f"+v {admin}")
            # Ensure bridge can speak under +m
            client.mode(ch, f"+o {client.nick}")
            client.mode(ch, f"+v {client.nick}")
        except Exception as exc:
            log.debug("%s mode ensure: %s", label, exc)

    def _ensure_staff_modes(self) -> None:
        """Keep #staff public-read / moderated speak for admins + bridge."""
        self._ensure_moderated_admin_speak(STAFF_CHANNEL, label="staff")

    def _ensure_inbox_modes(self) -> None:
        """Keep #inbox joinable/readable but admin+bridge speak-only (+m)."""
        self._ensure_moderated_admin_speak("#inbox", label="inbox")

    def _on_privmsg(self, msg: dict[str, Any]) -> None:
        if (
            self._client
            and str(msg.get("nick", "")).casefold() == self._client.nick.casefold()
            and str(msg.get("target", "")).casefold() == "#staff"
            and str(msg.get("text", "")).startswith("MCP auth ")
        ):
            from clevertree_chat.mcp_auth import acknowledge_receipt

            acknowledge_receipt(msg["text"])
            return
        nick = (msg.get("nick") or "").strip()
        target = msg.get("target") or ""
        text = (msg.get("text") or "").strip()
        msgid = (msg.get("msgid") or "").strip()
        tags = msg.get("tags") if isinstance(msg.get("tags"), dict) else {}
        if not text:
            return
        # PMs: staff approve/deny only (no debate submit).
        is_channel = target.startswith("#")
        client = self._client
        nick_l = nick.lower()
        if client and nick_l == client.nick.lower():
            return
        # Never act on bridge / AI bot traffic (incl. nick collision suffixes stripped loosely)
        base_nick = nick_l.split("_")[0] if nick_l else ""
        if nick_l in self._bot_nicks or base_nick in self._bot_nicks:
            if not is_channel:
                return
            # Still cache msgid for pin resolution when bots speak.
            topic_bot = topic_for_channel(self.prefix, target)
            if topic_bot and msgid:
                try:
                    from clevertree_chat import irc_log_cache

                    irc_log_cache.append_line(
                        topic_bot,
                        body=strip_matching_nick_prefix(text, nick),
                        visitor="",
                        source="irc",
                        nick=nick,
                        channel=target,
                        msgid=msgid,
                    )
                except Exception:
                    pass
            return
        # Skip CTCP
        if text.startswith("\x01"):
            return
        body = strip_matching_nick_prefix(text, nick)
        # Staff approval channel / PM — never debate SoT
        try:
            from clevertree_chat import staff_approval

            if staff_approval.handle_staff_message(nick, target, body, tags=tags):
                return
        except Exception as exc:
            log.warning("staff approval handler: %s", exc)
        # MCP IRC auth — PM or #staff (code never in-channel)
        try:
            from clevertree_chat.staff_roles import load_staff_config

            staff_ch = (load_staff_config().channel or STAFF_CHANNEL).lower()
        except Exception:
            staff_ch = STAFF_CHANNEL
        if (not is_channel) or (target or "").lower() == staff_ch:
            try:
                if self._handle_mcp_auth(nick, body, target=target, tags=tags):
                    return
            except Exception as exc:
                log.warning("mcp auth irc handler: %s", exc)
            if not is_channel:
                return
        # Visitor sessions already fan-out their own channel sends on the web path.
        # Skip re-ingest to avoid duplicate post.live (SI remains observer for natives).
        try:
            from clevertree_chat import visitor_irc

            if visitor_irc.visitor_for_nick(nick):
                return
        except Exception:
            pass
        topic = topic_for_channel(self.prefix, target)
        if not topic:
            return
        if topic == "staff":
            return
        # Cache wire line + msgid for pin resolution (body without redundant <nick>).
        row_id = msgid
        try:
            from clevertree_chat import irc_log_cache

            appended = irc_log_cache.append_line(
                topic,
                body=body,
                visitor="",
                source="irc",
                nick=nick,
                channel=target,
                msgid=msgid,
            )
            if appended and appended.get("id"):
                row_id = str(appended["id"])
        except Exception:
            pass
        # Owner answer → propose staff approval (administrator may still force via approve)
        lower = body.lower()
        if lower.startswith("!answer ") or lower.startswith("si answer:"):
            answer = body.split(" ", 1)[1].strip() if " " in body else ""
            if lower.startswith("si answer:"):
                answer = body.split(":", 1)[1].strip()
            if answer:
                try:
                    self._fold_owner_answer(topic, answer, nick, tags=tags)
                except Exception as exc:
                    log.warning("IRC answer fold failed: %s", exc)
            return
        # Read-only Q&A — !question / !investigate (same path); never a debate claim
        if (
            lower == "!investigate"
            or lower.startswith("!investigate ")
            or lower == "!question"
            or lower.startswith("!question ")
        ):
            try:
                self._request_question(topic, body, nick)
            except Exception as exc:
                log.warning("IRC question/investigate failed: %s", exc)
            return
        # Other !commands stay out of the debate map
        if body.startswith("!"):
            return
        fp = _fingerprint(topic, body)
        self._echo_ids.add(fp)
        try:
            self._submit_from_irc(topic, body, nick, msgid=row_id)
        except Exception as exc:
            log.warning("IRC→submit failed: %s", exc)
            self._echo_ids.discard(fp)

    def _request_question(self, topic: str, text: str, nick: str) -> None:
        from clevertree_chat import question
        from clevertree_chat.channel_asr import default_channel_reply
        from clevertree_chat.live_runtime import live_ai_enabled

        focus = question.parse_command(text)
        if focus is None:
            return
        # MCP-only cutover: no enqueue / no provider drain kick
        if not live_ai_enabled() or not question.enabled():
            default_channel_reply(
                topic,
                "SI: host AI backends are paused (MCP-only curation). "
                "Use Cursor/Grok → https://api.clevertree.chat/mcp "
                "(get_decide_context). Staff !approve still works.",
                "clevertree-si",
            )
            return
        cmd = "investigate" if text.strip().lower().startswith("!investigate") else "question"
        result = question.request_question(
            topic,
            focus=focus,
            nick=nick,
            source="irc",
            command=cmd,
            reply=default_channel_reply,
        )
        if result.get("ok") and not result.get("deferred"):
            try:
                from clevertree_chat.live_runtime import drain_question_jobs

                drain_question_jobs(limit=1)
            except Exception as exc:
                log.warning("question drain kick failed: %s", exc)
    def _fold_owner_answer(
        self,
        topic: str,
        answer: str,
        nick: str,
        *,
        tags: dict[str, Any] | None = None,
    ) -> None:
        """Queue (or apply) an owner answer into owner-answers.md + rules.md.

        Permanent rules folds require staff approval unless the speaker is an
        authenticated administrator (then still queued with auto-announce so
        history is clear; admin may ``!approve`` immediately).
        """
        from clevertree_chat import live_runtime as live
        from clevertree_chat import staff_approval
        from clevertree_chat.staff_roles import is_authoritative_admin

        service = live.open_service()
        root = Path(service.debate.repo.path)
        page = topic  # review rooms use page==topic
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        line = f"- ({stamp}) <{nick}> {answer.strip()}\n"
        answers_rel = f"pages/{page}/topics/{topic}/owner-answers.md"
        answers_path = root / answers_rel
        prev = answers_path.read_text(encoding="utf-8") if answers_path.is_file() else "# Owner answers\n\n"
        if not prev.endswith("\n"):
            prev += "\n"
        writes: dict[str, str] = {answers_rel: prev + line}
        rules_rel = "rules.md"
        rules_path = root / rules_rel
        rules_prev = (
            rules_path.read_text(encoding="utf-8")
            if rules_path.is_file()
            else "# Debate rules\n\n"
        )
        note = f"\n## Owner answer ({topic})\n\n{answer.strip()}\n"
        if note.strip() not in rules_prev:
            writes[rules_rel] = rules_prev.rstrip() + "\n" + note
        item = staff_approval.enqueue(
            kind="rules",
            summary=f"fold IRC owner answer for {topic} from {nick}",
            writes=writes,
            source=f"irc:!answer:{topic}",
            meta={"nick": nick, "topic": topic},
            announce=True,
        )
        client = self._client
        if client and client.ready:
            ch = self.ensure_channel(topic)
            if is_authoritative_admin(nick, tags, repo_root=root):
                client.privmsg(
                    ch,
                    f"Owner answer from {nick} queued as {item['id']} "
                    f"(administrator — !approve {item['id']} in #staff or PM).",
                )
            else:
                client.privmsg(
                    ch,
                    f"Owner answer from {nick} proposed as {item['id']} — "
                    "awaiting administrator approval in #staff.",
                )

    def _submit_from_irc(self, topic: str, body: str, nick: str, *, msgid: str = "") -> None:
        from clevertree_chat import live_runtime as live

        visitor = _visitor_for_nick(nick)
        # Ensure page exists
        live.resolve_page(url=f"irc://{self.prefix}/{topic}", visitor=visitor)
        code, result = live.dispatch(
            {
                "action": "submit",
                "topic": topic,
                "visitor": visitor,
                "body": body,
                "name": nick[:40] or None,
            },
            {},
            "",
        )
        if code != 200:
            raise RuntimeError(result.get("error") or f"submit {code}")
        live.fanout_submit(
            topic,
            visitor,
            result if isinstance(result, dict) else {},
            source="irc",
            nick=nick,
            msgid=msgid,
        )
        # fanout_submit already broadcasts + logs; ensure channel joined
        self.ensure_channel(topic)


def _irc_wire_body(text: str, *, author: str = "") -> str:
    """Body for IRC wire. Long SI replies become a ≤400-byte teaser; full text stays in room log."""
    from clevertree_chat.irc_client import IRC_PRIVMSG_SOFT_MAX, truncate_utf8

    raw = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    label = (author or "").strip()
    # Prefixed SI deep dives: short teaser so PRIVMSG is not a wall of text.
    first = raw.split("\n", 1)[0].strip()
    lower_first = first.lower()
    if lower_first.startswith("si batch:") or lower_first.startswith("si investigate"):
        head = first
        if len(head) > 180:
            head = head[:177] + "…"
        teaser = f"{head} — Full steps in the room."
        return truncate_utf8(teaser, IRC_PRIVMSG_SOFT_MAX)
    body = " ".join(line.strip() for line in raw.split("\n") if line.strip())
    msg = f"<{label}> {body}" if label else body
    # Generic long posts: truncate on the wire (room keeps full via log/WS).
    return truncate_utf8(msg, IRC_PRIVMSG_SOFT_MAX)


def _fingerprint(topic: str, body: str) -> str:
    raw = f"{topic}\0{body.strip()}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


def _visitor_for_nick(nick: str) -> str:
    """Stable UUID5 for IRC nick → Cleverchat visitor."""
    return str(uuidlib.uuid5(uuidlib.NAMESPACE_URL, f"irc:clevertree:{nick.lower()}"))


def start_bridge() -> IrcBridge | None:
    global _bridge
    if not enabled():
        return None
    with _lock:
        if _bridge is None:
            _bridge = IrcBridge()
            _bridge.start()
        return _bridge


def stop_bridge() -> None:
    global _bridge
    with _lock:
        if _bridge is not None:
            _bridge.stop()
            _bridge = None

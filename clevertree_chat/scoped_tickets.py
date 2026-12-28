"""One-use, account-bound Relay tickets for private operations."""

import re
import secrets
import time

from clevertree_chat import mcp_auth


class ScopedTickets:
    def __init__(self, directory, prefix, ttl, valid, allowed, denied, busy):
        self.directory = directory
        self.prefix = prefix
        self.token_format = re.compile(re.escape(prefix) + r"[a-zA-Z0-9_-]{43}")
        self.ttl = ttl
        self.valid = valid
        self.allowed = allowed
        self.denied = denied
        self.busy = busy

    def _session(self, session_id):
        return mcp_auth._session_principal(
            mcp_auth._read_json(mcp_auth._session_path(session_id)) or {}
        )

    def prepare(self, scope, principal):
        if not self.valid(scope) or not self.allowed(scope, principal):
            return self.denied
        with mcp_auth._lock():
            session_id = principal["session_id"]
            session = self._session(session_id)
            if not session or not self.allowed(scope, session):
                return self.denied
            now = time.time()
            pending = total = 0
            directory = mcp_auth.auth_root() / self.directory
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            for path in directory.glob("*.json"):
                record = mcp_auth._read_json(path) or {}
                if record.get("expires_epoch", 0) <= now:
                    path.unlink(missing_ok=True)
                else:
                    total += 1
                    pending += record.get("session_id") == session_id
            if pending >= 16 or total >= 256:
                return {"ok": False, "error": self.busy}
            ticket = self.prefix + secrets.token_urlsafe(32)
            mcp_auth._write_json(directory / (mcp_auth._hash(ticket) + ".json"), {
                "scope": scope, "session_id": session_id, "expires_epoch": now + self.ttl,
            })
        return {"ok": True, "ticket": ticket, "expires_in": self.ttl}

    def redeem(self, arguments):
        scope = dict(arguments)
        ticket = scope.pop("ticket", None)
        if not isinstance(ticket, str) or not self.token_format.fullmatch(ticket) or not self.valid(scope):
            return self.denied
        path = mcp_auth.auth_root() / self.directory / (mcp_auth._hash(ticket) + ".json")
        with mcp_auth._lock():
            record = mcp_auth._read_json(path) or {}
            if record.get("expires_epoch", 0) <= time.time() or record.get("scope") != scope:
                return self.denied
            session = self._session(record["session_id"])
            if not session or not self.allowed(scope, session):
                return self.denied
            path.unlink()
        return {"ok": True, "active": True, "account": session["gateway_account"], **scope}

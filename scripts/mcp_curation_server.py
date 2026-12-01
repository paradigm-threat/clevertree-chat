#!/usr/bin/env python3
"""Clevertree curation/fleet MCP — stdio JSON-RPC for Cursor (and compatible clients).

Supports Content-Length framing (LSP-style) and newline-delimited JSON-RPC.
Public read tools need no auth. Writes: CLEVERTREE_MCP_WRITE_TOKEN / ACL.

Env:
  CLEVERTREE_COMMENTS_PATH — comments SoT checkout
  CLEVERTREE_LIVE_ROOT — host live var
  CLEVERTREE_MCP_WRITE_TOKEN — bearer for writes
  CLEVERTREE_MCP_AUTO_AUTH — 1 for local Cursor stdio only
  RELAY_OPS_URL — default http://127.0.0.1:7780
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from clevertree_chat import mcp_http  # noqa: E402

# Detected after first inbound message: "content-length" | "ndjson"
_MODE: str | None = None


def _log(msg: str) -> None:
    sys.stderr.write(f"clevertree-mcp: {msg}\n")
    sys.stderr.flush()


def _read_message() -> dict | None:
    """Read one JSON-RPC message (Content-Length or NDJSON)."""
    global _MODE
    line = sys.stdin.buffer.readline()
    if not line:
        return None
    stripped = line.lstrip()
    if stripped.startswith(b"{") or stripped.startswith(b"["):
        _MODE = "ndjson"
        try:
            return json.loads(line.decode("utf-8"))
        except json.JSONDecodeError as exc:
            _log(f"ndjson parse error: {exc}")
            return None

    _MODE = "content-length"
    headers: dict[str, str] = {}
    while True:
        if line in (b"\r\n", b"\n"):
            break
        try:
            key, val = line.decode("utf-8").split(":", 1)
            headers[key.strip().lower()] = val.strip()
        except ValueError:
            pass
        line = sys.stdin.buffer.readline()
        if not line:
            return None
        if line in (b"\r\n", b"\n"):
            break
        if line.lstrip().startswith(b"{"):
            try:
                return json.loads(line.decode("utf-8"))
            except json.JSONDecodeError:
                return None
    length = int(headers.get("content-length") or "0")
    if length <= 0:
        return None
    body = sys.stdin.buffer.read(length)
    return json.loads(body.decode("utf-8"))


def _write_message(msg: dict) -> None:
    data = json.dumps(msg, ensure_ascii=False).encode("utf-8")
    if _MODE == "ndjson":
        sys.stdout.buffer.write(data + b"\n")
    else:
        sys.stdout.buffer.write(f"Content-Length: {len(data)}\r\n\r\n".encode("ascii"))
        sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()


def _handle(msg: dict) -> dict | None:
    import os

    auth = ""
    if os.environ.get("CLEVERTREE_MCP_AUTO_AUTH", "").strip() in {"1", "true", "yes"}:
        tok = (os.environ.get("CLEVERTREE_MCP_WRITE_TOKEN") or "").strip()
        if tok:
            auth = f"Bearer {tok}"
    code, body = mcp_http.handle_jsonrpc(msg, authorization=auth)
    if body is None:
        return None
    if isinstance(body, dict):
        body.pop("_mcp_session_id", None)
    return body


def main() -> None:
    _log(f"stdio ready root={ROOT}")
    while True:
        try:
            msg = _read_message()
        except Exception as exc:
            _log(f"read failed: {exc}")
            break
        if msg is None:
            break
        try:
            resp = _handle(msg)
        except Exception as exc:
            _log(f"handle failed: {exc}")
            mid = msg.get("id") if isinstance(msg, dict) else None
            if mid is not None:
                _write_message(
                    {
                        "jsonrpc": "2.0",
                        "id": mid,
                        "error": {"code": -32603, "message": str(exc)[:300]},
                    }
                )
            continue
        if resp is not None:
            _write_message(resp)


if __name__ == "__main__":
    main()

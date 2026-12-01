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

from clevertree_chat import mcp_curation  # noqa: E402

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
    # NDJSON: first non-empty line is JSON object
    if stripped.startswith(b"{") or stripped.startswith(b"["):
        _MODE = "ndjson"
        try:
            return json.loads(line.decode("utf-8"))
        except json.JSONDecodeError as exc:
            _log(f"ndjson parse error: {exc}")
            return None

    # Content-Length framing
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
            # Mixed: body arrived without blank line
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
    mid = msg.get("id")
    method = msg.get("method") or ""
    params = msg.get("params") or {}

    if method == "initialize":
        client_proto = ""
        if isinstance(params, dict):
            client_proto = str(params.get("protocolVersion") or "")
        # Echo client version when known; else stable default
        proto = client_proto or "2024-11-05"
        return {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "protocolVersion": proto,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "clevertree-curation", "version": "0.1.1"},
            },
        }
    if method in {"notifications/initialized", "initialized"}:
        return None
    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {"tools": mcp_curation.tool_schemas()},
        }
    if method == "tools/call":
        name = (params.get("name") or "").strip()
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            arguments = {}
        auth = None
        meta = params.get("_meta") or {}
        if isinstance(meta, dict):
            auth = meta.get("authorization") or meta.get("Authorization")
        auth = auth or arguments.pop("authorization", None) or arguments.pop("Authorization", None)
        subject = arguments.pop("subject", None)
        result = mcp_curation.call_tool(
            name, arguments, authorization=auth, subject=subject
        )
        is_err = bool(result.get("error")) and not result.get("ok", True)
        return {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(result, indent=2, ensure_ascii=False),
                    }
                ],
                "isError": is_err,
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if mid is not None:
        return {
            "jsonrpc": "2.0",
            "id": mid,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }
    return None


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

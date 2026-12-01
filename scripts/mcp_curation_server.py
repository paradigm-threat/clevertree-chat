#!/usr/bin/env python3
"""Clevertree curation/fleet MCP — stdio JSON-RPC for Cursor (and compatible clients).

Public read tools need no auth. Writes require CLEVERTREE_MCP_WRITE_TOKEN (Bearer)
or subject listed in staff/mcp-acl.json / var/…/mcp-acl.json.

Env:
  CLEVERTREE_COMMENTS_PATH — comments SoT checkout
  CLEVERTREE_LIVE_ROOT — host live var
  CLEVERTREE_MCP_WRITE_TOKEN — bearer for writes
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


def _read_message() -> dict | None:
    """Read one LSP-style Content-Length framed JSON-RPC message from stdin."""
    headers: dict[str, str] = {}
    while True:
        line = sys.stdin.buffer.readline()
        if not line:
            return None
        if line in (b"\r\n", b"\n"):
            break
        try:
            key, val = line.decode("utf-8").split(":", 1)
            headers[key.strip().lower()] = val.strip()
        except ValueError:
            continue
    length = int(headers.get("content-length") or "0")
    if length <= 0:
        return None
    body = sys.stdin.buffer.read(length)
    return json.loads(body.decode("utf-8"))


def _write_message(msg: dict) -> None:
    data = json.dumps(msg, ensure_ascii=False).encode("utf-8")
    sys.stdout.buffer.write(f"Content-Length: {len(data)}\r\n\r\n".encode("ascii"))
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()


def _handle(msg: dict) -> dict | None:
    mid = msg.get("id")
    method = msg.get("method") or ""
    params = msg.get("params") or {}

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "clevertree-curation", "version": "0.1.0"},
            },
        }
    if method == "notifications/initialized":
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
        # Optional meta auth from _meta or arguments
        auth = None
        meta = params.get("_meta") or {}
        if isinstance(meta, dict):
            auth = meta.get("authorization") or meta.get("Authorization")
        auth = auth or arguments.pop("authorization", None) or arguments.pop("Authorization", None)
        subject = arguments.pop("subject", None)
        result = mcp_curation.call_tool(
            name, arguments, authorization=auth, subject=subject
        )
        return {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "content": [
                    {"type": "text", "text": json.dumps(result, indent=2, ensure_ascii=False)}
                ],
                "isError": not bool(result.get("ok", True))
                and "error" in result
                and result.get("error")
                not in ("", None),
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
    while True:
        msg = _read_message()
        if msg is None:
            break
        resp = _handle(msg)
        if resp is not None:
            _write_message(resp)


if __name__ == "__main__":
    main()

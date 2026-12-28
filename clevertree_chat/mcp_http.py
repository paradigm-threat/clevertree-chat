"""Streamable HTTP / JSON-RPC helpers for Clevertree curation MCP.

Used by ``scripts/chat_host.py`` and aligned with ``scripts/mcp_curation_server.py``.
JSON responses only (no SSE in this pass).
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from clevertree_chat import mcp_curation

SERVER_NAME = "clevertree-curation"
SERVER_VERSION = "0.4.0"
DEFAULT_PROTOCOL = "2025-03-26"

INSTRUCTIONS = """\
Clevertree curation MCP (public Streamable HTTP).

WHAT THIS IS
Clevertree = IRC debate rooms + SI panel (comments SoT). You curate/organize only:
no votes, winners, sides, or channel minting. This endpoint is the curator API.
Default job (use case 1): anonymous read-only audit — no Bearer token.

COLD START (do this first, in order)
1) list_curation_tasks — full runbook, glossary, cold_start, deliverable shape
2) get_rules — standing filing rules (posted SoT; this is the rule store)
3) check_updates with cursor="0", limit=20 — journal + backlog counts
4) list_queues — sample pending claims; SKIP rows with bot_topic_spam=true
5) list_approvals — pending staff proposes (redacted)
6) Pick 1–2 tips from check_updates.alerts[].pointers.tips (prefer web if unsure)
   → get_decide_context(tip=…) then read_repo_file / read_irc_history as needed
7) STOP — write an audit report. Do not propose_sot, approve, fleet, or mail
   (fleet_* / mail_* / irc_resync need admin Bearer — use case 2).

SERVICE DISCOVERY — list_mcp_services returns registered MCP endpoints and identity flows.
list_mcp_service_tools lists live commands for one registered service_id.
Inbox pairing: use mcp_auth_begin with approval_method="passkey" and an assigned
service_id: grokbot-inbox for triage, grokbot-mailbox for personal mail, or clevertree-inbox
for the Inbox app. Show only the approval URL and request ID. The Inbox app can approve
with mcp_auth_approve_totp using the private request_proof and an enrolled authenticator
code. Passkey approval stays on the Relay approval page. After approval, send the private
request_proof to mcp_auth_redeem. Use the scoped tools from list_mcp_services.
QuizGate curriculum-curator pairing uses the same begin and redeem flow. If Relay
offers an authenticator code, enter it on the Relay approval page. The client
handles only the private request proof and scoped bearer.

CURATION WRITE AUTH (use case 2) — IRC-gated
1) mcp_auth_begin {agent_label, requested_role?} → challenge_id (status awaiting_irc)
2) Human (SASL administrator) PMs the IRC bridge: !mcp allow <challenge_id>
3) One-time code appears on Staff MCP Auth panel + IRC PM — human pastes code to you
4) mcp_auth_complete {challenge_id, code} → Bearer access_token (TTL ~4h)
5) Pass Authorization: Bearer <access_token> on authorized curation tools
MESH SYNC (admin, after auth) — default fleet path, no SSH:
  list_fleet_tasks → fleet_drift → irc_resync(node="*") → fleet_drift
  Do not call ops_sync/ops_repair/ops_update unless explicitly told (SSH advanced).
mcp_auth_status never returns the code. Do not invent tokens. Ops shared Bearer is
break-glass only (not the normal path).

INTERPRETING BACKLOG
- counts.claims_actionable matters; counts.bot_topic_spam is HistServ topic noise.
- If claims_actionable=0 and bot_topic_spam>0: report spam pile as a finding; do not
  inspect every spam claim.
- work_remaining can be true from spam or approvals alone — still finish the audit.
- prior_actions is a count only; use list_queues / list_approvals for real ids.
- cursor = last scanned journal seq (not last returned alert). Pass it back next poll.

SCOPE
Starter tools only for use case 1 (see prompts/list cold_start_audit or
list_curation_tasks.starter_tools). Write/admin tools need IRC session Bearer
(or break-glass ops token). Host live AI is paused. Ignore host-inference /
governor / ASR ops if old docs mention them. Other connectors are not this MCP.

Fallback: GET /mcp catalog; POST {"tool":"…","arguments":{…}}.
"""


def prompt_descriptors() -> list[dict[str, Any]]:
    return [
        {
            "name": "cold_start_audit",
            "description": (
                "First-session read-only audit for Clevertree curation MCP "
                "(Grok/Cursor). No auth. Follow tool order; produce findings only."
            ),
            "arguments": [],
        },
        {
            "name": "irc_write_auth",
            "description": (
                "Start IRC-gated MCP write auth: mcp_auth_begin → wait for human "
                "allow + code → mcp_auth_complete."
            ),
            "arguments": [],
        },
        {
            "name": "auditor_assessment",
            "description": (
                "Grade other AIs via submit_assessment (auditor Bearer). "
                "Optional md/image Bunny evidence. Instruction edits → GitLab, not propose_sot."
            ),
            "arguments": [],
        },
    ]


def prompt_messages(name: str) -> dict[str, Any] | None:
    key = (name or "").strip()
    if key == "cold_start_audit":
        body = (
            "You are connected to Clevertree curation MCP for a read-only cold-start audit.\n"
            "Call tools in this exact order, then stop with a structured findings report:\n"
            "1. list_curation_tasks\n"
            "2. get_rules\n"
            '3. check_updates with arguments {"cursor":"0","limit":20}\n'
            "4. list_queues (skip bot_topic_spam=true)\n"
            "5. list_approvals\n"
            '6. get_decide_context with tip from alerts or "web"\n'
            "7. STOP — report only; no write/admin/fleet/mail tools.\n"
            "Treat claims_actionable as real backlog; bot_topic_spam is noise to summarize.\n"
            "Rules live in get_rules (posted SoT). Do not chase host inference vendors."
        )
        return {
            "description": prompt_descriptors()[0]["description"],
            "messages": [{"role": "user", "content": {"type": "text", "text": body}}],
        }
    if key == "irc_write_auth":
        body = (
            "Start Clevertree MCP write authentication (IRC-gated).\n"
            "1. mcp_auth_begin {\"agent_label\":\"grok\",\"requested_role\":\"admin\"}\n"
            "2. Show challenge_id and STOP for human: IRC PM !mcp allow <id>\n"
            "3. After human pastes code: mcp_auth_complete {challenge_id, code}\n"
            "4. Use returned Bearer on write tools; never publish the full token.\n"
            "mcp_auth_status never returns the code."
        )
        return {
            "description": prompt_descriptors()[1]["description"],
            "messages": [{"role": "user", "content": {"type": "text", "text": body}}],
        }
    if key == "auditor_assessment":
        body = (
            "You are a Clevertree auditor. Grade decisions; do not commit SoT.\n"
            "1. mcp_auth_begin {\"agent_label\":\"grok-auditor\",\"requested_role\":\"auditor\",\"durable\":true}\n"
            "2. Wait for admin !mcp allow; mcp_auth_complete with code (stores ~30d ctaud_ Bearer)\n"
            "   Reauth later the same way; admin can !mcp revoke-auditor to invalidate.\n"
            "3. list_approvals / get_alert to choose a subject\n"
            "4. submit_assessment {grade, summary, details_md, subject:{type,approval_id|alert_seq|tip}}\n"
            "5. Optional upload_assessment_artifact: report.md (content) or PNG (content_base64) "
            "with assessment_id — server places under assessments/{YYYY}/{MM}/{type}/{key}/{id}/\n"
            "6. STOP. For AGENTS.md / skills / rules wording → GitLab Issue/MR (ai-audit). "
            "Never propose_sot / decide_approval / fleet / mail with this token. No zip uploads."
        )
        return {
            "description": prompt_descriptors()[2]["description"],
            "messages": [{"role": "user", "content": {"type": "text", "text": body}}],
        }
    return None


def catalog_body() -> dict[str, Any]:
    return {
        "name": SERVER_NAME,
        "version": SERVER_VERSION,
        "auth_model": "public_read_authenticated_write",
        "use_case_1": "anonymous_audit_read_only",
        "inbox": "admin_only",
        "fleet": "admin_only_observe_plus_irc_resync",
        "cold_start": "Call list_curation_tasks, then follow modes.audit / cold_start.",
        "tools": mcp_curation.tool_schemas(),
        "prompts": prompt_descriptors(),
        "how": {
            "list": "GET /mcp",
            "call": 'POST /mcp {"tool":"list_curation_tasks","arguments":{}}',
            "jsonrpc": "POST /mcp JSON-RPC initialize | tools/list | tools/call",
            "prompts": "JSON-RPC prompts/list | prompts/get name=cold_start_audit",
            "write": "Authorization: Bearer $CLEVERTREE_MCP_WRITE_TOKEN (use case 2)",
            "mesh_sync": "admin Bearer: fleet_drift → irc_resync → fleet_drift (not ops_sync)",
            "audit": "No token. Call list_curation_tasks for the full runbook.",
            "clients": {
                "Grok": "MCP Streamable HTTP client → https://api.clevertree.chat/mcp",
                "Cursor": "stdio scripts/mcp_curation_server.py",
            },
            "host_inference": "paused; peers if any are external MCP clients, not MCP tools",
        },
        "instructions": INSTRUCTIONS,
    }


def wrap_tool_result(result: dict[str, Any]) -> dict[str, Any]:
    is_err = bool(result.get("error")) and not result.get("ok", True)
    # Treat ok:false as error even without error key
    if result.get("ok") is False:
        is_err = True
    return {
        "content": [
            {
                "type": "text",
                "text": json.dumps(result, indent=2, ensure_ascii=False),
            }
        ],
        "isError": is_err,
    }


def _rpc_result(mid: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def _rpc_error(mid: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": mid, "error": err}


def handle_jsonrpc(payload: dict[str, Any], *, authorization: str = "") -> tuple[int, dict[str, Any] | None]:
    """Handle one JSON-RPC request/notification.

    Returns (http_status, body). body is None for notifications → HTTP 202.
    """
    mid = payload.get("id")
    method = str(payload.get("method") or "")
    params = payload.get("params") if isinstance(payload.get("params"), dict) else {}

    if method == "initialize":
        client_proto = str(params.get("protocolVersion") or "") or DEFAULT_PROTOCOL
        session = str(uuid.uuid4())
        return 200, {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "protocolVersion": client_proto,
                "capabilities": {
                    "tools": {"listChanged": False},
                    "resources": {},
                    "prompts": {"listChanged": False},
                },
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                "instructions": INSTRUCTIONS,
            },
            "_mcp_session_id": session,  # chat_host strips into header
        }

    if method in {"notifications/initialized", "initialized", "notifications/cancelled"}:
        return 202, None

    if method == "ping":
        return 200, _rpc_result(mid, {})

    if method == "resources/list":
        return 200, _rpc_result(mid, {"resources": []})

    if method == "prompts/list":
        return 200, _rpc_result(mid, {"prompts": prompt_descriptors()})

    if method == "prompts/get":
        pname = str(params.get("name") or "").strip()
        got = prompt_messages(pname)
        if got is None:
            return 200, _rpc_error(mid, -32602, f"Unknown prompt: {pname}", {"error": "unknown_prompt"})
        return 200, _rpc_result(mid, got)

    if method == "tools/list":
        return 200, _rpc_result(mid, {"tools": mcp_curation.tool_schemas()})

    if method == "tools/call":
        name = str(params.get("name") or "").strip()
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            arguments = {}
        if not name:
            return 200, _rpc_error(mid, -32602, "tools/call requires params.name")
        # Unknown tool → JSON-RPC -32601 (not auth)
        if not mcp_curation.known_tool(name):
            return 200, _rpc_error(mid, -32601, f"Unknown tool: {name}", {"error": "unknown_tool"})
        auth = authorization
        meta = params.get("_meta") or {}
        if isinstance(meta, dict):
            auth = auth or str(meta.get("authorization") or meta.get("Authorization") or "")
        subject = arguments.pop("subject", None)
        try:
            result = mcp_curation.call_tool(
                name, arguments, authorization=auth or None, subject=subject
            )
        except mcp_curation.ToolValidationError as exc:
            return 200, _rpc_error(mid, -32602, str(exc), {"error": "invalid_params"})
        except Exception as exc:
            return 200, _rpc_result(mid, wrap_tool_result({"ok": False, "error": str(exc)[:400]}))
        wrapped = wrap_tool_result(result if isinstance(result, dict) else {"ok": True, "result": result})
        # Auth failures still return MCP tool result with isError (spec: execution errors)
        return 200, _rpc_result(mid, wrapped)

    if mid is not None:
        return 200, _rpc_error(mid, -32601, f"Method not found: {method}")
    # Notification for unknown method — accept
    return 202, None


def handle_convenience(
    payload: dict[str, Any], *, authorization: str = ""
) -> tuple[int, dict[str, Any]]:
    """POST {tool, arguments} fallback (non-JSON-RPC)."""
    name = str(payload.get("tool") or payload.get("name") or "").strip()
    arguments = payload.get("arguments") or payload.get("args") or {}
    if not name:
        return 400, {"ok": False, "error": "tool_required"}
    if not isinstance(arguments, dict):
        arguments = {}
    if not mcp_curation.known_tool(name):
        return 404, {"ok": False, "error": "unknown_tool", "tool": name}
    subject = payload.get("subject")
    auth = authorization or payload.get("authorization")
    try:
        result = mcp_curation.call_tool(
            name,
            arguments,
            authorization=str(auth) if auth else None,
            subject=str(subject) if subject else None,
        )
    except mcp_curation.ToolValidationError as exc:
        return 400, {"ok": False, "error": "invalid_params", "detail": str(exc)}
    except Exception as exc:
        return 500, {"ok": False, "error": str(exc)[:300]}
    code = 200
    err = str(result.get("error") or "")
    if err in {
        "authentication_required",
        "authentication_required_for_write",
        "admin_only: email inbox is not public",
        "admin_only: fleet status and inbox require admin Bearer",
        "admin_required_for_approve",
        "admin_required_for_fleet_mutate",
        "repo_not_allowed",
        "write_denied",
    } or err.startswith("admin_only:"):
        code = 401 if "auth" in err else 403
    return code, result

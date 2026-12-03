"""Append-only AI assessment store + Bunny evidence (md + images, smart folders).

Auditor role may submit/upload; assessments never apply SoT writes.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import threading
import time
import uuid
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

from clevertree_chat import mcp_acl
from clevertree_chat.bunny_upload import bunny_configured, put_bytes, sha256_hex
from clevertree_chat.media_allowlist import classify_upload, normalize_ext

log = logging.getLogger("clevertree.mcp_assessments")

_lock = threading.RLock()

GRADES = frozenset(
    {
        "agree",
        "disagree",
        "duplicate",
        "low_quality",
        "ambiguous_rule",
        "needs_human",
    }
)
SUBJECT_TYPES = frozenset({"approval", "alert", "tip", "rule", "misc"})

_SAFE_SEG = re.compile(r"[^a-z0-9._-]+")
_MD_MAX = 32 * 1024
_SUMMARY_MAX = 500
_IMAGE_MAX = 8 * 1024 * 1024  # 8 MiB per assessment image
_MD_FILE_MAX = 256 * 1024

_SUBMIT_HITS: dict[str, deque[float]] = defaultdict(deque)
_UPLOAD_HITS: dict[str, deque[float]] = defaultdict(deque)
_RATE_WINDOW_S = 3600.0
_SUBMIT_MAX = 30
_UPLOAD_MAX = 20

_ASSESS_IMAGE_EXT = frozenset({"jpg", "jpeg", "png", "gif", "webp"})
_ASSESS_MD_EXT = frozenset({"md", "markdown"})


def assessments_dir() -> Path:
    path = mcp_acl.live_root() / "assessments"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _index_path() -> Path:
    return assessments_dir() / "index.jsonl"


def _record_path(assessment_id: str) -> Path:
    return assessments_dir() / f"{assessment_id}.json"


def _safe_segment(raw: str, *, fallback: str = "misc", maxlen: int = 64) -> str:
    s = (raw or "").strip().lower()
    s = _SAFE_SEG.sub("-", s).strip("-._")
    if not s:
        s = fallback
    return s[:maxlen]


def _rate_ok(bucket: dict[str, deque[float]], key: str, limit: int) -> bool:
    now = time.time()
    q = bucket[key or "unknown"]
    while q and now - q[0] > _RATE_WINDOW_S:
        q.popleft()
    if len(q) >= limit:
        return False
    q.append(now)
    return True


def _utc_parts() -> tuple[str, str]:
    t = time.gmtime()
    return time.strftime("%Y", t), time.strftime("%m", t)


def _utc_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def bunny_prefix_for(
    *,
    subject_type: str,
    subject_key: str,
    assessment_id: str,
) -> str:
    yyyy, mm = _utc_parts()
    st = _safe_segment(subject_type, fallback="misc")
    sk = _safe_segment(subject_key, fallback="unknown")
    aid = _safe_segment(assessment_id, fallback="unknown")
    return f"assessments/{yyyy}/{mm}/{st}/{sk}/{aid}/"


def subject_key_from(subject: dict[str, Any]) -> str:
    st = str(subject.get("type") or "misc").strip().lower()
    if st == "approval":
        return _safe_segment(str(subject.get("approval_id") or ""), fallback="unknown")
    if st == "alert":
        seq = subject.get("alert_seq")
        if seq is None or str(seq).strip() == "":
            return "unknown"
        return _safe_segment(f"a{seq}", fallback="unknown")
    if st == "tip":
        return _safe_segment(str(subject.get("tip") or ""), fallback="unknown")
    if st == "rule":
        return "rules"
    return _safe_segment(str(subject.get("tip") or subject.get("approval_id") or "misc"))


def _normalize_subject(raw: dict[str, Any] | None) -> dict[str, Any]:
    src = dict(raw or {})
    st = str(src.get("type") or "misc").strip().lower()
    if st not in SUBJECT_TYPES:
        st = "misc"
    out: dict[str, Any] = {
        "type": st,
        "approval_id": str(src.get("approval_id") or "").strip()[:64],
        "alert_seq": None,
        "tip": str(src.get("tip") or "").strip()[:128],
    }
    seq = src.get("alert_seq")
    if seq is not None and str(seq).strip() != "":
        try:
            out["alert_seq"] = int(seq)
        except (TypeError, ValueError):
            out["alert_seq"] = str(seq).strip()[:32]
    return out


def _approval_exists(approval_id: str) -> bool:
    if not approval_id:
        return False
    try:
        from clevertree_chat import staff_approval

        for row in staff_approval.list_pending():
            if str(row.get("id") or "") == approval_id:
                return True
        # Also check archived/applied if present
        path = staff_approval.approvals_dir() / "pending.json"
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return any(str(r.get("id") or "") == approval_id for r in data)
    except Exception:
        pass
    return False


def _append_index(row: dict[str, Any]) -> None:
    line = json.dumps(row, ensure_ascii=False) + "\n"
    with _index_path().open("a", encoding="utf-8") as fh:
        fh.write(line)


def _load_record(assessment_id: str) -> dict[str, Any] | None:
    path = _record_path(assessment_id)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _save_record(item: dict[str, Any]) -> None:
    aid = str(item.get("id") or "")
    path = _record_path(aid)
    path.write_text(json.dumps(item, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _announce_staff(item: dict[str, Any]) -> None:
    try:
        from clevertree_chat.irc_bridge import get_bridge
        from clevertree_chat.staff_roles import DEFAULT_STAFF_CHANNEL, load_staff_config

        bridge = get_bridge()
        if bridge is None or bridge._client is None or not bridge._client.ready:  # noqa: SLF001
            log.info(
                "assessment %s grade=%s (no IRC)",
                item.get("id"),
                item.get("grade"),
            )
            return
        cfg = load_staff_config()
        ch = cfg.channel or DEFAULT_STAFF_CHANNEL
        if not ch.startswith("#"):
            ch = f"#{ch}"
        sub = item.get("subject") or {}
        ref = (
            sub.get("approval_id")
            or (f"alert={sub.get('alert_seq')}" if sub.get("alert_seq") is not None else "")
            or sub.get("tip")
            or sub.get("type")
            or ""
        )
        msg = (
            f"assessment id={item.get('id')} grade={item.get('grade')} "
            f"agent={item.get('agent_label')} subject={sub.get('type')}:{ref} "
            f":: {(item.get('summary') or '')[:120]}"
        )
        if ch not in bridge._joined:  # noqa: SLF001
            bridge._client.join(ch)  # noqa: SLF001
            bridge._joined.add(ch)  # noqa: SLF001
        bridge._client.privmsg(ch, msg)  # noqa: SLF001
    except Exception as exc:
        log.debug("assessment announce: %s", exc)


def submit_assessment(
    *,
    grade: str,
    summary: str = "",
    details_md: str = "",
    subject: dict[str, Any] | None = None,
    score: float | None = None,
    evidence_urls: list[str] | None = None,
    agent_label: str = "",
    announce: bool = True,
    principal: dict[str, Any] | None = None,
) -> dict[str, Any]:
    prin = principal or {}
    agent = (
        (agent_label or "").strip()
        or str(prin.get("agent_label") or "")
        or str(prin.get("subject") or "auditor")
    )[:64]
    if not _rate_ok(_SUBMIT_HITS, agent, _SUBMIT_MAX):
        return {"ok": False, "error": "rate_limited"}

    g = (grade or "").strip().lower()
    if g not in GRADES:
        return {
            "ok": False,
            "error": "invalid_grade",
            "allowed": sorted(GRADES),
        }

    sub = _normalize_subject(subject)
    unresolved = False
    if sub["type"] == "approval" and sub.get("approval_id"):
        if not _approval_exists(str(sub["approval_id"])):
            unresolved = True

    details = details_md or ""
    if len(details.encode("utf-8")) > _MD_MAX:
        return {"ok": False, "error": "details_too_large", "max_bytes": _MD_MAX}

    urls: list[str] = []
    for u in evidence_urls or []:
        s = str(u or "").strip()
        if s.startswith("https://") and len(s) < 2048:
            urls.append(s)
        if len(urls) >= 16:
            break

    aid = uuid.uuid4().hex[:12]
    sk = subject_key_from(sub)
    prefix = bunny_prefix_for(
        subject_type=str(sub["type"]),
        subject_key=sk,
        assessment_id=aid,
    )
    item: dict[str, Any] = {
        "id": aid,
        "ts": _utc_iso(),
        "agent_label": agent,
        "subject": sub,
        "grade": g,
        "score": score,
        "summary": (summary or "").strip()[:_SUMMARY_MAX],
        "details_md": details,
        "evidence_urls": urls,
        "bunny_prefix": prefix,
        "status": "open",
        "unresolved_ref": unresolved,
    }
    with _lock:
        _save_record(item)
        _append_index(
            {
                "id": aid,
                "ts": item["ts"],
                "grade": g,
                "agent_label": agent,
                "subject_type": sub["type"],
                "subject_key": sk,
                "status": "open",
                "summary": item["summary"],
            }
        )
    if announce:
        _announce_staff(item)
    return {
        "ok": True,
        "id": aid,
        "assessment": item,
        "unresolved_ref": unresolved,
    }


def get_assessment(*, assessment_id: str = "", id: str = "") -> dict[str, Any]:
    aid = (assessment_id or id or "").strip()
    if not aid:
        return {"ok": False, "error": "missing_assessment_id"}
    item = _load_record(aid)
    if not item:
        return {"ok": False, "error": "not_found"}
    return {"ok": True, "assessment": item}


def count_open_assessments(*, sample_limit: int = 5) -> dict[str, Any]:
    """Fast open-assessment tally for ``check_updates`` (index scan, newest first)."""
    lim = max(0, min(int(sample_limit or 0), 20))
    open_n = 0
    sample: list[str] = []
    path = _index_path()
    if not path.is_file():
        return {"open": 0, "sample_ids": []}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except Exception:
        return {"open": 0, "sample_ids": []}
    for line in reversed(lines):
        line = line.strip()
        if not line:
            continue
        try:
            meta = json.loads(line)
        except Exception:
            continue
        if not isinstance(meta, dict):
            continue
        aid = str(meta.get("id") or "")
        if not aid:
            continue
        item = _load_record(aid)
        status = str((item or meta).get("status") or "open").strip().lower()
        if status != "open":
            continue
        open_n += 1
        if lim and len(sample) < lim:
            sample.append(aid)
    return {"open": open_n, "sample_ids": sample}


def list_assessments(
    *,
    approval_id: str = "",
    alert_seq: str | int | None = None,
    tip: str = "",
    grade: str = "",
    status: str = "",
    limit: int = 50,
    include_details: bool = False,
) -> dict[str, Any]:
    lim = max(1, min(int(limit or 50), 200))
    rows: list[dict[str, Any]] = []
    path = _index_path()
    if path.is_file():
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except Exception:
            lines = []
        for line in reversed(lines):
            line = line.strip()
            if not line:
                continue
            try:
                meta = json.loads(line)
            except Exception:
                continue
            if not isinstance(meta, dict):
                continue
            aid = str(meta.get("id") or "")
            item = _load_record(aid) if aid else None
            if not item:
                continue
            sub = item.get("subject") or {}
            if approval_id and str(sub.get("approval_id") or "") != approval_id:
                continue
            if alert_seq is not None and str(alert_seq).strip() != "":
                if str(sub.get("alert_seq")) != str(alert_seq).strip():
                    continue
            if tip and str(sub.get("tip") or "") != tip:
                continue
            if grade and str(item.get("grade") or "") != grade.strip().lower():
                continue
            if status and str(item.get("status") or "") != status.strip().lower():
                continue
            out = dict(item)
            if not include_details:
                details = str(out.get("details_md") or "")
                if len(details) > 280:
                    out["details_md"] = details[:280] + "…"
                    out["details_truncated"] = True
            rows.append(out)
            if len(rows) >= lim:
                break
    return {"ok": True, "assessments": rows, "count": len(rows)}


def _classify_assessment_file(
    *,
    filename: str,
    data: bytes,
    content_type: str = "",
) -> dict[str, Any]:
    ext = normalize_ext(filename)
    if ext in _ASSESS_MD_EXT or (not ext and (content_type or "").startswith("text/")):
        # Markdown / plain text only — reject if binary-looking
        if b"\x00" in data[:1024]:
            return {"ok": False, "error": "binary_not_allowed"}
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            return {"ok": False, "error": "md_must_be_utf8"}
        if len(data) > _MD_FILE_MAX:
            return {"ok": False, "error": "file_too_large", "max_bytes": _MD_FILE_MAX}
        safe_name = _safe_segment(Path(filename).name or "report.md", fallback="report.md", maxlen=80)
        if not safe_name.endswith(".md"):
            safe_name = f"{safe_name}.md"
        return {
            "ok": True,
            "kind": "md",
            "mime": "text/markdown",
            "ext": "md",
            "safe_filename": safe_name,
        }

    if ext not in _ASSESS_IMAGE_EXT:
        return {
            "ok": False,
            "error": "file_type_not_allowed",
            "hint": "assessment artifacts: .md or images (.jpg/.png/.gif/.webp) only",
        }
    if len(data) > _IMAGE_MAX:
        return {"ok": False, "error": "file_too_large", "max_bytes": _IMAGE_MAX}

    classified = classify_upload(
        filename=filename,
        content_type=content_type or f"image/{ext if ext != 'jpg' else 'jpeg'}",
        data=data,
        declared_kind="image",
    )
    if not classified.get("ok"):
        return classified
    if classified.get("kind") != "image":
        return {"ok": False, "error": "file_type_not_allowed"}
    mime = str(classified.get("mime") or "")
    if not mime.startswith("image/"):
        return {"ok": False, "error": "file_type_not_allowed"}
    safe_name = _safe_segment(
        Path(filename).name or f"image.{classified.get('ext') or ext}",
        fallback=f"image.{classified.get('ext') or 'png'}",
        maxlen=80,
    )
    return {
        "ok": True,
        "kind": "image",
        "mime": mime,
        "ext": classified.get("ext") or ext,
        "safe_filename": safe_name,
    }


def upload_assessment_artifact(
    *,
    filename: str,
    content: str = "",
    content_base64: str = "",
    assessment_id: str = "",
    subject_type: str = "",
    approval_id: str = "",
    alert_seq: str | int | None = None,
    tip: str = "",
    agent_label: str = "",
    principal: dict[str, Any] | None = None,
) -> dict[str, Any]:
    prin = principal or {}
    agent = (
        (agent_label or "").strip()
        or str(prin.get("agent_label") or "")
        or str(prin.get("subject") or "auditor")
    )[:64]
    if not _rate_ok(_UPLOAD_HITS, agent, _UPLOAD_MAX):
        return {"ok": False, "error": "rate_limited"}
    if not bunny_configured():
        return {"ok": False, "error": "bunny_not_configured"}

    name = (filename or "").strip()
    if not name or "/" in name or "\\" in name or ".." in name:
        return {"ok": False, "error": "invalid_filename"}

    data: bytes
    if content_base64:
        try:
            data = base64.b64decode(content_base64, validate=False)
        except Exception:
            return {"ok": False, "error": "invalid_base64"}
    elif content:
        data = content.encode("utf-8")
    else:
        return {"ok": False, "error": "missing_content"}

    classified = _classify_assessment_file(filename=name, data=data)
    if not classified.get("ok"):
        return classified

    aid = (assessment_id or "").strip()
    item = _load_record(aid) if aid else None
    if aid and not item:
        return {"ok": False, "error": "assessment_not_found"}

    if item:
        prefix = str(item.get("bunny_prefix") or "")
        if not prefix:
            sub = item.get("subject") or {}
            prefix = bunny_prefix_for(
                subject_type=str(sub.get("type") or "misc"),
                subject_key=subject_key_from(sub),
                assessment_id=aid,
            )
            item["bunny_prefix"] = prefix
    else:
        # Pre-submit inbox folder
        sub = _normalize_subject(
            {
                "type": subject_type or "misc",
                "approval_id": approval_id,
                "alert_seq": alert_seq,
                "tip": tip,
            }
        )
        upload_id = uuid.uuid4().hex[:12]
        yyyy, mm = _utc_parts()
        prefix = (
            f"assessments/{yyyy}/{mm}/_inbox/"
            f"{_safe_segment(agent, fallback='auditor')}/{upload_id}/"
        )

    safe_fn = str(classified["safe_filename"])
    sha = sha256_hex(data)
    # report.md convenience: stable name once per folder
    if classified["kind"] == "md" and safe_fn in {"report.md", "report.markdown"}:
        bunny_path = f"{prefix.rstrip('/')}/report.md"
    else:
        bunny_path = f"{prefix.rstrip('/')}/{sha[:12]}_{safe_fn}"

    put = put_bytes(data, bunny_path=bunny_path, content_type=str(classified["mime"]))
    if not put.get("ok"):
        return put

    url = str(put.get("url") or "")
    if item:
        urls = list(item.get("evidence_urls") or [])
        if url and url not in urls:
            urls.append(url)
            item["evidence_urls"] = urls[:32]
        with _lock:
            _save_record(item)

    return {
        "ok": True,
        "url": url,
        "path": bunny_path,
        "folder": prefix,
        "sha256": sha,
        "kind": classified["kind"],
        "mime": classified["mime"],
        "assessment_id": aid or None,
    }

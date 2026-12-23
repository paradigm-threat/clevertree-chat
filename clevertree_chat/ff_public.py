"""Public, pinned Forgotten Future story and IRC surface."""
from __future__ import annotations

from collections import OrderedDict, deque
from functools import lru_cache
import hashlib
import json
import mimetypes
import os
import re
import subprocess
import threading
import time
import unicodedata
from urllib.parse import quote

TOPIC = "forgotten-future"
ROOM = "#" + TOPIC
GUEST_NICK = "ff-mcp-guest"
GITLAB = "https://gitlab.com/clevertree/ff-story/-/blob/"
FAQ = "public-reference/faq.json"
INDEX = "manuscript/chapters.json"
SYNOPSIS = "manuscript/synopsis.md"
TIMELINE = "world-building/timeline/timeline.md"
EDITIONS = {
    "Young Adult": "manuscript/MANUSCRIPT_YOUNG_ADULT.md",
    "13+": "manuscript/MANUSCRIPT_13_PLUS.md",
}
PUBLISHED = {FAQ, INDEX, SYNOPSIS, TIMELINE, *EDITIONS.values(), "README.md", "chapters/INDEX.md", "manuscript/FOREWORD.md"}
CHAPTER = re.compile(r"^## Chapter (\d+):\s+(.+)$", re.M)
BEATS = re.compile(
    r"^(?:\*\*(?:Chapter|Scene) Beats:\*\*|#{2,3}[ \t]+(?:Chapter|Scene) Beats:?)[ \t]*$",
    re.M | re.I,
)
ARCHIVE_NOTICE = re.compile(r"^> Archived draft[^\n]*\n*", re.I)
BEATS_END = re.compile(
    r"^\*\*(?:YA Progress|13\+ Progress|POV|Draft|Structural choice|Witness|YA note).*|^#{1,3}[ \t]|^\*\*\*[ \t]*$",
    re.M,
)
TEXT = {".md", ".json"}
MEDIA = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif", ".mp3", ".ogg", ".mp4"}


def allowed_path(path: str) -> bool:
    if path in PUBLISHED:
        return True
    if re.fullmatch(r"chapters/chapter_[0-9]+_[a-z0-9_-]+\.md", path):
        return True
    return (
        path.startswith("media/")
        and all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_. -]*", part) and ".." not in part for part in path.split("/"))
        and os.path.splitext(path)[1].lower() in MEDIA
    )


def git(repo: str, *args: str) -> bytes:
    return subprocess.check_output(
        ["git", "-C", repo, *args], stderr=subprocess.DEVNULL, timeout=8,
    )


class Snapshot:
    def __init__(self, repo: str, commit: str):
        if not repo or not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise ValueError("Published story snapshot is unavailable.")
        if git(repo, "cat-file", "-t", commit).strip() != b"commit":
            raise ValueError("Published story snapshot is unavailable.")
        self.repo, self.commit = repo, commit
        self.files: dict[str, tuple[str, int]] = {}
        for row in git(repo, "ls-tree", "-rlz", commit).split(b"\0"):
            if not row:
                continue
            info, filename = row.split(b"\t", 1)
            mode, kind, oid, size = info.decode("ascii").split()
            path = filename.decode("utf-8", "replace")
            if mode == "100644" and kind == "blob" and allowed_path(path):
                self.files[path] = (oid, int(size))
        required = {FAQ, INDEX, SYNOPSIS, TIMELINE, *EDITIONS.values()}
        if not required.issubset(self.files):
            raise ValueError("Published story snapshot is incomplete.")

    def citation(self, path: str, section: str | None = None) -> dict:
        result = {"path": path, "commit": self.commit, "url": GITLAB + self.commit + "/" + quote(path)}
        if section:
            result["section"] = section
        return result

    def metadata(self, path: str) -> dict:
        if path not in self.files:
            raise ValueError("File is outside the published snapshot.")
        suffix = os.path.splitext(path)[1].lower()
        return {**self.citation(path), "bytes": self.files[path][1], "binary": suffix not in TEXT,
                "media_type": mimetypes.guess_type(path)[0] or "application/octet-stream"}

    def text(self, path: str) -> str:
        meta = self.metadata(path)
        if meta["binary"] or meta["bytes"] > 2_000_000:
            raise ValueError("Story source is unavailable as text.")
        return git(self.repo, "cat-file", "blob", self.files[path][0]).decode("utf-8")

    def read(self, path: str, start: int, limit: int) -> dict:
        result = self.metadata(path)
        if not result["binary"]:
            lines = self.text(path).splitlines()
            part = []
            budget = 16000
            for line in lines[start - 1:start - 1 + limit]:
                if len(line) > budget and part:
                    break
                if len(line) > budget:
                    result["line_truncated"] = True
                part.append(line[:budget])
                budget -= min(len(line) + 1, budget)
            result.update({"start_line": start, "content": "\n".join(part), "total_lines": len(lines),
                           "next_line": start + len(part) if start + len(part) <= len(lines) else None})
        return result

    def chapters(self) -> list[dict]:
        rows = json.loads(self.text(INDEX))
        results = []
        for item in rows:
            path = "chapters/" + item["filename"]
            if path in self.files:
                results.append({"chapter": item["id"], "title": item["title"], "citation": self.citation(path)})
        return results

    @staticmethod
    def chapter_sections(source: str) -> dict:
        matches = list(CHAPTER.finditer(source))
        return {int(match[1]): (match[2].strip(), source[match.end():matches[i + 1].start() if i + 1 < len(matches) else len(source)].strip())
                for i, match in enumerate(matches)}

    @staticmethod
    def section(text: str, title: str) -> str:
        section = re.search(r"^## " + re.escape(title) + r"[ \t]*\n(.*?)(?=^#{1,2}[ \t]|\Z)", text, re.M | re.S)
        return section[1].strip() if section else ""

    def chapter(self, row: dict, drafted_only: bool, drafts: dict) -> dict:
        number = row["chapter"]
        result = dict(row)
        path = row["citation"]["path"]
        chapter_text = self.text(path)
        difference = self.section(chapter_text, "Edition Differences")
        if difference:
            result["edition_difference"] = {
                "status": "Edition difference",
                "text": difference,
                "citation": {**self.citation(path, "Edition Differences"),
                             "url": self.citation(path)["url"] + "#edition-differences"},
            }
        observations = []
        result["drafted"] = []
        for edition, (edition_path, sections) in drafts.items():
            title, body = sections.get(number, ("", ""))
            draft = re.search(r"^## Draft\s*\n(.*?)(?=^#{1,2} |\Z)", body, re.M | re.S)
            prose = draft[1].strip().strip("-* \r\n") if draft else ""
            notice = ARCHIVE_NOTICE.match(prose)
            if notice:
                prose = prose[notice.end():].lstrip()
            if title and title != row["title"]:
                observations.append(f"{edition} titles this chapter “{title}”.")
            if not prose or re.match(r"(?:\[|\()?\s*(?:draft pending|no draft|to be written|todo)", prose, re.I):
                observations.append(f"No prose draft found for {edition} in this snapshot.")
                continue
            # Preserve the authored wording instead of inferring events shared by both editions.
            excerpt = re.split(r"\n\s*\n", prose, maxsplit=1)[0]
            entry = {"status": "Archived draft", "edition": edition, "excerpt": excerpt[:1400],
                     "citation": self.citation(edition_path, f"Chapter {number}: {title} / Draft")}
            if notice:
                entry["archive_note"] = notice[0].strip().removeprefix("> ")
            result["drafted"].append(entry)
        if not drafted_only:
            beats = BEATS.search(chapter_text)
            raw_beats = BEATS_END.split(chapter_text[beats.end():], maxsplit=1)[0].rstrip() if beats else ""
            beat_text = raw_beats.strip()
            beats_citation = None
            if beats and beat_text:
                start_line = chapter_text.count("\n", 0, beats.start()) + 1
                end_line = chapter_text[:beats.end() + len(raw_beats)].count("\n") + 1
                beats_citation = self.citation(path, "Chapter Beats")
                beats_citation["url"] += f"#L{start_line}-{end_line}"
            section = "Current Plan Summary"
            synopsis = self.section(chapter_text, section)
            if not synopsis:
                section = "Synopsis"
                synopsis = self.section(chapter_text, section)
                separator = re.search(r"^\*\*(?:Chapter|Scene) Beats:\*\*|^\*\*(?:YA Progress|13\+ Progress|POV):\*\*|^\*\*\*$|^---$", synopsis, re.M | re.I)
                if separator:
                    synopsis = synopsis[:separator.start()]
            synopsis = re.sub(r"<!--.*?-->", "", synopsis, flags=re.S).strip()
            synopsis_citation = self.citation(path, section)
            synopsis_citation["url"] += "#" + section.lower().replace(" ", "-")
            result["planned"] = {
                "status": "Planned",
                "synopsis": synopsis,
                "synopsis_citation": synopsis_citation,
                "beats": beat_text[:8000],
                "beats_citation": beats_citation,
            }
            if not result["planned"]["synopsis"]:
                observations.append("No authored synopsis found in this snapshot.")
        result["source_notes"] = observations
        return result

    def outline(self, number: int | None, offset: int, limit: int, drafted_only: bool) -> dict:
        rows = self.chapters()
        if number is not None:
            rows = [row for row in rows if row["chapter"] == number]
            if not rows:
                raise ValueError("Chapter not found in the published snapshot.")
        drafts = {edition: (path, self.chapter_sections(self.text(path))) for edition, path in EDITIONS.items()}
        items = [self.chapter(row, drafted_only, drafts) for row in rows[offset:offset + limit]]
        result = page(items, offset, limit, len(rows))
        result["coverage"] = "The chapter synopsis and beats are the current plan. Current Plan Summaries take priority where present. The YA and 13+ editions are archived drafts. Limited third-person prose is planned."
        if not drafted_only:
            timeline = self.text(TIMELINE)
            timeline_entries = []
            selected = {row["chapter"] for row in items}
            heading = "Master Timeline"
            for line in timeline.splitlines():
                if line.startswith("## "):
                    heading = line[3:].strip()
                if not line.startswith("- **"):
                    continue
                references = {int(value) for value in re.findall(r"\b(?:Ch|Chapter)\s+(\d+)\b", line, re.I)}
                if selected.intersection(references) or (
                    number is None and offset == 0 and self._is_timeline_anchor(line)
                ):
                    timeline_entries.append({"status": "Planned", "text": line[2:],
                                             "citation": self.citation(TIMELINE, heading)})
            result["recap"] = {
                "status": "Planned",
                "paragraphs": [
                    {"chapter": row["chapter"], "text": row["planned"]["synopsis"],
                     "citation": row["planned"]["beats_citation"] if row["planned"]["synopsis_citation"]["section"] == "Current Plan Summary"
                                 and row["planned"]["beats_citation"] else row["planned"]["synopsis_citation"]}
                    for row in items if row["planned"]["synopsis"]
                ],
                "timeline": self.citation(TIMELINE),
                "timeline_context": timeline_entries,
            }
        return result

    @staticmethod
    def _is_timeline_anchor(line: str) -> bool:
        return any(marker in line for marker in (
            "**The Synodic Foundation.**", "**The Cataclysm.**", "**The Archivist Claim.**",
        ))


@lru_cache(maxsize=2)
def load_snapshot(repo: str, commit: str) -> Snapshot:
    return Snapshot(repo, commit)


def page(items: list, offset: int, limit: int, total: int) -> dict:
    return {"items": items, "total": total, "next_offset": offset + limit if offset + limit < total else None}


def integer(args: dict, name: str, default: int, minimum: int, maximum: int) -> int:
    value = args.get(name, default)
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be an integer between {minimum} and {maximum}.")
    return value


def property_string(args: dict, field: str, limit: int) -> str:
    value = args.get(field)
    if not isinstance(value, str) or not value or len(value) > limit:
        raise ValueError(f"Provide {field} (up to {limit} characters).")
    return value


OFFSET = {"type": "integer", "minimum": 0, "maximum": 10000}
CHAPTER_ARG = {"type": "integer", "minimum": 1, "maximum": 10000}
PAGING = {"offset": OFFSET, "limit": {"type": "integer", "minimum": 1, "maximum": 100}}
OUTLINE = {"chapter": CHAPTER_ARG, "drafted_only": {"type": "boolean"}}
TOOLS = {
    "get_faq": ("Read the public Forgotten Future FAQ.", {}, []),
    "list_files": ("List approved files in the published snapshot.", PAGING, []),
    "read_file": ("Read a bounded text slice or get public binary metadata.", {
        "path": {"type": "string"}, "start_line": {"type": "integer", "minimum": 1},
        "limit": {"type": "integer", "minimum": 1, "maximum": 100}}, ["path"]),
    "list_chapters": ("List chapters in the published index.", PAGING, []),
    "get_chapter": ("Read a chapter's planned synopsis and edition-specific draft excerpts.", OUTLINE, ["chapter"]),
    "get_story_outline": ("Read a cited recap, separating planned story events from draft excerpts.",
                          {**OUTLINE, "offset": OFFSET, "limit": {"type": "integer", "minimum": 1, "maximum": 10}}, []),
    "get_recent_messages": ("Read recent messages in the public Forgotten Future room.",
                            {"limit": {"type": "integer", "minimum": 1, "maximum": 50}}, []),
    "send_message": ("Post publicly in the Forgotten Future room as an MCP guest.",
                     {"message": {"type": "string"}, "request_id": {"type": "string"}}, ["message", "request_id"]),
}


def tool_list() -> list:
    return [{"name": name, "description": description,
             "inputSchema": {"type": "object", "properties": props, "required": required, "additionalProperties": False},
             "annotations": {"readOnlyHint": name != "send_message", "destructiveHint": False,
                             "idempotentHint": True, "openWorldHint": name in {"send_message", "get_recent_messages"}}}
            for name, (description, props, required) in TOOLS.items()]


class GuestPosting:
    """Bounded retry deduplication and a shared room budget, including concurrent callers."""
    def __init__(self):
        self.lock = threading.Lock()
        self.requests = OrderedDict()
        self.attempts = deque()

    def send(self, request_id: str, message: str) -> dict:
        from clevertree_chat.irc_client import IRC_PRIVMSG_SOFT_MAX

        body = "[MCP guest] " + message.strip()
        if (not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", request_id)
                or not message.strip() or message.lstrip().startswith(("!", "/"))
                or any(unicodedata.category(c) in {"Cc", "Cs"} for c in message)
                or len(body.encode()) > IRC_PRIVMSG_SOFT_MAX):
            raise ValueError("Use a single plain-text IRC message within the wire limit and a stable request_id.")
        digest = hashlib.sha256(body.encode()).hexdigest()
        now = time.monotonic()
        if not self.lock.acquire(blocking=False):
            return {"ok": False, "error": "room_busy"}
        try:
            while self.requests and next(iter(self.requests.values()))[0] <= now - 600:
                self.requests.popitem(last=False)
            if request_id in self.requests or any(row[1] == digest for row in self.requests.values()):
                return {"ok": False, "error": "duplicate_request"}
            while self.attempts and self.attempts[0] <= now - 60:
                self.attempts.popleft()
            if len(self.attempts) >= 4:
                return {"ok": False, "error": "rate_limited", "retry_after_secs": 60}
            self.attempts.append(now)
            self.requests[request_id] = (now, digest)
            message_id = post_to_irc(body)
        finally:
            self.lock.release()
        if not message_id:
            return {"ok": False, "error": "posting_unconfirmed", "channel": ROOM}
        return {"ok": True, "channel": ROOM, "message_id": message_id}


def post_to_irc(body: str) -> str | None:
    from clevertree_chat.irc_bridge import get_bridge
    from clevertree_chat.irc_client import IrcClient
    from clevertree_chat.visitor_irc import _irc_host, _irc_port, _irc_tls

    bridge = get_bridge()
    if bridge is None:
        return None
    bridge.ensure_channel(TOPIC)
    joined, delivered = threading.Event(), threading.Event()
    message_id = None

    def numeric(event: dict):
        if event.get("numeric") == "366" and ROOM in event.get("rest", "").split():
            joined.set()

    def echo(event: dict):
        nonlocal message_id
        if (event.get("target", "").lower() == ROOM and event.get("text") == body
                and event.get("nick", "").lower() == client.nick.lower()):
            message_id = event.get("msgid")
            delivered.set()

    client = IrcClient(host=_irc_host(), port=_irc_port(), nick=GUEST_NICK, user="ffmcp",
                       real="Forgotten Future MCP guest", tls=_irc_tls(), on_numeric=numeric, on_privmsg=echo)
    try:
        client.connect(timeout=4)
        if client.nick.lower() != GUEST_NICK or "echo-message" not in client.caps:
            return None
        client.join(ROOM)
        if not joined.wait(2):
            return None
        client.privmsg(ROOM, body)
        return message_id if delivered.wait(3) else None
    except (OSError, TimeoutError, ValueError):
        return None
    finally:
        client.close()


GUESTS = GuestPosting()


def execute(snapshot: Snapshot, name: str, args: dict) -> dict:
    if name not in TOOLS:
        raise ValueError("Unknown tool.")
    _, properties, required = TOOLS[name]
    if set(args).difference(properties) or set(required).difference(args):
        raise ValueError("Unexpected or missing tool arguments.")
    if name == "get_faq":
        entries = json.loads(snapshot.text(FAQ))
        for rows in entries.values():
            for entry in rows:
                if "sources" not in entry:
                    continue
                citations = []
                for source in entry["sources"]:
                    path, _, anchor = source["path"].partition("#")
                    if path not in snapshot.files or anchor != "chapter-beats":
                        continue
                    citation = snapshot.citation(path, "Chapter Beats")
                    citation["url"] += "#" + anchor
                    citations.append({"label": source["label"], **citation})
                entry["sources"] = citations
        return {"entries": entries, "citation": snapshot.citation(FAQ)}
    if name == "list_files" or name == "list_chapters":
        offset = integer(args, "offset", 0, 0, 10000)
        limit = integer(args, "limit", 30, 1, 100)
        if name == "list_chapters":
            rows = snapshot.chapters()
            return page(rows[offset:offset + limit], offset, limit, len(rows))
        paths = sorted(snapshot.files)
        return page([snapshot.metadata(path) for path in paths[offset:offset + limit]], offset, limit, len(paths))
    if name == "read_file":
        return snapshot.read(property_string(args, "path", 512), integer(args, "start_line", 1, 1, 100000),
                             integer(args, "limit", 60, 1, 100))
    if name in {"get_chapter", "get_story_outline"}:
        number = integer(args, "chapter", 1, 1, 10000) if "chapter" in args else None
        drafted_only = args.get("drafted_only", False)
        if type(drafted_only) is not bool:
            raise ValueError("drafted_only must be a boolean.")
        offset = integer(args, "offset", 0, 0, 10000)
        limit = integer(args, "limit", 5, 1, 10)
        if number is not None:
            offset, limit = 0, 1
        result = snapshot.outline(number, offset, limit, drafted_only)
        return result["items"][0] if name == "get_chapter" else result
    if name == "get_recent_messages":
        from clevertree_chat.mcp_curation import read_irc_history
        limit = integer(args, "limit", 20, 1, 50)
        return read_irc_history(tip=TOPIC, limit=limit)
    if os.environ.get("FF_ALLOW_MCP_CHAT_POSTS") != "1":
        return {"ok": False, "error": "guest_posting_disabled"}
    return GUESTS.send(property_string(args, "request_id", 80), property_string(args, "message", 500))


def rpc(payload: dict | None, *, health: bool = False) -> tuple[int, dict]:
    try:
        snapshot = load_snapshot(os.environ.get("FF_PUBLIC_GIT_REPO", ""), os.environ.get("FF_PUBLIC_COMMIT", ""))
    except (OSError, ValueError, subprocess.SubprocessError):
        return 503, {"error": "Published Forgotten Future snapshot is unavailable."}
    if health:
        return 200, {"name": "ff-story", "mcpEnabled": True, "toolCount": len(TOOLS), "commit": snapshot.commit}
    if not isinstance(payload, dict) or payload.get("jsonrpc") != "2.0":
        return 400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
    method = payload.get("method")
    if "id" not in payload and isinstance(method, str) and method.startswith("notifications/"):
        return 202, {}
    response = {"jsonrpc": "2.0", "id": payload.get("id")}
    if method == "initialize":
        params = payload.get("params")
        version = params.get("protocolVersion") if isinstance(params, dict) else None
        return 200, {**response, "result": {
            "protocolVersion": version if version in ("2024-11-05", "2025-03-26", "2025-06-18") else "2025-03-26",
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "ff-story", "version": "1.0.0"},
        }}
    if method == "ping":
        return 200, {**response, "result": {}}
    if method == "tools/list":
        return 200, {**response, "result": {"tools": tool_list()}}
    if method != "tools/call":
        return 200, {**response, "error": {"code": -32601, "message": "Method not found"}}
    params = payload.get("params")
    args = params.get("arguments", {}) if isinstance(params, dict) else None
    name = params.get("name") if isinstance(params, dict) else None
    try:
        if not isinstance(args, dict) or not isinstance(name, str):
            raise ValueError("Provide a tool name and an arguments object.")
        data = execute(snapshot, name, args)
    except (ValueError, TypeError) as exc:
        data = {"ok": False, "error": str(exc)}
    except (OSError, subprocess.SubprocessError):
        data = {"ok": False, "error": "Published story source temporarily unavailable."}
    return 200, {**response, "result": {"structuredContent": data, "isError": data.get("ok") is False,
                                        "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}]}}

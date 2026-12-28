"""QuizGate question review on a dedicated GitLab branch."""

from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import tempfile

from clevertree_chat import service_registry

REF = "refs/heads/curation/mcp"
REMOTE_URLS = {
    "git@gitlab.com:clevertree/quizgate.git",
    "ssh://git@gitlab.com/clevertree/quizgate.git",
    "https://gitlab.com/clevertree/quizgate.git",
}
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}")
OID = re.compile(r"[a-f0-9]{40}")
DECISIONS = ("approved", "needs_revision", "practice_only", "withdrawn")
MODES = ("editorial", "practice", "unlock")
FIELDS = ("spoken", "symbolic", "choices", "correct", "promptMedia")
MEDIA_ID = re.compile(r"[a-z][a-z0-9_]{0,95}")
LOGGER = logging.getLogger(__name__)
STRING = {"type": "string"}
PACK = {"type": "string", "description": "Pack ID assigned to this service by list_mcp_services."}
QUESTION = {
    "pack": PACK,
    "question_id": {"type": "string", "description": "Question ID from list_curriculum_questions."},
}
REVISION = {"type": "string", "description": "GitLab commit SHA returned as revision by a curriculum read."}
WRITE = {
    **QUESTION,
    "revision": REVISION,
    "request_id": {
        "type": "string",
        "description": "Client-generated ID for this write. Reuse it with identical arguments only when retrying.",
    },
    "rationale": {"type": "string", "description": "Explanation recorded in the Git review history."},
}
PACK_SCOPE = "Unassigned packs return curriculum_pack_out_of_scope."
WRITE_CONCURRENCY = (
    "Pass the current curation/mcp HEAD as revision using the SHA from a fresh read. "
    "On stale_revision, reread and reassess the change before resubmitting. " + PACK_SCOPE
)
DEFINITIONS = {
    "list_curriculum_questions": (
        "List questions in an assigned QuizGate pack. Returns revision (GitLab SHA), pack_version, "
        "question IDs, review (empty object for an untouched question), and next_offset. " + PACK_SCOPE,
        {"pack": PACK, "revision": {**REVISION, "description": "Reuse the first page revision when paging."},
         "offset": {"type": "integer", "minimum": 0},
         "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 25},
         "mode": {"type": "string", "enum": list(MODES)},
         "review_status": {"type": "string", "enum": [*DECISIONS, "pending", "pending_second_review"]}},
        ("pack",),
    ),
    "get_curriculum_question": (
        "Read a question by pack and question_id. Returns the question payload, revision (GitLab SHA), "
        "review, history, and rendered configurations. " + PACK_SCOPE,
        QUESTION, tuple(QUESTION),
    ),
    "record_curriculum_decision": (
        "Record a review decision in the Git review branch. Curator access permits editorial decisions. "
        "Practice and unlock decisions require educator scope. " + WRITE_CONCURRENCY,
        {**WRITE, "decision": {"type": "string", "enum": list(DECISIONS)},
         "mode": {"type": "string", "enum": list(MODES)}},
        (*WRITE, "decision", "mode"),
    ),
    "edit_curriculum_question": (
        "Edit an assigned question. Edits invalidate approval for the previous question version. "
        + WRITE_CONCURRENCY,
        {**WRITE, "changes": {"type": "object", "additionalProperties": False,
          "properties": {**dict.fromkeys(("spoken", "symbolic", "correct"), STRING),
                         "choices": {"type": "array", "items": STRING},
                         "promptMedia": {"type": ["string", "null"]}}}},
        (*WRITE, "changes"),
    ),
}


class Rejected(Exception):
    """A safe, client-visible error code."""


def schemas():
    result = []
    for name, (description, properties, required) in DEFINITIONS.items():
        write = name.startswith(("edit_", "record_"))
        result.append({
            "name": name,
            "description": description,
            "inputSchema": {"type": "object", "properties": properties,
                            "required": list(required), "additionalProperties": False},
            "annotations": {"scope": "curriculum.curator", "readOnlyHint": not write,
                            "destructiveHint": False, "idempotentHint": write},
        })
    return result


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def text(value, maximum):
    return isinstance(value, str) and 0 < len(value.strip()) <= maximum and all(
        ord(ch) >= 32 and ch != "\x7f" for ch in value
    )


def matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


class Repository:
    def __init__(self, path, *, local=False):
        self.path = path
        self.local = local

    def git(self, *args, data=None, index=None, preserve_whitespace=False):
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_NO_REPLACE_OBJECTS": "1"}
        if index is not None:
            env["GIT_INDEX_FILE"] = index
        raw = subprocess.run(
            ["git", "--git-dir", str(self.path), *args], input=data, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, check=True, env=env, encoding="utf-8",
        ).stdout
        return raw if preserve_whitespace else raw.strip()

    def head(self):
        if not self.local:
            if self.git("remote", "get-url", "origin") not in REMOTE_URLS or self.git(
                "remote", "get-url", "--push", "origin",
            ) not in REMOTE_URLS:
                raise Rejected("unexpected_repository")
            self.git("fetch", "--no-tags", "--no-recurse-submodules", "origin", REF)
            return self.git("rev-parse", "--verify", "FETCH_HEAD^{commit}")
        return self.git("rev-parse", "--verify", f"{REF}^{{commit}}")

    def document(self, revision, path):
        return json.loads(self.git("show", f"{revision}:{path}"))

    def blob_sha256(self, revision, path):
        return hashlib.sha256(self.git("show", f"{revision}:{path}", preserve_whitespace=True).encode()).hexdigest()

    def has_blob(self, revision, paths):
        for path in paths:
            try:
                if self.git("cat-file", "-t", f"{revision}:{path}") == "blob":
                    return True
            except subprocess.CalledProcessError:
                continue
        return False

    def events(self, revision):
        out = self.git(
            "log", "--first-parent", "-z", "--grep=^QuizGate-Review: ",
            "--format=%H%x00%(trailers:key=QuizGate-Review,valueonly,separator=%x1f)", revision,
        )
        fields = out.rstrip("\x00").split("\x00")
        for commit, trailer in zip(fields[::2], fields[1::2]):
            if matches(OID, commit):
                try:
                    event = json.loads(trailer)
                except ValueError:
                    continue
                if isinstance(event, dict):
                    yield {**event, "commit": commit}

    def publish(self, revision, event, path=None, document=None):
        tree = self.git("rev-parse", f"{revision}^{{tree}}")
        if path is not None:
            with tempfile.TemporaryDirectory() as tmp:
                index = str(Path(tmp) / "index")
                blob = self.git("hash-object", "-w", "--stdin", data=json.dumps(
                    document, indent=2, ensure_ascii=False, allow_nan=False,
                ) + "\n")
                self.git("read-tree", revision, index=index)
                self.git("update-index", "--add", "--cacheinfo", f"100644,{blob},{path}", index=index)
                tree = self.git("write-tree", index=index)
        message = "QuizGate curriculum " + event["decision"] + "\n\nQuizGate-Review: " + json.dumps(
            event, ensure_ascii=True, separators=(",", ":"),
        ) + "\n"
        signing = [] if self.local else ["-S"]
        commit = self.git("commit-tree", *signing, tree, "-p", revision, data=message)
        try:
            if self.local:
                self.git("update-ref", REF, commit, revision)
            else:
                self.git("push", "--porcelain", "--no-follow-tags", "origin", f"{commit}:{REF}")
        except (subprocess.SubprocessError, OSError) as error:
            LOGGER.warning("QuizGate review publication did not confirm: %s", type(error).__name__)
            raise Rejected("publication_unconfirmed_retry_same_request_id") from error
        return commit


def validate_edit(repo, revision, pack, question, changes):
    if not isinstance(changes, dict) or not changes or set(changes) - set(FIELDS):
        raise Rejected("unsupported_question_fields")
    edited = {**question, **changes}
    for field, value in changes.items():
        if field == "choices":
            if (
                not isinstance(value, list) or not (2 if question.get("type") in {"picture", "world", "read"} else 3) <= len(value) <= 4
                or not all(text(choice, 300) for choice in value)
                or len({choice.strip().casefold() for choice in value}) != len(value)
            ):
                raise Rejected("invalid_choices")
        elif field == "promptMedia":
            if value is not None:
                if not isinstance(value, str):
                    raise Rejected("invalid_prompt_media")
                asset = value.removeprefix("drawable:").removeprefix("media:")
                if not matches(MEDIA_ID, asset):
                    raise Rejected("invalid_prompt_media")
                locations = [f"curricula/{pack}/media/{asset}.{ext}" for ext in ("png", "webp", "jpg")]
                if not value.startswith("media:"):
                    locations += [f"UnlockQuiz/res/drawable/{asset}.{ext}" for ext in ("xml", "png", "webp")]
                if not repo.has_blob(revision, locations):
                    raise Rejected("prompt_media_not_found")
        elif not text(value, 400):
            raise Rejected("invalid_question_text")
    if {"choices", "correct"} & changes.keys() and edited.get("choices"):
        if edited.get("correct") not in edited["choices"]:
            raise Rejected("correct_answer_not_in_choices")
        if "choices" in changes and question.get("choiceMedia"):
            raise Rejected("media_choices_require_maintainer_review")
    if edited == question:
        raise Rejected("no_question_change")
    return edited


def review_state(events, digest, version, *, double_review=False):
    by_mode = {}
    disputed = set()
    for event in events:
        if event.get("decision") == "edited":
            break
        mode = event.get("mode")
        if (
            mode not in MODES or event.get("question_digest") != digest
            or event.get("pack_version") != version or event.get("educator") is not True
        ):
            continue
        if event.get("decision") == "needs_revision":
            disputed.add(mode)
        by_mode.setdefault(mode, {}).setdefault(event.get("actor"), event.get("decision"))
    state = {}
    for mode, actors in by_mode.items():
        decision = next(iter(actors.values()))
        approvals = sum(item == "approved" for item in actors.values())
        if decision == "approved" and (double_review or mode in disputed or "editorial" in disputed) and approvals < 2:
            decision = "pending_second_review"
        state[mode] = decision
    if state.get("editorial") in {"needs_revision", "withdrawn", "pending_second_review"}:
        state.pop("practice", None)
        state.pop("unlock", None)
    if "practice_only" in state.values():
        state.pop("unlock", None)
    return state


def execute(repo, name, args, profile, actor):
    _, properties, required = DEFINITIONS[name]
    if set(args) - properties.keys() or any(key not in args for key in required):
        raise Rejected("invalid_arguments")
    pack = args["pack"]
    if not matches(ID, pack) or pack not in profile["packs"]:
        raise Rejected("curriculum_pack_out_of_scope")
    double_review = pack in profile.get("double_review_packs", [])
    revision = repo.head()
    path = f"curricula/{pack}/curriculum.json"
    document = repo.document(revision, path)
    manifest = repo.document(revision, f"curricula/{pack}/manifest.json")
    version = manifest["version"]
    items = document["items"]
    events = [event for event in repo.events(revision) if event.get("pack") == pack]
    question_id = args.get("question_id")
    question = None
    if name != "list_curriculum_questions":
        if not matches(ID, question_id):
            raise Rejected("invalid_question_id")
        matches_item = [item for item in items if item["id"] == question_id]
        if len(matches_item) != 1:
            raise Rejected("question_not_found")
        question = matches_item[0]
    if name == "list_curriculum_questions":
        offset, limit = args.get("offset", 0), args.get("limit", 25)
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
            raise Rejected("invalid_pagination")
        if args.get("revision", revision) != revision:
            raise Rejected("stale_revision")
        mode, status = args.get("mode", "editorial"), args.get("review_status")
        if mode not in MODES or status not in (None, *DECISIONS, "pending", "pending_second_review"):
            raise Rejected("invalid_review_filter")
        by_id = {}
        for event in events:
            by_id.setdefault(event.get("question_id"), []).append(event)
        rows = []
        for item in items:
            state = review_state(by_id.get(item["id"], []), fingerprint(item), version, double_review=double_review)
            if status is None or state.get(mode, "pending") == status:
                rows.append({"id": item["id"], "spoken": item.get("spoken", ""), "review": state})
        if offset > len(rows):
            raise Rejected("invalid_pagination")
        end = min(offset + limit, len(rows))
        return {"ok": True, "revision": revision, "pack": pack, "pack_version": version,
                "age_min": manifest.get("ageMin"), "age_max": manifest.get("ageMax"),
                "next_offset": end if end < len(rows) else None,
                "questions": rows[offset:end]}
    history = [event for event in events if event.get("question_id") == question_id]
    digest = fingerprint(question)
    if name == "get_curriculum_question":
        asks = repo.document(revision, f"curricula/{pack}/asks.json")
        generated = [row for row in asks.get("asks", []) if isinstance(row, dict)
                     and row.get("question_id") == question_id]
        return {"ok": True, "revision": revision, "pack_version": version, "question": question,
                "review": review_state(history, digest, version, double_review=double_review), "history": history[:50],
                "rendered_configurations": generated, "renderings_need_regeneration": (
                    asks.get("content_sha256") != repo.blob_sha256(revision, path)
                )}
    if not matches(ID, args["request_id"]) or not text(args["rationale"], 1000):
        raise Rejected("invalid_request_id_or_rationale")
    request_digest = fingerprint([name, args])
    for event in events:
        if event.get("actor") == actor and event.get("request_id") == args["request_id"]:
            if event.get("request_digest") != request_digest:
                raise Rejected("request_id_reused")
            return {"ok": True, "commit": event["commit"], "replayed": True}
    if args["revision"] != revision:
        raise Rejected("stale_revision")
    educator = profile["scope"] == "curriculum.educator"
    event = {
        "actor": actor, "educator": educator, "pack": pack, "pack_version": version,
        "question_id": question_id, "question_digest": digest, "reviewed_revision": revision,
        "request_id": args["request_id"], "request_digest": request_digest, "rationale": args["rationale"],
    }
    if name == "record_curriculum_decision":
        decision, mode = args["decision"], args["mode"]
        if decision not in DECISIONS or mode not in MODES:
            raise Rejected("invalid_decision")
        if mode != "editorial" and not educator:
            raise Rejected("educator_scope_required")
        if mode != "editorial" and decision == "approved":
            asks = repo.document(revision, f"curricula/{pack}/asks.json")
            if asks.get("content_sha256") != repo.blob_sha256(revision, path):
                raise Rejected("regenerate_rendered_questions_before_approval")
        if decision == "practice_only" and mode == "unlock":
            raise Rejected("invalid_decision")
        event.update(decision=decision, mode=mode)
        commit = repo.publish(revision, event)
    else:
        edited = validate_edit(repo, revision, pack, question, args["changes"])
        document["items"] = [edited if item is question else item for item in items]
        event.update(decision="edited")
        commit = repo.publish(revision, event, path, document)
    return {"ok": True, "commit": commit, "branch": REF.removeprefix("refs/heads/"),
            "educator": educator, "decision": event["decision"]}


def call(name, args, principal):
    from fcntl import flock, LOCK_EX

    service = principal["service_id"]
    profile = service_registry.profile(service)
    path = os.environ.get("RELAY_CURRICULUM_GIT_DIR")
    if not profile or not path:
        return {"ok": False, "error": "curriculum_service_unavailable"}
    try:
        repo = Repository(Path(path).resolve(strict=True))
        with (repo.path / "quizgate-curation.lock").open("a") as lock:
            flock(lock, LOCK_EX)
            return execute(repo, name, args, profile, principal["gateway_account"])
    except Rejected as error:
        return {"ok": False, "error": str(error)}
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError) as error:
        LOGGER.warning("QuizGate curation failed: %s", type(error).__name__)
        return {"ok": False, "error": "curriculum_repository_unavailable"}

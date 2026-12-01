"""``!investigate`` is an alias of ``!question`` (read-only Q&A).

Implementation lives in ``clevertree_chat.question``. This module re-exports the
shared API so older imports / drain hooks keep working.
"""

from __future__ import annotations

from clevertree_chat.question import (  # noqa: F401
    ReplyFn,
    assemble_context,
    enabled,
    enqueue,
    list_pending_jobs,
    mark_job,
    parse_command,
    process_job,
    process_pending,
    queue_dir,
    request_investigate,
    request_question,
)

# Legacy name used by some callers expecting investigate-specific parse
def parse_investigate_command(text: str) -> str | None:
    return parse_command(text)

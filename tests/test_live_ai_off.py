"""MCP-only cutover: CLEVERTREE_LIVE_AI=0 gates."""

from __future__ import annotations

import os
import unittest
from unittest import mock

from clevertree_chat import live_runtime, question


class LiveAiOffTests(unittest.TestCase):
    def test_default_live_ai_off(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CLEVERTREE_LIVE_AI", None)
            self.assertFalse(live_runtime.live_ai_enabled())
            self.assertFalse(live_runtime.auto_drain_claims_enabled())

    def test_question_disabled_when_live_ai_off(self):
        with mock.patch.dict(
            os.environ,
            {"CLEVERTREE_LIVE_AI": "0", "CLEVERTREE_QUESTION": "1"},
            clear=False,
        ):
            self.assertFalse(question.enabled())

    def test_text_complete_refused(self):
        with mock.patch.dict(os.environ, {"CLEVERTREE_LIVE_AI": "0"}, clear=False):
            code, body = live_runtime.dispatch(
                {"action": "text_complete", "prompt": "hi", "topic": "web"},
                {},
            )
            self.assertEqual(code, 503)
            self.assertEqual(body.get("error"), "live_ai_disabled")

    def test_mcp_decide_still_works(self):
        with mock.patch.dict(os.environ, {"CLEVERTREE_LIVE_AI": "0"}, clear=False):
            code, body = live_runtime.dispatch(
                {
                    "action": "mcp_call",
                    "tool": "list_curation_tasks",
                    "arguments": {},
                    "topic": "web",
                },
                {},
            )
            self.assertEqual(code, 200)
            self.assertEqual(body.get("auth_model"), "public_read_authenticated_write")


if __name__ == "__main__":
    unittest.main()

"""!question / !investigate shared read-only Q&A path."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clevertree_chat import question, staff_approval


class ParseAliasTests(unittest.TestCase):
    def test_question_and_investigate_alias(self):
        self.assertEqual(question.parse_command("!question What is X?"), "What is X?")
        self.assertEqual(question.parse_command("!investigate focus me"), "focus me")
        self.assertEqual(question.parse_command("!investigate"), "")
        self.assertIsNone(question.parse_command("hello"))
        self.assertIsNone(question.parse_command("!answer no"))


class EtaTests(unittest.TestCase):
    def test_format_eta(self):
        self.assertIn("seconds", question.format_eta(20))
        self.assertIn("minutes", question.format_eta(120))
        self.assertIn("hours", question.format_eta(7200))
        self.assertIn("daily", question.format_eta(None))


class RequestQueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.env = mock.patch.dict(
            os.environ,
            {
                "CLEVERTREE_LIVE_ROOT": str(root),
                "CLEVERTREE_QUESTION": "1",
                # Question path requires host live AI (MCP-only default is off).
                "CLEVERTREE_LIVE_AI": "1",
            },
            clear=False,
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_deferred_still_enqueues(self):
        replies: list[str] = []

        def reply(topic, body, nick):
            replies.append(body)

        with mock.patch.object(
            question.quota,
            "check_investigate",
            return_value={
                "ok": False,
                "reason": "cooldown",
                "retry_after_s": 120,
                "remaining_day": 10,
                "message": "cooling",
            },
        ):
            out = question.request_question(
                "web",
                focus="hi",
                command="question",
                reply=reply,
            )
        self.assertTrue(out["ok"])
        self.assertTrue(out["deferred"])
        self.assertTrue(out["job_id"])
        self.assertEqual(len(question.list_pending_jobs()), 1)
        self.assertTrue(any("queued" in r.lower() for r in replies))
        self.assertTrue(any("minute" in r.lower() for r in replies))

    def test_process_on_topic_uploads_and_no_auto_faq(self):
        replies: list[str] = []

        def reply(topic, body, nick):
            replies.append(body)

        job = question.enqueue("web", focus="What is Clevertree?", command="question")
        model_json = json.dumps(
            {
                "verdict": "on_topic",
                "irc_summary": "Clevertree is a debate board product.",
                "markdown": "# Summary\n\nClevertree is a debate board.\n\n## Details\n\nMore.\n",
                "suggest_group": "",
                "recommend_new_group": None,
                "worth_permanent_faq": False,
                "faq_title": "",
                "faq_markdown": "",
            }
        )

        class FakeResult:
            text = model_json
            provider = "groq"
            model = "test-model"
            failover = False

        with mock.patch.object(
            question.quota,
            "consume_investigate",
            return_value={"ok": True, "reason": "", "retry_after_s": 0, "remaining_day": 5, "message": ""},
        ):
            with mock.patch(
                "clevertree_chat.providers.complete_on_provider",
                return_value=FakeResult(),
            ):
                with mock.patch.object(
                    question,
                    "_upload_markdown",
                    return_value={
                        "ok": True,
                        "url": "https://example.test/answer.md",
                        "object_id": "abc",
                    },
                ):
                    with mock.patch.object(staff_approval, "enqueue") as enq:
                        out = question.process_job(job, reply=reply)
        self.assertTrue(out["ok"])
        self.assertEqual(out["verdict"], "on_topic")
        self.assertIn("https://example.test/answer.md", replies[0])
        enq.assert_not_called()

    def test_worth_permanent_enqueues_faq_propose(self):
        job = question.enqueue("web", focus="FAQ me", command="investigate")
        model_json = json.dumps(
            {
                "verdict": "on_topic",
                "irc_summary": "Short.",
                "markdown": "# Summary\n\nShort.\n\n## Details\n\nLong.\n",
                "worth_permanent_faq": True,
                "faq_title": "What is Clevertree?",
                "faq_markdown": "Clevertree is …\n",
                "recommend_new_group": None,
            }
        )

        class FakeResult:
            text = model_json
            provider = "groq"
            model = "m"
            failover = False

        with mock.patch.object(
            question.quota,
            "consume_investigate",
            return_value={"ok": True, "reason": "", "retry_after_s": 0, "remaining_day": 5, "message": ""},
        ):
            with mock.patch(
                "clevertree_chat.providers.complete_on_provider",
                return_value=FakeResult(),
            ):
                with mock.patch.object(
                    question,
                    "_upload_markdown",
                    return_value={"ok": True, "url": "https://x/a.md", "object_id": "1"},
                ):
                    with mock.patch.object(
                        staff_approval,
                        "enqueue",
                        return_value={"id": "prop1"},
                    ) as enq:
                        out = question.process_job(job, reply=lambda *a: None)
        self.assertTrue(out["ok"])
        self.assertIn("prop1", out.get("proposes") or [])
        self.assertEqual(enq.call_args.kwargs.get("kind"), "faq")


if __name__ == "__main__":
    unittest.main()

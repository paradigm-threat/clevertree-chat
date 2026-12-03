"""Provider trace ring buffer, context profiles, preview/privacy actions."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clevertree_chat import context_profile, investigate, provider_trace, translate
from clevertree_chat.live_runtime import channel_info, dispatch


class ProviderTraceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.env = mock.patch.dict(
            "os.environ",
            {"CLEVERTREE_LIVE_ROOT": str(self.root)},
            clear=False,
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_record_and_list_cap(self):
        for i in range(55):
            provider_trace.record(
                kind="investigate",
                topic="il-general",
                messages=[{"role": "user", "content": f"line {i}"}],
                recipe={"n": i},
                provider="groq",
                model="test",
                response_text=f"out {i}",
            )
        rows = provider_trace.list_for_topic("il-general", limit=100)
        self.assertEqual(len(rows), provider_trace.PER_TOPIC_CAP)
        # Newest first
        self.assertEqual(rows[0]["recipe"]["n"], 54)
        got = provider_trace.get(rows[0]["id"])
        self.assertIsNotNone(got)
        self.assertIn("out 54", (got or {}).get("response", {}).get("text", ""))

    def test_redacts_data_uri_images(self):
        entry = provider_trace.record(
            kind="media_review",
            topic="web",
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "moderate"},
                        {
                            "type": "image_url",
                            "image_url": {"url": "data:image/jpeg;base64,AAAA"},
                        },
                    ],
                }
            ],
            recipe={},
            provider="groq",
            response_text='{"status":"clear"}',
        )
        content = entry["request"]["messages"][0]["content"]
        img = next(p for p in content if p.get("type") == "image_url")
        self.assertEqual(img["image_url"]["url"], "[data-uri redacted]")


class ContextProfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.env = mock.patch.dict(
            "os.environ",
            {"CLEVERTREE_LIVE_ROOT": str(self.root)},
            clear=False,
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_defaults_and_channel_override(self):
        base = context_profile.resolve("investigate", "il-general")
        self.assertEqual(base["recent_lines"], 30)
        self.assertFalse(base["include_si_panel"])

        path = context_profile.profiles_dir() / "il-general.json"
        path.write_text(
            json.dumps(
                {
                    "investigate": {
                        "recent_lines": 12,
                        "include_si_panel": True,
                        "system_addendum": "Prefer Hebrew labels.",
                    }
                }
            ),
            encoding="utf-8",
        )
        merged = context_profile.resolve("investigate", "il-general")
        self.assertEqual(merged["recent_lines"], 12)
        self.assertTrue(merged["include_si_panel"])
        self.assertIn("Hebrew", merged["system_addendum"])

    def test_privacy_env_and_file(self):
        self.assertFalse(context_profile.privacy_for_topic("web")["private"])
        path = context_profile.profiles_dir() / "secret.json"
        path.write_text(json.dumps({"privacy": {"private": True}}), encoding="utf-8")
        self.assertTrue(context_profile.privacy_for_topic("secret")["private"])
        with mock.patch.dict(
            "os.environ",
            {"CLEVERTREE_PRIVATE_TOPICS": "hidden-room"},
            clear=False,
        ):
            self.assertTrue(context_profile.privacy_for_topic("hidden-room")["private"])


class AssembleAndPreviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.env = mock.patch.dict(
            "os.environ",
            {
                "CLEVERTREE_LIVE_ROOT": str(self.root),
                "CLEVERTREE_TRANSLATE_FETCH_SI": "0",
            },
            clear=False,
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_investigate_assemble_and_preview(self):
        path = context_profile.profiles_dir() / "ga-general.json"
        path.write_text(
            json.dumps(
                {
                    "investigate": {
                        "include_pin": False,
                        "include_abuse_cues": False,
                        "system_addendum": "Keep axes short.",
                    }
                }
            ),
            encoding="utf-8",
        )
        with mock.patch(
            "clevertree_chat.question._context_lines",
            return_value=["<alice> hello claim", "<bob> counter point"],
        ):
            messages, recipe = investigate.assemble_context("ga-general", "fees")
            self.assertEqual(len(messages), 2)
            self.assertIn("READ-ONLY Q&A", messages[0]["content"])
            self.assertIn("fees", messages[1]["content"])
            self.assertEqual(recipe.get("topic"), "ga-general")
            self.assertTrue(recipe.get("question"))
            self.assertEqual(recipe.get("context_lines"), 2)
            # preview_context matches assemble; profile still returned separately
            code, body = dispatch(
                {
                    "action": "preview_context",
                    "kind": "investigate",
                    "topic": "ga-general",
                    "focus": "fees",
                },
                {},
            )
        self.assertEqual(code, 200)
        self.assertTrue(body.get("ok"))
        self.assertEqual(body["messages"], messages)
        self.assertEqual(body["recipe"]["topic"], recipe["topic"])
        self.assertEqual(body["profile"].get("system_addendum"), "Keep axes short.")
        self.assertFalse(body["profile"].get("include_pin"))

    def test_translate_assemble_and_preview(self):
        rows = [{"id": "m1", "nick": "alice", "body": "שלום"}]
        messages, recipe = translate.assemble_context("il-general", "en", rows)
        self.assertEqual(recipe["batch_size"], 1)
        self.assertEqual(recipe["target_lang"], "en")
        self.assertIn("translations", messages[0]["content"])
        code, body = dispatch(
            {
                "action": "preview_context",
                "kind": "translate",
                "topic": "il-general",
                "target_lang": "en",
                "sample_text": "שלום",
            },
            {},
        )
        self.assertEqual(code, 200)
        self.assertTrue(body.get("ok"))
        self.assertEqual(body["kind"], "translate")
        self.assertEqual(len(body["messages"]), 2)

    def test_private_redacts_traces_and_preview(self):
        provider_trace.record(
            kind="translate",
            topic="secret",
            messages=[{"role": "user", "content": "hi"}],
            recipe={},
            response_text="ok",
        )
        path = context_profile.profiles_dir() / "secret.json"
        path.write_text(json.dumps({"privacy": {"private": True}}), encoding="utf-8")
        code, body = dispatch({"action": "provider_traces", "topic": "secret"}, {})
        self.assertEqual(code, 200)
        self.assertTrue(body.get("redacted"))
        self.assertEqual(body.get("traces"), [])
        code2, body2 = dispatch(
            {"action": "preview_context", "kind": "investigate", "topic": "secret"},
            {},
        )
        self.assertEqual(code2, 200)
        self.assertTrue(body2.get("redacted"))
        self.assertEqual(body2.get("messages"), [])


class ChannelInfoPrivacyTests(unittest.TestCase):
    def test_channel_info_includes_privacy(self):
        info = channel_info("#web")
        self.assertIsNotNone(info)
        self.assertIn("privacy", info or {})
        self.assertFalse((info or {}).get("privacy", {}).get("private"))


if __name__ == "__main__":
    unittest.main()

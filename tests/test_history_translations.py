"""SQLite history + on-demand translation store / drain tests."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clevertree_chat import history_db, translate
from clevertree_chat.providers import ProviderError, TextCompletion


class HistoryDbTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "history.sqlite"
        self.env = mock.patch.dict(
            "os.environ",
            {
                "CLEVERTREE_HISTORY_SQLITE": str(self.db),
                "CLEVERTREE_LIVE_ROOT": self.tmp.name,
            },
            clear=False,
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        history_db.close_all()
        self.addCleanup(history_db.close_all)

    def test_upsert_and_enqueue_dedup(self):
        row = history_db.upsert_message(
            {
                "topic": "il-general",
                "ts": "2026-11-29T12:00:00Z",
                "nick": "ari",
                "body": "שלום לכולם, איך מתקנים ברז דולף?",
                "source": "web",
            }
        )
        self.assertTrue(row["id"])
        self.assertEqual(row["detected_lang"], "he")

        first = history_db.enqueue_or_get_translations(
            "il-general",
            [row["id"]],
            "en",
        )
        self.assertEqual(first["newly_enqueued"], 1)
        self.assertEqual(first["queued"], [row["id"]])

        second = history_db.enqueue_or_get_translations(
            "il-general",
            [row["id"]],
            "en",
        )
        self.assertEqual(second["newly_enqueued"], 0)
        self.assertEqual(second["queued"], [row["id"]])
        self.assertEqual(second["cached"], {})

    def test_same_lang_skip_and_marker_reattach(self):
        row = history_db.upsert_message(
            {
                "topic": "mp-general",
                "ts": "2026-11-29T12:01:00Z",
                "nick": "ari",
                "body": "Hello world [[d:example.com]]",
                "source": "web",
            }
        )
        res = history_db.enqueue_or_get_translations(
            "mp-general",
            [row["id"]],
            "en",
        )
        self.assertIn(row["id"], res["same_lang"])
        self.assertEqual(res["newly_enqueued"], 0)

        rebuilt = history_db.reattach_markers("שלום עולם", row["body"])
        self.assertIn("[[d:example.com]]", rebuilt)
        self.assertTrue(rebuilt.startswith("שלום עולם"))

    def test_feedback_limit_and_flip(self):
        row = history_db.upsert_message(
            {
                "topic": "il-general",
                "ts": "2026-11-29T12:02:00Z",
                "nick": "ari",
                "body": "שלום",
                "source": "web",
            }
        )
        history_db.enqueue_or_get_translations("il-general", [row["id"]], "en")
        history_db.complete_translations(
            "en",
            {row["id"]: "Hello"},
            provider="groq",
            model="test",
        )

        other_ids: list[str] = []
        for i in range(5):
            other = history_db.upsert_message(
                {
                    "topic": "il-general",
                    "ts": f"2026-11-29T12:0{i + 3}:00Z",
                    "nick": "ari",
                    "body": f"שורה מספר {i} לבדיקה",
                    "source": "web",
                }
            )
            history_db.enqueue_or_get_translations("il-general", [other["id"]], "en")
            history_db.complete_translations(
                "en",
                {other["id"]: f"Line {i}"},
                provider="groq",
                model="test",
            )
            ok = history_db.record_feedback(
                topic="il-general",
                message_id=other["id"],
                target_lang="en",
                user_key="visitor:00000000-0000-4000-8000-000000000001",
                vote=1,
            )
            self.assertTrue(ok["ok"], ok)
            other_ids.append(other["id"])

        blocked = history_db.record_feedback(
            topic="il-general",
            message_id=row["id"],
            target_lang="en",
            user_key="visitor:00000000-0000-4000-8000-000000000001",
            vote=1,
        )
        self.assertFalse(blocked["ok"])
        self.assertEqual(blocked["error"], "feedback_limit_reached")

        flip = history_db.record_feedback(
            topic="il-general",
            message_id=other_ids[0],
            target_lang="en",
            user_key="visitor:00000000-0000-4000-8000-000000000001",
            vote=-1,
        )
        self.assertTrue(flip["ok"])
        self.assertEqual(flip["vote"], -1)
        self.assertEqual(flip["thumbs_down"], 1)
        self.assertEqual(flip["thumbs_up"], 0)


class TranslateDrainTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "history.sqlite"
        self.env = mock.patch.dict(
            "os.environ",
            {
                "CLEVERTREE_HISTORY_SQLITE": str(self.db),
                "CLEVERTREE_LIVE_ROOT": self.tmp.name,
                "CLEVERTREE_TRANSLATE": "1",
                "GROQ_API_KEY": "gsk_test",
                "CLEVERTREE_PROVIDER_FAILOVER": "0",
            },
            clear=False,
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        history_db.close_all()
        self.addCleanup(history_db.close_all)

    def test_drain_json_batch_and_429_backoff(self):
        row = history_db.upsert_message(
            {
                "topic": "il-general",
                "ts": "2026-11-29T13:00:00Z",
                "nick": "ari",
                "body": "צריך עזרה עם המזגן [[c:il]]",
                "source": "web",
            }
        )
        history_db.enqueue_or_get_translations("il-general", [row["id"]], "en")

        payload = json.dumps(
            {"translations": {row["id"]: "Need help with the air conditioner"}}
        )
        with mock.patch(
            "clevertree_chat.providers.complete_text",
            return_value=TextCompletion(
                text=payload, provider="groq", model="openai/gpt-oss-20b"
            ),
        ), mock.patch.object(translate.HUB, "broadcast") as broadcast:
            result = translate.drain_one_batch()
            self.assertTrue(result["ok"])
            self.assertEqual(result["translated"], 1)
            broadcast.assert_called()
            event = broadcast.call_args[0][1]
            self.assertEqual(event["type"], "chat.translation")
            self.assertIn(row["id"], event["translations"])
            self.assertIn("[[c:il]]", event["translations"][row["id"]]["text"])

        # Separate English line → Hebrew so we can force a 429 path.
        en_row = history_db.upsert_message(
            {
                "topic": "il-general",
                "ts": "2026-11-29T13:01:00Z",
                "nick": "ari",
                "body": "Need help printing flyers tonight.",
                "source": "web",
            }
        )
        history_db.enqueue_or_get_translations("il-general", [en_row["id"]], "he")
        with mock.patch(
            "clevertree_chat.providers.complete_text",
            side_effect=ProviderError("rate_limit", status=429, provider="groq"),
        ):
            denied = translate.drain_one_batch()
            self.assertFalse(denied["ok"])
            self.assertTrue(denied.get("pending"))

        with history_db._lock:
            conn = history_db._conn()
            st = conn.execute(
                "SELECT status, not_before FROM message_translations "
                "WHERE message_id = ? AND target_lang = 'he'",
                (en_row["id"],),
            ).fetchone()
        self.assertEqual(st["status"], "pending")
        self.assertGreater(float(st["not_before"] or 0), 0)

    def test_translation_status_no_enqueue(self):
        row = history_db.upsert_message(
            {
                "topic": "il-general",
                "ts": "2026-11-29T14:00:00Z",
                "nick": "ari",
                "body": "שלום עולם לבדיקת סטטוס",
                "source": "web",
            }
        )
        history_db.enqueue_or_get_translations("il-general", [row["id"]], "en")
        st = translate.translation_status(
            message_ids=[row["id"], "missing-id"],
            target_lang="en",
        )
        self.assertTrue(st["ok"])
        self.assertIn(row["id"], st["queued"])
        self.assertIn("missing-id", st["missing"])
        self.assertEqual(st["cached"], {})

    def test_line_needs_translation_helpers(self):
        self.assertTrue(
            history_db.needs_translation(
                "שלום לכולם מה שלומכם?", "en", channel_lang="he"
            )
        )
        self.assertTrue(
            history_db.needs_translation(
                "How do I fix a leaky faucet?", "he", channel_lang="en"
            )
        )
        self.assertFalse(
            history_db.needs_translation("Hello [[d:x.com]]", "en", channel_lang="en")
        )
        # Pure Latin in a Hebrew channel must NOT request English translation.
        self.assertFalse(
            history_db.needs_translation(
                "clevertree-si set the channel topic to: MyProblem Israel",
                "en",
                channel_lang="he",
            )
        )
        # Pure Hebrew in an English channel must NOT request Hebrew translation.
        self.assertFalse(
            history_db.needs_translation(
                "שלום לכולם מה שלומכם?", "he", channel_lang="en"
            )
        )


if __name__ == "__main__":
    unittest.main()

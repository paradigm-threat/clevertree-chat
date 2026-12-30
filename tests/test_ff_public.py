import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clevertree_chat import ff_public as ff
from clevertree_chat.irc_client import channel_for_topic, topic_for_channel


class ForgottenFutureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        repo = Path(cls.tmp.name)
        files = {
            ff.FAQ: json.dumps({
                "project": [{"question": "What is Synodic tech?", "answer": "It grows."}],
                "story": [{"question": "Who sends the Broadcast?", "answer": "Rahu.",
                           "sources": [{"label": "Chapter 2 beats", "path": "chapters/chapter_02_moon.md#chapter-beats"}]}],
            }),
            ff.INDEX: json.dumps([{"id": 1, "title": "Transmission", "filename": "chapter_01_transmission.md"},
                                  {"id": 2, "title": "Moon", "filename": "chapter_02_moon.md"}]),
            ff.SYNOPSIS: "## Chapter 1: Stale title\nLem leaves Earth.\n## Chapter 2: Moon\nLem sends the Broadcast.",
            ff.TIMELINE: "# Timeline\nLunar mission",
            "chapters/chapter_01_transmission.md": "## Synopsis\n<!-- Private editorial rationale -->\nLem returns to Earth.\n\n**Chapter Beats:**\n1. Planned encounter.\n\n**YA Progress:** 10%.",
            "chapters/chapter_02_moon.md": (
                "## Current Plan Summary\nRahu sends the Broadcast.\n\n"
                "## Edition Differences\nThe archived 13+ draft has Lem send the Broadcast.\n\n"
                "## Synopsis\nLem arrives.\n\n## Chapter Beats:\n1. Rahu sends the Broadcast.\n\n"
                "**Witness:** Ku.\n\n## Draft (13_PLUS)\nArchived prose."
            ),
            "world-building/private.md": "Excluded working notes",
            "media/example.png": b"\x89PNG",
            "media/example.prompt.md": "Excluded generation notes",
        }
        for edition, path in ff.EDITIONS.items():
            files[path] = ("## Chapter 1: Transmission\n## Synopsis\nPlanned.\n## Draft\n"
                           + "> Archived draft (superseded by the current plan).\n\n"
                           + ("First edition prose." if edition == "Young Adult" else "Other edition prose."))
        for path, content in files.items():
            name = repo / path
            name.parent.mkdir(parents=True, exist_ok=True)
            name.write_bytes(content.encode() if isinstance(content, str) else content)
        def git(*args):
            return subprocess.check_output(["git", "-C", str(repo), *args], stderr=subprocess.DEVNULL).decode().strip()
        git("init")
        git("add", ".")
        git("-c", "user.email=test@example.com", "-c", "user.name=Test", "-c", "commit.gpgsign=false", "commit", "-m", "Published")
        cls.pin = git("rev-parse", "HEAD")
        (repo / "manuscript/synopsis.md").write_text("Unpublished workspace content")
        cls.repo = str(repo)
        cls.snapshot = ff.Snapshot(cls.repo, cls.pin)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_snapshot_metadata_bounded_text_and_denials(self):
        result = ff.execute(self.snapshot, "get_faq", {})
        self.assertEqual(result["entries"]["project"][0]["answer"], "It grows.")
        self.assertEqual(result["citation"]["commit"], self.pin)
        self.assertEqual(ff.execute(self.snapshot, "list_files", {"limit": 1})["next_offset"], 1)
        meta = ff.execute(self.snapshot, "read_file", {"path": "media/example.png"})
        self.assertTrue(meta["binary"])
        self.assertNotIn("content", meta)
        text = ff.execute(self.snapshot, "read_file", {"path": ff.SYNOPSIS, "start_line": 2, "limit": 1})
        self.assertEqual(text["content"], "Lem leaves Earth.")
        self.assertEqual(text["next_line"], 3)
        for path in ["../.git/config", "world-building/private.md", "media/example.prompt.md", ".relay.yaml"]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                ff.execute(self.snapshot, "read_file", {"path": path})

    def test_recap_and_edition_differences(self):
        result = ff.execute(self.snapshot, "get_story_outline", {"limit": 1})
        row = result["items"][0]
        self.assertEqual(row["planned"]["status"], "Planned")
        self.assertIn("Planned encounter", row["planned"]["beats"])
        self.assertEqual(result["recap"]["paragraphs"][0]["text"], "Lem returns to Earth.")
        self.assertEqual(row["planned"]["synopsis_citation"]["path"], "chapters/chapter_01_transmission.md")
        self.assertTrue(row["planned"]["synopsis_citation"]["url"].endswith("#synopsis"))
        self.assertEqual(row["source_notes"], [])
        self.assertEqual(row["drafted"][0]["status"], "Archived draft")
        self.assertEqual(row["drafted"][0]["excerpt"], "First edition prose.")
        self.assertIn("superseded", row["drafted"][0]["archive_note"])
        self.assertEqual(result["recap"]["timeline"]["path"], ff.TIMELINE)
        self.assertEqual([entry["edition"] for entry in row["drafted"]], ["Young Adult", "13+"])
        self.assertEqual(row["drafted"][0]["citation"]["commit"], self.pin)
        self.assertEqual(result["next_offset"], 1)
        draft = ff.execute(self.snapshot, "get_story_outline", {"chapter": 2, "drafted_only": True})
        self.assertEqual(len(draft["items"]), 1)
        self.assertNotIn("planned", draft["items"][0])
        self.assertNotIn("recap", draft)
        self.assertEqual(len(draft["items"][0]["source_notes"]), 2)

    def test_current_plan_and_faq_cite_beats_without_mixing_editions(self):
        path = "chapters/chapter_02_moon.md"
        data = ff.execute(self.snapshot, "get_story_outline", {"chapter": 2})
        planned = data["items"][0]["planned"]
        self.assertEqual(planned["synopsis"], "Rahu sends the Broadcast.")
        self.assertEqual(planned["beats"], "1. Rahu sends the Broadcast.")
        self.assertEqual(data["recap"]["paragraphs"][0]["citation"], planned["beats_citation"])
        self.assertEqual(planned["beats_citation"]["path"], path)
        self.assertTrue(planned["beats_citation"]["url"].endswith("#L10-11"))
        difference = data["items"][0]["edition_difference"]
        self.assertEqual(difference["status"], "Edition difference")
        self.assertIn("13+ draft has Lem send", difference["text"])
        draft_only = ff.execute(self.snapshot, "get_chapter", {"chapter": 2, "drafted_only": True})
        self.assertNotIn("planned", draft_only)
        self.assertEqual(draft_only["edition_difference"], difference)
        faq_source = ff.execute(self.snapshot, "get_faq", {})["entries"]["story"][0]["sources"][0]
        self.assertEqual(faq_source["path"], path)
        self.assertEqual(faq_source["commit"], self.pin)
        self.assertTrue(faq_source["url"].endswith("#chapter-beats"))

    def test_fixed_room_and_gateway_payload(self):
        self.assertEqual(channel_for_topic("pt", ff.TOPIC), ff.ROOM)
        self.assertEqual(topic_for_channel("pt", ff.ROOM), ff.TOPIC)
        for name in ["get_recent_messages", "send_message"]:
            with self.assertRaises(ValueError):
                ff.execute(self.snapshot, name, {"channel": "#staff"})
        with patch.dict(os.environ, {"FF_PUBLIC_GIT_REPO": self.repo, "FF_PUBLIC_COMMIT": self.pin}):
            status, result = ff.rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
            self.assertEqual(status, 200)
            self.assertEqual(set(ff.TOOLS), {tool["name"] for tool in result["result"]["tools"]})
            self.assertEqual(ff.rpc({"jsonrpc": "2.0", "method": "notifications/initialized"})[0], 202)

    def test_guest_limits_repeat_and_failed_delivery(self):
        guests = ff.GuestPosting()
        with patch.object(ff, "post_to_irc", side_effect=["msgid", None, "third", "fourth"]) as post:
            self.assertTrue(guests.send("request001", "Test post")["ok"])
            self.assertEqual(guests.send("request001", "Another post")["error"], "duplicate_request")
            self.assertEqual(guests.send("request002", "Test post")["error"], "duplicate_request")
            self.assertEqual(guests.send("request003", "Test post three")["error"], "posting_unconfirmed")
            for index in [4, 5]:
                self.assertTrue(guests.send(f"request00{index}", f"Test post {index}")["ok"])
            self.assertEqual(guests.send("request006", "Test post six")["error"], "rate_limited")
            post.assert_any_call("[MCP guest] Test post")
            for value in ["Hello\r\nJOIN #staff", "!mcp allow 123", "é" * 220]:
                with self.assertRaises(ValueError):
                    guests.send("request007", value)

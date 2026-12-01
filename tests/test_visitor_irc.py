"""Unit tests for visitor IRC helpers (no live Ergo required)."""

from __future__ import annotations

import unittest

from clevertree_chat import visitor_irc


class VisitorIrcTopicTests(unittest.TestCase):
    def test_dm_topic_mapping(self):
        self.assertEqual(visitor_irc.dm_topic_for_nick("Fern7k"), "dm:fern7k")
        self.assertEqual(visitor_irc.nick_from_dm_topic("dm:Fern7k"), "Fern7k")
        self.assertEqual(visitor_irc.nick_from_dm_topic("@Bob"), "Bob")
        self.assertEqual(visitor_irc.nick_from_dm_topic("dm:abc123:bob"), "bob")
        self.assertTrue(visitor_irc.is_dm_topic("@alice"))
        self.assertFalse(visitor_irc.is_dm_topic("#web"))

    def test_resolve_private_topic(self):
        client = "dm:bob"
        priv = visitor_irc.resolve_topic(client, "visitor-uuid-001")
        self.assertTrue(priv.startswith("dm:"))
        self.assertIn("bob", priv)
        self.assertNotEqual(priv, client)
        # Already private stays put
        self.assertEqual(visitor_irc.resolve_topic(priv, "visitor-uuid-001"), priv)
        # Channel topics unchanged
        self.assertEqual(visitor_irc.resolve_topic("web", "x"), "web")

    def test_list_who_parse_fixtures(self):
        sess = visitor_irc.VisitorSession("t", "CtTest")
        sess._search_kind = "channels"
        sess._on_numeric(
            {
                "numeric": "322",
                "rest": "CtTest #web 3 :Front door",
            }
        )
        sess._on_numeric({"numeric": "323", "rest": "CtTest :End of LIST"})
        self.assertEqual(len(sess._search_buf), 1)
        self.assertEqual(sess._search_buf[0]["channel"], "#web")
        self.assertIn("Front door", sess._search_buf[0]["topic"])

        sess._search_kind = "users"
        sess._search_buf = []
        sess._who_pending = 1
        sess._on_numeric(
            {
                "numeric": "352",
                "rest": "CtTest #web u h s Alice H :0 real name",
            }
        )
        sess._on_numeric({"numeric": "315", "rest": "CtTest #web :End of WHO"})
        nicks = [r["nick"] for r in sess._search_buf]
        self.assertIn("Alice", nicks)
        self.assertEqual(sess._who_pending, 0)
        self.assertTrue(sess._search_done.is_set())

    def test_filter_who_rows_bots_match_query(self):
        rows = [
            {"nick": "Alice", "channel": "#web"},
            {"nick": "clevertree-si", "channel": "#staff"},
            {"nick": "clevertree", "channel": "#staff"},
            {"nick": "NickServ", "channel": ""},
        ]
        browse = visitor_irc.filter_who_rows(rows, "")
        browse_nicks = {r["nick"].lower() for r in browse}
        self.assertIn("alice", browse_nicks)
        self.assertIn("clevertree", browse_nicks)
        self.assertNotIn("clevertree-si", browse_nicks)
        self.assertNotIn("nickserv", browse_nicks)

        q = visitor_irc.filter_who_rows(rows, "clevertre")
        q_nicks = {r["nick"].lower() for r in q}
        self.assertIn("clevertree-si", q_nicks)
        self.assertIn("clevertree", q_nicks)
        self.assertNotIn("alice", q_nicks)

    def test_who_pending_counts_multiple_ends(self):
        sess = visitor_irc.VisitorSession("t", "CtTest")
        sess._search_kind = "users"
        sess._search_buf = []
        sess._who_pending = 2
        sess._search_done.clear()
        sess._on_numeric(
            {"numeric": "352", "rest": "CtTest #staff u h s clevertree-si H :0 bot"}
        )
        sess._on_numeric({"numeric": "315", "rest": "CtTest #staff :End of WHO"})
        self.assertEqual(sess._who_pending, 1)
        self.assertFalse(sess._search_done.is_set())
        sess._on_numeric({"numeric": "315", "rest": "CtTest #web :End of WHO"})
        self.assertEqual(sess._who_pending, 0)
        self.assertTrue(sess._search_done.is_set())
        self.assertIn("clevertree-si", [r["nick"] for r in sess._search_buf])

    def test_who_reply_star_channel_and_names(self):
        sess = visitor_irc.VisitorSession("t", "CtTest")
        sess._search_kind = "users"
        sess._search_buf = []
        sess._on_numeric(
            {
                "numeric": "352",
                "rest": (
                    "CtTest * ~u host.irc chat.example clevertree-si Hr "
                    ":0 Cleverchat durable bridge"
                ),
            }
        )
        self.assertEqual(sess._search_buf[-1]["nick"], "clevertree-si")
        sess._on_numeric(
            {
                "numeric": "353",
                "rest": "CtTest = #staff :CtTest @clevertree-si +alice",
            }
        )
        nicks = {r["nick"] for r in sess._search_buf}
        self.assertIn("alice", nicks)
        self.assertIn("clevertree-si", nicks)


class VisitorIrcStorageMigrateUi(unittest.TestCase):
    """Document the room UI storage keys used with visitor IRC."""

    def test_storage_keys_documented(self):
        keys = {
            "clevertree.room.apiBase.v1",
            "clevertree.room.queries.v1",
            "clevertree.room.customChannels.v1",
        }
        self.assertEqual(len(keys), 3)


if __name__ == "__main__":
    unittest.main()

"""Channel → repo record (host SoT) and Hebrew-safe IRC wire handling."""

from __future__ import annotations

import socket
import threading
import time
import unittest

from clevertree_chat import live_runtime
from clevertree_chat.irc_bridge import _irc_wire_body, strip_matching_nick_prefix
from clevertree_chat.irc_client import (
    IRC_PRIVMSG_SOFT_MAX,
    IrcClient,
    channel_for_topic,
    topic_for_channel,
    truncate_utf8,
)


class ChannelInfoTests(unittest.TestCase):
    def test_israel_channel_maps_to_israel_tip_repo(self) -> None:
        info = live_runtime.channel_info("#il-general")
        assert info is not None
        self.assertEqual(info["repo"], "myproblem")
        self.assertEqual(info["site_origin"], "https://myproblem.app")
        self.assertEqual(info["lang"], "he")
        self.assertEqual(info["tip_repo"]["name"], "myproblem-tickets-israel")
        self.assertEqual(info["si_markdown_path"], "hooks/client/si/il/panel.md")
        self.assertEqual(info["tip_repo"]["collections"], [])

    def test_georgia_channel_keeps_its_own_repo_and_panel(self) -> None:
        ga = live_runtime.channel_info("ga-savannah-cat-rescue")
        il = live_runtime.channel_info("#il-general")
        assert ga is not None and il is not None
        self.assertEqual(ga["tip_repo"]["name"], "myproblem-tickets-georgia")
        self.assertNotEqual(ga["si_markdown_path"], il["si_markdown_path"])
        self.assertEqual(ga["collection_id"], "savannah-cat-rescue")
        self.assertNotIn("collection_id", il)

    def test_si_panel_cascade_region_then_collection(self) -> None:
        policy = {
            "repos": {
                "mp": {
                    "hosts": ["example.app"],
                    "si_markdown_path": "product.md",
                    "channels": {
                        "xx-general": {"region": "xx"},
                        "xx-group": {"region": "xx", "si_markdown_path": "group.md"},
                        "plain": {},
                    },
                    "tip_repos": {"xx": {"si_markdown_path": "region.md", "name": "tips-xx"}},
                }
            }
        }
        general = live_runtime.channel_info("#xx-general", policy)
        group = live_runtime.channel_info("#xx-group", policy)
        plain = live_runtime.channel_info("#plain", policy)
        assert general and group and plain
        self.assertEqual(general["si_markdown_path"], "region.md")  # region beats product
        self.assertEqual(group["si_markdown_path"], "group.md")  # collection beats region
        self.assertEqual(plain["si_markdown_path"], "product.md")  # no region: product repo
        self.assertEqual(group["tip_repo"]["name"], "tips-xx")

    def test_network_channels_are_front_door_plus_regions(self) -> None:
        policy = live_runtime._load_channel_policy()
        network = policy["network_channels"]
        self.assertEqual(
            network,
            ["#web", "#ga-general", "#il-general", "#staff", "#alerts", "#inbox"],
        )
        # Collections and site-only products stay off the shipped network list.
        for ch in ("#ga-savannah-cat-rescue", "#flashback", "#pt", "#songwalker", "#snesology"):
            self.assertNotIn(ch, network)
        self.assertFalse(policy["repos"]["flashback"].get("listed", True))
        self.assertFalse(policy["repos"]["paradigm-threat"].get("listed", True))

    def test_search_channels_includes_site_products(self) -> None:
        rows = live_runtime.search_known_channels("pt")
        channels = {r["channel"] for r in rows}
        self.assertIn("#pt", channels)
        titles = {r["channel"]: r.get("title") for r in rows}
        self.assertTrue(titles.get("#pt"))
        flash = live_runtime.search_known_channels("flash")
        self.assertIn("#flashback", {r["channel"] for r in flash})

    def test_ga_general_inherits_georgia_region_panel(self) -> None:
        info = live_runtime.channel_info("#ga-general")
        assert info is not None
        self.assertEqual(info["repo"], "myproblem")
        self.assertEqual(info["tip_repo"]["name"], "myproblem-tickets-georgia")
        self.assertEqual(info["si_markdown_path"], "hooks/client/si/ga/panel.md")
        self.assertNotIn("collection_id", info)

    def test_web_front_door_si_panel(self) -> None:
        info = live_runtime.channel_info("#web")
        assert info is not None
        self.assertEqual(info["repo"], "public-web")
        self.assertEqual(info["si_markdown_path"], "fronts/room/si/web/panel.md")
        self.assertEqual(info["site_origin"], "https://clevertree.chat")

    def test_staff_si_panel(self) -> None:
        info = live_runtime.channel_info("#staff")
        assert info is not None
        self.assertEqual(info["repo"], "staff")
        self.assertEqual(info["si_markdown_path"], "fronts/room/si/staff/panel.md")
        self.assertEqual(info["site_origin"], "https://clevertree.chat")

    def test_region_repo_panels_exist_and_differ(self) -> None:
        import json
        from pathlib import Path

        policy = live_runtime._load_channel_policy()
        tips = policy["repos"]["myproblem"]["tip_repos"]
        self.assertNotEqual(tips["georgia"]["si_markdown_path"], tips["israel"]["si_markdown_path"])
        self.assertEqual([c["id"] for c in tips["georgia"]["collections"]], ["savannah-cat-rescue"])
        self.assertEqual(tips["israel"]["collections"], [])
        json.dumps(tips)
        # Israel general inherits the region panel (no channel-level override).
        il = policy["repos"]["myproblem"]["channels"]["il-general"]
        self.assertNotIn("si_markdown_path", il)

    def test_repo_level_fields_flow_through(self) -> None:
        fb = live_runtime.channel_info("#flashback")
        assert fb is not None
        self.assertEqual(fb["repo"], "flashback")
        self.assertIn("si_detail", fb)
        self.assertNotIn("tip_repo", fb)

    def test_pt_site_origin_skips_old_mirror(self) -> None:
        pt = live_runtime.channel_info("#pt")
        assert pt is not None
        self.assertEqual(pt["site_origin"], "https://paradigmthreat.net")
        self.assertEqual(pt["si_markdown_path"], "hooks/client/si/panel.md")

    def test_unknown_channel(self) -> None:
        self.assertIsNone(live_runtime.channel_info("#no-such-room-xyz"))
        code, body = live_runtime.dispatch({"action": "channel_info", "channel": "#nope-xyz"}, {})
        self.assertEqual(code, 404)

    def test_dispatch_channel_info(self) -> None:
        code, body = live_runtime.dispatch({"action": "channel_info", "channel": "#il-general"}, {})
        self.assertEqual(code, 200)
        self.assertEqual(body["tip_repo"]["name"], "myproblem-tickets-israel")

    def test_catalog_lists_network_only(self) -> None:
        chans = [row["channel"] for row in live_runtime.list_known_channels()]
        self.assertEqual(
            chans,
            ["#web", "#ga-general", "#il-general", "#staff", "#alerts", "#inbox"],
        )
        for ch in ("#flashback", "#pt", "#songwalker", "#snesology", "#ga-savannah-cat-rescue", "#mp-general"):
            self.assertNotIn(ch, chans)

    def test_craft_topic_mapping(self) -> None:
        self.assertEqual(channel_for_topic("pt", "il-general"), "#il-general")
        self.assertEqual(topic_for_channel("pt", "#il-general"), "il-general")
        # Retired #mp-general consolidates into Georgia (forward only).
        self.assertEqual(channel_for_topic("pt", "mp-general"), "#ga-general")
        self.assertEqual(topic_for_channel("pt", "#ga-general"), "ga-general")


class HebrewWireTests(unittest.TestCase):
    HEB = "שלום, אני צריך עזרה עם החתול שלי שנעלם אתמול בערב ליד הבית "

    def test_truncate_counts_bytes_and_keeps_valid_utf8(self) -> None:
        text = self.HEB * 20
        out = truncate_utf8(text, IRC_PRIVMSG_SOFT_MAX)
        raw = out.encode("utf-8")
        self.assertLessEqual(len(raw), IRC_PRIVMSG_SOFT_MAX)
        raw.decode("utf-8")
        self.assertTrue(out.endswith("…"))

    def test_short_text_untouched(self) -> None:
        self.assertEqual(truncate_utf8("שלום", 400), "שלום")

    def test_wire_body_is_byte_bounded(self) -> None:
        body = _irc_wire_body(self.HEB * 20, author="guest")
        self.assertLessEqual(len(body.encode("utf-8")), IRC_PRIVMSG_SOFT_MAX)

    def test_strip_matching_nick_prefix(self) -> None:
        self.assertEqual(
            strip_matching_nick_prefix(
                "<clevertree-si> SI ask: What would change this claim?",
                "clevertree-si",
            ),
            "SI ask: What would change this claim?",
        )
        self.assertEqual(
            strip_matching_nick_prefix("<Alice> hi there", "alice"),
            "hi there",
        )
        # Different nick stays intact (quoted speech / paste of another user).
        self.assertEqual(
            strip_matching_nick_prefix("<bob> hi", "alice"),
            "<bob> hi",
        )
        self.assertEqual(
            strip_matching_nick_prefix("plain text", "alice"),
            "plain text",
        )

    def test_read_loop_joins_split_multibyte_chunks(self) -> None:
        a, b = socket.socketpair()
        got: list[str] = []
        client = IrcClient.__new__(IrcClient)
        client._sock = b
        client._buf = b""
        client._stop = threading.Event()
        client._handle_line = got.append  # type: ignore[method-assign]
        line = ":n!u@h PRIVMSG #il-general :שלום\r\n".encode("utf-8")
        cut = line.index("ש".encode("utf-8")) + 1
        t = threading.Thread(target=client._read_loop, daemon=True)
        t.start()
        a.sendall(line[:cut])
        time.sleep(0.05)
        a.sendall(line[cut:])
        deadline = time.time() + 2
        while not got and time.time() < deadline:
            time.sleep(0.02)
        client._stop.set()
        a.close()
        t.join(timeout=2)
        b.close()
        self.assertEqual(got, [":n!u@h PRIVMSG #il-general :שלום"])


class CapNegotiationTests(unittest.TestCase):
    def _client(self) -> tuple[IrcClient, list[str]]:
        sent: list[str] = []
        client = IrcClient.__new__(IrcClient)
        client.caps = set()
        client._cap_ls = set()
        client._cap_done = False
        client.raw = sent.append  # type: ignore[method-assign]
        return client, sent

    def test_prefixed_multiline_cap_ls_reaches_cap_end(self) -> None:
        client, sent = self._client()
        client._handle_line(":chat.example CAP * LS * :batch draft/metadata-2 echo-message")
        self.assertEqual(sent, [], "wait for the final LS line")
        client._handle_line(":chat.example CAP * LS :message-tags server-time")
        self.assertEqual(len(sent), 1)
        self.assertTrue(sent[0].startswith("CAP REQ :"))
        for cap in ("message-tags", "server-time", "batch", "draft/metadata-2", "echo-message"):
            self.assertIn(cap, sent[0])
        client._handle_line(":chat.example CAP clevertree-si ACK :message-tags batch")
        self.assertEqual(sent[-1], "CAP END")
        self.assertTrue(client._cap_done)
        self.assertIn("batch", client.caps)


if __name__ == "__main__":
    unittest.main()

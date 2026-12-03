"""#web front-door: seed age exemption, network catalog, custom-channel helpers."""

from __future__ import annotations

import json
import time
import unittest
from collections import deque
from pathlib import Path

from clevertree_chat import irc_log_cache, live_runtime

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "fixtures" / "web-demo-seed.json"


class NetworkCatalogTests(unittest.TestCase):
    def test_list_known_channels_network_only(self) -> None:
        names = [r["channel"] for r in live_runtime.list_known_channels()]
        self.assertEqual(
            names,
            ["#web", "#ga-general", "#il-general", "#staff", "#alerts", "#inbox"],
        )

    def test_seed_fixture_shape(self) -> None:
        data = json.loads(SEED.read_text(encoding="utf-8"))
        self.assertEqual(data["channel"], "#web")
        self.assertGreaterEqual(len(data["lines"]), 20)
        nicks = {row["nick"] for row in data["lines"]}
        self.assertIn("clevertree-si", nicks)
        self.assertIn("WaffleIronMan", nicks)
        self.assertIn("AriValNick", nicks)


class SeedRingTests(unittest.TestCase):
    def test_seed_lines_skip_age_cutoff(self) -> None:
        old = time.time() - irc_log_cache.RING_MAX_AGE_S - 3600
        ring = deque(
            [
                {"source": "seed", "_epoch": old, "body": "seed"},
                {"source": "ws", "_epoch": old, "body": "aged"},
                {"source": "ws", "_epoch": time.time(), "body": "fresh"},
            ]
        )
        irc_log_cache._prune_ring(ring)
        bodies = [r["body"] for r in ring]
        self.assertEqual(bodies, ["seed", "fresh"])

    def test_seed_still_counts_toward_line_cap(self) -> None:
        ring = deque()
        for i in range(irc_log_cache.RING_MAX_LINES + 5):
            ring.append({"source": "seed", "_epoch": time.time(), "body": str(i)})
        irc_log_cache._prune_ring(ring)
        self.assertEqual(len(ring), irc_log_cache.RING_MAX_LINES)


class CustomChannelJsGuards(unittest.TestCase):
    def test_room_ships_add_channel_and_network_list(self) -> None:
        room = (ROOT / "fronts" / "room" / "clevertree-room.js").read_text(encoding="utf-8")
        self.assertIn('data-role="channel-add"', room)
        self.assertIn("clevertree.room.customChannels.v1", room)
        self.assertIn("NETWORK_CHANNELS", room)
        self.assertNotIn("WEBSITE_DEFAULT_CHANNELS", room)
        self.assertIn('"#ga-general"', room)
        self.assertIn('"#il-general"', room)
        panel = ROOT / "fronts" / "room" / "si" / "web" / "panel.md"
        self.assertTrue(panel.is_file())
        text = panel.read_text(encoding="utf-8")
        self.assertIn('channel="#ga-general"', text)
        self.assertIn('channel="#il-general"', text)
        self.assertIn("myproblem.app", text)
        self.assertIn("Recommended sites", text)
        self.assertIn("ninite.com", text)
        self.assertIn("Quad1d", text)
        bodies = " ".join(row["body"] for row in json.loads(SEED.read_text(encoding="utf-8"))["lines"])
        self.assertIn("ninite.com", bodies)


if __name__ == "__main__":
    unittest.main()

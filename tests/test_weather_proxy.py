"""Unit tests for host weather proxy (no network)."""

from __future__ import annotations

import os
import unittest
from unittest import mock

from clevertree_chat.weather_proxy import handle_weather_query, visual_crossing_key


class WeatherProxyTests(unittest.TestCase):
    def test_unconfigured_503(self):
        with mock.patch.dict(os.environ, {"VISUAL_CROSSING_API_KEY": ""}, clear=False):
            # ensure empty even if host env has a key
            os.environ.pop("VISUAL_CROSSING_API_KEY", None)
            code, body = handle_weather_query({"lat": ["32.08"], "lon": ["34.78"]})
            self.assertEqual(code, 503)
            self.assertEqual(body.get("error"), "weather_proxy_unconfigured")

    def test_bad_coords_400(self):
        with mock.patch.dict(os.environ, {"VISUAL_CROSSING_API_KEY": "test-key"}):
            code, body = handle_weather_query({"lat": ["x"], "lon": ["34"]})
            self.assertEqual(code, 400)
            self.assertIn("error", body)

    def test_key_helper(self):
        with mock.patch.dict(os.environ, {"VISUAL_CROSSING_API_KEY": " abc "}):
            self.assertEqual(visual_crossing_key(), "abc")


if __name__ == "__main__":
    unittest.main()

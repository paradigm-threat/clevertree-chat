"""Host weather proxy — Visual Crossing when VISUAL_CROSSING_API_KEY is set.

Clients call GET /api/weather?lat=&lon=&units=metric|us and never see the key.
Without a key, returns 503 so browsers fall back to Open-Meteo directly.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


def visual_crossing_key() -> str:
    return (os.environ.get("VISUAL_CROSSING_API_KEY") or "").strip()


def fetch_visual_crossing(lat: float, lon: float, units: str = "metric") -> dict[str, Any]:
    key = visual_crossing_key()
    if not key:
        raise RuntimeError("VISUAL_CROSSING_API_KEY not set")
    unit_group = "us" if units == "us" else "metric"
    loc = f"{lat},{lon}"
    qs = urllib.parse.urlencode(
        {
            "unitGroup": unit_group,
            "key": key,
            "contentType": "json",
            "include": "days,current",
        }
    )
    url = f"https://weather.visualcrossing.com/VisualCrossingWebServices/rest/services/timeline/{urllib.parse.quote(loc)}?{qs}"
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = json.loads(resp.read().decode("utf-8"))
    days_in = raw.get("days") or []
    daily = []
    for d in days_in[:7]:
        daily.append(
            {
                "date": d.get("datetime") or "",
                "high": d.get("tempmax"),
                "low": d.get("tempmin"),
                "code": _vc_icon(d.get("icon") or ""),
            }
        )
    cur = raw.get("currentConditions") or {}
    return {
        "placeLabel": raw.get("resolvedAddress") or "",
        "lat": float(lat),
        "lon": float(lon),
        "units": unit_group,
        "current": {
            "temp": cur.get("temp"),
            "code": _vc_icon(cur.get("icon") or ""),
            "summary": cur.get("conditions") or "",
        },
        "daily": daily,
        "hourly": None,
        "attribution": "Visual Crossing",
        "fetchedAt": raw.get("currentConditions", {}).get("datetime") or "",
    }


def _vc_icon(icon: str) -> str:
    i = (icon or "").lower()
    if "snow" in i:
        return "snow"
    if "rain" in i or "showers" in i:
        return "rain"
    if "thunder" in i:
        return "storm"
    if "fog" in i:
        return "fog"
    if "cloud" in i and "partly" in i:
        return "partly_cloudy"
    if "cloud" in i:
        return "cloudy"
    if "clear" in i or "sun" in i:
        return "clear"
    return "cloudy"


def handle_weather_query(qs: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
    """Return (status, body)."""
    if not visual_crossing_key():
        return 503, {
            "error": "weather_proxy_unconfigured",
            "hint": "Set VISUAL_CROSSING_API_KEY or use Open-Meteo client-side",
        }
    try:
        lat = float((qs.get("lat") or [""])[0])
        lon = float((qs.get("lon") or [""])[0])
    except (TypeError, ValueError):
        return 400, {"error": "lat_lon_required"}
    units = ((qs.get("units") or ["metric"])[0] or "metric").lower()
    if units not in ("metric", "us"):
        units = "metric"
    try:
        return 200, fetch_visual_crossing(lat, lon, units)
    except urllib.error.HTTPError as e:
        return 502, {"error": "upstream", "status": e.code}
    except Exception as e:  # noqa: BLE001
        return 502, {"error": "upstream", "detail": str(e)[:200]}

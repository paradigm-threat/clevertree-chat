"""Phase-2 batch status record (metered providers on Linode pub1; no GPU wake)."""

from __future__ import annotations

import json
import time

LATENCY = "gauge/live-key-latency.json"
ECHO = "gauge/batch-echo.json"


def record_submit(debate, slot: str, latency_ms: float) -> None:
    """Append the live submit latency for the starting slot. Local record only."""
    payload = debate._read_json(LATENCY, {"samples": []})
    samples = list(payload.get("samples") or [])
    samples.append(
        {
            "slot": slot,
            "latency_ms": round(float(latency_ms), 3),
            "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
    )
    payload["samples"] = samples[-40:]
    debate.repo.commit_changes(
        {LATENCY: json.dumps(payload, indent=2, sort_keys=True) + "\n"},
        [],
        "record live key latency",
        "clevertree-chat-ai",
    )


def measure_batch(debate) -> dict:
    """Record batch-path metadata. Batch SI uses metered providers on Linode pub1."""
    note = {
        "booted": False,
        "cloud_api_called": False,
        "wake_requested": False,
        "mode": "providers-on-linode-pub1",
        "wake": "# disabled: batch SI runs via metered providers on Linode pub1\n",
        "decommission": "# not applicable: single always-on Linode pub1 host\n",
    }
    debate.repo.commit_changes(
        {ECHO: json.dumps(note, indent=2, sort_keys=True) + "\n"},
        [],
        "record batch hardware echo",
        "clevertree-chat-ai",
    )
    return note

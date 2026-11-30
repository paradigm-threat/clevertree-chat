#!/usr/bin/env python3
"""Generate fronts/room/channel-policy.json product_hosts + network_channels
from relay-master catalog (irc-channels.json + repos/*/chat).

network_channels = catalog channels flagged ``network: true`` plus any repo
``network_entry_channels`` in the policy (e.g. MyProblem region entry rooms).
Product channels (Flashback, PT, SongWalker, SNESology, ...) are never shipped
in the network list; they stay in product_hosts for routing and appear in the
room dropdown only on their own sites (site channel attribute).

Does not delete hand-authored repo extras (myproblem channel map, starters).
Merges catalog defaults into an existing policy file.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CATALOG = Path("/home/ari/dev/relay/relay-master")
POLICY = ROOT / "fronts" / "room" / "channel-policy.json"


def _hash(ch: str) -> str:
    ch = str(ch or "").strip()
    return ch if ch.startswith("#") else "#" + ch


def main() -> int:
    catalog_root = Path(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_CATALOG)
    irc_path = catalog_root / "catalog" / "irc-channels.json"
    repos_dir = catalog_root / "catalog" / "repos"
    if not irc_path.is_file():
        print(f"missing {irc_path}", file=sys.stderr)
        return 1

    irc = json.loads(irc_path.read_text(encoding="utf-8"))
    channels = irc.get("channels") or {}

    policy = json.loads(POLICY.read_text(encoding="utf-8")) if POLICY.is_file() else {
        "schema": "clevertree.channel-policy.v1",
        "repos": {},
        "product_hosts": {},
    }

    product_hosts = dict(policy.get("product_hosts") or {})
    for repo_file in sorted(repos_dir.glob("*.json")):
        rec = json.loads(repo_file.read_text(encoding="utf-8"))
        chat = rec.get("chat") or {}
        default = chat.get("default_channel")
        if not default:
            continue
        default = _hash(default)
        for host in rec.get("domains") or []:
            product_hosts[host.lower()] = {
                "repo": rec.get("repo"),
                "channel": default,
            }

    network: list[str] = ["#web"]
    for name, meta in channels.items():
        if (meta or {}).get("network"):
            network.append(_hash(name))
    for repo in (policy.get("repos") or {}).values():
        for ch in (repo or {}).get("network_entry_channels") or []:
            network.append(_hash(ch))

    seen = set()
    ordered = []
    for ch in network:
        if ch not in seen:
            seen.add(ch)
            ordered.append(ch)

    policy.pop("website_default_channels", None)
    policy["product_hosts"] = product_hosts
    policy["network_channels"] = ordered
    marker = "product_hosts/network_channels refreshed from relay-master catalog."
    notes = str(policy.get("notes") or "")
    notes = notes.replace(
        " | product_hosts/website_default_channels refreshed from relay-master catalog.", ""
    )
    while (" | " + marker + " | " + marker) in notes:
        notes = notes.replace(" | " + marker + " | " + marker, " | " + marker)
    if marker not in notes:
        notes = (notes + " | " + marker).strip(" |")
    policy["notes"] = notes
    policy["catalog_source"] = str(irc_path)

    POLICY.write_text(json.dumps(policy, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {POLICY} ({len(ordered)} network channels, {len(product_hosts)} hosts)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

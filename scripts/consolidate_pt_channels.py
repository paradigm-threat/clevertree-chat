#!/usr/bin/env python3
"""Prepare Paradigm Threat IRC consolidation: rewrite log lines with [[t:N]] tags.

Dry-run by default. Does not delete Ergo channels — print ops steps for pub1.

Supports both flat JSONL files and per-channel directories of dated ``*.jsonl``
(as on pub1 ``/opt/relay/chat/logs/pt-*``).

Usage:
  python3 scripts/consolidate_pt_channels.py --log-dir /path/to/irc-logs --topics fixtures/pt-topics.json
  python3 scripts/consolidate_pt_channels.py --log-dir ... --topics ... --write /tmp/pt-merged.jsonl
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

TOPIC_CH = re.compile(r"^#?pt-(.+)$", re.I)


def topic_from_name(name: str) -> str | None:
    m = TOPIC_CH.match(name.strip())
    return m.group(1).lower() if m else None


def load_slug_to_id(topics_path: Path | None) -> dict[str, int]:
    mapping: dict[str, int] = {"general": 0}
    if not topics_path or not topics_path.is_file():
        return mapping
    data = json.loads(topics_path.read_text(encoding="utf-8"))
    for row in data.get("topics") or []:
        try:
            tid = int(row["id"])
            slug = str(row.get("slug") or "").strip().lower()
        except (KeyError, TypeError, ValueError):
            continue
        if slug:
            mapping[slug] = tid
            mapping[slug.replace("/", "-")] = tid
            mapping[slug.replace("-", "/")] = tid
        for alias in row.get("aliases") or []:
            a = str(alias or "").strip().lower()
            if a:
                mapping[a] = tid
                mapping[a.replace("/", "-")] = tid
    return mapping


def resolve_tid(slug_to_id: dict[str, int], topic: str) -> tuple[int, bool]:
    tid = slug_to_id.get(topic)
    if tid is None:
        tid = slug_to_id.get(topic.replace("/", "-"))
    if tid is None:
        return 0, False
    return tid, True


def iter_channel_sources(log_dir: Path) -> list[tuple[str, Path]]:
    """Return (channel_stem, path) for each JSONL file to fold.

    Channel stem is the directory name (``pt-nukes``) or file stem for flat logs.
    """
    out: list[tuple[str, Path]] = []
    for path in sorted(log_dir.iterdir()):
        name = path.name
        if name.startswith(".") or name.endswith((".sqlite", ".db", "-wal", "-shm")):
            continue
        if path.is_dir():
            if name in {"logs", "relay", "relay-stats"} or name.startswith("logs-"):
                continue
            topic = topic_from_name(name)
            if not topic and name in {"pt", "#pt"}:
                topic = "general"
            if not topic:
                continue
            for f in sorted(path.glob("*.jsonl")):
                out.append((name, f))
        elif path.is_file() and (name.endswith(".jsonl") or topic_from_name(path.stem)):
            stem = path.stem
            topic = topic_from_name(stem)
            if not topic and stem in {"pt", "#pt"}:
                topic = "general"
            if topic:
                out.append((stem, path))
    return out


def fold_line(line: str, topic: str, tid: int) -> dict | None:
    line = line.strip()
    if not line:
        return None
    try:
        row = json.loads(line)
        text = str(row.get("text") or row.get("body") or "")
    except json.JSONDecodeError:
        row = {"text": line}
        text = line
    tag = f"[[t:{tid}]]"
    if tag not in text and not re.search(r"\[\[t:\d+\]\]", text):
        text = f"{text} {tag}".strip() if text else tag
    row["text"] = text
    row["channel"] = "#pt"
    row["legacy_topic"] = topic
    row["topic_id"] = tid
    return row


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--log-dir", type=Path, help="Directory of per-channel log files/dirs")
    ap.add_argument("--topics", type=Path, help="chat/topics.json (slug → id)")
    ap.add_argument("--write", type=Path, help="Write merged JSONL (otherwise dry-run)")
    ap.add_argument(
        "--install-dir",
        type=Path,
        help="Also split merged lines into dated JSONL under this #pt log dir",
    )
    args = ap.parse_args()

    slug_to_id = load_slug_to_id(args.topics)
    unmapped: set[str] = set()
    per_topic: dict[str, int] = {}

    print("PT consolidation: target channel #pt (topics via trailing [[t:N]])")
    print("Ergo ops (run on pub1 as root when ready):")
    print("  1. Stop joining #pt-* in bridge (CLEVERTREE_IRC_CONSOLIDATE_PT=1).")
    print("  2. Merge logs with this script (--topics chat/topics.json).")
    print("  3. Optionally remove empty legacy channels in Ergo after cutover.")
    print()

    if not args.log_dir or not args.log_dir.is_dir():
        print("No --log-dir; dry policy only.")
        return 0

    merged: list[dict] = []
    sources = iter_channel_sources(args.log_dir)
    seen_channels: dict[str, tuple[str, int]] = {}

    for channel_stem, path in sources:
        topic = topic_from_name(channel_stem) or (
            "general" if channel_stem in {"pt", "#pt"} else None
        )
        if not topic:
            continue
        tid, ok = resolve_tid(slug_to_id, topic)
        if not ok:
            unmapped.add(topic)
            tid = 0
        seen_channels[channel_stem] = (topic, tid)
        n = 0
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            row = fold_line(line, topic, tid)
            if row is None:
                continue
            merged.append(row)
            n += 1
        per_topic[topic] = per_topic.get(topic, 0) + n

    for channel_stem, (topic, tid) in sorted(seen_channels.items()):
        print(f"  + {channel_stem} → topic={topic} id={tid}")

    print(f"Total merged lines: {len(merged)}")
    print(f"Channels folded: {len(seen_channels)}")
    if unmapped:
        print("Unmapped slugs (filed as [[t:0]] — admin should curate topics.json):")
        for s in sorted(unmapped):
            print(f"  - {s}")
    else:
        print("All legacy slugs mapped to topics.json ids.")

    if args.write:
        args.write.parent.mkdir(parents=True, exist_ok=True)
        args.write.write_text(
            "\n".join(json.dumps(r, separators=(",", ":")) for r in merged)
            + ("\n" if merged else ""),
            encoding="utf-8",
        )
        print(f"Wrote {args.write}")

    if args.install_dir:
        by_day: dict[str, list[dict]] = {}
        for row in merged:
            ts = str(row.get("ts") or "")
            day = ts[:10] if len(ts) >= 10 else "unknown"
            by_day.setdefault(day, []).append(row)
        args.install_dir.mkdir(parents=True, exist_ok=True)
        for day, rows in sorted(by_day.items()):
            out = args.install_dir / f"{day}.jsonl"
            # Prefer merged rows; overwrite day files with consolidated content.
            out.write_text(
                "\n".join(json.dumps(r, separators=(",", ":")) for r in rows) + "\n",
                encoding="utf-8",
            )
        print(f"Installed {len(by_day)} day files under {args.install_dir}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Purge SI-ask + E2E noise from consolidated #pt JSONL (pub1).

Usage on pub1:
  python3 scripts/purge_pt_noise.py --log-dir /opt/relay/chat/logs/pt
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

E2E_NICK = re.compile(r"(?i)^e2e[-_]|^e2e\d+")
SI_ASK = re.compile(r"(?i)\bSI ask\s*:")


def is_noise(obj: dict) -> str | None:
    nick = str(obj.get("nick") or obj.get("from") or "")
    text = str(obj.get("text") or obj.get("message") or "")
    low = text.lower()
    if E2E_NICK.search(nick.strip()):
        return "e2e_nick"
    if "pub1-cutover-verify" in low or "cutover-verify" in low:
        return "cutover"
    if re.search(r"(?i)\be2e-\d+", nick) or re.search(r"(?i)\be2e-\d+", text):
        return "e2e_text"
    if SI_ASK.search(text):
        return "si_ask"
    if nick.lower() in {"clevertree-si", "si"} and "si ask" in low:
        return "si_ask"
    return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--log-dir", default="/opt/relay/chat/logs/pt")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    log_dir = Path(args.log_dir)
    files = sorted(log_dir.glob("*.jsonl"))
    if not files:
        raise SystemExit(f"no jsonl in {log_dir}")
    backup = Path(
        "/tmp/pt-jsonl-backup-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    )
    if not args.dry_run:
        backup.mkdir(parents=True, exist_ok=True)
    kept = removed = 0
    reasons: dict[str, int] = {}
    for f in files:
        if not args.dry_run:
            shutil.copy2(f, backup / f.name)
        out_lines: list[str] = []
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                out_lines.append(line)
                kept += 1
                continue
            why = is_noise(obj if isinstance(obj, dict) else {})
            if why:
                removed += 1
                reasons[why] = reasons.get(why, 0) + 1
                continue
            out_lines.append(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))
            kept += 1
        if not args.dry_run:
            f.write_text(
                "\n".join(out_lines) + ("\n" if out_lines else ""), encoding="utf-8"
            )
    print(
        json.dumps(
            {
                "ok": True,
                "dry_run": args.dry_run,
                "backup": None if args.dry_run else str(backup),
                "kept": kept,
                "removed": removed,
                "reasons": reasons,
                "files": len(files),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

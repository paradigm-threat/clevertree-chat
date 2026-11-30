#!/usr/bin/env python3
"""Wipe and reseed the #web front-door conversation.

Idempotent. Writes ``source=seed`` lines (age-exempt, never claim/SoT).

Usage:
  python3 scripts/seed_web_channel.py --local --wipe --yes
  python3 scripts/seed_web_channel.py --remote pub1 --wipe          # dry-run
  python3 scripts/seed_web_channel.py --remote pub1 --wipe --yes    # apply

Env (remote):
  CLEVERTREE_CHAT_SSH       default root@pub1.relaygateway.net
  CLEVERTREE_CHAT_SSH_KEY   default ~/.ssh/id_ed25519_relay_gateway
  CLEVERTREE_CHAT_REMOTE    default /opt/clevertree-chat
  CLEVERTREE_LIVE_ROOT      local live root (default var/clevertree-live)
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SEED_PATH = ROOT / "fixtures" / "web-demo-seed.json"
DEFAULT_SSH = "root@pub1.relaygateway.net"
DEFAULT_KEY = Path.home() / ".ssh" / "id_ed25519_relay_gateway"
DEFAULT_REMOTE = "/opt/clevertree-chat"
CHAT_EDGE = "/opt/relay/chat"
SERVICES = ("clevertree-chat", "flashback-chat-edge", "flashback-ergo")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _load_seed() -> dict:
    return json.loads(SEED_PATH.read_text(encoding="utf-8"))


def _ssh_base() -> list[str]:
    host = os.environ.get("CLEVERTREE_CHAT_SSH") or DEFAULT_SSH
    key = Path(os.environ.get("CLEVERTREE_CHAT_SSH_KEY") or DEFAULT_KEY)
    cmd = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new"]
    if key.is_file():
        cmd += ["-i", str(key)]
    cmd.append(host)
    return cmd


def _scp_base() -> list[str]:
    key = Path(os.environ.get("CLEVERTREE_CHAT_SSH_KEY") or DEFAULT_KEY)
    cmd = ["scp", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new"]
    if key.is_file():
        cmd += ["-i", str(key)]
    return cmd


def _live_root_local() -> Path:
    env = (os.environ.get("CLEVERTREE_LIVE_ROOT") or "").strip()
    if env:
        return Path(env)
    return ROOT / "var" / "clevertree-live"


def _build_rows(seed: dict, now: datetime | None = None) -> list[dict]:
    now = now or _utc_now()
    channel = str(seed.get("channel") or "#web")
    topic = str(seed.get("topic") or "web")
    rows: list[dict] = []
    for i, line in enumerate(seed.get("lines") or []):
        offset = float(line.get("offset_min") or 0)
        ts = now - timedelta(minutes=offset)
        ts_s = ts.strftime("%Y-%m-%dT%H:%M:%SZ")
        nick = str(line.get("nick") or "anon").strip() or "anon"
        body = str(line.get("body") or "").strip()
        if not body:
            continue
        rows.append(
            {
                "ts": ts_s,
                "topic": topic,
                "channel": channel,
                "visitor": f"seed-{i:03d}",
                "nick": nick,
                "body": body,
                "source": "seed",
                "id": f"seed-web-{ts.strftime('%Y%m%d%H%M%S')}-{i:03d}",
            }
        )
    rows.sort(key=lambda r: r["ts"])
    return rows


def _summarize(seed: dict, rows: list[dict], *, wipe: bool, target: str) -> str:
    return "\n".join(
        [
            f"target={target}",
            f"wipe={wipe}",
            f"seed_file={SEED_PATH}",
            f"lines={len(rows)}",
            f"nicks={sorted({r['nick'] for r in rows})}",
            f"span={rows[0]['ts'] if rows else '-'} → {rows[-1]['ts'] if rows else '-'}",
            "",
            "Will touch:",
            "  • chat-host irc-logs/web + queue jobs for topic=web",
            "  • comments SoT pages/try/topics/web and pages/web (if present)",
            (
                f"  • chat-edge {CHAT_EDGE}/logs/web + history.sqlite channel=web"
                if not target.startswith("local")
                else "  • (local) host logs only; chat-edge/Ergo skipped"
            ),
            (
                "  • Ergo history for #web (best-effort; IRC clients may still replay)"
                if not target.startswith("local")
                else ""
            ),
        ]
    ).rstrip()


def wipe_local(live: Path) -> None:
    web_logs = live / "irc-logs" / "web"
    if web_logs.exists():
        shutil.rmtree(web_logs)
        print(f"removed {web_logs}")
    for sub in ("irc_log", "claims", "investigate", "channel_asr", "channel_media_review"):
        qdir = live / "queue" / sub
        if not qdir.is_dir():
            continue
        for path in list(qdir.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            topic = str(data.get("topic") or "").strip().lower()
            channel = str(data.get("channel") or "").strip().lower()
            if topic == "web" or channel in {"web", "#web"}:
                path.unlink(missing_ok=True)
                print(f"removed queue job {path.name}")
    idem = live / "submit-idempotency.json"
    if idem.is_file():
        try:
            data = json.loads(idem.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                drop = [
                    k
                    for k, v in data.items()
                    if "web" in str(v).lower() or "web" in str(k).lower()
                ]
                for k in drop:
                    data.pop(k, None)
                idem.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
                print(f"scrubbed {len(drop)} idempotency entries")
        except Exception as exc:
            print(f"idempotency scrub skipped: {exc}")
    comments = live / "comments"
    if comments.is_dir():
        for rel in ("pages/try/topics/web", "pages/web"):
            path = comments / rel
            if path.exists():
                shutil.rmtree(path)
                print(f"removed comments {rel}")


def inject_local(rows: list[dict], live: Path) -> None:
    os.environ.setdefault("CLEVERTREE_LIVE_ROOT", str(live))
    from clevertree_chat import irc_log_cache

    with irc_log_cache._lock:
        irc_log_cache._rings.pop("web", None)
        irc_log_cache._segment_started.pop("web", None)
        irc_log_cache._segment_bytes.pop("web", None)

    topic_dir = irc_log_cache.irc_logs_dir("web")
    current = topic_dir / "current.jsonl"
    current.write_text("", encoding="utf-8")
    for row in rows:
        irc_log_cache.append_line(
            "web",
            body=row["body"],
            visitor=row["visitor"],
            source="seed",
            nick=row["nick"],
            channel="#web",
            msgid=row["id"],
            ts=row["ts"],
            rotate=False,
        )
    print(f"wrote {len(rows)} seed lines → {current}")


def run_local(*, wipe: bool, yes: bool) -> int:
    seed = _load_seed()
    rows = _build_rows(seed)
    live = _live_root_local()
    print(_summarize(seed, rows, wipe=wipe, target=f"local:{live}"))
    if not yes:
        print("\nDry-run only. Pass --yes to apply.")
        return 0
    if wipe:
        wipe_local(live)
    inject_local(rows, live)
    return 0


_REMOTE_BASH = r'''#!/usr/bin/env bash
set -euo pipefail
LIVE="__REMOTE_ROOT__/var/clevertree-live"
CHAT="__CHAT_EDGE__"
ROWS="__REMOTE_TMP__/rows.jsonl"
WIPE="__WIPE__"

for s in clevertree-chat flashback-chat-edge flashback-ergo; do
  systemctl stop "$s" 2>/dev/null || true
done
sleep 1

if [[ "$WIPE" == "1" ]]; then
  rm -rf "$LIVE/irc-logs/web"
  mkdir -p "$LIVE/irc-logs/web"
  for sub in irc_log claims investigate channel_asr channel_media_review; do
    d="$LIVE/queue/$sub"
    [[ -d "$d" ]] || continue
    for f in "$d"/*.json; do
      [[ -f "$f" ]] || continue
      if grep -qE '"topic"[[:space:]]*:[[:space:]]*"web"|"channel"[[:space:]]*:[[:space:]]*"#?web"' "$f" 2>/dev/null; then
        rm -f "$f"
      fi
    done
  done
  COMMENTS="$LIVE/comments"
  if [[ -d "$COMMENTS/.git" ]]; then
    rm -rf "$COMMENTS/pages/try/topics/web" "$COMMENTS/pages/web"
    (
      cd "$COMMENTS"
      git add -A
      if ! git diff --cached --quiet; then
        git -c user.email=ops@clevertree.chat -c user.name=clevertree-ops \
          commit -m "chore(web): clear front-door SoT before demo seed"
        git push 2>/dev/null || true
      fi
    ) || true
  fi
  if [[ -d "$CHAT" ]]; then
    rm -rf "$CHAT/logs/web"
    mkdir -p "$CHAT/logs/web"
    if [[ -f "$CHAT/logs/history.sqlite" ]]; then
      sqlite3 "$CHAT/logs/history.sqlite" "DELETE FROM messages WHERE channel='web' OR channel='#web';" 2>/dev/null || true
    fi
    if [[ -f "$CHAT/channels.json" ]]; then
      python3 -c "import json;from pathlib import Path;p=Path('$CHAT/channels.json');d=json.loads(p.read_text());
d.pop('web',None);d.pop('#web',None);p.write_text(json.dumps(d,indent=2)+chr(10))" 2>/dev/null || true
    fi
    echo "NOTE: Ergo #web history may still autoreplay until ergo_history.db ages out."
  fi
fi

mkdir -p "$LIVE/irc-logs/web"
cp "$ROWS" "$LIVE/irc-logs/web/current.jsonl"

if [[ -d "$CHAT" ]]; then
  mkdir -p "$CHAT/logs/web"
  python3 - "$ROWS" "$CHAT" <<'PY'
import json, sys
from datetime import datetime, timezone
from pathlib import Path
rows_path = Path(sys.argv[1])
chat = Path(sys.argv[2])
day = chat / "logs" / "web" / (datetime.now(timezone.utc).strftime("%Y-%m-%d") + ".jsonl")
out = []
for line in rows_path.read_text().splitlines():
    if not line.strip():
        continue
    r = json.loads(line)
    out.append(json.dumps({
        "id": r.get("id"),
        "ts": r.get("ts"),
        "channel": "web",
        "nick": r.get("nick"),
        "kind": "privmsg",
        "text": r.get("body"),
    }, separators=(",", ":")))
day.write_text("\n".join(out) + "\n")
print("wrote", day, "lines", len(out))
PY
  if [[ -x /opt/relay/chat/scripts/backfill-history-sqlite.mjs ]]; then
    node /opt/relay/chat/scripts/backfill-history-sqlite.mjs 2>/dev/null || true
  fi
fi

for s in flashback-ergo flashback-chat-edge clevertree-chat; do
  systemctl start "$s" 2>/dev/null || true
done
echo "seed complete: $(wc -l < "$LIVE/irc-logs/web/current.jsonl") host lines"
rm -rf "__REMOTE_TMP__"
'''


def run_remote(*, wipe: bool, yes: bool) -> int:
    seed = _load_seed()
    rows = _build_rows(seed)
    remote_root = os.environ.get("CLEVERTREE_CHAT_REMOTE") or DEFAULT_REMOTE
    print(_summarize(seed, rows, wipe=wipe, target=f"remote:{remote_root}"))
    if not yes:
        print("\nDry-run only. Pass --yes to apply on pub1.")
        return 0

    ssh = _ssh_base()
    scp = _scp_base()
    host = os.environ.get("CLEVERTREE_CHAT_SSH") or DEFAULT_SSH
    remote_tmp = f"/tmp/clevertree-web-seed-{int(time.time())}"

    subprocess.check_call(ssh + [f"mkdir -p {remote_tmp}"])
    rows_path = Path("/tmp") / "web-demo-seed.rows.jsonl"
    rows_path.write_text(
        "\n".join(json.dumps(r, separators=(",", ":")) for r in rows) + "\n",
        encoding="utf-8",
    )
    subprocess.check_call(scp + [str(rows_path), f"{host}:{remote_tmp}/rows.jsonl"])

    remote_sh = Path("/tmp") / "seed_web_remote.sh"
    remote_sh.write_text(
        _REMOTE_BASH.replace("__REMOTE_ROOT__", remote_root)
        .replace("__CHAT_EDGE__", CHAT_EDGE)
        .replace("__REMOTE_TMP__", remote_tmp)
        .replace("__WIPE__", "1" if wipe else "0"),
        encoding="utf-8",
    )
    subprocess.check_call(scp + [str(remote_sh), f"{host}:{remote_tmp}/run.sh"])
    subprocess.check_call(ssh + [f"bash {remote_tmp}/run.sh"])
    print("remote seed finished")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--local", action="store_true", help="Seed local CLEVERTREE_LIVE_ROOT")
    mode.add_argument("--remote", metavar="HOST", help="Seed remote (use 'pub1')")
    ap.add_argument("--wipe", action="store_true", help="Clear existing #web history first")
    ap.add_argument("--yes", action="store_true", help="Apply (default is dry-run)")
    args = ap.parse_args()
    if not SEED_PATH.is_file():
        print(f"missing {SEED_PATH}", file=sys.stderr)
        return 1
    if args.local:
        return run_local(wipe=args.wipe, yes=args.yes)
    return run_remote(wipe=args.wipe, yes=args.yes)


if __name__ == "__main__":
    raise SystemExit(main())

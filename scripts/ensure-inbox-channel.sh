#!/usr/bin/env bash
# Register #inbox on pub1 Ergo for admin SI mail panel.
# Join/read open; speak locked to ops/voice (admins + SI bridge) via +m.
# Uses SAMODE (IRCop) — plain MODE needs channel op and will 482.
# Requires OPER credentials in chat-host.env (CLEVERTREE_IRC_OPER_*).
set -euo pipefail
HOST="${CLEVERTREE_CHAT_SSH:-root@pub1.relaygateway.net}"
SSH_KEY="${CLEVERTREE_CHAT_SSH_KEY:-$HOME/.ssh/id_ed25519_relay_gateway}"
SSH=(ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new)
[[ -f "$SSH_KEY" ]] && SSH+=(-i "$SSH_KEY")

"${SSH[@]}" "$HOST" 'python3 - <<"PY"
import os, socket, ssl, time
from pathlib import Path

def load_env(path):
    out = {}
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip("\"")
    return out

env = load_env("/opt/clevertree-chat/chat-host.env")
oper = env.get("CLEVERTREE_IRC_OPER_NAME") or "admin"
oper_pass = (
    env.get("CLEVERTREE_IRC_OPER_PASSWORD")
    or env.get("CLEVERTREE_IRC_OPER_PASS")
    or ""
)
if not oper_pass:
    for p in (
        "/etc/clevertree-chat/secrets/oper.pass",
        "/opt/clevertree-chat/secrets/oper.pass",
    ):
        if Path(p).is_file():
            oper_pass = Path(p).read_text().strip()
            break
if not oper_pass:
    raise SystemExit("no OPER password")

nickserv = env.get("CLEVERTREE_ADMIN_NICKSERV_PASSWORD") or ""
host, port = "127.0.0.1", 6667
s = socket.create_connection((host, port), timeout=10)

def send(line):
    s.sendall((line + "\r\n").encode())

def read_until(timeout=8.0):
    s.settimeout(timeout)
    buf = b""
    try:
        while True:
            chunk = s.recv(4096)
            if not chunk:
                break
            buf += chunk
            if b"\n" in chunk:
                s.settimeout(0.3)
    except Exception:
        pass
    return buf.decode("utf-8", "replace")

nick = "ct-inbox-setup"
if nickserv:
    send(f"PASS clevertree:{nickserv}")
    send("NICK clevertree")
    send("USER clevertree 0 * :clevertree inbox setup")
else:
    send(f"NICK {nick}")
    send(f"USER {nick} 0 * :clevertree inbox setup")
time.sleep(0.6)
print(read_until(2.0)[-800:])
send(f"OPER {oper} {oper_pass}")
time.sleep(0.4)
oper_out = read_until(2.0)
print(oper_out[-400:])
if "381" not in oper_out:
    raise SystemExit("OPER failed")

send("JOIN #inbox")
time.sleep(0.3)
# Not +i: room visitors must JOIN; secrecy is MCP admin Bearer + unlisted policy.
# +m: only voiced/opped nicks may speak (admins + clevertree-si bridge).
# IRCop must use SAMODE (plain MODE still needs channel op → 482).
send("SAMODE #inbox -i")
send("SAMODE #inbox +ntm")
send("SAMODE #inbox +o clevertree")
send("SAMODE #inbox +o clevertree-si")
send("SAMODE #inbox +v clevertree")
send("SAMODE #inbox +v clevertree-si")
time.sleep(0.3)
# Persist via ChanServ when registered / available
for cmd in (
    "CS REGISTER #inbox",
    "CS SET #inbox MLOCK +ntm",
    "CS MODE #inbox +ntm",
    "CS AMODE #inbox +o clevertree",
    "CS AMODE #inbox +o clevertree-si",
    "CS AMODE #inbox +v clevertree",
    "CS AMODE #inbox +v clevertree-si",
):
    send(cmd)
    time.sleep(0.15)
send("TOPIC #inbox :Admin inbox (SI + MCP mail_*) — speak admins only; data via MCP Bearer")
send("MODE #inbox")
time.sleep(0.4)
out = read_until()
print(out[-2500:])
send("QUIT :done")
s.close()
print("ensure-inbox-channel: #inbox ready (+ntm via SAMODE)")
PY'

#!/usr/bin/env python3
"""Ensure #staff is public-read / staff-only-speak on Ergo (pub1).

Requires root on the Ergo host with:
  CLEVERTREE_ADMIN_NICKSERV_PASSWORD
  CLEVERTREE_IRC_OPER_PASS (and matching opers.admin hash in ircd.yaml)

Applies: OPER → SAMODE +ntm → CS REGISTER (if needed) → CS AMODE +o for
clevertree / clevertree-si. Safe to re-run.
"""
from __future__ import annotations

import re
import socket
import subprocess
import time
from pathlib import Path

ENV = Path("/opt/clevertree-chat/chat-host.env")
YAML = Path("/opt/relay/chat/ergo/ircd.yaml")
ERGO = Path("/opt/relay/chat/ergo/bin/ergo")


def load_env() -> dict[str, str]:
    out: dict[str, str] = {}
    for line in ENV.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k] = v.strip().strip("\"'")
    return out


def ensure_oper_hash(oper_pass: str) -> None:
    h = subprocess.check_output(
        [str(ERGO), "genpasswd"], input=(oper_pass + "\n").encode()
    ).decode().strip()
    lines = YAML.read_text().splitlines(True)
    patched = False
    in_opers = False
    in_admin = False
    for i, line in enumerate(lines):
        if line.startswith("opers:"):
            in_opers = True
            in_admin = False
            continue
        if in_opers and re.match(r"^[a-zA-Z]", line):
            # left opers section
            break
        if in_opers and line.strip() == "admin:":
            in_admin = True
            continue
        if in_admin and re.match(r"^\s+password:\s*\"", line) and not line.lstrip().startswith("#"):
            indent = re.match(r"^(\s*)", line).group(1)
            lines[i] = f'{indent}password: "{h}"\n'
            patched = True
            break
    if not patched:
        raise SystemExit("could not patch opers.admin password")
    YAML.write_text("".join(lines))
    print("patched opers.admin password hash")
    subprocess.check_call(["systemctl", "restart", "flashback-ergo"])
    time.sleep(3)
    subprocess.check_call(["systemctl", "restart", "clevertree-chat"])
    time.sleep(2)


class Irc:
    def __init__(self) -> None:
        self.s = socket.create_connection(("127.0.0.1", 6667), 10)
        self.buf = b""

    def send(self, cmd: str) -> None:
        self.s.sendall((cmd + "\r\n").encode())

    def read(self, seconds: float = 2.5) -> list[str]:
        self.s.settimeout(0.2)
        end = time.time() + seconds
        lines: list[str] = []
        while time.time() < end:
            try:
                chunk = self.s.recv(8192)
                if not chunk:
                    break
                self.buf += chunk
                while b"\n" in self.buf:
                    line, self.buf = self.buf.split(b"\n", 1)
                    lines.append(line.decode("utf-8", "replace").rstrip("\r"))
            except socket.timeout:
                pass
        return lines

    def close(self) -> None:
        try:
            self.send("QUIT :fix-staff")
            self.read(0.4)
        except Exception:
            pass
        self.s.close()


def main() -> None:
    env = load_env()
    nickserv = env["CLEVERTREE_ADMIN_NICKSERV_PASSWORD"]
    oper_pass = env["CLEVERTREE_IRC_OPER_PASS"]
    oper_name = env.get("CLEVERTREE_IRC_OPER_NAME", "admin")

    # Skip hash rewrite if OPER already works (faster re-runs)
    probe = Irc()
    probe.send("NICK opprobe")
    probe.send("USER opprobe 0 * :x")
    probe.read(3)
    probe.send(f"OPER {oper_name} {oper_pass}")
    pl = probe.read(2)
    probe.close()
    if not any("381" in l for l in pl):
        ensure_oper_hash(oper_pass)
    else:
        print("oper hash ok")

    c = Irc()
    c.send(f"PASS clevertree:{nickserv}")
    c.send("NICK clevertree")
    c.send("USER clevertree 0 * :staff founder")
    print("auth", [l for l in c.read(4) if any(x in l for x in ("001", "900", "903", "904"))])
    c.send(f"OPER {oper_name} {oper_pass}")
    oper_lines = [l for l in c.read(3) if "381" in l or "491" in l or "464" in l]
    print("oper", oper_lines)
    if not any("381" in l for l in oper_lines):
        raise SystemExit("OPER failed")

    c.send("JOIN #staff")
    print("join", [l for l in c.read(3) if "353" in l or "JOIN" in l][:6])
    # IRCop must use SAMODE (plain MODE still needs channel op)
    c.send("SAMODE #staff +o clevertree")
    print("op_self", [l for l in c.read(2) if "MODE" in l or "482" in l or "NOTICE" in l][:8])
    c.send("SAMODE #staff +ntm")
    print("mode_ntm", [l for l in c.read(2) if "MODE" in l or "482" in l][:8])

    c.send("NAMES #staff")
    names = "\n".join(c.read(2))
    print("names", [l for l in names.splitlines() if "353" in l])
    staff = {"clevertree", "clevertree-si", "clevertree-ai", "relay-bot"}
    m = re.search(r"353 .* #staff :(.*)", names)
    if m:
        for tok in m.group(1).split():
            raw = tok.lstrip("~&@%+")
            pref = tok[: len(tok) - len(raw)]
            base = raw.lower().split("_")[0]
            if any(p in pref for p in ("@", "&", "~")) and base not in staff and raw.lower() not in staff:
                c.send(f"SAMODE #staff -o {raw}")
                print("deop", raw, c.read(1)[:2])

    c.send("SAMODE #staff +o clevertree-si")
    print("op_si", c.read(1)[:3])

    c.send("CS INFO #staff")
    info = "\n".join(c.read(2))
    print("info", [l for l in info.splitlines() if "ChanServ" in l][-4:])
    if "is not registered" in info:
        c.send("CS REGISTER #staff")
        print("reg", [l for l in c.read(3) if "ChanServ" in l][-6:])

    # Ergo SET help listed HISTORY etc — MLOCK may be under MODE command
    for cmd in (
        "CS SET #staff MLOCK +ntm",
        "CS MODE #staff +ntm",
    ):
        c.send(cmd)
        print(cmd, [l for l in c.read(2) if "ChanServ" in l][-4:])

    for a in (
        "CS AMODE #staff +o clevertree",
        "CS AMODE #staff +o clevertree-si",
        "CS AMODE #staff +v clevertree",
        "CS AMODE #staff +v clevertree-si",
    ):
        c.send(a)
        print(a, [l for l in c.read(1.5) if "ChanServ" in l][-2:])

    c.send("MODE #staff")
    print("final_modes", [l for l in c.read(2) if "324" in l])
    c.send("CS INFO #staff")
    print("final_info", [l for l in c.read(3) if "ChanServ" in l][-12:])
    c.send("CS AMODE #staff")
    print("amodes", [l for l in c.read(2) if "ChanServ" in l][-12:])
    c.close()
    print("OK")


if __name__ == "__main__":
    main()

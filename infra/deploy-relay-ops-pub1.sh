#!/usr/bin/env bash
# Install colocated relay-ops on pub1 for chat-host MCP (fleet_drift / irc_resync / mail).
# No laptop reverse tunnel required after this.
#
# Env:
#   CLEVERTREE_CHAT_SSH / CLEVERTREE_CHAT_SSH_KEY — same as deploy-chat-host.sh
#   RELAY_OPS_BIN — default ~/dev/relay/relay-gateway/target/release/relay-ops
#   RELAY_OPS_FLEET — default ~/dev/relay/relay-gateway/ops/fleet.json
#   RELAY_OPS_IRC_ENV — default ~/.config/relay-ops/irc.env
#   RELAY_OPS_IRC_CERT_DIR — default ~/.config/relay-ops/irc-certs/relay-ops
#   RELAY_OPS_SSH_KEY — optional; default ~/.ssh/id_ed25519_relay_gateway (mail + advanced SSH)
#   RELAY_MASTER_DIR — default ~/dev/relay/relay-master; committed HEAD:catalog ships to
#     /opt/relay/relay-master/catalog (permissions.json, repos/*.json, irc-channels.json)
#   RELAY_OPS_SERVICE_TOKEN_FILE — default ~/.config/relay-ops/service-token (created if missing);
#     shared by pub1 relay-ops and chat-host so MCP fleet writes pass the relay-ops write gate
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
HOST="${CLEVERTREE_CHAT_SSH:-root@pub1.relaygateway.net}"
SSH_KEY="${CLEVERTREE_CHAT_SSH_KEY:-$HOME/.ssh/id_ed25519_relay_gateway}"
BIN="${RELAY_OPS_BIN:-$HOME/dev/relay/relay-gateway/target/release/relay-ops}"
FLEET="${RELAY_OPS_FLEET:-$HOME/dev/relay/relay-gateway/ops/fleet.json}"
IRC_ENV="${RELAY_OPS_IRC_ENV:-$HOME/.config/relay-ops/irc.env}"
CERT_DIR="${RELAY_OPS_IRC_CERT_DIR:-$HOME/.config/relay-ops/irc-certs/relay-ops}"
OPS_SSH_KEY="${RELAY_OPS_SSH_KEY:-$HOME/.ssh/id_ed25519_relay_gateway}"
MASTER_DIR="${RELAY_MASTER_DIR:-$HOME/dev/relay/relay-master}"
TOKEN_FILE="${RELAY_OPS_SERVICE_TOKEN_FILE:-$HOME/.config/relay-ops/service-token}"

SSH=(ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new)
SCP=(scp -o BatchMode=yes -o StrictHostKeyChecking=accept-new)
if [[ -f "$SSH_KEY" ]]; then
  SSH+=(-i "$SSH_KEY")
  SCP+=(-i "$SSH_KEY")
fi

[[ -x "$BIN" ]] || { echo "missing relay-ops binary: $BIN (cargo build --release --bin relay-ops)"; exit 1; }
[[ -f "$FLEET" ]] || { echo "missing fleet.json: $FLEET"; exit 1; }
[[ -f "$IRC_ENV" ]] || { echo "missing IRC env: $IRC_ENV"; exit 1; }
[[ -f "$CERT_DIR/client.crt" && -f "$CERT_DIR/client.key" ]] || {
  echo "missing IRC certs in $CERT_DIR"; exit 1;
}

git -C "$MASTER_DIR" cat-file -e HEAD:catalog/permissions.json 2>/dev/null || {
  echo "relay-master HEAD has no catalog/permissions.json ($MASTER_DIR) — commit it first"; exit 1;
}
if [[ ! -s "$TOKEN_FILE" ]]; then
  mkdir -p "$(dirname "$TOKEN_FILE")"
  ( umask 077; head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n' >"$TOKEN_FILE" )
fi
SERVICE_TOKEN="$(tr -d '[:space:]' <"$TOKEN_FILE")"

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
mkdir -p "$STAGE/ops" "$STAGE/irc-certs/relay-ops" "$STAGE/ssh" "$STAGE/relay-master"
git -C "$MASTER_DIR" archive HEAD catalog | tar -x -C "$STAGE/relay-master"

cp "$BIN" "$STAGE/relay-ops"
chmod 755 "$STAGE/relay-ops"
mkdir -p "$STAGE/ops-root/ops"
cp "$FLEET" "$STAGE/ops-root/ops/fleet.json"
cp "$CERT_DIR/client.crt" "$CERT_DIR/client.key" "$STAGE/irc-certs/relay-ops/"
chmod 600 "$STAGE/irc-certs/relay-ops/client.key"
cp "$ROOT/infra/linode/relay-ops.service" "$STAGE/relay-ops.service"

# Build remote env: IRC from laptop + loopback-friendly overrides + mail on this host.
{
  grep -E '^RELAY_OPS_IRC_(ACCOUNT|PASSWORD)=' "$IRC_ENV"
  cat <<'EOF'
RELAY_OPS_CHECKOUT=/opt/relay/ops-root
RELAY_OPS_PREFER_LOCAL_FLEET=1
RELAY_OPS_IRC_HOST=127.0.0.1
RELAY_OPS_IRC_PORT=6697
RELAY_OPS_IRC_TLS=1
RELAY_OPS_IRC_TLS_SERVER_NAME=pub1.relaygateway.net
RELAY_OPS_IRC_CLIENT_CERT=/opt/relay/irc-certs/relay-ops/client.crt
RELAY_OPS_IRC_CLIENT_KEY=/opt/relay/irc-certs/relay-ops/client.key
RELAY_OPS_MAIL_IRC=1
RELAY_OPS_MAIL_IRC_ACCOUNT=clevertree
# Use pub1 FQDN so fleet sshUser=root applies (127.0.0.1 defaults to ubuntu).
RELAY_OPS_MAIL_HOST=pub1.relaygateway.net
RELAY_OPS_MAIL_MAILDIR=/home/arl/Maildir
RELAY_MASTER_DIR=/opt/relay/relay-master
EOF
  echo "RELAY_OPS_SERVICE_TOKEN=$SERVICE_TOKEN"
} >"$STAGE/ops/relay-ops.env"
chmod 600 "$STAGE/ops/relay-ops.env"

if [[ -f "$OPS_SSH_KEY" ]]; then
  cp "$OPS_SSH_KEY" "$STAGE/ssh/id_ed25519_relay_gateway"
  chmod 600 "$STAGE/ssh/id_ed25519_relay_gateway"
fi

"${SSH[@]}" "$HOST" 'rm -rf /tmp/relay-ops-stage && mkdir -p /tmp/relay-ops-stage'
"${SCP[@]}" -r "$STAGE/relay-ops" "$STAGE/ops" "$STAGE/ops-root" "$STAGE/irc-certs" "$STAGE/ssh" \
  "$STAGE/relay-master" "$STAGE/relay-ops.service" "$HOST:/tmp/relay-ops-stage/"

"${SSH[@]}" "$HOST" 'set -euo pipefail
  mkdir -p /opt/relay/bin /opt/relay/ops /opt/relay/ops-root/ops /opt/relay/irc-certs/relay-ops /root/.ssh
  install -m 755 /tmp/relay-ops-stage/relay-ops /opt/relay/bin/relay-ops
  install -m 644 /tmp/relay-ops-stage/ops-root/ops/fleet.json /opt/relay/ops-root/ops/fleet.json
  install -m 600 /tmp/relay-ops-stage/ops/relay-ops.env /opt/relay/ops/relay-ops.env
  install -m 644 /tmp/relay-ops-stage/irc-certs/relay-ops/client.crt /opt/relay/irc-certs/relay-ops/client.crt
  install -m 600 /tmp/relay-ops-stage/irc-certs/relay-ops/client.key /opt/relay/irc-certs/relay-ops/client.key
  if [[ -f /tmp/relay-ops-stage/ssh/id_ed25519_relay_gateway ]]; then
    install -m 600 /tmp/relay-ops-stage/ssh/id_ed25519_relay_gateway /root/.ssh/id_ed25519_relay_gateway
    # Local mail/advanced jobs SSH to 127.0.0.1 / pub1 as root.
    PUB=$(ssh-keygen -y -f /root/.ssh/id_ed25519_relay_gateway)
    if ! grep -qF "$PUB" /root/.ssh/authorized_keys 2>/dev/null; then
      echo "$PUB relay-ops-colocate" >> /root/.ssh/authorized_keys
      chmod 600 /root/.ssh/authorized_keys
    fi
    ssh-keyscan -H 127.0.0.1 pub1.relaygateway.net >> /root/.ssh/known_hosts 2>/dev/null || true
  fi
  mkdir -p /opt/relay/relay-master
  rm -rf /opt/relay/relay-master/catalog.new
  cp -a /tmp/relay-ops-stage/relay-master/catalog /opt/relay/relay-master/catalog.new
  rm -rf /opt/relay/relay-master/catalog
  mv /opt/relay/relay-master/catalog.new /opt/relay/relay-master/catalog
  install -m 644 /tmp/relay-ops-stage/relay-ops.service /etc/systemd/system/relay-ops.service
  rm -rf /tmp/relay-ops-stage
  # Point chat-host at colocated ops; share the relay-ops service token + permissions location
  if [[ -f /opt/clevertree-chat/chat-host.env ]]; then
    for kv in "$(grep "^RELAY_OPS_SERVICE_TOKEN=" /opt/relay/ops/relay-ops.env)" "RELAY_MASTER_DIR=/opt/relay/relay-master"; do
      k=${kv%%=*}
      if grep -q "^$k=" /opt/clevertree-chat/chat-host.env; then
        sed -i "s|^$k=.*|$kv|" /opt/clevertree-chat/chat-host.env
      else
        printf "%s\n" "$kv" >> /opt/clevertree-chat/chat-host.env
      fi
    done
    if grep -q "^RELAY_OPS_URL=" /opt/clevertree-chat/chat-host.env; then
      sed -i "s|^RELAY_OPS_URL=.*|RELAY_OPS_URL=http://127.0.0.1:7780|" /opt/clevertree-chat/chat-host.env
    else
      printf "\nRELAY_OPS_URL=http://127.0.0.1:7780\n" >> /opt/clevertree-chat/chat-host.env
    fi
  fi
  systemctl daemon-reload
  systemctl enable relay-ops.service
  systemctl restart relay-ops.service
  sleep 3
  systemctl is-active relay-ops.service
  curl -sS -m 15 -o /tmp/ops-snap.json -w "snapshot_http %{http_code}\n" http://127.0.0.1:7780/api/snapshot || true
  python3 -c "import json;d=json.load(open(\"/tmp/ops-snap.json\")); print(\"nodes\", len(d.get(\"nodes\") or [])); ml=d.get(\"mesh_log\") or {}; print(\"mesh_connected\", ml.get(\"connected\")); print(\"mesh_err\", (ml.get(\"last_error\") or \"\")[:160])" 2>/dev/null || true
  systemctl restart clevertree-chat.service
  sleep 2
  systemctl is-active clevertree-chat.service
'

echo "deployed relay-ops on $HOST (:7780) + restarted chat-host"

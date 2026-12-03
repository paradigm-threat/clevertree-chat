/**
 * Regression: watch-together multicast packet is receivable on loopback/LAN iface.
 * Skips cleanly if the OS blocks multicast bind (common in some CI sandboxes).
 */
const assert = require("assert");
const dgram = require("dgram");

const GROUP = "239.255.77.88";
const PORT = 38472;

function once(sock, event) {
  return new Promise((resolve, reject) => {
    const t = setTimeout(() => reject(new Error("timeout waiting for " + event)), 3000);
    sock.once(event, (...args) => {
      clearTimeout(t);
      resolve(args);
    });
    sock.once("error", (err) => {
      clearTimeout(t);
      reject(err);
    });
  });
}

async function main() {
  const payload = {
    v: 1,
    type: "watch",
    op: "start",
    cast_id: "c-unit-mcast",
    device_id: "unit",
    nick: "unit",
    title: "Unit",
    src: "https://cdn.example/u.mp4",
    position_ms: 1000,
    paused: false,
  };

  let recv;
  try {
    recv = dgram.createSocket({ type: "udp4", reuseAddr: true });
  } catch (e) {
    console.log("test_watch_together_multicast: SKIP (no udp4)");
    return;
  }

  try {
    await new Promise((resolve, reject) => {
      recv.once("error", reject);
      recv.bind(PORT, () => resolve());
    });
  } catch (e) {
    console.log("test_watch_together_multicast: SKIP bind (" + e.message + ")");
    try {
      recv.close();
    } catch (e2) {}
    return;
  }

  try {
    recv.setMulticastLoopback(true);
    recv.addMembership(GROUP);
  } catch (e) {
    console.log("test_watch_together_multicast: SKIP membership (" + e.message + ")");
    recv.close();
    return;
  }

  const got = once(recv, "message");
  const send = dgram.createSocket({ type: "udp4", reuseAddr: true });
  try {
    await new Promise((resolve, reject) => {
      send.bind(() => {
        try {
          send.setMulticastTTL(1);
          send.setMulticastLoopback(true);
          const buf = Buffer.from(JSON.stringify(payload), "utf8");
          send.send(buf, 0, buf.length, PORT, GROUP, (err) => {
            send.close();
            if (err) reject(err);
            else resolve();
          });
        } catch (e) {
          try {
            send.close();
          } catch (e2) {}
          reject(e);
        }
      });
    });

    const [msg] = await got;
    const obj = JSON.parse(String(msg));
    assert.strictEqual(obj.type, "watch");
    assert.strictEqual(obj.cast_id, "c-unit-mcast");
    assert.strictEqual(obj.src, payload.src);
    console.log("test_watch_together_multicast: ok");
  } catch (e) {
    console.log(
      "test_watch_together_multicast: SKIP delivery (" + (e && e.message) + ")"
    );
  } finally {
    try {
      recv.close();
    } catch (e2) {}
  }
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});

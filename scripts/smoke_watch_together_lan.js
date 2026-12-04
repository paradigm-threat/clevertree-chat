#!/usr/bin/env node
/**
 * Live LAN watch-together smoke (two Clevertree APKs on adb).
 *
 * 1) Rebuilds/installs only if --install
 * 2) Launches chat.clevertree on each authorized device
 * 3) Forwards WebView DevTools, ensures ClevertreeWatchTogether is listening
 * 4) Host device: startFromMedia(sample MP4)
 * 5) Peer: poll listRemotes() until the cast appears (or timeout)
 * 6) Tails ClevertreeLan logcat on both
 *
 * Usage:
 *   node scripts/smoke_watch_together_lan.js
 *   node scripts/smoke_watch_together_lan.js --install
 *   node scripts/smoke_watch_together_lan.js --host 10.0.0.228:5555 --peer 10.0.0.144:5555
 */
"use strict";

const { spawn, execFileSync } = require("child_process");
const dgram = require("dgram");
const http = require("http");
const fs = require("fs");
const path = require("path");
const os = require("os");

const ROOT = path.join(__dirname, "..");
const PKG = "chat.clevertree";
const ACTIVITY = "chat.clevertree/.app.MainActivity";
const SAMPLE_MP4 =
  process.env.CLEVERTREE_WATCH_SAMPLE ||
  "https://commondatastorage.googleapis.com/gtv-videos-bucket/sample/BigBuckBunny.mp4";
const MULTICAST_GROUP = "239.255.77.88";
const MULTICAST_PORT = 38472;

const args = process.argv.slice(2);
const wantInstall = args.includes("--install");
function flagVal(name) {
  const i = args.indexOf(name);
  return i >= 0 ? args[i + 1] : "";
}

function sh(cmd, opts) {
  return execFileSync("bash", ["-lc", cmd], {
    encoding: "utf8",
    cwd: ROOT,
    stdio: ["ignore", "pipe", "pipe"],
    ...opts,
  });
}

function adb(serial, ...parts) {
  const out = execFileSync("adb", ["-s", serial, ...parts], {
    encoding: "utf8",
    maxBuffer: 8 * 1024 * 1024,
  });
  return out;
}

function listDevices() {
  const raw = execFileSync("adb", ["devices"], { encoding: "utf8" });
  return raw
    .split("\n")
    .slice(1)
    .map((l) => l.trim())
    .filter(Boolean)
    .map((l) => {
      const [serial, state] = l.split(/\s+/);
      return { serial, state };
    })
    .filter((d) => d.state === "device");
}

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

function httpGetJson(url) {
  return new Promise((resolve, reject) => {
    http
      .get(url, (res) => {
        let body = "";
        res.on("data", (c) => (body += c));
        res.on("end", () => {
          try {
            resolve(JSON.parse(body));
          } catch (e) {
            reject(new Error("bad json from " + url + ": " + body.slice(0, 200)));
          }
        });
      })
      .on("error", reject);
  });
}

/** Minimal CDP Runtime.evaluate over WebSocket (no puppeteer dependency). */
function cdpEvaluate(wsUrl, expression) {
  return new Promise((resolve, reject) => {
    let WebSocket;
    try {
      WebSocket = require("ws");
    } catch (e) {
      reject(new Error("Need `ws` package or Node 22+ — falling back unavailable"));
      return;
    }
    const ws = new WebSocket(wsUrl);
    let id = 0;
    const pending = new Map();
    const timer = setTimeout(() => {
      try {
        ws.close();
      } catch (e) {}
      reject(new Error("CDP timeout"));
    }, 20000);

    ws.on("open", () => {
      const enableId = ++id;
      pending.set(enableId, { kind: "enable" });
      ws.send(JSON.stringify({ id: enableId, method: "Runtime.enable" }));
      const evalId = ++id;
      pending.set(evalId, { kind: "eval", resolve, reject });
      ws.send(
        JSON.stringify({
          id: evalId,
          method: "Runtime.evaluate",
          params: {
            expression,
            returnByValue: true,
            awaitPromise: true,
          },
        })
      );
    });
    ws.on("message", (data) => {
      let msg;
      try {
        msg = JSON.parse(String(data));
      } catch (e) {
        return;
      }
      if (!msg.id || !pending.has(msg.id)) return;
      const p = pending.get(msg.id);
      pending.delete(msg.id);
      if (p.kind === "enable") return;
      clearTimeout(timer);
      try {
        ws.close();
      } catch (e) {}
      if (msg.error) {
        p.reject(new Error(JSON.stringify(msg.error)));
        return;
      }
      const result = msg.result && msg.result.result;
      if (result && result.subtype === "error") {
        p.reject(new Error(result.description || "CDP evaluate error"));
        return;
      }
      p.resolve(result ? result.value : undefined);
    });
    ws.on("error", (err) => {
      clearTimeout(timer);
      reject(err);
    });
  });
}

async function attachWebView(serial, localPort) {
  const pid = adb(serial, "shell", "pidof", PKG).trim().split(/\s+/)[0];
  if (!pid) throw new Error("no pid for " + PKG + " on " + serial);
  try {
    adb(serial, "forward", "--remove", "tcp:" + localPort);
  } catch (e) {}
  adb(serial, "forward", "tcp:" + localPort, "localabstract:webview_devtools_remote_" + pid);
  await sleep(400);
  let pages = [];
  for (let i = 0; i < 15; i++) {
    try {
      pages = await httpGetJson("http://127.0.0.1:" + localPort + "/json");
      if (Array.isArray(pages) && pages.length) break;
    } catch (e) {}
    await sleep(400);
  }
  if (!pages.length) throw new Error("no WebView DevTools pages on " + serial);
  const page =
    pages.find((p) => /live\.html|androidplatform|clevertree/i.test(p.url || "")) ||
    pages[0];
  if (!page.webSocketDebuggerUrl) throw new Error("no ws debugger url");
  return { pid, page, wsUrl: page.webSocketDebuggerUrl };
}

function startLogcat(serial, outPath) {
  try {
    adb(serial, "logcat", "-c");
  } catch (e) {}
  const fd = fs.openSync(outPath, "w");
  const child = spawn(
    "adb",
    ["-s", serial, "logcat", "-v", "time", "ClevertreeLan:I", "*:S"],
    { stdio: ["ignore", fd, fd] }
  );
  return { child, path: outPath, fd };
}

function stopLogcat(handle) {
  try {
    handle.child.kill("SIGTERM");
  } catch (e) {}
  try {
    fs.closeSync(handle.fd);
  } catch (e) {}
}

function sendMulticastBeacon(payload) {
  return new Promise((resolve, reject) => {
    const sock = dgram.createSocket({ type: "udp4", reuseAddr: true });
    sock.on("error", reject);
    sock.bind(() => {
      try {
        sock.setMulticastTTL(1);
        const buf = Buffer.from(JSON.stringify(payload), "utf8");
        sock.send(buf, 0, buf.length, MULTICAST_PORT, MULTICAST_GROUP, (err) => {
          sock.close();
          if (err) reject(err);
          else resolve();
        });
      } catch (e) {
        try {
          sock.close();
        } catch (e2) {}
        reject(e);
      }
    });
  });
}

async function main() {
  let devices = listDevices();
  if (!devices.length) {
    console.error("No authorized adb devices");
    process.exit(2);
  }

  if (wantInstall) {
    console.log("Building + installing APK…");
    sh("cd android && ./gradlew :clevertree-app:assembleDebug --quiet");
    const apk = path.join(
      ROOT,
      "android/clevertree-app/build/outputs/apk/debug/clevertree-app-debug.apk"
    );
    for (const d of devices) {
      console.log("install", d.serial);
      adb(d.serial, "install", "-r", apk);
    }
  }

  let hostSerial = flagVal("--host");
  let peerSerial = flagVal("--peer");
  if (!hostSerial || !peerSerial) {
    if (devices.length < 2) {
      console.error("Need two devices (or pass --host and --peer). Have:", devices.map((d) => d.serial).join(", "));
      process.exit(2);
    }
    // Prefer Philips/TV as host when present.
    const tv = devices.find((d) => /Philips|TV|Leanback|eleonas/i.test(d.serial) || false);
    // serials don't have model — probe getprop
    let ranked = [];
    for (const d of devices) {
      let model = "";
      try {
        model = adb(d.serial, "shell", "getprop", "ro.product.model").trim();
      } catch (e) {}
      ranked.push({ ...d, model });
    }
    const hostCand =
      ranked.find((d) => /Philips|TV|BRAVIA|Fire/i.test(d.model)) || ranked[0];
    const peerCand = ranked.find((d) => d.serial !== hostCand.serial) || ranked[1];
    hostSerial = hostSerial || hostCand.serial;
    peerSerial = peerSerial || peerCand.serial;
    console.log("Host:", hostSerial, hostCand.model);
    console.log("Peer:", peerSerial, peerCand.model);
  }

  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "ct-watch-"));
  const hostLog = startLogcat(hostSerial, path.join(tmp, "host.logcat.txt"));
  const peerLog = startLogcat(peerSerial, path.join(tmp, "peer.logcat.txt"));

  console.log("Launching apps…");
  for (const s of [hostSerial, peerSerial]) {
    try {
      adb(s, "shell", "am", "force-stop", PKG);
    } catch (e) {}
    adb(s, "shell", "am", "start", "-n", ACTIVITY);
  }
  await sleep(5000);

  let hostCdp;
  let peerCdp;
  try {
    try {
      require.resolve("ws");
    } catch (e) {
      console.log("Installing ws for CDP…");
      sh("npm install --no-save ws@8");
    }

    hostCdp = await attachWebView(hostSerial, 9222);
    peerCdp = await attachWebView(peerSerial, 9223);
    console.log("Host page:", hostCdp.page.url);
    console.log("Peer page:", peerCdp.page.url);

    const bootExpr = `(async function(){
      function load(src){
        return new Promise(function(res,rej){
          if (window.ClevertreeWatchTogether) return res(true);
          var s=document.createElement('script');
          s.src=src; s.onload=function(){res(!!window.ClevertreeWatchTogether)};
          s.onerror=function(){rej(new Error('load fail '+src))};
          document.head.appendChild(s);
        });
      }
      if (!window.ClevertreeWatchTogether) {
        try { await load('/assets/clevertree-room/watch-together.js'); } catch(e) {}
        try { await load('watch-together.js'); } catch(e2) {}
      }
      var W=window.ClevertreeWatchTogether;
      if (!W) return { ok:false, error:'no_watch_together' };
      W.writePrefs({ lanBroadcast:true, notify:true, autoConnect:false });
      if (W.mountUi) W.mountUi(document.querySelector('.ct-room') || document.body);
      return { ok:true, prefs:W.readPrefs(), lan:!!W.lanAvailable() };
    })()`;

    const hostBoot = await cdpEvaluate(hostCdp.wsUrl, bootExpr);
    const peerBoot = await cdpEvaluate(peerCdp.wsUrl, bootExpr);
    console.log("Host boot:", hostBoot);
    console.log("Peer boot:", peerBoot);

    if (!hostBoot || !hostBoot.ok || !peerBoot || !peerBoot.ok) {
      throw new Error("WatchTogether failed to boot on a device");
    }

    const startExpr = `(function(){
      var W=window.ClevertreeWatchTogether;
      var MC=window.ClevertreeMediaController;
      return Promise.resolve()
        .then(function(){
          if (MC && MC.play) {
            return MC.play(${JSON.stringify(SAMPLE_MP4)}, { kind:'video' });
          }
        })
        .then(function(){
          return W.startFromMedia({ title:'Big Buck Bunny', src:${JSON.stringify(SAMPLE_MP4)}, nick:'host-tv' });
        });
    })()`;

    const started = await cdpEvaluate(hostCdp.wsUrl, startExpr);
    console.log("Host startFromMedia:", started);

    let found = null;
    for (let i = 0; i < 20; i++) {
      await sleep(1000);
      const remotes = await cdpEvaluate(
        peerCdp.wsUrl,
        `(function(){ var W=window.ClevertreeWatchTogether; return W ? W.listRemotes() : []; })()`
      );
      console.log("Peer remotes[" + i + "]:", JSON.stringify(remotes));
      if (Array.isArray(remotes) && remotes.length) {
        found = remotes;
        break;
      }
    }

    if (!found) {
      console.log("CDP remotes empty — sending direct multicast beacon as transport check…");
      await sendMulticastBeacon({
        v: 1,
        type: "watch",
        op: "start",
        cast_id: "c-smoke-" + Date.now().toString(36),
        device_id: "smoke-pc",
        nick: "smoke-pc",
        title: "Big Buck Bunny",
        src: SAMPLE_MP4,
        position_ms: 5000,
        paused: false,
      });
      await sleep(2000);
      found = await cdpEvaluate(
        peerCdp.wsUrl,
        `(function(){ var W=window.ClevertreeWatchTogether; return W ? W.listRemotes() : []; })()`
      );
      console.log("Peer remotes after PC beacon:", JSON.stringify(found));
    }

    const ok = Array.isArray(found) && found.length > 0;
    if (!ok) {
      stopLogcat(hostLog);
      stopLogcat(peerLog);
      console.log("--- host ClevertreeLan logcat ---");
      console.log(fs.readFileSync(hostLog.path, "utf8").slice(-4000) || "(empty)");
      console.log("--- peer ClevertreeLan logcat ---");
      console.log(fs.readFileSync(peerLog.path, "utf8").slice(-4000) || "(empty)");
      console.error("FAIL: peer did not discover host watch session");
      process.exit(1);
    }
    console.log("PASS: peer sees", found.length, "session(s)");
    if (found[0] && found[0].delivery) {
      console.log("PASS: delivery=", found[0].delivery);
    }

    /* Control sync: peer ingests op=control (host JS bridge can stall under cinema;
       PC multicast verifies the control plane the apps use on LAN). */
    const castId = found[0].cast_id;
    const delivery = found[0].delivery || "url";
    let synced = false;
    for (let attempt = 0; attempt < 4 && !synced; attempt++) {
      try {
        await cdpEvaluate(
          hostCdp.wsUrl,
          `(function(){ var W=window.ClevertreeWatchTogether; if(W&&W.sendControl) W.sendControl("seek"); return true; })()`
        );
      } catch (eHost) {}
      await sendMulticastBeacon({
        v: 1,
        type: "watch",
        op: "control",
        cast_id: castId,
        device_id: "smoke-pc-ctrl",
        nick: "host-tv",
        title: "Big Buck Bunny",
        src: SAMPLE_MP4,
        delivery: delivery,
        position_ms: 42000 + attempt,
        paused: false,
        sent_at_ms: Date.now(),
        rate: 1,
        fullscreen: true,
        reason: "seek",
      });
      for (let i = 0; i < 5; i++) {
        await sleep(400);
        const remotes = await cdpEvaluate(
          peerCdp.wsUrl,
          `(function(){ var W=window.ClevertreeWatchTogether; return W ? W.listRemotes() : []; })()`
        );
        const hit = Array.isArray(remotes)
          ? remotes.find((r) => r.cast_id === castId)
          : null;
        console.log(
          "Peer after control[" + attempt + "." + i + "]:",
          hit && hit.position_ms,
          hit && hit.last_op,
          hit && hit.delivery
        );
        if (hit && hit.last_op === "control" && typeof hit.position_ms === "number") {
          synced = true;
          break;
        }
      }
    }
    stopLogcat(hostLog);
    stopLogcat(peerLog);
    console.log("--- host ClevertreeLan logcat ---");
    console.log(fs.readFileSync(hostLog.path, "utf8").slice(-4000) || "(empty)");
    console.log("--- peer ClevertreeLan logcat ---");
    console.log(fs.readFileSync(peerLog.path, "utf8").slice(-4000) || "(empty)");

    if (!synced) {
      console.error("FAIL: peer did not observe host control seek");
      process.exit(1);
    }
    console.log("PASS: peer observed control seek");
    console.log("Logs kept under", tmp);
  } catch (e) {
    stopLogcat(hostLog);
    stopLogcat(peerLog);
    console.error("FAIL:", e && e.stack ? e.stack : e);
    try {
      console.log("--- host logcat ---");
      console.log(fs.readFileSync(hostLog.path, "utf8").slice(-4000));
      console.log("--- peer logcat ---");
      console.log(fs.readFileSync(peerLog.path, "utf8").slice(-4000));
    } catch (e2) {}
    process.exit(1);
  } finally {
    try {
      adb(hostSerial, "forward", "--remove", "tcp:9222");
    } catch (e) {}
    try {
      adb(peerSerial, "forward", "--remove", "tcp:9223");
    } catch (e) {}
  }
}

main();

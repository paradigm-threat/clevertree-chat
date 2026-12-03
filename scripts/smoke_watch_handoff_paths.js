#!/usr/bin/env node
/**
 * Live handoff path smoke: host advertises shareable SMB/DLNA src (never 127.0.0.1),
 * peer receives network + join resolves without foreign loopback.
 *
 * Usage:
 *   node scripts/smoke_watch_handoff_paths.js --install
 *   node scripts/smoke_watch_handoff_paths.js --host 10.0.0.228:5555 --peer 10.0.0.160:5555
 */
"use strict";

const { execFileSync } = require("child_process");
const http = require("http");
const path = require("path");
const fs = require("fs");
const os = require("os");

const ROOT = path.join(__dirname, "..");
const PKG = "chat.clevertree";
const ACTIVITY = "chat.clevertree/.app.MainActivity";
const SMB_LOCATOR =
  process.env.CLEVERTREE_SMB_LOCATOR ||
  "smb://10.0.0.109/Public/Videos/sample.mp4";
const DLNA_HTTP =
  process.env.CLEVERTREE_DLNA_HTTP ||
  "http://10.0.0.109:8200/MediaItems/1.mp4";

const args = process.argv.slice(2);
const wantInstall = args.includes("--install");
function flagVal(name) {
  const i = args.indexOf(name);
  return i >= 0 ? args[i + 1] : "";
}

function sh(cmd) {
  return execFileSync("bash", ["-lc", cmd], {
    encoding: "utf8",
    cwd: ROOT,
    stdio: ["ignore", "pipe", "pipe"],
  });
}

function adb(serial, ...parts) {
  return execFileSync("adb", ["-s", serial, ...parts], {
    encoding: "utf8",
    maxBuffer: 8 * 1024 * 1024,
  });
}

function listDevices() {
  return execFileSync("adb", ["devices"], { encoding: "utf8" })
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
            reject(new Error("bad json from " + url));
          }
        });
      })
      .on("error", reject);
  });
}

function cdpEvaluateOnce(wsUrl, expression) {
  return new Promise((resolve, reject) => {
    let WebSocket;
    try {
      WebSocket = require("ws");
    } catch (e) {
      reject(new Error("Need ws package"));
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
            awaitPromise: true,
            returnByValue: true,
          },
        })
      );
    });
    ws.on("message", (raw) => {
      let msg;
      try {
        msg = JSON.parse(String(raw));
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
      if (msg.result && msg.result.exceptionDetails) {
        const ed = msg.result.exceptionDetails;
        p.reject(
          new Error(
            (ed.exception && (ed.exception.description || ed.exception.value)) ||
              ed.text ||
              "CDP exception"
          )
        );
        return;
      }
      p.resolve(result && result.value);
    });
    ws.on("error", (err) => {
      clearTimeout(timer);
      reject(err);
    });
  });
}

async function cdpEvaluate(wsUrl, expression) {
  let last;
  for (let i = 0; i < 4; i++) {
    try {
      return await cdpEvaluateOnce(wsUrl, expression);
    } catch (e) {
      last = e;
      const msg = String((e && e.message) || e);
      if (!/context was destroyed|CDP timeout|ECONNREFUSED|socket/i.test(msg)) {
        throw e;
      }
      await sleep(800);
    }
  }
  throw last;
}

async function attachWebView(serial, localPort) {
  const pid = adb(serial, "shell", "pidof", PKG).trim().split(/\s+/)[0];
  if (!pid) throw new Error("no pid for " + PKG + " on " + serial);
  try {
    adb(serial, "forward", "--remove", "tcp:" + localPort);
  } catch (e) {}
  adb(serial, "forward", "tcp:" + localPort, "localabstract:webview_devtools_remote_" + pid);
  let pages = [];
  for (let i = 0; i < 15; i++) {
    try {
      pages = await httpGetJson("http://127.0.0.1:" + localPort + "/json");
      if (Array.isArray(pages) && pages.length) break;
    } catch (e) {}
    await sleep(500);
  }
  if (!pages.length) throw new Error("no CDP pages on " + serial);
  const page =
    pages.find((p) => /clevertree|file:|assets/i.test(p.url || "")) || pages[0];
  return { wsUrl: page.webSocketDebuggerUrl, page, pid };
}

function assertNoLoopback(label, src) {
  const s = String(src || "");
  if (/127\.0\.0\.1|localhost|\[::1\]/i.test(s)) {
    throw new Error(label + " still has loopback: " + s);
  }
}

async function main() {
  try {
    require.resolve("ws");
  } catch (e) {
    console.log("Installing ws…");
    sh("npm install --no-save ws@8");
  }

  const devices = listDevices();
  console.log(
    "Devices:",
    devices.map((d) => d.serial).join(", ") || "(none)"
  );
  if (devices.length < 2) {
    console.error("Need ≥2 authorized devices");
    process.exit(2);
  }

  const apk = path.join(
    ROOT,
    "android/clevertree-app/build/outputs/apk/debug/clevertree-app-debug.apk"
  );
  if (wantInstall) {
    if (!fs.existsSync(apk)) {
      console.error("Missing APK:", apk);
      process.exit(2);
    }
    for (const d of devices) {
      console.log("install", d.serial);
      try {
        adb(d.serial, "install", "-r", apk);
      } catch (e) {
        console.warn("install failed", d.serial, String(e.message || e).slice(0, 200));
      }
    }
  }

  let hostSerial = flagVal("--host");
  let peerSerial = flagVal("--peer");
  if (!hostSerial || !peerSerial) {
    const ranked = [];
    for (const d of devices) {
      let model = "";
      try {
        model = adb(d.serial, "shell", "getprop", "ro.product.model").trim();
      } catch (e) {}
      ranked.push({ ...d, model });
    }
    const hostCand =
      ranked.find((d) => /Philips|TV|BRAVIA|Fire/i.test(d.model)) || ranked[0];
    const peerCand =
      ranked.find(
        (d) =>
          d.serial !== hostCand.serial && /TV|Philips|BRAVIA|Smart/i.test(d.model)
      ) || ranked.find((d) => d.serial !== hostCand.serial);
    hostSerial = hostSerial || hostCand.serial;
    peerSerial = peerSerial || peerCand.serial;
    console.log("Host:", hostSerial, hostCand.model);
    console.log("Peer:", peerSerial, peerCand.model);
  }

  for (const s of [hostSerial, peerSerial]) {
    try {
      adb(s, "shell", "am", "force-stop", PKG);
    } catch (e) {}
    adb(s, "shell", "am", "start", "-n", ACTIVITY);
  }
  await sleep(5500);

  let hostCdp;
  let peerCdp;
  let hostBoot;
  let peerBoot;
  try {
    hostCdp = await attachWebView(hostSerial, 9232);
    peerCdp = await attachWebView(peerSerial, 9233);
    console.log("Host page:", hostCdp.page.url);
    console.log("Peer page:", peerCdp.page.url);

    const bootExpr = `(async function(){
      function load(src){
        return new Promise(function(res){
          var s=document.createElement('script');
          s.src=src; s.onload=function(){res(true)}; s.onerror=function(){res(false)};
          document.head.appendChild(s);
        });
      }
      var base = location.href.replace(/[^/]*$/, '');
      if (!window.ClevertreeNetworkLibrary) {
        await load(base + 'network-library.js');
        await load('network-library.js');
      }
      if (!window.ClevertreeWatchTogether) {
        await load(base + 'watch-together.js');
        await load('watch-together.js');
      }
      var W=window.ClevertreeWatchTogether;
      var NL=window.ClevertreeNetworkLibrary;
      if (!W || !NL) return { ok:false, error:'missing_apis', hasW:!!W, hasNL:!!NL, href: location.href };
      W.writePrefs({ lanBroadcast:true, notify:true, autoConnect:false });
      if (W.mountUi) W.mountUi(document.querySelector('.ct-room') || document.body);
      return {
        ok:true,
        lan:!!W.lanAvailable(),
        hasShareable: typeof NL.shareableSrc === 'function',
        hasShort: typeof NL.shortPathLabel === 'function'
      };
    })()`;

    async function bootDevice(label, serial, port, existing) {
      let cdp = existing;
      let boot = null;
      for (let attempt = 0; attempt < 6; attempt++) {
        try {
          if (!cdp || attempt > 0) {
            await sleep(1500);
            cdp = await attachWebView(serial, port);
          }
          boot = await cdpEvaluate(cdp.wsUrl, bootExpr);
          console.log(label + " boot[" + attempt + "]:", boot);
          if (boot && boot.ok) return { cdp, boot };
        } catch (e) {
          console.log(label + " boot err[" + attempt + "]:", String((e && e.message) || e).slice(0, 160));
          cdp = null;
        }
      }
      return { cdp, boot };
    }

    ({ cdp: hostCdp, boot: hostBoot } = await bootDevice("Host", hostSerial, 9232, hostCdp));
    ({ cdp: peerCdp, boot: peerBoot } = await bootDevice("Peer", peerSerial, 9233, peerCdp));
    if (!hostBoot || !hostBoot.ok || !peerBoot || !peerBoot.ok) {
      throw new Error("boot failed");
    }
    if (!hostBoot.hasShareable || !peerBoot.hasShareable) {
      throw new Error("shareableSrc missing — stale APK?");
    }

    /* --- SMB handoff advertise (loopback localSrc must not leak) --- */
    const smbStart = await cdpEvaluate(
      hostCdp.wsUrl,
      `(function(){
        var W=window.ClevertreeWatchTogether;
        var NL=window.ClevertreeNetworkLibrary;
        var net={ kind:'smb', locator:${JSON.stringify(SMB_LOCATOR)}, dlna_http:null };
        var local='http://127.0.0.1:38471/n/tok/media';
        var r=W.startFromMedia({ title:'Handoff SMB', src:local, network:net, nick:'host-tv' });
        var label=NL.shortPathLabel(net, r.session && r.session.src);
        return {
          ok: !!(r && r.ok),
          src: r.session && r.session.src,
          localSrc: r.session && r.session.localSrc,
          network: r.session && r.session.network,
          pathLabel: label,
          shareable: NL.shareableSrc(net, local)
        };
      })()`
    );
    console.log("SMB start:", JSON.stringify(smbStart));
    if (!smbStart || !smbStart.ok) throw new Error("SMB startFromMedia failed");
    assertNoLoopback("SMB wire src", smbStart.src);
    if (smbStart.src !== SMB_LOCATOR) {
      throw new Error("SMB src expected locator, got " + smbStart.src);
    }
    if (!String(smbStart.pathLabel || "").includes("smb://")) {
      throw new Error("SMB notify path missing smb:// — " + smbStart.pathLabel);
    }
    console.log("PASS: SMB advertise uses shareable locator + path label");

    let smbRemote = null;
    for (let i = 0; i < 18; i++) {
      await sleep(1000);
      const remotes = await cdpEvaluate(
        peerCdp.wsUrl,
        `(function(){ var W=window.ClevertreeWatchTogether; return W?W.listRemotes():[]; })()`
      );
      console.log("Peer remotes SMB[" + i + "]:", JSON.stringify(remotes));
      if (Array.isArray(remotes) && remotes.length) {
        smbRemote = remotes[0];
        break;
      }
    }
    if (!smbRemote) throw new Error("peer never saw SMB cast");
    assertNoLoopback("peer SMB remote.src", smbRemote.src);
    if (!smbRemote.network || smbRemote.network.kind !== "smb") {
      throw new Error("peer missing smb network field");
    }
    if (smbRemote.network.locator !== SMB_LOCATOR) {
      throw new Error("peer smb locator mismatch");
    }
    console.log("PASS: peer received SMB network + shareable src");

    /* Peer resolvePlayUrl — should not treat as foreign loopback */
    const smbResolve = await cdpEvaluate(
      peerCdp.wsUrl,
      `(function(){
        var NL=window.ClevertreeNetworkLibrary;
        var W=window.ClevertreeWatchTogether;
        var sess=W.listRemotes()[0];
        return NL.resolvePlayUrl(sess).then(function(r){
          return { ok:r&&r.ok, error:r&&r.error, src:r&&r.src, kind:sess&&sess.network&&sess.network.kind };
        });
      })()`
    );
    console.log("Peer SMB resolve:", JSON.stringify(smbResolve));
    if (smbResolve && smbResolve.error === "foreign_loopback") {
      throw new Error("peer wrongly treated SMB as foreign_loopback");
    }
    /* On native, open may succeed (proxy) or fail open_failed if path missing — both OK for path contract */
    if (smbResolve && smbResolve.ok && smbResolve.src) {
      /* Local proxy on peer is fine; wire src was already shareable */
      console.log("PASS: peer resolvePlayUrl returned playable src");
    } else if (smbResolve && smbResolve.error === "need_native_network") {
      throw new Error("peer claims need_native but Android should have bridge");
    } else {
      console.log(
        "NOTE: peer SMB open did not play (path may be missing on NAS) — handoff fields still OK:",
        smbResolve && smbResolve.error
      );
    }

    await cdpEvaluate(
      hostCdp.wsUrl,
      `(function(){ var W=window.ClevertreeWatchTogether; if(W.stopHost) W.stopHost(); return true; })()`
    );
    await sleep(1500);

    /* --- DLNA handoff --- */
    const dlnaStart = await cdpEvaluate(
      hostCdp.wsUrl,
      `(function(){
        var W=window.ClevertreeWatchTogether;
        var NL=window.ClevertreeNetworkLibrary;
        var net={ kind:'dlna', locator:'A0$1', dlna_http:${JSON.stringify(DLNA_HTTP)}, serverId:'nas' };
        var local='http://127.0.0.1:38471/n/tok/media';
        var r=W.startFromMedia({ title:'Handoff DLNA', src:local, network:net, nick:'host-tv' });
        return {
          ok: !!(r && r.ok),
          src: r.session && r.session.src,
          localSrc: r.session && r.session.localSrc,
          network: r.session && r.session.network,
          pathLabel: NL.shortPathLabel(net, r.session && r.session.src)
        };
      })()`
    );
    console.log("DLNA start:", JSON.stringify(dlnaStart));
    if (!dlnaStart || !dlnaStart.ok) throw new Error("DLNA startFromMedia failed");
    assertNoLoopback("DLNA wire src", dlnaStart.src);
    if (dlnaStart.src !== DLNA_HTTP) {
      throw new Error("DLNA src expected NAS http, got " + dlnaStart.src);
    }
    assertNoLoopback("DLNA path label", dlnaStart.pathLabel);
    console.log("PASS: DLNA advertise uses NAS http + non-loopback path label");

    let dlnaRemote = null;
    for (let i = 0; i < 18; i++) {
      await sleep(1000);
      const remotes = await cdpEvaluate(
        peerCdp.wsUrl,
        `(function(){ var W=window.ClevertreeWatchTogether; return W?W.listRemotes():[]; })()`
      );
      console.log("Peer remotes DLNA[" + i + "]:", JSON.stringify(remotes));
      if (Array.isArray(remotes) && remotes.length) {
        const hit = remotes.find((r) => r.network && r.network.kind === "dlna") || remotes[0];
        if (hit && hit.network && hit.network.kind === "dlna") {
          dlnaRemote = hit;
          break;
        }
      }
    }
    if (!dlnaRemote) throw new Error("peer never saw DLNA cast");
    assertNoLoopback("peer DLNA remote.src", dlnaRemote.src);
    if (!dlnaRemote.network || !dlnaRemote.network.dlna_http) {
      throw new Error("peer missing dlna_http");
    }
    assertNoLoopback("peer dlna_http", dlnaRemote.network.dlna_http);
    console.log("PASS: peer received DLNA network + shareable src");

    const dlnaResolve = await cdpEvaluate(
      peerCdp.wsUrl,
      `(function(){
        var NL=window.ClevertreeNetworkLibrary;
        var W=window.ClevertreeWatchTogether;
        var sess=(W.listRemotes()||[]).find(function(r){return r.network&&r.network.kind==='dlna';}) || W.listRemotes()[0];
        return NL.resolvePlayUrl(sess).then(function(r){
          return { ok:r&&r.ok, error:r&&r.error, src:r&&r.src };
        });
      })()`
    );
    console.log("Peer DLNA resolve:", JSON.stringify(dlnaResolve));
    if (dlnaResolve && dlnaResolve.error === "foreign_loopback") {
      throw new Error("peer wrongly treated DLNA as foreign_loopback");
    }
    console.log("PASS: DLNA resolve did not reject as foreign_loopback");

    console.log("ALL HANDOFF PATH CHECKS PASSED");
  } catch (e) {
    console.error("FAIL:", e && e.stack ? e.stack : e);
    process.exit(1);
  } finally {
    try {
      adb(hostSerial, "forward", "--remove", "tcp:9232");
    } catch (e) {}
    try {
      adb(peerSerial, "forward", "--remove", "tcp:9233");
    } catch (e) {}
  }
}

main();

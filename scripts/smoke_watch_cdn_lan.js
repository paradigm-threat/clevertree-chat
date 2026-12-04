#!/usr/bin/env node
/**
 * CDN baseline for watch-together (rules out SMB/DLNA/NAS).
 *
 * Philips (control) hosts a short public MP4; LivingRoom HD + Fire TV join.
 * Skips Alena's Room by default.
 *
 *   node scripts/smoke_watch_cdn_lan.js
 *   node scripts/smoke_watch_cdn_lan.js --install
 *   CLEVERTREE_WATCH_SAMPLE=https://…/x.mp4 node scripts/smoke_watch_cdn_lan.js
 */
"use strict";

const { execFileSync } = require("child_process");
const http = require("http");
const path = require("path");

const ROOT = path.join(__dirname, "..");
const PKG = "chat.clevertree";
const ACTIVITY = "chat.clevertree/.app.MainActivity";
/* Prefer short CORS-friendly WebM — Fire TV WebView stalls on many remote
 * MP4s at HAVE_METADATA; WebM plays on Philips / LivingRoom HD / Fire. */
const SAMPLE =
  process.env.CLEVERTREE_WATCH_SAMPLE ||
  "https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.webm";
const TITLE = process.env.CLEVERTREE_WATCH_TITLE || "Flower (CDN)";

const HOST = { serial: "10.0.0.228:5555", port: 9300, role: "host" };
const PEER_CANDIDATES = [
  { serial: "10.0.0.160:5555", port: 9301, role: "peer" },
  { serial: "10.0.0.104:5555", port: 9302, role: "peer" },
];
const SKIP = new Set(["10.0.0.50:5555"]); // Alena/Donalyn bedroom — never play or target

const args = process.argv.slice(2);
const wantInstall = args.includes("--install");

function deviceOnline(serial) {
  try {
    const st = execFileSync("adb", ["-s", serial, "get-state"], {
      encoding: "utf8",
      timeout: 4000,
      stdio: ["ignore", "pipe", "ignore"],
    }).trim();
    return st === "device";
  } catch (e) {
    return false;
  }
}

function adb(serial, ...parts) {
  return execFileSync("adb", ["-s", serial, ...parts], {
    encoding: "utf8",
    maxBuffer: 8 * 1024 * 1024,
    timeout: 15000,
  });
}
function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}
function deviceName(serial) {
  try {
    return execFileSync(
      "adb",
      ["-s", serial, "shell", "settings", "get", "global", "device_name"],
      { encoding: "utf8", timeout: 4000 }
    ).trim();
  } catch (e) {
    try {
      return execFileSync(
        "adb",
        ["-s", serial, "shell", "getprop", "ro.product.model"],
        { encoding: "utf8", timeout: 4000 }
      ).trim();
    } catch (e2) {
      return serial;
    }
  }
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
            reject(e);
          }
        });
      })
      .on("error", reject);
  });
}
function cdpOnce(wsUrl, expression, timeoutMs) {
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
    }, timeoutMs || 20000);
    ws.on("open", () => {
      const eId = ++id;
      pending.set(eId, { kind: "enable" });
      ws.send(JSON.stringify({ id: eId, method: "Runtime.enable" }));
      const vId = ++id;
      pending.set(vId, { kind: "eval", resolve, reject });
      ws.send(
        JSON.stringify({
          id: vId,
          method: "Runtime.evaluate",
          params: { expression, awaitPromise: true, returnByValue: true },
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
      if (msg.error) return p.reject(new Error(JSON.stringify(msg.error)));
      if (msg.result && msg.result.exceptionDetails) {
        const ed = msg.result.exceptionDetails;
        return p.reject(
          new Error(
            (ed.exception && (ed.exception.description || ed.exception.value)) ||
              ed.text ||
              "ex"
          )
        );
      }
      p.resolve(msg.result && msg.result.result && msg.result.result.value);
    });
    ws.on("error", (err) => {
      clearTimeout(timer);
      reject(err);
    });
  });
}
async function cdp(wsUrl, expression, timeoutMs) {
  let last;
  for (let i = 0; i < 4; i++) {
    try {
      return await cdpOnce(wsUrl, expression, timeoutMs);
    } catch (e) {
      last = e;
      const m = String((e && e.message) || e);
      if (!/context was destroyed|CDP timeout|ECONNREFUSED|socket/i.test(m)) throw e;
      await sleep(800);
    }
  }
  throw last;
}
async function attach(d) {
  const pid = adb(d.serial, "shell", "pidof", PKG).trim().split(/\s+/)[0];
  if (!pid) throw new Error("no pid on " + d.name);
  try {
    adb(d.serial, "forward", "--remove", "tcp:" + d.port);
  } catch (e) {}
  adb(d.serial, "forward", "tcp:" + d.port, "localabstract:webview_devtools_remote_" + pid);
  let pages = [];
  for (let i = 0; i < 20; i++) {
    try {
      pages = await httpGetJson("http://127.0.0.1:" + d.port + "/json");
      if (pages && pages.length) break;
    } catch (e) {}
    await sleep(400);
  }
  if (!pages.length) throw new Error("no CDP pages on " + d.name);
  const page =
    pages.find((p) => /live\.html|androidplatform|clevertree/i.test(p.url || "")) ||
    pages[0];
  d.wsUrl = page.webSocketDebuggerUrl;
  d.page = page;
}

const bootExpr = `(async function(){
  function load(src){
    return new Promise(function(res){
      var s=document.createElement('script');
      s.src=src; s.onload=function(){res(true)}; s.onerror=function(){res(false)};
      document.head.appendChild(s);
    });
  }
  var base=location.href.replace(/[^/]*$/,'');
  for (var i=0;i<20;i++){
    if (window.ClevertreeWatchTogether && window.ClevertreeMediaController) break;
    if (i===2||i===8){
      await load(base+'watch-together.js');
      await load(base+'media-controller.js');
      await load(base+'network-library.js');
    }
    await new Promise(function(r){setTimeout(r,400)});
  }
  var W=window.ClevertreeWatchTogether, MC=window.ClevertreeMediaController;
  if(!W||!MC) return {ok:false, error:'missing_apis'};
  W.writePrefs({lanBroadcast:true, notify:true, autoConnect:false, remoteFullscreen:'enter'});
  if (W.mountUi) W.mountUi(document.querySelector('.ct-room')||document.body);
  return {
    ok:true,
    lan:!!W.lanAvailable(),
    hasSnapshot: typeof W.playbackSnapshot==='function',
    hasLatest: typeof W.latestRemote==='function',
    remoteFullscreen: (W.readPrefs&&W.readPrefs().remoteFullscreen)||null,
    hasEnterFs: !!(MC&&typeof MC.enterFullscreen==='function'),
    hasIsFs: !!(MC&&typeof MC.isFullscreen==='function')
  };
})()`;

async function bootDevice(d) {
  for (let a = 0; a < 6; a++) {
    try {
      if (a) await sleep(1200);
      await attach(d);
      const boot = await cdp(d.wsUrl, bootExpr, 25000);
      console.log(d.name + " boot[" + a + "]:", boot);
      if (boot && boot.ok) {
        d.boot = boot;
        return;
      }
    } catch (e) {
      console.log(d.name + " boot err[" + a + "]:", String((e && e.message) || e).slice(0, 160));
    }
  }
  throw new Error("boot failed: " + d.name);
}

function snapExpr() {
  return `(function(){
    var W=window.ClevertreeWatchTogether;
    var MC=window.ClevertreeMediaController;
    var snap = W && W.playbackSnapshot ? W.playbackSnapshot() : null;
    if (snap) {
      snap._fs = !!(MC && MC.isFullscreen && MC.isFullscreen());
      snap._prefs = W.readPrefs ? W.readPrefs() : null;
      return snap;
    }
    var el=MC&&MC.getElement&&MC.getElement();
    var st=MC&&MC.getState&&MC.getState();
    return {
      remotes: (W&&W.listRemotes&&W.listRemotes())||[],
      media:{
        playing:!!(st&&st.playing), url:st&&st.url,
        currentTime:el&&el.currentTime, paused:el?!!el.paused:null,
        readyState:el&&el.readyState
      },
      _fs: !!(MC && MC.isFullscreen && MC.isFullscreen())
    };
  })()`;
}

(async () => {
  try {
    require.resolve("ws");
  } catch (e) {
    execFileSync("bash", ["-lc", "npm install --no-save ws@8"], { cwd: ROOT });
  }

  if (!deviceOnline(HOST.serial)) {
    throw new Error("host offline: " + HOST.serial);
  }
  const PEERS = PEER_CANDIDATES.filter((d) => {
    const ok = deviceOnline(d.serial);
    if (!ok) console.log("PEER offline (skip):", d.serial);
    return ok;
  });
  if (!PEERS.length) throw new Error("no peers online");
  const all = [HOST, ...PEERS];
  console.log("CDN sample:", SAMPLE);
  console.log(
    "SKIP play:",
    [...SKIP].map((s) => s + " [" + deviceName(s) + "]").join(", ")
  );
  for (const d of all) {
    d.name = deviceName(d.serial) || d.serial;
    console.log((d.role === "host" ? "HOST" : "PEER") + ":", d.serial, "→", d.name);
  }

  if (wantInstall) {
    const apk = path.join(
      ROOT,
      "android/clevertree-app/build/outputs/apk/debug/clevertree-app-debug.apk"
    );
    for (const d of all) {
      console.log("install", d.name);
      adb(d.serial, "install", "-r", apk);
    }
  }

  for (const d of all) {
    try {
      adb(d.serial, "shell", "am", "force-stop", PKG);
    } catch (e) {}
    adb(d.serial, "shell", "am", "start", "-n", ACTIVITY);
  }
  for (const s of SKIP) {
    try {
      adb(s, "shell", "am", "force-stop", PKG);
    } catch (e) {}
  }
  await sleep(6000);

  for (const d of all) await bootDevice(d);

  console.log("Host: play CDN + advertise…");
  /* Kick async so CDP doesn't sit on long play() */
  await cdp(
    HOST.wsUrl,
    `(function(){
      var W=window.ClevertreeWatchTogether, MC=window.ClevertreeMediaController;
      window.__cdn={stage:'kick'};
      if (W.stopHost) W.stopHost(true);
      MC.play(${JSON.stringify(SAMPLE)}, {kind:'video', loop:true}).then(function(play){
        window.__cdn.play=play;
        try{ if(MC.resume) MC.resume(); }catch(e){}
        try{ var el=MC.getElement&&MC.getElement(); if(el){ el.loop=true; if(el.paused) el.play(); } }catch(e2){}
        var started=W.startFromMedia({title:${JSON.stringify(TITLE)}, src:${JSON.stringify(SAMPLE)}, nick:'philips'});
        window.__cdn.started=started;
        window.__cdn.stage='started';
      }).catch(function(err){ window.__cdn.stage='err'; window.__cdn.err=String(err&&err.message||err); });
      return {ok:true};
    })()`,
    12000
  );

  let hostReady = false;
  for (let i = 0; i < 40; i++) {
    await sleep(1000);
    const prog = await cdp(HOST.wsUrl, `(function(){return window.__cdn||null;})()`, 10000);
    const snap = await cdp(HOST.wsUrl, snapExpr(), 10000);
    const m = snap && snap.media;
    console.log(
      "host[" + i + "]",
      JSON.stringify(prog),
      "t=" + (m && m.currentTime),
      "rs=" + (m && m.readyState),
      "playing=" + (m && m.playing)
    );
    if (
      prog &&
      prog.stage === "started" &&
      m &&
      m.readyState >= 2 &&
      (m.currentTime > 0.05 || m.playing)
    ) {
      hostReady = true;
      break;
    }
    if (prog && prog.stage === "err") throw new Error("host play failed: " + prog.err);
  }
  if (!hostReady) throw new Error("host never reached readyState>=2 on CDN sample");

  for (const d of PEERS) {
    console.log("\n--- join", d.name, "---");
    let remote = null;
    for (let i = 0; i < 25; i++) {
      const snap = await cdp(d.wsUrl, snapExpr(), 12000);
      const remotes = (snap && snap.remotes) || [];
      console.log(d.name + " remotes[" + i + "]=", remotes.length, remotes[0] && remotes[0].title);
      if (remotes.length) {
        remote = remotes[0];
        break;
      }
      await sleep(1000);
    }
    if (!remote) throw new Error(d.name + " did not see CDN cast");

    await cdp(
      d.wsUrl,
      `(function(){
        var W=window.ClevertreeWatchTogether;
        var rem = W.latestRemote ? W.latestRemote() : (W.listRemotes()||[])[0];
        window.__join={stage:'kick', title: rem&&rem.title};
        W.join(rem).then(function(j){
          window.__join.result=j;
          window.__join.stage = (j&&j.ok!==false) ? 'ok' : 'fail';
        }).catch(function(err){ window.__join.stage='err'; window.__join.err=String(err); });
        return window.__join;
      })()`,
      12000
    );

    let peerReady = false;
    for (let i = 0; i < 40; i++) {
      await sleep(1000);
      const j = await cdp(d.wsUrl, `(function(){return window.__join||null;})()`, 10000);
      const snap = await cdp(d.wsUrl, snapExpr(), 10000);
      const m = snap && snap.media;
      console.log(
        d.name + "[" + i + "]",
        "join=" + JSON.stringify(j && { stage: j.stage, err: j.err, ok: j.result && j.result.ok }),
        "t=" + (m && m.currentTime),
        "rs=" + (m && m.readyState),
        "playing=" + (m && m.playing)
      );
      if (
        j &&
        j.stage === "ok" &&
        m &&
        m.readyState >= 2 &&
        m.url &&
        /flower\.(webm|mp4)|samplelib|test-videos|Big_Buck|mp4|webm/i.test(m.url)
      ) {
        peerReady = true;
        break;
      }
      if (j && (j.stage === "fail" || j.stage === "err") && i > 8) break;
    }
    if (!peerReady) throw new Error(d.name + " CDN join not ready");
  }

  console.log("\nHost seek → ~1s + control (keep looping)…");
  await cdp(
    HOST.wsUrl,
    `(function(){
      var MC=window.ClevertreeMediaController, W=window.ClevertreeWatchTogether;
      var el=MC.getElement&&MC.getElement();
      if(el){ el.loop=true; el.currentTime=1; el.play(); }
      if(W&&W.sendControl) W.sendControl('seek');
      return {t: el&&el.currentTime, loop: el&&el.loop};
    })()`,
    12000
  );

  await sleep(2500);

  console.log("\nHost enterFullscreen + advertise…");
  const hostFs = await cdp(
    HOST.wsUrl,
    `(function(){
      var MC=window.ClevertreeMediaController, W=window.ClevertreeWatchTogether;
      try{ var el=MC.getElement&&MC.getElement(); if(el){ el.loop=true; if(el.paused) el.play(); } }catch(e){}
      var entered = MC.enterFullscreen ? MC.enterFullscreen() : null;
      if (W && W.sendControl) W.sendControl('fullscreen');
      return {entered:entered, fs: !!(MC.isFullscreen&&MC.isFullscreen()), hosting: !!(W&&W.isHosting&&W.isHosting())};
    })()`,
    12000
  );
  console.log("host FS cmd:", hostFs);
  await sleep(4000);

  console.log("\n======== FINAL (CDN + remote FS; left playing) ========");
  let okCount = 0;
  let fsOk = 0;
  for (const d of all) {
    const snap = await cdp(d.wsUrl, snapExpr(), 12000);
    const m = snap.media || {};
    const ok = m.readyState >= 2 && m.currentTime != null;
    if (ok) okCount++;
    const fs = !!(snap._fs || (snap.media && snap.media.fullscreen));
    if (fs) fsOk++;
    console.log(
      d.name + " (" + d.serial + "): ok=" + ok +
        " fs=" + fs +
        " t=" + m.currentTime +
        " rs=" + m.readyState +
        " playing=" + m.playing +
        " paused=" + m.paused +
        " url=" + String(m.url || "").slice(0, 70)
    );
  }
  console.log("Skipped play: 10.0.0.50 [" + deviceName("10.0.0.50:5555") + "] (APK updated only)");
  if (okCount < all.length) {
    console.error("FAIL: only", okCount, "/", all.length, "devices ready on CDN");
    process.exit(1);
  }
  if (fsOk < all.length) {
    console.error("FAIL: only", fsOk, "/", all.length, "devices in fullscreen (remoteFullscreen=enter)");
    process.exit(1);
  }
  console.log("PASS: CDN watch-together + remote FS on", okCount, "devices");
})().catch((e) => {
  console.error("FAIL:", e && e.stack ? e.stack : e);
  process.exit(1);
});

#!/usr/bin/env node
/**
 * Fleet gate: native libVLC + Fit + sidecar Spu on Philips host + HD/Fire peers.
 * Alena devices are never played (install-only outside this script).
 *
 *   node scripts/smoke_native_subs_fleet.js
 *   node scripts/smoke_native_subs_fleet.js --install
 */
"use strict";

const { execFileSync } = require("child_process");
const http = require("http");
const path = require("path");

const ROOT = path.join(__dirname, "..");
const PKG = "chat.clevertree";
const ACTIVITY = "chat.clevertree/.app.MainActivity";
const SMB =
  process.env.CLEVERTREE_DK_SMB ||
  "smb://10.0.0.109/Public/Videos/General Movies/Batman Movies/Batman The Dark Knight (2008) [1080p]/Batman.The.Dark.Knight.2008.1080p.BluRay.x264.YIFY.mp4";
const TITLE = "The Dark Knight 1080p";

const HOST = { serial: "10.0.0.228:5555", name: "Philips", port: 9360 };
const PEERS = [
  { serial: "10.0.0.160:5555", name: "LivingRoom HD", port: 9361 },
  { serial: "10.0.0.104:5555", name: "Fire", port: 9362 },
];
const SKEW_MS = 12000;
const PLAY_WAIT_MS = 90000;

const args = process.argv.slice(2);
const wantInstall = args.includes("--install");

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

function cdpEvaluateOnce(wsUrl, expression, timeoutMs) {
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
    }, timeoutMs || 25000);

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
      const result = msg.result && msg.result.result;
      p.resolve(result && result.value);
    });
    ws.on("error", (err) => {
      clearTimeout(timer);
      reject(err);
    });
  });
}

async function cdpEvaluate(wsUrl, expression, timeoutMs) {
  let last;
  for (let i = 0; i < 5; i++) {
    try {
      return await cdpEvaluateOnce(wsUrl, expression, timeoutMs);
    } catch (e) {
      last = e;
      const msg = String((e && e.message) || e);
      if (!/context was destroyed|CDP timeout|ECONNREFUSED|socket|hang up/i.test(msg)) {
        throw e;
      }
      await sleep(1000);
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
  for (let i = 0; i < 20; i++) {
    try {
      pages = await httpGetJson("http://127.0.0.1:" + localPort + "/json");
      if (Array.isArray(pages) && pages.length) break;
    } catch (e) {}
    await sleep(500);
  }
  if (!pages.length) throw new Error("no CDP pages on " + serial);
  const page =
    pages.find((p) => /clevertree|file:|assets/i.test(p.url || "")) || pages[0];
  return { wsUrl: page.webSocketDebuggerUrl, page, pid, serial, port: localPort };
}

async function reattach(dev) {
  return attachWebView(dev.serial, dev.port);
}

function launch(serial) {
  try {
    adb(serial, "shell", "am", "force-stop", PKG);
  } catch (e) {}
  adb(
    serial,
    "shell",
    "am",
    "start",
    "-n",
    ACTIVITY,
    "-a",
    "android.intent.action.MAIN"
  );
}

function nativeStateExpr() {
  return `(function(){
    var ar=window.AndroidRoom;
    var raw=ar&&ar.playerGetState?ar.playerGetState():'{}';
    var st={};
    try{st=typeof raw==='string'?JSON.parse(raw||'{}'):(raw||{});}catch(e){}
    var mc=window.ClevertreeMediaController;
    var m=mc&&mc.getState?mc.getState():{};
    var scale=ar&&ar.playerGetScale?String(ar.playerGetScale()||''): (st.scale||'');
    return {
      active:!!st.active, playing:!!st.playing, ready:!!st.ready,
      positionMs:Number(st.positionMs)||0, durationMs:Number(st.durationMs)||0,
      scale:scale||st.scale||'', spuTrack:st.spuTrack, spuCount:Number(st.spuCount)||0,
      error:st.error||'', backend:m.backend||'', mcPlaying:!!m.playing, mcActive:!!m.active
    };
  })()`;
}

async function waitNativePlaying(cdp, label, timeoutMs) {
  const t0 = Date.now();
  let last = null;
  let pos0 = null;
  while (Date.now() - t0 < timeoutMs) {
    try {
      last = await cdpEvaluate(cdp.wsUrl, nativeStateExpr(), 15000);
      if (last && last.playing && last.active) {
        if (pos0 == null) pos0 = last.positionMs;
        if (last.positionMs > pos0 + 400 || last.positionMs > 1500) {
          return last;
        }
      }
    } catch (e) {
      last = { error: String((e && e.message) || e) };
    }
    await sleep(1500);
  }
  throw new Error(
    label + " native play timeout: " + JSON.stringify(last)
  );
}

async function main() {
  console.log("SMB:", SMB);
  if (wantInstall) {
    console.log("Building APK…");
    sh("./android/gradlew -p android :clevertree-app:assembleDebug");
    const apk =
      "android/clevertree-app/build/outputs/apk/debug/clevertree-app-debug.apk";
    for (const d of [HOST, ...PEERS]) {
      console.log("Install", d.name, d.serial);
      console.log(sh("adb -s " + d.serial + " install -r -t " + apk).trim());
    }
  }

  for (const d of [HOST, ...PEERS]) {
    console.log("Launch", d.name);
    launch(d.serial);
  }
  await sleep(8000);

  let hostCdp = await attachWebView(HOST.serial, HOST.port);
  console.log("Host page:", hostCdp.page.url);

  const boot = await cdpEvaluate(
    hostCdp.wsUrl,
    `(async function(){
      var mc=window.ClevertreeMediaController;
      var wt=window.ClevertreeWatchTogether;
      if(mc&&mc.writePlayerBackend) mc.writePlayerBackend('native');
      if(mc&&mc.writeVideoScale) mc.writeVideoScale('fit');
      if(wt&&wt.writePrefs) wt.writePrefs({lanBroadcast:true,notify:true,autoConnect:false});
      return {
        backend: mc&&mc.readPlayerBackend?mc.readPlayerBackend():'',
        scale: mc&&mc.readVideoScale?mc.readVideoScale():'',
        nativeReady: !!(mc&&mc.nativePlayerReady&&mc.nativePlayerReady()),
        wt: !!wt
      };
    })()`,
    20000
  );
  console.log("Host boot:", boot);
  if (!boot || !boot.nativeReady) throw new Error("host native not ready");

  for (const peer of PEERS) {
    const cdp = await attachWebView(peer.serial, peer.port);
    const pb = await cdpEvaluate(
      cdp.wsUrl,
      `(function(){
        var mc=window.ClevertreeMediaController;
        var wt=window.ClevertreeWatchTogether;
        if(mc&&mc.writePlayerBackend) mc.writePlayerBackend('native');
        if(mc&&mc.writeVideoScale) mc.writeVideoScale('fit');
        if(wt&&wt.writePrefs) wt.writePrefs({lanBroadcast:true,notify:true,autoConnect:false});
        return {
          backend: mc&&mc.readPlayerBackend?mc.readPlayerBackend():'',
          nativeReady: !!(mc&&mc.nativePlayerReady&&mc.nativePlayerReady())
        };
      })()`
    );
    console.log("Peer boot", peer.name, pb);
    peer.cdp = cdp;
  }

  console.log("Host resolve+play…");
  const start = await cdpEvaluate(
    hostCdp.wsUrl,
    `(async function(){
      var NL=window.ClevertreeNetworkLibrary;
      var mc=window.ClevertreeMediaController;
      if(!NL||!mc) return {ok:false,error:'missing_api'};
      var resolved=await NL.resolvePlayUrl({
        src:${JSON.stringify(SMB)},
        title:${JSON.stringify(TITLE)},
        network:{kind:'smb',locator:${JSON.stringify(SMB)}}
      });
      window.__dk={resolved:resolved};
      if(!resolved||!resolved.ok) return {ok:false,stage:'resolve',resolved:resolved};
      var play=await NL.playAndMaybeCast({
        src:resolved.src,
        nativeSrc:resolved.nativeSrc||resolved.locator||'',
        locator:resolved.locator||${JSON.stringify(SMB)},
        srtSrc:resolved.srtSrc||'',
        srtNativeSrc:resolved.srtNativeSrc||'',
        srtSrcs:resolved.srtSrcs||[],
        srtNativeSrcs:resolved.srtNativeSrcs||[],
        title:${JSON.stringify(TITLE)},
        network:{kind:'smb',locator:${JSON.stringify(SMB)}}
      });
      window.__dk.play=play;
      return {
        ok:true,
        srtNativeSrc:resolved.srtNativeSrc||'',
        srtNativeSrcs:resolved.srtNativeSrcs||[],
        srtSrcs:resolved.srtSrcs||[],
        play:play
      };
    })()`,
    60000
  );
  console.log("Host start:", JSON.stringify(start, null, 2));
  if (!start || !start.ok) throw new Error("host start failed");
  if (!(start.srtNativeSrc || (start.srtNativeSrcs && start.srtNativeSrcs.length))) {
    throw new Error("expected sidecar srt on 1080p title");
  }

  /* Cinema may sleep WebView — re-attach DevTools before polling. */
  await sleep(3000);
  hostCdp = await reattach(HOST);
  let hostState = await waitNativePlaying(hostCdp, "host", PLAY_WAIT_MS);
  console.log("Host playing:", hostState);
  if (String(hostState.scale || "").toLowerCase() !== "fit") {
    throw new Error("host scale not fit: " + hostState.scale);
  }
  if (!(hostState.spuCount >= 1) && !(Number(hostState.spuTrack) >= 0)) {
    /* Allow brief demux lag — cycle once then recheck. */
    await cdpEvaluate(
      hostCdp.wsUrl,
      `(function(){
        var ar=window.AndroidRoom;
        return ar&&ar.playerCycleSpu?ar.playerCycleSpu():'{}';
      })()`
    );
    await sleep(1500);
    hostCdp = await reattach(HOST);
    hostState = await cdpEvaluate(hostCdp.wsUrl, nativeStateExpr());
    console.log("Host after Spu cycle:", hostState);
  }
  if (!(hostState.spuCount >= 1)) {
    throw new Error("host spuCount < 1: " + JSON.stringify(hostState));
  }

  /* Cycle Fit↔Fill once, back to Fit (await apply between cycles). */
  const scaleA = await cdpEvaluate(
    hostCdp.wsUrl,
    `(function(){ return window.AndroidRoom.playerCycleScale(); })()`
  );
  await sleep(600);
  const scaleB = await cdpEvaluate(
    hostCdp.wsUrl,
    `(function(){ return window.AndroidRoom.playerCycleScale(); })()`
  );
  await sleep(600);
  hostCdp = await reattach(HOST);
  hostState = await cdpEvaluate(hostCdp.wsUrl, nativeStateExpr());
  console.log("Host after scale cycle:", { scaleA, scaleB, hostState });
  if (String(hostState.scale || "").toLowerCase() !== "fit") {
    throw new Error("host scale not restored to fit");
  }

  /* Spu cycle Off then back On (leave subs enabled for peers). */
  const spuOff = await cdpEvaluate(
    hostCdp.wsUrl,
    `(function(){ return window.AndroidRoom.playerCycleSpu(); })()`
  );
  await sleep(400);
  let spuOn = null;
  for (let i = 0; i < 4; i++) {
    spuOn = await cdpEvaluate(
      hostCdp.wsUrl,
      `(function(){ return window.AndroidRoom.playerCycleSpu(); })()`
    );
    await sleep(300);
    let parsed = {};
    try {
      parsed = typeof spuOn === "string" ? JSON.parse(spuOn || "{}") : spuOn || {};
    } catch (e) {}
    if (parsed && parsed.spuTrack >= 0) break;
  }
  await sleep(400);
  hostCdp = await reattach(HOST);
  hostState = await cdpEvaluate(hostCdp.wsUrl, nativeStateExpr());
  console.log("Host Spu cycle:", { spuOff, spuOn, hostState });
  if (!(hostState.spuCount >= 1)) {
    throw new Error("host lost Spu tracks after cycle");
  }
  if (!(Number(hostState.spuTrack) >= 0)) {
    throw new Error("host Spu left Off after cycle");
  }

  const hostCast = await cdpEvaluate(
    hostCdp.wsUrl,
    `(function(){
      var wt=window.ClevertreeWatchTogether;
      var mc=window.ClevertreeMediaController;
      return {
        hosting: !!(wt&&wt.isHosting&&wt.isHosting()),
        session: wt&&wt.getSession?wt.getSession():null,
        mc: mc&&mc.getState?mc.getState():null
      };
    })()`
  );
  console.log("Host cast:", hostCast);
  if (!hostCast || !hostCast.hosting) {
    throw new Error("host watch-together session missing: " + JSON.stringify(hostCast));
  }

  for (const peer of PEERS) {
    console.log("Join", peer.name);
    peer.cdp = await reattach(peer);
    const join = await cdpEvaluate(
      peer.cdp.wsUrl,
      `(async function(){
        var wt=window.ClevertreeWatchTogether;
        var mc=window.ClevertreeMediaController;
        if(mc&&mc.writePlayerBackend) mc.writePlayerBackend('native');
        if(!wt) return {ok:false,error:'no_wt'};
        var remotes=[];
        var t0=Date.now();
        while(Date.now()-t0<45000){
          remotes=wt.listRemotes?wt.listRemotes():[];
          if(remotes&&remotes.length) break;
          await new Promise(function(r){setTimeout(r,800);});
        }
        if(!remotes.length) return {ok:false,error:'no_remotes'};
        var res=await wt.join(remotes[0]);
        return {ok:!!(res&&res.ok!==false), remotes:remotes.length, res:res};
      })()`,
      70000
    );
    console.log("Join result", peer.name, join);
    if (!join || !join.ok) throw new Error(peer.name + " join failed: " + JSON.stringify(join));

    await sleep(4000);
    peer.cdp = await reattach(peer);
    const st = await waitNativePlaying(peer.cdp, peer.name, PLAY_WAIT_MS);
    console.log(peer.name, "playing:", st);
    const skew = Math.abs((st.positionMs || 0) - (hostState.positionMs || 0));
    if (skew > SKEW_MS) {
      /* Refresh host pos for fair skew. */
      hostCdp = await reattach(HOST);
      hostState = await cdpEvaluate(hostCdp.wsUrl, nativeStateExpr());
      const skew2 = Math.abs((st.positionMs || 0) - (hostState.positionMs || 0));
      if (skew2 > SKEW_MS) {
        throw new Error(
          peer.name + " skew " + skew2 + "ms vs host " + hostState.positionMs
        );
      }
    }
    if (String(st.scale || "").toLowerCase() && String(st.scale).toLowerCase() !== "fit") {
      console.warn("WARN", peer.name, "scale", st.scale);
    }
  }

  console.log("PASS fleet native 1080p + sidecar Spu on Philips + HD + Fire");
}

main().catch((e) => {
  console.error("FAIL", e && e.stack ? e.stack : e);
  process.exit(1);
});

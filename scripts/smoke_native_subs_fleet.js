#!/usr/bin/env node
/**
 * Fleet gate: native libVLC + Fit + sidecar Spu on Philips host + LivingRoom HD / Fire.
 * SMB Dark Knight cast must use true RTP delivery (not URL fallback).
 * Never use Alena/Donalyn bedroom TV (10.0.0.50) — play or install.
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
/** Never touch Alena's bedroom TV. */
const SKIP_SERIALS = new Set(["10.0.0.50:5555"]);
const PEER_CANDIDATES = [
  { serial: "10.0.0.160:5555", name: "LivingRoom HD", port: 9361 },
  { serial: "10.0.0.104:5555", name: "Fire", port: 9362 },
  /* Last resort when Fire offline — tablet only, never bedroom */
  { serial: "10.0.0.144:5555", name: "Tablet", port: 9363 },
];
const SKEW_MS = 12000;
const PLAY_WAIT_MS = 90000;

const args = process.argv.slice(2);
const wantInstall = args.includes("--install");

function onlineSerials() {
  try {
    const out = execFileSync("adb", ["devices"], { encoding: "utf8" });
    const set = new Set();
    for (const line of out.split(/\n/)) {
      const m = /^(\S+)\s+device\b/.exec(line);
      if (m) set.add(m[1]);
    }
    return set;
  } catch (e) {
    return new Set();
  }
}

function assertNotBedroom(serial, label) {
  if (SKIP_SERIALS.has(String(serial || ""))) {
    throw new Error(
      "refusing " + label + " on Alena bedroom TV (" + serial + ") — use Fire / LivingRoom HD"
    );
  }
}

function selectPeers() {
  const online = onlineSerials();
  /* Full fleet gate: LivingRoom HD + Fire required. Never bedroom / no tablet substitute. */
  const lr = PEER_CANDIDATES.find((p) => p.name === "LivingRoom HD");
  const fire = PEER_CANDIDATES.find((p) => p.name === "Fire");
  const missing = [];
  if (!lr || !online.has(lr.serial)) missing.push("LivingRoom HD");
  if (!fire || !online.has(fire.serial)) missing.push("Fire");
  if (missing.length) {
    throw new Error(
      "full fleet required (Philips + LivingRoom HD + Fire); missing " +
        missing.join(", ") +
        ". adb devices: " +
        [...online].join(", ")
    );
  }
  return [lr, fire];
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

function wake(serial) {
  try {
    adb(serial, "shell", "input", "keyevent", "KEYCODE_WAKEUP");
  } catch (e) {}
  /* Defeat screensaver / dream so VLCVideoLayout can measure.
     Do NOT press HOME — that backgrounds Clevertree (Projectivy steals focus). */
  try {
    adb(
      serial,
      "shell",
      "settings",
      "put",
      "secure",
      "screensaver_enabled",
      "0"
    );
  } catch (e3) {}
  try {
    adb(serial, "shell", "svc", "power", "stayon", "true");
  } catch (e4) {}
}

function launch(serial) {
  wake(serial);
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
    "android.intent.action.MAIN",
    "-f",
    "0x20000000"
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
    var rtpOn=false;
    try{ if(ar&&ar.playerRtpBroadcasting) rtpOn=!!ar.playerRtpBroadcasting(); }catch(e2){}
    return {
      active:!!st.active, playing:!!st.playing, ready:!!st.ready,
      url:st.url||m.url||'',
      positionMs:Number(st.positionMs)||0, durationMs:Number(st.durationMs)||0,
      scale:scale||st.scale||'', spuTrack:st.spuTrack, spuCount:Number(st.spuCount)||0,
      error:st.error||'', backend:m.backend||'', mcPlaying:!!m.playing, mcActive:!!m.active,
      rtpBroadcast:!!st.rtpBroadcast, rtpBroadcasting:rtpOn
    };
  })()`;
}

async function waitNativePlaying(cdp, label, timeoutMs, opts) {
  const allowLiveZero =
    opts && opts.allowLiveZero === true; /* RTP tune-in may keep positionMs≈0 */
  const t0 = Date.now();
  let last = null;
  let pos0 = null;
  let playingSince = null;
  while (Date.now() - t0 < timeoutMs) {
    try {
      last = await cdpEvaluate(cdp.wsUrl, nativeStateExpr(), 15000);
      if (last && last.playing && last.active) {
        if (pos0 == null) pos0 = last.positionMs;
        if (last.positionMs > pos0 + 400 || last.positionMs > 1500) {
          return last;
        }
        if (allowLiveZero && last.ready) {
          if (playingSince == null) playingSince = Date.now();
          /* Stable playing for ~3s counts as tuned in. */
          if (Date.now() - playingSince >= 3000) return last;
        } else {
          playingSince = null;
        }
      } else {
        playingSince = null;
      }
    } catch (e) {
      last = { error: String((e && e.message) || e) };
      playingSince = null;
    }
    await sleep(1500);
  }
  throw new Error(
    label + " native play timeout: " + JSON.stringify(last)
  );
}

async function main() {
  console.log("SMB:", SMB);
  console.log("SKIP bedroom:", [...SKIP_SERIALS].join(", "));
  assertNotBedroom(HOST.serial, "host");
  if (!onlineSerials().has(HOST.serial)) {
    throw new Error("host offline: " + HOST.serial);
  }
  const PEERS = selectPeers();
  for (const p of PEERS) assertNotBedroom(p.serial, "peer " + p.name);
  console.log(
    "Peers:",
    PEERS.map((p) => p.name + "@" + p.serial).join(", ")
  );
  if (wantInstall) {
    console.log("Building APK…");
    sh("./android/gradlew -p android :clevertree-app:assembleDebug");
    const apk =
      "android/clevertree-app/build/outputs/apk/debug/clevertree-app-debug.apk";
    for (const d of [HOST, ...PEERS]) {
      assertNotBedroom(d.serial, "install " + d.name);
      console.log("Install", d.name, d.serial);
      console.log(sh("adb -s " + d.serial + " install -r -t " + apk).trim());
    }
  }

  for (const d of [HOST, ...PEERS]) {
    assertNotBedroom(d.serial, "launch " + d.name);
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
  wake(HOST.serial);
  for (const peer of PEERS) wake(peer.serial);
  await sleep(1500);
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
      var ar=window.AndroidRoom;
      var sess=wt&&wt.getHostSession?wt.getHostSession():null;
      var rtpState='{}';
      var rtpOn=false;
      try{
        if(ar&&typeof ar.playerRtpBroadcasting==='function') rtpOn=!!ar.playerRtpBroadcasting();
      }catch(e){}
      return {
        hosting: !!(wt&&wt.isHosting&&wt.isHosting()),
        session: sess,
        delivery: sess&&sess.delivery||null,
        rtp: sess&&sess.stream&&sess.stream.rtp||(sess&&sess.src)||null,
        rtpBroadcasting: rtpOn,
        mc: mc&&mc.getState?mc.getState():null
      };
    })()`
  );
  console.log("Host cast:", JSON.stringify(hostCast, null, 2));
  if (!hostCast || !hostCast.hosting) {
    throw new Error("host watch-together session missing: " + JSON.stringify(hostCast));
  }
  if (hostCast.delivery !== "rtp") {
    throw new Error(
      "expected true RTP delivery for SMB Dark Knight, got: " +
        JSON.stringify({
          delivery: hostCast.delivery,
          session: hostCast.session,
          rtpBroadcasting: hostCast.rtpBroadcasting,
        })
    );
  }
  if (!hostCast.rtp || !/^rtp:\/\//i.test(String(hostCast.rtp))) {
    throw new Error("host RTP stream missing: " + JSON.stringify(hostCast));
  }
  console.log("PASS host delivery=rtp", hostCast.rtp);

  /* Host cinema stays on file/proxy (no self-join); must still be playing + broadcasting. */
  await sleep(2500); /* host display delay ~2s */
  hostCdp = await reattach(HOST);
  const hostPic = await cdpEvaluate(
    hostCdp.wsUrl,
    `(function(){
      var ar=window.AndroidRoom;
      var raw='{}';
      try{ if(ar&&ar.playerGetState) raw=ar.playerGetState(); }catch(e){}
      var native=typeof raw==='string'?JSON.parse(raw||'{}'):raw||{};
      var mc=window.ClevertreeMediaController;
      return {
        url: native.url||(mc&&mc.getState&&mc.getState().url)||'',
        playing: !!native.playing,
        active: !!native.active,
        rtpBroadcast: !!native.rtpBroadcast,
        rtpBroadcasting: !!(ar&&ar.playerRtpBroadcasting&&ar.playerRtpBroadcasting())
      };
    })()`
  );
  console.log("Host cinema (file/proxy, not rtp self-join):", hostPic);
  if (!hostPic || /^rtp:\/\//i.test(String(hostPic.url || ""))) {
    throw new Error(
      "host cinema stuck on rtp:// (hairpin) — expected file/proxy: " +
        JSON.stringify(hostPic)
    );
  }
  if (!hostPic.rtpBroadcast && !hostPic.rtpBroadcasting) {
    throw new Error("host not RTP broadcasting: " + JSON.stringify(hostPic));
  }
  if (!hostPic.playing) {
    throw new Error("host cinema not playing after cast/delay: " + JSON.stringify(hostPic));
  }
  console.log("PASS host cinema on file/proxy while broadcasting");

  /* Seek re-applies ~2s host display delay — host must recover playing on file. */
  const seekTo = Math.max(60000, (Number(hostPic.positionMs) || 0) + 30000);
  console.log("Host seek while broadcasting →", seekTo);
  await cdpEvaluate(
    hostCdp.wsUrl,
    `(function(){
      var ar=window.AndroidRoom;
      if(ar&&ar.playerSeek) ar.playerSeek(${seekTo});
      return true;
    })()`
  );
  await sleep(2500);
  hostCdp = await reattach(HOST);
  const hostAfterSeek = await cdpEvaluate(hostCdp.wsUrl, nativeStateExpr());
  console.log("Host after seek+delay:", hostAfterSeek);
  if (!hostAfterSeek || /^rtp:\/\//i.test(String(hostAfterSeek.url || ""))) {
    throw new Error("host on rtp:// after seek: " + JSON.stringify(hostAfterSeek));
  }
  if (!hostAfterSeek.playing) {
    throw new Error("host not playing after seek+delay: " + JSON.stringify(hostAfterSeek));
  }
  if (!hostAfterSeek.rtpBroadcast && !hostAfterSeek.rtpBroadcasting) {
    throw new Error("host lost broadcast after seek: " + JSON.stringify(hostAfterSeek));
  }
  console.log("PASS host seek+display-delay while broadcasting");

  for (const peer of PEERS) {
    console.log("Join", peer.name, "(RTP tune-in)");
    wake(peer.serial);
    await sleep(1000);
    peer.cdp = await reattach(peer);
    const join = await cdpEvaluate(
      peer.cdp.wsUrl,
      `(async function(){
        var wt=window.ClevertreeWatchTogether;
        var mc=window.ClevertreeMediaController;
        if(mc&&mc.writePlayerBackend) mc.writePlayerBackend('native');
        if(!wt) return {ok:false,error:'no_wt'};
        try{
          /* MulticastLock for Wi-Fi RTP receive (same lock as watch control plane). */
          if(window.AndroidRoom&&AndroidRoom.lanStart) AndroidRoom.lanStart();
        }catch(eLan){}
        var remotes=[];
        var t0=Date.now();
        while(Date.now()-t0<60000){
          remotes=wt.listRemotes?wt.listRemotes():[];
          if(remotes&&remotes.length){
            var hit=remotes.find(function(r){return r.delivery==='rtp';})||remotes[0];
            if(hit) { remotes=[hit].concat(remotes.filter(function(r){return r!==hit;})); break; }
          }
          await new Promise(function(r){setTimeout(r,800);});
        }
        if(!remotes.length) return {ok:false,error:'no_remotes'};
        var sess=remotes[0];
        if(sess.delivery!=='rtp'){
          return {ok:false,error:'remote_not_rtp',delivery:sess.delivery,sess:sess};
        }
        var rtp=(sess.stream&&sess.stream.rtp)||sess.src||'';
        if(!/^rtp:\\/\\//i.test(String(rtp))){
          return {ok:false,error:'remote_rtp_url_missing',rtp:rtp,sess:sess};
        }
        var res=await wt.join(sess);
        var st=mc&&mc.getState?mc.getState():null;
        return {
          ok:!!(res&&res.ok!==false),
          remotes:remotes.length,
          delivery:sess.delivery,
          rtp:rtp,
          playUrl:st&&st.url||null,
          res:res
        };
      })()`,
      120000
    );
    console.log("Join result", peer.name, join);
    if (!join || !join.ok) throw new Error(peer.name + " join failed: " + JSON.stringify(join));
    if (join.delivery !== "rtp") {
      throw new Error(peer.name + " joined non-RTP remote: " + JSON.stringify(join));
    }
    if (join.playUrl && !/^rtp:\/\//i.test(String(join.playUrl))) {
      console.warn(
        "WARN",
        peer.name,
        "play URL not rtp:// (may still be buffering):",
        join.playUrl
      );
    }

    await sleep(4000);
    peer.cdp = await reattach(peer);
    const st = await waitNativePlaying(peer.cdp, peer.name, PLAY_WAIT_MS, {
      allowLiveZero: true,
    });
    console.log(peer.name, "playing:", st);
    /* RTP is live-edge — skip file-position skew; require playing on rtp URL. */
    if (!st.playing || !st.active) {
      throw new Error(peer.name + " not playing after RTP join");
    }
    if (!st.url || !/^rtp:\/\//i.test(String(st.url))) {
      throw new Error(
        peer.name + " not on rtp:// after join: " + JSON.stringify(st)
      );
    }
    if (String(st.scale || "").toLowerCase() && String(st.scale).toLowerCase() !== "fit") {
      console.warn("WARN", peer.name, "scale", st.scale);
    }
  }

  /* Stability window: all three must still be healthy after a few seconds. */
  console.log("Stability check (5s)…");
  await sleep(5000);
  hostCdp = await reattach(HOST);
  const hostAfter = await cdpEvaluate(hostCdp.wsUrl, nativeStateExpr());
  console.log("Host after peers:", JSON.stringify(hostAfter));
  if (!hostAfter || /^rtp:\/\//i.test(String(hostAfter.url || ""))) {
    throw new Error(
      "host cinema on rtp:// after peers (expected file/proxy): " +
        JSON.stringify(hostAfter)
    );
  }
  if (!hostAfter.rtpBroadcast && !hostAfter.rtpBroadcasting) {
    throw new Error("host stopped broadcasting after peers: " + JSON.stringify(hostAfter));
  }
  if (!hostAfter.playing) {
    throw new Error("host cinema not playing after peers: " + JSON.stringify(hostAfter));
  }

  for (const peer of PEERS) {
    peer.cdp = await reattach(peer);
    const st = await cdpEvaluate(peer.cdp.wsUrl, nativeStateExpr());
    console.log("Stable", peer.name, st);
    if (!st || !st.playing || !st.active) {
      throw new Error(peer.name + " dropped during stability: " + JSON.stringify(st));
    }
    if (!st.url || !/^rtp:\/\//i.test(String(st.url))) {
      throw new Error(peer.name + " left rtp:// during stability: " + JSON.stringify(st));
    }
  }

  console.log(
    "PASS fleet Dark Knight RTP on",
    HOST.name,
    "+",
    PEERS.map((p) => p.name).join(" + "),
    "(one multicast; host file/proxy; 5s stable; bedroom skipped)"
  );
}

main().catch((e) => {
  console.error("FAIL", e && e.stack ? e.stack : e);
  process.exit(1);
});

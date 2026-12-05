/**
 * Clevertree Watch Together (LAN group-watch).
 *
 * Delivery by source (host auto-picks; peers follow):
 *   smb/dlna/lan → rtp channel (libVLC remux multicast)
 *   https/bunny/cdn → url sync (each peer fetches origin)
 *   youtube → not cast (local playlist/preview only)
 *
 * Prefs clevertree.cast.v1:
 *   { lanBroadcast, notify, autoConnect, remoteFullscreen,
 *     youtubePlayer: "external"|"webview",
 *     receiverModeOnStartup }
 *
 * Receiver Mode: explicit display state. RTP presence autoplay only while on.
 * Transport: AndroidRoom.lan* UDP multicast; BroadcastChannel for tab tests.
 * Media RTP presence: AndroidRoom.rtpPresence* on 239.255.77.89:5010.
 */
(function (root, factory) {
  var api = factory(root);
  root.ClevertreeWatchTogether = api;
  if (typeof module === "object" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : typeof self !== "undefined" ? self : this, function (root) {
  "use strict";

  var PREFS_KEY = "clevertree.cast.v1";
  var STALE_MS = 45000; /* prune remotes with no start/control */
  var CONTROL_SYNC_SKEW_MS = 400; /* immediate master control / start */
  var LAG_CLAMP_MS = 2000;
  var SEEK_DEBOUNCE_MS = 150;
  var LAG_EWMA_ALPHA = 0.3;
  var SYNC_RTT_CLAMP_MS = 2000;
  var SYNC_READY_WAIT_MS = 3000;
  var SYNC_REQ_TIMEOUT_MS = 3000;
  var BC_NAME = "clevertree.watch.lan.v1";
  /** Media RTP group — distinct from control multicast 239.255.77.88:38472 */
  var RTP_GROUP = "239.255.77.89";
  var RTP_PORT = 5010;
  var RTP_URL = "rtp://" + RTP_GROUP + ":" + RTP_PORT;

  var FS_MODES = { enter: "enter", mirror: "mirror", off: "off" };
  var FS_MODE_ORDER = ["enter", "mirror", "off"];
  var YT_MODES = { external: "external", webview: "webview" };
  var YT_MODE_ORDER = ["external", "webview"];
  var DELIVERY = { url: "url", rtp: "rtp" };

  var defaults = {
    lanBroadcast: true,
    notify: true,
    autoConnect: false,
    remoteFullscreen: "enter",
    youtubePlayer: "external",
    receiverModeOnStartup: false,
  };

  /** Synthetic followingId while cinema is open from RTP presence (no cast_id yet). */
  var RTP_PRESENCE_FOLLOW_ID = "rtp-presence";

  var hostSession = null;
  var remoteSessions = {}; // id → session
  var lagEwma = {}; // cast_id → ms
  var pruneTimer = null;
  var mediaUnsub = null;
  var followingId = null;
  var receiverMode = false;
  var rtpPresenceLive = false;
  var deviceId = null;
  var stripEl = null;
  var bc = null;
  var listening = false;
  var lastNotifiedId = "";
  var boundMediaEl = null;
  var seekDebounceTimer = null;
  var onSeekedBound = null;
  var onRateChangeBound = null;
  var onFsChangeBound = null;
  var lastHostFsSent = null;
  /** Pending peer Sync: { req_id, cast_id, sent_at_ms, timer } */
  var pendingSync = null;
  var syncStatus = ""; /* Syncing… | Synced | Sync failed | "" */

  function normalizeFsMode(v) {
    var s = String(v || "").toLowerCase();
    if (s === FS_MODES.mirror || s === FS_MODES.off) return s;
    return FS_MODES.enter;
  }

  function normalizeYoutubePlayer(v) {
    var s = String(v || "").toLowerCase();
    if (s === YT_MODES.webview) return YT_MODES.webview;
    return YT_MODES.external;
  }

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function isYoutubeUrl(url) {
    var s = String(url || "");
    if (!s) return false;
    if (/^vnd\.youtube:/i.test(s)) return true;
    try {
      var u = new URL(s, "https://example.invalid");
      var h = (u.hostname || "").replace(/^www\./i, "").toLowerCase();
      if (h === "youtu.be" || h === "youtube.com" || h === "m.youtube.com") {
        return true;
      }
      if (h === "youtube-nocookie.com") return true;
    } catch (e) {
      return /youtube\.com|youtu\.be/i.test(s);
    }
    return false;
  }

  function youtubeVideoId(url) {
    var s = String(url || "").trim();
    var m = /^vnd\.youtube:([A-Za-z0-9_-]{6,})/i.exec(s);
    if (m) return m[1];
    try {
      var u = new URL(s, "https://youtube.com");
      if (/youtu\.be$/i.test(u.hostname.replace(/^www\./i, ""))) {
        return (u.pathname || "").replace(/^\//, "").split("/")[0] || "";
      }
      var v = u.searchParams.get("v");
      if (v) return v;
      var parts = (u.pathname || "").split("/").filter(Boolean);
      var ix = parts.indexOf("embed");
      if (ix >= 0 && parts[ix + 1]) return parts[ix + 1];
      ix = parts.indexOf("shorts");
      if (ix >= 0 && parts[ix + 1]) return parts[ix + 1];
    } catch (e) {}
    return "";
  }

  /** Auto delivery from source kind. YouTube must not cast. */
  function detectDelivery(network, src) {
    if (isYoutubeUrl(src) || (network && network.kind === "youtube")) {
      return null; /* not castable */
    }
    var kind = network && network.kind ? String(network.kind).toLowerCase() : "";
    if (kind === "smb" || kind === "dlna") return DELIVERY.rtp;
    var s = String(src || "");
    if (/^smb:\/\//i.test(s)) return DELIVERY.rtp;
    if (network && (network.locator || network.dlna_http)) {
      if (/^smb:\/\//i.test(String(network.locator || ""))) return DELIVERY.rtp;
      if (kind === "dlna" || network.dlna_http) return DELIVERY.rtp;
    }
    return DELIVERY.url;
  }

  function readPrefs() {
    try {
      var raw = localStorage.getItem(PREFS_KEY);
      if (!raw) return Object.assign({}, defaults);
      var o = JSON.parse(raw);
      return {
        lanBroadcast: o.lanBroadcast !== false,
        notify: o.notify !== false,
        autoConnect: !!o.autoConnect,
        remoteFullscreen: normalizeFsMode(o.remoteFullscreen),
        youtubePlayer: normalizeYoutubePlayer(o.youtubePlayer),
        receiverModeOnStartup: !!o.receiverModeOnStartup,
      };
    } catch (e) {
      return Object.assign({}, defaults);
    }
  }

  function writePrefs(patch) {
    var cur = readPrefs();
    if (patch && typeof patch === "object") {
      if ("lanBroadcast" in patch) cur.lanBroadcast = !!patch.lanBroadcast;
      if ("notify" in patch) cur.notify = !!patch.notify;
      if ("autoConnect" in patch) cur.autoConnect = !!patch.autoConnect;
      if ("remoteFullscreen" in patch) {
        cur.remoteFullscreen = normalizeFsMode(patch.remoteFullscreen);
      }
      if ("youtubePlayer" in patch) {
        cur.youtubePlayer = normalizeYoutubePlayer(patch.youtubePlayer);
      }
      if ("receiverModeOnStartup" in patch) {
        cur.receiverModeOnStartup = !!patch.receiverModeOnStartup;
      }
    }
    try {
      localStorage.setItem(PREFS_KEY, JSON.stringify(cur));
    } catch (e) {}
    applyListenState();
    renderStrip();
    return cur;
  }

  function isRtpBroadcastingLocally() {
    try {
      var ar = lanNative();
      if (ar && typeof ar.playerRtpBroadcasting === "function") {
        return !!ar.playerRtpBroadcasting();
      }
    } catch (e) {}
    return !!(hostSession && hostSession.delivery === DELIVERY.rtp);
  }

  function cinemaOnRtp() {
    try {
      var mc = root.ClevertreeMediaController;
      var st = mc && mc.getState && mc.getState();
      var url = (st && st.url) || "";
      return !!(st && st.active && /^rtp:\/\//i.test(url));
    } catch (e) {
      return false;
    }
  }

  function armRtpPresenceProbe() {
    if (!receiverMode || hostSession || isRtpBroadcastingLocally()) {
      disarmRtpPresenceProbe();
      return;
    }
    try {
      var ar = lanNative();
      if (ar && typeof ar.rtpPresenceStart === "function") {
        ar.rtpPresenceStart();
      }
    } catch (e) {}
  }

  function disarmRtpPresenceProbe() {
    try {
      var ar = lanNative();
      if (ar && typeof ar.rtpPresenceStop === "function") {
        ar.rtpPresenceStop();
      }
    } catch (e) {}
    rtpPresenceLive = false;
  }

  function stopCinemaKeepReceiver() {
    try {
      var mc = root.ClevertreeMediaController;
      if (mc) {
        if (typeof mc.stop === "function") mc.stop();
        if (typeof mc.exitFullscreen === "function") mc.exitFullscreen();
      }
    } catch (e) {}
    if (
      followingId === RTP_PRESENCE_FOLLOW_ID ||
      (followingId &&
        remoteSessions[followingId] &&
        remoteSessions[followingId].delivery === DELIVERY.rtp)
    ) {
      followingId = null;
    }
    if (pendingSync) clearPendingSync("");
    renderStrip();
  }

  function enterReceiverMode() {
    if (receiverMode) {
      armRtpPresenceProbe();
      renderStrip();
      return { ok: true, already: true };
    }
    if (hostSession) {
      return { ok: false, error: "hosting" };
    }
    receiverMode = true;
    ensureBc();
    applyListenState();
    armRtpPresenceProbe();
    renderStrip();
    return { ok: true };
  }

  function exitReceiverMode() {
    receiverMode = false;
    disarmRtpPresenceProbe();
    followingId = null;
    if (pendingSync) clearPendingSync("");
    try {
      var mc = root.ClevertreeMediaController;
      if (mc) {
        if (typeof mc.stop === "function") mc.stop();
        if (typeof mc.exitFullscreen === "function") mc.exitFullscreen();
      }
    } catch (e) {}
    renderStrip();
    return { ok: true };
  }

  function isReceiverMode() {
    return !!receiverMode;
  }

  /** Pick best remote RTP session for banner title (optional). */
  function latestRtpRemote() {
    var list = listRemotes().filter(function (s) {
      return s && s.delivery === DELIVERY.rtp;
    });
    return list.length ? list[0] : null;
  }

  function playRtpFromPresence() {
    if (!receiverMode || hostSession || isRtpBroadcastingLocally()) return;
    if (cinemaOnRtp()) return;
    var mc = root.ClevertreeMediaController;
    if (!mc || typeof mc.play !== "function") return;
    var remote = latestRtpRemote();
    var rtpUrl =
      (remote && remote.stream && remote.stream.rtp) ||
      (remote && remote.src && /^rtp:\/\//i.test(String(remote.src))
        ? String(remote.src)
        : "") ||
      RTP_URL;
    if (remote) {
      followingId = remote.cast_id;
      remote.localSrc = rtpUrl;
    } else {
      followingId = RTP_PRESENCE_FOLLOW_ID;
    }
    var wantFs = readPrefs().remoteFullscreen !== FS_MODES.off;
    mc.play(rtpUrl, {
      kind: "video",
      owner: null,
      presentation: "cinema",
      fullscreen: wantFs,
      nativeSrc: rtpUrl,
    })
      .then(function () {
        try {
          if (mc.resume) mc.resume();
        } catch (e) {}
        try {
          if (wantFs && readPrefs().remoteFullscreen === FS_MODES.enter) {
            applyRemoteFullscreen(true);
          }
        } catch (eFs) {}
        renderStrip();
      })
      .catch(function () {
        if (followingId === RTP_PRESENCE_FOLLOW_ID) followingId = null;
        renderStrip();
      });
  }

  /** Native / bridge: { live: boolean } when media multicast has packets. */
  function onRtpPresence(ev) {
    ev = ev || {};
    var live = !!ev.live;
    rtpPresenceLive = live;
    if (!receiverMode || hostSession || isRtpBroadcastingLocally()) {
      renderStrip();
      return;
    }
    if (live) {
      playRtpFromPresence();
    } else if (cinemaOnRtp()) {
      stopCinemaKeepReceiver();
    } else {
      renderStrip();
    }
  }

  function getDeviceId() {
    if (deviceId) return deviceId;
    try {
      deviceId = localStorage.getItem("clevertree.cast.device.v1");
      if (!deviceId) {
        deviceId =
          "d-" +
          Math.random().toString(36).slice(2, 10) +
          Date.now().toString(36).slice(-4);
        localStorage.setItem("clevertree.cast.device.v1", deviceId);
      }
    } catch (e) {
      deviceId = "d-tmp-" + Math.random().toString(36).slice(2, 8);
    }
    return deviceId;
  }

  function nickHint() {
    try {
      var n = localStorage.getItem("clevertree.room.nick.v1");
      if (n) return String(n).trim();
    } catch (e) {}
    return "guest";
  }

  function lanNative() {
    try {
      return root.AndroidRoom && typeof root.AndroidRoom.lanSend === "function"
        ? root.AndroidRoom
        : null;
    } catch (e) {
      return null;
    }
  }

  function lanAvailable() {
    var n = lanNative();
    if (n && typeof n.lanAvailable === "function") {
      try {
        return !!n.lanAvailable();
      } catch (e) {
        return true;
      }
    }
    return !!n;
  }

  function sendRaw(obj) {
    var json = JSON.stringify(obj);
    var n = lanNative();
    if (n) {
      try {
        n.lanSend(json);
      } catch (e) {}
    }
    try {
      if (
        root.webkit &&
        root.webkit.messageHandlers &&
        root.webkit.messageHandlers.clevertreeLan
      ) {
        root.webkit.messageHandlers.clevertreeLan.postMessage({ op: "send", json: json });
      }
    } catch (eIos) {}
    if (bc) {
      try {
        bc.postMessage(obj);
      } catch (e2) {}
    }
  }

  function ensureBc() {
    if (bc || typeof root.BroadcastChannel !== "function") return;
    try {
      bc = new root.BroadcastChannel(BC_NAME);
      bc.onmessage = function (ev) {
        if (ev && ev.data) onLanPayload(ev.data);
      };
    } catch (e) {}
  }

  function applyListenState() {
    var prefs = readPrefs();
    var n = lanNative();
    if (prefs.lanBroadcast) {
      ensureBc();
      if (n && typeof n.lanStart === "function") {
        try {
          n.lanStart();
        } catch (e) {}
      }
      try {
        if (
          root.webkit &&
          root.webkit.messageHandlers &&
          root.webkit.messageHandlers.clevertreeLan
        ) {
          root.webkit.messageHandlers.clevertreeLan.postMessage({ op: "start" });
        }
      } catch (eIosLan) {}
      listening = true;
      if (!pruneTimer) {
        pruneTimer = setInterval(pruneRemotes, 4000);
      }
    } else {
      listening = false;
      if (n && typeof n.lanStop === "function") {
        try {
          n.lanStop();
        } catch (e2) {}
      }
      try {
        if (
          root.webkit &&
          root.webkit.messageHandlers &&
          root.webkit.messageHandlers.clevertreeLan
        ) {
          root.webkit.messageHandlers.clevertreeLan.postMessage({ op: "stop" });
        }
      } catch (eIosLan2) {}
      if (pruneTimer) {
        clearInterval(pruneTimer);
        pruneTimer = null;
      }
      remoteSessions = {};
      renderStrip();
    }
  }

  /** Called from Android bridge: AndroidRoom → ClevertreeWatchTogether.onLanMessage(json) */
  function onLanMessage(json) {
    try {
      var obj = typeof json === "string" ? JSON.parse(json) : json;
      onLanPayload(obj);
    } catch (e) {}
  }

  function hardStopFollow(castId) {
    var wasFollowing =
      followingId &&
      (!castId ||
        followingId === castId ||
        followingId === RTP_PRESENCE_FOLLOW_ID);
    if (wasFollowing) {
      followingId = null;
      try {
        var mc = root.ClevertreeMediaController;
        if (mc) {
          if (typeof mc.stop === "function") mc.stop();
          if (typeof mc.exitFullscreen === "function") mc.exitFullscreen();
        }
      } catch (e) {}
    }
    if (castId && remoteSessions[castId]) {
      delete remoteSessions[castId];
      delete lagEwma[castId];
    }
    if (pendingSync && (!castId || pendingSync.cast_id === castId)) {
      clearPendingSync("stopped");
    }
    /* Stay in Receiver Mode — probe keeps waiting for the next broadcast. */
    if (receiverMode) armRtpPresenceProbe();
    renderStrip();
  }

  function clearPendingSync(status) {
    if (pendingSync && pendingSync.timer) {
      try {
        clearTimeout(pendingSync.timer);
      } catch (e) {}
    }
    pendingSync = null;
    if (status != null) syncStatus = String(status || "");
    renderStrip();
  }

  function onLanPayload(obj) {
    if (!obj || obj.v !== 1 || obj.type !== "watch") return;
    if (obj.device_id && obj.device_id === getDeviceId()) return;
    if (!readPrefs().lanBroadcast) return;

    /* Drop legacy heartbeat — event-only sync. */
    if (obj.op === "heartbeat") return;

    if (obj.op === "sync_req") {
      handleSyncReq(obj);
      return;
    }
    if (obj.op === "sync_res") {
      handleSyncRes(obj);
      return;
    }

    if (obj.op === "stop") {
      hardStopFollow(obj.cast_id ? String(obj.cast_id) : "");
      return;
    }

    if (
      obj.op !== "start" &&
      obj.op !== "control" &&
      obj.op !== "state" /* legacy pause/play */
    ) {
      return;
    }
    var netIn = obj.network || null;
    var srcIn = obj.src != null ? String(obj.src) : "";
    /* Require cast_id and either a shareable src or a network locator. */
    if (
      !obj.cast_id ||
      (!srcIn &&
        !(netIn && (netIn.locator || netIn.dlna_http)))
    ) {
      return;
    }

    var prev = remoteSessions[obj.cast_id];
    var localSrc = prev && prev.localSrc;
    var fsFlag =
      typeof obj.fullscreen === "boolean"
        ? obj.fullscreen
        : obj.reason === "fullscreen"
          ? true
          : obj.reason === "fullscreen_exit"
            ? false
            : prev && typeof prev.fullscreen === "boolean"
              ? prev.fullscreen
              : false;
    var deliveryIn =
      obj.delivery === DELIVERY.rtp || obj.delivery === DELIVERY.url
        ? String(obj.delivery)
        : detectDelivery(netIn, srcIn) || DELIVERY.url;
    var streamIn =
      obj.stream && typeof obj.stream === "object" ? obj.stream : null;
    if (netIn && netIn.kind === "youtube") {
      /* YouTube is never a watch-together cast. */
      return;
    }
    var sess = {
      cast_id: String(obj.cast_id),
      device_id: String(obj.device_id || ""),
      nick: String(obj.nick || "guest"),
      title: String(obj.title || ""),
      src: srcIn || peerSafeSrc("", netIn),
      position_ms: Number(obj.position_ms) || 0,
      paused: !!obj.paused,
      started_at: obj.started_at || new Date().toISOString(),
      updated_at: Date.now(),
      network: netIn || (prev && prev.network) || null,
      sent_at_ms: Number(obj.sent_at_ms) || Date.now(),
      rate: Number(obj.rate) > 0 ? Number(obj.rate) : 1,
      reason: obj.reason ? String(obj.reason) : "",
      last_op: String(obj.op),
      localSrc: localSrc,
      fullscreen: !!fsFlag,
      delivery: deliveryIn,
      stream: streamIn,
    };
    remoteSessions[obj.cast_id] = sess;
    updateLagEwma(sess);

    if (!prev && readPrefs().notify) {
      notifyNew(sess);
    }

    if (
      !prev &&
      readPrefs().autoConnect &&
      !hostSession &&
      followingId !== sess.cast_id
    ) {
      join(sess);
    } else if (followingId === sess.cast_id) {
      /* Event-only: follow on start/control/state (not heartbeat).
         RTP + Receiver Mode: stream is truth — skip pause/seek control. */
      if (!(receiverMode && sess.delivery === DELIVERY.rtp)) {
        applyFollow(sess);
      }
      if (!(receiverMode && sess.delivery === DELIVERY.rtp)) {
        reconcileFullscreen(sess);
      }
    } else if (
      receiverMode &&
      !hostSession &&
      sess.delivery === DELIVERY.rtp &&
      followingId === RTP_PRESENCE_FOLLOW_ID
    ) {
      /* Promote synthetic presence follow to real cast_id for banner. */
      followingId = sess.cast_id;
      sess.localSrc = sess.localSrc || RTP_URL;
    }

    renderStrip();
  }

  function handleSyncReq(obj) {
    if (!hostSession || !obj || !obj.cast_id) return;
    if (String(obj.cast_id) !== String(hostSession.cast_id)) return;
    var mc = root.ClevertreeMediaController;
    var st = mc && mc.getState && mc.getState();
    var hostReady = !!(st && (st.playing || st.active));
    sendRaw({
      v: 1,
      type: "watch",
      op: "sync_res",
      cast_id: hostSession.cast_id,
      device_id: getDeviceId(),
      req_id: String(obj.req_id || ""),
      position_ms: mediaPositionMs(),
      paused: mediaPaused(),
      rate: mediaRate(),
      sent_at_ms: Date.now(),
      host_ready: hostReady,
    });
  }

  function handleSyncRes(obj) {
    if (!pendingSync || !obj) return;
    if (String(obj.req_id || "") !== String(pendingSync.req_id)) return;
    if (followingId && String(obj.cast_id || "") !== String(followingId)) {
      clearPendingSync("Sync failed");
      return;
    }
    var reqSent = pendingSync.sent_at_ms;
    clearPendingSync("");
    syncStatus = "Syncing…";
    renderStrip();
    applySyncRes(obj, reqSent);
  }

  function markSynced() {
    syncStatus = "Synced";
    renderStrip();
    setTimeout(function () {
      if (syncStatus === "Synced") {
        syncStatus = "";
        renderStrip();
      }
    }, 2500);
  }

  /** RTP Sync = retune live edge (re-open rtp URL). URL Sync = compensated seek. */
  function applySyncRes(obj, reqSentAt) {
    var mc = root.ClevertreeMediaController;
    if (!mc) {
      syncStatus = "Sync failed";
      renderStrip();
      return;
    }
    var fol = followingId && remoteSessions[followingId];
    var rtpUrl =
      (fol && fol.stream && fol.stream.rtp) ||
      (fol && fol.delivery === DELIVERY.rtp && fol.src) ||
      (obj && obj.stream && obj.stream.rtp) ||
      "";
    if (
      (fol && fol.delivery === DELIVERY.rtp && rtpUrl) ||
      followingId === RTP_PRESENCE_FOLLOW_ID
    ) {
      var tuneUrl = rtpUrl || RTP_URL;
      mc.play(String(tuneUrl), {
        kind: "video",
        presentation: "cinema",
        fullscreen: true,
        nativeSrc: String(tuneUrl),
      }).then(function () {
        /* RTP + Receiver Mode: stream is truth — do not apply host pause. */
        if (mc.resume) mc.resume();
        markSynced();
      });
      return;
    }

    var rtt = Math.max(0, Date.now() - (Number(reqSentAt) || Date.now()));
    if (rtt > SYNC_RTT_CLAMP_MS) rtt = SYNC_RTT_CLAMP_MS;
    var rate = Number(obj.rate) > 0 ? Number(obj.rate) : 1;
    var pos = Number(obj.position_ms) || 0;
    var paused = !!obj.paused;
    var oneWay = rtt / 2;

    function finishSeek(loadLagMs) {
      var lead = paused ? 0 : (oneWay + (Number(loadLagMs) || 0)) * rate;
      var targetMs = Math.max(0, Math.floor(pos + lead));
      try {
        if (mc.seek) mc.seek(targetMs);
      } catch (e) {}
      try {
        var st = mc.getState && mc.getState();
        if (paused && st && st.playing) mc.pause();
        else if (!paused && st && !st.playing && mc.resume) mc.resume();
      } catch (e2) {}
      markSynced();
    }

    var el = mc.getElement && mc.getElement();
    var st0 = mc.getState && mc.getState();
    var nativeReady =
      st0 && st0.backend === "native" && (st0.playing || st0.active);
    var readyNow = nativeReady || (el && el.readyState >= 2);
    if (readyNow) {
      finishSeek(0);
      return;
    }
    var t0 = Date.now();
    waitForMediaReady(mc, st0 && st0.url, SYNC_READY_WAIT_MS).then(function (ready) {
      var loadLag = Math.max(0, Date.now() - t0);
      if (!(ready && ready.ok)) loadLag = Math.min(loadLag, SYNC_READY_WAIT_MS);
      finishSeek(loadLag);
    });
  }

  function requestSync() {
    if (!followingId || hostSession) return { ok: false, error: "not_following" };
    if (pendingSync) return { ok: false, error: "in_flight" };
    var sess = remoteSessions[followingId];
    if (!sess) return { ok: false, error: "no_session" };
    var reqId =
      "s-" +
      getDeviceId().slice(-6) +
      "-" +
      Date.now().toString(36);
    var sentAt = Date.now();
    pendingSync = {
      req_id: reqId,
      cast_id: followingId,
      sent_at_ms: sentAt,
      timer: setTimeout(function () {
        if (pendingSync && pendingSync.req_id === reqId) {
          clearPendingSync("Sync failed");
        }
      }, SYNC_REQ_TIMEOUT_MS),
    };
    syncStatus = "Syncing…";
    sendRaw({
      v: 1,
      type: "watch",
      op: "sync_req",
      cast_id: followingId,
      device_id: getDeviceId(),
      req_id: reqId,
      sent_at_ms: sentAt,
    });
    renderStrip();
    return { ok: true, req_id: reqId };
  }

  function updateLagEwma(sess) {
    if (!sess || !sess.sent_at_ms) return;
    var sample = Math.max(0, Date.now() - sess.sent_at_ms);
    if (sample > LAG_CLAMP_MS) sample = LAG_CLAMP_MS;
    var prevLag = lagEwma[sess.cast_id];
    if (prevLag == null || !isFinite(prevLag)) {
      lagEwma[sess.cast_id] = sample;
    } else {
      lagEwma[sess.cast_id] =
        LAG_EWMA_ALPHA * sample + (1 - LAG_EWMA_ALPHA) * prevLag;
    }
  }

  function lagMsFor(sess) {
    if (!sess) return 0;
    var id = sess.cast_id;
    if (lagEwma[id] != null && isFinite(lagEwma[id])) {
      return Math.min(LAG_CLAMP_MS, Math.max(0, lagEwma[id]));
    }
    if (!sess.sent_at_ms) return 0;
    return Math.min(LAG_CLAMP_MS, Math.max(0, Date.now() - sess.sent_at_ms));
  }

  /** Exported for tests: target playhead in ms after latency compensation. */
  function computeFollowTargetMs(sess) {
    if (!sess) return 0;
    var pos = Number(sess.position_ms) || 0;
    var rate = Number(sess.rate) > 0 ? Number(sess.rate) : 1;
    if (sess.paused) return pos;
    return pos + lagMsFor(sess) * rate;
  }

  function peerSafeSrc(localSrc, network) {
    try {
      var NL = root.ClevertreeNetworkLibrary;
      if (NL && typeof NL.shareableSrc === "function") {
        return NL.shareableSrc(network, localSrc) || String(localSrc || "");
      }
    } catch (e) {}
    if (network) {
      if (network.kind === "dlna" && network.dlna_http) return String(network.dlna_http);
      if (network.locator) return String(network.locator);
    }
    return String(localSrc || "");
  }

  function notifyPath(sess) {
    try {
      var NL = root.ClevertreeNetworkLibrary;
      if (NL && typeof NL.shortPathLabel === "function") {
        return NL.shortPathLabel(sess.network, sess.src) || "";
      }
    } catch (e) {}
    return peerSafeSrc(sess && sess.src, sess && sess.network) || "";
  }

  function notifyNew(sess) {
    if (lastNotifiedId === sess.cast_id) return;
    lastNotifiedId = sess.cast_id;
    try {
      if (root.AndroidRoom && typeof root.AndroidRoom.notifyMessage === "function") {
        var path = notifyPath(sess);
        var body =
          (sess.title || "a video") +
          (path ? " · " + path : "") +
          " — Watch together";
        root.AndroidRoom.notifyMessage("watch", sess.nick, body);
      }
    } catch (e) {}
  }

  function pruneRemotes() {
    var now = Date.now();
    var changed = false;
    Object.keys(remoteSessions).forEach(function (id) {
      if (now - (remoteSessions[id].updated_at || 0) > STALE_MS) {
        delete remoteSessions[id];
        delete lagEwma[id];
        if (followingId === id) followingId = null;
        changed = true;
      }
    });
    if (changed) renderStrip();
  }

  function mediaPositionMs() {
    try {
      var mc = root.ClevertreeMediaController;
      if (mc && typeof mc.getPositionMs === "function") {
        return Math.max(0, Math.floor(mc.getPositionMs() || 0));
      }
      var el = mc && mc.getElement && mc.getElement();
      if (el && isFinite(el.currentTime)) return Math.floor(el.currentTime * 1000);
    } catch (e) {}
    return 0;
  }

  function mediaPaused() {
    try {
      var st = root.ClevertreeMediaController && root.ClevertreeMediaController.getState();
      return !(st && st.playing);
    } catch (e) {
      return true;
    }
  }

  function mediaRate() {
    try {
      var mc = root.ClevertreeMediaController;
      var el = mc && mc.getElement && mc.getElement();
      var r = el && el.playbackRate;
      return r > 0 ? Number(r) : 1;
    } catch (e) {
      return 1;
    }
  }

  function mediaFullscreen() {
    try {
      var mc = root.ClevertreeMediaController;
      if (mc && typeof mc.isFullscreen === "function") return !!mc.isFullscreen();
      var el = mc && mc.getElement && mc.getElement();
      if (!el) return false;
      if (typeof document !== "undefined" && document.fullscreenElement === el) return true;
      if (el.classList && el.classList.contains("ct-media-fs")) return true;
    } catch (e) {}
    return false;
  }

  function buildHostPayload(op, reason) {
    if (!hostSession) return null;
    var delivery = hostSession.delivery || DELIVERY.url;
    var advertise =
      delivery === DELIVERY.rtp
        ? hostSession.stream && hostSession.stream.rtp
          ? hostSession.stream.rtp
          : RTP_URL
        : peerSafeSrc(
            hostSession.localSrc || hostSession.src,
            hostSession.network
          );
    var fs = mediaFullscreen();
    lastHostFsSent = fs;
    var payload = {
      v: 1,
      type: "watch",
      op: op || "control",
      cast_id: hostSession.cast_id,
      device_id: getDeviceId(),
      nick: hostSession.nick,
      title: hostSession.title,
      src: advertise || hostSession.src,
      position_ms: mediaPositionMs(),
      paused: mediaPaused(),
      sent_at_ms: Date.now(),
      rate: mediaRate(),
      reason: reason || "",
      started_at: hostSession.started_at,
      fullscreen: fs,
      delivery: delivery,
    };
    if (hostSession.network) payload.network = hostSession.network;
    if (hostSession.stream) payload.stream = hostSession.stream;
    return payload;
  }

  function maybeSendFullscreenControl() {
    if (!hostSession) return;
    var fs = mediaFullscreen();
    if (lastHostFsSent === fs) return;
    sendControl(fs ? "fullscreen" : "fullscreen_exit");
  }

  function localIsFullscreen() {
    return mediaFullscreen();
  }

  function applyRemoteFullscreen(wantEnter) {
    var mode = readPrefs().remoteFullscreen;
    if (mode === FS_MODES.off) return { ok: false, skipped: "off" };
    var mc = root.ClevertreeMediaController;
    if (!mc) return { ok: false, error: "no_mc" };
    var on = localIsFullscreen();
    if (wantEnter) {
      if (on) return { ok: true, already: true };
      if (typeof mc.enterFullscreen === "function") {
        mc.enterFullscreen();
        return { ok: true, action: "enter" };
      }
      if (typeof mc.fullscreen === "function" && !on) mc.fullscreen();
      return { ok: true, action: "enter" };
    }
    /* exit */
    if (mode !== FS_MODES.mirror) return { ok: false, skipped: "enter_keeps_fs" };
    if (!on) return { ok: true, already: true };
    if (typeof mc.exitFullscreen === "function") {
      mc.exitFullscreen();
      return { ok: true, action: "exit" };
    }
    if (typeof mc.fullscreen === "function") mc.fullscreen();
    return { ok: true, action: "exit" };
  }

  /**
   * Reconcile local FS to host flag (start/control).
   * enter/mirror: enter when host fullscreen true.
   * mirror only: exit when host fullscreen false.
   * off: no-op. Idempotent.
   */
  function reconcileFullscreen(sess) {
    if (!sess || followingId !== sess.cast_id) return { ok: false };
    var mode = readPrefs().remoteFullscreen;
    if (mode === FS_MODES.off) return { ok: false, skipped: "off" };
    var want = !!sess.fullscreen;
    if (want) return applyRemoteFullscreen(true);
    if (mode === FS_MODES.mirror) return applyRemoteFullscreen(false);
    return { ok: false, skipped: "enter_ignores_exit" };
  }

  function sendControl(reason) {
    if (!hostSession) return;
    var p = buildHostPayload("control", reason || "seek");
    if (p) sendRaw(p);
  }

  function unbindMediaElement() {
    if (boundMediaEl) {
      try {
        if (onSeekedBound) boundMediaEl.removeEventListener("seeked", onSeekedBound);
        if (onRateChangeBound) boundMediaEl.removeEventListener("ratechange", onRateChangeBound);
      } catch (e) {}
    }
    if (onFsChangeBound && typeof document !== "undefined") {
      try {
        document.removeEventListener("fullscreenchange", onFsChangeBound);
        document.removeEventListener("webkitfullscreenchange", onFsChangeBound);
      } catch (e2) {}
    }
    boundMediaEl = null;
    onSeekedBound = null;
    onRateChangeBound = null;
    onFsChangeBound = null;
    if (seekDebounceTimer) {
      clearTimeout(seekDebounceTimer);
      seekDebounceTimer = null;
    }
  }

  function bindMediaElement() {
    var mc = root.ClevertreeMediaController;
    var el = mc && mc.getElement && mc.getElement();
    if (!el || el === boundMediaEl) return;
    unbindMediaElement();
    boundMediaEl = el;
    onSeekedBound = function () {
      if (!hostSession) return;
      if (seekDebounceTimer) clearTimeout(seekDebounceTimer);
      seekDebounceTimer = setTimeout(function () {
        seekDebounceTimer = null;
        sendControl("seek");
      }, SEEK_DEBOUNCE_MS);
    };
    onRateChangeBound = function () {
      if (!hostSession) return;
      sendControl("rate");
    };
    onFsChangeBound = function () {
      if (!hostSession) return;
      maybeSendFullscreenControl();
    };
    try {
      el.addEventListener("seeked", onSeekedBound);
      el.addEventListener("ratechange", onRateChangeBound);
    } catch (e2) {}
    try {
      if (typeof document !== "undefined") {
        document.addEventListener("fullscreenchange", onFsChangeBound);
        document.addEventListener("webkitfullscreenchange", onFsChangeBound);
      }
    } catch (e3) {}
  }

  function wireHostMedia() {
    var mc = root.ClevertreeMediaController;
    bindMediaElement();
    lastHostFsSent = mediaFullscreen();
    if (mediaUnsub) {
      try {
        mediaUnsub();
      } catch (e) {}
      mediaUnsub = null;
    }
    if (mc && mc.subscribe) {
      mediaUnsub = mc.subscribe(function (ev) {
        if (!hostSession) return;
        if (ev && (ev.type === "play" || ev.type === "load")) {
          bindMediaElement();
        }
        if (ev && ev.type === "pause") {
          sendControl("pause");
        }
        if (ev && (ev.type === "play" || ev.type === "resume")) {
          sendControl("resume");
        }
        if (ev && ev.type === "fullscreen") {
          sendControl("fullscreen");
        }
        if (ev && ev.type === "fullscreen_exit") {
          sendControl("fullscreen_exit");
        }
        if (ev && ev.type === "seek") {
          sendControl("seek");
        }
        if (ev && ev.type === "stop") stopHost();
      });
    }
  }

  function startFromMedia(opts) {
    opts = opts || {};
    var mc = root.ClevertreeMediaController;
    var st = mc && mc.getState && mc.getState();
    var localUrl = (opts.src || (st && st.url) || "").trim();
    var network = opts.network || null;
    if (!localUrl && !(network && (network.locator || network.dlna_http))) {
      return { ok: false, error: "no_media" };
    }
    if (
      isYoutubeUrl(localUrl) ||
      (network && network.kind === "youtube")
    ) {
      return { ok: false, error: "youtube_no_cast" };
    }
    if (!readPrefs().lanBroadcast) return { ok: false, error: "lan_off" };

    var delivery = detectDelivery(network, localUrl) || DELIVERY.url;
    var stream = null;
    var advertise = peerSafeSrc(localUrl, network) || localUrl;

    stopHost(true);

    if (delivery === DELIVERY.rtp) {
      var rtpOk = false;
      try {
        var ar = root.AndroidRoom;
        if (ar && typeof ar.playerStartRtpBroadcast === "function") {
          var raw = ar.playerStartRtpBroadcast();
          var parsed = typeof raw === "string" ? JSON.parse(raw || "{}") : raw || {};
          rtpOk = !!(parsed && parsed.ok);
          if (parsed && parsed.rtp) {
            stream = { rtp: String(parsed.rtp) };
          }
        }
      } catch (eRtp) {}
      if (!rtpOk) {
        /* Fall back to URL sync if RTP sout unavailable. */
        delivery = DELIVERY.url;
        stream = null;
      } else {
        if (!stream) stream = { rtp: RTP_URL };
        advertise = stream.rtp;
        /* Host stays on file/proxy; sidecar alone feeds one multicast copy (no self-join). */
      }
    }

    hostSession = {
      cast_id: "c-" + getDeviceId() + "-" + Date.now().toString(36),
      nick: opts.nick || nickHint(),
      title: opts.title || "",
      src: advertise,
      localSrc: localUrl || advertise,
      network: network,
      delivery: delivery,
      stream: stream,
      started_at: new Date().toISOString(),
    };
    followingId = null;
    /* Hosting must not auto-tune own multicast. */
    if (receiverMode) {
      receiverMode = false;
    }
    disarmRtpPresenceProbe();
    ensureBc();
    applyListenState();
    sendRaw(buildHostPayload("start", "start"));
    wireHostMedia();
    renderStrip();
    syncWatchButtons();
    return { ok: true, session: hostSession, delivery: delivery };
  }

  function stopHost(silent) {
    if (hostSession && !silent) {
      sendRaw({
        v: 1,
        type: "watch",
        op: "stop",
        cast_id: hostSession.cast_id,
        device_id: getDeviceId(),
      });
    }
    try {
      var ar = root.AndroidRoom;
      if (ar && typeof ar.playerStopRtpBroadcast === "function") {
        ar.playerStopRtpBroadcast();
      }
    } catch (e) {}
    hostSession = null;
    unbindMediaElement();
    if (mediaUnsub) {
      try {
        mediaUnsub();
      } catch (e2) {}
      mediaUnsub = null;
    }
    if (!silent) {
      if (receiverMode) armRtpPresenceProbe();
      else if (readPrefs().receiverModeOnStartup) {
        enterReceiverMode();
      }
    } else {
      disarmRtpPresenceProbe();
    }
    renderStrip();
    syncWatchButtons();
  }

  function applyFollow(sess, playUrl) {
    var mc = root.ClevertreeMediaController;
    if (!mc || !sess) return;
    var el = mc.getElement && mc.getElement();
    var st = mc.getState && mc.getState();
    var expected = playUrl || sess.localSrc || sess.src;
    if (!st || st.url !== expected) return;

    /* RTP + Receiver Mode: ignore control actions — multicast is truth. */
    if (sess.delivery === DELIVERY.rtp) {
      if (receiverMode) return;
      /* Legacy (RM off): pause/resume only, no file seek. */
      if (sess.paused && st.playing) mc.pause();
      else if (!sess.paused && !st.playing) mc.resume();
      return;
    }

    /* Don't seek into an unbuffered element — causes long stalls on SMB/proxy. */
    if (el && el.readyState < 2) {
      var nativeOk =
        st.backend === "native" && (st.playing || st.active);
      if (!nativeOk) {
        if (sess.paused && st.playing) mc.pause();
        else if (!sess.paused && !st.playing) mc.resume();
        return;
      }
    }

    /* Event-only path: always control-class skew (start/control/state). */
    var threshold = CONTROL_SYNC_SKEW_MS;
    var targetMs = computeFollowTargetMs(sess);
    if (isFinite(targetMs)) {
      var curMs = mediaPositionMs();
      if (Math.abs(curMs - targetMs) > threshold) {
        try {
          if (mc.seek) mc.seek(Math.max(0, Math.floor(targetMs)));
          else if (el) el.currentTime = Math.max(0, targetMs / 1000);
        } catch (e) {}
      }
    }
    if (sess.paused && st.playing) mc.pause();
    else if (!sess.paused && !st.playing) mc.resume();
  }

  var RESOLVE_TIMEOUT_MS = 25000;
  var READY_WAIT_MS = 20000;

  function withTimeout(promise, ms, errorCode) {
    return new Promise(function (resolve) {
      var settled = false;
      var timer = setTimeout(function () {
        if (settled) return;
        settled = true;
        resolve({ ok: false, error: errorCode || "timeout" });
      }, ms);
      Promise.resolve(promise).then(
        function (v) {
          if (settled) return;
          settled = true;
          clearTimeout(timer);
          resolve(v);
        },
        function () {
          if (settled) return;
          settled = true;
          clearTimeout(timer);
          resolve({ ok: false, error: errorCode || "rejected" });
        }
      );
    });
  }

  /** Wait until media has buffered enough to seek/play, or timeout. */
  function waitForMediaReady(mc, expectedUrl, ms) {
    return new Promise(function (resolve) {
      var start = Date.now();
      function tick() {
        try {
          var el = mc && mc.getElement && mc.getElement();
          var st = mc && mc.getState && mc.getState();
          var urlOk = !expectedUrl || (st && st.url === expectedUrl);
          var nativeReady =
            st && st.backend === "native" && (st.playing || (st.positionMs != null && st.active));
          var rs = el && el.readyState;
          if (urlOk && (nativeReady || rs >= 2 || (st && st.backend === "external" && st.playing))) {
            resolve({
              ok: true,
              readyState: nativeReady ? 4 : rs || 0,
              currentTime: mc.getPositionMs
                ? (mc.getPositionMs() || 0) / 1000
                : (el && el.currentTime) || 0,
            });
            return;
          }
        } catch (e) {}
        if (Date.now() - start >= (ms || READY_WAIT_MS)) {
          resolve({ ok: false, error: "not_ready" });
          return;
        }
        setTimeout(tick, 250);
      }
      tick();
    });
  }

  function join(sess) {
    var hasNet =
      sess &&
      sess.network &&
      (sess.network.locator || sess.network.dlna_http);
    if (!sess || (!sess.src && !hasNet && !(sess.stream && sess.stream.rtp))) {
      return Promise.resolve({ ok: false });
    }
    if (sess.network && sess.network.kind === "youtube") {
      return Promise.resolve({ ok: false, error: "youtube_no_cast" });
    }
    enterReceiverMode();
    followingId = sess.cast_id;
    var mc = root.ClevertreeMediaController;
    if (!mc) return Promise.resolve({ ok: false, error: "no_mc" });

    var rtpUrl =
      (sess.stream && sess.stream.rtp) ||
      (sess.delivery === DELIVERY.rtp && sess.src && /^rtp:\/\//i.test(String(sess.src))
        ? String(sess.src)
        : "") ||
      (sess.delivery === DELIVERY.rtp ? RTP_URL : "");

    var resolveP;
    if (sess.delivery === DELIVERY.rtp && rtpUrl) {
      /* Tune into host RTP channel — skip per-peer SMB.
         Warm-start play; presence probe keeps cinema alive afterward. */
      resolveP = Promise.resolve({
        ok: true,
        src: rtpUrl,
        nativeSrc: rtpUrl,
        network: sess.network || null,
      });
    } else {
      resolveP = Promise.resolve({ ok: true, src: sess.src, network: sess.network });
      try {
        var NL = root.ClevertreeNetworkLibrary;
        var srcStr = sess.src ? String(sess.src) : "";
        var directHttp =
          srcStr &&
          !/^smb:\/\//i.test(srcStr) &&
          !(NL && NL.isLoopbackSrc && NL.isLoopbackSrc(srcStr));
        /* CDN / direct HTTP: skip native resolve (fast path). */
        if (directHttp && !hasNet) {
          resolveP = Promise.resolve({ ok: true, src: srcStr, network: sess.network || null });
        } else if (NL && typeof NL.resolvePlayUrl === "function") {
          resolveP = withTimeout(NL.resolvePlayUrl(sess), RESOLVE_TIMEOUT_MS, "resolve_timeout");
        } else if (
          NL &&
          NL.isLoopbackSrc &&
          NL.isLoopbackSrc(sess.src) &&
          !hasNet
        ) {
          resolveP = Promise.resolve({ ok: false, error: "foreign_loopback" });
        } else if (NL && NL.isLoopbackSrc && NL.isLoopbackSrc(sess.src) && hasNet) {
          resolveP = Promise.resolve({ ok: false, error: "need_native_network" });
        } else if (sess.src && /^smb:\/\//i.test(String(sess.src)) && !hasNet) {
          resolveP = Promise.resolve({ ok: false, error: "need_native_network" });
        }
      } catch (e) {}
    }

    return resolveP
      .then(function (resolved) {
        if (!resolved || !resolved.ok || !resolved.src) {
          return { ok: false, error: (resolved && resolved.error) || "unresolvable" };
        }
        sess.localSrc = resolved.src;
        return mc
          .play(resolved.src, {
            kind: "video",
            owner: null,
            container: null,
            presentation: "cinema",
            fullscreen: true,
            nativeSrc: resolved.nativeSrc || resolved.locator || resolved.src || "",
            locator: resolved.locator || (sess.network && sess.network.locator) || "",
            httpUrl: /^rtp:\/\//i.test(String(resolved.src)) ? "" : resolved.src,
            srtSrc: resolved.srtSrc || "",
            srtNativeSrc: resolved.srtNativeSrc || "",
            srtSrcs: Array.isArray(resolved.srtSrcs) ? resolved.srtSrcs : [],
            srtNativeSrcs: Array.isArray(resolved.srtNativeSrcs)
              ? resolved.srtNativeSrcs
              : [],
          })
          .then(function (res) {
            return waitForMediaReady(mc, resolved.src, READY_WAIT_MS).then(function (ready) {
              try {
                if (mc.resume) mc.resume();
              } catch (e) {}
              applyFollow(sess, resolved.src);
              setTimeout(function () {
                if (followingId === sess.cast_id) applyFollow(sess, resolved.src);
              }, 400);
              /* Default enter: always FS after ready so remotes visibly play.
                 Mirror: enter only if host is already fullscreen. */
              try {
                var mode = readPrefs().remoteFullscreen;
                if (mode === FS_MODES.enter) {
                  applyRemoteFullscreen(true);
                } else if (mode === FS_MODES.mirror && sess.fullscreen) {
                  applyRemoteFullscreen(true);
                } else {
                  reconcileFullscreen(sess);
                }
              } catch (eFs) {}
              renderStrip();
              var out = res || { ok: true };
              out.ready = ready;
              if (ready && !ready.ok) out.ok = false;
              if (ready && !ready.ok) out.error = ready.error || "not_ready";
              return out;
            });
          });
      })
      .catch(function () {
        return { ok: false, error: "play_failed" };
      });
  }

  function listRemotes() {
    return Object.keys(remoteSessions)
      .map(function (k) {
        return remoteSessions[k];
      })
      .sort(function (a, b) {
        return (b.updated_at || 0) - (a.updated_at || 0);
      });
  }

  function latestRemote() {
    var list = listRemotes();
    return list.length ? list[0] : null;
  }

  function getHostSession() {
    return hostSession;
  }

  function playbackSnapshot() {
    var mc = root.ClevertreeMediaController;
    var el = mc && mc.getElement && mc.getElement();
    var st = mc && mc.getState && mc.getState();
    var buf = 0;
    try {
      if (el && el.buffered && el.buffered.length) {
        buf = el.buffered.end(el.buffered.length - 1);
      }
    } catch (e) {}
    return {
      hosting: !!hostSession,
      followingId: followingId,
      receiverMode: !!receiverMode,
      rtpPresenceLive: !!rtpPresenceLive,
      prefs: readPrefs(),
      host: hostSession
        ? { cast_id: hostSession.cast_id, title: hostSession.title, src: hostSession.src }
        : null,
      remotes: listRemotes().map(function (r) {
        return {
          cast_id: r.cast_id,
          title: r.title,
          src: r.src,
          position_ms: r.position_ms,
          last_op: r.last_op,
          fullscreen: !!r.fullscreen,
        };
      }),
      media: {
        playing: !!(st && st.playing),
        needsPlay: !!(st && st.needsPlay),
        url: (st && st.url) || "",
        currentTime: el ? el.currentTime : null,
        paused: el ? !!el.paused : null,
        readyState: el ? el.readyState : null,
        networkState: el ? el.networkState : null,
        bufferedEnd: buf,
        fullscreen: localIsFullscreen(),
        error: st && st.error ? st.error : null,
      },
    };
  }

  function isHosting() {
    return !!hostSession;
  }

  function isFollowing() {
    return !!followingId;
  }

  function requestSyncSafe() {
    if (followingId === RTP_PRESENCE_FOLLOW_ID || cinemaOnRtp()) {
      var mc = root.ClevertreeMediaController;
      if (!mc) return { ok: false };
      syncStatus = "Syncing…";
      renderStrip();
      mc.play(RTP_URL, {
        kind: "video",
        presentation: "cinema",
        fullscreen: true,
        nativeSrc: RTP_URL,
      }).then(function () {
        if (mc.resume) mc.resume();
        markSynced();
      });
      return { ok: true, retune: true };
    }
    return requestSync();
  }

  /* -------------------- UI strip -------------------- */

  function ensureStripStyles() {
    if (typeof document === "undefined") return;
    if (document.getElementById("ct-watch-style")) return;
    var st = document.createElement("style");
    st.id = "ct-watch-style";
    st.textContent =
      ".ct-watch-strip{display:none;gap:8px;align-items:center;flex-wrap:wrap;padding:8px 12px;" +
      "margin:6px 8px;border:1px solid var(--line,#ccc);border-radius:8px;background:var(--card,#f6f6f6);" +
      "font:13px/1.35 system-ui,sans-serif}" +
      ".ct-watch-strip.is-on{display:flex}" +
      ".ct-watch-strip.is-receiver{border-color:var(--accent,#3a7);background:var(--card-raised,#eef6f2);" +
      "font-size:15px;padding:10px 14px;gap:10px}" +
      ".ct-watch-strip strong{font-weight:600}" +
      ".ct-watch-strip button{font:13px/1 system-ui,sans-serif;padding:6px 12px;cursor:pointer}" +
      ".ct-watch-strip button[data-role=\"ct-watch-exit-rm\"]{font-weight:600}" +
      ".ct-watch-host{opacity:.85}" +
      "ct-video .ct-btn[data-ct=\"watch\"]{font-size:12px}";
    document.head.appendChild(st);
  }

  function renderStrip() {
    if (!stripEl) return;
    var prefs = readPrefs();
    var remotes = listRemotes();
    var parts = [];
    if (hostSession) {
      var hostPath = notifyPath(hostSession);
      var deliv =
        hostSession.delivery === DELIVERY.rtp
          ? "RTP"
          : "URL";
      parts.push(
        '<span class="ct-watch-host">Broadcasting' +
          " [" +
          deliv +
          "]" +
          (hostSession.title ? ": <strong>" + esc(hostSession.title) + "</strong>" : "") +
          (hostPath ? " <code>" + esc(hostPath) + "</code>" : "") +
          '</span><button type="button" data-role="ct-watch-stop">Stop</button>'
      );
    }
    if (receiverMode && !hostSession) {
      var fol =
        followingId && followingId !== RTP_PRESENCE_FOLLOW_ID
          ? remoteSessions[followingId]
          : latestRtpRemote();
      var delivChip =
        fol && fol.delivery === DELIVERY.rtp
          ? "RTP"
          : fol && fol.delivery === DELIVERY.url
            ? "URL"
            : cinemaOnRtp() || rtpPresenceLive
              ? "RTP"
              : "—";
      var receiving = !!(followingId || cinemaOnRtp());
      var statusLabel = receiving ? "Receiving" : "Waiting for broadcast";
      parts.push(
        '<span class="ct-watch-receiver"><strong>' +
          esc(statusLabel) +
          "</strong> [" +
          delivChip +
          "]" +
          (fol && fol.nick ? " · " + esc(fol.nick) : "") +
          (fol && fol.title ? ": " + esc(fol.title) : "") +
          (syncStatus ? " · " + esc(syncStatus) : "") +
          "</span>" +
          (receiving && (delivChip === "RTP" || delivChip === "URL")
            ? '<button type="button" data-role="ct-watch-sync"' +
              (pendingSync ? " disabled" : "") +
              ">Sync</button>"
            : "") +
          '<button type="button" data-role="ct-watch-exit-rm">Exit receiver mode</button>'
      );
    } else if (followingId && !hostSession) {
      var folLegacy = remoteSessions[followingId];
      parts.push(
        '<span class="ct-watch-following">Following' +
          (folLegacy && folLegacy.nick
            ? " <strong>" + esc(folLegacy.nick) + "</strong>"
            : "") +
          (syncStatus ? " · " + esc(syncStatus) : "") +
          '</span><button type="button" data-role="ct-watch-sync"' +
          (pendingSync ? " disabled" : "") +
          ">Sync</button>"
      );
    }
    /* Notifications off → suppress remote noise; Join still available when notify on. */
    if (prefs.notify && !receiverMode) {
      remotes.forEach(function (s) {
        if (followingId === s.cast_id) return;
        var path = notifyPath(s);
        parts.push(
          '<span><strong>' +
            esc(s.nick) +
            "</strong> playing " +
            esc(s.title || "a video") +
            (path ? " <code>" + esc(path) + "</code>" : "") +
            '</span><button type="button" data-role="ct-watch-join" data-id="' +
            esc(s.cast_id) +
            '">Join</button>'
        );
      });
    } else if (prefs.notify && receiverMode && !followingId && !cinemaOnRtp()) {
      remotes.forEach(function (s) {
        if (s.delivery === DELIVERY.rtp) return; /* presence handles RTP */
        var path = notifyPath(s);
        parts.push(
          '<span><strong>' +
            esc(s.nick) +
            "</strong> playing " +
            esc(s.title || "a video") +
            (path ? " <code>" + esc(path) + "</code>" : "") +
            '</span><button type="button" data-role="ct-watch-join" data-id="' +
            esc(s.cast_id) +
            '">Join</button>'
        );
      });
    }
    if (!prefs.lanBroadcast) {
      parts.push("<span>LAN watch-together off (Settings)</span>");
    }
    stripEl.classList.toggle("is-on", parts.length > 0);
    stripEl.classList.toggle("is-receiver", !!(receiverMode && !hostSession));
    stripEl.innerHTML = parts.join("");
    var stop = stripEl.querySelector('[data-role="ct-watch-stop"]');
    if (stop) stop.onclick = function () {
      stopHost();
    };
    var syncBtn = stripEl.querySelector('[data-role="ct-watch-sync"]');
    if (syncBtn) {
      syncBtn.onclick = function () {
        requestSyncSafe();
      };
    }
    var exitRm = stripEl.querySelector('[data-role="ct-watch-exit-rm"]');
    if (exitRm) {
      exitRm.onclick = function () {
        exitReceiverMode();
      };
    }
    stripEl.querySelectorAll('[data-role="ct-watch-join"]').forEach(function (btn) {
      btn.onclick = function () {
        var id = btn.getAttribute("data-id");
        if (id && remoteSessions[id]) join(remoteSessions[id]);
      };
    });
  }

  function mountUi(roomRoot) {
    ensureStripStyles();
    applyListenState();
    if (!roomRoot || !roomRoot.querySelector) return;
    var host =
      roomRoot.querySelector('[data-role="ct-watch-strip"]') ||
      roomRoot.querySelector(".ai-panel") ||
      roomRoot.querySelector("[data-role=\"ai-body\"]") ||
      roomRoot;
    if (!stripEl) {
      stripEl = document.createElement("div");
      stripEl.className = "ct-watch-strip";
      stripEl.setAttribute("data-role", "ct-watch-strip");
      stripEl.setAttribute("aria-live", "polite");
    }
    if (!stripEl.parentNode) {
      var chrome = roomRoot.querySelector("[data-role=\"ai-head\"]") ||
        roomRoot.querySelector(".surface-label");
      if (chrome && chrome.parentNode) {
        chrome.parentNode.insertBefore(stripEl, chrome.nextSibling);
      } else if (host.firstChild) {
        host.insertBefore(stripEl, host.firstChild);
      } else {
        host.appendChild(stripEl);
      }
    }
    renderStrip();
  }

  function syncWatchButtons() {
    try {
      document.querySelectorAll('ct-video [data-ct="watch"]').forEach(function (btn) {
        btn.textContent = hostSession ? "Stop share" : "Watch together";
        btn.setAttribute("aria-pressed", hostSession ? "true" : "false");
      });
    } catch (e) {}
  }

  function bindVideoButton(ctVideoEl) {
    if (!ctVideoEl || !ctVideoEl.querySelector) return;
    var bar = ctVideoEl.querySelector(".ct-toolbar");
    if (!bar || bar.querySelector('[data-ct="watch"]')) return;
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ct-btn secondary";
    btn.setAttribute("data-ct", "watch");
    btn.textContent = "Watch together";
    btn.addEventListener("click", function () {
      if (hostSession) {
        stopHost();
        return;
      }
      var label =
        (ctVideoEl.getAttribute("label") || ctVideoEl.getAttribute("title") || "").trim();
      var src = ctVideoEl.getAttribute("src") || "";
      try {
        if (root.ClevertreeBuiltins && root.ClevertreeBuiltins.resolveUrl) {
          src = root.ClevertreeBuiltins.resolveUrl(src, ctVideoEl);
        }
      } catch (e) {}
      var mc = root.ClevertreeMediaController;
      var st = mc && mc.getState && mc.getState();
      if (!st || !st.url) {
        if (ctVideoEl._start) ctVideoEl._start();
      }
      setTimeout(function () {
        startFromMedia({ title: label, src: src || undefined });
      }, 80);
    });
    var fs = bar.querySelector('[data-ct="fs"]');
    if (fs && fs.parentNode) fs.parentNode.insertBefore(btn, fs.nextSibling);
    else bar.appendChild(btn);
    syncWatchButtons();
  }

  function fsModeLabel(mode) {
    mode = normalizeFsMode(mode);
    if (mode === FS_MODES.mirror) return "Enter & exit";
    if (mode === FS_MODES.off) return "Off";
    return "Auto enter";
  }

  function youtubePlayerLabel(mode) {
    mode = normalizeYoutubePlayer(mode);
    return mode === YT_MODES.webview ? "In-app WebView" : "External app";
  }

  function cycleRemoteFullscreen() {
    var cur = readPrefs().remoteFullscreen;
    var i = FS_MODE_ORDER.indexOf(cur);
    if (i < 0) i = 0;
    var next = FS_MODE_ORDER[(i + 1) % FS_MODE_ORDER.length];
    writePrefs({ remoteFullscreen: next });
    return next;
  }

  function cycleYoutubePlayer() {
    var cur = readPrefs().youtubePlayer;
    var i = YT_MODE_ORDER.indexOf(cur);
    if (i < 0) i = 0;
    var next = YT_MODE_ORDER[(i + 1) % YT_MODE_ORDER.length];
    writePrefs({ youtubePlayer: next });
    return next;
  }

  function settingsHtml() {
    var p = readPrefs();
    return (
      '<div class="menu-section" data-role="watch-section">' +
      '<label class="menu-label">Watch together (LAN)</label>' +
      '<div class="menu-switch-row">' +
      '<button type="button" class="menu-switch" role="switch" data-role="watch-lan-switch" aria-checked="' +
      (p.lanBroadcast ? "true" : "false") +
      '"><span class="menu-switch-knob" aria-hidden="true"></span></button>' +
      '<span class="menu-switch-text">LAN broadcast / listen</span></div>' +
      '<p class="menu-hint">Discover nearby Clevertree apps sharing a video (on by default).</p>' +
      '<div class="menu-switch-row menu-gap">' +
      '<button type="button" class="menu-switch" role="switch" data-role="watch-rm-switch" aria-checked="' +
      (receiverMode ? "true" : "false") +
      '"><span class="menu-switch-knob" aria-hidden="true"></span></button>' +
      '<span class="menu-switch-text">Receiver mode</span></div>' +
      '<p class="menu-hint">Arm as a display: RTP multicast auto-plays when a host broadcasts (off until you enable it).</p>' +
      '<div class="menu-switch-row menu-gap">' +
      '<button type="button" class="menu-switch" role="switch" data-role="watch-rm-boot-switch" aria-checked="' +
      (p.receiverModeOnStartup ? "true" : "false") +
      '"><span class="menu-switch-knob" aria-hidden="true"></span></button>' +
      '<span class="menu-switch-text">Receiver mode on startup</span></div>' +
      '<p class="menu-hint">Enter Receiver mode automatically when the app launches (off by default).</p>' +
      '<div class="menu-switch-row menu-gap">' +
      '<button type="button" class="menu-switch" role="switch" data-role="watch-notify-switch" aria-checked="' +
      (p.notify ? "true" : "false") +
      '"><span class="menu-switch-knob" aria-hidden="true"></span></button>' +
      '<span class="menu-switch-text">Notifications</span></div>' +
      '<p class="menu-hint">Show when someone nearby starts Watch together.</p>' +
      '<div class="menu-switch-row menu-gap">' +
      '<button type="button" class="menu-switch" role="switch" data-role="watch-auto-switch" aria-checked="' +
      (p.autoConnect ? "true" : "false") +
      '"><span class="menu-switch-knob" aria-hidden="true"></span></button>' +
      '<span class="menu-switch-text">Auto-connect</span></div>' +
      '<p class="menu-hint">Automatically join a new LAN cast (URL needs this; RTP uses Receiver mode presence).</p>' +
      '<div class="menu-switch-row menu-gap">' +
      '<button type="button" class="menu-cycle" data-role="watch-fs-cycle" data-mode="' +
      esc(p.remoteFullscreen) +
      '">' +
      esc(fsModeLabel(p.remoteFullscreen)) +
      "</button>" +
      '<span class="menu-switch-text">Remote fullscreen</span></div>' +
      '<p class="menu-hint">Auto enter (default): remotes go fullscreen when joining / host does. Enter &amp; exit also follows host exit. Off keeps your view.</p>' +
      '<div class="menu-switch-row menu-gap">' +
      '<button type="button" class="menu-cycle" data-role="watch-yt-cycle" data-mode="' +
      esc(p.youtubePlayer) +
      '">' +
      esc(youtubePlayerLabel(p.youtubePlayer)) +
      "</button>" +
      '<span class="menu-switch-text">YouTube player</span></div>' +
      '<p class="menu-hint">External app (default): open the YouTube app for trailers/playlist items (no watch-together sync). In-app WebView embeds via IFrame.</p>' +
      (lanAvailable()
        ? '<p class="menu-hint">LAN bridge: ready · SMB/DLNA casts use RTP channel; CDN uses URL sync.</p>'
        : '<p class="menu-hint">LAN bridge: app required for cross-device (tabs can still test locally).</p>') +
      "</div>"
    );
  }

  function bindSettings(rootEl) {
    if (!rootEl) return;
    function wire(role, key) {
      var btn = rootEl.querySelector('[data-role="' + role + '"]');
      if (!btn) return;
      btn.onclick = function () {
        var p = readPrefs();
        var next = !p[key];
        var patch = {};
        patch[key] = next;
        writePrefs(patch);
        btn.setAttribute("aria-checked", next ? "true" : "false");
      };
    }
    wire("watch-lan-switch", "lanBroadcast");
    wire("watch-notify-switch", "notify");
    wire("watch-auto-switch", "autoConnect");
    wire("watch-rm-boot-switch", "receiverModeOnStartup");
    var rmBtn = rootEl.querySelector('[data-role="watch-rm-switch"]');
    if (rmBtn) {
      rmBtn.onclick = function () {
        if (receiverMode) exitReceiverMode();
        else enterReceiverMode();
        rmBtn.setAttribute("aria-checked", receiverMode ? "true" : "false");
      };
    }
    var fsBtn = rootEl.querySelector('[data-role="watch-fs-cycle"]');
    if (fsBtn) {
      fsBtn.onclick = function () {
        var next = cycleRemoteFullscreen();
        fsBtn.setAttribute("data-mode", next);
        fsBtn.textContent = fsModeLabel(next);
      };
    }
    var ytBtn = rootEl.querySelector('[data-role="watch-yt-cycle"]');
    if (ytBtn) {
      ytBtn.onclick = function () {
        var next = cycleYoutubePlayer();
        ytBtn.setAttribute("data-mode", next);
        ytBtn.textContent = youtubePlayerLabel(next);
      };
    }
  }

  function boot() {
    applyListenState();
    if (readPrefs().receiverModeOnStartup) {
      enterReceiverMode();
    }
    if (typeof document !== "undefined") {
      document.addEventListener(
        "ct-video-upgraded",
        function (ev) {
          if (ev && ev.detail) bindVideoButton(ev.detail);
        },
        false
      );
    }
  }

  boot();

  return {
    PREFS_KEY: PREFS_KEY,
    readPrefs: readPrefs,
    writePrefs: writePrefs,
    startFromMedia: startFromMedia,
    stopHost: stopHost,
    join: join,
    listRemotes: listRemotes,
    latestRemote: latestRemote,
    getHostSession: getHostSession,
    playbackSnapshot: playbackSnapshot,
    waitForMediaReady: waitForMediaReady,
    reconcileFullscreen: reconcileFullscreen,
    cycleRemoteFullscreen: cycleRemoteFullscreen,
    fsModeLabel: fsModeLabel,
    cycleYoutubePlayer: cycleYoutubePlayer,
    youtubePlayerLabel: youtubePlayerLabel,
    isHosting: isHosting,
    isFollowing: isFollowing,
    isReceiverMode: isReceiverMode,
    enterReceiverMode: enterReceiverMode,
    exitReceiverMode: exitReceiverMode,
    onLanMessage: onLanMessage,
    onRtpPresence: onRtpPresence,
    mountUi: mountUi,
    bindVideoButton: bindVideoButton,
    settingsHtml: settingsHtml,
    bindSettings: bindSettings,
    lanAvailable: lanAvailable,
    computeFollowTargetMs: computeFollowTargetMs,
    sendControl: sendControl,
    bindMediaElement: bindMediaElement,
    requestSync: requestSyncSafe,
    detectDelivery: detectDelivery,
    isYoutubeUrl: isYoutubeUrl,
    youtubeVideoId: youtubeVideoId,
    STALE_MS: STALE_MS,
    CONTROL_SYNC_SKEW_MS: CONTROL_SYNC_SKEW_MS,
    LAG_CLAMP_MS: LAG_CLAMP_MS,
    SEEK_DEBOUNCE_MS: SEEK_DEBOUNCE_MS,
    SYNC_RTT_CLAMP_MS: SYNC_RTT_CLAMP_MS,
    SYNC_READY_WAIT_MS: SYNC_READY_WAIT_MS,
    SYNC_REQ_TIMEOUT_MS: SYNC_REQ_TIMEOUT_MS,
    RTP_URL: RTP_URL,
    RTP_PRESENCE_FOLLOW_ID: RTP_PRESENCE_FOLLOW_ID,
    DELIVERY: DELIVERY,
  };
});

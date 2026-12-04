/**
 * Clevertree Network library — SMB + DLNA browse/play (native apps only).
 *
 * Settings-only UI. Web hides when ClevertreeNetworkLibrary.available() is false.
 *
 * Prefs clevertree.network.v1: { shares: [{ id, label, host, share, lastPath }] }
 * Passwords live in native Keystore/Keychain — never in localStorage.
 */
(function (root, factory) {
  var api = factory(root);
  root.ClevertreeNetworkLibrary = api;
  if (typeof module === "object" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : typeof self !== "undefined" ? self : this, function (root) {
  "use strict";

  var PREFS_KEY = "clevertree.network.v1";
  var pending = {};
  var pendingSeq = 0;
  var overlayEl = null;
  var sectionEl = null;

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function bridge() {
    try {
      if (root.AndroidRoom && typeof root.AndroidRoom.networkAvailable === "function") {
        return { kind: "android", api: root.AndroidRoom };
      }
    } catch (e) {}
    try {
      if (
        root.webkit &&
        root.webkit.messageHandlers &&
        root.webkit.messageHandlers.clevertreeNetwork
      ) {
        return { kind: "ios", api: root.webkit.messageHandlers.clevertreeNetwork };
      }
    } catch (e2) {}
    try {
      if (root.ClevertreeNativeNetwork && root.ClevertreeNativeNetwork.available) {
        return { kind: "ios-sync", api: root.ClevertreeNativeNetwork };
      }
    } catch (e3) {}
    return null;
  }

  function available() {
    var b = bridge();
    if (!b) return false;
    if (b.kind === "android") {
      try {
        return !!b.api.networkAvailable();
      } catch (e) {
        return false;
      }
    }
    if (b.kind === "ios-sync") {
      try {
        return !!b.api.available();
      } catch (e2) {
        return false;
      }
    }
    return true; /* iOS WK handler present */
  }

  function readMeta() {
    try {
      var raw = localStorage.getItem(PREFS_KEY);
      if (!raw) return { shares: [] };
      var o = JSON.parse(raw);
      return { shares: Array.isArray(o.shares) ? o.shares : [] };
    } catch (e) {
      return { shares: [] };
    }
  }

  function writeMeta(meta) {
    try {
      localStorage.setItem(
        PREFS_KEY,
        JSON.stringify({ shares: (meta && meta.shares) || [] })
      );
    } catch (e) {}
    return readMeta();
  }

  function upsertShareMeta(share) {
    var meta = readMeta();
    var list = meta.shares.slice();
    var i = list.findIndex(function (s) {
      return s.id === share.id;
    });
    if (i >= 0) list[i] = Object.assign({}, list[i], share);
    else list.push(share);
    return writeMeta({ shares: list });
  }

  function forgetShareMeta(id) {
    var meta = readMeta();
    return writeMeta({
      shares: meta.shares.filter(function (s) {
        return s.id !== id;
      }),
    });
  }

  /** Native → JS async completion: ClevertreeNetworkLibrary.onNativeResult(reqId, json) */
  function onNativeResult(reqId, json) {
    var p = pending[reqId];
    if (!p) return;
    delete pending[reqId];
    try {
      var data = typeof json === "string" ? JSON.parse(json) : json;
      if (data && data.ok === false) p.reject(data);
      else p.resolve(data);
    } catch (e) {
      p.reject({ ok: false, error: String(e) });
    }
  }

  function callNative(method, args) {
    args = args || {};
    var b = bridge();
    if (!b) return Promise.reject({ ok: false, error: "unavailable" });

    if (b.kind === "android") {
      var reqId = "n" + ++pendingSeq;
      return new Promise(function (resolve, reject) {
        pending[reqId] = { resolve: resolve, reject: reject };
        try {
          if (typeof b.api.networkCall !== "function") {
            delete pending[reqId];
            reject({ ok: false, error: "no_method" });
            return;
          }
          b.api.networkCall(reqId, method, JSON.stringify(args));
        } catch (e) {
          delete pending[reqId];
          reject({ ok: false, error: String(e) });
        }
        setTimeout(function () {
          if (pending[reqId]) {
            delete pending[reqId];
            reject({ ok: false, error: "timeout" });
          }
        }, 60000);
      });
    }

    if (b.kind === "ios") {
      var reqId2 = "n" + ++pendingSeq;
      return new Promise(function (resolve, reject) {
        pending[reqId2] = { resolve: resolve, reject: reject };
        try {
          b.api.postMessage({ method: method, reqId: reqId2, args: args });
        } catch (e2) {
          delete pending[reqId2];
          reject({ ok: false, error: String(e2) });
        }
        setTimeout(function () {
          if (pending[reqId2]) {
            delete pending[reqId2];
            reject({ ok: false, error: "timeout" });
          }
        }, 60000);
      });
    }

    /* ios-sync: methods return JSON string */
    try {
      var out = b.api[method](JSON.stringify(args));
      var parsed = typeof out === "string" ? JSON.parse(out) : out;
      return Promise.resolve(parsed);
    } catch (e3) {
      return Promise.reject({ ok: false, error: String(e3) });
    }
  }

  function isLoopbackSrc(url) {
    var u = String(url || "");
    return (
      /^https?:\/\/(127\.0\.0\.1|localhost|\[::1\])(:\d+)?\//i.test(u) ||
      /^https?:\/\/0\.0\.0\.0(:\d+)?\//i.test(u)
    );
  }

  /**
   * Shareable URL/locator for LAN cast packets + notifications.
   * Never advertise another device's 127.0.0.1 proxy.
   */
  function shareableSrc(network, localSrc) {
    var net = network || null;
    if (net && net.kind === "dlna") {
      if (net.dlna_http && !isLoopbackSrc(net.dlna_http)) return String(net.dlna_http);
      if (net.locator) return String(net.locator);
    }
    if (net && net.kind === "smb" && net.locator) return String(net.locator);
    if (net && net.locator) return String(net.locator);
    var local = localSrc ? String(localSrc) : "";
    if (local && !isLoopbackSrc(local)) return local;
    return local || "";
  }

  function shortPathLabel(network, src) {
    var s = shareableSrc(network, src) || "";
    if (!s) return "";
    try {
      if (/^smb:\/\//i.test(s)) {
        var rest = s.replace(/^smb:\/\//i, "");
        if (rest.length > 48) rest = "…" + rest.slice(-46);
        return "smb://" + rest;
      }
      if (/^https?:\/\//i.test(s)) {
        var u = s.replace(/^https?:\/\//i, "");
        if (u.length > 48) u = u.slice(0, 28) + "…" + u.slice(-16);
        return u;
      }
    } catch (e) {}
    return s.length > 48 ? s.slice(0, 45) + "…" : s;
  }

  /**
   * Resolve a watch-together session to a playable URL on this device.
   * Peers must not fetch another device's loopback proxy — use network locators.
   */
  function resolvePlayUrl(sess) {
    if (!sess) return Promise.resolve({ ok: false, error: "no_session" });
    var net = sess.network;
    if (net && net.kind === "dlna" && (net.dlna_http || net.locator)) {
      var direct =
        net.dlna_http && !isLoopbackSrc(net.dlna_http) ? String(net.dlna_http) : "";
      /* Native app: open via local Range proxy (many TV WebViews choke on raw DLNA). */
      if (available()) {
        return callNative("networkOpenLocator", {
          kind: "dlna",
          locator: String(net.locator || ""),
          dlna_http: net.dlna_http ? String(net.dlna_http) : "",
          serverId: net.serverId || "x",
        })
          .then(function (res) {
            if (res && res.src) {
              return {
                ok: true,
                src: res.src,
                nativeSrc: res.nativeSrc || res.dlna_http || direct || "",
                locator: res.locator || net.locator || "",
                srtSrc: res.srtSrc || "",
                srtNativeSrc: res.srtNativeSrc || "",
                srtSrcs: Array.isArray(res.srtSrcs) ? res.srtSrcs : [],
                srtNativeSrcs: Array.isArray(res.srtNativeSrcs) ? res.srtNativeSrcs : [],
                title: sess.title || res.title || "",
                network: net,
              };
            }
            if (direct) {
              return {
                ok: true,
                src: direct,
                nativeSrc: direct,
                title: sess.title || "",
                network: net,
              };
            }
            return { ok: false, error: "open_failed", detail: res };
          })
          .catch(function (err) {
            if (direct) {
              return { ok: true, src: direct, title: sess.title || "", network: net };
            }
            return {
              ok: false,
              error: (err && err.error) || "open_failed",
            };
          });
      }
      if (direct) {
        return Promise.resolve({
          ok: true,
          src: direct,
          title: sess.title || "",
          network: net,
        });
      }
      return Promise.resolve({ ok: false, error: "need_native_network" });
    }
    if (net && net.kind === "smb" && net.locator) {
      if (!available()) {
        return Promise.resolve({ ok: false, error: "need_native_network" });
      }
      return callNative("networkOpenLocator", {
        kind: "smb",
        locator: String(net.locator),
      })
        .then(function (res) {
          if (!res || !res.src) {
            return { ok: false, error: "open_failed", detail: res };
          }
          return {
            ok: true,
            src: res.src,
            nativeSrc: res.nativeSrc || res.locator || net.locator || "",
            locator: res.locator || net.locator || "",
            srtSrc: res.srtSrc || "",
            srtNativeSrc: res.srtNativeSrc || "",
            srtSrcs: Array.isArray(res.srtSrcs) ? res.srtSrcs : [],
            srtNativeSrcs: Array.isArray(res.srtNativeSrcs) ? res.srtNativeSrcs : [],
            title: sess.title || res.title || "",
            network: net,
          };
        })
        .catch(function (err) {
          return { ok: false, error: (err && err.error) || "open_failed" };
        });
    }
    if (sess.src && !isLoopbackSrc(sess.src) && !/^smb:\/\//i.test(String(sess.src))) {
      return Promise.resolve({
        ok: true,
        src: sess.src,
        title: sess.title || "",
        network: net || null,
      });
    }
    if (sess.src && isLoopbackSrc(sess.src) && !(net && (net.locator || net.dlna_http))) {
      return Promise.resolve({ ok: false, error: "foreign_loopback" });
    }
    return Promise.resolve({ ok: false, error: "unresolvable" });
  }

  function playAndMaybeCast(item) {
    var mc = root.ClevertreeMediaController;
    if (!mc || !item || !item.src) return Promise.resolve({ ok: false });
    var title = item.title || item.name || "";
    var network = item.network || null;
    var locator =
      (network && network.locator) ||
      item.locator ||
      item.nativeSrc ||
      "";
    var nativeSrc = item.nativeSrc || locator || "";
    var wt = root.ClevertreeWatchTogether;
    var isYt =
      (network && network.kind === "youtube") ||
      (wt && wt.isYoutubeUrl && wt.isYoutubeUrl(item.src));
    return mc
      .play(item.src, {
        kind: "video",
        owner: null,
        container: null,
        presentation: "cinema",
        fullscreen: true,
        nativeSrc: nativeSrc,
        locator: locator,
        httpUrl: item.src,
        srtSrc: item.srtSrc || "",
        srtNativeSrc: item.srtNativeSrc || "",
        srtSrcs: Array.isArray(item.srtSrcs) ? item.srtSrcs : [],
        srtNativeSrcs: Array.isArray(item.srtNativeSrcs) ? item.srtNativeSrcs : [],
        tracks: Array.isArray(item.tracks) ? item.tracks : undefined,
        network: network,
      })
      .then(function (res) {
        try {
          if (!isYt && mc.enterFullscreen) mc.enterFullscreen();
        } catch (eFs) {}
        /* YouTube is local playlist/preview only — never LAN cast.
           Wait until native is actually playing before RTP sidecar starts. */
        if (isYt || !wt || typeof wt.startFromMedia !== "function") {
          return res || { ok: true };
        }
        function castNow() {
          wt.startFromMedia({
            src: item.src,
            title: title,
            network: network,
          });
        }
        var st0 = mc.getState && mc.getState();
        if (st0 && (st0.playing || (st0.backend === "native" && st0.active && st0.positionMs > 500))) {
          castNow();
          return res || { ok: true };
        }
        return new Promise(function (resolve) {
          var done = false;
          var unsub = null;
          var timer = null;
          var poll = null;
          function finish(doCast) {
            if (done) return;
            done = true;
            try {
              if (unsub) unsub();
            } catch (eU) {}
            try {
              if (timer) clearTimeout(timer);
            } catch (eT) {}
            try {
              if (poll) clearInterval(poll);
            } catch (eP) {}
            if (doCast) castNow();
            resolve(res || { ok: true });
          }
          function readyEnough() {
            var st = mc.getState && mc.getState();
            return !!(
              st &&
              (st.playing || (Number(st.positionMs) || 0) > 500)
            );
          }
          /* Do not start RTP while cinema is still opening — second SMB stalls the first. */
          timer = setTimeout(function () {
            finish(readyEnough());
          }, 45000);
          poll = setInterval(function () {
            if (readyEnough()) finish(true);
          }, 400);
          if (mc.subscribe) {
            unsub = mc.subscribe(function (ev) {
              if (!ev) return;
              if (ev.type === "play" || ev.type === "resume" || ev.type === "time") {
                if (readyEnough()) finish(true);
              }
            });
          }
        });
      });
  }

  /* -------------------- Overlay browser -------------------- */

  function ensureStyles() {
    if (typeof document === "undefined") return;
    if (document.getElementById("ct-netlib-style")) return;
    var st = document.createElement("style");
    st.id = "ct-netlib-style";
    st.textContent =
      ".ct-netlib-overlay{position:fixed;inset:0;z-index:9999;background:rgba(0,0,0,.55);display:flex;align-items:center;justify-content:center;padding:12px}" +
      ".ct-netlib-panel{background:var(--card,#fff);color:var(--ink,#111);max-width:520px;width:100%;max-height:85vh;overflow:auto;border-radius:10px;padding:12px 14px;font:13px/1.35 system-ui,sans-serif;box-shadow:0 8px 28px rgba(0,0,0,.25)}" +
      ".ct-netlib-panel h2{margin:0 0 8px;font-size:15px}" +
      ".ct-netlib-panel .ct-netlib-path{opacity:.75;font-size:11px;margin-bottom:8px;word-break:break-all}" +
      ".ct-netlib-panel ul{list-style:none;margin:0;padding:0}" +
      ".ct-netlib-panel li{display:flex;gap:8px;align-items:center;padding:6px 4px;border-bottom:1px solid var(--line,#ddd)}" +
      ".ct-netlib-panel button{font:12px/1 system-ui,sans-serif;padding:5px 10px;cursor:pointer}" +
      ".ct-netlib-actions{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0}" +
      ".ct-netlib-form label{display:block;margin:6px 0 2px;font-size:12px}" +
      ".ct-netlib-form input{width:100%;box-sizing:border-box;padding:6px}" +
      ".ct-netlib-err{color:#a30;margin:6px 0}";
    document.head.appendChild(st);
  }

  function closeOverlay() {
    if (overlayEl && overlayEl.parentNode) overlayEl.parentNode.removeChild(overlayEl);
    overlayEl = null;
  }

  function openOverlay(title, bodyHtml) {
    ensureStyles();
    closeOverlay();
    overlayEl = document.createElement("div");
    overlayEl.className = "ct-netlib-overlay";
    overlayEl.innerHTML =
      '<div class="ct-netlib-panel" role="dialog" aria-modal="true">' +
      "<h2>" +
      esc(title) +
      "</h2>" +
      '<div data-role="ct-netlib-body"></div>' +
      '<div class="ct-netlib-actions"><button type="button" data-role="ct-netlib-close">Close</button></div>' +
      "</div>";
    document.body.appendChild(overlayEl);
    overlayEl.querySelector('[data-role="ct-netlib-close"]').onclick = closeOverlay;
    overlayEl.addEventListener("click", function (ev) {
      if (ev.target === overlayEl) closeOverlay();
    });
    var body = overlayEl.querySelector('[data-role="ct-netlib-body"]');
    body.innerHTML = bodyHtml || "";
    return body;
  }

  function showError(body, err) {
    var msg =
      (err && (err.error || err.message || err.detail)) ||
      (typeof err === "string" ? err : "Something went wrong");
    var el = body.querySelector(".ct-netlib-err");
    if (!el) {
      el = document.createElement("p");
      el.className = "ct-netlib-err";
      body.insertBefore(el, body.firstChild);
    }
    el.textContent = String(msg);
  }

  function renderEntries(body, state) {
    var path = state.path || "/";
    var html =
      '<div class="ct-netlib-path">' +
      esc(state.kind.toUpperCase()) +
      ": " +
      esc(state.label || "") +
      " — " +
      esc(path) +
      "</div><ul>";
    if (state.parent != null) {
      html +=
        '<li><button type="button" data-act="up">Up</button><span>..</span></li>';
    }
    (state.entries || []).forEach(function (e, idx) {
      var kind = e.kind || (e.isDir ? "dir" : "file");
      html +=
        "<li><button type=\"button\" data-act=\"open\" data-idx=\"" +
        idx +
        '">' +
        (kind === "dir" || kind === "container" ? "Open" : "Play") +
        "</button><span>" +
        esc(e.name || e.title || "") +
        "</span></li>";
    });
    html += "</ul>";
    body.innerHTML = html;
    body.querySelectorAll("[data-act]").forEach(function (btn) {
      btn.onclick = function () {
        var act = btn.getAttribute("data-act");
        if (act === "up") {
          browseAt(state, state.parent);
          return;
        }
        var idx = Number(btn.getAttribute("data-idx"));
        var entry = (state.entries || [])[idx];
        if (!entry) return;
        var kind = entry.kind || (entry.isDir ? "dir" : "file");
        if (kind === "dir" || kind === "container" || kind === "share") {
          browseAt(state, entry.path || entry.id || entry.locator);
          return;
        }
        openEntry(state, entry).catch(function (err) {
          showError(body, err);
        });
      };
    });
  }

  function browseAt(state, path) {
    var body = overlayEl && overlayEl.querySelector('[data-role="ct-netlib-body"]');
    if (!body) return;
    body.innerHTML = "<p>Loading…</p>";
    var method = state.kind === "dlna" ? "dlnaBrowse" : "smbListDir";
    var args =
      state.kind === "dlna"
        ? { serverId: state.connectionId, objectId: path || "0" }
        : { connectionId: state.connectionId, path: path || "/" };
    callNative(method, args)
      .then(function (res) {
        state.path = res.path || path || "/";
        state.parent = res.parent != null ? res.parent : null;
        state.entries = res.entries || [];
        renderEntries(body, state);
      })
      .catch(function (err) {
        showError(body, err);
      });
  }

  function openEntry(state, entry) {
    var method = state.kind === "dlna" ? "dlnaOpen" : "smbOpen";
    var args =
      state.kind === "dlna"
        ? { serverId: state.connectionId, objectId: entry.id || entry.path, httpUrl: entry.httpUrl || entry.dlna_http }
        : { connectionId: state.connectionId, path: entry.path || entry.locator };
    return callNative(method, args).then(function (res) {
      if (!res || !res.src) throw res || { error: "open_failed" };
      var network =
        res.network ||
        (state.kind === "smb"
          ? { kind: "smb", locator: res.locator || entry.locator || "", dlna_http: null }
          : {
              kind: "dlna",
              locator: res.locator || entry.id || "",
              dlna_http: res.dlna_http || res.src,
            });
      if (state.kind === "smb") {
        upsertShareMeta({
          id: state.connectionId,
          label: state.label,
          host: state.host,
          share: state.share,
          lastPath: entry.path || state.path,
        });
      }
      closeOverlay();
      return playAndMaybeCast({
        src: res.src,
        nativeSrc: res.nativeSrc || res.locator || res.dlna_http || "",
        locator: res.locator || "",
        srtSrc: res.srtSrc || "",
        srtNativeSrc: res.srtNativeSrc || "",
        srtSrcs: Array.isArray(res.srtSrcs) ? res.srtSrcs : [],
        srtNativeSrcs: Array.isArray(res.srtNativeSrcs) ? res.srtNativeSrcs : [],
        title: res.title || entry.name || entry.title,
        network: network,
      });
    });
  }

  function showSmbConnectForm() {
    var body = openOverlay(
      "Connect SMB",
      '<div class="ct-netlib-form">' +
        "<label>Host</label><input data-f=\"host\" placeholder=\"192.168.1.10\" />" +
        "<label>Share</label><input data-f=\"share\" placeholder=\"Movies\" />" +
        "<label>Username</label><input data-f=\"user\" autocomplete=\"username\" />" +
        '<label>Password</label><input data-f="pass" type="password" autocomplete="current-password" />' +
        "<label>Label (optional)</label><input data-f=\"label\" placeholder=\"Home NAS\" />" +
        '<div class="ct-netlib-actions"><button type="button" data-role="ct-netlib-connect">Connect</button></div>' +
        "</div>"
    );
    body.querySelector('[data-role="ct-netlib-connect"]').onclick = function () {
      var host = body.querySelector('[data-f="host"]').value.trim();
      var share = body.querySelector('[data-f="share"]').value.trim();
      var user = body.querySelector('[data-f="user"]').value;
      var pass = body.querySelector('[data-f="pass"]').value;
      var label = body.querySelector('[data-f="label"]').value.trim() || host + "/" + share;
      if (!host || !share) {
        showError(body, "Host and share required");
        return;
      }
      body.querySelector('[data-role="ct-netlib-connect"]').disabled = true;
      callNative("smbConnect", { host: host, share: share, username: user, password: pass, label: label })
        .then(function (res) {
          if (!res || !res.connectionId) throw res || { error: "connect_failed" };
          upsertShareMeta({
            id: res.connectionId,
            label: label,
            host: host,
            share: share,
            lastPath: "/",
          });
          var state = {
            kind: "smb",
            connectionId: res.connectionId,
            label: label,
            host: host,
            share: share,
            path: "/",
            parent: null,
            entries: [],
          };
          openOverlay("SMB: " + label, "<p>Loading…</p>");
          browseAt(state, "/");
        })
        .catch(function (err) {
          body.querySelector('[data-role="ct-netlib-connect"]').disabled = false;
          showError(body, err);
        });
    };
  }

  function browseSavedSmb(share) {
    openOverlay("SMB: " + (share.label || share.host), "<p>Connecting…</p>");
    callNative("smbConnectSaved", { connectionId: share.id })
      .then(function (res) {
        var state = {
          kind: "smb",
          connectionId: res.connectionId || share.id,
          label: share.label,
          host: share.host,
          share: share.share,
          path: share.lastPath || "/",
          parent: null,
          entries: [],
        };
        browseAt(state, share.lastPath || "/");
      })
      .catch(function () {
        showSmbConnectForm();
      });
  }

  function showDlnaServers() {
    var body = openOverlay("DLNA servers", "<p>Searching LAN…</p>");
    callNative("dlnaDiscover", { timeoutMs: 4000 })
      .then(function (res) {
        var servers = (res && res.servers) || [];
        if (!servers.length) {
          body.innerHTML = "<p>No DLNA media servers found on this network.</p>";
          return;
        }
        var html = "<ul>";
        servers.forEach(function (s, idx) {
          html +=
            "<li><button type=\"button\" data-idx=\"" +
            idx +
            '">Browse</button><span>' +
            esc(s.name || s.id) +
            "</span></li>";
        });
        html += "</ul>";
        body.innerHTML = html;
        body.querySelectorAll("button[data-idx]").forEach(function (btn) {
          btn.onclick = function () {
            var s = servers[Number(btn.getAttribute("data-idx"))];
            var state = {
              kind: "dlna",
              connectionId: s.id,
              label: s.name || s.id,
              path: "0",
              parent: null,
              entries: [],
            };
            openOverlay("DLNA: " + state.label, "<p>Loading…</p>");
            browseAt(state, "0");
          };
        });
      })
      .catch(function (err) {
        showError(body, err);
      });
  }

  function refreshSection() {
    if (!sectionEl) return;
    var on = available();
    sectionEl.hidden = !on;
    if (!on) return;
    var list = sectionEl.querySelector('[data-role="netlib-shares"]');
    if (!list) return;
    var shares = readMeta().shares;
    if (!shares.length) {
      list.innerHTML = "<p class=\"menu-hint\">No saved SMB shares yet.</p>";
      return;
    }
    list.innerHTML =
      "<ul class=\"ct-netlib-saved\">" +
      shares
        .map(function (s) {
          return (
            "<li><button type=\"button\" class=\"menu-action\" data-role=\"netlib-open-saved\" data-id=\"" +
            esc(s.id) +
            '">' +
            esc(s.label || s.host) +
            '</button> <button type="button" class="menu-action" data-role="netlib-forget" data-id="' +
            esc(s.id) +
            '">Forget</button></li>'
          );
        })
        .join("") +
      "</ul>";
    list.querySelectorAll('[data-role="netlib-open-saved"]').forEach(function (btn) {
      btn.onclick = function () {
        var id = btn.getAttribute("data-id");
        var share = shares.find(function (x) {
          return x.id === id;
        });
        if (share) browseSavedSmb(share);
      };
    });
    list.querySelectorAll('[data-role="netlib-forget"]').forEach(function (btn) {
      btn.onclick = function () {
        var id = btn.getAttribute("data-id");
        forgetShareMeta(id);
        callNative("smbForget", { connectionId: id }).catch(function () {});
        refreshSection();
      };
    });
  }

  function bindSettings(rootEl) {
    if (!rootEl) return;
    sectionEl = rootEl.querySelector('[data-role="network-library-section"]');
    if (!sectionEl) return;
    refreshSection();
    var smbBtn = sectionEl.querySelector('[data-role="netlib-browse-smb"]');
    var dlnaBtn = sectionEl.querySelector('[data-role="netlib-browse-dlna"]');
    if (smbBtn) smbBtn.onclick = function (ev) {
      ev.preventDefault();
      showSmbConnectForm();
    };
    if (dlnaBtn) dlnaBtn.onclick = function (ev) {
      ev.preventDefault();
      showDlnaServers();
    };
  }

  function settingsSectionHtml() {
    return (
      '<div class="menu-section" data-role="network-library-section" hidden>' +
      '<label class="menu-label">Network library</label>' +
      '<p class="menu-hint">Browse SMB shares or DLNA media servers on your LAN. Not available in the browser.</p>' +
      '<div class="menu-identity-actions">' +
      '<button type="button" class="menu-action" data-role="netlib-browse-smb">Browse SMB…</button>' +
      '<button type="button" class="menu-action" data-role="netlib-browse-dlna">Browse DLNA…</button>' +
      "</div>" +
      '<div data-role="netlib-shares" class="menu-gap"></div>' +
      "</div>"
    );
  }

  return {
    PREFS_KEY: PREFS_KEY,
    available: available,
    readMeta: readMeta,
    writeMeta: writeMeta,
    onNativeResult: onNativeResult,
    callNative: callNative,
    resolvePlayUrl: resolvePlayUrl,
    shareableSrc: shareableSrc,
    shortPathLabel: shortPathLabel,
    isLoopbackSrc: isLoopbackSrc,
    playAndMaybeCast: playAndMaybeCast,
    bindSettings: bindSettings,
    settingsSectionHtml: settingsSectionHtml,
    refreshSection: refreshSection,
    showSmbConnectForm: showSmbConnectForm,
    showDlnaServers: showDlnaServers,
  };
});

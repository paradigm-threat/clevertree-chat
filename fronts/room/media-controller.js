/**
 * Clevertree global media controller — one foreground A/V at a time.
 *
 * Used by SI built-ins (ct-video, ct-playlist) and the room SI tabs.
 * Chat messages must never call play() without a user gesture.
 *
 *   ClevertreeMediaController.play(url, { kind, owner, container, loop, muted,
 *     poster, volume, fadeInMs, fadeOutMs, crossfadeMs, role, tracks, onended })
 *     → Promise<{ ok, needsPlay, error? }>
 *     crossfadeMs: audio → audio overlaps the outgoing track instead of fade-out-then-in.
 *   ClevertreeMediaController.preload(url) / cancelPreload()  // buffer the next audio track;
 *     the next play(url) adopts it
 *   ClevertreeMediaController.resume()   // call from a click handler when needsPlay
 *   ClevertreeMediaController.pause() / stop() / fullscreen()
 *   ClevertreeMediaController.stopWithin(rootEl)  // stop if owner lives in rootEl
 *   ClevertreeMediaController.subscribe(fn) → unsubscribe
 *
 * Lobby audio (role:"lobby") is soft-suspended when video takes over: fade out,
 * pause, keep position; when video ends/stops, fade lobby back in.
 *
 * If the browser blocks autoplay (NotAllowedError) the element stays loaded,
 * state.needsPlay becomes true and listeners are notified so the UI can show a
 * Play button; a user-gesture resume() then plays it.
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory(root);
  } else {
    root.ClevertreeMediaController =
      root.ClevertreeMediaController || factory(root);
  }
})(typeof self !== "undefined" ? self : this, function (root) {
  "use strict";

  var VIDEO_RE = /\.(mp4|m4v|webm|mov|mkv|ogv|m3u8)$/i;
  var DEFAULT_FADE_IN = 1200;
  var DEFAULT_FADE_OUT = 800;
  var PLAYER_BACKEND_KEY = "clevertree.media.playerBackend.v1";
  var VIDEO_SCALE_KEY = "clevertree.media.videoScale.v1";
  var BACKEND_ORDER = ["native", "webview", "external"];
  var SCALE_ORDER = ["fit", "fill"];

  var active = null; // { el, kind, url, owner, ownsEl, opts, backend }
  var suspended = null; // lobby audio parked under video
  var preloaded = null; // { url, el, crossOrigin }: hidden Audio buffering the next track
  var playSeq = 0;
  /* A crossfade into a still-buffering preload holds the outgoing track this long at most. */
  var PRELOAD_WAIT_MAX_MS = 1500;
  var listeners = [];
  var nativeClock = {
    positionMs: 0,
    durationMs: 0,
    rate: 1,
    ready: false,
    fullscreen: false,
    url: "",
  };
  var state = {
    active: false,
    playing: false,
    needsPlay: false,
    kind: "",
    url: "",
    owner: null,
    error: "",
    suspended: false,
    backend: "",
  };

  function nativeBridge() {
    try {
      return root.AndroidRoom || null;
    } catch (e) {
      return null;
    }
  }

  function nativePlayerReady() {
    var ar = nativeBridge();
    try {
      return !!(ar && typeof ar.playerAvailable === "function" && ar.playerAvailable());
    } catch (e) {
      return false;
    }
  }

  function normalizeBackend(v) {
    v = String(v || "").toLowerCase();
    if (BACKEND_ORDER.indexOf(v) >= 0) return v;
    return "";
  }

  function defaultBackend() {
    return nativePlayerReady() ? "native" : "webview";
  }

  function readPlayerBackend() {
    try {
      var raw = root.localStorage && localStorage.getItem(PLAYER_BACKEND_KEY);
      var n = normalizeBackend(raw);
      if (n) {
        if (n === "native" && !nativePlayerReady()) return "webview";
        return n;
      }
    } catch (e) {}
    return defaultBackend();
  }

  function writePlayerBackend(mode) {
    var n = normalizeBackend(mode) || defaultBackend();
    try {
      if (root.localStorage) localStorage.setItem(PLAYER_BACKEND_KEY, n);
    } catch (e) {}
    return n;
  }

  function cyclePlayerBackend() {
    var cur = readPlayerBackend();
    var i = BACKEND_ORDER.indexOf(cur);
    if (i < 0) i = 0;
    var next = BACKEND_ORDER[(i + 1) % BACKEND_ORDER.length];
    if (next === "native" && !nativePlayerReady()) {
      next = BACKEND_ORDER[(i + 2) % BACKEND_ORDER.length];
    }
    return writePlayerBackend(next);
  }

  function playerBackendLabel(mode) {
    mode = normalizeBackend(mode) || readPlayerBackend();
    if (mode === "native") return "Native";
    if (mode === "external") return "External";
    return "WebView";
  }

  function normalizeScale(v) {
    v = String(v || "").toLowerCase();
    if (v === "fill" || v === "crop" || v === "zoom") return "fill";
    if (v === "fit" || v === "contain" || v === "letterbox") return "fit";
    return "";
  }

  function readVideoScale() {
    try {
      var ar = nativeBridge();
      if (ar && typeof ar.playerGetScale === "function") {
        var n = normalizeScale(ar.playerGetScale());
        if (n) return n;
      }
    } catch (e0) {}
    try {
      var raw = root.localStorage && localStorage.getItem(VIDEO_SCALE_KEY);
      var s = normalizeScale(raw);
      if (s) return s;
    } catch (e) {}
    return "fit";
  }

  function writeVideoScale(mode) {
    var s = normalizeScale(mode) || "fit";
    try {
      if (root.localStorage) localStorage.setItem(VIDEO_SCALE_KEY, s);
    } catch (e) {}
    try {
      var ar = nativeBridge();
      if (ar && typeof ar.playerSetScale === "function") ar.playerSetScale(s);
    } catch (e2) {}
    applyVideoScaleToActiveEl(s);
    return s;
  }

  function cycleVideoScale() {
    var cur = readVideoScale();
    var i = SCALE_ORDER.indexOf(cur);
    if (i < 0) i = 0;
    var next = SCALE_ORDER[(i + 1) % SCALE_ORDER.length];
    try {
      var ar = nativeBridge();
      if (ar && typeof ar.playerCycleScale === "function" && ar.playerActive && ar.playerActive()) {
        next = normalizeScale(ar.playerCycleScale()) || next;
        try {
          if (root.localStorage) localStorage.setItem(VIDEO_SCALE_KEY, next);
        } catch (e0) {}
        applyVideoScaleToActiveEl(next);
        return next;
      }
    } catch (e) {}
    return writeVideoScale(next);
  }

  function videoScaleLabel(mode) {
    mode = normalizeScale(mode) || readVideoScale();
    return mode === "fill" ? "Fill (crop)" : "Fit (full)";
  }

  var lastSpuLabel = "Off";

  function cycleSpu() {
    try {
      var ar = nativeBridge();
      if (ar && typeof ar.playerCycleSpu === "function" && ar.playerActive && ar.playerActive()) {
        var raw = ar.playerCycleSpu();
        var parsed = typeof raw === "string" ? JSON.parse(raw || "{}") : raw || {};
        if (parsed && parsed.ok) {
          lastSpuLabel = String(parsed.name || (parsed.spuTrack < 0 ? "Off" : "On"));
          return lastSpuLabel;
        }
      }
    } catch (e) {}
    return lastSpuLabel;
  }

  function getSpuLabel() {
    try {
      var ar = nativeBridge();
      if (ar && typeof ar.playerGetSpuTracks === "function" && ar.playerActive && ar.playerActive()) {
        var raw = ar.playerGetSpuTracks();
        var parsed = typeof raw === "string" ? JSON.parse(raw || "{}") : raw || {};
        if (parsed && Array.isArray(parsed.tracks)) {
          var sel = parsed.tracks.filter(function (t) {
            return t && t.selected;
          })[0];
          lastSpuLabel = sel ? String(sel.name || "On") : "Off";
        }
      }
    } catch (e) {}
    return lastSpuLabel;
  }

  function applyVideoScaleToActiveEl(mode) {
    mode = normalizeScale(mode) || "fit";
    if (!active || !active.el || active.backend === "native" || active.backend === "external") {
      return;
    }
    try {
      active.el.style.objectFit = mode === "fill" ? "cover" : "contain";
    } catch (e) {}
  }

  function makeNativeShim() {
    return {
      get currentTime() {
        return (nativeClock.positionMs || 0) / 1000;
      },
      set currentTime(s) {
        seek(Math.floor(Number(s) * 1000));
      },
      get playbackRate() {
        return nativeClock.rate > 0 ? nativeClock.rate : 1;
      },
      set playbackRate(r) {
        setPlaybackRate(r);
      },
      get paused() {
        return !state.playing;
      },
      get ended() {
        return false;
      },
      get readyState() {
        return nativeClock.ready ? 4 : 1;
      },
      get networkState() {
        return nativeClock.ready ? 1 : 2;
      },
      get buffered() {
        return { length: 0, start: function () { return 0; }, end: function () { return 0; } };
      },
      get duration() {
        return (nativeClock.durationMs || 0) / 1000;
      },
      get volume() {
        return 1;
      },
      set volume(_v) {},
      classList: {
        contains: function (c) {
          return c === "ct-media-fs" && !!nativeClock.fullscreen;
        },
        add: function () {},
        remove: function () {},
      },
      pause: function () {
        pause();
      },
      play: function () {
        return resume();
      },
    };
  }

  function snapshot() {
    return {
      active: state.active,
      playing: state.playing,
      needsPlay: state.needsPlay,
      kind: state.kind,
      url: state.url,
      owner: state.owner,
      error: state.error,
      suspended: !!suspended,
      backend: state.backend || "",
      positionMs: nativeClock.positionMs || 0,
      durationMs: nativeClock.durationMs || 0,
    };
  }

  function emit(type, extra) {
    var ev = snapshot();
    ev.type = type;
    if (extra) {
      for (var k in extra) ev[k] = extra[k];
    }
    for (var i = 0; i < listeners.length; i++) {
      try {
        listeners[i](ev);
      } catch (e) {}
    }
    try {
      if (root.document && typeof root.CustomEvent === "function") {
        root.document.dispatchEvent(
          new root.CustomEvent("ct-media-state", { detail: ev })
        );
      }
    } catch (e2) {}
  }

  function setState(patch) {
    for (var k in patch) state[k] = patch[k];
  }

  function detectKind(url, kind) {
    if (kind === "audio" || kind === "video") return kind;
    return VIDEO_RE.test(String(url || "").split("?")[0].split("#")[0])
      ? "video"
      : "audio";
  }

  function isBlocked(err) {
    var name = err && err.name;
    return name === "NotAllowedError" || name === "AbortError";
  }

  function clamp01(n) {
    n = Number(n);
    if (!(n >= 0)) return 0;
    if (n > 1) return 1;
    return n;
  }

  function easeInOut(t) {
    return t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
  }

  function nowMs() {
    return root.performance && performance.now ? performance.now() : Date.now();
  }

  /** Volume steps run on timers: rAF stalls in hidden, occluded or off-screen views and a fade would freeze. */
  function nextFrame(cb) {
    setTimeout(cb, 30);
  }

  /**
   * Smooth HTMLMediaElement.volume ramp (works without Web Audio graph). A newer fade on the
   * same element cancels this one; fades on different elements (a crossfade) run together.
   * `curve` "in"/"out" = equal-power crossfade halves; default ease-in-out.
   */
  function fadeVolume(el, from, to, ms, curve) {
    from = clamp01(from);
    to = clamp01(to);
    ms = Math.max(0, Number(ms) || 0);
    return new Promise(function (resolve) {
      if (!el) {
        resolve();
        return;
      }
      var token = (el.__ctFadeToken = (el.__ctFadeToken | 0) + 1);
      try {
        el.volume = from;
      } catch (e0) {}
      if (ms <= 0 || from === to) {
        try {
          el.volume = to;
        } catch (e1) {}
        resolve();
        return;
      }
      var t0 = nowMs();
      function shape(t) {
        if (curve === "in") return Math.sin((t * Math.PI) / 2);
        if (curve === "out") return 1 - Math.cos((t * Math.PI) / 2);
        return easeInOut(t);
      }
      function frame() {
        if (token !== el.__ctFadeToken) {
          resolve();
          return;
        }
        var t = Math.min(1, (nowMs() - t0) / ms);
        var v = from + (to - from) * shape(t);
        try {
          el.volume = clamp01(v);
        } catch (e2) {}
        if (t < 1) nextFrame(frame);
        else resolve();
      }
      nextFrame(frame);
    });
  }

  function destroyEl(cur) {
    if (!cur) return;
    if (cur.backend === "native") {
      try {
        var ar = nativeBridge();
        if (ar && typeof ar.playerStop === "function") ar.playerStop();
      } catch (eN) {}
      nativeClock = {
        positionMs: 0,
        durationMs: 0,
        rate: 1,
        ready: false,
        fullscreen: false,
        url: "",
      };
      return;
    }
    if (!cur.el) return;
    try {
      cur.el.onended = null;
      cur.el.onpause = null;
      cur.el.onplay = null;
      cur.el.onerror = null;
      cur.el.onloadedmetadata = null;
      cur.el.pause();
    } catch (e) {}
    try {
      if (
        typeof document !== "undefined" &&
        document.fullscreenElement === cur.el &&
        document.exitFullscreen
      ) {
        document.exitFullscreen();
      }
    } catch (e1) {}
    try {
      cur.el.removeAttribute("src");
      while (cur.el.firstChild) cur.el.removeChild(cur.el.firstChild);
      if (typeof cur.el.load === "function") cur.el.load();
    } catch (e2) {}
    if (cur.ownsEl && cur.el.parentNode) {
      try {
        cur.el.parentNode.removeChild(cur.el);
      } catch (e3) {}
    }
  }

  function applyTrackModes(video, tracks) {
    try {
      var tt = video.textTracks;
      if (!tt) return;
      for (var j = 0; j < tt.length; j++) {
        tt[j].mode =
          tracks[j] && (tracks[j].default || tracks[j].isDefault)
            ? "showing"
            : "hidden";
      }
    } catch (e) {}
  }

  /**
   * Attach subtitle tracks. Prefer fetching VTT → blob: URLs so cross-origin
   * stream hosts (CDN without CORS) still decode; remote track src is fallback.
   */
  function attachTracks(video, tracks) {
    if (!video || !tracks || !tracks.length) return Promise.resolve();
    var jobs = [];
    for (var i = 0; i < tracks.length; i++) {
      (function (t, index) {
        var src = String((t && (t.src || t.url)) || "").trim();
        if (!src) return;
        var el = document.createElement("track");
        el.kind = (t && t.kind) || "subtitles";
        el.label = (t && t.label) || "Subtitles";
        el.srclang = (t && (t.lang || t.srclang)) || "en";
        if (t && (t.default || t.isDefault)) el.default = true;
        video.appendChild(el);
        jobs.push(
          Promise.resolve()
            .then(function () {
              return fetch(src, { mode: "cors", credentials: "omit" }).then(
                function (r) {
                  if (!r.ok) throw new Error("track-http");
                  return r.text();
                }
              );
            })
            .then(function (text) {
              var blob = new Blob([text], { type: "text/vtt" });
              el.src = URL.createObjectURL(blob);
            })
            .catch(function () {
              el.src = src;
            })
        );
      })(tracks[i], i);
    }
    return Promise.all(jobs).then(function () {
      applyTrackModes(video, tracks);
    });
  }

  function isTvShell() {
    try {
      if (root.AndroidRoom && typeof root.AndroidRoom.isTv === "function" && root.AndroidRoom.isTv()) {
        return true;
      }
    } catch (e) {}
    try {
      var q = String((root.location && root.location.search) || "");
      if (/[?&]tv=1(?:&|$)/.test(q)) return true;
    } catch (e2) {}
    return false;
  }

  /** Corner PiP float — phones / SI embeds (not TV cinema). */
  function floatingHost() {
    var host = document.getElementById("ct-media-float");
    if (host) return host;
    host = document.createElement("div");
    host.id = "ct-media-float";
    host.style.cssText =
      "position:fixed;right:12px;bottom:12px;width:min(320px,80vw);z-index:2147483000;" +
      "background:#000;border-radius:8px;overflow:hidden;box-shadow:0 4px 18px rgba(0,0,0,.4)";
    (document.body || document.documentElement).appendChild(host);
    return host;
  }

  function viewportSize() {
    var w = 0;
    var h = 0;
    try {
      w = root.innerWidth || (document.documentElement && document.documentElement.clientWidth) || 0;
      h = root.innerHeight || (document.documentElement && document.documentElement.clientHeight) || 0;
    } catch (e) {}
    if (!(w > 0)) w = 1920;
    if (!(h > 0)) h = 1080;
    return { w: w, h: h };
  }

  /**
   * Android TV WebView maps <video> to a SurfaceView that often ignores
   * percentage CSS and stays a tiny top-left hole. Pin explicit px sizes.
   */
  function layoutCinemaVideo(el, host) {
    if (!el || !host) return;
    var vp = viewportSize();
    host.style.cssText =
      "position:fixed;left:0;top:0;width:" +
      vp.w +
      "px;height:" +
      vp.h +
      "px;z-index:2147483646;background:#000;overflow:hidden;margin:0;padding:0";
    try {
      el.controls = false;
    } catch (e0) {}
    el.removeAttribute("controls");
    var fit = readVideoScale() === "fill" ? "cover" : "contain";
    el.style.cssText =
      "display:block;position:absolute;left:0;top:0;width:" +
      vp.w +
      "px;height:" +
      vp.h +
      "px;max-width:none;max-height:none;background:#000;object-fit:" +
      fit +
      ";z-index:1";
    try {
      el.width = vp.w;
      el.height = vp.h;
    } catch (e1) {}
    /* Force SurfaceView relayout */
    try {
      var prev = el.style.visibility;
      el.style.visibility = "hidden";
      void el.offsetHeight;
      el.style.visibility = prev || "visible";
    } catch (e2) {}
  }

  var cinemaResizeBound = false;
  function bindCinemaResize() {
    if (cinemaResizeBound || typeof root.addEventListener !== "function") return;
    cinemaResizeBound = true;
    root.addEventListener(
      "resize",
      function () {
        try {
          if (!active || !active.el || active.kind !== "video") return;
          var host = document.getElementById("ct-media-cinema");
          if (host && host.contains(active.el)) layoutCinemaVideo(active.el, host);
        } catch (e) {}
      },
      false
    );
  }

  /**
   * Full-bleed stage for TV / watch-together. Avoids the 320px float that
   * looks like a “small screen” after failed native fullscreen.
   */
  function cinemaHost() {
    var host = document.getElementById("ct-media-cinema");
    if (host) return host;
    host = document.createElement("div");
    host.id = "ct-media-cinema";
    host.setAttribute("data-ct-media-stage", "cinema");
    var vp = viewportSize();
    host.style.cssText =
      "position:fixed;left:0;top:0;width:" +
      vp.w +
      "px;height:" +
      vp.h +
      "px;z-index:2147483646;background:#000;overflow:hidden;margin:0;padding:0";
    (document.body || document.documentElement).appendChild(host);
    bindCinemaResize();
    return host;
  }

  function pickVideoHost(opts) {
    if (opts && opts.container) return opts.container;
    var mode = opts && opts.presentation;
    if (mode === "float") return floatingHost();
    if (mode === "cinema" || mode === "fullscreen" || isTvShell()) {
      return cinemaHost();
    }
    return floatingHost();
  }

  function wireElement(cur) {
    var el = cur.el;
    el.onplay = function () {
      if (active !== cur) return;
      setState({
        playing: true,
        needsPlay: false,
        error: state.error === "no-video" ? "no-video" : "",
      });
      emit("play");
    };
    /* Container decodes (audio plays) but the video codec is unsupported (e.g. HEVC). */
    el.onloadedmetadata = function () {
      if (active !== cur || cur.kind !== "video") return;
      if (el.videoWidth === 0 && el.videoHeight === 0) {
        setState({ error: "no-video" });
        emit("error", { message: "no-video" });
      }
    };
    el.onpause = function () {
      if (active !== cur) return;
      if (el.ended) return;
      setState({ playing: false });
      emit("pause");
    };
    el.onended = function () {
      if (active !== cur) return;
      var cb = cur.opts && cur.opts.onended;
      setState({ playing: false });
      emit("ended");
      if (typeof cb === "function") {
        try {
          cb();
        } catch (e) {}
        return;
      }
      /* Video finished with no continue handler → clear + restore lobby. */
      if (cur.kind === "video") {
        teardown("ended");
      }
    };
    el.onerror = function () {
      if (active !== cur) return;
      setState({ playing: false, error: "media-error" });
      emit("error");
    };
  }

  var PLAY_TIMEOUT_MS = 20000;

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
        function (err) {
          if (settled) return;
          settled = true;
          clearTimeout(timer);
          resolve({
            ok: false,
            error: (err && err.name) || errorCode || "rejected",
          });
        }
      );
    });
  }

  function tryPlay(cur) {
    var p;
    try {
      p = cur.el.play();
    } catch (e) {
      p = Promise.reject(e);
    }
    return withTimeout(
      Promise.resolve(p).then(
        function () {
          if (active !== cur) return { ok: false, superseded: true };
          setState({
            playing: true,
            needsPlay: false,
            error: state.error === "no-video" ? "no-video" : "",
          });
          emit("play");
          return { ok: true, needsPlay: false };
        },
        function (err) {
          if (active !== cur) return { ok: false, superseded: true };
          if (isBlocked(err)) {
            setState({ playing: false, needsPlay: true, error: "" });
            emit("needs-play");
            return { ok: false, needsPlay: true };
          }
          setState({ playing: false, needsPlay: false, error: "play-failed" });
          emit("error", { message: String((err && err.message) || err || "") });
          return {
            ok: false,
            needsPlay: false,
            error: String((err && err.message) || err),
          };
        }
      ),
      PLAY_TIMEOUT_MS,
      "play_timeout"
    );
  }

  function fadeOutActive(cur) {
    if (!cur) return Promise.resolve();
    if (cur.backend === "native" || cur.backend === "external") {
      try {
        if (cur.backend === "native") {
          var ar = nativeBridge();
          if (ar && typeof ar.playerPause === "function") ar.playerPause();
        }
      } catch (eN) {}
      return Promise.resolve();
    }
    if (!cur.el) return Promise.resolve();
    var ms =
      cur.opts && cur.opts.fadeOutMs != null
        ? Number(cur.opts.fadeOutMs)
        : cur.kind === "audio"
          ? DEFAULT_FADE_OUT
          : 0;
    var from = 1;
    try {
      from = typeof cur.el.volume === "number" ? cur.el.volume : 1;
    } catch (e) {}
    if (!(ms > 0) || cur.kind !== "audio") {
      try {
        cur.el.pause();
      } catch (e2) {}
      return Promise.resolve();
    }
    return fadeVolume(cur.el, from, 0, ms).then(function () {
      try {
        cur.el.pause();
      } catch (e3) {}
    });
  }

  function playNative(url, opts) {
    var ar = nativeBridge();
    if (!ar || typeof ar.playerPlay !== "function") {
      return playWebView(url, opts);
    }
    var nativeUrl =
      String(
        (opts && (opts.nativeSrc || opts.nativeUrl || opts.locator)) || ""
      ).trim() || url;
    var fallbackUrl = String((opts && (opts.httpUrl || opts.src)) || url).trim();
    if (fallbackUrl === nativeUrl) fallbackUrl = url;
    var srtNativeSrcs = Array.isArray(opts && opts.srtNativeSrcs)
      ? opts.srtNativeSrcs.map(String).filter(Boolean)
      : [];
    var srtSrcs = Array.isArray(opts && opts.srtSrcs)
      ? opts.srtSrcs.map(String).filter(Boolean)
      : [];
    var srtUrl = String(
      (opts && (opts.srtNativeSrc || opts.srtSrc || "")) || ""
    ).trim();
    if (!srtUrl && srtNativeSrcs.length) srtUrl = srtNativeSrcs[0];
    if (!srtUrl && srtSrcs.length) srtUrl = srtSrcs[0];
    var tracks = Array.isArray(opts && opts.tracks) ? opts.tracks : [];
    var payload = {
      url: nativeUrl,
      nativeUrl: nativeUrl,
      fallbackUrl: fallbackUrl !== nativeUrl ? fallbackUrl : "",
      httpUrl: fallbackUrl,
      src: url,
      srtUrl: srtUrl,
      srtSrc: String((opts && opts.srtSrc) || "").trim(),
      srtNativeSrc: String((opts && opts.srtNativeSrc) || "").trim(),
      srtSrcs: srtSrcs,
      srtNativeSrcs: srtNativeSrcs,
      srtUrls: srtNativeSrcs.length
        ? srtNativeSrcs.concat(srtSrcs)
        : srtSrcs.length
          ? srtSrcs
          : srtUrl
            ? [srtUrl]
            : [],
      tracks: tracks,
      startMs: Math.max(0, Math.floor(Number(opts && opts.startMs) || 0)),
      rate: Number(opts && opts.rate) > 0 ? Number(opts.rate) : 1,
    };
    nativeClock = {
      positionMs: payload.startMs,
      durationMs: 0,
      rate: payload.rate,
      ready: false,
      fullscreen: true,
      url: url,
    };
    var cur = {
      el: makeNativeShim(),
      kind: "video",
      url: url,
      owner: opts.owner || null,
      ownsEl: false,
      opts: opts,
      backend: "native",
    };
    active = cur;
    setState({
      active: true,
      playing: false,
      needsPlay: false,
      kind: "video",
      url: url,
      owner: cur.owner,
      error: "",
      backend: "native",
    });
    emit("load");
    try {
      var res = ar.playerPlay(JSON.stringify(payload));
      var parsed = typeof res === "string" ? JSON.parse(res || "{}") : res || {};
      if (parsed && parsed.ok === false) {
        setState({ playing: false, error: parsed.error || "native-failed", backend: "native" });
        emit("error", { message: parsed.error || "native-failed" });
        return Promise.resolve({ ok: false, error: parsed.error || "native-failed" });
      }
    } catch (e) {
      setState({ playing: false, error: "native-failed", backend: "native" });
      emit("error", { message: String((e && e.message) || e) });
      return Promise.resolve({ ok: false, error: "native-failed" });
    }
    /* Playing / ready arrive via onNativePlayerEvent. */
    return Promise.resolve({ ok: true, needsPlay: false, backend: "native" });
  }

  function playExternal(url, opts) {
    var ar = nativeBridge();
    var abs = url;
    try {
      if (root.ClevertreeBuiltins && ClevertreeBuiltins.ext && ClevertreeBuiltins.ext.absolute) {
        abs = ClevertreeBuiltins.ext.absolute(url);
      }
    } catch (e0) {}
    var opened = false;
    if (ar && typeof ar.openExternal === "function") {
      try {
        var res = ar.openExternal(abs || url);
        var parsed = typeof res === "string" ? JSON.parse(res || "{}") : res || {};
        opened = !!(parsed && parsed.ok);
      } catch (e1) {}
    }
    if (!opened) {
      try {
        var ext = root.ClevertreeBuiltins && ClevertreeBuiltins.ext;
        if (ext) {
          var mode = "intent";
          try {
            var pref = ext.readPref && ext.readPref();
            if (pref && pref.mode) mode = pref.mode;
          } catch (e2) {}
          var href =
            mode === "vlc" && ext.vlcUrl
              ? ext.vlcUrl(url)
              : ext.intentUrl
                ? ext.intentUrl(url)
                : url;
          if (href) {
            var a = document.createElement("a");
            a.href = href;
            a.target = "_blank";
            a.rel = "noopener";
            (document.body || document.documentElement).appendChild(a);
            a.click();
            if (a.parentNode) a.parentNode.removeChild(a);
            opened = true;
          }
        }
      } catch (e3) {}
    }
    var cur = {
      el: null,
      kind: detectKind(url, opts.kind),
      url: url,
      owner: opts.owner || null,
      ownsEl: false,
      opts: opts,
      backend: "external",
    };
    active = cur;
    setState({
      active: true,
      playing: opened,
      needsPlay: false,
      kind: cur.kind,
      url: url,
      owner: cur.owner,
      error: opened ? "" : "external-failed",
      backend: "external",
    });
    emit(opened ? "play" : "error");
    return Promise.resolve({
      ok: opened,
      needsPlay: false,
      backend: "external",
      error: opened ? "" : "external-failed",
    });
  }

  function onNativePlayerEvent(ev) {
    ev = ev || {};
    if (!active || active.backend !== "native") return;
    nativeClock.positionMs = Number(ev.positionMs) || 0;
    nativeClock.durationMs = Number(ev.durationMs) || 0;
    nativeClock.rate = Number(ev.rate) > 0 ? Number(ev.rate) : 1;
    nativeClock.ready = !!ev.ready;
    nativeClock.fullscreen = ev.fullscreen !== false;
    if (ev.url) {
      nativeClock.url = String(ev.url);
      /* Host RTP live-edge retune updates primary url without a new play(). */
      setState({ url: String(ev.url) });
      if (active) active.url = String(ev.url);
    }
    var type = String(ev.type || "");
    if (type === "play" || type === "ready") {
      setState({
        playing: true,
        needsPlay: false,
        error: "",
        backend: "native",
      });
      emit(type === "ready" ? "play" : "play");
    } else if (type === "pause") {
      setState({ playing: false, backend: "native" });
      emit("pause");
    } else if (type === "ended") {
      setState({ playing: false, backend: "native" });
      emit("ended");
      var cb = active.opts && active.opts.onended;
      if (typeof cb === "function") {
        try {
          cb();
        } catch (e) {}
      } else {
        teardown("ended");
      }
    } else if (type === "stop") {
      if (active && active.backend === "native") {
        active = null;
        setState({
          active: false,
          playing: false,
          needsPlay: false,
          kind: "",
          url: "",
          owner: null,
          error: "",
          backend: "",
        });
        emit("stop", { reason: "native-stop" });
      }
    } else if (type === "spu") {
      if (typeof ev.spuTrack === "number" && ev.spuTrack < 0) lastSpuLabel = "Off";
      else if (ev.spuCount > 0) lastSpuLabel = "On";
      emit("spu", {
        spuTrack: ev.spuTrack,
        spuCount: ev.spuCount,
      });
    } else if (type === "error") {
      setState({
        playing: false,
        error: ev.error || "media-error",
        backend: "native",
      });
      emit("error", { message: ev.error || "media-error" });
      /* Native stall-exit emits error then stop; if stop is missed, tear down. */
      if (String(ev.error || "") === "stall" && active && active.backend === "native") {
        teardown("stall");
      }
    } else if (type === "seek") {
      emit("seek", {
        positionMs: nativeClock.positionMs,
        durationMs: nativeClock.durationMs,
      });
    } else if (type === "time") {
      emit("time", {
        positionMs: nativeClock.positionMs,
        durationMs: nativeClock.durationMs,
      });
    } else if (type === "load") {
      emit("load");
    }
  }

  function shouldSuspendForVideo(cur, incomingOpts) {
    if (!cur || cur.kind !== "audio") return false;
    if (!incomingOpts || incomingOpts.kind !== "video") return false;
    var role = cur.opts && cur.opts.role;
    return role === "lobby" || role === "background";
  }

  function parkSuspended(cur) {
    suspended = cur;
    setState({ suspended: true });
    emit("suspend", { prevOwner: cur.owner, prevUrl: cur.url });
  }

  function clearSuspended(destroy) {
    var cur = suspended;
    suspended = null;
    setState({ suspended: false });
    if (destroy && cur) destroyEl(cur);
  }

  function restoreSuspended() {
    if (!suspended) return Promise.resolve({ ok: false });
    var cur = suspended;
    suspended = null;
    setState({ suspended: false });
    active = cur;
    wireElement(cur);
    setState({
      active: true,
      playing: false,
      needsPlay: false,
      kind: cur.kind,
      url: cur.url,
      owner: cur.owner,
      error: "",
    });
    emit("resume-suspended", { owner: cur.owner, url: cur.url });
    var targetVol =
      cur.opts && cur.opts.volume != null ? clamp01(cur.opts.volume) : 1;
    var fadeIn =
      cur.opts && cur.opts.fadeInMs != null
        ? Number(cur.opts.fadeInMs)
        : DEFAULT_FADE_IN;
    try {
      cur.el.volume = 0;
    } catch (e) {}
    return tryPlay(cur).then(function (res) {
      if (!res || !res.ok) return res;
      return fadeVolume(cur.el, 0, targetVol, fadeIn).then(function () {
        return res;
      });
    });
  }

  function teardown(reason, opts) {
    opts = opts || {};
    var cur = active;
    if (!cur) {
      if (!opts.keepSuspended && reason !== "replaced") {
        return restoreSuspended();
      }
      return Promise.resolve();
    }
    try {
      var ytHost = document.getElementById("ct-youtube-iframe");
      if (ytHost && ytHost.parentNode) ytHost.parentNode.removeChild(ytHost);
    } catch (eYt) {}
    try {
      exitCssFullscreen();
    } catch (eFs) {}
    if (lastFsEmit) {
      lastFsEmit = false;
      emit("fullscreen_exit");
    }
    active = null;
    var prevOwner = cur.owner;
    var prevUrl = cur.url;
    var doRestore =
      !opts.keepSuspended &&
      reason !== "replaced" &&
      reason !== "suspend";

    return fadeOutActive(cur).then(function () {
      destroyEl(cur);
      setState({
        active: false,
        playing: false,
        needsPlay: false,
        kind: "",
        url: "",
        owner: null,
        error: "",
      });
      emit("stop", {
        reason: reason || "stop",
        prevOwner: prevOwner,
        prevUrl: prevUrl,
      });
      if (doRestore) return restoreSuspended();
      return { ok: true };
    });
  }

  /** [pre]: an Audio already buffering [url] (see preload), adopted instead of a new one. */
  function playWebView(url, opts, pre) {
    var kind = detectKind(url, opts.kind);
    opts.kind = kind;
    var el;
    var ownsEl = true;
    if (kind === "video") {
      el = document.createElement("video");
      el.playsInline = true;
      el.setAttribute("playsinline", "");
      el.controls = opts.controls !== false;
      /* auto: TV WebViews (esp. Fire) often stall at HAVE_METADATA with
       * preload=metadata + remote MP4; auto starts buffering for play(). */
      el.preload = opts.preload != null ? String(opts.preload) : "auto";
      /* Only set CORS mode when caller asks — many CDNs lack ACAO and
       * anonymous mode would block decode entirely. Tracks use blob: URLs. */
      if (opts.crossOrigin) el.crossOrigin = opts.crossOrigin;
      if (opts.poster) el.poster = opts.poster;
      var host = pickVideoHost(opts);
      var cinema = host && host.id === "ct-media-cinema";
      host.appendChild(el);
      if (cinema) {
        layoutCinemaVideo(el, host);
      } else {
        el.style.cssText =
          "display:block;width:100%;max-height:70vh;background:#000";
      }
      if (cinema || opts.fullscreen || opts.presentation === "cinema") {
        /* Defer FS until we have frames — avoids black native FS on TV. */
        function onReadyFs() {
          if (!(active && active.el === el)) return;
          if (cinema) layoutCinemaVideo(el, host);
          enterCssFullscreen(el);
        }
        el.addEventListener("loadeddata", onReadyFs, false);
        el.addEventListener("loadedmetadata", onReadyFs, false);
        el.addEventListener(
          "playing",
          function onPlayingFs() {
            try {
              el.removeEventListener("playing", onPlayingFs);
            } catch (eP) {}
            onReadyFs();
          },
          false
        );
      }
    } else if (pre) {
      el = pre;
    } else {
      el = new Audio();
      el.preload = "auto";
      if (opts.crossOrigin) el.crossOrigin = opts.crossOrigin;
    }
    el.loop = !!opts.loop;
    if (opts.muted) el.muted = true;
    var targetVol =
      opts.volume != null ? clamp01(opts.volume) : kind === "audio" ? 1 : 1;
    var fadeIn =
      opts.fadeInMs != null
        ? Number(opts.fadeInMs)
        : kind === "audio"
          ? DEFAULT_FADE_IN
          : 0;
    try {
      el.volume = fadeIn > 0 && kind === "audio" ? 0 : targetVol;
    } catch (eVol) {}
    /* Re-assigning src would restart a preload's buffering. */
    if (el !== pre) el.src = url;

    var cur = {
      el: el,
      kind: kind,
      url: url,
      owner: opts.owner || null,
      ownsEl: ownsEl,
      opts: opts,
      backend: "webview",
    };
    active = cur;
    wireElement(cur);
    setState({
      active: true,
      playing: false,
      needsPlay: false,
      kind: kind,
      url: url,
      owner: cur.owner,
      error: "",
      backend: "webview",
    });
    emit("load");

    var tracksReady =
      kind === "video" && opts.tracks && opts.tracks.length
        ? attachTracks(el, opts.tracks)
        : Promise.resolve();

    return tracksReady.then(function () {
      return tryPlay(cur).then(function (res) {
        if (!res || !res.ok || !(fadeIn > 0) || kind !== "audio") return res;
        return fadeVolume(el, 0, targetVol, fadeIn, opts.crossfadeMs > 0 ? "in" : null).then(function () {
          return res;
        });
      });
    });
  }

  function audioReady(el) {
    return !!el && el.readyState >= 3; /* HAVE_FUTURE_DATA */
  }

  function releaseAudio(el) {
    try {
      el.pause();
      el.removeAttribute("src");
      if (typeof el.load === "function") el.load();
    } catch (e) {}
  }

  /**
   * Start buffering [url] in a hidden Audio so the next play(url) (crossfade or not) starts
   * without a network gap. One preload at a time: another url replaces and releases it.
   */
  function preload(url, opts) {
    url = String(url || "").trim();
    var co = (opts && opts.crossOrigin) || "";
    if (!url || typeof Audio === "undefined") return false;
    if (preloaded && preloaded.url === url && preloaded.crossOrigin === co && !preloaded.el.error) return true;
    cancelPreload();
    var el;
    try {
      el = new Audio();
      el.preload = "auto";
      if (co) el.crossOrigin = co;
      el.src = url;
      if (typeof el.load === "function") el.load();
    } catch (e) {
      return false;
    }
    preloaded = { url: url, el: el, crossOrigin: co };
    return true;
  }

  function cancelPreload() {
    var p = preloaded;
    preloaded = null;
    if (p) releaseAudio(p.el);
  }

  function preloadedUrl() {
    return preloaded ? preloaded.url : "";
  }

  /** The preloaded element for [url], now owned by the caller; any other (or failed) preload is released. */
  function takePreload(url, opts) {
    var p = preloaded;
    preloaded = null;
    if (!p) return null;
    if (p.url === url && p.crossOrigin === ((opts && opts.crossOrigin) || "") && !p.el.error) return p.el;
    releaseAudio(p.el);
    return null;
  }

  /** Resolves once [el] can play (or errors), or after [ms] regardless. */
  function waitAudioReady(el, ms) {
    return new Promise(function (resolve) {
      if (audioReady(el) || !(ms > 0)) return resolve();
      var done = false;
      var timer = setTimeout(finish, ms);
      function finish() {
        if (done) return;
        done = true;
        clearTimeout(timer);
        try {
          el.removeEventListener("canplay", finish);
          el.removeEventListener("error", finish);
        } catch (e) {}
        resolve();
      }
      try {
        el.addEventListener("canplay", finish);
        el.addEventListener("error", finish);
      } catch (e1) {}
    });
  }

  /** Audio → audio with `crossfadeMs`: the outgoing in-page track keeps playing while it fades. */
  function canCrossfade(cur, opts, kind) {
    return (
      opts.crossfadeMs > 0 &&
      kind === "audio" &&
      !!cur &&
      cur.backend === "webview" &&
      cur.kind === "audio" &&
      !!cur.el &&
      !cur.el.paused
    );
  }

  /**
   * Detach [cur] without the stop/teardown path: it no longer drives state or `onended`, fades
   * out over [ms] on its own, then is destroyed. Its owner gets no "stop" (it is starting the
   * next track itself).
   */
  function fadeAwayDetached(cur, ms) {
    try {
      cur.el.onended = null;
      cur.el.onpause = null;
      cur.el.onplay = null;
      cur.el.onerror = null;
      cur.el.onloadedmetadata = null;
    } catch (e) {}
    var from = 1;
    try {
      from = typeof cur.el.volume === "number" ? cur.el.volume : 1;
    } catch (e1) {}
    fadeVolume(cur.el, from, 0, ms, "out").then(function () {
      destroyEl(cur);
    });
  }

  function isYoutubeUrl(url) {
    try {
      var wt = root.ClevertreeWatchTogether;
      if (wt && typeof wt.isYoutubeUrl === "function") return !!wt.isYoutubeUrl(url);
    } catch (e) {}
    var s = String(url || "");
    return /youtube\.com|youtu\.be|vnd\.youtube:/i.test(s);
  }

  function youtubeVideoId(url) {
    try {
      var wt = root.ClevertreeWatchTogether;
      if (wt && typeof wt.youtubeVideoId === "function") {
        return String(wt.youtubeVideoId(url) || "");
      }
    } catch (e) {}
    return "";
  }

  function readYoutubePlayerMode() {
    try {
      var wt = root.ClevertreeWatchTogether;
      if (wt && wt.readPrefs) {
        return String(wt.readPrefs().youtubePlayer || "external");
      }
    } catch (e) {}
    return "external";
  }

  /** Local YouTube only — never watch-together cast. */
  function playYoutube(url, opts) {
    opts = opts || {};
    var mode = String(opts.youtubePlayer || readYoutubePlayerMode() || "external");
    var id = youtubeVideoId(url);
    var watchUrl =
      id
        ? "https://www.youtube.com/watch?v=" + encodeURIComponent(id)
        : String(url || "");
    if (mode !== "webview") {
      /* Nova-style: hand off to YouTube app / system handler. */
      return playExternal(watchUrl, Object.assign({}, opts, { kind: "video" }));
    }
    /* In-app IFrame embed (Referer via base URL). */
    return playYoutubeIframe(watchUrl, id, opts);
  }

  function playYoutubeIframe(watchUrl, videoId, opts) {
    opts = opts || {};
    if (typeof document === "undefined") {
      return Promise.resolve({ ok: false, error: "no-dom" });
    }
    var host = document.getElementById("ct-youtube-iframe");
    if (!host) {
      host = document.createElement("div");
      host.id = "ct-youtube-iframe";
      host.setAttribute("data-ct-media-stage", "youtube");
      host.style.cssText =
        "position:fixed;inset:0;z-index:2147483645;background:#000;display:flex;" +
        "align-items:center;justify-content:center";
      document.body.appendChild(host);
    }
    host.innerHTML = "";
    var close = document.createElement("button");
    close.type = "button";
    close.textContent = "Close";
    close.style.cssText =
      "position:absolute;top:12px;right:12px;z-index:2;padding:8px 12px;cursor:pointer";
    close.onclick = function () {
      try {
        if (host.parentNode) host.parentNode.removeChild(host);
      } catch (e) {}
      stop();
    };
    var frame = document.createElement("iframe");
    frame.allow = "accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture";
    frame.allowFullscreen = true;
    frame.style.cssText = "width:min(100vw,960px);height:min(56.25vw,540px);max-width:100%;border:0";
    var vid = videoId || youtubeVideoId(watchUrl);
    frame.src =
      "https://www.youtube.com/embed/" +
      encodeURIComponent(vid || "") +
      "?enablejsapi=1&playsinline=1&rel=0";
    /* loadDataWithBaseURL equivalent for referrer: use youtube embed with origin param */
    try {
      frame.referrerPolicy = "strict-origin-when-cross-origin";
    } catch (e0) {}
    host.appendChild(frame);
    host.appendChild(close);
    host.style.display = "flex";

    var cur = {
      el: null,
      kind: "video",
      url: watchUrl,
      owner: opts.owner || null,
      ownsEl: false,
      opts: opts,
      backend: "youtube_iframe",
    };
    active = cur;
    setState({
      active: true,
      playing: true,
      needsPlay: false,
      kind: "video",
      url: watchUrl,
      owner: cur.owner,
      error: "",
      backend: "youtube_iframe",
    });
    emit("load");
    emit("play");
    return Promise.resolve({ ok: true, backend: "youtube_iframe", videoId: vid });
  }

  /**
   * Start playback. Prior media is faded out; lobby audio under video is
   * soft-suspended and restored when video ends/stops.
   */
  function play(url, opts) {
    opts = opts || {};
    url = String(url || "").trim();
    if (!url) return Promise.resolve({ ok: false, error: "no-url" });
    if (typeof document === "undefined") {
      return Promise.resolve({ ok: false, error: "no-dom" });
    }

    /* YouTube: local playlist/preview only — never native cinema / WT cast. */
    if (isYoutubeUrl(url) || (opts.network && opts.network.kind === "youtube")) {
      return playYoutube(url, opts);
    }

    var kind = detectKind(url, opts.kind);
    opts.kind = kind;
    var seq = ++playSeq;
    var pre = takePreload(url, opts);
    if (kind !== "audio" && pre) {
      releaseAudio(pre);
      pre = null;
    }

    /* The outgoing track plays on (at full volume) while the preload catches up, then the fade
     * runs over what is left. A newer play()/stop() in the meantime wins. */
    if (pre && !audioReady(pre) && canCrossfade(active, opts, kind)) {
      var t0 = nowMs();
      return waitAudioReady(pre, Math.min(PRELOAD_WAIT_MAX_MS, opts.crossfadeMs / 2)).then(function () {
        if (seq !== playSeq) {
          releaseAudio(pre);
          return { ok: false, superseded: true };
        }
        opts.crossfadeMs = Math.max(250, opts.crossfadeMs - (nowMs() - t0));
        return startPlay(url, opts, kind, pre);
      });
    }
    return startPlay(url, opts, kind, pre);
  }

  function startPlay(url, opts, kind, pre) {
    var prep = Promise.resolve();
    if (canCrossfade(active, opts, kind)) {
      var outgoing = active;
      active = null;
      fadeAwayDetached(outgoing, opts.crossfadeMs);
      if (opts.fadeInMs == null) opts.fadeInMs = opts.crossfadeMs;
    } else if (active) {
      if (shouldSuspendForVideo(active, opts)) {
        var parking = active;
        active = null;
        prep = fadeOutActive(parking).then(function () {
          parkSuspended(parking);
          setState({
            active: false,
            playing: false,
            needsPlay: false,
            kind: "",
            url: "",
            owner: null,
            error: "",
            backend: "",
          });
          emit("stop", {
            reason: "suspend",
            prevOwner: parking.owner,
            prevUrl: parking.url,
          });
        });
      } else {
        if (opts.role === "lobby") clearSuspended(true);
        prep = teardown("replaced", { keepSuspended: true });
      }
    } else if (opts.role === "lobby") {
      clearSuspended(true);
    }

    return prep.then(function () {
      var backend = normalizeBackend(opts.backend) || readPlayerBackend();
      /* Audio / lobby always stays in-page HTMLMediaElement. */
      if (kind !== "video") backend = "webview";
      if (backend === "native" && !nativePlayerReady()) backend = "webview";
      /* RTP tune-in always uses native when available. */
      if (/^rtp:\/\//i.test(url) && nativePlayerReady()) backend = "native";
      if (backend === "native") return playNative(url, opts);
      if (backend === "external") return playExternal(url, opts);
      return playWebView(url, opts, pre);
    });
  }

  /** Call from a user gesture after needsPlay (or to resume after pause). */
  function resume() {
    if (!active) return Promise.resolve({ ok: false, error: "no-active" });
    if (active.backend === "native") {
      try {
        var ar = nativeBridge();
        if (ar && typeof ar.playerResume === "function") ar.playerResume();
        setState({ playing: true, needsPlay: false });
        emit("play");
        return Promise.resolve({ ok: true, needsPlay: false });
      } catch (e) {
        return Promise.resolve({ ok: false, error: "native-resume" });
      }
    }
    if (active.backend === "external") {
      return Promise.resolve({ ok: !!state.playing });
    }
    return tryPlay(active);
  }

  function pause() {
    if (!active) return;
    if (active.backend === "native") {
      try {
        var ar = nativeBridge();
        if (ar && typeof ar.playerPause === "function") ar.playerPause();
      } catch (e) {}
      setState({ playing: false });
      emit("pause");
      return;
    }
    if (active.backend === "external") return;
    try {
      active.el.pause();
    } catch (e2) {}
  }

  function seek(ms) {
    ms = Math.max(0, Math.floor(Number(ms) || 0));
    if (!active) return false;
    if (active.backend === "native") {
      try {
        var ar = nativeBridge();
        if (ar && typeof ar.playerSeek === "function") ar.playerSeek(ms);
        nativeClock.positionMs = ms;
        emit("seek", { positionMs: ms });
        return true;
      } catch (e) {
        return false;
      }
    }
    if (!active.el) return false;
    try {
      active.el.currentTime = ms / 1000;
      return true;
    } catch (e2) {
      return false;
    }
  }

  function setPlaybackRate(r) {
    r = Number(r);
    if (!(r > 0)) r = 1;
    if (!active) return r;
    if (active.backend === "native") {
      try {
        var ar = nativeBridge();
        if (ar && typeof ar.playerSetRate === "function") ar.playerSetRate(r);
        nativeClock.rate = r;
      } catch (e) {}
      return r;
    }
    try {
      if (active.el) active.el.playbackRate = r;
    } catch (e2) {}
    return r;
  }

  function getPositionMs() {
    if (active && active.backend === "native") return nativeClock.positionMs || 0;
    try {
      if (active && active.el && isFinite(active.el.currentTime)) {
        return Math.floor(active.el.currentTime * 1000);
      }
    } catch (e) {}
    return 0;
  }

  /** Set active media volume (0–1). Updates opts so fade/resume keep the level. */
  function setVolume(level) {
    var v = clamp01(level);
    if (!active || !active.el) return v;
    try {
      if (!active.opts) active.opts = {};
      active.opts.volume = v;
      active.el.volume = v;
    } catch (e) {}
    emit("volume", { volume: v });
    return v;
  }

  function getVolume() {
    if (active && active.el && typeof active.el.volume === "number") {
      return clamp01(active.el.volume);
    }
    if (active && active.opts && active.opts.volume != null) {
      return clamp01(active.opts.volume);
    }
    return 1;
  }

  function stop() {
    playSeq++;
    cancelPreload();
    return teardown("stop");
  }

  function stopWithin(rootEl) {
    if (!active || !rootEl) return false;
    var owner = active.owner;
    var inside = false;
    try {
      inside =
        (owner && owner.nodeType === 1 && rootEl.contains(owner)) ||
        (active.el && rootEl.contains(active.el));
    } catch (e) {}
    if (inside) {
      playSeq++;
      cancelPreload();
      teardown("closed");
      return true;
    }
    return false;
  }

  function ensureFsStyle() {
    if (document.getElementById("ct-media-fs-style")) return;
    var s = document.createElement("style");
    s.id = "ct-media-fs-style";
    s.textContent =
      "video.ct-media-fs{position:fixed!important;inset:0!important;width:100vw!important;height:100vh!important;" +
      "max-height:none!important;z-index:2147483646!important;background:#000!important;object-fit:contain!important}" +
      ".ct-media-fs-backdrop{position:fixed;inset:0;z-index:2147483645;background:#000;border:0;padding:0;margin:0}";
    (document.head || document.documentElement).appendChild(s);
  }

  var fsChangeBound = false;
  var lastFsEmit = false;

  function exitCssFullscreen() {
    if (!active || !active.el) return;
    try {
      active.el.classList.remove("ct-media-fs");
    } catch (e) {}
    var bak = document.querySelector(".ct-media-fs-backdrop");
    if (bak && bak.parentNode) bak.parentNode.removeChild(bak);
    var cinema = document.getElementById("ct-media-cinema");
    if (cinema) {
      try {
        cinema.removeAttribute("data-ct-fs");
      } catch (e3) {}
    }
  }

  function isFullscreen() {
    if (!active) return false;
    if (active.backend === "native") return !!nativeClock.fullscreen || !!state.playing || !!state.active;
    if (!active.el) return false;
    var el = active.el;
    try {
      if (document.fullscreenElement === el) return true;
      if (document.webkitFullscreenElement === el) return true;
    } catch (e) {}
    try {
      if (el.classList && el.classList.contains("ct-media-fs")) return true;
    } catch (e2) {}
    try {
      var cinema = document.getElementById("ct-media-cinema");
      if (
        cinema &&
        cinema.getAttribute("data-ct-fs") === "1" &&
        cinema.contains(el)
      ) {
        return true;
      }
    } catch (e3) {}
    return false;
  }

  function emitFullscreenState() {
    var on = isFullscreen();
    if (on === lastFsEmit) return;
    lastFsEmit = on;
    emit(on ? "fullscreen" : "fullscreen_exit");
  }

  function ensureFsChangeListener() {
    if (fsChangeBound || typeof document === "undefined") return;
    fsChangeBound = true;
    function onFsChange() {
      emitFullscreenState();
    }
    try {
      document.addEventListener("fullscreenchange", onFsChange);
      document.addEventListener("webkitfullscreenchange", onFsChange);
    } catch (e) {}
  }

  function enterCssFullscreen(el) {
    if (!el) return false;
    ensureFsStyle();
    ensureFsChangeListener();
    try {
      var cinema = document.getElementById("ct-media-cinema");
      var inCinema = !!(cinema && cinema.contains && cinema.contains(el));
      /*
       * Android TV WebView: a full-screen CSS backdrop + position:fixed on
       * <video> often punches a black hole over the hardware video surface
       * (audio keeps playing; screencap/user see black). Cinema stage alone
       * paints frames correctly — no backdrop, no ct-media-fs class.
       */
      if (inCinema || isTvShell()) {
        if (!cinema) cinema = cinemaHost();
        if (el.parentNode !== cinema) cinema.appendChild(el);
        cinema.setAttribute("data-ct-fs", "1");
        el.classList.remove("ct-media-fs");
        layoutCinemaVideo(el, cinema);
        var stale = document.querySelector(".ct-media-fs-backdrop");
        if (stale && stale.parentNode) stale.parentNode.removeChild(stale);
        emitFullscreenState();
        return true;
      }
      if (!document.querySelector(".ct-media-fs-backdrop")) {
        var bak = document.createElement("button");
        bak.type = "button";
        bak.className = "ct-media-fs-backdrop";
        bak.setAttribute("aria-label", "Exit fullscreen");
        bak.onclick = function () {
          exitFullscreen();
        };
        (document.body || document.documentElement).appendChild(bak);
      }
      el.classList.add("ct-media-fs");
      emitFullscreenState();
      return true;
    } catch (e2) {
      return false;
    }
  }

  /**
   * Enter fullscreen only (no-op if already FS).
   * TV WebViews: native requestFullscreen often paints black while audio
   * continues in the float — use CSS full-bleed instead.
   */
  function enterFullscreen() {
    if (!active || active.kind !== "video") return false;
    if (active.backend === "native") {
      nativeClock.fullscreen = true;
      emitFullscreenState();
      return true;
    }
    ensureFsChangeListener();
    if (isFullscreen()) return true;
    var el = active.el;
    if (isTvShell()) {
      return enterCssFullscreen(el);
    }
    try {
      if (el.requestFullscreen) {
        var p = el.requestFullscreen();
        if (p && typeof p.then === "function") {
          p.then(function () {
            emitFullscreenState();
          }).catch(function () {
            enterCssFullscreen(el);
          });
        } else {
          emitFullscreenState();
        }
        /* Also apply CSS so we never leave a tiny float if native FS is hollow. */
        enterCssFullscreen(el);
        return true;
      }
      if (el.webkitRequestFullscreen) {
        el.webkitRequestFullscreen();
        enterCssFullscreen(el);
        return true;
      }
      if (el.webkitEnterFullscreen) {
        el.webkitEnterFullscreen();
        enterCssFullscreen(el);
        return true;
      }
    } catch (e) {}
    return enterCssFullscreen(el);
  }

  /** Exit fullscreen only (no-op if not FS). */
  function exitFullscreen() {
    if (active && active.backend === "native") {
      nativeClock.fullscreen = false;
      emitFullscreenState();
      return true;
    }
    if (!active || !active.el) {
      exitCssFullscreen();
      lastFsEmit = false;
      return true;
    }
    if (!isFullscreen()) return true;
    try {
      if (document.fullscreenElement && document.exitFullscreen) {
        document.exitFullscreen();
      } else if (document.webkitFullscreenElement && document.webkitExitFullscreen) {
        document.webkitExitFullscreen();
      }
    } catch (e) {}
    exitCssFullscreen();
    emitFullscreenState();
    return true;
  }

  /** Toggle fullscreen (UI button). */
  function fullscreen() {
    if (!active || active.kind !== "video") return false;
    if (isFullscreen()) return exitFullscreen();
    return enterFullscreen();
  }

  function subscribe(fn) {
    if (typeof fn !== "function") return function () {};
    listeners.push(fn);
    return function () {
      var i = listeners.indexOf(fn);
      if (i >= 0) listeners.splice(i, 1);
    };
  }

  function isActiveFor(owner, url) {
    if (!active) return false;
    if (owner && active.owner !== owner) return false;
    if (url && active.url !== url) return false;
    return true;
  }

  function getElement() {
    return active ? active.el : null;
  }

  return {
    play: play,
    preload: preload,
    cancelPreload: cancelPreload,
    preloadedUrl: preloadedUrl,
    resume: resume,
    pause: pause,
    seek: seek,
    stop: stop,
    stopWithin: stopWithin,
    fullscreen: fullscreen,
    enterFullscreen: enterFullscreen,
    exitFullscreen: exitFullscreen,
    isFullscreen: isFullscreen,
    setVolume: setVolume,
    getVolume: getVolume,
    setPlaybackRate: setPlaybackRate,
    getPositionMs: getPositionMs,
    subscribe: subscribe,
    isActiveFor: isActiveFor,
    getState: snapshot,
    getElement: getElement,
    detectKind: detectKind,
    readPlayerBackend: readPlayerBackend,
    writePlayerBackend: writePlayerBackend,
    cyclePlayerBackend: cyclePlayerBackend,
    playerBackendLabel: playerBackendLabel,
    readVideoScale: readVideoScale,
    writeVideoScale: writeVideoScale,
    cycleVideoScale: cycleVideoScale,
    videoScaleLabel: videoScaleLabel,
    cycleSpu: cycleSpu,
    getSpuLabel: getSpuLabel,
    nativePlayerReady: nativePlayerReady,
    onNativePlayerEvent: onNativePlayerEvent,
    PLAYER_BACKEND_KEY: PLAYER_BACKEND_KEY,
    VIDEO_SCALE_KEY: VIDEO_SCALE_KEY,
    BACKEND_ORDER: BACKEND_ORDER,
    SCALE_ORDER: SCALE_ORDER,
  };
});

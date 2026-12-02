/**
 * Header / corner chat button + fullscreen (or dockable) in-page panel.
 * Thin position-only shell — dock chrome lives inside ClevertreeRoom.
 * Edge docks leave the underlying page scrollable and clickable.
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory(
      root.CleverTreeRoom,
      root.CleverTreeChannelRoute,
      root.CleverTreeContextTags
    );
  } else {
    root.ClevertreeChatLauncher = factory(
      root.CleverTreeRoom,
      root.CleverTreeChannelRoute,
      root.CleverTreeContextTags
    );
  }
})(typeof self !== "undefined" ? self : this, function (Room, Route, Tags) {
  "use strict";

  function tr(key, vars) {
    try {
      var api =
        (typeof self !== "undefined" && self.ClevertreeI18n) ||
        (typeof window !== "undefined" && window.ClevertreeI18n) ||
        null;
      if (api && typeof api.t === "function") return api.t(key, vars);
    } catch (e) {}
    var fb =
      (typeof self !== "undefined" && self.ClevertreeI18nFallback) ||
      (typeof window !== "undefined" && window.ClevertreeI18nFallback) ||
      null;
    var k = String(key || "");
    var val = fb && typeof fb[k] === "string" ? fb[k] : k;
    return val.replace(/\{(\w+)\}/g, function (m, name) {
      return vars && vars[name] != null ? String(vars[name]) : m;
    });
  }

  var DOCK_KEY = "clevertree.chat.dock";
  var DOCK_SIZE_KEY = "clevertree.chat.dockSize.v1";
  var VALID_DOCKS = ["fullscreen", "right", "left", "bottom", "top"];
  var DEFAULT_SIDE_W = 420;
  var DEFAULT_TB_H = 480;
  var MIN_SIDE = 280;
  var MIN_TB = 200;

  var state = {
    open: false,
    dock: "fullscreen",
    api: null,
    host: null,
    resizeHandle: null,
    btn: null,
    opts: {},
    sizes: { left: 0, right: 0, top: 0, bottom: 0 },
  };

  function readDock() {
    try {
      var d = localStorage.getItem(DOCK_KEY);
      if (VALID_DOCKS.indexOf(d) >= 0) return d;
    } catch (e) {}
    return "fullscreen";
  }

  function writeDock(d) {
    try {
      localStorage.setItem(DOCK_KEY, d);
    } catch (e) {}
  }

  function readSizes() {
    try {
      var raw = localStorage.getItem(DOCK_SIZE_KEY);
      if (!raw) return;
      var j = JSON.parse(raw);
      if (!j || typeof j !== "object") return;
      ["left", "right", "top", "bottom"].forEach(function (k) {
        var n = Number(j[k]);
        if (n > 0) state.sizes[k] = n;
      });
    } catch (e) {}
  }

  function writeSizes() {
    try {
      localStorage.setItem(DOCK_SIZE_KEY, JSON.stringify(state.sizes));
    } catch (e) {}
  }

  /** Viewport allowlist for dock edges. */
  function allowedDocks() {
    var w = window.innerWidth || 1024;
    var h = window.innerHeight || 768;
    var landscape = w > h;
    var shortH = h <= 560 || (landscape && h <= 560);
    var narrow = w <= 899;
    if (shortH || (landscape && narrow)) {
      return ["left", "right", "fullscreen"];
    }
    if (narrow && !landscape) {
      return ["top", "bottom", "fullscreen"];
    }
    return VALID_DOCKS.slice();
  }

  function coerceDock(dock) {
    var d = VALID_DOCKS.indexOf(dock) >= 0 ? dock : "fullscreen";
    var allow = allowedDocks();
    if (allow.indexOf(d) >= 0) return d;
    if (allow.indexOf("bottom") >= 0) return "bottom";
    if (allow.indexOf("right") >= 0) return "right";
    return allow[0] || "fullscreen";
  }

  function defaultSizeFor(dock) {
    if (dock === "left" || dock === "right") {
      return Math.min(DEFAULT_SIDE_W, Math.floor((window.innerWidth || 1024) * 0.9));
    }
    if (dock === "top" || dock === "bottom") {
      return Math.min(DEFAULT_TB_H, Math.floor((window.innerHeight || 768) * 0.48));
    }
    return 0;
  }

  function clampSize(dock, px) {
    var w = window.innerWidth || 1024;
    var h = window.innerHeight || 768;
    if (dock === "left" || dock === "right") {
      return Math.max(MIN_SIDE, Math.min(Math.floor(w * 0.9), Math.round(px)));
    }
    if (dock === "top" || dock === "bottom") {
      return Math.max(MIN_TB, Math.min(Math.floor(h * 0.85), Math.round(px)));
    }
    return 0;
  }

  function applyScrollLock() {
    var root = document.documentElement;
    if (state.open && state.dock === "fullscreen") {
      root.classList.add("ct-chat-open");
      root.classList.add("ct-chat-fullscreen");
    } else {
      root.classList.remove("ct-chat-fullscreen");
      if (state.open) root.classList.add("ct-chat-open");
      else root.classList.remove("ct-chat-open");
    }
  }

  function applyHostSize() {
    if (!state.host) return;
    var dock = state.dock;
    state.host.setAttribute("data-dock", dock);
    state.host.style.width = "";
    state.host.style.height = "";
    if (dock === "fullscreen") return;
    var px = state.sizes[dock] || defaultSizeFor(dock);
    px = clampSize(dock, px);
    state.sizes[dock] = px;
    if (dock === "left" || dock === "right") {
      state.host.style.width = px + "px";
    } else {
      state.host.style.height = px + "px";
    }
  }

  function setDockSize(partial) {
    var dock = state.dock;
    if (dock === "fullscreen") return;
    if (partial && (dock === "left" || dock === "right") && partial.width != null) {
      state.sizes[dock] = clampSize(dock, partial.width);
    }
    if (partial && (dock === "top" || dock === "bottom") && partial.height != null) {
      state.sizes[dock] = clampSize(dock, partial.height);
    }
    writeSizes();
    applyHostSize();
  }

  function setDock(pos, opts) {
    var next = coerceDock(pos);
    if (VALID_DOCKS.indexOf(next) < 0) return;
    state.dock = next;
    writeDock(next);
    if (state.host) {
      state.host.setAttribute("data-dock", next);
      state.host.setAttribute("aria-modal", next === "fullscreen" ? "true" : "false");
    }
    applyScrollLock();
    applyHostSize();
    syncResizeHandle();
    if (state.api && typeof state.api.setDock === "function") {
      try {
        state.api.setDock(next, {
          allowed: allowedDocks(),
          nonDockable: false,
        });
      } catch (e) {}
    } else if (state.open && opts && opts.remount) {
      mountRoom(state.opts);
    }
  }

  function ensureShell(opts) {
    injectStyles();
    readSizes();
    if (state.host) return state.host;
    var host = document.createElement("div");
    host.className = "ct-chat-dock";
    host.setAttribute("data-dock", state.dock);
    host.setAttribute("role", "dialog");
    host.setAttribute("aria-modal", state.dock === "fullscreen" ? "true" : "false");
    host.setAttribute("aria-label", tr("launcher.dockAria"));
    host.hidden = true;
    host.innerHTML =
      '<div class="ct-chat-dock-resize" data-role="dock-resize" hidden aria-hidden="true"></div>' +
      '<div class="ct-chat-dock-body" data-role="room"></div>';
    document.body.appendChild(host);
    state.resizeHandle = host.querySelector('[data-role="dock-resize"]');
    wireResizeHandle(state.resizeHandle);
    state.host = host;
    return host;
  }

  function syncResizeHandle() {
    var handle = state.resizeHandle;
    if (!handle || !state.host) return;
    var dock = state.dock;
    var show = state.open && dock !== "fullscreen";
    handle.hidden = !show;
    handle.setAttribute("aria-hidden", show ? "false" : "true");
    handle.setAttribute("data-edge", dock);
  }

  function wireResizeHandle(handle) {
    if (!handle || handle.getAttribute("data-bound")) return;
    handle.setAttribute("data-bound", "1");
    handle.addEventListener("dblclick", function (ev) {
      ev.preventDefault();
      var dock = state.dock;
      if (dock === "fullscreen") return;
      state.sizes[dock] = defaultSizeFor(dock);
      writeSizes();
      applyHostSize();
    });
    handle.addEventListener("pointerdown", function (ev) {
      if (ev.button != null && ev.button !== 0) return;
      var dock = state.dock;
      if (dock === "fullscreen") return;
      ev.preventDefault();
      var startX = ev.clientX;
      var startY = ev.clientY;
      var start =
        state.sizes[dock] ||
        (dock === "left" || dock === "right"
          ? state.host.getBoundingClientRect().width
          : state.host.getBoundingClientRect().height);
      try {
        handle.setPointerCapture(ev.pointerId);
      } catch (e) {}
      document.documentElement.classList.add("ct-chat-resizing");

      function onMove(e) {
        var dx = e.clientX - startX;
        var dy = e.clientY - startY;
        var next = start;
        if (dock === "right") next = start - dx;
        else if (dock === "left") next = start + dx;
        else if (dock === "bottom") next = start - dy;
        else if (dock === "top") next = start + dy;
        state.sizes[dock] = clampSize(dock, next);
        applyHostSize();
      }
      function onUp(e) {
        document.documentElement.classList.remove("ct-chat-resizing");
        try {
          handle.releasePointerCapture(e.pointerId);
        } catch (err) {}
        handle.removeEventListener("pointermove", onMove);
        handle.removeEventListener("pointerup", onUp);
        handle.removeEventListener("pointercancel", onUp);
        writeSizes();
      }
      handle.addEventListener("pointermove", onMove);
      handle.addEventListener("pointerup", onUp);
      handle.addEventListener("pointercancel", onUp);
    });
  }

  function mountRoom(opts) {
    if (!Room || !Room.mount) return;
    var host = ensureShell(opts);
    var root = host.querySelector('[data-role="room"]');
    var route =
      Route && Route.routeForUrl
        ? Route.routeForUrl(opts.url || location.href, {
            topicId: opts.topicId,
            channel: opts.channel,
            title: opts.title,
          })
        : {
            channel: opts.channel || "#web",
            title: opts.title || "Clevertree Chat",
            topicId: opts.topicId != null ? opts.topicId : null,
            domain: opts.domain || "",
          };
    var ctx = {};
    if (route.topicId !== null && route.topicId !== undefined) ctx.topicId = route.topicId;
    if (route.domain) ctx.domain = route.domain;
    if (opts.collectionId) ctx.collection = opts.collectionId;
    if (state.api && state.api.destroy) {
      try {
        state.api.destroy();
      } catch (e) {}
    }
    root.innerHTML = "";
    var topic = String(route.channel || "").replace(/^#/, "");
    var apiBase = opts.apiBase || "https://api.clevertree.chat";
    var mirrors = opts.mirrors;
    if (!mirrors || !mirrors.length) {
      var wsHost = apiBase.replace(/^https:/, "wss:").replace(/^http:/, "ws:");
      mirrors = [
        wsHost + "/api/chat/ws?topic=" + encodeURIComponent(topic),
        "wss://api.clevertree.chat/api/chat/ws?topic=" + encodeURIComponent(topic),
        "wss://pub1.relaygateway.net/chat/ws?topic=" + encodeURIComponent(topic),
      ];
    }
    var siOpenId = "";
    try {
      var shareQ = new URLSearchParams(location.search || "");
      siOpenId = String(shareQ.get("si") || opts.siOpenId || "").trim();
    } catch (eSi) {
      siOpenId = String(opts.siOpenId || "").trim();
    }
    state.api = Room.mount(root, {
      mode: state.dock === "fullscreen" ? "page" : "embed",
      dock: state.dock,
      shell: "web",
      channel: route.channel,
      title: route.title,
      context: ctx,
      collectionId: opts.collectionId,
      topics: opts.topics || [],
      siteChannels: opts.siteChannels || [],
      siteOrigin: opts.siteOrigin || location.origin,
      showNetworker: false,
      showGather: false,
      apiBase: apiBase,
      wsUrl: opts.wsUrl || mirrors[0],
      mirrors: mirrors,
      placeholder: opts.placeholder,
      placeholderCollapsed: opts.placeholderCollapsed,
      starters: opts.starters,
      channelThemeUrl: opts.channelThemeUrl,
      /* Product-host deep link: ?si=slug opens SI panel + matching detail tab. */
      siOpenId: siOpenId,
      aiOpen: !!siOpenId || !!opts.aiOpen,
      onDockClose: close,
      onDockChange: function (pos) {
        setDock(pos);
      },
      getAllowedDocks: allowedDocks,
    });
    if (state.api && typeof state.api.setDock === "function") {
      state.api.setDock(state.dock, {
        allowed: allowedDocks(),
        nonDockable: false,
      });
    }
  }

  function onKeydown(ev) {
    if (ev.key === "Escape" && state.open) {
      close();
    }
  }

  function onViewportChange() {
    if (!state.open) return;
    var next = coerceDock(state.dock);
    if (next !== state.dock) setDock(next);
    else {
      applyHostSize();
      if (state.api && typeof state.api.setDock === "function") {
        state.api.setDock(state.dock, {
          allowed: allowedDocks(),
          nonDockable: false,
        });
      }
    }
  }

  function open(opts) {
    opts = Object.assign({}, state.opts || {}, opts || {});
    state.opts = opts;
    readSizes();
    state.dock = coerceDock(opts.dock || readDock() || "fullscreen");
    if (opts.dock) writeDock(state.dock);
    injectStyles();
    var host = ensureShell(opts);
    host.setAttribute("data-dock", state.dock);
    host.setAttribute("aria-modal", state.dock === "fullscreen" ? "true" : "false");
    host.hidden = false;
    host.removeAttribute("hidden");
    applyHostSize();
    applyScrollLock();
    syncResizeHandle();
    document.addEventListener("keydown", onKeydown);
    window.addEventListener("resize", onViewportChange);
    window.addEventListener("orientationchange", onViewportChange);
    if (!state.api || opts.forceRemount) {
      mountRoom(opts);
    } else if (typeof state.api.setDock === "function") {
      state.api.setDock(state.dock, {
        allowed: allowedDocks(),
        nonDockable: false,
      });
    }
    state.open = true;
    applyScrollLock();
    syncResizeHandle();
    syncBtn();
    try {
      var fab = host.querySelector('[data-role="menu-fab"]');
      if (fab) fab.focus();
    } catch (e) {}
  }

  function close() {
    if (state.host) {
      state.host.hidden = true;
      state.host.setAttribute("hidden", "");
    }
    state.open = false;
    applyScrollLock();
    syncResizeHandle();
    document.removeEventListener("keydown", onKeydown);
    window.removeEventListener("resize", onViewportChange);
    window.removeEventListener("orientationchange", onViewportChange);
    syncBtn();
  }

  function toggle(opts) {
    if (state.open) close();
    else open(opts);
  }

  function syncBtn() {
    if (state.btn) {
      state.btn.setAttribute("aria-pressed", state.open ? "true" : "false");
      state.btn.classList.toggle("is-open", state.open);
      if (state.btn.getAttribute("data-ct-chat-toggle") === "1") {
        state.btn.setAttribute(
          "aria-label",
          state.open ? tr("launcher.close") : tr("launcher.open")
        );
        state.btn.title = state.open ? tr("launcher.close") : tr("launcher.chat");
      }
    }
    try {
      document.dispatchEvent(
        new CustomEvent("clevertree-chat:openchange", {
          detail: { open: !!state.open, dock: state.dock },
        })
      );
    } catch (e) {}
    if (typeof state.opts.onOpenChange === "function") {
      try {
        state.opts.onOpenChange(!!state.open);
      } catch (e2) {}
    }
  }

  function injectStyles() {
    var s = document.getElementById("ct-chat-launcher-css");
    if (!s) {
      s = document.createElement("style");
      s.id = "ct-chat-launcher-css";
      document.head.appendChild(s);
    }
    s.textContent =
      /* Scroll lock ONLY for fullscreen — edge docks must leave the page interactive. */
      "html.ct-chat-fullscreen,html.ct-chat-fullscreen body{overflow:hidden!important;}" +
      ".ct-chat-fab{position:fixed;z-index:2147483000;right:1rem;bottom:1rem;width:3rem;height:3rem;border-radius:999px;border:1px solid var(--border, #879c8b);background:var(--mint, var(--commons, #285c46));color:var(--ink-on-accent, #fff);font:600 0.85rem/1 system-ui,sans-serif;cursor:pointer;box-shadow:0 8px 24px #00000033}" +
      ".ct-chat-fab.is-open{filter:brightness(0.9)}" +
      ".ct-chat-dock{position:fixed!important;z-index:2147482900!important;display:flex!important;flex-direction:column;background:var(--canvas, #f2f4ef);border:1px solid var(--border, #c5d0c5);box-shadow:0 12px 40px #00000040;color:var(--text, var(--ink, #23352b));box-sizing:border-box;margin:0!important;pointer-events:auto}" +
      ".ct-chat-dock[hidden]{display:none!important}" +
      '.ct-chat-dock[data-dock="fullscreen"]{inset:0!important;top:0!important;right:0!important;bottom:0!important;left:0!important;width:100vw!important;height:100dvh!important;max-width:none!important;max-height:none!important;border:0;border-radius:0}' +
      '.ct-chat-dock[data-dock="right"]{top:0!important;right:0!important;bottom:0!important;left:auto!important;height:auto!important;max-width:90vw}' +
      '.ct-chat-dock[data-dock="left"]{top:0!important;left:0!important;bottom:0!important;right:auto!important;height:auto!important;max-width:90vw}' +
      '.ct-chat-dock[data-dock="bottom"]{left:0!important;right:0!important;bottom:0!important;top:auto!important;width:auto!important;max-height:85vh}' +
      '.ct-chat-dock[data-dock="top"]{left:0!important;right:0!important;top:0!important;bottom:auto!important;width:auto!important;max-height:85vh}' +
      ".ct-chat-dock-body{flex:1;min-height:0;overflow:hidden;position:relative}" +
      ".ct-chat-dock-body .room,.ct-chat-dock-body .ct-room,.ct-chat-dock-body .ct-room-host{height:100%!important;max-height:100%!important}" +
      ".ct-chat-dock-resize{position:absolute;z-index:5;background:transparent}" +
      ".ct-chat-dock-resize[hidden]{display:none!important}" +
      '.ct-chat-dock[data-dock="right"] .ct-chat-dock-resize{left:0;top:0;bottom:0;width:6px;cursor:ew-resize}' +
      '.ct-chat-dock[data-dock="left"] .ct-chat-dock-resize{right:0;top:0;bottom:0;width:6px;cursor:ew-resize}' +
      '.ct-chat-dock[data-dock="bottom"] .ct-chat-dock-resize{top:0;left:0;right:0;height:6px;cursor:ns-resize}' +
      '.ct-chat-dock[data-dock="top"] .ct-chat-dock-resize{bottom:0;left:0;right:0;height:6px;cursor:ns-resize}' +
      "html.ct-chat-resizing,html.ct-chat-resizing *{cursor:inherit!important;user-select:none!important}";
  }

  function mountButton(selOrEl, opts) {
    injectStyles();
    state.opts = opts || {};
    state.dock = coerceDock(readDock());
    var el =
      typeof selOrEl === "string" ? document.querySelector(selOrEl) : selOrEl;
    if (!el && !state.opts.noFab) {
      el = document.createElement("button");
      el.type = "button";
      el.className = "ct-chat-fab";
      el.textContent = tr("launcher.chat");
      el.setAttribute("aria-label", tr("launcher.open"));
      el.setAttribute("data-ct-chat-toggle", "1");
      document.body.appendChild(el);
    }
    if (el) {
      state.btn = el;
      if (!el.getAttribute("data-ct-bound")) {
        el.setAttribute("data-ct-bound", "1");
        el.addEventListener("click", function () {
          toggle(state.opts);
        });
      }
    }
    syncBtn();
    return {
      open: open,
      close: close,
      toggle: toggle,
      isOpen: isOpen,
      setDock: setDock,
      setDockSize: setDockSize,
      getDock: function () {
        return state.dock;
      },
      allowedDocks: allowedDocks,
      setOptions: function (o) {
        state.opts = Object.assign({}, state.opts || {}, o || {});
      },
      setButton: function (btn) {
        state.btn = btn || null;
        syncBtn();
      },
    };
  }

  function isOpen() {
    return !!state.open;
  }

  return {
    mountButton: mountButton,
    open: open,
    close: close,
    toggle: toggle,
    isOpen: isOpen,
    setDock: setDock,
    setDockSize: setDockSize,
    allowedDocks: allowedDocks,
    coerceDock: coerceDock,
  };
});

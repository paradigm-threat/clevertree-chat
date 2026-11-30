/**
 * Header / corner chat button + fullscreen (or dockable) in-page panel.
 * Always opens the in-page room. Does not detect or message the extension.
 *
 * Options (also as data-* on a mount host when using custom elements):
 *   channel / data-channel  — this site's IRC channel (required for product
 *                             sites; without it the room falls back to #web).
 *   siteChannels            — optional extra channels listed under "This site"
 *                             in the channel picker (array of "#name" strings).
 *   apiBase / data-api-base — chat host (default https://api.clevertree.chat).
 *   title, topicId, domain, collectionId, siteOrigin, dock, …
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
  var VALID_DOCKS = ["fullscreen", "right", "left", "bottom", "top"];

  var state = {
    open: false,
    dock: "fullscreen",
    api: null,
    host: null,
    btn: null,
    opts: {},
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

  function ensureShell(opts) {
    injectStyles();
    if (state.host) return state.host;
    var host = document.createElement("div");
    host.className = "ct-chat-dock";
    host.setAttribute("data-dock", state.dock);
    host.setAttribute("role", "dialog");
    host.setAttribute("aria-modal", "true");
    host.setAttribute("aria-label", tr("launcher.dockAria"));
    host.hidden = true;
    host.innerHTML =
      '<div class="ct-chat-dock-bar">' +
      '<span class="ct-chat-dock-title">' +
      tr("launcher.dockTitle") +
      "</span>" +
      '<div class="ct-chat-dock-actions">' +
      '<button type="button" data-dock-pos="fullscreen" title="' +
      tr("launcher.fullscreen") +
      '">⛶</button>' +
      '<button type="button" data-dock-pos="left" title="' +
      tr("launcher.dockLeft") +
      '">◂</button>' +
      '<button type="button" data-dock-pos="right" title="' +
      tr("launcher.dockRight") +
      '">▸</button>' +
      '<button type="button" data-dock-pos="bottom" title="' +
      tr("launcher.dockBottom") +
      '">▾</button>' +
      '<button type="button" data-dock-pos="top" title="' +
      tr("launcher.dockTop") +
      '">▴</button>' +
      '<button type="button" data-role="close" aria-label="' +
      tr("launcher.close") +
      '">×</button>' +
      "</div></div>" +
      '<div class="ct-chat-dock-body" data-role="room"></div>';
    document.body.appendChild(host);
    host.querySelector('[data-role="close"]').addEventListener("click", function (ev) {
      ev.preventDefault();
      ev.stopPropagation();
      close();
    });
    var btns = host.querySelectorAll("[data-dock-pos]");
    for (var i = 0; i < btns.length; i++) {
      btns[i].addEventListener("click", function (ev) {
        var btn = ev.currentTarget;
        if (btn.disabled) return;
        var pos = btn.getAttribute("data-dock-pos");
        if (!pos || VALID_DOCKS.indexOf(pos) < 0) return;
        state.dock = pos;
        writeDock(pos);
        host.setAttribute("data-dock", pos);
        syncDockButtons();
        if (state.open) mountRoom(state.opts);
      });
    }
    state.host = host;
    syncDockButtons();
    return host;
  }

  function syncDockButtons() {
    if (!state.host) return;
    var btns = state.host.querySelectorAll("[data-dock-pos]");
    for (var i = 0; i < btns.length; i++) {
      var btn = btns[i];
      var pos = btn.getAttribute("data-dock-pos");
      var active = pos === state.dock;
      btn.disabled = active;
      btn.setAttribute("aria-pressed", active ? "true" : "false");
      if (pos === "fullscreen") {
        btn.title = active
          ? tr("launcher.fullscreen") + " (current)"
          : tr("launcher.fullscreen");
      }
    }
  }

  function mountRoom(opts) {
    if (!Room || !Room.mount) return;
    var host = ensureShell(opts);
    var root = host.querySelector('[data-role="room"]');
    root.innerHTML = "";
    var route =
      Route && Route.routeForUrl
        ? Route.routeForUrl(opts.url || location.href, {
            topicId: opts.topicId,
            channel: opts.channel,
            title: opts.title,
          })
        : {
            // Universal = Clevertree Chat website room (#web)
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
    state.api = Room.mount(root, {
      mode: state.dock === "fullscreen" ? "page" : "embed",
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
      wsUrl:
        opts.wsUrl ||
        mirrors[0],
      mirrors: mirrors,
      placeholder: opts.placeholder,
      placeholderCollapsed: opts.placeholderCollapsed,
      starters: opts.starters,
      channelThemeUrl: opts.channelThemeUrl,
    });
  }

  function onKeydown(ev) {
    if (ev.key === "Escape" && state.open) {
      close();
    }
  }

  function open(opts) {
    opts = Object.assign({}, state.opts || {}, opts || {});
    state.opts = opts;
    // Explicit dock from the caller wins and becomes the sticky preference.
    // Default remains viewport-fill fullscreen (in-page overlay — not F11).
    state.dock = opts.dock || readDock() || "fullscreen";
    if (VALID_DOCKS.indexOf(state.dock) < 0) state.dock = "fullscreen";
    if (opts.dock) writeDock(state.dock);
    injectStyles();
    var host = ensureShell(opts);
    host.setAttribute("data-dock", state.dock);
    host.hidden = false;
    host.removeAttribute("hidden");
    syncDockButtons();
    document.documentElement.classList.add("ct-chat-open");
    document.addEventListener("keydown", onKeydown);
    mountRoom(opts);
    state.open = true;
    syncBtn();
    try {
      host.querySelector('[data-role="close"]').focus();
    } catch (e) {}
  }

  function close() {
    if (state.host) {
      // display:flex!important on .ct-chat-dock beats the UA [hidden] rule
      // unless we also force display:none!important (see injectStyles).
      state.host.hidden = true;
      state.host.setAttribute("hidden", "");
    }
    document.documentElement.classList.remove("ct-chat-open");
    document.removeEventListener("keydown", onKeydown);
    state.open = false;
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
          detail: { open: !!state.open },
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
    // Always refresh so cache-busted reloads pick up close/fullscreen fixes
    // even if an older injection already created the style tag.
    s.textContent =
      "html.ct-chat-open,html.ct-chat-open body{overflow:hidden!important;}" +
      ".ct-chat-fab{position:fixed;z-index:2147483000;right:1rem;bottom:1rem;width:3rem;height:3rem;border-radius:999px;border:1px solid var(--border, #879c8b);background:var(--mint, var(--commons, #285c46));color:var(--ink-on-accent, #fff);font:600 0.85rem/1 system-ui,sans-serif;cursor:pointer;box-shadow:0 8px 24px #00000033}" +
      ".ct-chat-fab.is-open{filter:brightness(0.9)}" +
      // In-page overlay (not browser F11). !important beats host preflight/resets.
      ".ct-chat-dock{position:fixed!important;z-index:2147482900!important;display:flex!important;flex-direction:column;background:var(--canvas, #f2f4ef);border:1px solid var(--border, #c5d0c5);box-shadow:0 12px 40px #00000040;color:var(--text, var(--ink, #23352b));box-sizing:border-box;margin:0!important}" +
      // display:flex!important above would otherwise ignore the UA [hidden] rule.
      ".ct-chat-dock[hidden]{display:none!important}" +
      '.ct-chat-dock[data-dock="fullscreen"]{inset:0!important;top:0!important;right:0!important;bottom:0!important;left:0!important;width:100vw!important;height:100dvh!important;max-width:none!important;max-height:none!important;border:0;border-radius:0}' +
      '.ct-chat-dock[data-dock="right"]{top:0!important;right:0!important;bottom:0!important;left:auto!important;width:min(420px,100vw)!important;height:auto!important}' +
      '.ct-chat-dock[data-dock="left"]{top:0!important;left:0!important;bottom:0!important;right:auto!important;width:min(420px,100vw)!important;height:auto!important}' +
      '.ct-chat-dock[data-dock="bottom"]{left:0!important;right:0!important;bottom:0!important;top:auto!important;height:min(48vh,520px)!important;width:auto!important}' +
      '.ct-chat-dock[data-dock="top"]{left:0!important;right:0!important;top:0!important;bottom:auto!important;height:min(48vh,520px)!important;width:auto!important}' +
      ".ct-chat-dock-bar{display:flex;align-items:center;justify-content:space-between;gap:0.5rem;padding:0.45rem 0.7rem;border-bottom:1px solid var(--border, #c5d0c5);background:var(--surface, var(--surface-raised, #e5ece5));font:600 0.85rem system-ui,sans-serif;flex-shrink:0}" +
      ".ct-chat-dock-actions{display:flex;align-items:center;gap:0.15rem}" +
      ".ct-chat-dock-actions button{border:0;background:transparent;cursor:pointer;font-size:1rem;padding:0.35rem 0.45rem;color:inherit;min-width:2.5rem;min-height:2.5rem;border-radius:6px}" +
      ".ct-chat-dock-actions button:hover{background:var(--surface-hover, #00000014)}" +
      ".ct-chat-dock-actions button:disabled{opacity:0.35;cursor:default;pointer-events:none}" +
      ".ct-chat-dock-actions button:disabled:hover{background:transparent}" +
      ".ct-chat-dock-body{flex:1;min-height:0;overflow:hidden}" +
      ".ct-chat-dock-body .room,.ct-chat-dock-body .ct-room,.ct-chat-dock-body .ct-room-host{height:100%!important;max-height:100%!important}";
  }

  function mountButton(selOrEl, opts) {
    injectStyles();
    state.opts = opts || {};
    state.dock = readDock();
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
  };
});

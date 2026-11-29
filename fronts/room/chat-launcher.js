/**
 * Header / corner chat button + fullscreen (or dockable) in-page panel.
 * Always opens the in-page room. Does not detect or message the extension.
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
    host.querySelector('[data-role="close"]').onclick = function () {
      close();
    };
    var btns = host.querySelectorAll("[data-dock-pos]");
    for (var i = 0; i < btns.length; i++) {
      btns[i].onclick = function (ev) {
        var pos = ev.currentTarget.getAttribute("data-dock-pos");
        state.dock = pos;
        writeDock(pos);
        host.setAttribute("data-dock", pos);
      };
    }
    state.host = host;
    return host;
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
    state.dock = opts.dock || readDock();
    var host = ensureShell(opts);
    host.setAttribute("data-dock", state.dock);
    host.hidden = false;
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
    if (state.host) state.host.hidden = true;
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
    if (document.getElementById("ct-chat-launcher-css")) return;
    var s = document.createElement("style");
    s.id = "ct-chat-launcher-css";
    s.textContent =
      "html.ct-chat-open{overflow:hidden}" +
      ".ct-chat-fab{position:fixed;z-index:2147483000;right:1rem;bottom:1rem;width:3rem;height:3rem;border-radius:999px;border:1px solid var(--border, #879c8b);background:var(--mint, var(--commons, #285c46));color:var(--ink-on-accent, #fff);font:600 0.85rem/1 system-ui,sans-serif;cursor:pointer;box-shadow:0 8px 24px #00000033}" +
      ".ct-chat-fab.is-open{filter:brightness(0.9)}" +
      ".ct-chat-dock{position:fixed;z-index:2147482900;display:flex;flex-direction:column;background:var(--canvas, #f2f4ef);border:1px solid var(--border, #c5d0c5);box-shadow:0 12px 40px #00000040;color:var(--text, var(--ink, #23352b))}" +
      '.ct-chat-dock[data-dock="fullscreen"]{inset:0;width:100vw;height:100dvh;max-width:none;border:0;border-radius:0}' +
      '.ct-chat-dock[data-dock="right"]{top:0;right:0;bottom:0;width:min(420px,100vw)}' +
      '.ct-chat-dock[data-dock="left"]{top:0;left:0;bottom:0;width:min(420px,100vw)}' +
      '.ct-chat-dock[data-dock="bottom"]{left:0;right:0;bottom:0;height:min(48vh,520px)}' +
      '.ct-chat-dock[data-dock="top"]{left:0;right:0;top:0;height:min(48vh,520px)}' +
      ".ct-chat-dock-bar{display:flex;align-items:center;justify-content:space-between;gap:0.5rem;padding:0.45rem 0.7rem;border-bottom:1px solid var(--border, #c5d0c5);background:var(--surface, var(--surface-raised, #e5ece5));font:600 0.85rem system-ui,sans-serif}" +
      ".ct-chat-dock-actions{display:flex;align-items:center;gap:0.15rem}" +
      ".ct-chat-dock-actions button{border:0;background:transparent;cursor:pointer;font-size:1rem;padding:0.35rem 0.45rem;color:inherit;min-width:2.5rem;min-height:2.5rem;border-radius:6px}" +
      ".ct-chat-dock-actions button:hover{background:var(--surface-hover, #00000014)}" +
      ".ct-chat-dock-body{flex:1;min-height:0;overflow:hidden}" +
      ".ct-chat-dock-body .room,.ct-chat-dock-body .ct-room,.ct-chat-dock-body .ct-room-host{height:100%}";
    document.head.appendChild(s);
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

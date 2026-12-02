/**
 * Mounts the live Clevertree room into #room-root on clevertree.chat pages.
 * Share links keep working: ?c=flashback&si=slug (legacy /chat?… redirects to /).
 * data-channel on #room-root sets the page default (#web when absent).
 */
(function () {
  "use strict";

  var root = document.getElementById("room-root");
  if (!root || !window.CleverTreeRoom) return;
  var q = new URLSearchParams(location.search);
  var channelFromUrl = !!(q.get("c") || q.get("channel"));
  var channelRaw = q.get("c") || q.get("channel") || root.getAttribute("data-channel") || "web";
  var channel = String(channelRaw).trim();
  if (channel.charAt(0) !== "#") channel = "#" + channel;
  root.setAttribute("data-channel", channel);
  var siOpenId = q.get("si") || "";
  var lang = q.get("lang") || q.get("locale") || "";
  var dir = q.get("dir") || "";
  var title = q.get("title") || (channel === "#web" ? "Clevertree Chat" : "Clevertree");
  var h = location.hostname;
  var sameOrigin = h === "api.clevertree.chat" || h === "127.0.0.1" || h === "localhost";
  var API = sameOrigin ? location.origin : "https://api.clevertree.chat";
  var topic = channel.replace(/^#/, "");
  var wsProto = location.protocol === "https:" ? "wss:" : "ws:";
  var localWs = wsProto + "//" + location.host + "/api/chat/ws?topic=" + encodeURIComponent(topic);
  var prodWs = "wss://api.clevertree.chat/api/chat/ws?topic=" + encodeURIComponent(topic);

  function focusComposer() {
    var frame = document.getElementById("room");
    if (frame && frame.scrollIntoView) frame.scrollIntoView({ block: "start" });
    var ta = root.querySelector('textarea, [data-role="draft"]');
    if (ta && ta.focus) ta.focus();
  }

  function mountRoom() {
    window.CleverTreeRoom.mount(root, {
      /* Framed inside site chrome: "page" mode would restyle <body> and <html dir>. */
      mode: "embed",
      channel: channel,
      /* ?c= / ?channel= must not be overridden by last-joined memory. */
      restoreChannel: !channelFromUrl,
      title: title,
      context: {},
      showNetworker: false,
      apiBase: API,
      aiOpen: !!siOpenId || channel.toLowerCase() === "#flashback",
      siOpenId: siOpenId,
      lang: lang,
      dir: dir,
      wsUrl: sameOrigin ? localWs : prodWs,
      mirrors: sameOrigin
        ? [localWs]
        : [prodWs, "wss://pub1.relaygateway.net/chat/ws?topic=" + encodeURIComponent(topic)],
    });
    if (location.hash === "#room") setTimeout(focusComposer, 0);
  }

  document.querySelectorAll('a[href="#room"]').forEach(function (a) {
    a.addEventListener("click", function (ev) {
      ev.preventDefault();
      if (history.replaceState) history.replaceState(null, "", "#room");
      focusComposer();
    });
  });

  if (window.ClevertreeI18n && window.ClevertreeI18n.ensure) {
    window.ClevertreeI18n.ensure({ lang: lang, dir: dir }).then(mountRoom).catch(mountRoom);
  } else {
    mountRoom();
  }
})();

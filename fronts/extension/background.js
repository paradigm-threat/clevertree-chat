/**
 * Clevertree Chat — side panel + page handshake + Networker batch SW + identity hub.
 */
importScripts("networker-batch.js");
importScripts("identity-hub.js");

var Identity = self.ClevertreeIdentityHub;
var IDENTITY_KEY = Identity.KEY;

var ALLOWED_IDENTITY_HOSTS = [
  "clevertree.chat",
  "clevertree.net",
  "myproblem.app",
  "flashbackrepository.org",
  "paradigmthreat.net",
  "quizgate.app",
];

chrome.runtime.onInstalled.addListener(function () {
  if (chrome.sidePanel && chrome.sidePanel.setPanelBehavior) {
    chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(function () {});
  }
});

chrome.action.onClicked.addListener(async function (tab) {
  if (!chrome.sidePanel || !tab || tab.windowId == null) return;
  try {
    await chrome.sidePanel.open({ windowId: tab.windowId });
  } catch (e) {}
});

function openSidePanel(windowId, msg, sendResponse) {
  if (!chrome.sidePanel || windowId == null) {
    sendResponse({ ok: false });
    return;
  }
  chrome.sidePanel
    .open({ windowId: windowId })
    .then(function () {
      var context = {
        type: "clevertree.chat.toggle",
        action: "context",
        url: (msg && msg.url) || "",
      };
      if (msg && msg.channel) context.channel = String(msg.channel);
      if (msg && msg.title) context.title = String(msg.title);
      chrome.runtime.sendMessage(context).catch(function () {});
      sendResponse({ ok: true, action: "open" });
    })
    .catch(function () {
      sendResponse({ ok: false });
    });
}

function handleToggleMessage(msg, sendResponse) {
  var action = (msg && msg.action) || "toggle";
  if (action === "ping") {
    sendResponse({ ok: true, action: "ping" });
    return false;
  }
  if (action === "close") {
    sendResponse({ ok: true, action: "close" });
    return false;
  }
  if (action === "open" || action === "toggle") {
    chrome.tabs.query({ active: true, currentWindow: true }, function (tabs) {
      var t = tabs && tabs[0];
      openSidePanel(t && t.windowId, msg, sendResponse);
    });
    return true;
  }
  sendResponse({ ok: true });
  return false;
}

function externalSenderAllowed(sender) {
  if (!sender || !sender.url) return false;
  try {
    var u = new URL(sender.url);
    var host = String(u.hostname || "").toLowerCase();
    if (
      (u.protocol === "http:" || u.protocol === "https:") &&
      (host === "localhost" || host === "127.0.0.1")
    ) {
      return true;
    }
    if (u.protocol !== "https:") return false;
    for (var i = 0; i < ALLOWED_IDENTITY_HOSTS.length; i++) {
      var s = ALLOWED_IDENTITY_HOSTS[i];
      if (host === s || host.endsWith("." + s)) return true;
    }
    return false;
  } catch (e) {
    return false;
  }
}

function readHub(cb) {
  chrome.storage.local.get(IDENTITY_KEY, function (data) {
    cb(Identity.normalize(data && data[IDENTITY_KEY]));
  });
}

function writeHub(identity, cb) {
  var norm = Identity.normalize(identity);
  var payload = {};
  if (!norm) {
    chrome.storage.local.remove(IDENTITY_KEY, function () {
      if (cb) cb(null);
    });
    return;
  }
  payload[IDENTITY_KEY] = norm;
  chrome.storage.local.set(payload, function () {
    if (cb) cb(norm);
  });
}

function handleIdentityGet(sendResponse) {
  readHub(function (identity) {
    sendResponse({ ok: true, identity: identity });
  });
  return true;
}

function handleIdentityPut(msg, sendResponse) {
  readHub(function (prev) {
    var next = Identity.put(prev, (msg && msg.identity) || msg || {});
    writeHub(next, function (saved) {
      sendResponse({ ok: true, identity: saved });
    });
  });
  return true;
}

function handleRuntimeMessage(msg, sender, sendResponse, external) {
  if (!msg || !msg.type) return false;
  if (msg.type === "clevertree.chat.toggle") {
    return handleToggleMessage(msg, sendResponse);
  }
  if (msg.type === "clevertree.identity.get" || msg.type === "clevertree.identity.put") {
    if (external && !externalSenderAllowed(sender)) {
      sendResponse({ ok: false, error: "forbidden" });
      return false;
    }
    if (msg.type === "clevertree.identity.get") {
      return handleIdentityGet(sendResponse);
    }
    return handleIdentityPut(msg, sendResponse);
  }
  if (external) {
    sendResponse({ ok: false });
  }
  return false;
}

chrome.runtime.onMessage.addListener(function (msg, sender, sendResponse) {
  return handleRuntimeMessage(msg, sender, sendResponse, false);
});

chrome.runtime.onMessageExternal.addListener(function (msg, sender, sendResponse) {
  return handleRuntimeMessage(msg, sender, sendResponse, true);
});

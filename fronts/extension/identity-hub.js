/**
 * Clevertree identity hub helpers (nick + optional saved passphrase).
 * Used by the extension service worker and Node unit tests.
 * Storage key lives in chrome.storage.local (not sync).
 */
(function (root) {
  "use strict";

  var KEY = "clevertree.identity.v1";

  function sanitizeNick(raw) {
    var cleaned = String(raw || "")
      .trim()
      .replace(/\s+/g, "-")
      .slice(0, 32);
    if (!cleaned) return "";
    var first = cleaned.charAt(0).replace(/[^A-Za-z\[\]\\`_^{|}]/g, "n");
    var rest = cleaned.slice(1).replace(/[^A-Za-z0-9\[\]\\`_^{|}-]/g, "");
    return (first + rest).slice(0, 32);
  }

  function normalize(raw) {
    if (!raw || typeof raw !== "object") return null;
    var nick = sanitizeNick(raw.nick || "");
    if (!nick) return null;
    var passphrase = String(raw.passphrase || "");
    var savePass = !!raw.savePass && !!passphrase;
    return {
      nick: nick,
      passphrase: savePass ? passphrase : "",
      savePass: savePass,
      updatedAt: Number(raw.updatedAt) || 0,
    };
  }

  /**
   * Merge an incoming put into the previous hub record.
   * clearPass: true drops the saved passphrase while keeping nick.
   */
  function put(prev, incoming) {
    if (!incoming || typeof incoming !== "object") return normalize(prev);
    var nick = sanitizeNick(incoming.nick || "");
    if (!nick) return normalize(prev);
    var next = {
      nick: nick,
      passphrase: "",
      savePass: false,
      updatedAt: Date.now(),
    };
    if (incoming.clearPass) {
      return next;
    }
    var hasNewPass =
      incoming.passphrase != null && String(incoming.passphrase).length > 0;
    if (hasNewPass) {
      next.passphrase = String(incoming.passphrase);
      next.savePass = true;
      return next;
    }
    var prevN = normalize(prev);
    if (prevN && prevN.nick.toLowerCase() === nick.toLowerCase()) {
      next.passphrase = prevN.passphrase;
      next.savePass = prevN.savePass;
    }
    return next;
  }

  /**
   * Blank-only seed: if localNick is set, return null (leave alone).
   * Otherwise return hub nick (+ passphrase when local has none).
   */
  function seedLocal(localNick, localPassphrase, hub) {
    if (sanitizeNick(localNick || "")) return null;
    var h = normalize(hub);
    if (!h) return null;
    var out = { nick: h.nick, savePass: false, passphrase: "" };
    if (h.savePass && h.passphrase && !String(localPassphrase || "")) {
      out.passphrase = h.passphrase;
      out.savePass = true;
    }
    return out;
  }

  var api = {
    KEY: KEY,
    sanitizeNick: sanitizeNick,
    normalize: normalize,
    put: put,
    seedLocal: seedLocal,
  };

  root.ClevertreeIdentityHub = api;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
})(
  typeof globalThis !== "undefined"
    ? globalThis
    : typeof self !== "undefined"
      ? self
      : this
);

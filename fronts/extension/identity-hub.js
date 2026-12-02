/**
 * Clevertree identity hub helpers (nick + remember-device flag).
 * Used by the extension service worker and Node unit tests.
 * Storage key lives in chrome.storage.local (not sync).
 *
 * Never stores passphrases — remember-device means passkey/session on the host.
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
    /* Legacy hub rows may still have passphrase — strip and ignore. */
    return {
      nick: nick,
      passphrase: "",
      savePass: !!raw.savePass,
      updatedAt: Number(raw.updatedAt) || 0,
    };
  }

  /**
   * Merge an incoming put into the previous hub record.
   * Passphrase fields are ignored — never stored.
   * savePass means "remember this device" (passkey/session), not store a password.
   * clearPass alone turns remember off when savePass is omitted.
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
    if (Object.prototype.hasOwnProperty.call(incoming, "savePass")) {
      next.savePass = !!incoming.savePass;
      return next;
    }
    if (incoming.clearPass) {
      next.savePass = false;
      return next;
    }
    var prevN = normalize(prev);
    if (prevN && prevN.nick.toLowerCase() === nick.toLowerCase()) {
      next.savePass = prevN.savePass;
    }
    return next;
  }

  /**
   * Blank-only seed: if localNick is set, return null (leave alone).
   * Never seeds a passphrase — only nick + remember-device flag.
   */
  function seedLocal(localNick, localPassphrase, hub) {
    if (sanitizeNick(localNick || "")) return null;
    var h = normalize(hub);
    if (!h) return null;
    return { nick: h.nick, savePass: !!h.savePass, passphrase: "" };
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

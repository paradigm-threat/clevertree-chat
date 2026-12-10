/**
 * Bare-URL → domain chip helpers (display layer only; never rewrite stored history).
 *
 * Detection (strict):
 * - http(s)://… → link (path optional)
 * - host/path… without scheme → link (path required)
 * - bare domains (example.com, www.example.com) → not a link
 */
(function (root) {
  "use strict";

  var SCHEME_RE = /\bhttps?:\/\/[^\s<>"']+/gi;
  var PATH_RE =
    /\b(?:www\.)?(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}\/[^\s<>"']*/gi;

  function isUnsafeUrl(u) {
    var s = String(u || "")
      .replace(/[\u0000-\u0020\u007f]+/g, "")
      .toLowerCase();
    return /^(javascript|vbscript|data|file):/.test(s);
  }

  function peelTrailingPunct(raw) {
    var s = String(raw || "");
    while (s.length) {
      var last = s.slice(-1);
      if (",.;:".indexOf(last) >= 0) {
        s = s.slice(0, -1);
        continue;
      }
      if (last === ")" && (s.match(/\)/g) || []).length > (s.match(/\(/g) || []).length) {
        s = s.slice(0, -1);
        continue;
      }
      if (last === "]" && (s.match(/\]/g) || []).length > (s.match(/\[/g) || []).length) {
        s = s.slice(0, -1);
        continue;
      }
      break;
    }
    return s;
  }

  function decodeBasicEntities(s) {
    return String(s || "")
      .replace(/&amp;/g, "&")
      .replace(/&quot;/g, '"')
      .replace(/&#39;/g, "'");
  }

  function escAttr(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/"/g, "&quot;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  function escText(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  /**
   * @returns {{ href: string, host: string } | null}
   */
  function acceptUrlCandidate(raw) {
    var peeled = peelTrailingPunct(decodeBasicEntities(raw));
    if (!peeled) return null;
    var href = "";
    if (/^https?:\/\//i.test(peeled)) {
      href = peeled;
    } else if (peeled.indexOf("/") >= 0) {
      // Schemeless requires a path segment (slash after host).
      href = "https://" + peeled;
    } else {
      return null;
    }
    if (isUnsafeUrl(href)) return null;
    var host = "";
    try {
      var u = new URL(href);
      if (u.protocol !== "http:" && u.protocol !== "https:") return null;
      host = String(u.hostname || "")
        .toLowerCase()
        .replace(/^www\./, "");
      if (!host || host.indexOf(".") < 0) return null;
      href = u.toString();
    } catch (e) {
      return null;
    }
    return { href: href, host: host };
  }

  function chipHtml(href, host) {
    return (
      '<a class="ct-tag" data-kind="url" href="' +
      escAttr(href) +
      '" target="_blank" rel="noopener noreferrer">' +
      escText(host) +
      "</a>"
    );
  }

  function replaceInText(text) {
    var s = String(text || "");
    if (!s) return s;
    // Combined matcher: prefer longer scheme matches first by scanning left-to-right
    // with a union that tries scheme before schemeless.
    var union = new RegExp(
      "(?:https?:\\/\\/[^\\s<>\"']+)|(?:(?:www\\.)?(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\\.)+[a-z]{2,}\\/[^\\s<>\"']*)",
      "gi"
    );
    return s.replace(union, function (match) {
      var peeled = peelTrailingPunct(match);
      var trail = match.slice(peeled.length);
      var ok = acceptUrlCandidate(peeled);
      if (!ok) return match;
      return chipHtml(ok.href, ok.host) + trail;
    });
  }

  /** Linkify bare URLs in HTML text nodes only (skip existing tags). */
  function linkifyHtml(html) {
    return String(html || "").replace(/(^|>)([^<]*)/g, function (_m, prefix, text) {
      // Text may still contain &amp; from prior escaping — normalize for matching
      // by working on the literal escaped form (https: is unchanged).
      return prefix + replaceInText(text);
    });
  }

  /** Linkify bare URLs in already-escaped SI/markdown inline text (no tags yet or after stash). */
  function linkifyEscapedText(text) {
    return replaceInText(text);
  }

  root.ClevertreeUrlChips = {
    isUnsafeUrl: isUnsafeUrl,
    acceptUrlCandidate: acceptUrlCandidate,
    linkifyHtml: linkifyHtml,
    linkifyEscapedText: linkifyEscapedText,
    chipHtml: chipHtml,
    peelTrailingPunct: peelTrailingPunct,
  };
})(typeof window !== "undefined" ? window : globalThis);

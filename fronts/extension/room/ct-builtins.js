/**
 * CleverTree SI built-in components (web custom elements) + SI markdown.
 *
 *   <ct-carousel src="/hooks/client/si/showing.json" open="tab" mode="grid"></ct-carousel>
 *   <ct-video src="https://…/movie.mp4" label="Watch"></ct-video>
 *   <ct-playlist src="/hooks/client/lobby/lobby.m3u" autoplay="1" theme="system"></ct-playlist>
 *   <ct-music src="https://clevos-music.b-cdn.net/playlists/lobby.m3u"
 *            catalog="https://clevos-music.b-cdn.net/catalog/browse.jsonl"
 *            open="popup" autoplay="1"></ct-music>
 *     Minimal bar (prev / play-pause / next / expand) + sheet with queue + catalog browser.
 *   <ct-affirm key="the-dream" kind="movie"> …children… </ct-affirm>
 *     Covers (and does not mount) its children until the viewer confirms.
 *     Per-key ack: localStorage clevertree.affirm.v1.<key>. Global opt-out:
 *     clevertree.affirm.disabled.v1 = "1" (ctAffirmDisabled / setCtAffirmDisabled).
 *   <ct-channel channel="#ga-general" label="Join MyProblem Georgia"></ct-channel>
 *     Renders a button that switches the room to that channel (room handles
 *     [data-role="channel-link"] clicks).
 *
 * Playback always goes through ClevertreeMediaController (media-controller.js,
 * load it first). Nothing here autoplays from construction unless the caller
 * is an SI surface that opts in (see ct-video / ct-playlist notes below).
 *
 * ClevertreeSiMarkdown.render(md) → HTML string (raw HTML escaped; only
 * allowlisted ct-* tags pass through, with allowlisted attrs).
 *
 * Maps/weather: <ct-map> / <ct-weather> live in ct-geo.js (loaded with SI builtins).
 * Native host apps mount Compose/SwiftUI MapView + WeatherView — never WebView
 * for those units (room WebView is separate).
 */
(function (root, factory) {
  var api = factory(root);
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  } else {
    root.ClevertreeBuiltins = root.ClevertreeBuiltins || api;
    root.ClevertreeSiMarkdown = root.ClevertreeSiMarkdown || api.SiMarkdown;
  }
})(typeof self !== "undefined" ? self : this, function (root) {
  "use strict";

  function tr(key, vars) {
    try {
      var api = root && root.ClevertreeI18n;
      if (api && typeof api.t === "function") return api.t(key, vars);
    } catch (e) {}
    var fb = root && root.ClevertreeI18nFallback;
    var k = String(key || "");
    var val = fb && typeof fb[k] === "string" ? fb[k] : k;
    return val.replace(/\{(\w+)\}/g, function (m, name) {
      return vars && vars[name] != null ? String(vars[name]) : m;
    });
  }

  /* ------------------------------------------------------------------ */
  /* Shared helpers                                                     */
  /* ------------------------------------------------------------------ */

  var cfg = { siteOrigin: "" };

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function MC() {
    return root.ClevertreeMediaController || null;
  }

  /** Resolve a URL against the nearest [data-ct-site-origin], cfg, or page origin. */
  function resolveUrl(u, el) {
    u = String(u || "").trim();
    if (!u) return "";
    var origin = "";
    try {
      var holder = el && el.closest ? el.closest("[data-ct-site-origin]") : null;
      if (holder) origin = holder.getAttribute("data-ct-site-origin") || "";
    } catch (e) {}
    origin = origin || cfg.siteOrigin || "";
    if (!origin && root.location) origin = root.location.origin || "";
    try {
      return new URL(u, origin ? origin.replace(/\/?$/, "/") : undefined).toString();
    } catch (e2) {
      return u;
    }
  }

  function isUnsafeUrl(u) {
    var s = String(u || "").replace(/[\u0000-\u0020\u007f]+/g, "").toLowerCase();
    return /^(javascript|vbscript|data|file):/.test(s);
  }

  /* ------------------------------------------------------------------ */
  /* Markdown                                                           */
  /* ------------------------------------------------------------------ */

  var CT_TAGS = [
    "ct-carousel",
    "ct-video",
    "ct-playlist",
    "ct-music",
    "ct-affirm",
    "ct-channel",
    "ct-health",
    "ct-mail",
    "ct-mcp-auth",
    "ct-map",
    "ct-weather",
  ];
  var CT_ATTRS = {
    src: 1,
    open: 1,
    mode: 1,
    theme: 1,
    label: 1,
    autoplay: 1,
    "data-autoplay": 1,
    poster: 1,
    title: 1,
    tracks: 1,
    subtitles: 1,
    "setup-href": 1,
    catalog: 1,
    schedule: 1,
    "library-src": 1,
    // ct-affirm
    key: 1,
    body: 1,
    confirm: 1,
    kind: 1,
    // ct-channel
    channel: 1,
    // ct-map / ct-weather
    size: 1,
    lat: 1,
    lon: 1,
    search: 1,
    place: 1,
    units: 1,
    view: 1,
    refresh: 1,
  };
  // One regex for open, self-closing and close tags (group 1 = "/" for close).
  var CT_TAG_RE =
    /<(\/?)(ct-carousel|ct-video|ct-playlist|ct-music|ct-affirm|ct-channel|ct-health|ct-mail|ct-mcp-auth|ct-map|ct-weather)\b((?:[^<>"']|"[^"]*"|'[^']*')*?)(\/?)>/gi;
  // ct-affirm is the only container tag: its children are normal (escaped)
  // markdown plus other allowlisted ct-* tags. Depth is capped.
  var AFFIRM_MAX_DEPTH = 3;

  function cleanCtAttrs(raw) {
    var out = "";
    var re = /([a-zA-Z][\w:-]*)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+)))?/g;
    var m;
    while ((m = re.exec(raw))) {
      var name = m[1].toLowerCase();
      if (!CT_ATTRS[name]) continue;
      var val = m[2] != null ? m[2] : m[3] != null ? m[3] : m[4] != null ? m[4] : "";
      if ((name === "src" || name === "poster") && isUnsafeUrl(val)) continue;
      out += " " + name + '="' + esc(val) + '"';
    }
    return out;
  }

  function inline(text, stash) {
    // text is already HTML-escaped. Code spans first so nothing inside is styled.
    text = text.replace(/`([^`]+)`/g, function (_, code) {
      stash.push("<code>" + code + "</code>");
      return "\u0001" + (stash.length - 1) + "\u0001";
    });
    text = text.replace(/!\[([^\]]*)\]\(\s*([^)\s]+)(?:\s+&quot;[^)]*?&quot;)?\s*\)/g, function (_, alt, url) {
      var raw = url.replace(/&amp;/g, "&");
      if (isUnsafeUrl(raw)) return alt;
      stash.push('<img src="' + url + '" alt="' + alt + '" loading="lazy">');
      return "\u0001" + (stash.length - 1) + "\u0001";
    });
    text = text.replace(/\[([^\]]+)\]\(\s*([^)\s]+)(?:\s+&quot;[^)]*?&quot;)?\s*\)/g, function (_, label, url) {
      var raw = url.replace(/&amp;/g, "&");
      if (isUnsafeUrl(raw)) return label;
      var ext = /^(https?:)?\/\//i.test(raw);
      stash.push(
        '<a href="' + url + '"' + (ext ? ' target="_blank" rel="noopener noreferrer"' : "") + ">" + inline(label, stash) + "</a>"
      );
      return "\u0001" + (stash.length - 1) + "\u0001";
    });
    // Bare URLs (no Markdown) → same icon+domain chips; stash so bold/italic skip them.
    try {
      if (
        typeof ClevertreeUrlChips !== "undefined" &&
        ClevertreeUrlChips &&
        typeof ClevertreeUrlChips.acceptUrlCandidate === "function"
      ) {
        var urlUnion = new RegExp(
          "(?:https?:\\/\\/[^\\s<>\"']+)|(?:(?:www\\.)?(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\\.)+[a-z]{2,}\\/[^\\s<>\"']*)",
          "gi"
        );
        text = text.replace(urlUnion, function (match) {
          var peeled =
            typeof ClevertreeUrlChips.peelTrailingPunct === "function"
              ? ClevertreeUrlChips.peelTrailingPunct(match)
              : match;
          var trail = match.slice(peeled.length);
          var ok = ClevertreeUrlChips.acceptUrlCandidate(peeled);
          if (!ok) return match;
          stash.push(ClevertreeUrlChips.chipHtml(ok.href, ok.host));
          return "\u0001" + (stash.length - 1) + "\u0001" + trail;
        });
      }
    } catch (eUrl) {}
    text = text.replace(/\*\*([^*]+)\*\*|__([^_]+)__/g, function (_, a, b) {
      return "<strong>" + (a || b) + "</strong>";
    });
    text = text.replace(/(^|[^\w*])\*([^*\s][^*]*)\*(?![\w*])/g, "$1<em>$2</em>");
    text = text.replace(/(^|[^\w])_([^_\s][^_]*)_(?!\w)/g, "$1<em>$2</em>");
    text = text.replace(/\u0001(\d+)\u0001/g, function (_, i) {
      return stash[+i];
    });
    return text;
  }

  function renderMarkdown(md) {
    var ctStash = [];
    var src = String(md == null ? "" : md).replace(/\r\n?/g, "\n");

    function ctPlace(html) {
      ctStash.push(html);
      // Own paragraph so the custom element is block-level, never inside <p>.
      return "\n\n\u0000" + (ctStash.length - 1) + "\u0000\n\n";
    }
    // Allowlisted custom elements → placeholders (before escaping everything else).
    // ct-affirm open/close tags are both emitted (balanced) so its inner markdown
    // renders as normal sanitized content; other ct-* tags carry no inner text.
    var affirmDepth = 0;
    src = src.replace(CT_TAG_RE, function (_, slash, tag, attrs, selfClose) {
      tag = tag.toLowerCase();
      if (tag === "ct-affirm") {
        if (slash) {
          if (affirmDepth <= 0) return "";
          affirmDepth--;
          return ctPlace("</ct-affirm>");
        }
        var open = "<ct-affirm" + cleanCtAttrs(attrs) + ">";
        if (selfClose) return ctPlace(open + "</ct-affirm>");
        if (affirmDepth >= AFFIRM_MAX_DEPTH) return "";
        affirmDepth++;
        return ctPlace(open);
      }
      // Explicit close tags after a non-self-closing open: open already emitted a
      // complete element, so drop the stray closer. (Inner text is not supported.)
      if (slash) return "";
      return ctPlace("<" + tag + cleanCtAttrs(attrs) + ">" + "</" + tag + ">");
    });
    while (affirmDepth > 0) {
      affirmDepth--;
      src += ctPlace("</ct-affirm>");
    }

    var lines = src.split("\n");
    var html = [];
    var i = 0;
    var para = [];
    var stash = [];

    function flushPara() {
      if (!para.length) return;
      var text = esc(para.join("\n"));
      para = [];
      var body = inline(text, stash);
      if (/^(\u0000\d+\u0000\s*)+$/.test(body)) html.push(body);
      else html.push("<p>" + body.replace(/\n/g, "<br>") + "</p>");
    }

    while (i < lines.length) {
      var line = lines[i];
      var m;
      if (/^\s*$/.test(line)) {
        flushPara();
        i++;
        continue;
      }
      if ((m = /^(```|~~~)/.exec(line))) {
        flushPara();
        var fence = m[1];
        var buf = [];
        i++;
        while (i < lines.length && lines[i].indexOf(fence) !== 0) {
          buf.push(lines[i]);
          i++;
        }
        i++;
        html.push("<pre><code>" + esc(buf.join("\n")) + "</code></pre>");
        continue;
      }
      if ((m = /^(#{1,6})\s+(.*?)\s*#*\s*$/.exec(line))) {
        flushPara();
        var lvl = m[1].length;
        html.push("<h" + lvl + ">" + inline(esc(m[2]), stash) + "</h" + lvl + ">");
        i++;
        continue;
      }
      if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) {
        flushPara();
        html.push("<hr>");
        i++;
        continue;
      }
      if (/^\s*>\s?/.test(line)) {
        flushPara();
        var q = [];
        while (i < lines.length && /^\s*>\s?/.test(lines[i])) {
          q.push(lines[i].replace(/^\s*>\s?/, ""));
          i++;
        }
        html.push("<blockquote>" + inline(esc(q.join("\n")), stash).replace(/\n/g, "<br>") + "</blockquote>");
        continue;
      }
      if (/^\s*[-*+]\s+/.test(line) || /^\s*\d+[.)]\s+/.test(line)) {
        flushPara();
        var ordered = /^\s*\d+[.)]\s+/.test(line);
        var itemRe = ordered ? /^\s*\d+[.)]\s+/ : /^\s*[-*+]\s+/;
        var items = [];
        while (i < lines.length && itemRe.test(lines[i])) {
          items.push("<li>" + inline(esc(lines[i].replace(itemRe, "")), stash) + "</li>");
          i++;
        }
        html.push((ordered ? "<ol>" : "<ul>") + items.join("") + (ordered ? "</ol>" : "</ul>"));
        continue;
      }
      para.push(line);
      i++;
    }
    flushPara();

    return html.join("\n").replace(/\u0000(\d+)\u0000/g, function (_, n) {
      return ctStash[+n] || "";
    });
  }

  var SiMarkdown = { render: renderMarkdown, CT_TAGS: CT_TAGS };

  /* ------------------------------------------------------------------ */
  /* Affirmation (ct-affirm) storage helpers                            */
  /* ------------------------------------------------------------------ */

  /** Per-key ack: localStorage `clevertree.affirm.v1.<key>` = "1". */
  var AFFIRM_PREFIX = "clevertree.affirm.v1.";
  /** Global opt-out: `clevertree.affirm.disabled.v1` = "1" disables every ct-affirm. */
  var AFFIRM_DISABLED_KEY = "clevertree.affirm.disabled.v1";
  /** Same-window change event (storage events only fire in other windows). */
  var AFFIRM_CHANGE_EVENT = "ct-affirm-change";

  function affirmLsGet(k) {
    try {
      return root.localStorage ? root.localStorage.getItem(k) : null;
    } catch (e) {
      return null;
    }
  }

  function affirmLsSet(k, v) {
    try {
      if (!root.localStorage) return;
      if (v == null) root.localStorage.removeItem(k);
      else root.localStorage.setItem(k, v);
    } catch (e) {}
  }

  function affirmNotify() {
    try {
      if (typeof root.dispatchEvent === "function" && typeof root.CustomEvent === "function") {
        root.dispatchEvent(new root.CustomEvent(AFFIRM_CHANGE_EVENT));
      }
    } catch (e) {}
  }

  /** Normalize a `key` attribute into the storage suffix ("default" when empty). */
  function affirmKey(raw) {
    var k = String(raw == null ? "" : raw)
      .trim()
      .slice(0, 120)
      .replace(/[^\w.:@\/-]+/g, "_");
    return k || "default";
  }

  function affirmStorageKey(key) {
    return AFFIRM_PREFIX + affirmKey(key);
  }

  function affirmAcked(key) {
    return affirmLsGet(affirmStorageKey(key)) === "1";
  }

  function setAffirmAcked(key, on) {
    affirmLsSet(affirmStorageKey(key), on ? "1" : null);
    affirmNotify();
  }

  /** True when the global opt-out is set (every ct-affirm passes through). */
  function ctAffirmDisabled() {
    return affirmLsGet(AFFIRM_DISABLED_KEY) === "1";
  }

  /** Set/clear the global opt-out and live-update mounted ct-affirm elements. */
  function setCtAffirmDisabled(on) {
    affirmLsSet(AFFIRM_DISABLED_KEY, on ? "1" : null);
    affirmNotify();
  }

  /** Android TV / leanback / Smart TV room. Hooks: [data-tv="1"], .ct-tv, AndroidRoom.isTv(), UA. */
  function affirmIsTv(el) {
    try {
      if (el && el.closest && el.closest('[data-tv="1"],.ct-tv')) return true;
      var d = root.document;
      if (d && d.documentElement) {
        if (d.documentElement.getAttribute("data-tv") === "1") return true;
        if (d.documentElement.classList && d.documentElement.classList.contains("ct-tv")) return true;
      }
      var ar = root.AndroidRoom;
      if (ar && typeof ar.isTv === "function" && ar.isTv()) return true;
    } catch (e) {}
    return extIsSmartTv();
  }

  /* ------------------------------------------------------------------ */
  /* Custom elements (browser only)                                     */
  /* ------------------------------------------------------------------ */

  var STYLE_ID = "ct-builtins-style-v16";
  var CSS =
    "ct-carousel,ct-video,ct-playlist,ct-music{display:block;margin:14px 0}" +
    "ct-music .ct-music-bar{display:flex;align-items:center;gap:6px;flex-wrap:wrap}" +
    "ct-music .ct-music-bar .ct-transport{display:flex;align-items:center;gap:2px}" +
    "ct-music .ct-music-bar button.ct-btn.ct-icon{" +
    "appearance:none;border:0;background:transparent;color:inherit;width:36px;height:36px;" +
    "border-radius:18px;cursor:pointer;font-size:14px;line-height:1}" +
    "ct-music .ct-music-bar button.ct-btn.ct-icon:hover{background:color-mix(in srgb,currentColor 10%,transparent)}" +
    "ct-music .ct-music-bar button.ct-btn.ct-icon[data-ct=\"play\"]{" +
    "background:color-mix(in srgb,#39855e 18%,transparent);font-weight:600}" +
    "ct-music .ct-music-bar button.ct-btn.ct-icon[aria-pressed=\"false\"]{opacity:0.55}" +
    "ct-music .ct-music-bar button.ct-btn.ct-icon[aria-pressed=\"true\"]{background:#39855e;color:#fff}" +
    "ct-music .ct-music-bar button.ct-btn.ct-icon[data-ct=\"xfade\"]{width:auto;padding:0 10px;font-size:12px;white-space:nowrap}" +
    "ct-music .ct-music-bar button.ct-btn.ct-icon[data-ct=\"xfade\"].is-playlist{opacity:1}" +
    "ct-music .ct-music-now{flex:1;min-width:0;font-size:0.9rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}" +
    "ct-music .ct-music-now.is-idle,ct-music .ct-music-now.is-status{opacity:0.7}" +
    "ct-music .ct-music-now.is-error{color:#b42318}" +
    "ct-music .ct-music-embed{margin-top:10px}" +
    "ct-music dialog.ct-music-dialog{" +
    "border:1px solid color-mix(in srgb,currentColor 20%,transparent);border-radius:10px;" +
    "padding:12px;max-width:min(920px,96vw);width:100%;color:inherit;" +
    "background:var(--panel,#111);}" +
    "ct-music dialog.ct-music-dialog::backdrop{background:rgba(0,0,0,0.45)}" +
    /* ct-affirm: cover card (children are unmounted until confirmed) */
    "ct-affirm{display:block;margin:14px 0}" +
    'ct-affirm[data-state="revealed"]{margin:0}' +
    "ct-affirm .ct-affirm-card{" +
      "box-sizing:border-box;max-width:36rem;padding:16px 18px;border-radius:10px;" +
      "border:1px solid var(--ct-control-border,var(--line,#9eafa3));" +
      "background:var(--white,#fffefa);color:var(--ink,#23352b)" +
    "}" +
    "ct-affirm .ct-affirm-title{margin:0 0 6px;font-size:15px;font-weight:800;line-height:1.25}" +
    "ct-affirm .ct-affirm-body{margin:0 0 12px;font-size:13px;line-height:1.4;color:var(--ink,#23352b)}" +
    "ct-affirm .ct-affirm-check{display:flex;align-items:flex-start;gap:10px;margin:0 0 12px;font-size:13px;font-weight:600;cursor:pointer}" +
    "ct-affirm .ct-affirm-check input{width:20px;height:20px;flex:none;margin:0}" +
    "ct-affirm button.ct-affirm-ok{" +
      "display:inline-flex;align-items:center;justify-content:center;" +
      "min-height:44px;padding:10px 20px;border-radius:7px;" +
      "border:1px solid var(--green,#225744)!important;" +
      "background:var(--green,#225744)!important;color:var(--white,#fffefa)!important;" +
      "font-weight:700;font-size:14px;line-height:1.2;cursor:pointer;box-sizing:border-box" +
    "}" +
    'ct-affirm button.ct-affirm-ok[aria-disabled="true"]{opacity:.6}' +
    "ct-affirm .ct-affirm-warn{margin:10px 0 0;font-size:12px;font-weight:700;color:var(--amber,#79501d)}" +
    "ct-affirm .ct-affirm-warn[hidden]{display:none}" +
    "ct-affirm .ct-affirm-note{margin:12px 0 0;font-size:12px;line-height:1.35;color:var(--muted,#52645c)}" +
    "ct-affirm button:focus-visible,ct-affirm input:focus-visible{outline:3px solid var(--green,#225744);outline-offset:2px}" +
    /* TV: single large button, high-contrast focus ring */
    'ct-affirm[data-tv="1"] .ct-affirm-card{max-width:44rem;padding:28px 32px;text-align:center}' +
    'ct-affirm[data-tv="1"] .ct-affirm-title{font-size:26px}' +
    'ct-affirm[data-tv="1"] .ct-affirm-body{font-size:20px;line-height:1.4;margin-bottom:22px}' +
    'ct-affirm[data-tv="1"] button.ct-affirm-ok{display:flex;width:100%;min-height:72px;font-size:24px;padding:16px 24px}' +
    'ct-affirm[data-tv="1"] button.ct-affirm-ok:focus,ct-affirm[data-tv="1"] button.ct-affirm-ok:focus-visible{outline:4px solid #a57026;outline-offset:4px}' +
    'ct-affirm[data-tv="1"] .ct-affirm-note{font-size:16px}' +
    "ct-carousel .ct-car-row{display:flex;gap:18px;overflow-x:auto;padding:8px 6px 14px;scroll-snap-type:x proximity;-webkit-overflow-scrolling:touch}" +
    "ct-carousel .ct-car-card{flex:0 0 120px;scroll-snap-align:start;display:flex;flex-direction:column;gap:8px;padding:0 4px;text-align:left;background:none;border:0;color:inherit;cursor:pointer}" +
    "ct-carousel .ct-car-poster{width:120px;aspect-ratio:2/3;object-fit:cover;border-radius:6px;background:color-mix(in srgb,currentColor 12%,transparent);border:1px solid var(--line,#d9ded6);display:block}" +
    /* Hover tip on poster only; focus ring stays on the whole card (button), not the image. */
    "ct-carousel .ct-car-card:hover .ct-car-poster{outline:2px solid var(--green,#225744);outline-offset:1px}" +
    '[data-tv="1"] ct-carousel .ct-car-card:focus .ct-car-poster,' +
    '[data-tv="1"] ct-carousel .ct-car-card:focus-visible .ct-car-poster{' +
    "outline:none;transform:none}" +
    "ct-carousel .ct-car-title{font-size:12px;font-weight:700;line-height:1.25;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}" +
    "ct-carousel .ct-car-year{font-size:11px;color:var(--muted,#52645c)}" +
    "ct-carousel .ct-car-status{font-size:12px;color:var(--muted,#52645c)}" +
    /* mode=grid: wrap all posters; SI pane scrolls vertically */
    "ct-carousel[mode=\"grid\"]{margin:10px 0 0}" +
    "ct-carousel[mode=\"grid\"] .ct-car-row{" +
      "display:grid;" +
      "grid-template-columns:repeat(auto-fill,minmax(112px,1fr));" +
      "gap:14px 12px;" +
      "overflow:visible;" +
      "scroll-snap-type:none;" +
      "padding:4px 2px 18px;" +
      "-webkit-overflow-scrolling:auto" +
    "}" +
    "ct-carousel[mode=\"grid\"] .ct-car-card{" +
      "flex:none;width:100%;min-width:0;max-width:none;" +
      "scroll-snap-align:none;padding:0" +
    "}" +
    "ct-carousel[mode=\"grid\"] .ct-car-poster{width:100%}" +
    /* ct-video toolbar (separate chips). Beat .room button reset. */
    ".room ct-video .ct-toolbar,ct-video .ct-toolbar{display:flex;flex-wrap:wrap;align-items:center;gap:10px;margin:0 0 8px;padding:2px 0}" +
    ".room ct-video button.ct-btn,ct-video button.ct-btn{" +
      "display:inline-flex;align-items:center;justify-content:center;gap:6px;" +
      "min-height:40px;padding:8px 14px;margin:0 10px 6px 0;" +
      "border-radius:7px;border:1px solid var(--green,#225744)!important;" +
      "background:var(--green,#225744)!important;color:var(--white,#fffefa)!important;" +
      "font-weight:700;font-size:13px;line-height:1.2;cursor:pointer;box-sizing:border-box" +
    "}" +
    ".room ct-video button.ct-btn.secondary,ct-video button.ct-btn.secondary{" +
      "background:transparent!important;color:var(--green,#225744)!important" +
    "}" +
    ".room ct-video button.ct-btn[hidden],ct-video button.ct-btn[hidden]{display:none!important}" +
    "ct-video .ct-label{margin:0 10px 6px 0;font-size:13px;font-weight:600}" +
    "ct-video .ct-player:not(:empty){margin-top:10px}" +
    "ct-video .ct-hint,ct-playlist .ct-hint{" +
      "display:block;margin-top:8px;font-size:12px;" +
      "color:var(--ct-pl-muted,var(--muted,var(--ct-muted,#52665a)))" +
    "}" +
    "ct-video .ct-hint[hidden],ct-playlist .ct-hint[hidden]{display:none}" +
    /* ct-playlist theme tokens: inherit room, or theme=light|dark|system */
    "ct-playlist{" +
      "color-scheme:light;" +
      "--ct-pl-bg:var(--white,var(--ct-canvas,#ffffff));" +
      "--ct-pl-ink:var(--ink,var(--ct-ink,#23352b));" +
      "--ct-pl-muted:var(--muted,var(--ct-muted,#52665a));" +
      "--ct-pl-line:var(--line,var(--ct-line,#c5d0c5));" +
      "--ct-pl-accent:var(--action,var(--green,var(--ct-brand,#285c46)));" +
      "--ct-pl-accent-ink:var(--action-ink,var(--ct-action-ink,#ffffff));" +
      "--ct-pl-hover:color-mix(in srgb,var(--ct-pl-accent) 14%,transparent)" +
    "}" +
    "ct-playlist[theme=\"light\"]{" +
      "color-scheme:light;" +
      "--ct-pl-bg:#ffffff;" +
      "--ct-pl-ink:#23352b;" +
      "--ct-pl-muted:#52665a;" +
      "--ct-pl-line:#c5d0c5;" +
      "--ct-pl-accent:#285c46;" +
      "--ct-pl-accent-ink:#ffffff;" +
      "--ct-pl-hover:color-mix(in srgb,#285c46 12%,transparent)" +
    "}" +
    "ct-playlist[theme=\"dark\"]{" +
      "color-scheme:dark;" +
      "--ct-pl-bg:#1a2520;" +
      "--ct-pl-ink:#e6eee6;" +
      "--ct-pl-muted:#b0c1b5;" +
      "--ct-pl-line:#3d5144;" +
      "--ct-pl-accent:#a8d4b4;" +
      "--ct-pl-accent-ink:#14291d;" +
      "--ct-pl-hover:color-mix(in srgb,#a8d4b4 16%,transparent)" +
    "}" +
    "@media (prefers-color-scheme:dark){" +
      "ct-playlist[theme=\"system\"]," +
      "ct-playlist:not([theme]){" +
        "color-scheme:dark;" +
        "--ct-pl-bg:#1a2520;" +
        "--ct-pl-ink:#e6eee6;" +
        "--ct-pl-muted:#b0c1b5;" +
        "--ct-pl-line:#3d5144;" +
        "--ct-pl-accent:#a8d4b4;" +
        "--ct-pl-accent-ink:#14291d;" +
        "--ct-pl-hover:color-mix(in srgb,#a8d4b4 16%,transparent)" +
      "}" +
      /* Room already resolved light — keep playlist with the room, not OS */
      ".room[data-theme=\"light\"] ct-playlist:not([theme])," +
      ".ct-room[data-theme=\"light\"] ct-playlist:not([theme])," +
      ".ct-room-host[data-theme=\"light\"] ct-playlist:not([theme]){" +
        "color-scheme:light;" +
        "--ct-pl-bg:var(--white,var(--ct-canvas,#ffffff));" +
        "--ct-pl-ink:var(--ink,var(--ct-ink,#23352b));" +
        "--ct-pl-muted:var(--muted,var(--ct-muted,#52665a));" +
        "--ct-pl-line:var(--line,var(--ct-line,#c5d0c5));" +
        "--ct-pl-accent:var(--action,var(--green,var(--ct-brand,#285c46)));" +
        "--ct-pl-accent-ink:var(--action-ink,var(--ct-action-ink,#ffffff));" +
        "--ct-pl-hover:color-mix(in srgb,var(--ct-pl-accent) 14%,transparent)" +
      "}" +
    "}" +
    "@media (prefers-color-scheme:light){" +
      "ct-playlist[theme=\"system\"]{" +
        "color-scheme:light;" +
        "--ct-pl-bg:#ffffff;" +
        "--ct-pl-ink:#23352b;" +
        "--ct-pl-muted:#52665a;" +
        "--ct-pl-line:#c5d0c5;" +
        "--ct-pl-accent:#285c46;" +
        "--ct-pl-accent-ink:#ffffff;" +
        "--ct-pl-hover:color-mix(in srgb,#285c46 12%,transparent)" +
      "}" +
    "}" +
    /* Room dark (explicit or system-resolved) — inherit even if OS is light */
    ".room[data-theme=\"dark\"] ct-playlist:not([theme])," +
    ".ct-room[data-theme=\"dark\"] ct-playlist:not([theme])," +
    ".ct-room-host[data-theme=\"dark\"] ct-playlist:not([theme]){" +
      "color-scheme:dark;" +
      "--ct-pl-bg:var(--white,var(--ct-canvas,#1a2520));" +
      "--ct-pl-ink:var(--ink,var(--ct-ink,#e6eee6));" +
      "--ct-pl-muted:var(--muted,var(--ct-muted,#b0c1b5));" +
      "--ct-pl-line:var(--line,var(--ct-line,#3d5144));" +
      "--ct-pl-accent:var(--action,var(--green,var(--ct-brand,#a8d4b4)));" +
      "--ct-pl-accent-ink:var(--action-ink,var(--ct-action-ink,#14291d));" +
      "--ct-pl-hover:color-mix(in srgb,var(--ct-pl-accent) 16%,transparent)" +
    "}" +
    /* ct-playlist: one Material-style bar — flush transport | now playing */
    ".room ct-playlist .ct-player-bar,ct-playlist .ct-player-bar{" +
      "display:flex;align-items:stretch;width:100%;max-width:100%;" +
      "margin:0;padding:0;overflow:hidden;" +
      "border:1px solid var(--ct-pl-line);" +
      "border-radius:12px;" +
      "background:var(--ct-pl-bg);" +
      "color:var(--ct-pl-ink);" +
      "box-sizing:border-box;" +
      "box-shadow:0 1px 0 color-mix(in srgb,var(--ct-pl-ink) 6%,transparent)" +
    "}" +
    ".room ct-playlist .ct-transport,ct-playlist .ct-transport{" +
      "display:flex;flex:0 0 auto;align-items:stretch;gap:0;margin:0;padding:0" +
    "}" +
    ".room ct-playlist .ct-player-bar button.ct-btn.ct-icon," +
    "ct-playlist .ct-player-bar button.ct-btn.ct-icon{" +
      "display:inline-flex;align-items:center;justify-content:center;" +
      "flex:0 0 auto;min-width:48px;width:48px;min-height:48px;height:48px;" +
      "margin:0!important;padding:0!important;gap:0;" +
      "border:0!important;border-radius:0!important;" +
      "background:transparent!important;" +
      "color:var(--ct-pl-ink)!important;" +
      "font-size:20px;line-height:1;font-weight:600;" +
      "cursor:pointer;box-sizing:border-box;box-shadow:none;" +
      "filter:none;opacity:1" +
    "}" +
    ".room ct-playlist .ct-player-bar button.ct-btn.ct-icon:hover," +
    ".room ct-playlist .ct-player-bar button.ct-btn.ct-icon:focus-visible," +
    "ct-playlist .ct-player-bar button.ct-btn.ct-icon:hover," +
    "ct-playlist .ct-player-bar button.ct-btn.ct-icon:focus-visible{" +
      "background:var(--ct-pl-hover)!important;" +
      "outline:none" +
    "}" +
    ".room ct-playlist .ct-player-bar button.ct-btn.ct-icon[data-ct=\"play\"]," +
    "ct-playlist .ct-player-bar button.ct-btn.ct-icon[data-ct=\"play\"]{" +
      "background:var(--ct-pl-accent)!important;" +
      "color:var(--ct-pl-accent-ink)!important" +
    "}" +
    ".room ct-playlist .ct-player-bar button.ct-btn.ct-icon[data-ct=\"play\"]:hover," +
    ".room ct-playlist .ct-player-bar button.ct-btn.ct-icon[data-ct=\"play\"]:focus-visible," +
    "ct-playlist .ct-player-bar button.ct-btn.ct-icon[data-ct=\"play\"]:hover," +
    "ct-playlist .ct-player-bar button.ct-btn.ct-icon[data-ct=\"play\"]:focus-visible{" +
      "filter:brightness(1.06)" +
    "}" +
    /* Volume slider replaces the old quieter/louder icon pair (~96px → ~120px). */
    ".room ct-playlist .ct-vol,ct-playlist .ct-vol{" +
      "display:flex;align-items:center;justify-content:center;" +
      "flex:0 0 auto;width:120px;min-width:120px;max-width:120px;" +
      "min-height:48px;height:48px;padding:0 10px;box-sizing:border-box;" +
      "border:0;background:transparent" +
    "}" +
    ".room ct-playlist .ct-vol:hover,ct-playlist .ct-vol:hover," +
    ".room ct-playlist .ct-vol:focus-within,ct-playlist .ct-vol:focus-within{" +
      "background:var(--ct-pl-hover)" +
    "}" +
    ".room ct-playlist .ct-vol-range,ct-playlist .ct-vol-range{" +
      "display:block;width:100%;height:28px;margin:0;padding:0;" +
      "cursor:pointer;accent-color:var(--ct-pl-accent);" +
      "background:transparent;color:var(--ct-pl-ink)" +
    "}" +
    ".room ct-playlist .ct-vol-range:focus-visible,ct-playlist .ct-vol-range:focus-visible{" +
      "outline:2px solid var(--ct-pl-accent);outline-offset:3px;border-radius:4px" +
    "}" +
    ".room ct-playlist .ct-sep,ct-playlist .ct-sep{" +
      "flex:0 0 1px;width:1px;align-self:stretch;" +
      "margin:10px 0;padding:0;" +
      "background:var(--ct-pl-line);border:0" +
    "}" +
    ".room ct-playlist .ct-now,ct-playlist .ct-now{" +
      "flex:1 1 auto;min-width:0;display:flex;flex-direction:column;" +
      "justify-content:center;gap:2px;padding:8px 14px;box-sizing:border-box;" +
      "color:var(--ct-pl-ink)" +
    "}" +
    ".room ct-playlist .ct-now-title,ct-playlist .ct-now-title{" +
      "display:block;margin:0;font-size:14px;font-weight:700;line-height:1.3;" +
      "color:var(--ct-pl-ink);white-space:nowrap;overflow:hidden;text-overflow:ellipsis" +
    "}" +
    ".room ct-playlist .ct-now-title.is-idle,ct-playlist .ct-now-title.is-idle," +
    ".room ct-playlist .ct-now-title.is-status,ct-playlist .ct-now-title.is-status{" +
      "color:var(--ct-pl-muted);font-weight:500" +
    "}" +
    ".room ct-playlist .ct-now-title.is-error,ct-playlist .ct-now-title.is-error{" +
      "color:var(--ct-warning-ink,#79501d);font-weight:700" +
    "}" +
    ".room ct-playlist .ct-now-title.is-loading,ct-playlist .ct-now-title.is-loading{" +
      "color:var(--ct-pl-muted);font-weight:500;font-style:italic" +
    "}" +
    /* External player menu (ct-video + ct-playlist) */
    "ct-video .ct-ext-slot,ct-playlist .ct-ext-slot{display:block}" +
    ".ct-ext{position:relative;display:flex;flex-direction:column;align-items:flex-start;gap:6px;margin:8px 0 0;color:var(--ct-pl-ink,var(--ink,inherit))}" +
    ".ct-ext[hidden]{display:none}" +
    ".ct-ext-msg{margin:0;padding:6px 10px;border-radius:7px;font-size:12.5px;font-weight:700;line-height:1.3;" +
      "color:var(--ct-warning-ink,#79501d);background:color-mix(in srgb,var(--ct-warning-ink,#79501d) 12%,transparent);" +
      "border:1px solid color-mix(in srgb,var(--ct-warning-ink,#79501d) 35%,transparent)}" +
    ".ct-ext-msg[hidden]{display:none}" +
    ".ct-ext-actions{display:flex;flex-wrap:wrap;align-items:center;gap:8px}" +
    ".room .ct-ext button.ct-btn,.ct-ext button.ct-btn{" +
      "display:inline-flex;align-items:center;justify-content:center;gap:6px;" +
      "min-height:40px;padding:8px 14px;margin:0;border-radius:7px;" +
      "border:1px solid var(--ct-pl-accent,var(--green,#225744))!important;" +
      "background:var(--ct-pl-accent,var(--green,#225744))!important;" +
      "color:var(--ct-pl-accent-ink,var(--white,#fffefa))!important;" +
      "font-weight:700;font-size:13px;line-height:1.2;cursor:pointer;box-sizing:border-box" +
    "}" +
    ".room .ct-ext button.ct-btn.secondary,.ct-ext button.ct-btn.secondary{" +
      "background:transparent!important;color:var(--ct-pl-accent,var(--green,#225744))!important" +
    "}" +
    ".room .ct-ext button.ct-btn[hidden],.ct-ext button.ct-btn[hidden]{display:none!important}" +
    ".room .ct-ext button.ct-btn:focus-visible,.ct-ext button.ct-btn:focus-visible{outline:2px solid var(--ct-pl-accent,var(--green,#225744));outline-offset:2px}" +
    ".ct-ext-menu{position:absolute;top:100%;left:0;z-index:30;min-width:220px;max-width:min(92vw,320px);margin-top:4px;padding:6px;" +
      "display:flex;flex-direction:column;gap:2px;border-radius:10px;" +
      "background:var(--ct-pl-bg,var(--white,#fff));color:var(--ct-pl-ink,var(--ink,#23352b));" +
      "border:1px solid var(--ct-pl-line,var(--line,#c5d0c5));box-shadow:0 8px 24px rgba(0,0,0,.28)}" +
    ".ct-ext-menu[hidden]{display:none}" +
    ".room .ct-ext-item,.ct-ext-item{display:block;width:100%;box-sizing:border-box;margin:0;padding:10px 12px;border:0;border-radius:7px;" +
      "background:transparent;color:inherit;font:inherit;font-size:13px;font-weight:600;text-align:left;text-decoration:none;cursor:pointer}" +
    ".ct-ext-item[hidden]{display:none}" +
    ".room .ct-ext-item:hover,.room .ct-ext-item:focus-visible,.ct-ext-item:hover,.ct-ext-item:focus-visible{" +
      "background:var(--ct-pl-hover,color-mix(in srgb,currentColor 12%,transparent));outline:none}" +
    ".ct-ext-remember{display:flex;align-items:center;gap:8px;margin:2px 0 0;padding:8px 12px;border-top:1px solid var(--ct-pl-line,var(--line,#c5d0c5));" +
      "font-size:12px;color:var(--ct-pl-muted,var(--muted,#52665a));cursor:pointer}" +
    ".ct-ext-remember[hidden]{display:none}" +
    ".ct-ext-fb{margin:0;font-size:12px;color:var(--ct-pl-muted,var(--muted,#52665a));min-height:0}" +
    ".ct-ext-fb:empty{display:none}" +
    /* ct-channel — join button for SI panel / markdown */
    "ct-channel{display:block;margin:8px 0}" +
    ".room ct-channel button.ct-channel-btn,ct-channel button.ct-channel-btn{" +
      "display:inline-flex;align-items:center;gap:8px;flex-wrap:wrap;" +
      "min-height:40px;padding:8px 12px;margin:0;" +
      "border-radius:7px;border:1px solid var(--green,#225744);" +
      "background:transparent;color:var(--ink,#23352b);" +
      "font-weight:700;font-size:13px;line-height:1.2;cursor:pointer;text-align:left" +
    "}" +
    ".room ct-channel button.ct-channel-btn code,ct-channel button.ct-channel-btn code{" +
      "font:12px/1.3 var(--mono,ui-monospace,monospace);font-weight:700;color:var(--green,#225744)" +
    "}" +
    ".room ct-channel button.ct-channel-btn .ct-channel-label,ct-channel button.ct-channel-btn .ct-channel-label{" +
      "font-size:13px;font-weight:600;color:inherit" +
    "}" +
    ".room ct-channel button.ct-channel-btn:hover,ct-channel button.ct-channel-btn:hover," +
    ".room ct-channel button.ct-channel-btn:focus-visible,ct-channel button.ct-channel-btn:focus-visible{" +
      "background:color-mix(in srgb,var(--green,#225744) 12%,transparent);outline:2px solid var(--green,#225744);outline-offset:2px" +
    "}" +
    "ct-health,ct-mail,ct-mcp-auth{display:block;margin:10px 0;font:inherit;color:inherit}" +
    ".room .ct-mcp-card,.ct-mcp-card{border:1px solid var(--line,var(--border,rgba(0,0,0,.12)));border-radius:12px;" +
      "padding:10px 12px;background:var(--paper,var(--surface-2,rgba(0,0,0,.03)));color:var(--ink,#202d29)}" +
    ".room .ct-mcp-card h3,.ct-mcp-card h3{margin:0 0 8px;font-size:1rem;color:var(--ink,#202d29)}" +
    ".room .ct-mcp-meta,.ct-mcp-meta{font-size:.85em;margin:0 0 8px;color:var(--muted,#52645c)}" +
    ".room .ct-mcp-err,.ct-mcp-err{color:var(--amber,#79501d);background:var(--amberbg,#f8edd6);" +
      "font-size:.9em;margin:6px 0;padding:6px 8px;border-radius:8px}" +
    ".room .ct-mcp-actions,.ct-mcp-actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}" +
    ".room .ct-mcp-actions button,.ct-mcp-actions button{font:inherit;cursor:pointer;padding:6px 10px;border-radius:8px;" +
      "border:1px solid var(--green,#225744);color:var(--ink,#202d29);background:var(--green2,#e8f0e9)}" +
    ".room .ct-mcp-actions button:focus-visible,.ct-mcp-actions button:focus-visible{" +
      "outline:3px solid #a57026;outline-offset:3px}" +
    ".room .ct-mcp-actions button.primary,.ct-mcp-actions button.primary{" +
      "color:var(--ct-action-ink,#14291d);background:var(--ct-action,var(--green2,#e8f0e9));border-color:var(--green,#225744)}" +
    ".room .ct-mcp-list,.ct-mcp-list{list-style:none;margin:0;padding:0;max-height:320px;overflow:auto}" +
    ".room .ct-mcp-list li,.ct-mcp-list li{padding:8px 0;border-top:1px solid var(--line,var(--border,rgba(0,0,0,.08)));cursor:pointer;color:var(--ink,#202d29)}" +
    ".room .ct-mcp-list li:first-child,.ct-mcp-list li:first-child{border-top:0}" +
    ".room .ct-mcp-list .subj,.ct-mcp-list .subj{font-weight:600}" +
    ".room .ct-mcp-list .from,.ct-mcp-list .from{font-size:.85em;color:var(--muted,#52645c)}" +
    ".room .ct-mcp-unread,.ct-mcp-unread{color:var(--green,#225744);font-weight:600}" +
    ".room .ct-mcp-body,.ct-mcp-body{white-space:pre-wrap;font-size:.9em;max-height:280px;overflow:auto;" +
      "margin-top:8px;padding:8px;border-radius:8px;color:var(--ink,#202d29);" +
      "background:color-mix(in srgb,var(--ink,#202d29) 6%,transparent);border:1px solid var(--line,transparent)}" +
    ".room .ct-mcp-auth-row,.ct-mcp-auth-row{display:flex;flex-wrap:wrap;align-items:center;gap:8px;" +
      "padding:8px 0;border-top:1px solid var(--line,var(--border,rgba(0,0,0,.08)));color:var(--ink,#202d29)}" +
    ".room .ct-mcp-auth-row:first-child,.ct-mcp-auth-row:first-child{border-top:0}" +
    ".room .ct-mcp-auth-id,.ct-mcp-auth-id{font:12px/1.3 var(--mono,ui-monospace,monospace);font-weight:700}" +
    ".room .ct-mcp-auth-code,.ct-mcp-auth-code{font:13px/1.3 var(--mono,ui-monospace,monospace);font-weight:700;" +
      "color:var(--green,#225744);letter-spacing:.02em}" +
    ".room .ct-mcp-auth-empty,.ct-mcp-auth-empty{font-size:.9em;color:var(--muted,#52645c);margin:4px 0 0}";

  function ensureStyle() {
    if (typeof document === "undefined" || document.getElementById(STYLE_ID)) return;
    var st = document.createElement("style");
    st.id = STYLE_ID;
    st.textContent = CSS;
    (document.head || document.documentElement).appendChild(st);
  }

  function fetchJson(url) {
    return fetch(url, { credentials: "omit", cache: "no-cache" }).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    });
  }

  function fetchText(url) {
    return fetch(url, { credentials: "omit", cache: "no-cache" }).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.text();
    });
  }

  function shuffleInPlace(arr) {
    for (var i = arr.length - 1; i > 0; i--) {
      var j = Math.floor(Math.random() * (i + 1));
      var t = arr[i];
      arr[i] = arr[j];
      arr[j] = t;
    }
    return arr;
  }

  var M3U_DEFAULT_CROSSFADE_S = 6;
  var M3U_MAX_CROSSFADE_S = 30;

  /** `#EXT-CROSSFADE` value: "" = default, "off"/"0" = 0, else rounded seconds (capped). */
  function parseCrossfade(value) {
    var v = String(value || "").trim().toLowerCase().replace(/s$/, "").trim();
    if (!v) return M3U_DEFAULT_CROSSFADE_S;
    if (v === "off" || v === "no" || v === "false") return 0;
    var s = Number(v);
    if (!isFinite(s)) return M3U_DEFAULT_CROSSFADE_S;
    return Math.max(0, Math.min(M3U_MAX_CROSSFADE_S, Math.round(s)));
  }

  /**
   * Crossfade to start now for a track [curS] seconds into [durS], or 0 = not (yet). Streams
   * (non-finite duration), one-track queues and secs 0 never fade; a fade takes at most a third
   * of the track and never less than 250 ms.
   */
  function musicCrossfadeDue(secs, queueLen, durS, curS) {
    secs = Math.min(M3U_MAX_CROSSFADE_S, Number(secs) || 0);
    if (!(secs > 0) || !(queueLen >= 2)) return 0;
    if (!isFinite(durS) || !(durS > 0) || !isFinite(curS)) return 0;
    var fadeMs = Math.min(secs * 1000, (durS * 1000) / 3);
    var left = (durS - curS) * 1000;
    if (left > fadeMs) return 0;
    return Math.max(250, left);
  }

  /** Buffer the next track this many seconds (plus the fade) before the current one ends. */
  var MUSIC_PRELOAD_LEAD_S = 20;

  /** Whether to start buffering the next track [curS] seconds into a [durS] track with a [secs] fade. */
  function musicPreloadDue(secs, durS, curS) {
    if (!isFinite(durS) || !(durS > 0) || !isFinite(curS)) return false;
    var lead = MUSIC_PRELOAD_LEAD_S + Math.min(M3U_MAX_CROSSFADE_S, Math.max(0, Number(secs) || 0));
    return durS - curS <= lead;
  }

  /**
   * YouTube / YouTube Music `/playlist?list=ID` opens the list page and waits for a tap;
   * `/watch?list=ID` starts the first track. Anything else is returned unchanged.
   */
  function youtubeAutoplayUrl(src) {
    var s = String(src || "");
    var m = /^(https?:\/\/(?:[\w-]+\.)*youtube\.com)\/playlist\/?\?([^#]*)(#.*)?$/i.exec(s.trim());
    if (!m || !/(^|&)list=[^&]/.test(m[2])) return s;
    return m[1] + "/watch?" + m[2] + (m[3] || "");
  }

  /**
   * Parse extended M3U. Header `#EXT-RANDOM` shuffles when the frame is entered;
   * `#EXT-CROSSFADE:<seconds>` crossfades its tracks (`crossfade` is null when absent).
   * Nested playlists: `type="playlist"` on #EXTINF and/or URL ending in .m3u/.m3u8.
   */
  function parseM3u(text) {
    var lines = String(text || "").replace(/^\uFEFF/, "").split(/\r?\n/);
    var random = false;
    var crossfade = null;
    var entries = [];
    var pendingTitle = "";
    var pendingPlaylist = false;
    var headerDone = false;
    for (var i = 0; i < lines.length; i++) {
      var line = String(lines[i] || "").trim();
      if (!line) continue;
      if (line.charAt(0) === "#") {
        var upper = line.toUpperCase();
        if (upper === "#EXTM3U") {
          headerDone = true;
          continue;
        }
        if (upper === "#EXT-RANDOM" || upper.indexOf("#EXT-RANDOM:") === 0) {
          random = true;
          continue;
        }
        if (upper === "#EXT-CROSSFADE" || upper.indexOf("#EXT-CROSSFADE:") === 0) {
          crossfade = parseCrossfade(line.slice(15));
          continue;
        }
        if (upper.indexOf("#EXTINF:") === 0) {
          headerDone = true;
          var meta = line.slice(8);
          var comma = meta.indexOf(",");
          var attrs = comma >= 0 ? meta.slice(0, comma) : meta;
          pendingTitle = comma >= 0 ? meta.slice(comma + 1).trim() : "";
          pendingPlaylist =
            /\btype\s*=\s*["']?playlist["']?/i.test(attrs) ||
            /\bcontent-type\s*=\s*["']?playlist["']?/i.test(attrs);
          continue;
        }
        continue;
      }
      headerDone = true;
      var url = line;
      var kind =
        pendingPlaylist || /\.m3u8?(\?|#|$)/i.test(url) ? "playlist" : "track";
      entries.push({
        url: url,
        title: pendingTitle || url.split("/").pop() || url,
        kind: kind,
      });
      pendingTitle = "";
      pendingPlaylist = false;
    }
    return { random: random, crossfade: crossfade, entries: entries, headerDone: headerDone };
  }

  /* ------------------------------------------------------------------ */
  /* External player (VLC / Android app / stream link) — shared by       */
  /* ct-video + ct-playlist for anything the browser can't play.         */
  /* Helpers ported from flashbackrepository.org ExternalPlay.host.js.   */
  /* ------------------------------------------------------------------ */

  var EXT_PREF_KEY = "clevertree.media.externalPref";
  var EXT_PREF_EVENT = "ct-ext-pref-change";
  var EXT_FAIL_MS = 1400;
  var EXT_MODES = { vlc: 1, intent: 1, link: 1 };

  /* Containers/audio the browser engine will not decode at all. */
  var EXT_HARD = {
    avi: "video/x-msvideo",
    wmv: "video/x-ms-wmv",
    asf: "video/x-ms-asf",
    flv: "video/x-flv",
    mpg: "video/mpeg",
    mpeg: "video/mpeg",
    vob: "video/mpeg",
    m2ts: "video/mp2t",
    mts: "video/mp2t",
    rmvb: "video/vnd.rn-realvideo",
    rm: "video/vnd.rn-realvideo",
    ogm: "video/ogg",
    divx: "video/divx",
    iso: "",
    wma: "audio/x-ms-wma",
    ac3: "audio/ac3",
    dts: "audio/vnd.dts",
    mka: "audio/x-matroska",
    ape: "",
    wv: "",
    tta: "",
    mpc: "",
  };
  /* Often fine, often HEVC / DTS / AC3 / PGS inside — offer the menu quietly. */
  var EXT_RISKY = { mkv: 1, ts: 1, m2v: 1, mov: 0 };

  function extUrlExt(url) {
    var s = String(url || "");
    var q = s.search(/[?#]/);
    if (q >= 0) s = s.slice(0, q);
    var dot = s.lastIndexOf(".");
    var slash = s.lastIndexOf("/");
    if (dot < 0 || dot < slash) return "";
    return s.slice(dot + 1).toLowerCase();
  }

  function extCanPlayMime(mime, kind) {
    if (!mime) return "";
    try {
      var el = document.createElement(kind === "audio" ? "audio" : "video");
      return el.canPlayType ? el.canPlayType(mime) : "";
    } catch (e) {
      return "";
    }
  }

  /** → {level:"ok"|"risky"|"unplayable", ext, reason} */
  function extAssess(url, kind) {
    var ext = extUrlExt(url);
    if (!ext) return { level: "ok", ext: "" };
    if (Object.prototype.hasOwnProperty.call(EXT_HARD, ext)) {
      var verdict = extCanPlayMime(EXT_HARD[ext], kind);
      if (!verdict) {
        return {
          level: "unplayable",
          ext: ext,
          reason: "Browsers can't play ." + ext.toUpperCase() + " files",
        };
      }
      return { level: "risky", ext: ext };
    }
    if (EXT_RISKY[ext]) return { level: "risky", ext: ext };
    return { level: "ok", ext: ext };
  }

  function extFriendlyError(code) {
    var c = String(code || "").toLowerCase();
    if (c === "media-error") return "This format can't play in your browser";
    if (c === "play-failed") return "Playback failed in your browser";
    if (c === "no-video") return "Video codec isn't supported in your browser";
    if (c === "playlist") return "Couldn't load the playlist";
    return "Can't play in your browser";
  }

  function extAbsolute(u) {
    try {
      return new URL(String(u || ""), root.location ? root.location.href : undefined).href;
    } catch (e) {
      return String(u || "");
    }
  }

  function extIsAndroid() {
    try {
      var nav = root.navigator;
      if (!nav) return false;
      var ua = String(nav.userAgent || "");
      if (/Android/i.test(ua) && !/Windows Phone/i.test(ua)) return true;
      var d = nav.userAgentData;
      if (d && typeof d.platform === "string" && d.platform.toLowerCase() === "android") {
        return true;
      }
    } catch (e) {}
    return false;
  }

  function extIsSmartTv() {
    try {
      var ua = String((root.navigator && root.navigator.userAgent) || "");
      if (/Web0S|webOS/i.test(ua)) return true;
      if (/Tizen|SmartTV|Smart-TV|AppleTV|BRAVIA|Viera|NetCast|HbbTV/i.test(ua)) return true;
      if (/Android/i.test(ua) && /(TV|AFT|SHIELD|MIBOX)/i.test(ua)) return true;
    } catch (e) {}
    return false;
  }

  function extVlcUrl(url) {
    var u = extAbsolute(url);
    if (u.indexOf("https://") !== 0 && u.indexOf("http://") !== 0) return "";
    return "vlc://weblink?url=" + encodeURIComponent(u);
  }

  function extIntentUrl(url) {
    var u = extAbsolute(url);
    if (u.indexOf("https://") !== 0 && u.indexOf("http://") !== 0) return "";
    var scheme = u.indexOf("https://") === 0 ? "https" : "http";
    return (
      "intent:" +
      u +
      "#Intent;action=android.intent.action.VIEW;type=video/*;scheme=" +
      scheme +
      ";end"
    );
  }

  function extNavigate(href) {
    var h = String(href || "");
    if (!h) return false;
    try {
      var a = document.createElement("a");
      a.href = h;
      a.setAttribute("rel", "noopener noreferrer");
      a.style.display = "none";
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      return true;
    } catch (e) {}
    try {
      root.location.href = h;
      return true;
    } catch (e2) {
      return false;
    }
  }

  function extCopy(text) {
    var t = String(text || "");
    if (!t) return Promise.resolve(false);
    try {
      if (root.navigator && root.navigator.clipboard && root.navigator.clipboard.writeText) {
        return root.navigator.clipboard.writeText(t).then(
          function () {
            return true;
          },
          function () {
            return extCopyFallback(t);
          }
        );
      }
    } catch (e) {}
    return Promise.resolve(extCopyFallback(t));
  }

  function extCopyFallback(t) {
    try {
      var ta = document.createElement("textarea");
      ta.value = t;
      ta.setAttribute("readonly", "");
      ta.style.cssText = "position:fixed;left:-9999px;top:0";
      document.body.appendChild(ta);
      ta.select();
      var ok = document.execCommand("copy");
      document.body.removeChild(ta);
      return !!ok;
    } catch (e) {
      return false;
    }
  }

  /** Global per-browser-profile preference: {mode:"vlc"|"intent"|"link"} | null. */
  function extReadPref() {
    try {
      var raw = root.localStorage && root.localStorage.getItem(EXT_PREF_KEY);
      if (!raw) return null;
      var o = JSON.parse(raw);
      var m = o && o.mode;
      if (m === "browser") m = "link";
      return EXT_MODES[m] ? { mode: m } : null;
    } catch (e) {
      return null;
    }
  }

  function extWritePref(mode) {
    try {
      if (!mode) root.localStorage.removeItem(EXT_PREF_KEY);
      else root.localStorage.setItem(EXT_PREF_KEY, JSON.stringify({ mode: mode }));
    } catch (e) {}
    try {
      document.dispatchEvent(new CustomEvent(EXT_PREF_EVENT, { detail: { mode: mode || "" } }));
    } catch (e2) {}
  }

  function extModeLabel(mode, android) {
    if (mode === "vlc") return "Open in VLC";
    if (mode === "intent") return android ? "Open in external app" : "Open in app";
    return "Open stream link";
  }

  /** Menu order: Smart TV prefers the stream link; Android prefers the app chooser. */
  function extModeOrder() {
    var tv = extIsSmartTv();
    var android = extIsAndroid();
    if (tv) return android ? ["link", "intent", "vlc"] : ["link", "vlc"];
    if (android) return ["intent", "vlc", "link"];
    return ["vlc", "link"];
  }

  var extMenuSeq = 0;

  /**
   * Mounts the "Open externally" control into `host`.
   * getUrl() → stream URL (resolved lazily so playlists can use the current track).
   * Returns {el, update({show, message}), destroy()}.
   */
  function mountExtMenu(host, getUrl, setupHref) {
    var uid = "ct-ext-" + ++extMenuSeq;
    var android = extIsAndroid();
    var order = extModeOrder();
    var wrap = document.createElement("div");
    wrap.className = "ct-ext";
    wrap.hidden = true;
    var itemsHtml = "";
    for (var i = 0; i < order.length; i++) {
      itemsHtml +=
        '<button type="button" class="ct-ext-item" role="menuitem" tabindex="-1" data-mode="' +
        order[i] +
        '">' +
        esc(extModeLabel(order[i], android)) +
        "</button>";
    }
    wrap.innerHTML =
      '<p class="ct-ext-msg" data-ct="ext-msg" role="alert" hidden></p>' +
      '<div class="ct-ext-actions">' +
      '<button type="button" class="ct-btn ct-ext-primary" data-ct="ext-primary" hidden></button>' +
      '<button type="button" class="ct-btn secondary ct-ext-toggle" data-ct="ext-toggle"' +
      ' aria-haspopup="menu" aria-expanded="false" aria-controls="' +
      uid +
      '-menu">' +
      tr("media.openExternallyMenu") +
      "</button>" +
      "</div>" +
      '<div class="ct-ext-menu" id="' +
      uid +
      '-menu" role="menu" aria-label="' +
      tr("media.openExternally") +
      '" hidden>' +
      itemsHtml +
      '<button type="button" class="ct-ext-item" role="menuitem" tabindex="-1" data-act="copy">' +
      tr("media.copyLink") +
      "</button>" +
      '<a class="ct-ext-item" role="menuitem" tabindex="-1" data-act="setup" target="_blank" rel="noopener noreferrer">' +
      tr("media.getVlc") +
      "</a>" +
      '<label class="ct-ext-remember"><input type="checkbox" data-ct="ext-remember"> <span>' +
      tr("media.alwaysOpen") +
      "</span></label>" +
      '<button type="button" class="ct-ext-item ct-ext-clear" role="menuitem" tabindex="-1" data-act="clear" hidden></button>' +
      "</div>" +
      '<p class="ct-ext-fb" data-ct="ext-fb" role="status" aria-live="polite"></p>';
    host.appendChild(wrap);

    var msgEl = wrap.querySelector('[data-ct="ext-msg"]');
    var primary = wrap.querySelector('[data-ct="ext-primary"]');
    var toggle = wrap.querySelector('[data-ct="ext-toggle"]');
    var menu = wrap.querySelector(".ct-ext-menu");
    var remember = wrap.querySelector('[data-ct="ext-remember"]');
    var clearBtn = wrap.querySelector('[data-act="clear"]');
    var fb = wrap.querySelector('[data-ct="ext-fb"]');
    var setupA = wrap.querySelector('[data-act="setup"]');
    setupA.setAttribute("href", setupHref || "/setup");

    var failTimer = null;
    var leftPage = false;
    var open = false;

    function clearFail() {
      if (failTimer) clearTimeout(failTimer);
      failTimer = null;
    }

    function onLeave() {
      leftPage = true;
      clearFail();
    }
    function onVis() {
      try {
        if (document.visibilityState === "hidden") onLeave();
      } catch (e) {}
    }
    root.addEventListener("pagehide", onLeave);
    document.addEventListener("visibilitychange", onVis);

    function feedback(text) {
      fb.textContent = text || "";
    }

    function items() {
      return Array.prototype.slice.call(
        menu.querySelectorAll(".ct-ext-item:not([hidden])")
      );
    }

    function setOpen(next, focusFirst) {
      open = !!next;
      menu.hidden = !open;
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
      if (open && focusFirst) {
        var list = items();
        if (list.length) list[0].focus();
      }
    }

    function refreshPref() {
      var pref = extReadPref();
      if (pref) {
        primary.hidden = false;
        primary.textContent = extModeLabel(pref.mode, android);
        primary.setAttribute("data-mode", pref.mode);
        toggle.textContent = "▾";
        toggle.setAttribute("aria-label", "More ways to open externally");
        toggle.setAttribute("title", "More ways to open externally");
        clearBtn.hidden = false;
        clearBtn.textContent = "Clear “" + extModeLabel(pref.mode, android) + "” as default";
        remember.parentNode.hidden = true;
      } else {
        primary.hidden = true;
        primary.removeAttribute("data-mode");
        toggle.textContent = tr("media.openExternallyMenu");
        toggle.removeAttribute("aria-label");
        toggle.removeAttribute("title");
        clearBtn.hidden = true;
        remember.parentNode.hidden = false;
      }
    }

    function launch(mode) {
      var url = String(getUrl() || "");
      clearFail();
      feedback("");
      if (!url) {
        feedback("No stream link available.");
        return;
      }
      if (mode === "link") {
        var w = null;
        try {
          w = root.open(extAbsolute(url), "_blank", "noopener,noreferrer");
        } catch (e) {}
        if (!w) extNavigate(extAbsolute(url));
        return;
      }
      var href = mode === "intent" ? extIntentUrl(url) : extVlcUrl(url);
      if (!href) {
        feedback("This link can't be opened externally.");
        return;
      }
      leftPage = false;
      extNavigate(href);
      failTimer = setTimeout(function () {
        failTimer = null;
        if (leftPage) return;
        try {
          if (document.visibilityState === "hidden") return;
        } catch (e) {}
        feedback(
          android
            ? "No player opened — try Open stream link, or install VLC."
            : "VLC didn't open — try Open stream link, or Get VLC / Setup."
        );
      }, EXT_FAIL_MS);
    }

    function choose(mode) {
      if (remember.checked && !remember.parentNode.hidden) {
        extWritePref(mode);
        remember.checked = false;
      }
      setOpen(false);
      launch(mode);
    }

    toggle.addEventListener("click", function () {
      setOpen(!open, !open);
    });
    primary.addEventListener("click", function () {
      var m = primary.getAttribute("data-mode");
      if (m) launch(m);
    });
    menu.addEventListener("click", function (ev) {
      var t = ev.target && ev.target.closest ? ev.target.closest(".ct-ext-item") : null;
      if (!t) return;
      var mode = t.getAttribute("data-mode");
      var act = t.getAttribute("data-act");
      if (mode) {
        choose(mode);
      } else if (act === "copy") {
        setOpen(false);
        extCopy(extAbsolute(getUrl())).then(function (ok) {
          feedback(ok ? "Link copied." : "Couldn't copy — long-press the link instead.");
        });
      } else if (act === "clear") {
        extWritePref("");
        setOpen(false);
        feedback("Default cleared.");
      } else if (act === "setup") {
        setOpen(false);
      }
    });
    wrap.addEventListener("keydown", function (ev) {
      if (!open) return;
      var list = items();
      var idx = list.indexOf(document.activeElement);
      if (ev.key === "Escape") {
        ev.preventDefault();
        setOpen(false);
        toggle.focus();
      } else if (ev.key === "ArrowDown") {
        ev.preventDefault();
        if (list.length) list[(idx + 1) % list.length].focus();
      } else if (ev.key === "ArrowUp") {
        ev.preventDefault();
        if (list.length) list[(idx - 1 + list.length) % list.length].focus();
      } else if (ev.key === "Home") {
        ev.preventDefault();
        if (list.length) list[0].focus();
      } else if (ev.key === "End") {
        ev.preventDefault();
        if (list.length) list[list.length - 1].focus();
      } else if (ev.key === "Tab") {
        setOpen(false);
      }
    });
    function onDocClick(ev) {
      if (!wrap.isConnected) {
        destroy();
        return;
      }
      if (open && !wrap.contains(ev.target)) setOpen(false);
    }
    function onPrefChange() {
      if (!wrap.isConnected) {
        destroy();
        return;
      }
      refreshPref();
    }
    document.addEventListener("click", onDocClick, true);
    document.addEventListener(EXT_PREF_EVENT, onPrefChange);
    refreshPref();

    function destroy() {
      clearFail();
      document.removeEventListener("click", onDocClick, true);
      document.removeEventListener(EXT_PREF_EVENT, onPrefChange);
      document.removeEventListener("visibilitychange", onVis);
      root.removeEventListener("pagehide", onLeave);
    }

    return {
      el: wrap,
      update: function (opts) {
        opts = opts || {};
        wrap.hidden = !opts.show;
        var text = opts.message || "";
        msgEl.textContent = text;
        msgEl.hidden = !text;
        if (!opts.show) {
          setOpen(false);
          feedback("");
        }
      },
      destroy: destroy,
    };
  }

  function defineElements() {
    if (typeof HTMLElement === "undefined" || !root.customElements) return;
    ensureStyle();

    /* ---------- ct-affirm (cover children until confirmed) ---------- */
    if (!customElements.get("ct-affirm")) {
      function affirmCopy() {
        return {
          movie: {
            title: tr("affirm.movieTitleAlt"),
            body: tr("affirm.movieBodyAlt"),
            label: tr("affirm.movieLabelAlt"),
            confirm: tr("affirm.ok"),
            tvConfirm: tr("affirm.movieTvConfirm"),
            tvNote: tr("affirm.movieTvNote"),
          },
          photo: {
            title: tr("affirm.photoTitleAlt"),
            body: tr("affirm.photoBody"),
            label: tr("affirm.photoLabelAlt"),
            confirm: tr("affirm.ok"),
            tvConfirm: tr("affirm.photoTvConfirm"),
            tvNote: tr("affirm.photoTvNote"),
          },
          def: {
            title: tr("affirm.defaultTitle"),
            body: tr("affirm.defaultBodyAlt"),
            label: tr("affirm.defaultLabel"),
            confirm: tr("affirm.continue"),
            tvConfirm: tr("affirm.defaultTvConfirm"),
            tvNote: tr("affirm.defaultTvNote"),
          },
        };
      }
      var affirmSeq = 0;

      class CtAffirm extends HTMLElement {
        connectedCallback() {
          var self = this;
          if (!this._onChange) {
            this._onChange = function (ev) {
              if (ev && ev.type === "storage") {
                var k = ev.key;
                if (k != null && k !== AFFIRM_DISABLED_KEY && k !== affirmStorageKey(self.getAttribute("key"))) {
                  return;
                }
              }
              self._apply(false);
            };
          }
          root.addEventListener("storage", this._onChange);
          root.addEventListener(AFFIRM_CHANGE_EVENT, this._onChange);
          if (this._inited) {
            this._apply(false);
            return;
          }
          var doc = root.document;
          if (doc && doc.readyState === "loading" && !this._loadWait) {
            // Parser-created: children arrive after this callback. Hide them as
            // they land, and finish once the document is parsed.
            this._loadWait = true;
            this._startLoadCover();
            doc.addEventListener(
              "DOMContentLoaded",
              function () {
                self._stopLoadCover();
                self._loadWait = false;
                self._init();
              },
              { once: true }
            );
            return;
          }
          this._init();
        }
        disconnectedCallback() {
          root.removeEventListener("storage", this._onChange);
          root.removeEventListener(AFFIRM_CHANGE_EVENT, this._onChange);
        }
        _decideReveal() {
          return ctAffirmDisabled() || affirmAcked(this.getAttribute("key"));
        }
        _startLoadCover() {
          if (this._decideReveal() || typeof MutationObserver === "undefined") return;
          var self = this;
          this._held = this._held || document.createDocumentFragment();
          this._mo = new MutationObserver(function () {
            self._holdContent();
          });
          this._mo.observe(this, { childList: true });
          this._holdContent();
        }
        _stopLoadCover() {
          if (this._mo) {
            this._mo.disconnect();
            this._mo = null;
          }
        }
        _holdContent() {
          this._held = this._held || document.createDocumentFragment();
          var n = this.firstChild;
          while (n) {
            var next = n.nextSibling;
            if (n !== this._card) this._held.appendChild(n);
            n = next;
          }
        }
        _init() {
          this._inited = true;
          this._apply(false);
        }
        /** Apply current storage state: reveal or (re)cover. */
        _apply(userInitiated) {
          if (!this._inited) return;
          if (this._decideReveal()) this._reveal(userInitiated);
          else this._cover();
        }
        _copy() {
          var kind = String(this.getAttribute("kind") || "").toLowerCase();
          var copy = affirmCopy();
          return copy[kind] || copy.def;
        }
        _cover() {
          if (this._card) return;
          this.removeAttribute("data-tv");
          var tv = affirmIsTv(this);
          var c = this._copy();
          var self = this;
          // Unmount children: connectedCallbacks (ct-video etc.) must not run.
          this._holdContent();
          var uid = "ct-affirm-" + ++affirmSeq;
          var title = this.getAttribute("title") || c.title;
          var body = this.getAttribute("body") || c.body;
          var label = this.getAttribute("label") || c.label;
          var confirm = tv ? c.tvConfirm : this.getAttribute("confirm") || c.confirm;
          var card = document.createElement("div");
          card.className = "ct-affirm-card";
          card.setAttribute("role", "group");
          card.setAttribute("aria-labelledby", uid + "-t");
          card.setAttribute("aria-describedby", uid + "-b");
          card.innerHTML =
            '<p class="ct-affirm-title" id="' + uid + '-t">' + esc(title) + "</p>" +
            '<p class="ct-affirm-body" id="' + uid + '-b">' + esc(body) + "</p>" +
            (tv
              ? ""
              : '<label class="ct-affirm-check"><input type="checkbox" data-ct="check"><span>' + esc(label) + "</span></label>") +
            '<button type="button" class="ct-affirm-ok" data-ct="ok" autofocus' +
            (tv ? "" : ' aria-disabled="true"') + ">" + esc(confirm) + "</button>" +
            (tv
              ? '<p class="ct-affirm-note">' + esc(c.tvNote) + "</p>"
              : '<p class="ct-affirm-warn" data-ct="warn" role="alert" hidden>Tick the box to continue.</p>');
          this._card = card;
          this.appendChild(card);
          this.setAttribute("data-state", "covered");
          if (tv) this.setAttribute("data-tv", "1");
          else this.removeAttribute("data-tv");
          this.removeAttribute("data-affirm");
          var chk = card.querySelector('[data-ct="check"]');
          var ok = card.querySelector('[data-ct="ok"]');
          var warn = card.querySelector('[data-ct="warn"]');
          if (chk) {
            chk.addEventListener("change", function () {
              ok.setAttribute("aria-disabled", chk.checked ? "false" : "true");
              if (chk.checked && warn) warn.hidden = true;
            });
          }
          ok.addEventListener("click", function (ev) {
            ev.preventDefault();
            if (chk && !chk.checked) {
              if (warn) warn.hidden = false;
              chk.focus();
              return;
            }
            self._confirm(tv);
          });
          if (tv) {
            // One Select must be enough: focus the lone button now and after layout.
            // With several covers on the page the first one keeps focus.
            var focusOk = function () {
              try {
                var act = document.activeElement;
                var taken =
                  act && act !== ok && act.classList && act.classList.contains("ct-affirm-ok") && act.isConnected;
                if (!taken && self._card === card && self.isConnected) ok.focus();
              } catch (e1) {}
            };
            focusOk();
            var again = focusOk;
            if (typeof requestAnimationFrame === "function") requestAnimationFrame(again);
            else setTimeout(again, 0);
          }
        }
        _confirm(tv) {
          var key = this.getAttribute("key");
          this._reveal(true);
          // Writes notify every mounted ct-affirm (same key, or all on TV).
          affirmLsSet(affirmStorageKey(key), "1");
          if (tv) affirmLsSet(AFFIRM_DISABLED_KEY, "1");
          affirmNotify();
          try {
            this.dispatchEvent(
              new CustomEvent("ct-affirm-confirm", {
                bubbles: true,
                detail: { key: affirmKey(key), tv: !!tv, disabled: !!tv },
              })
            );
          } catch (e) {}
        }
        _reveal(userInitiated) {
          var wasCovered = !!this._card;
          if (this._card) {
            if (this._card.parentNode === this) this.removeChild(this._card);
            this._card = null;
          }
          if (this._mo) this._stopLoadCover();
          if (this._held && this._held.childNodes.length) this.appendChild(this._held);
          this.setAttribute("data-state", "revealed");
          this.setAttribute("data-affirm", ctAffirmDisabled() ? "disabled" : "confirmed");
          if (!wasCovered || !userInitiated) return;
          // Move focus onto the revealed content (the cover button just vanished).
          var target = this.querySelector(
            'a[href],button:not([disabled]),input:not([disabled]),select,textarea,[tabindex]:not([tabindex="-1"])'
          );
          if (!target) {
            this.setAttribute("tabindex", "-1");
            target = this;
          }
          try {
            target.focus();
          } catch (e) {}
        }
      }
      customElements.define("ct-affirm", CtAffirm);
    }

    /* ---------- ct-carousel ---------- */
    if (!customElements.get("ct-carousel")) {
      class CtCarousel extends HTMLElement {
        static get observedAttributes() {
          return ["src", "mode"];
        }
        connectedCallback() {
          if (!this._loaded) this._load();
        }
        attributeChangedCallback(name, oldV, newV) {
          if (oldV === newV) return;
          if (name === "src" && this.isConnected) this._load();
        }
        _load() {
          var self = this;
          var raw = this.getAttribute("src");
          if (!raw) return;
          var url = resolveUrl(raw, this);
          this._loaded = true;
          this.innerHTML = '<span class="ct-car-status">Loading…</span>';
          fetchJson(url).then(
            function (data) {
              if (self.getAttribute("src") !== raw) return;
              self._render(data, url);
            },
            function () {
              self.innerHTML = '<span class="ct-car-status"></span>';
              self.firstChild.textContent = tr("carousel.loadError");
              self._loaded = false;
            }
          );
        }
        _render(data, base) {
          var self = this;
          var items = (data && data.items) || [];
          this.textContent = "";
          if (!items.length) {
            this.innerHTML = '<span class="ct-car-status"></span>';
            this.firstChild.textContent = tr("carousel.empty");
            return;
          }
          var row = document.createElement("div");
          row.className = "ct-car-row";
          row.setAttribute("role", "list");
          items.forEach(function (it) {
            if (!it) return;
            var abs = function (v) {
              if (!v) return "";
              try {
                return new URL(String(v), base).toString();
              } catch (e) {
                return String(v);
              }
            };
            var slug = String(it.slug || "").trim();
            if (!slug && it.readme) {
              var rm = String(it.readme).replace(/\\/g, "/");
              var mSlug = rm.match(/\/FanMixes\/([^\/]+)\//i);
              if (mSlug) slug = mSlug[1];
            }
            var detail = {
              title: String(it.title || ""),
              year: it.year == null ? "" : it.year,
              readme: abs(it.readme),
              poster: abs(it.poster),
              slug: slug,
              topic: slug,
              open: self.getAttribute("open") || "",
            };
            var card = document.createElement("button");
            card.type = "button";
            card.className = "ct-car-card";
            card.setAttribute("role", "listitem");
            card.title = detail.title;
            var poster = detail.poster && !isUnsafeUrl(detail.poster)
              ? '<img class="ct-car-poster" loading="lazy" alt="" src="' + esc(detail.poster) + '">'
              : '<span class="ct-car-poster"></span>';
            card.innerHTML =
              poster +
              '<span class="ct-car-title">' + esc(detail.title) + "</span>" +
              (detail.year !== "" ? '<span class="ct-car-year">' + esc(detail.year) + "</span>" : "");
            card.addEventListener("click", function () {
              self.dispatchEvent(
                new CustomEvent("ct-carousel-open", {
                  bubbles: true,
                  composed: true,
                  detail: detail,
                })
              );
            });
            card.addEventListener("keydown", function (ev) {
              if (
                ev.key !== "ArrowLeft" &&
                ev.key !== "ArrowRight" &&
                ev.key !== "ArrowUp" &&
                ev.key !== "ArrowDown"
              ) {
                return;
              }
              var cards = Array.prototype.slice.call(
                row.querySelectorAll(".ct-car-card")
              );
              var idx = cards.indexOf(card);
              if (idx < 0) return;
              var next = -1;
              var pick =
                typeof window !== "undefined" &&
                window.CleverTreeRoom &&
                typeof window.CleverTreeRoom.pickSpatialFocusTarget === "function"
                  ? window.CleverTreeRoom.pickSpatialFocusTarget
                  : null;
              if (
                pick &&
                (ev.key === "ArrowUp" ||
                  ev.key === "ArrowDown" ||
                  self.getAttribute("mode") === "grid")
              ) {
                var rects = cards.map(function (c) {
                  var r = c.getBoundingClientRect();
                  return {
                    left: r.left,
                    top: r.top,
                    width: r.width,
                    height: r.height,
                  };
                });
                var dx =
                  ev.key === "ArrowRight" ? 1 : ev.key === "ArrowLeft" ? -1 : 0;
                var dy =
                  ev.key === "ArrowDown" ? 1 : ev.key === "ArrowUp" ? -1 : 0;
                next = pick(rects, idx, dx, dy);
                if (
                  next < 0 &&
                  dx !== 0 &&
                  window.CleverTreeRoom.pickHorizontalWrapTarget
                ) {
                  next = window.CleverTreeRoom.pickHorizontalWrapTarget(
                    rects,
                    idx,
                    dx
                  );
                }
              } else if (ev.key === "ArrowRight") {
                next = Math.min(cards.length - 1, idx + 1);
              } else if (ev.key === "ArrowLeft") {
                next = Math.max(0, idx - 1);
              }
              if (next < 0 || next === idx) return;
              ev.preventDefault();
              ev.stopPropagation();
              try {
                cards[next].focus();
                cards[next].scrollIntoView({
                  block: "nearest",
                  inline: "nearest",
                });
              } catch (eNav) {}
            });
            row.appendChild(card);
          });
          this.appendChild(row);
        }
      }
      customElements.define("ct-carousel", CtCarousel);
    }

    /* ---------- ct-video ---------- */
    if (!customElements.get("ct-video")) {
      class CtVideo extends HTMLElement {
        connectedCallback() {
          if (this._built) return;
          this._built = true;
          var self = this;
          var label = this.getAttribute("label") || "";
          this.innerHTML =
            '<div class="ct-toolbar">' +
            '<button type="button" class="ct-btn" data-ct="play"></button>' +
            '<button type="button" class="ct-btn secondary" data-ct="fs" hidden aria-label="Fullscreen">⛶</button>' +
            (label ? '<span class="ct-label">' + esc(label) + "</span>" : "") +
            "</div>" +
            '<span class="ct-hint" data-ct="hint" hidden>' +
            tr("media.autoplayBlocked") +
            "</span>" +
            '<div class="ct-ext-slot" data-ct="ext"></div>' +
            '<div class="ct-player" data-ct="player"></div>';
          this._btn = this.querySelector('[data-ct="play"]');
          this._fs = this.querySelector('[data-ct="fs"]');
          this._hint = this.querySelector('[data-ct="hint"]');
          this._slot = this.querySelector('[data-ct="player"]');
          this._ext = mountExtMenu(
            this.querySelector('[data-ct="ext"]'),
            function () {
              return resolveUrl(self.getAttribute("src"), self);
            },
            resolveUrl(self.getAttribute("setup-href") || "/setup", self)
          );
          this._btn.addEventListener("click", function () {
            self._onPlayClick();
          });
          this._fs.addEventListener("click", function () {
            var mc = MC();
            if (mc) mc.fullscreen();
          });
          var mc = MC();
          this._unsub = mc ? mc.subscribe(function () { self._sync(); }) : null;
          this._sync();
          try {
            if (root.ClevertreeWatchTogether && root.ClevertreeWatchTogether.bindVideoButton) {
              root.ClevertreeWatchTogether.bindVideoButton(this);
            } else if (typeof CustomEvent === "function") {
              document.dispatchEvent(
                new CustomEvent("ct-video-upgraded", { detail: this })
              );
            }
          } catch (eWatch) {}
          // Default: never autoplay. Only an SI surface that opts in via
          // [data-si-autoplay-ok] ancestor + data-autoplay on the element may.
          if (
            this.hasAttribute("data-autoplay") &&
            this.closest &&
            this.closest("[data-si-autoplay-ok]")
          ) {
            this._start();
          }
        }
        disconnectedCallback() {
          if (this._unsub) this._unsub();
          this._unsub = null;
          this._built = false;
          if (this._ext) this._ext.destroy();
          this._ext = null;
          var mc = MC();
          if (mc && mc.isActiveFor(this)) mc.stop();
        }
        _mine() {
          var mc = MC();
          return mc && mc.isActiveFor(this) ? mc.getState() : null;
        }
        _sync() {
          if (!this._btn) return;
          var st = this._mine();
          var label = tr("media.play");
          if (st && st.playing) label = tr("media.pause");
          else if (st && st.needsPlay) label = tr("media.tapToPlay");
          else if (st) label = tr("media.resume");
          this._btn.textContent = label;
          this._hint.hidden = !(st && st.needsPlay);
          if (this._hint) {
            this._hint.textContent = tr("media.autoplayBlocked");
          }
          this._fs.hidden = !(st && st.kind === "video");
          this._syncExt(st);
        }
        /** Unplayable / failed / risky media → error chip + "Open externally" menu. */
        _syncExt(st) {
          if (!this._ext) return;
          var url = resolveUrl(this.getAttribute("src"), this);
          var verdict = extAssess(url, "video");
          var message = "";
          var show = false;
          if (st && st.error) {
            message = extFriendlyError(st.error);
            show = true;
          } else if (this._startError) {
            message = extFriendlyError(this._startError);
            show = true;
          } else if (verdict.level === "unplayable") {
            message = verdict.reason;
            show = true;
          } else if (verdict.level === "risky" && url) {
            show = true; /* quiet menu: HEVC / DTS / MKV may fail in-browser */
          }
          this._ext.update({ show: show, message: message });
        }
        _parseTracks() {
          var raw =
            this.getAttribute("tracks") || this.getAttribute("subtitles") || "";
          if (!raw) return null;
          try {
            var parsed = JSON.parse(raw);
            if (Array.isArray(parsed)) {
              return parsed
                .map(function (t) {
                  if (!t) return null;
                  var src = resolveUrl(t.src || t.url || "", this);
                  if (!src) return null;
                  return {
                    src: src,
                    label: t.label || tr("media.subtitles"),
                    lang: t.lang || t.srclang || "en",
                    default: !!(t.default || t.isDefault),
                  };
                }, this)
                .filter(Boolean);
            }
          } catch (e) {}
          /* Comma-separated VTT URLs fallback. */
          return String(raw)
            .split(",")
            .map(function (s) {
              var src = resolveUrl(s.trim(), this);
              return src ? { src: src, label: tr("media.subtitles"), lang: "en" } : null;
            }, this)
            .filter(Boolean);
        }
        _start() {
          var mc = MC();
          if (!mc) return;
          var url = resolveUrl(this.getAttribute("src"), this);
          if (!url) return;
          var self = this;
          var tracks = this._parseTracks();
          this._startError = "";
          if (extAssess(url, "video").level === "unplayable") {
            this._startError = "media-error";
            this._syncExt(null);
            return;
          }
          mc.play(url, {
            kind: "video",
            owner: this,
            container: this._slot,
            poster: this.getAttribute("poster") || undefined,
            tracks: tracks || undefined,
          }).then(function (res) {
            if (res && !res.ok && !res.needsPlay && !res.superseded) {
              self._startError = res.error || "play-failed";
            }
            self._sync();
          });
        }
        _onPlayClick() {
          var mc = MC();
          if (!mc) return;
          var st = this._mine();
          if (!st) return this._start();
          if (st.playing) mc.pause();
          else mc.resume().then(this._sync.bind(this));
        }
      }
      customElements.define("ct-video", CtVideo);
    }

    /* ---------- ct-playlist (M3U + nested stack) ---------- */
    if (!customElements.get("ct-playlist")) {
      class CtPlaylist extends HTMLElement {
        connectedCallback() {
          if (this._built) return;
          this._built = true;
          var self = this;
          this.innerHTML =
            '<div class="ct-player-bar" role="group" aria-label="Playlist playback">' +
            '<div class="ct-transport">' +
            '<button type="button" class="ct-btn ct-icon" data-ct="prev" aria-label="Previous" title="Previous">⏮</button>' +
            '<button type="button" class="ct-btn ct-icon" data-ct="play" aria-label="Play" title="Play">▶</button>' +
            '<button type="button" class="ct-btn ct-icon" data-ct="next" aria-label="Next" title="Next">⏭</button>' +
            '<div class="ct-vol" data-ct="vol-wrap">' +
            '<input type="range" class="ct-vol-range" data-ct="vol"' +
            ' min="0" max="100" step="1" value="25"' +
            ' aria-label="Volume"' +
            ' aria-valuemin="0" aria-valuemax="100" aria-valuenow="25"' +
            ' aria-valuetext="25 percent"' +
            ' title="Volume — drag or scroll to adjust">' +
            "</div>" +
            "</div>" +
            '<div class="ct-sep" aria-hidden="true"></div>' +
            '<div class="ct-now">' +
            '<span class="ct-now-title is-idle" data-ct="now">Nothing playing</span>' +
            "</div>" +
            "</div>" +
            '<span class="ct-hint" data-ct="hint" hidden>Autoplay blocked — tap ▶</span>' +
            '<div class="ct-ext-slot" data-ct="ext"></div>';
          this._btn = this.querySelector('[data-ct="play"]');
          this._now = this.querySelector('[data-ct="now"]');
          this._hint = this.querySelector('[data-ct="hint"]');
          this._vol = this.querySelector('[data-ct="vol"]');
          this._volWrap = this.querySelector('[data-ct="vol-wrap"]');
          this.querySelector('[data-ct="prev"]').addEventListener("click", function () {
            self._prev();
          });
          this._btn.addEventListener("click", function () {
            self._onPlayPause();
          });
          this.querySelector('[data-ct="next"]').addEventListener("click", function () {
            self._next();
          });
          this._stack = [];
          this._lastTitle = "";
          this._busy = false;
          this._busyLabel = "";
          this._localError = "";
          this._volume = 0.25;
          this._fadeInMs = 1200;
          this._fadeOutMs = 800;
          this._wireVolume();
          this._curUrl = "";
          this._ext = mountExtMenu(
            this.querySelector('[data-ct="ext"]'),
            function () {
              return self._curUrl || self._rootUrl || "";
            },
            resolveUrl(self.getAttribute("setup-href") || "/setup", self)
          );
          var mc = MC();
          this._unsub = mc ? mc.subscribe(function () { self._sync(); }) : null;
          this._sync();
          this._prefetchRoot();
          var ap = this.getAttribute("autoplay");
          if (ap && ap !== "0" && ap !== "false") {
            this._prefetchRoot().then(function () {
              var m = MC();
              if (m && m.getState().active && !m.isActiveFor(self)) return;
              if (self.isConnected) self._startPlayback();
            });
          }
        }
        disconnectedCallback() {
          if (this._unsub) this._unsub();
          this._unsub = null;
          this._built = false;
          this._stack = [];
          this._busy = false;
          this._localError = "";
          if (this._ext) this._ext.destroy();
          this._ext = null;
          var mc = MC();
          if (mc && mc.isActiveFor(this)) mc.stop();
        }
        _setBusy(on, label) {
          this._busy = !!on;
          this._busyLabel = on ? String(label || "Loading…") : "";
          if (on) this._localError = "";
          this._sync();
        }
        _setLocalError(msg) {
          this._busy = false;
          this._busyLabel = "";
          this._localError = String(msg || "").trim();
          this._sync();
        }
        _friendlyError(code, detail) {
          var c = String(code || "").toLowerCase();
          if (c === "media-error") return "Couldn't play this track";
          if (c === "play-failed") return "Playback failed";
          if (c === "no-url") return "Missing track URL";
          if (c === "no-active") return "Nothing to resume";
          if (c === "no-dom") return "Player unavailable";
          if (c.indexOf("http") === 0 || /^http\s+\d+/.test(c)) {
            return "Couldn't load playlist";
          }
          var d = String(detail || "").trim();
          if (d) return d.length > 72 ? d.slice(0, 69) + "…" : d;
          if (code) return String(code);
          return "Playback error";
        }
        _prefetchRoot() {
          var self = this;
          if (this._pre) return this._pre;
          var url = resolveUrl(this.getAttribute("src"), this);
          this._rootUrl = url;
          if (!url) {
            this._rootFrame = null;
            this._setLocalError("No playlist URL");
            this._pre = Promise.resolve();
            return this._pre;
          }
          this._setBusy(true, "Loading playlist…");
          this._pre = this._loadFrame(url).then(
            function (frame) {
              self._rootFrame = frame;
              self._busy = false;
              self._busyLabel = "";
              if (!frame || !frame.entries || !frame.entries.length) {
                self._localError = "Playlist empty";
              } else {
                self._localError = "";
              }
              self._sync();
            },
            function (err) {
              self._rootFrame = null;
              self._setLocalError(
                self._friendlyError(
                  err && err.message,
                  "Couldn't load playlist"
                )
              );
            }
          );
          return this._pre;
        }
        _loadFrame(url) {
          var self = this;
          var abs = resolveUrl(url, this);
          return fetchText(abs).then(function (text) {
            var parsed = parseM3u(text);
            var entries = (parsed.entries || []).map(function (e) {
              return {
                url: resolveUrl(e.url, self),
                title: e.title,
                kind: e.kind,
              };
            });
            if (parsed.random) shuffleInPlace(entries);
            return { url: abs, entries: entries, idx: 0 };
          });
        }
        _mine() {
          var mc = MC();
          return mc && mc.isActiveFor(this) ? mc.getState() : null;
        }
        _titleFromUrl(url) {
          try {
            var path = String(url || "").split("?")[0].split("#")[0];
            var base = path.split("/").pop() || "";
            base = decodeURIComponent(base).replace(/\+/g, " ");
            return base.replace(/\.[a-z0-9]{2,5}$/i, "") || "";
          } catch (e) {
            return "";
          }
        }
        _trackTitle() {
          var frame = this._frame();
          if (frame && frame.entries && frame.entries[frame.idx]) {
            var entry = frame.entries[frame.idx];
            if (entry && entry.kind !== "playlist") {
              var title =
                (entry.title && String(entry.title).trim()) ||
                this._titleFromUrl(entry.url);
              if (title) {
                this._lastTitle = title;
                return title;
              }
            }
          }
          return this._lastTitle || "";
        }
        _sync() {
          if (!this._btn) return;
          var st = this._mine();
          var mc = MC();
          var global = mc ? mc.getState() : null;
          var icon = "▶";
          var label = "Play";
          if (st && st.playing) {
            icon = "⏸";
            label = "Pause";
          } else if (st && st.needsPlay) {
            icon = "▶";
            label = "Play";
          } else if (st) {
            icon = "▶";
            label = "Resume";
          } else if (global && global.suspended) {
            icon = "⏸";
            label = "Paused";
          }
          this._btn.textContent = icon;
          this._btn.setAttribute("aria-label", label);
          this._btn.setAttribute("title", label);
          this._hint.hidden = !(st && st.needsPlay);
          if (this._now) this._paintNow(st, global);
        }
        _paintNow(st, global) {
          var text = "Nothing playing";
          var tone = "idle"; /* idle | status | loading | error | playing */
          if (this._busy) {
            text = this._busyLabel || "Loading…";
            tone = "loading";
          } else if (this._localError) {
            text = this._localError;
            tone = "error";
          } else if (st && st.error) {
            text = this._friendlyError(st.error);
            tone = "error";
          } else if (st && st.needsPlay) {
            text = "Tap ▶ to play";
            tone = "status";
          } else if (st && st.playing) {
            text = this._trackTitle() || "Playing…";
            tone = "playing";
          } else if (st && !st.playing) {
            text = "Paused";
            tone = "status";
          } else if (global && global.suspended) {
            text = "Paused for video";
            tone = "status";
          } else if (!this._rootUrl) {
            text = "No playlist URL";
            tone = "error";
          } else if (this._rootFrame && !this._rootFrame.entries.length) {
            text = "Playlist empty";
            tone = "error";
          }
          this._now.textContent = text;
          this._now.setAttribute("title", text);
          this._now.classList.toggle("is-idle", tone === "idle");
          this._now.classList.toggle("is-status", tone === "status");
          this._now.classList.toggle("is-loading", tone === "loading");
          this._now.classList.toggle("is-error", tone === "error");
          this._syncExt(tone, text);
        }
        /** Track/playlist failed in-browser → offer VLC / app / stream link. */
        _syncExt(tone, text) {
          if (!this._ext) return;
          var benign =
            text === "No playlist URL" ||
            text === "Playlist empty" ||
            text === "End of playlist" ||
            text === "Player unavailable";
          var url = this._curUrl || this._rootUrl || "";
          this._ext.update({ show: tone === "error" && !benign && !!url, message: "" });
        }
        _frame() {
          return this._stack.length
            ? this._stack[this._stack.length - 1]
            : null;
        }
        _onStack() {
          var urls = {};
          for (var i = 0; i < this._stack.length; i++) {
            urls[this._stack[i].url] = 1;
          }
          return urls;
        }
        _wireVolume() {
          var self = this;
          var vol = this._vol;
          var wrap = this._volWrap || vol;
          if (!vol) return;
          function onInput() {
            self._setVolume(Number(vol.value) / 100);
          }
          vol.addEventListener("input", onInput);
          vol.addEventListener("change", onInput);
          /* Wheel over the slider (or its hit area) nudges volume. */
          wrap.addEventListener(
            "wheel",
            function (ev) {
              if (ev.ctrlKey || ev.metaKey) return;
              ev.preventDefault();
              var raw =
                Math.abs(ev.deltaY) >= Math.abs(ev.deltaX)
                  ? ev.deltaY
                  : ev.deltaX;
              if (!raw) return;
              /* Line/page deltas → coarse steps; pixel deltas → finer. */
              var step =
                ev.deltaMode === 1
                  ? 0.05
                  : ev.deltaMode === 2
                    ? 0.15
                    : 0.04;
              self._nudgeVolume(raw > 0 ? -step : step);
            },
            { passive: false }
          );
          this._paintVolume();
        }
        _paintVolume() {
          var vol = this._vol;
          if (!vol) return;
          var pct = Math.round(Math.max(0, Math.min(1, this._volume || 0)) * 100);
          if (String(vol.value) !== String(pct)) vol.value = String(pct);
          vol.setAttribute("aria-valuenow", String(pct));
          vol.setAttribute("aria-valuetext", pct + " percent");
          vol.setAttribute("title", "Volume " + pct + "% — drag or scroll to adjust");
        }
        _setVolume(level) {
          var next = Math.max(0, Math.min(1, Number(level)));
          if (!(next >= 0)) next = 0;
          this._volume = Math.round(next * 100) / 100;
          this._paintVolume();
          var mc = MC();
          if (mc && typeof mc.setVolume === "function" && this._mine()) {
            mc.setVolume(this._volume);
          }
        }
        _nudgeVolume(delta) {
          this._setVolume((this._volume || 0.25) + Number(delta || 0));
        }
        _advance() {
          var frame = this._frame();
          if (!frame) return Promise.resolve();
          this._localError = "";
          frame.idx++;
          this._setBusy(true, "Loading next…");
          return this._playNext();
        }
        _next() {
          var mc = MC();
          if (!mc) return;
          if (!this._mine() && !this._stack.length) {
            this._startPlayback();
            return;
          }
          this._advance();
        }
        _prev() {
          var self = this;
          var mc = MC();
          if (!mc) return;
          if (!this._mine() && !this._stack.length) {
            this._startPlayback();
            return;
          }
          var el = typeof mc.getElement === "function" ? mc.getElement() : null;
          if (el && typeof el.currentTime === "number" && el.currentTime > 2.5) {
            try {
              el.currentTime = 0;
            } catch (e) {}
            return;
          }
          var frame = this._frame();
          if (!frame) return;
          if (frame.idx > 0) {
            frame.idx--;
            this._playNext();
            return;
          }
          if (this._stack.length > 1) {
            this._stack.pop();
            frame = this._frame();
            if (!frame) return;
            if (frame.idx > 0) frame.idx--;
            this._playNext();
            return;
          }
          /* Root start: restart current track. */
          this._playNext();
        }
        _playNext() {
          var self = this;
          var mc = MC();
          if (!mc) {
            this._setLocalError("Player unavailable");
            return Promise.resolve();
          }
          var frame = this._frame();
          while (frame && frame.idx >= frame.entries.length) {
            this._stack.pop();
            frame = this._frame();
            if (frame) frame.idx++;
          }
          if (!frame) {
            this._busy = false;
            this._busyLabel = "";
            if (!this._localError) this._localError = "End of playlist";
            this._sync();
            return Promise.resolve();
          }
          var entry = frame.entries[frame.idx];
          if (!entry || !entry.url) {
            frame.idx++;
            return this._playNext();
          }
          if (entry.kind === "playlist") {
            if (this._onStack()[entry.url]) {
              frame.idx++;
              return this._playNext();
            }
            this._setBusy(true, "Loading album…");
            return this._loadFrame(entry.url).then(
              function (child) {
                if (!child.entries.length) {
                  frame.idx++;
                  return self._playNext();
                }
                self._stack.push(child);
                return self._playNext();
              },
              function () {
                /* Skip broken nested playlist; surface only if nothing else plays. */
                frame.idx++;
                return self._playNext();
              }
            );
          }
          this._curUrl = entry.url;
          var pendingTitle =
            (entry.title && String(entry.title).trim()) ||
            this._titleFromUrl(entry.url) ||
            "track";
          this._setBusy(true, "Loading " + pendingTitle + "…");
          return mc
            .play(entry.url, {
              kind: "audio",
              role: "lobby",
              owner: this,
              volume: self._volume,
              fadeInMs: self._fadeInMs,
              fadeOutMs: self._fadeOutMs,
              onended: function () {
                self._advance();
              },
            })
            .then(function (res) {
              self._busy = false;
              self._busyLabel = "";
              if (res && res.ok) {
                self._localError = "";
                self._lastTitle = pendingTitle;
              } else if (res && res.needsPlay) {
                self._localError = "";
                self._lastTitle = pendingTitle;
              } else if (res && res.superseded) {
                /* Another owner took over — leave their status alone. */
              } else {
                self._localError = self._friendlyError(
                  res && res.error,
                  "Couldn't play " + pendingTitle
                );
              }
              self._sync();
              return res;
            })
            .catch(function (err) {
              self._setLocalError(
                self._friendlyError(
                  err && err.message,
                  "Couldn't play " + pendingTitle
                )
              );
            });
        }
        _startPlayback() {
          var self = this;
          this._wantLobby = true;
          this._localError = "";
          this._setBusy(true, "Starting…");
          return this._prefetchRoot().then(function () {
            if (!self._rootFrame || !self._rootFrame.entries.length) {
              self._setLocalError(
                self._localError || "Playlist empty"
              );
              return;
            }
            /* Fresh stack each start; re-shuffle by reloading root. */
            self._setBusy(true, "Loading playlist…");
            return self._loadFrame(self._rootUrl).then(
              function (frame) {
                self._rootFrame = frame;
                self._stack = [frame];
                return self._playNext();
              },
              function (err) {
                self._setLocalError(
                  self._friendlyError(
                    err && err.message,
                    "Couldn't load playlist"
                  )
                );
              }
            );
          });
        }
        _onPlayPause() {
          var self = this;
          var mc = MC();
          if (!mc) {
            this._setLocalError("Player unavailable");
            return;
          }
          var st = this._mine();
          if (!st) return this._startPlayback();
          if (st.playing) {
            mc.pause();
            this._sync();
          } else {
            this._setBusy(true, "Resuming…");
            mc.resume().then(
              function (res) {
                self._busy = false;
                self._busyLabel = "";
                if (res && res.ok) self._localError = "";
                else if (res && !res.needsPlay) {
                  self._localError = self._friendlyError(
                    res && res.error,
                    "Couldn't resume"
                  );
                }
                self._sync();
              },
              function (err) {
                self._setLocalError(
                  self._friendlyError(err && err.message, "Couldn't resume")
                );
              }
            );
          }
        }
      }
      customElements.define("ct-playlist", CtPlaylist);
    }

    /* ---------- ct-music (minimal bar + library sheet) ---------- */
    var MUSIC_QUEUE_KEY = "clevertree.music.queue.v1";
    var MUSIC_PLAYLISTS_KEY = "clevertree.music.playlists.v1";
    /** Playlist facet names this device pinned to the library's Featured section. */
    var MUSIC_PINS_KEY = "clevertree.music.pins.v1";
    var MUSIC_SHUFFLE_KEY = "clevertree.music.shuffle.v1";
    var MUSIC_XFADE_KEY = "clevertree.music.crossfade.v1";
    /** Fade button cycle: off (each playlist's #EXT-CROSSFADE) → crossfade every song by N s. */
    var MUSIC_XFADE_STEPS = [0, 3, 6, 10, 15];

    function musicNewSeed() {
      return (Math.random() * 4294967296) >>> 0;
    }

    /**
     * Seeded Fisher-Yates (mulberry32) over queue positions; `first` (>= 0) goes up front. The same
     * (n, seed, first) gives the same order, so a saved seed resumes the same shuffle.
     */
    function musicShuffleOrder(n, seed, first) {
      var order = new Uint32Array(n);
      for (var i = 0; i < n; i++) order[i] = i;
      var a = seed >>> 0;
      function rnd() {
        a = (a + 0x6d2b79f5) >>> 0;
        var t = a;
        t = Math.imul(t ^ (t >>> 15), t | 1);
        t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
        return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
      }
      for (var k = n - 1; k > 0; k--) {
        var j = Math.floor(rnd() * (k + 1));
        var t = order[k];
        order[k] = order[j];
        order[j] = t;
      }
      if (first >= 0 && first < n) {
        var at = order.indexOf(first);
        order[at] = order[0];
        order[0] = first;
      }
      return order;
    }
    var MUSIC_DEFAULT_CATALOG =
      "https://clevos-music.b-cdn.net/catalog/browse.jsonl";
    var MUSIC_DEFAULT_SCHEDULE = "https://clevos.app/hooks/client/schedules/day.md";
    var MUSIC_DEFAULT_LIBRARY_SRC =
      "https://clevos-music.b-cdn.net/hooks/client/library/library.js";

    function musicReadJson(key, fallback) {
      try {
        var raw = root.localStorage && root.localStorage.getItem(key);
        if (!raw) return fallback;
        var o = JSON.parse(raw);
        return o == null ? fallback : o;
      } catch (e) {
        return fallback;
      }
    }

    function musicWriteJson(key, value) {
      try {
        if (!root.localStorage) return;
        var s = JSON.stringify(value);
        if (s.length > 1800000) {
          /* Cap: drop oldest saved playlists if oversized */
          if (key === MUSIC_PLAYLISTS_KEY && Array.isArray(value) && value.length > 1) {
            musicWriteJson(key, value.slice(1));
            return;
          }
        }
        root.localStorage.setItem(key, s);
      } catch (e) {}
    }

    function musicEnsureLibrary(src) {
      if (root.ClevertreeMusicLibrary && root.ClevertreeMusicLibrary.mount) {
        return Promise.resolve(root.ClevertreeMusicLibrary);
      }
      var url = src || MUSIC_DEFAULT_LIBRARY_SRC;
      return new Promise(function (resolve, reject) {
        var existing = document.querySelector('script[data-ct-music-lib="1"]');
        if (existing) {
          existing.addEventListener("load", function () {
            resolve(root.ClevertreeMusicLibrary);
          });
          existing.addEventListener("error", reject);
          return;
        }
        var s = document.createElement("script");
        s.src = url;
        s.async = true;
        s.setAttribute("data-ct-music-lib", "1");
        s.onload = function () {
          resolve(root.ClevertreeMusicLibrary);
        };
        s.onerror = reject;
        document.head.appendChild(s);
      });
    }

    /** Tracks carry `crossfade_s` from their list's `#EXT-CROSSFADE` (inherited by nested lists). */
    function musicFlattenM3u(rootUrl, baseEl, depth, crossfadeS) {
      depth = depth || 0;
      crossfadeS = crossfadeS | 0;
      if (depth > 6 || !rootUrl) return Promise.resolve([]);
      var abs = resolveUrl(rootUrl, baseEl);
      return fetch(abs, { credentials: "omit" })
        .then(function (r) {
          if (!r.ok) throw new Error("m3u " + r.status);
          return r.text();
        })
        .then(function (text) {
          var parsed = parseM3u(text);
          var entries = parsed.entries || [];
          if (parsed.random) shuffleInPlace(entries);
          var xf = parsed.crossfade == null ? crossfadeS : parsed.crossfade;
          var jobs = entries.map(function (ent) {
            if (ent.kind === "playlist") {
              return musicFlattenM3u(ent.url, baseEl, depth + 1, xf);
            }
            return Promise.resolve([
              {
                id: ent.url,
                title: ent.title || ent.url,
                artist: "",
                album: "",
                url: resolveUrl(ent.url, baseEl),
                youtube_id: "",
                path: "",
                playlists: [],
                crossfade_s: xf,
              },
            ]);
          });
          return Promise.all(jobs).then(function (chunks) {
            var out = [];
            chunks.forEach(function (c) {
              out.push.apply(out, c);
            });
            return out;
          });
        })
        .catch(function () {
          return [];
        });
    }

    function musicStreamTrack(url, title, baseEl) {
      var abs = resolveUrl(url, baseEl);
      return { id: abs, title: title || abs, artist: "", album: "", url: abs, youtube_id: "", path: "", playlists: [] };
    }

    /** SomaFM-style .pls → its preferred stream; File2..N are mirrors of the same station, not more tracks. */
    function musicPlsTracks(url, title, baseEl) {
      return fetch(resolveUrl(url, baseEl), { credentials: "omit" })
        .then(function (r) {
          if (!r.ok) throw new Error("pls " + r.status);
          return r.text();
        })
        .then(function (text) {
          var files = {};
          var titles = {};
          String(text || "")
            .split(/\r?\n/)
            .forEach(function (line) {
              var m = /^\s*(File|Title)(\d+)\s*=\s*(.+?)\s*$/i.exec(line);
              if (!m) return;
              (m[1].toLowerCase() === "file" ? files : titles)[m[2]] = m[3];
            });
          return Object.keys(files)
            .sort(function (a, b) {
              return a - b;
            })
            .slice(0, 1)
            .map(function (n) {
              return musicStreamTrack(files[n], title || titles[n], baseEl);
            });
        })
        .catch(function () {
          return [];
        });
    }

    if (!customElements.get("ct-music")) {
      class CtMusic extends HTMLElement {
        connectedCallback() {
          if (this._built) return;
          this._built = true;
          ensureStyle();
          var self = this;
          this._queue = [];
          this._index = 0;
          this._sheet = null;
          this._dialog = null;
          this._busy = false;
          this.innerHTML =
            '<div class="ct-music-bar" role="group" aria-label="Music playback">' +
            '<div class="ct-transport">' +
            '<button type="button" class="ct-btn ct-icon" data-ct="prev" aria-label="Previous" title="Previous">⏮</button>' +
            '<button type="button" class="ct-btn ct-icon" data-ct="play" aria-label="Play" title="Play">▶</button>' +
            '<button type="button" class="ct-btn ct-icon" data-ct="next" aria-label="Next" title="Next">⏭</button>' +
            '<button type="button" class="ct-btn ct-icon" data-ct="shuffle" aria-label="Shuffle" title="Shuffle" aria-pressed="false">🔀</button>' +
            '<button type="button" class="ct-btn ct-icon" data-ct="xfade" aria-pressed="false">Fade</button>' +
            '<button type="button" class="ct-btn ct-icon" data-ct="expand" aria-label="Expand library" title="Library">▦</button>' +
            "</div>" +
            '<span class="ct-music-now is-idle" data-ct="now">Nothing playing</span>' +
            "</div>" +
            '<div class="ct-music-embed" data-ct="embed" hidden></div>' +
            '<dialog class="ct-music-dialog" data-ct="dialog"></dialog>';
          this._btn = this.querySelector('[data-ct="play"]');
          this._now = this.querySelector('[data-ct="now"]');
          this._embed = this.querySelector('[data-ct="embed"]');
          this._dialog = this.querySelector('[data-ct="dialog"]');
          this.querySelector('[data-ct="prev"]').onclick = function () {
            self._prev();
          };
          this._btn.onclick = function () {
            self._onPlayPause();
          };
          this.querySelector('[data-ct="next"]').onclick = function () {
            self._next();
          };
          this.querySelector('[data-ct="expand"]').onclick = function () {
            self._expand();
          };
          this._shufBtn = this.querySelector('[data-ct="shuffle"]');
          this._shuf = musicReadJson(MUSIC_SHUFFLE_KEY, null) || {};
          this._order = null;
          this._shufBtn.onclick = function () {
            self._setShuffle(!self._shuf.on);
          };
          this._paintShuffle();
          this._xfBtn = this.querySelector('[data-ct="xfade"]');
          this._xf = musicReadJson(MUSIC_XFADE_KEY, null) || {};
          this._xfBtn.onclick = function () {
            self._cycleCrossfade();
          };
          this._xfTimer = setInterval(function () {
            self._crossfadeCheck();
          }, 250);
          var mc = MC();
          this._unsub = mc
            ? mc.subscribe(function () {
                self._sync();
              })
            : null;
          this._restoreOrSeed().then(function () {
            self._sync();
            var ap = self.getAttribute("autoplay");
            if (ap && ap !== "0" && ap !== "false") {
              var m = MC();
              if (m && m.getState().active && !m.isActiveFor(self)) return;
              if (self.isConnected && self._queue.length) self._playIndex(self._index);
            }
          });
        }
        disconnectedCallback() {
          if (this._unsub) this._unsub();
          this._unsub = null;
          clearInterval(this._xfTimer);
          this._closeSheet(true);
          this._built = false;
          var mc = MC();
          if (mc && mc.isActiveFor(this)) mc.stop();
          else if (mc && typeof mc.cancelPreload === "function") mc.cancelPreload();
        }
        _persist() {
          musicWriteJson(MUSIC_QUEUE_KEY, {
            v: 1,
            src: this.getAttribute("src") || "",
            index: this._index,
            queue: this._queue,
          });
        }
        _restoreOrSeed() {
          var self = this;
          var saved = musicReadJson(MUSIC_QUEUE_KEY, null);
          var src = this.getAttribute("src") || "";
          if (
            saved &&
            saved.v === 1 &&
            Array.isArray(saved.queue) &&
            saved.queue.length &&
            (!src || !saved.src || saved.src === src)
          ) {
            this._queue = saved.queue;
            this._index = Math.max(0, Math.min(saved.index | 0, this._queue.length - 1));
            return Promise.resolve();
          }
          if (!src) return Promise.resolve();
          this._setNow("Loading playlist…", "status");
          return musicFlattenM3u(src, this).then(function (tracks) {
            self._queue = tracks;
            self._index = 0;
            self._queueReplaced();
            self._persist();
          });
        }
        _resetLobby() {
          var self = this;
          try {
            root.localStorage && root.localStorage.removeItem(MUSIC_QUEUE_KEY);
          } catch (e) {}
          this._queue = [];
          this._index = 0;
          var src = this.getAttribute("src") || "";
          this._setNow("Loading playlist…", "status");
          return musicFlattenM3u(src, this).then(function (tracks) {
            self._queue = tracks;
            self._index = 0;
            self._queueReplaced();
            self._persist();
            if (self._sheet && self._sheet.setQueue) {
              self._sheet.setQueue(self._queue, self._index);
            }
            self._sync();
            if (self._queue.length) self._playIndex(0);
          });
        }
        _setNow(text, cls) {
          if (!this._now) return;
          this._now.textContent = text || "";
          this._now.className = "ct-music-now" + (cls ? " is-" + cls : "");
        }
        _cur() {
          return this._queue[this._index] || null;
        }
        _sync() {
          this._paintCrossfade();
          var t = this._cur();
          var mc = MC();
          var st = mc && mc.getState ? mc.getState() : null;
          var active = mc && mc.isActiveFor && mc.isActiveFor(this);
          if (active && st && st.playing) {
            this._btn.textContent = "⏸";
            this._btn.setAttribute("aria-label", "Pause");
          } else {
            this._btn.textContent = "▶";
            this._btn.setAttribute("aria-label", "Play");
          }
          if (t) {
            var label = t.title || t.id || "Track";
            if (t.artist) label = t.artist + " — " + label;
            this._setNow(label, "");
          } else if (!this._busy) {
            this._setNow("Nothing playing", "idle");
          }
        }
        _onPlayPause() {
          var mc = MC();
          if (!mc) return;
          if (mc.isActiveFor(this) && mc.getState().playing) {
            mc.pause();
            this._sync();
            return;
          }
          if (mc.isActiveFor(this) && !mc.getState().playing) {
            mc.resume();
            this._sync();
            return;
          }
          this._playIndex(this._index);
        }
        _cycleCrossfade() {
          var cur = this._xf.all ? this._xf.s | 0 : 0;
          var at = MUSIC_XFADE_STEPS.indexOf(cur);
          var next = MUSIC_XFADE_STEPS[(at + 1) % MUSIC_XFADE_STEPS.length];
          this._xf = next ? { v: 1, all: true, s: next } : { v: 1, all: false, s: this._xf.s | 0 };
          musicWriteJson(MUSIC_XFADE_KEY, this._xf);
          this._xfKey = "";
          this._paintCrossfade();
        }
        /** Seconds for the current track: the player override, else its playlist's #EXT-CROSSFADE. */
        _crossfadeSeconds() {
          if (this._xf.all) return this._xf.s | 0;
          var t = this._cur();
          return t ? t.crossfade_s | 0 : 0;
        }
        _paintCrossfade() {
          var b = this._xfBtn;
          if (!b) return;
          var all = !!this._xf.all;
          var s = this._crossfadeSeconds();
          b.textContent = s ? "Fade " + s + "s" : "Fade";
          b.setAttribute("aria-pressed", all ? "true" : "false");
          b.classList.toggle("is-playlist", !all && s > 0);
          var label = all
            ? "Crossfade every song: " + s + " s"
            : s
              ? "Crossfade from playlist: " + s + " s"
              : "Crossfade off";
          b.setAttribute("aria-label", label);
          b.title = label + " (click: off, 3, 6, 10, 15 s)";
        }
        /**
         * Near the end of a finite track, buffer the next one, then start it overlapping
         * (`crossfadeMs`). Nothing runs while a play is starting: the outgoing track may still
         * be the active element then.
         */
        _crossfadeCheck() {
          if (this._busy || this._queue.length < 2) return;
          var mc = MC();
          if (!mc || !mc.isActiveFor(this) || !mc.getState().playing) return;
          var el = mc.getElement && mc.getElement();
          if (!el || el.paused) return;
          var secs = this._crossfadeSeconds();
          if (musicPreloadDue(secs, el.duration, el.currentTime) && typeof mc.preload === "function") {
            var nx = this._queue[this._peekNext()];
            if (nx && nx.url) mc.preload(nx.url);
          }
          if (!secs) return;
          var ms = musicCrossfadeDue(secs, this._queue.length, el.duration, el.currentTime);
          var key = this._index + "|" + el.currentSrc;
          if (!ms || this._xfKey === key) return;
          this._xfKey = key;
          this._next({ crossfadeMs: ms });
        }
        _paintShuffle() {
          var on = !!this._shuf.on;
          this._shufBtn.setAttribute("aria-pressed", on ? "true" : "false");
          this._shufBtn.title = on ? "Shuffle on" : "Shuffle off";
        }
        _saveShuffle() {
          var s = this._shuf;
          musicWriteJson(MUSIC_SHUFFLE_KEY, { v: 1, on: !!s.on, seed: s.seed >>> 0, first: s.first | 0, n: s.n | 0, pos: s.pos | 0 });
        }
        /**
         * Player shuffle plays the queue through a seeded order; the queue keeps its loaded order
         * (which already honors a playlist's own #EXT-RANDOM). New seed on toggle-on, new queue and
         * finished cycle; a reload with the same queue resumes the saved order.
         */
        _reshuffle(first) {
          var n = this._queue.length;
          this._shuf.seed = musicNewSeed();
          this._shuf.first = first;
          this._shuf.n = n;
          this._shuf.pos = 0;
          this._order = musicShuffleOrder(n, this._shuf.seed, first);
          this._saveShuffle();
        }
        _setShuffle(on) {
          this._shuf.on = !!on;
          if (on && this._queue.length) this._reshuffle(this._index);
          else this._saveShuffle();
          this._paintShuffle();
        }
        _queueReplaced() {
          this._order = null;
          if (this._shuf.on && this._queue.length) this._reshuffle(this._index);
        }
        /** The live order with `pos` pointing at the current track, or null when shuffle is off. */
        _shuffleOrder() {
          var n = this._queue.length;
          if (!this._shuf.on || n < 2) return null;
          if (!this._order || this._order.length !== n) {
            if (this._shuf.n === n && this._shuf.seed != null) {
              this._order = musicShuffleOrder(n, this._shuf.seed, this._shuf.first | 0);
            } else {
              this._reshuffle(this._index);
            }
          }
          if (this._order[this._shuf.pos | 0] !== this._index) {
            this._shuf.pos = Math.max(0, this._order.indexOf(this._index));
          }
          return this._order;
        }
        _prev() {
          if (!this._queue.length) return;
          var order = this._shuffleOrder();
          if (order) {
            this._shuf.pos = (this._shuf.pos - 1 + order.length) % order.length;
            this._index = order[this._shuf.pos];
            this._saveShuffle();
          } else {
            this._index = (this._index - 1 + this._queue.length) % this._queue.length;
          }
          this._persist();
          this._playIndex(this._index);
          if (this._sheet && this._sheet.setIndex) this._sheet.setIndex(this._index);
        }
        /** Queue index _next() will play, or -1 when unknown (a shuffle cycle reseeds at its end). */
        _peekNext() {
          var n = this._queue.length;
          if (n < 2) return -1;
          var order = this._shuffleOrder();
          if (!order) return (this._index + 1) % n;
          var pos = (this._shuf.pos | 0) + 1;
          return pos < order.length ? order[pos] : -1;
        }
        _next(playOpts) {
          if (!this._queue.length) return;
          var order = this._shuffleOrder();
          if (order && this._shuf.pos + 1 >= order.length) {
            var cur = this._index;
            this._reshuffle(-1);
            if (this._order[0] === cur) {
              this._shuf.first = this._order[1];
              this._order = musicShuffleOrder(order.length, this._shuf.seed, this._shuf.first);
            }
            this._index = this._order[0];
            this._saveShuffle();
          } else if (order) {
            this._shuf.pos += 1;
            this._index = order[this._shuf.pos];
            this._saveShuffle();
          } else {
            this._index = (this._index + 1) % this._queue.length;
          }
          this._persist();
          this._playIndex(this._index, playOpts);
          if (this._sheet && this._sheet.setIndex) this._sheet.setIndex(this._index);
        }
        _playIndex(i, playOpts) {
          var self = this;
          if (!this._queue.length) return;
          this._index = Math.max(0, Math.min(i | 0, this._queue.length - 1));
          this._persist();
          var t = this._cur();
          if (!t) return;
          var mc = MC();
          if (!mc) {
            this._setNow("Player unavailable", "error");
            return;
          }
          if (t.youtube_id && !t.url) {
            var yt =
              "https://www.youtube.com/watch?v=" + encodeURIComponent(t.youtube_id);
            if (typeof mc.playExternal === "function") {
              mc.playExternal(yt, { owner: this, title: t.title || t.youtube_id });
            } else if (root.open) {
              root.open(yt, "_blank", "noopener,noreferrer");
            }
            this._sync();
            return;
          }
          if (!t.url) {
            this._setNow("Unavailable on web", "error");
            return;
          }
          this._busy = true;
          this._setNow("Loading…", "status");
          mc.play(t.url, {
            owner: this,
            kind: "audio",
            role: "lobby",
            crossfadeMs: playOpts && playOpts.crossfadeMs,
            onended: function () {
              self._next();
            },
          })
            .then(function (res) {
              self._busy = false;
              if (res && (res.ok || res.needsPlay || res.superseded)) {
                self._sync();
                return;
              }
              self._setNow(
                (res && res.error) || "Playback failed",
                "error"
              );
            })
            .catch(function (err) {
              self._busy = false;
              self._setNow((err && err.message) || "Playback failed", "error");
            });
        }
        /** Replace the queue with a playlist / station (m3u, pls, stream) and play it; YouTube opens externally. Resolves to the track count. */
        _playSource(src, title) {
          var self = this;
          var mc = MC();
          if (/^https?:\/\/([\w-]+\.)?(youtube\.com|youtu\.be)\//i.test(src)) {
            src = youtubeAutoplayUrl(src);
            if (mc && typeof mc.playExternal === "function") {
              mc.playExternal(src, { owner: this, title: title || src });
            } else if (root.open) {
              root.open(src, "_blank", "noopener,noreferrer");
            }
            this._sync();
            return Promise.resolve(0);
          }
          this._setNow("Loading " + (title || "playlist") + "…", "status");
          var load = /\.pls(\?|#|$)/i.test(src)
            ? musicPlsTracks(src, title, this)
            : /\.m3u8?(\?|#|$)/i.test(src)
              ? musicFlattenM3u(src, this)
              : Promise.resolve([musicStreamTrack(src, title, this)]);
          return load.then(function (tracks) {
            if (!tracks.length) {
              self._setNow("Couldn't load " + (title || src), "error");
              throw new Error("empty playlist");
            }
            self._queue = tracks;
            self._index = 0;
            self._queueReplaced();
            self._persist();
            if (self._sheet && self._sheet.setQueue) self._sheet.setQueue(self._queue, 0);
            self._playIndex(0);
            return tracks.length;
          });
        }
        _expand() {
          var self = this;
          var mode = String(this.getAttribute("open") || "popup").toLowerCase();
          if (mode !== "embed") mode = "popup";
          musicEnsureLibrary(this.getAttribute("library-src"))
            .then(function (lib) {
              if (!lib || !lib.mount) throw new Error("library missing");
              self._closeSheet(true);
              var host =
                mode === "embed" ? self._embed : document.createElement("div");
              if (mode === "embed") {
                self._embed.hidden = false;
                self._embed.textContent = "";
              }
              self._sheet = lib.mount(host, {
                queue: self._queue,
                index: self._index,
                catalogUrl: self.getAttribute("catalog") || MUSIC_DEFAULT_CATALOG,
                savedPlaylists: musicReadJson(MUSIC_PLAYLISTS_KEY, []),
                pins: musicReadJson(MUSIC_PINS_KEY, []),
                onPinsChange: function (list) {
                  musicWriteJson(MUSIC_PINS_KEY, list || []);
                },
                onQueueChange: function (q, idx) {
                  var resized = q.length !== self._queue.length;
                  self._queue = q;
                  self._index = idx | 0;
                  if (resized) self._queueReplaced();
                  self._persist();
                  self._sync();
                },
                onPlaylistsChange: function (list) {
                  musicWriteJson(MUSIC_PLAYLISTS_KEY, list || []);
                },
                onPlayTrack: function (t, idx) {
                  self._playIndex(idx);
                },
                onClose: function () {
                  self._closeSheet(false);
                },
                onResetLobby: function () {
                  self._resetLobby();
                },
                scheduleUrl: self.getAttribute("schedule") || MUSIC_DEFAULT_SCHEDULE,
                onPlaySource: function (req) {
                  return self._playSource(req.src, req.title);
                },
              });
              if (mode === "popup") {
                self._dialog.textContent = "";
                self._dialog.appendChild(host);
                if (typeof self._dialog.showModal === "function") self._dialog.showModal();
                else self._dialog.setAttribute("open", "");
                self._dialog.addEventListener(
                  "close",
                  function () {
                    self._closeSheet(true);
                  },
                  { once: true }
                );
              }
            })
            .catch(function (err) {
              console.warn("[ct-music] expand", err);
              self._setNow("Couldn't open library", "error");
            });
        }
        _closeSheet(destroy) {
          if (this._sheet && destroy && this._sheet.destroy) {
            try {
              this._sheet.destroy();
            } catch (e) {}
          }
          this._sheet = null;
          if (this._embed) {
            this._embed.hidden = true;
            this._embed.textContent = "";
          }
          if (this._dialog) {
            try {
              if (this._dialog.open) this._dialog.close();
            } catch (e2) {
              this._dialog.removeAttribute("open");
            }
            this._dialog.textContent = "";
          }
        }
      }
      customElements.define("ct-music", CtMusic);
    }

    /* ---------- ct-channel (switch the room to another IRC channel) ---------- */
    if (!customElements.get("ct-channel")) {
      class CtChannel extends HTMLElement {
        connectedCallback() {
          if (this._built) return;
          this._built = true;
          var raw = String(this.getAttribute("channel") || this.getAttribute("title") || "").trim();
          if (!raw) return;
          var ch = raw.charAt(0) === "#" ? raw : "#" + raw;
          ch = ch.toLowerCase();
          var label = String(this.getAttribute("label") || "").trim() || ("Join " + ch);
          this.setAttribute("data-ct-channel", ch);
          var btn = document.createElement("button");
          btn.type = "button";
          btn.className = "channel-link ct-channel-btn";
          btn.setAttribute("data-role", "channel-link");
          btn.setAttribute("data-channel", ch);
          btn.setAttribute("title", "Switch to " + ch);
          btn.innerHTML =
            "<code>" +
            esc(ch) +
            "</code><span class=\"ct-channel-label\">" +
            esc(label) +
            "</span>";
          this.replaceChildren(btn);
        }
      }
      customElements.define("ct-channel", CtChannel);
    }

    function mcpApi() {
      return root.ClevertreeMcp || null;
    }

    async function mcpTool(name, args) {
      var api = mcpApi();
      if (!api || typeof api.call !== "function") {
        return {
          ok: false,
          error: "mcp_unavailable",
          hint: "Unlock administrator Identity in this room.",
        };
      }
      if (!api.hasToken || !api.hasToken()) {
        if (api.refresh) {
          try {
            await api.refresh();
          } catch (eR) {}
        }
      }
      return api.call(name, args || {});
    }

    /* ---------- ct-health (MCP fleet_drift + optional irc_resync) ---------- */
    if (!customElements.get("ct-health")) {
      class CtHealth extends HTMLElement {
        connectedCallback() {
          if (this._built) return;
          this._built = true;
          ensureStyle();
          this._timer = null;
          this._onTok = this._onTok.bind(this);
          this._onVis = this._onVis.bind(this);
          this.innerHTML =
            '<div class="ct-mcp-card">' +
            "<h3>Mesh health</h3>" +
            '<p class="ct-mcp-meta" data-role="meta">Loading…</p>' +
            '<pre class="ct-mcp-body" data-role="body" hidden></pre>' +
            '<p class="ct-mcp-err" data-role="err" hidden></p>' +
            '<div class="ct-mcp-actions">' +
            '<button type="button" data-role="refresh">Refresh</button>' +
            '<button type="button" class="primary" data-role="resync">IRC resync</button>' +
            "</div></div>";
          this.querySelector('[data-role="refresh"]').onclick = function () {
            void this._poll();
          }.bind(this);
          this.querySelector('[data-role="resync"]').onclick = function () {
            void this._resync();
          }.bind(this);
          root.addEventListener("clevertree-mcp-token", this._onTok);
          document.addEventListener("visibilitychange", this._onVis);
          void this._poll();
          this._arm();
        }
        disconnectedCallback() {
          this._disarm();
          root.removeEventListener("clevertree-mcp-token", this._onTok);
          document.removeEventListener("visibilitychange", this._onVis);
        }
        _onTok() {
          void this._poll();
        }
        _onVis() {
          if (document.hidden) this._disarm();
          else {
            void this._poll();
            this._arm();
          }
        }
        _arm() {
          this._disarm();
          var self = this;
          this._timer = root.setInterval(function () {
            if (!document.hidden) void self._poll();
          }, 25000);
        }
        _disarm() {
          if (this._timer) {
            root.clearInterval(this._timer);
            this._timer = null;
          }
        }
        _setErr(msg) {
          var err = this.querySelector('[data-role="err"]');
          if (!err) return;
          if (!msg) {
            err.hidden = true;
            err.textContent = "";
            return;
          }
          err.hidden = false;
          err.textContent = msg;
        }
        async _poll() {
          var meta = this.querySelector('[data-role="meta"]');
          var body = this.querySelector('[data-role="body"]');
          var data = await mcpTool("fleet_drift", {});
          if (!data || data.ok === false) {
            var hint =
              (data && (data.hint || data.error)) ||
              "Unlock administrator Identity to view mesh health.";
            if (meta) meta.textContent = "Locked / unavailable";
            if (body) {
              body.hidden = true;
              body.textContent = "";
            }
            this._setErr(String(hint));
            return;
          }
          this._setErr("");
          var drift = data.drift != null ? data.drift : data;
          var summary = "";
          try {
            summary = JSON.stringify(drift, null, 2);
          } catch (eS) {
            summary = String(drift);
          }
          if (meta) {
            meta.textContent =
              "MCP fleet_drift · " + new Date().toLocaleTimeString();
          }
          if (body) {
            body.hidden = false;
            body.textContent = summary.slice(0, 12000);
          }
        }
        async _resync() {
          this._setErr("");
          var data = await mcpTool("irc_resync", { node: "*" });
          if (!data || data.ok === false) {
            this._setErr(
              String((data && (data.hint || data.error)) || "resync_failed")
            );
            return;
          }
          var meta = this.querySelector('[data-role="meta"]');
          if (meta) {
            var msg =
              (data.result && data.result.message) ||
              "RESYNC requested";
            meta.textContent = String(msg);
          }
          void this._poll();
        }
      }
      customElements.define("ct-health", CtHealth);
    }

    /* ---------- ct-mail (MCP mail_* — admin inbox) ---------- */
    if (!customElements.get("ct-mail")) {
      class CtMail extends HTMLElement {
        connectedCallback() {
          if (this._built) return;
          this._built = true;
          ensureStyle();
          this._msgs = [];
          this._onTok = this._onTok.bind(this);
          this.innerHTML =
            '<div class="ct-mcp-card">' +
            "<h3>Inbox</h3>" +
            '<p class="ct-mcp-meta" data-role="meta">Loading…</p>' +
            '<p class="ct-mcp-err" data-role="err" hidden></p>' +
            '<ul class="ct-mcp-list" data-role="list"></ul>' +
            '<div data-role="reader" hidden>' +
            '<p class="ct-mcp-meta" data-role="reader-meta"></p>' +
            '<pre class="ct-mcp-body" data-role="reader-body"></pre>' +
            "</div>" +
            '<div class="ct-mcp-actions">' +
            '<button type="button" data-role="refresh">Refresh</button>' +
            '<button type="button" data-role="markall">Mark all read</button>' +
            '<button type="button" data-role="back" hidden>Back to list</button>' +
            "</div></div>";
          this.querySelector('[data-role="refresh"]').onclick = function () {
            void this._list();
          }.bind(this);
          this.querySelector('[data-role="markall"]').onclick = function () {
            void this._markAll();
          }.bind(this);
          this.querySelector('[data-role="back"]').onclick = function () {
            this._showList();
          }.bind(this);
          root.addEventListener("clevertree-mcp-token", this._onTok);
          void this._list();
        }
        disconnectedCallback() {
          root.removeEventListener("clevertree-mcp-token", this._onTok);
        }
        _onTok() {
          void this._list();
        }
        _setErr(msg) {
          var err = this.querySelector('[data-role="err"]');
          if (!err) return;
          if (!msg) {
            err.hidden = true;
            err.textContent = "";
            return;
          }
          err.hidden = false;
          err.textContent = msg;
        }
        _showList() {
          var reader = this.querySelector('[data-role="reader"]');
          var list = this.querySelector('[data-role="list"]');
          var back = this.querySelector('[data-role="back"]');
          if (reader) reader.hidden = true;
          if (list) list.hidden = false;
          if (back) back.hidden = true;
        }
        async _list() {
          this._showList();
          var meta = this.querySelector('[data-role="meta"]');
          var list = this.querySelector('[data-role="list"]');
          var data = await mcpTool("mail_list", {});
          if (!data || data.ok === false) {
            if (meta) meta.textContent = "Locked / unavailable";
            if (list) list.innerHTML = "";
            this._setErr(
              String(
                (data && (data.hint || data.error)) ||
                  "Unlock administrator Identity to open inbox."
              )
            );
            return;
          }
          this._setErr("");
          var mail = data.mail || {};
          var msgs = mail.messages || mail || [];
          if (!Array.isArray(msgs)) msgs = [];
          this._msgs = msgs;
          if (meta) {
            meta.textContent =
              msgs.length +
              " message(s)" +
              (mail.host ? " · " + mail.host : "");
          }
          if (!list) return;
          list.innerHTML = "";
          var self = this;
          msgs.forEach(function (m) {
            var li = document.createElement("li");
            if (m.unread) li.className = "ct-mcp-unread";
            li.innerHTML =
              '<div class="subj">' +
              esc(String(m.subject || "(no subject)")) +
              "</div>" +
              '<div class="from">' +
              esc(String(m.from || "")) +
              (m.date ? " · " + esc(String(m.date)) : "") +
              "</div>";
            li.onclick = function () {
              void self._open(String(m.id || ""));
            };
            list.appendChild(li);
          });
        }
        async _open(id) {
          if (!id) return;
          var data = await mcpTool("mail_read", { id: id });
          if (!data || data.ok === false) {
            this._setErr(String((data && (data.error || data.hint)) || "read_failed"));
            return;
          }
          this._setErr("");
          var msg = data.message || {};
          var reader = this.querySelector('[data-role="reader"]');
          var list = this.querySelector('[data-role="list"]');
          var back = this.querySelector('[data-role="back"]');
          var rmeta = this.querySelector('[data-role="reader-meta"]');
          var rbody = this.querySelector('[data-role="reader-body"]');
          if (list) list.hidden = true;
          if (reader) reader.hidden = false;
          if (back) back.hidden = false;
          if (rmeta) {
            rmeta.textContent =
              String(msg.subject || "") +
              " — " +
              String(msg.from || "") +
              (msg.date ? " · " + msg.date : "");
          }
          if (rbody) rbody.textContent = String(msg.body || "");
          void mcpTool("mail_mark_read", { id: id });
        }
        async _markAll() {
          var data = await mcpTool("mail_mark_all_read", {});
          if (!data || data.ok === false) {
            this._setErr(
              String((data && (data.error || data.hint)) || "mark_all_failed")
            );
            return;
          }
          void this._list();
        }
      }
      customElements.define("ct-mail", CtMail);
    }

    /* ---------- ct-mcp-auth (admin pending MCP codes; Fleet Auth banner) ---------- */
    if (!customElements.get("ct-mcp-auth")) {
      class CtMcpAuth extends HTMLElement {
        connectedCallback() {
          if (this._built) return;
          this._built = true;
          ensureStyle();
          this._timer = null;
          this._onTok = this._onTok.bind(this);
          this._onVis = this._onVis.bind(this);
          this.innerHTML =
            '<div class="ct-mcp-card">' +
            "<h3>MCP Auth</h3>" +
            '<p class="ct-mcp-meta" data-role="meta">Loading…</p>' +
            '<div data-role="rows"></div>' +
            '<p class="ct-mcp-err" data-role="err" hidden></p>' +
            '<div class="ct-mcp-actions">' +
            '<button type="button" data-role="refresh">Refresh</button>' +
            "</div></div>";
          this.querySelector('[data-role="refresh"]').onclick = function () {
            void this._poll();
          }.bind(this);
          root.addEventListener("clevertree-mcp-token", this._onTok);
          document.addEventListener("visibilitychange", this._onVis);
          void this._poll();
          this._arm();
        }
        disconnectedCallback() {
          this._disarm();
          root.removeEventListener("clevertree-mcp-token", this._onTok);
          document.removeEventListener("visibilitychange", this._onVis);
        }
        _onTok() {
          void this._poll();
        }
        _onVis() {
          if (document.hidden) this._disarm();
          else {
            void this._poll();
            this._arm();
          }
        }
        _arm() {
          this._disarm();
          var self = this;
          this._timer = root.setInterval(function () {
            if (!document.hidden) void self._poll();
          }, 2500);
        }
        _disarm() {
          if (this._timer) {
            root.clearInterval(this._timer);
            this._timer = null;
          }
        }
        _setErr(msg) {
          var err = this.querySelector('[data-role="err"]');
          if (!err) return;
          if (!msg) {
            err.hidden = true;
            err.textContent = "";
            return;
          }
          err.hidden = false;
          err.textContent = msg;
        }
        async _copy(code, btn) {
          var text = String(code || "");
          if (!text) return;
          var ok = false;
          try {
            if (
              root.ClevertreeMcp &&
              typeof root.ClevertreeMcp.copyText === "function"
            ) {
              ok = await root.ClevertreeMcp.copyText(text);
            } else if (
              navigator.clipboard &&
              typeof navigator.clipboard.writeText === "function"
            ) {
              await navigator.clipboard.writeText(text);
              ok = true;
            }
          } catch (eC) {
            ok = false;
          }
          if (btn) {
            var prev = btn.textContent;
            btn.textContent = ok ? "Copied" : "Copy failed";
            root.setTimeout(function () {
              btn.textContent = prev;
            }, 1600);
          }
        }
        async _poll() {
          var meta = this.querySelector('[data-role="meta"]');
          var rowsEl = this.querySelector('[data-role="rows"]');
          var api =
            root.ClevertreeMcp &&
            typeof root.ClevertreeMcp.authCodes === "function"
              ? root.ClevertreeMcp.authCodes
              : null;
          if (!api) {
            if (meta) meta.textContent = "Unavailable";
            if (rowsEl) rowsEl.innerHTML = "";
            this._setErr("MCP Auth API not ready — open room Identity first.");
            return;
          }
          var data;
          try {
            data = await api();
          } catch (eP) {
            data = { ok: false, error: String(eP && eP.message ? eP.message : eP) };
          }
          if (!data || data.ok === false) {
            var hint =
              (data && (data.hint || data.error)) ||
              "Unlock administrator Identity to view pending MCP codes.";
            if (meta) meta.textContent = "Locked / unavailable";
            if (rowsEl) rowsEl.innerHTML = "";
            this._setErr(String(hint));
            return;
          }
          this._setErr("");
          var challenges = data.challenges || [];
          if (!Array.isArray(challenges)) challenges = [];
          if (meta) {
            meta.textContent =
              challenges.length +
              " pending · " +
              new Date().toLocaleTimeString() +
              " — never paste codes in #staff chat";
          }
          if (!rowsEl) return;
          rowsEl.innerHTML = "";
          if (!challenges.length) {
            var empty = document.createElement("p");
            empty.className = "ct-mcp-auth-empty";
            empty.textContent = "No awaiting or code-issued challenges.";
            rowsEl.appendChild(empty);
            return;
          }
          var self = this;
          challenges.forEach(function (ch) {
            var row = document.createElement("div");
            row.className = "ct-mcp-auth-row";
            var id = String(ch.challenge_id || "");
            var status = String(ch.status || "");
            var label = String(ch.agent_label || "");
            var role = String(ch.requested_role || "");
            var code = ch.code ? String(ch.code) : "";
            var exp = ch.expires_at ? String(ch.expires_at) : "";
            var left = document.createElement("div");
            left.innerHTML =
              '<div class="ct-mcp-auth-id">' +
              esc(id) +
              "</div>" +
              '<div class="from">' +
              esc(status) +
              (label ? " · " + esc(label) : "") +
              (role ? " · " + esc(role) : "") +
              (exp ? " · exp " + esc(exp) : "") +
              "</div>";
            row.appendChild(left);
            if (code) {
              var codeEl = document.createElement("code");
              codeEl.className = "ct-mcp-auth-code";
              codeEl.textContent = code;
              row.appendChild(codeEl);
              var btn = document.createElement("button");
              btn.type = "button";
              btn.className = "primary";
              btn.textContent = "Copy code";
              btn.onclick = function (ev) {
                if (ev) {
                  ev.preventDefault();
                  ev.stopPropagation();
                }
                void self._copy(code, btn);
              };
              row.appendChild(btn);
            } else if (status === "awaiting_irc" || status.indexOf("await") === 0) {
              var tip = document.createElement("span");
              tip.className = "from";
              tip.textContent = "PM/channel: !mcp allow " + id;
              row.appendChild(tip);
            }
            rowsEl.appendChild(row);
          });
        }
      }
      customElements.define("ct-mcp-auth", CtMcpAuth);
    }
  }

  /** Upgrade any ct-* elements under rootEl (no-op when already defined/upgraded). */
  function upgrade(rootEl) {
    defineElements();
    try {
      if (root.ClevertreeGeo && typeof root.ClevertreeGeo.upgrade === "function") {
        root.ClevertreeGeo.upgrade(rootEl);
      }
    } catch (eGeo) {}
    if (rootEl && root.customElements && typeof customElements.upgrade === "function") {
      try {
        customElements.upgrade(rootEl);
      } catch (e) {}
    }
  }

  function setSiteOrigin(origin) {
    cfg.siteOrigin = String(origin || "").replace(/\/+$/, "");
  }

  defineElements();

  return {
    SiMarkdown: SiMarkdown,
    render: renderMarkdown,
    define: defineElements,
    upgrade: upgrade,
    setSiteOrigin: setSiteOrigin,
    resolveUrl: resolveUrl,
    m3u: {
      parse: parseM3u,
      parseCrossfade: parseCrossfade,
      crossfadeDue: musicCrossfadeDue,
      preloadDue: musicPreloadDue,
      DEFAULT_CROSSFADE_S: M3U_DEFAULT_CROSSFADE_S,
      MAX_CROSSFADE_S: M3U_MAX_CROSSFADE_S,
    },
    ctAffirmDisabled: ctAffirmDisabled,
    setCtAffirmDisabled: setCtAffirmDisabled,
    affirm: {
      DISABLED_KEY: AFFIRM_DISABLED_KEY,
      PREFIX: AFFIRM_PREFIX,
      CHANGE_EVENT: AFFIRM_CHANGE_EVENT,
      key: affirmKey,
      storageKey: affirmStorageKey,
      isAcked: affirmAcked,
      setAcked: setAffirmAcked,
      isDisabled: ctAffirmDisabled,
      setDisabled: setCtAffirmDisabled,
      isTv: affirmIsTv,
    },
    ext: {
      assess: extAssess,
      vlcUrl: extVlcUrl,
      intentUrl: extIntentUrl,
      youtubeAutoplayUrl: youtubeAutoplayUrl,
      absolute: extAbsolute,
      readPref: extReadPref,
      writePref: extWritePref,
      mountMenu: mountExtMenu,
      PREF_KEY: EXT_PREF_KEY,
    },
  };
});

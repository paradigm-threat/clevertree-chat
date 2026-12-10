/**
 * Known chat servers / external networks (multi-server room UX).
 *
 * Store: clevertree.room.knownServers.v1
 * Accordion open state: clevertree.room.serverAccordion.v1
 *
 * Home Clevertree is always present. External entries (Soulseek, foreign
 * Clevertree-compatible hosts) live alongside. One active apiBase at a time;
 * bookmarks keep serverId so accordion sections stay populated.
 */
(function (root, factory) {
  var api = factory(root);
  root.ClevertreeKnownServers = api;
  if (typeof module === "object" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : typeof self !== "undefined" ? self : this, function (root) {
  "use strict";

  var STORE_KEY = "clevertree.room.knownServers.v1";
  var ACCORDION_KEY = "clevertree.room.serverAccordion.v1";
  var AUTH_SESSION_KEY = "clevertree.room.serverAuth.v1";
  var HOME_ID = "home";
  var DEFAULT_HOME_BASE = "https://api.clevertree.chat";

  /** Built-in registry seeds (merged when missing from localStorage). */
  var BUILTIN_EXTERNAL = [
    {
      id: "soulseek",
      label: "Soulseek",
      apiBase: "https://api.clevertree.chat/soulseek",
      kind: "soulseek",
      auth: "soulseek",
      tipRepo: "soulseek-network",
      tipOrigin: "",
    },
  ];

  function storage() {
    try {
      return root.localStorage || (typeof localStorage !== "undefined" ? localStorage : null);
    } catch (e) {
      return null;
    }
  }

  function normalizeBase(url) {
    var s = String(url || "").trim().replace(/\/$/, "");
    if (!s) return "";
    if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(s)) s = "https://" + s;
    try {
      var U = typeof URL !== "undefined" ? URL : root.URL;
      if (typeof U === "function") {
        var u = new U(s);
        var proto = u.protocol.toLowerCase();
        if (proto === "wss:") proto = "https:";
        else if (proto === "ws:") proto = "http:";
        if (proto !== "https:" && proto !== "http:") return "";
        if (!u.hostname) return "";
        return (
          proto +
          "//" +
          u.host.toLowerCase() +
          (u.pathname && u.pathname !== "/" ? u.pathname.replace(/\/$/, "") : "")
        );
      }
    } catch (e2) {}
    /* Regex fallback when URL is unavailable (tests / odd hosts). */
    var m = s.match(/^(https?|wss?):\/\/([^/?#]+)(\/[^?#]*)?/i);
    if (!m) return "";
    var p = m[1].toLowerCase();
    if (p === "wss") p = "https";
    else if (p === "ws") p = "http";
    var path = (m[3] || "").replace(/\/$/, "");
    if (path === "/") path = "";
    return p + "://" + m[2].toLowerCase() + path;
  }

  function hostLabel(apiBase) {
    try {
      return new URL(apiBase).host;
    } catch (e) {
      return String(apiBase || "");
    }
  }

  function slugId(raw) {
    var s = String(raw || "")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "");
    return s.slice(0, 48) || "server";
  }

  function defaultHome(opts) {
    opts = opts || {};
    var base = normalizeBase(opts.apiBase) || DEFAULT_HOME_BASE;
    return {
      id: HOME_ID,
      label: opts.label || "Clevertree",
      apiBase: base,
      kind: "clevertree",
      auth: "none",
      tipRepo: null,
      tipOrigin: null,
      home: true,
    };
  }

  function normalizeEntry(raw) {
    if (!raw || typeof raw !== "object") return null;
    var id = String(raw.id || "").trim();
    var apiBase = normalizeBase(raw.apiBase || raw.server || "");
    if (!id || !apiBase) return null;
    var kind = String(raw.kind || "clevertree").trim() || "clevertree";
    var auth = String(raw.auth || "none").trim() || "none";
    return {
      id: id,
      label: String(raw.label || hostLabel(apiBase) || id).trim() || id,
      apiBase: apiBase,
      kind: kind,
      auth: auth,
      tipRepo: raw.tipRepo != null && raw.tipRepo !== "" ? String(raw.tipRepo) : null,
      tipOrigin: raw.tipOrigin != null && raw.tipOrigin !== "" ? String(raw.tipOrigin).replace(/\/$/, "") : null,
      home: id === HOME_ID || !!raw.home,
    };
  }

  function readRawList() {
    var ls = storage();
    if (!ls) return [];
    try {
      var raw = ls.getItem(STORE_KEY);
      var list = raw ? JSON.parse(raw) : [];
      return Array.isArray(list) ? list : [];
    } catch (e) {
      return [];
    }
  }

  function writeList(list) {
    var ls = storage();
    if (!ls) return list;
    try {
      ls.setItem(STORE_KEY, JSON.stringify(list || []));
    } catch (e) {}
    return list;
  }

  function mergeBuiltins(list, opts) {
    var out = [];
    var seen = Object.create(null);
    var home = defaultHome(opts);
    var existingHome = null;
    (list || []).forEach(function (row) {
      var n = normalizeEntry(row);
      if (!n) return;
      if (n.id === HOME_ID) {
        existingHome = n;
        return;
      }
      if (seen[n.id]) return;
      seen[n.id] = 1;
      out.push(n);
    });
    if (existingHome) {
      home.apiBase = existingHome.apiBase || home.apiBase;
      home.label = existingHome.label || home.label;
      if (opts && opts.apiBase) {
        var prefer = normalizeBase(opts.apiBase);
        if (prefer) home.apiBase = prefer;
      }
    } else if (opts && opts.apiBase) {
      var prefer2 = normalizeBase(opts.apiBase);
      if (prefer2) home.apiBase = prefer2;
    }
    BUILTIN_EXTERNAL.forEach(function (b) {
      var n = normalizeEntry(b);
      if (!n || seen[n.id]) return;
      seen[n.id] = 1;
      out.push(n);
    });
    return [home].concat(out);
  }

  function listServers(opts) {
    return mergeBuiltins(readRawList(), opts || {});
  }

  function ensurePersisted(opts) {
    var merged = listServers(opts);
    writeList(merged);
    return merged;
  }

  function findById(id, opts) {
    var want = String(id || "").trim();
    var list = listServers(opts);
    for (var i = 0; i < list.length; i++) {
      if (list[i].id === want) return list[i];
    }
    return null;
  }

  function findByApiBase(apiBase, opts) {
    var base = normalizeBase(apiBase);
    if (!base) return null;
    var list = listServers(opts);
    for (var i = 0; i < list.length; i++) {
      if (normalizeBase(list[i].apiBase) === base) return list[i];
    }
    /* Path-stripped match for home-like hosts */
    try {
      var host = new URL(base).origin.toLowerCase();
      for (var j = 0; j < list.length; j++) {
        try {
          if (new URL(list[j].apiBase).origin.toLowerCase() === host && list[j].home) {
            return list[j];
          }
        } catch (e2) {}
      }
    } catch (e) {}
    return null;
  }

  function upsertServer(entry, opts) {
    var n = normalizeEntry(entry);
    if (!n) return null;
    var list = listServers(opts).slice();
    var found = -1;
    for (var i = 0; i < list.length; i++) {
      if (list[i].id === n.id) {
        found = i;
        break;
      }
    }
    if (found >= 0) {
      list[found] = Object.assign({}, list[found], n, { home: list[found].home || n.home });
    } else {
      list.push(n);
    }
    writeList(list);
    return findById(n.id, opts);
  }

  function addServerFromUrl(url, label, opts) {
    opts = opts || {};
    var base = normalizeBase(url);
    if (!base) return { ok: false, error: "invalid" };
    var existing = findByApiBase(base, opts);
    if (existing) return { ok: true, server: existing, created: false };
    var id = slugId(hostLabel(base));
    var guard = 0;
    while (findById(id, opts) && guard < 20) {
      id = slugId(hostLabel(base) + "-" + (++guard));
    }
    var row = upsertServer(
      {
        id: id,
        label: label || hostLabel(base),
        apiBase: base,
        kind: opts.kind || "clevertree",
        auth: opts.auth || "none",
        tipRepo: opts.tipRepo || null,
        tipOrigin: opts.tipOrigin || null,
      },
      opts
    );
    return row ? { ok: true, server: row, created: true } : { ok: false, error: "invalid" };
  }

  function removeServer(id, opts) {
    var want = String(id || "").trim();
    if (!want || want === HOME_ID) return listServers(opts);
    var list = listServers(opts).filter(function (s) {
      return s.id !== want;
    });
    writeList(list);
    return list;
  }

  function activeServer(apiBase, opts) {
    return findByApiBase(apiBase, opts) || findById(HOME_ID, opts) || defaultHome(opts);
  }

  function readAccordion() {
    var ls = storage();
    if (!ls) return {};
    try {
      var raw = ls.getItem(ACCORDION_KEY);
      var o = raw ? JSON.parse(raw) : {};
      return o && typeof o === "object" ? o : {};
    } catch (e) {
      return {};
    }
  }

  function writeAccordion(map) {
    var ls = storage();
    if (!ls) return;
    try {
      ls.setItem(ACCORDION_KEY, JSON.stringify(map || {}));
    } catch (e) {}
  }

  /** Open when explicitly true, or when serverId is the active one (default). */
  function isAccordionOpen(serverId, activeId) {
    var map = readAccordion();
    var id = String(serverId || "");
    if (Object.prototype.hasOwnProperty.call(map, id)) return !!map[id];
    return id === String(activeId || HOME_ID);
  }

  function setAccordionOpen(serverId, open) {
    var map = readAccordion();
    map[String(serverId || "")] = !!open;
    writeAccordion(map);
  }

  function readAuthSessions() {
    var ls = storage();
    if (!ls) return {};
    try {
      var raw = ls.getItem(AUTH_SESSION_KEY);
      var o = raw ? JSON.parse(raw) : {};
      return o && typeof o === "object" ? o : {};
    } catch (e) {
      return {};
    }
  }

  function writeAuthSessions(map) {
    var ls = storage();
    if (!ls) return;
    try {
      ls.setItem(AUTH_SESSION_KEY, JSON.stringify(map || {}));
    } catch (e) {}
  }

  function getAuthSession(serverId) {
    var map = readAuthSessions();
    var row = map[String(serverId || "")];
    return row && typeof row === "object" ? row : null;
  }

  function setAuthSession(serverId, session) {
    var map = readAuthSessions();
    var id = String(serverId || "");
    if (!session) delete map[id];
    else map[id] = session;
    writeAuthSessions(map);
  }

  function needsAuth(server) {
    if (!server) return false;
    var auth = String(server.auth || "none");
    if (auth === "none" || !auth) return false;
    return !getAuthSession(server.id);
  }

  /**
   * Migrate legacy customChannels[].server URL → serverId + knownServers entry.
   * Returns { list, changed }.
   */
  function migrateCustomChannels(list, opts) {
    var changed = false;
    var out = (Array.isArray(list) ? list : []).map(function (row) {
      if (!row || typeof row !== "object") return row;
      var next = Object.assign({}, row);
      if (next.serverId) {
        if (next.server) {
          delete next.server;
          changed = true;
        }
        return next;
      }
      if (next.server) {
        var added = addServerFromUrl(next.server, null, opts);
        if (added.ok && added.server) {
          next.serverId = added.server.id;
          delete next.server;
          changed = true;
          return next;
        }
      }
      next.serverId = HOME_ID;
      if (next.server) {
        delete next.server;
        changed = true;
      } else {
        changed = true;
      }
      return next;
    });
    return { list: out, changed: changed };
  }

  return {
    STORE_KEY: STORE_KEY,
    HOME_ID: HOME_ID,
    DEFAULT_HOME_BASE: DEFAULT_HOME_BASE,
    BUILTIN_EXTERNAL: BUILTIN_EXTERNAL,
    normalizeBase: normalizeBase,
    hostLabel: hostLabel,
    defaultHome: defaultHome,
    listServers: listServers,
    ensurePersisted: ensurePersisted,
    findById: findById,
    findByApiBase: findByApiBase,
    upsertServer: upsertServer,
    addServerFromUrl: addServerFromUrl,
    removeServer: removeServer,
    activeServer: activeServer,
    isAccordionOpen: isAccordionOpen,
    setAccordionOpen: setAccordionOpen,
    getAuthSession: getAuthSession,
    setAuthSession: setAuthSession,
    needsAuth: needsAuth,
    migrateCustomChannels: migrateCustomChannels,
  };
});

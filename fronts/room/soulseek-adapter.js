/**
 * Soulseek external-network adapter (rooms / users / DMs / file search).
 *
 * Speaks the slskd HTTP API (local or remote):
 *   POST {apiBase}/api/v0/session          { username, password } → { token }
 *   GET  {apiBase}/api/v0/application      (Bearer or X-API-Key)
 *   GET  {apiBase}/api/v0/rooms/available
 *   GET  {apiBase}/api/v0/rooms/joined
 *   POST {apiBase}/api/v0/rooms/joined     JSON string room name
 *   GET  {apiBase}/api/v0/rooms/joined/{room}/messages
 *   POST {apiBase}/api/v0/searches         { id, searchText }
 *   GET  {apiBase}/api/v0/searches/{id}?includeResponses=true
 *
 * Auth session is stored via ClevertreeKnownServers (token = JWT or API key).
 * Unreachable gateway → empty lists; never throws into the room UI.
 */
(function (root, factory) {
  var api = factory(root);
  root.ClevertreeSoulseekAdapter = api;
  if (typeof module === "object" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : typeof self !== "undefined" ? self : this, function (root) {
  "use strict";

  var KIND = "soulseek";

  function ks() {
    return root.ClevertreeKnownServers || null;
  }

  function baseUrl(server) {
    return String((server && server.apiBase) || "").replace(/\/$/, "");
  }

  function authHeaders(server) {
    var K = ks();
    if (!K || !server) return {};
    var sess = K.getAuthSession(server.id);
    if (!sess) return {};
    if (sess.apiKey) return { "X-API-Key": String(sess.apiKey) };
    if (sess.token) return { Authorization: "Bearer " + String(sess.token) };
    return {};
  }

  function fetchJson(url, opts) {
    opts = opts || {};
    var ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
    var timer = null;
    if (ctrl) {
      timer = setTimeout(function () {
        try {
          ctrl.abort();
        } catch (e) {}
      }, opts.timeoutMs || 12000);
    }
    var headers = Object.assign({ Accept: "application/json" }, opts.headers || {});
    var body = opts.body;
    var rawBody = opts.rawBody;
    if (rawBody != null) {
      if (!headers["Content-Type"]) headers["Content-Type"] = "application/json";
    } else if (body != null) {
      headers["Content-Type"] = "application/json";
      rawBody = JSON.stringify(body);
    }
    return fetch(url, {
      method: opts.method || "GET",
      headers: headers,
      body: rawBody,
      signal: ctrl ? ctrl.signal : undefined,
    })
      .then(function (r) {
        return r.text().then(function (text) {
          var data = null;
          if (text) {
            try {
              data = JSON.parse(text);
            } catch (e) {
              data = text;
            }
          }
          return { ok: r.ok, status: r.status, data: data };
        });
      })
      .catch(function () {
        return { ok: false, status: 0, data: null };
      })
      .then(function (out) {
        if (timer) clearTimeout(timer);
        return out;
      });
  }

  function sleep(ms) {
    return new Promise(function (resolve) {
      setTimeout(resolve, ms);
    });
  }

  function login(server, username, password) {
    var base = baseUrl(server);
    if (!base) return Promise.resolve({ ok: false, error: "no_server" });
    var user = String(username || "").trim();
    var pass = String(password || "");
    /* API-key shortcut: username "api" / empty → treat password as X-API-Key. */
    if (!user || user.toLowerCase() === "api" || user.toLowerCase() === "apikey") {
      if (!pass) return Promise.resolve({ ok: false, error: "auth_failed" });
      var K0 = ks();
      if (K0) {
        K0.setAuthSession(server.id, {
          apiKey: pass,
          username: "api",
          at: new Date().toISOString(),
        });
      }
      return fetchJson(base + "/api/v0/application", {
        headers: { "X-API-Key": pass },
        timeoutMs: 8000,
      }).then(function (res) {
        if (!res.ok) {
          if (K0) K0.setAuthSession(server.id, null);
          return { ok: false, error: "auth_failed" };
        }
        var loggedIn = !!(res.data && res.data.server && res.data.server.isLoggedIn);
        return {
          ok: true,
          username: (res.data && res.data.user && res.data.user.username) || "api",
          loggedIn: loggedIn,
        };
      });
    }
    return fetchJson(base + "/api/v0/session", {
      method: "POST",
      body: { username: user, password: pass },
      timeoutMs: 10000,
    }).then(function (res) {
      var token = res.data && res.data.token;
      if (!res.ok || !token) {
        return { ok: false, error: (res.data && res.data.message) || "auth_failed" };
      }
      var K = ks();
      if (K) {
        K.setAuthSession(server.id, {
          token: String(token),
          username: user,
          at: new Date().toISOString(),
        });
      }
      return { ok: true, username: user };
    });
  }

  function logout(server) {
    var K = ks();
    if (K && server) K.setAuthSession(server.id, null);
  }

  function isAuthenticated(server) {
    var K = ks();
    if (!K || !server) return false;
    if (String(server.auth || "none") === "none") return true;
    return !!K.getAuthSession(server.id);
  }

  function application(server) {
    var base = baseUrl(server);
    if (!base) return Promise.resolve(null);
    return fetchJson(base + "/api/v0/application", {
      headers: authHeaders(server),
      timeoutMs: 8000,
    }).then(function (res) {
      return res.ok ? res.data : null;
    });
  }

  function mapRooms(list) {
    if (!Array.isArray(list)) return [];
    return list
      .map(function (r) {
        if (typeof r === "string") {
          return { channel: "#" + r, title: r, users: undefined };
        }
        var name = String((r && (r.name || r.roomName || r.channel)) || "").trim();
        if (!name) return null;
        return {
          channel: name.charAt(0) === "#" ? name : "#" + name,
          title: name,
          users: r.userCount != null ? r.userCount : undefined,
          isPrivate: !!r.isPrivate,
        };
      })
      .filter(Boolean);
  }

  function filterRooms(rooms, q) {
    var needle = String(q || "")
      .trim()
      .toLowerCase();
    if (!needle) return rooms.slice(0, 80);
    return rooms
      .filter(function (r) {
        return String(r.title || r.channel || "")
          .toLowerCase()
          .indexOf(needle) >= 0;
      })
      .slice(0, 80);
  }

  function searchRooms(server, q) {
    if (!isAuthenticated(server)) return Promise.resolve({ ok: false, error: "auth_required", rooms: [] });
    var base = baseUrl(server);
    if (!base) return Promise.resolve({ ok: false, error: "no_server", rooms: [] });
    return fetchJson(base + "/api/v0/rooms/available", {
      headers: authHeaders(server),
      timeoutMs: 15000,
    }).then(function (res) {
      var rooms = filterRooms(mapRooms(res.ok ? res.data : []), q);
      return { ok: !!res.ok, rooms: rooms };
    });
  }

  function searchUsers(server, q) {
    if (!isAuthenticated(server)) return Promise.resolve({ ok: false, error: "auth_required", users: [] });
    var base = baseUrl(server);
    if (!base) return Promise.resolve({ ok: false, error: "no_server", users: [] });
    var needle = String(q || "")
      .trim()
      .toLowerCase()
      .replace(/^@+/, "");
    /* Prefer users from joined rooms; fall back to application snapshot. */
    return fetchJson(base + "/api/v0/rooms/joined", {
      headers: authHeaders(server),
      timeoutMs: 8000,
    })
      .then(function (joinedRes) {
        var names = Array.isArray(joinedRes.data) ? joinedRes.data : [];
        if (!names.length) return application(server).then(function () {
          return [];
        });
        return Promise.all(
          names.slice(0, 5).map(function (name) {
            var room = typeof name === "string" ? name : name && name.name;
            if (!room) return Promise.resolve([]);
            var enc = encodeURIComponent(room);
            return fetchJson(base + "/api/v0/rooms/joined/" + enc, {
              headers: authHeaders(server),
              timeoutMs: 8000,
            }).then(function (res) {
              var users = (res.data && res.data.users) || [];
              return Array.isArray(users) ? users : [];
            });
          })
        ).then(function (chunks) {
          var out = [];
          var seen = Object.create(null);
          chunks.forEach(function (arr) {
            arr.forEach(function (u) {
              var nick = String((u && (u.username || u.nick || u.name)) || "").trim();
              if (!nick || seen[nick.toLowerCase()]) return;
              if (needle && nick.toLowerCase().indexOf(needle) < 0) return;
              seen[nick.toLowerCase()] = 1;
              out.push({ nick: nick, status: u.status || "" });
            });
          });
          return out.slice(0, 80);
        });
      })
      .then(function (users) {
        return { ok: true, users: users || [] };
      })
      .catch(function () {
        return { ok: false, error: "users_failed", users: [] };
      });
  }

  function mapSearchFiles(data) {
    var responses = (data && data.responses) || [];
    if (!Array.isArray(responses)) return [];
    var out = [];
    responses.forEach(function (resp) {
      var user = String((resp && resp.username) || "");
      var files = (resp && resp.files) || [];
      if (!Array.isArray(files)) return;
      files.forEach(function (f) {
        var name = String((f && (f.filename || f.name || f.path)) || "");
        if (!name) return;
        out.push({
          name: name,
          user: user,
          size: f.size != null ? f.size : null,
          bitrate: f.bitRate != null ? f.bitRate : f.bitrate != null ? f.bitrate : null,
          attrs: f,
        });
      });
    });
    return out;
  }

  function searchFiles(server, q) {
    if (!isAuthenticated(server)) return Promise.resolve({ ok: false, error: "auth_required", files: [] });
    var base = baseUrl(server);
    if (!base) return Promise.resolve({ ok: false, error: "no_server", files: [] });
    var text = String(q || "").trim();
    if (!text) return Promise.resolve({ ok: true, files: [] });
    var id =
      typeof crypto !== "undefined" && crypto.randomUUID
        ? crypto.randomUUID()
        : "s" + Date.now() + Math.random().toString(16).slice(2);
    return fetchJson(base + "/api/v0/searches", {
      method: "POST",
      headers: authHeaders(server),
      body: { id: id, searchText: text },
      timeoutMs: 10000,
    }).then(function (created) {
      if (!created.ok) return { ok: false, error: "search_failed", files: [] };
      var sid = (created.data && created.data.id) || id;
      var tries = 0;
      function poll() {
        tries += 1;
        return fetchJson(
          base + "/api/v0/searches/" + encodeURIComponent(sid) + "?includeResponses=true",
          { headers: authHeaders(server), timeoutMs: 10000 }
        ).then(function (res) {
          var state = String((res.data && res.data.state) || "");
          var complete =
            /complete/i.test(state) ||
            /ResponseLimitReached/i.test(state) ||
            (res.data && res.data.isComplete);
          if (!complete && tries < 8) {
            return sleep(700).then(poll);
          }
          var files = mapSearchFiles(res.data).slice(0, 100);
          return { ok: true, files: files, searchId: sid, state: state };
        });
      }
      return sleep(900).then(poll);
    });
  }

  function joinRoom(server, room) {
    if (!isAuthenticated(server)) return Promise.resolve({ ok: false, error: "auth_required" });
    var base = baseUrl(server);
    if (!base) return Promise.resolve({ ok: false, error: "no_server" });
    var name = String(room || "").replace(/^#/, "").trim();
    if (!name) return Promise.resolve({ ok: false, error: "bad_room" });
    return fetchJson(base + "/api/v0/rooms/joined", {
      method: "POST",
      headers: authHeaders(server),
      rawBody: JSON.stringify(name),
      timeoutMs: 10000,
    }).then(function (res) {
      return res.ok || res.status === 201
        ? { ok: true, room: name }
        : { ok: false, error: "join_failed", status: res.status };
    });
  }

  function listJoined(server) {
    if (!isAuthenticated(server)) return Promise.resolve({ ok: false, rooms: [] });
    var base = baseUrl(server);
    return fetchJson(base + "/api/v0/rooms/joined", {
      headers: authHeaders(server),
      timeoutMs: 8000,
    }).then(function (res) {
      var rooms = mapRooms(
        Array.isArray(res.data)
          ? res.data.map(function (n) {
              return typeof n === "string" ? { name: n } : n;
            })
          : []
      );
      return { ok: !!res.ok, rooms: rooms };
    });
  }

  return {
    KIND: KIND,
    login: login,
    logout: logout,
    isAuthenticated: isAuthenticated,
    application: application,
    searchRooms: searchRooms,
    searchUsers: searchUsers,
    searchFiles: searchFiles,
    joinRoom: joinRoom,
    listJoined: listJoined,
  };
});

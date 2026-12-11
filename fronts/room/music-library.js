/**
 * Clevertree Music library sheet — current queue + catalog browser.
 * Host (ct-music) owns playback and localStorage; this module is chrome only.
 *
 * ClevertreeMusicLibrary.mount(el, opts) → { destroy, render, setQueue, setIndex }
 * opts: {
 *   queue, index,
 *   catalogUrl, facetsUrl, featuredUrl,
 *   savedPlaylists: [{id,name,tracks:[]}],
 *   pins: ["playlist facet", …],
 *   onQueueChange(queue, index),
 *   onPlaylistsChange(list),
 *   onPinsChange(pins),
 *   onPlayTrack(track, index),
 *   onClose(),
 *   onResetLobby()
 * }
 *
 * ClevertreeMusicLibrary.browse — pure grouping (artists / albums / genres /
 * playlists / search / applyPath). Must match the reference implementation in
 * clevertree-components/tools/music/gen_browse_fixtures.py.
 */
(function (root) {
  "use strict";

  var STYLE_ID = "ct-music-library-style";
  var CSS =
    ".ct-music-sheet{display:flex;flex-direction:column;gap:10px;min-height:280px;max-height:min(70vh,640px);font:inherit;color:inherit}" +
    ".ct-music-sheet-head{display:flex;align-items:center;gap:8px;flex-wrap:wrap}" +
    ".ct-music-sheet-head h3{margin:0;font-size:1rem;font-weight:600;flex:1}" +
    ".ct-music-sheet-head button{appearance:none;border:1px solid color-mix(in srgb,currentColor 22%,transparent);background:color-mix(in srgb,currentColor 6%,transparent);color:inherit;border-radius:6px;padding:4px 10px;font:inherit;cursor:pointer}" +
    ".ct-music-sheet-head button:hover{background:color-mix(in srgb,currentColor 12%,transparent)}" +
    ".ct-music-panes{display:grid;grid-template-columns:minmax(140px,0.9fr) minmax(180px,1.2fr);gap:10px;min-height:0;flex:1;overflow:hidden}" +
    "@media (max-width:560px){.ct-music-panes{grid-template-columns:1fr;grid-template-rows:auto 1fr}}" +
    ".ct-music-pane{display:flex;flex-direction:column;min-height:0;border:1px solid color-mix(in srgb,currentColor 14%,transparent);border-radius:8px;overflow:hidden}" +
    ".ct-music-pane h4{margin:0;padding:8px 10px;font-size:0.85rem;border-bottom:1px solid color-mix(in srgb,currentColor 12%,transparent);background:color-mix(in srgb,currentColor 5%,transparent)}" +
    ".ct-music-pane-tools{display:flex;gap:6px;padding:6px 8px;flex-wrap:wrap;border-bottom:1px solid color-mix(in srgb,currentColor 10%,transparent)}" +
    ".ct-music-pane-tools input[type=search]{flex:1;min-width:120px;border:1px solid color-mix(in srgb,currentColor 20%,transparent);background:transparent;color:inherit;border-radius:6px;padding:5px 8px;font:inherit}" +
    ".ct-music-pane-tools select,.ct-music-pane-tools button{appearance:none;border:1px solid color-mix(in srgb,currentColor 20%,transparent);background:transparent;color:inherit;border-radius:6px;padding:4px 8px;font:inherit;cursor:pointer}" +
    ".ct-music-nav{display:flex;align-items:center;gap:6px;padding:4px 8px;flex-wrap:wrap;font-size:0.8rem;border-bottom:1px solid color-mix(in srgb,currentColor 10%,transparent)}" +
    ".ct-music-nav[hidden],.ct-music-group-head[hidden]{display:none}" +
    ".ct-music-nav button{appearance:none;border:1px solid color-mix(in srgb,currentColor 20%,transparent);background:transparent;color:inherit;border-radius:6px;padding:2px 8px;font:inherit;cursor:pointer}" +
    ".ct-music-crumbs{display:flex;flex-wrap:wrap;align-items:center;gap:2px;list-style:none;margin:0;padding:0;min-width:0}" +
    ".ct-music-crumbs li+li::before{content:'›';opacity:0.6;padding:0 4px}" +
    ".ct-music-crumbs button{border:0;padding:1px 4px;text-decoration:underline}" +
    ".ct-music-crumbs [aria-current]{font-weight:600}" +
    ".ct-music-group-head{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:6px 8px;border-bottom:1px solid color-mix(in srgb,currentColor 10%,transparent)}" +
    ".ct-music-group-head .ct-music-meta{flex:1;min-width:0}" +
    ".ct-music-group-head strong{display:block;font-size:0.95rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}" +
    ".ct-music-group-head .ct-music-sub{font-size:0.75rem;opacity:0.75}" +
    ".ct-music-acts{display:flex;gap:4px;flex-shrink:0;flex-wrap:wrap}" +
    ".ct-music-acts button{appearance:none;border:0;background:color-mix(in srgb,currentColor 10%,transparent);color:inherit;border-radius:4px;padding:2px 6px;font-size:0.75rem;cursor:pointer}" +
    ".ct-music-list{list-style:none;margin:0;padding:0;overflow:auto;flex:1}" +
    ".ct-music-list li{display:flex;align-items:flex-start;gap:6px;padding:6px 8px;border-bottom:1px solid color-mix(in srgb,currentColor 8%,transparent);cursor:pointer}" +
    ".ct-music-list li:hover{background:color-mix(in srgb,currentColor 7%,transparent)}" +
    ".ct-music-list li.is-active{background:color-mix(in srgb,#39855e 22%,transparent)}" +
    ".ct-music-list li.is-unavailable{opacity:0.55}" +
    ".ct-music-list .ct-music-meta{flex:1;min-width:0}" +
    ".ct-music-list .ct-music-title{display:block;font-size:0.9rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}" +
    ".ct-music-list .ct-music-sub{display:block;font-size:0.75rem;opacity:0.75;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}" +
    ".ct-music-open{appearance:none;border:0;background:none;color:inherit;font:inherit;text-align:start;padding:0;cursor:pointer;flex:1;min-width:0;display:flex;gap:6px;align-items:flex-start}" +
    ".ct-music-sheet button:focus-visible,.ct-music-sheet select:focus-visible,.ct-music-sheet input:focus-visible{outline:2px solid #39855e;outline-offset:1px}" +
    ".ct-music-status{padding:6px 10px;font-size:0.8rem;opacity:0.8}" +
    ".ct-music-detail{padding:8px 10px;font-size:0.8rem;border-top:1px solid color-mix(in srgb,currentColor 12%,transparent);max-height:120px;overflow:auto}" +
    ".ct-music-cover{width:48px;height:48px;border-radius:4px;background:color-mix(in srgb,currentColor 12%,transparent);flex-shrink:0}" +
    ".ct-music-list li.ct-music-slot{align-items:center;font-weight:600;background:color-mix(in srgb,currentColor 4%,transparent)}" +
    ".ct-music-list li.ct-music-slot.is-live{background:color-mix(in srgb,#39855e 14%,transparent)}" +
    ".ct-music-slot-at{font-family:ui-monospace,monospace;font-size:0.95rem}" +
    ".ct-music-list li.ct-music-sched-item{padding-inline-start:28px;align-items:center}" +
    ".ct-music-tag{display:inline-block;border:1px solid color-mix(in srgb,currentColor 30%,transparent);border-radius:999px;padding:0 6px;margin-inline-start:6px;font-size:0.7rem;font-weight:500}" +
    ".ct-music-tag.is-now{background:#39855e;border-color:#39855e;color:#fff}" +
    ".ct-music-list li.ct-music-section{cursor:default;padding:8px 8px 4px;font-size:0.75rem;font-weight:600;text-transform:uppercase;letter-spacing:0.04em;opacity:0.8}" +
    ".ct-music-list li.ct-music-section:hover{background:none}" +
    ".ct-music-acts button[aria-pressed=true]{background:#39855e;color:#fff}";

  /* ---------- Pure browse grouping (shared with Rust / Kotlin fixtures) ---------- */

  var UNKNOWN_ARTIST = "Unknown artist";
  var UNKNOWN_ALBUM = "Unknown album";
  var UNKNOWN_GENRE = "Unknown genre";

  function str(v) {
    return v == null ? "" : String(v);
  }

  function sortKey(name) {
    var low = str(name).toLowerCase();
    if (low.indexOf("the ") === 0 && low.length > 4) low = low.slice(4);
    return low;
  }

  /** Case-insensitive, leading "The " ignored, ties by raw string (code-unit order). */
  function compareNames(a, b) {
    var ka = sortKey(a);
    var kb = sortKey(b);
    if (ka < kb) return -1;
    if (ka > kb) return 1;
    if (a < b) return -1;
    if (a > b) return 1;
    return 0;
  }

  function ordered(names, unknown) {
    var known = names.filter(function (n) {
      return n !== unknown;
    });
    known.sort(compareNames);
    if (names.indexOf(unknown) >= 0) known.push(unknown);
    return known;
  }

  function artistKey(t) {
    return str(t && t.album_artist).trim() || str(t && t.artist).trim() || UNKNOWN_ARTIST;
  }

  function albumName(t) {
    return str(t && t.album).trim() || UNKNOWN_ALBUM;
  }

  function genresOf(t) {
    var out = ((t && t.genres) || []).filter(function (g) {
      return str(g).trim() !== "";
    });
    return out.length ? out : [UNKNOWN_GENRE];
  }

  function groupInto(map, order, key, make) {
    if (!Object.prototype.hasOwnProperty.call(map, key)) {
      map[key] = make();
      order.push(key);
    }
    return map[key];
  }

  /** → [{ name, albums: count, tracks: [row] }] */
  function artists(rows) {
    var map = {};
    var names = [];
    rows.forEach(function (t) {
      var g = groupInto(map, names, artistKey(t), function () {
        return { albums: [], tracks: [] };
      });
      g.tracks.push(t);
      var al = albumName(t);
      if (g.albums.indexOf(al) < 0) g.albums.push(al);
    });
    return ordered(names, UNKNOWN_ARTIST).map(function (n) {
      return { name: n, albums: map[n].albums.length, tracks: map[n].tracks };
    });
  }

  /** → [{ album, artist, tracks: [row] }] grouped by (album, artist key). */
  function albums(rows) {
    var map = {};
    var keys = [];
    rows.forEach(function (t) {
      var a = albumName(t);
      var ar = artistKey(t);
      var g = groupInto(map, keys, a + "\u0000" + ar, function () {
        return { album: a, artist: ar, tracks: [] };
      });
      g.tracks.push(t);
    });
    var groups = keys.map(function (k) {
      return map[k];
    });
    groups.sort(function (x, y) {
      var ux = x.album === UNKNOWN_ALBUM;
      var uy = y.album === UNKNOWN_ALBUM;
      if (ux !== uy) return ux ? 1 : -1;
      var c = compareNames(x.album, y.album);
      if (c) return c;
      ux = x.artist === UNKNOWN_ARTIST;
      uy = y.artist === UNKNOWN_ARTIST;
      if (ux !== uy) return ux ? 1 : -1;
      return compareNames(x.artist, y.artist);
    });
    return groups;
  }

  /** → [{ name, artists: count, tracks: [row] }]; multi-genre tracks appear in each. */
  function genres(rows) {
    var map = {};
    var names = [];
    rows.forEach(function (t) {
      var ak = artistKey(t);
      genresOf(t).forEach(function (gn) {
        var g = groupInto(map, names, gn, function () {
          return { artists: [], tracks: [] };
        });
        g.tracks.push(t);
        if (g.artists.indexOf(ak) < 0) g.artists.push(ak);
      });
    });
    return ordered(names, UNKNOWN_GENRE).map(function (n) {
      return { name: n, artists: map[n].artists.length, tracks: map[n].tracks };
    });
  }

  /** → [{ name, tracks: [row] }] sorted by track count desc, then name. */
  function playlists(rows) {
    var map = {};
    var names = [];
    rows.forEach(function (t) {
      ((t && t.playlists) || []).forEach(function (p) {
        if (!str(p).trim()) return;
        var g = groupInto(map, names, p, function () {
          return { tracks: [] };
        });
        if (g.tracks[g.tracks.length - 1] !== t) g.tracks.push(t);
      });
    });
    return names
      .map(function (n) {
        return { name: n, tracks: map[n].tracks };
      })
      .sort(function (a, b) {
        return b.tracks.length - a.tracks.length || compareNames(a.name, b.name);
      });
  }

  var hayCache = typeof WeakMap !== "undefined" ? new WeakMap() : null;

  function haystack(t) {
    if (hayCache && hayCache.has(t)) return hayCache.get(t);
    var h = [
      str(t.title),
      str(t.artist),
      str(t.album),
      str(t.album_artist),
      (t.genres || []).join(" "),
      (t.playlists || []).join(" "),
    ]
      .join(" ")
      .toLowerCase();
    if (hayCache) hayCache.set(t, h);
    return h;
  }

  function search(rows, q) {
    var terms = str(q).toLowerCase().split(/\s+/).filter(Boolean);
    if (!terms.length) return rows.slice();
    return rows.filter(function (t) {
      var h = haystack(t);
      for (var i = 0; i < terms.length; i++) {
        if (h.indexOf(terms[i]) < 0) return false;
      }
      return true;
    });
  }

  function byGenre(rows, g) {
    return rows.filter(function (t) {
      return genresOf(t).indexOf(g) >= 0;
    });
  }

  function byArtist(rows, a) {
    return rows.filter(function (t) {
      return artistKey(t) === a;
    });
  }

  function byAlbum(rows, album, artist) {
    return rows.filter(function (t) {
      return albumName(t) === album && artistKey(t) === artist;
    });
  }

  function byPlaylist(rows, p) {
    return rows.filter(function (t) {
      return ((t && t.playlists) || []).indexOf(p) >= 0;
    });
  }

  /**
   * Stack of drill filters, applied in order. Steps:
   * {search}, {playlist}, {genre}, {artist}, {album, artist}.
   */
  function applyPath(rows, path) {
    var out = rows;
    (path || []).forEach(function (s) {
      if (!s) return;
      if (s.search != null) out = search(out, s.search);
      else if (s.playlist != null) out = byPlaylist(out, s.playlist);
      else if (s.genre != null) out = byGenre(out, s.genre);
      else if (s.album != null) out = byAlbum(out, s.album, s.artist);
      else if (s.artist != null) out = byArtist(out, s.artist);
    });
    return out;
  }

  var browse = {
    UNKNOWN_ARTIST: UNKNOWN_ARTIST,
    UNKNOWN_ALBUM: UNKNOWN_ALBUM,
    UNKNOWN_GENRE: UNKNOWN_GENRE,
    compareNames: compareNames,
    artistKey: artistKey,
    albumName: albumName,
    genresOf: genresOf,
    artists: artists,
    albums: albums,
    genres: genres,
    playlists: playlists,
    search: search,
    byGenre: byGenre,
    byArtist: byArtist,
    byAlbum: byAlbum,
    byPlaylist: byPlaylist,
    applyPath: applyPath,
  };

  /* ---------- DOM ---------- */

  function ensureStyle() {
    if (typeof document === "undefined") return;
    if (document.getElementById(STYLE_ID)) return;
    var s = document.createElement("style");
    s.id = STYLE_ID;
    s.textContent = CSS;
    document.head.appendChild(s);
  }

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function trackLabel(t) {
    return String((t && t.title) || (t && t.id) || "Track");
  }

  function trackSub(t) {
    var a = (t && t.artist) || "";
    var al = (t && t.album) || "";
    if (a && al) return a + " · " + al;
    return a || al || "";
  }

  function canPlay(t) {
    return !!(t && (t.url || t.youtube_id));
  }

  function plural(n, one, many) {
    return n + " " + (n === 1 ? one : many);
  }

  function shuffled(list) {
    var a = list.slice();
    for (var i = a.length - 1; i > 0; i--) {
      var j = Math.floor(Math.random() * (i + 1));
      var tmp = a[i];
      a[i] = a[j];
      a[j] = tmp;
    }
    return a;
  }

  function loadCatalog(url) {
    return fetch(url, { credentials: "omit" }).then(function (r) {
      if (!r.ok) throw new Error("catalog " + r.status);
      return r.text();
    }).then(function (text) {
      var tracks = [];
      var bunny = "";
      String(text || "")
        .split(/\r?\n/)
        .forEach(function (line) {
          line = line.trim();
          if (!line) return;
          try {
            var o = JSON.parse(line);
          } catch (e) {
            return;
          }
          if (o && o._meta) {
            bunny = o.bunny || bunny;
            return;
          }
          if (o && o.id) tracks.push(o);
        });
      return { tracks: tracks, bunny: bunny };
    });
  }

  function loadFacets(url) {
    if (!url) return Promise.resolve([]);
    return fetch(url, { credentials: "omit" })
      .then(function (r) {
        if (!r.ok) throw new Error("facets " + r.status);
        return r.json();
      })
      .then(function (j) {
        return (j && j.playlists) || [];
      })
      .catch(function () {
        return [];
      });
  }

  var MODE_LABELS = {
    songs: "Songs",
    artists: "Artists",
    albums: "Albums",
    genres: "Genres",
    playlists: "Playlists",
    schedule: "Schedule",
  };
  var DEFAULT_SCHEDULE = "https://clevos.app/hooks/client/schedules/day.md";
  var MAX_GROUP_ROWS = 300;

  function attrMap(s) {
    var out = {};
    var re = /([\w-]+)\s*=\s*"([^"]*)"/g;
    var m;
    while ((m = re.exec(s))) out[m[1].toLowerCase()] = m[2];
    return out;
  }

  function isYouTubeSrc(src) {
    return /^https?:\/\/([\w-]+\.)?(youtube\.com|youtu\.be)\//i.test(str(src));
  }

  /** `<ct-schedule at="HH:MM">` blocks with their `<ct-playlist>` children, sorted by time (same rules as ClevOS). */
  function parseSchedule(text) {
    var out = [];
    var re = /<ct-schedule\b([^>]*)>([\s\S]*?)<\/ct-schedule>/gi;
    var m;
    while ((m = re.exec(str(text)))) {
      var a = attrMap(m[1]);
      var t = /^(\d{1,2}):(\d{2})$/.exec(str(a.at).trim());
      if (!t || +t[1] > 23 || +t[2] > 59) continue;
      var lists = [];
      var pre = /<ct-playlist\b([^>]*)>/gi;
      var p;
      while ((p = pre.exec(m[2]))) {
        var pa = attrMap(p[1]);
        if (!str(pa.src).trim()) continue;
        lists.push({ title: str(pa.title).trim() || pa.src, src: pa.src.trim() });
      }
      if (!lists.length) continue;
      var hh = ("0" + +t[1]).slice(-2);
      out.push({
        at: hh + ":" + t[2],
        stop: str(a.stop).trim(),
        action: str(a.action || "play").trim(),
        random: str(a.pick).toLowerCase() === "random",
        minutes: +t[1] * 60 + +t[2],
        playlists: lists,
      });
    }
    return out.sort(function (x, y) {
      return x.minutes - y.minutes;
    });
  }

  /** Index of the slot in effect at minutesNow (the last slot wraps past midnight), or -1. */
  function liveSlot(blocks, minutesNow) {
    if (!blocks.length) return -1;
    var live = blocks.length - 1;
    for (var i = 0; i < blocks.length; i++) if (blocks[i].minutes <= minutesNow) live = i;
    return live;
  }

  /** A scheduled fire: web plays YouTube too, so pick across every child. */
  function pickFromSlot(b) {
    var l = b.playlists;
    return b.random ? l[Math.floor(Math.random() * l.length)] : l[0];
  }

  /* ---------- Featured + local pins (same rules as music-core Featured.kt) ---------- */

  /** `.../catalog/browse.jsonl` → `.../catalog/featured.json`. */
  function featuredUrlFor(catalogUrl) {
    var u = str(catalogUrl);
    var i = u.lastIndexOf("/");
    return i >= 0 ? u.slice(0, i) + "/featured.json" : "featured.json";
  }

  /** `featured.json` v1 → [{id,title,kind,facet,m3u,count,crossfade}]; bad rows dropped. */
  function parseFeatured(j) {
    var list = (j && Array.isArray(j.featured) && j.featured) || [];
    var out = [];
    var seen = {};
    list.forEach(function (e) {
      if (!e || typeof e !== "object") return;
      var facet = str(e.facet).trim();
      var m3u = str(e.m3u).trim();
      var id = str(e.id).trim();
      if (!id || seen[id] || (!facet && !m3u)) return;
      seen[id] = true;
      out.push({
        id: id,
        title: str(e.title).trim() || facet || id,
        kind: facet ? "facet" : "m3u",
        facet: facet,
        m3u: m3u,
        count: +e.count > 0 ? +e.count : 0,
        crossfade: +e.crossfade > 0 ? +e.crossfade : 0,
      });
    });
    return out;
  }

  /** Stored pins (playlist facet names, oldest first): strings only, trimmed, no repeats. */
  function cleanPins(pins) {
    var out = [];
    (Array.isArray(pins) ? pins : []).forEach(function (p) {
      p = str(p).trim();
      if (p && out.indexOf(p) < 0) out.push(p);
    });
    return out;
  }

  function isFeaturedFacet(featured, name) {
    for (var i = 0; i < featured.length; i++) if (featured[i].facet === name) return true;
    return false;
  }

  /**
   * The Featured section: repo entries in repo order, then local pins in pin order. A pin of a
   * facet that is already featured is not repeated. Rows: entry + {featured, pinned}.
   */
  function mergeFeatured(featured, pins) {
    var rows = (featured || []).map(function (e) {
      return Object.assign({}, e, { featured: true, pinned: false });
    });
    cleanPins(pins).forEach(function (name) {
      if (isFeaturedFacet(featured || [], name)) return;
      rows.push({ id: "pin:" + name, title: name, kind: "facet", facet: name, m3u: "", count: 0, crossfade: 0, featured: false, pinned: true });
    });
    return rows;
  }

  /** Pin [name] (appended) or unpin it; featured facets can't be pinned or unpinned locally. */
  function togglePin(pins, name, featured) {
    var list = cleanPins(pins);
    name = str(name).trim();
    if (!name || isFeaturedFacet(featured || [], name)) return list;
    var at = list.indexOf(name);
    if (at >= 0) list.splice(at, 1);
    else list.push(name);
    return list;
  }

  var featuredApi = {
    PINS_KEY: "clevertree.music.pins.v1",
    featuredUrlFor: featuredUrlFor,
    parseFeatured: parseFeatured,
    cleanPins: cleanPins,
    mergeFeatured: mergeFeatured,
    togglePin: togglePin,
  };

  function loadFeatured(url) {
    if (!url) return Promise.resolve([]);
    return fetch(url, { credentials: "omit" })
      .then(function (r) {
        if (!r.ok) throw new Error("featured " + r.status);
        return r.json();
      })
      .then(parseFeatured)
      .catch(function () {
        return [];
      });
  }

  var MAX_TRACK_ROWS = 250;
  var MAX_GROUP_QUEUE = 1000;

  function stepLabel(s) {
    if (s.genre != null) return s.genre;
    if (s.album != null) return s.album;
    if (s.artist != null) return s.artist;
    if (s.playlist != null) return s.playlist;
    return "";
  }

  function stepKind(s) {
    if (s.genre != null) return "Genre";
    if (s.album != null) return "Album";
    if (s.artist != null) return "Artist";
    if (s.playlist != null) return "Playlist";
    return "";
  }

  function stepId(s) {
    if (s.genre != null) return "g:" + s.genre;
    if (s.album != null) return "al:" + JSON.stringify([s.album, s.artist]);
    if (s.artist != null) return "ar:" + s.artist;
    if (s.playlist != null) return "p:" + s.playlist;
    return "";
  }

  function mount(el, opts) {
    ensureStyle();
    opts = opts || {};
    var queue = Array.isArray(opts.queue) ? opts.queue.slice() : [];
    var index = opts.index | 0;
    var saved = Array.isArray(opts.savedPlaylists) ? opts.savedPlaylists.slice() : [];
    var catalogUrl =
      opts.catalogUrl || "https://clevos-music.b-cdn.net/catalog/browse.jsonl";
    var facetsUrl =
      opts.facetsUrl || "https://clevos-music.b-cdn.net/catalog/playlists.json";
    var featuredUrl = opts.featuredUrl || featuredUrlFor(catalogUrl);
    var featured = [];
    var pins = cleanPins(opts.pins);
    var scheduleUrl = opts.scheduleUrl || DEFAULT_SCHEDULE;
    var schedule = null; // null = not fetched yet; { blocks } | { error }
    var schedulePlaying = "";
    var scheduleTimer = 0;
    var allTracks = [];
    var facets = [];
    var filterPl = "";
    var filterMode = "songs"; // songs | artists | albums | genres | playlists | schedule
    var drill = []; // stacked steps below the mode root
    var query = "";
    var selected = null;
    var destroyed = false;
    var loaded = false;

    el.className = (el.className ? el.className + " " : "") + "ct-music-sheet";
    el.innerHTML =
      '<div class="ct-music-sheet-head">' +
      "<h3>Library</h3>" +
      '<button type="button" data-act="reset">Reset to lobby</button>' +
      '<button type="button" data-act="close" aria-label="Close">Close</button>' +
      "</div>" +
      '<div class="ct-music-panes">' +
      '<section class="ct-music-pane" data-pane="queue">' +
      "<h4>Current playlist</h4>" +
      '<div class="ct-music-pane-tools">' +
      '<button type="button" data-act="clear-queue">Clear</button>' +
      "</div>" +
      '<ul class="ct-music-list" data-role="queue-list" aria-label="Current playlist"></ul>' +
      "</section>" +
      '<section class="ct-music-pane" data-pane="browser" aria-label="Music browser">' +
      "<h4>Browser</h4>" +
      '<div class="ct-music-pane-tools">' +
      '<input type="search" data-role="search" placeholder="Search title, artist, album, genre…" aria-label="Search catalog" autocomplete="off">' +
      '<select data-role="mode" aria-label="Browse by">' +
      '<option value="songs">Songs</option>' +
      '<option value="artists">Artists</option>' +
      '<option value="albums">Albums</option>' +
      '<option value="genres">Genres</option>' +
      '<option value="playlists">Playlists</option>' +
      '<option value="schedule">Schedule</option>' +
      "</select>" +
      '<select data-role="facet" aria-label="Filter by playlist"><option value="">All playlists</option></select>' +
      "</div>" +
      '<nav class="ct-music-nav" data-role="nav" aria-label="Library location" hidden>' +
      '<button type="button" data-act="back" aria-label="Back one level">← Back</button>' +
      '<ol class="ct-music-crumbs" data-role="crumbs"></ol>' +
      "</nav>" +
      '<div class="ct-music-group-head" data-role="group-head" hidden></div>' +
      '<ul class="ct-music-list" data-role="browser-list" aria-label="Catalog results"></ul>' +
      '<div class="ct-music-status" data-role="status" role="status" aria-live="polite">Loading catalog…</div>' +
      '<div class="ct-music-detail" data-role="detail" hidden></div>' +
      "</section>" +
      "</div>";

    var queueList = el.querySelector('[data-role="queue-list"]');
    var browserList = el.querySelector('[data-role="browser-list"]');
    var statusEl = el.querySelector('[data-role="status"]');
    var detailEl = el.querySelector('[data-role="detail"]');
    var searchEl = el.querySelector('[data-role="search"]');
    var modeEl = el.querySelector('[data-role="mode"]');
    var facetEl = el.querySelector('[data-role="facet"]');
    var navEl = el.querySelector('[data-role="nav"]');
    var crumbsEl = el.querySelector('[data-role="crumbs"]');
    var backEl = el.querySelector('[data-act="back"]');
    var groupHeadEl = el.querySelector('[data-role="group-head"]');

    function emitQueue() {
      if (typeof opts.onQueueChange === "function") opts.onQueueChange(queue.slice(), index);
    }

    function emitPlaylists() {
      if (typeof opts.onPlaylistsChange === "function") opts.onPlaylistsChange(saved.slice());
    }

    function setPin(name) {
      var was = pins.indexOf(name) >= 0;
      pins = togglePin(pins, name, featured);
      if (typeof opts.onPinsChange === "function") opts.onPinsChange(pins.slice());
      renderBrowser();
      statusEl.textContent = (was ? "Unpinned " : "Pinned ") + name + (was ? "" : " to Featured");
    }

    function renderQueue() {
      queueList.textContent = "";
      if (!queue.length) {
        var empty = document.createElement("li");
        empty.innerHTML = '<span class="ct-music-sub">Queue empty — add from the browser or reset to lobby.</span>';
        queueList.appendChild(empty);
        return;
      }
      queue.forEach(function (t, i) {
        var li = document.createElement("li");
        if (i === index) li.className = "is-active";
        if (!canPlay(t)) li.classList.add("is-unavailable");
        li.innerHTML =
          '<span class="ct-music-cover" aria-hidden="true"></span>' +
          '<span class="ct-music-meta">' +
          '<span class="ct-music-title">' +
          esc(trackLabel(t)) +
          "</span>" +
          '<span class="ct-music-sub">' +
          esc(trackSub(t)) +
          "</span></span>" +
          '<span class="ct-music-acts">' +
          '<button type="button" data-q="play">Play</button>' +
          '<button type="button" data-q="rm">Remove</button>' +
          "</span>";
        li.querySelector('[data-q="play"]').onclick = function (ev) {
          ev.stopPropagation();
          index = i;
          emitQueue();
          renderQueue();
          if (typeof opts.onPlayTrack === "function") opts.onPlayTrack(t, i);
        };
        li.querySelector('[data-q="rm"]').onclick = function (ev) {
          ev.stopPropagation();
          queue.splice(i, 1);
          if (index >= queue.length) index = Math.max(0, queue.length - 1);
          else if (i < index) index -= 1;
          emitQueue();
          renderQueue();
        };
        li.onclick = function () {
          selected = t;
          renderDetail();
        };
        queueList.appendChild(li);
      });
    }

    function basePath() {
      var p = [];
      if (query.trim()) p.push({ search: query });
      if (filterPl) p.push({ playlist: filterPl });
      return p;
    }

    function filteredTracks() {
      return applyPath(allTracks, basePath().concat(drill));
    }

    function addTrack(t, andPlay) {
      if (!t) return;
      queue.push(Object.assign({}, t));
      emitQueue();
      renderQueue();
      if (andPlay) {
        index = queue.length - 1;
        emitQueue();
        if (typeof opts.onPlayTrack === "function") opts.onPlayTrack(queue[index], index);
      }
    }

    /**
     * action: "play" (replace + catalog order; player shuffle toggle untouched) |
     * "shuffle" / play-randomized (forced random queue order; independent of player toggle) |
     * "add" (append).
     */
    function groupAction(tracks, action, label) {
      var list = action === "shuffle" ? shuffled(tracks) : tracks.slice();
      var capped = list.length > MAX_GROUP_QUEUE;
      if (capped) list = list.slice(0, MAX_GROUP_QUEUE);
      var copies = list.map(function (t) {
        return Object.assign({}, t);
      });
      if (!copies.length) return;
      if (action === "add") {
        queue = queue.concat(copies);
        emitQueue();
        renderQueue();
      } else {
        queue = copies;
        index = 0;
        for (var i = 0; i < queue.length; i++) {
          if (canPlay(queue[i])) {
            index = i;
            break;
          }
        }
        emitQueue();
        renderQueue();
        if (typeof opts.onPlayTrack === "function") opts.onPlayTrack(queue[index], index);
      }
      statusEl.textContent =
        (action === "add" ? "Added " : "Queued ") +
        plural(copies.length, "track", "tracks") +
        (label ? " from " + label : "") +
        (capped ? " (first " + MAX_GROUP_QUEUE + ")" : "");
    }

    function groupActsHtml(label) {
      var l = esc(label);
      return (
        '<span class="ct-music-acts">' +
        '<button type="button" data-g="play" aria-label="Play all ' + l + '">Play all</button>' +
        '<button type="button" data-g="shuffle" aria-label="Play playlist randomized ' + l + '" title="Play playlist randomized">Play randomized</button>' +
        '<button type="button" data-g="add" aria-label="Add ' + l + ' to queue">Add to queue</button>' +
        "</span>"
      );
    }

    function wireGroupActs(scope, tracks, label) {
      ["play", "shuffle", "add"].forEach(function (act) {
        var b = scope.querySelector('[data-g="' + act + '"]');
        if (!b) return;
        b.onclick = function (ev) {
          ev.stopPropagation();
          groupAction(tracks, act, label);
        };
      });
    }

    /** What the current level lists: "tracks" | "artists" | "albums" | "genres" | "playlists". */
    function levelKind() {
      var last = drill[drill.length - 1];
      if (!last) return filterMode === "songs" ? "tracks" : filterMode;
      if (last.genre != null) return "artists";
      if (last.album != null) return "tracks";
      if (last.artist != null) return "albums";
      return "tracks";
    }

    function drillInto(step) {
      drill.push(step);
      selected = null;
      renderDetail();
      renderBrowser();
      backEl.focus();
    }

    function goUp(levels) {
      if (!drill.length) return false;
      var popped = drill.splice(Math.max(0, drill.length - (levels || 1)));
      renderBrowser();
      var id = stepId(popped[0]);
      var btns = browserList.querySelectorAll("[data-open]");
      for (var i = 0; i < btns.length; i++) {
        if (btns[i].getAttribute("data-open") === id) {
          btns[i].focus();
          return true;
        }
      }
      (drill.length ? backEl : modeEl).focus();
      return true;
    }

    function renderNav() {
      groupHeadEl.textContent = "";
      crumbsEl.textContent = "";
      if (!drill.length) {
        navEl.hidden = true;
        groupHeadEl.hidden = true;
        return;
      }
      navEl.hidden = false;
      var crumbs = [{ label: MODE_LABELS[filterMode] || "Library" }].concat(
        drill.map(function (s) {
          return { label: stepLabel(s) };
        })
      );
      crumbs.forEach(function (c, i) {
        var li = document.createElement("li");
        if (i === crumbs.length - 1) {
          var cur = document.createElement("span");
          cur.setAttribute("aria-current", "location");
          cur.textContent = c.label;
          li.appendChild(cur);
        } else {
          var b = document.createElement("button");
          b.type = "button";
          b.textContent = c.label;
          b.setAttribute("aria-label", "Go to " + c.label);
          b.onclick = function () {
            goUp(drill.length - i);
          };
          li.appendChild(b);
        }
        crumbsEl.appendChild(li);
      });

      var last = drill[drill.length - 1];
      var rows = filteredTracks();
      var sub = stepKind(last);
      if (last.album != null) sub += " · " + last.artist;
      sub += " · " + plural(rows.length, "track", "tracks");
      groupHeadEl.hidden = false;
      groupHeadEl.innerHTML =
        '<span class="ct-music-meta"><strong>' +
        esc(stepLabel(last)) +
        '</strong><span class="ct-music-sub">' +
        esc(sub) +
        "</span></span>" +
        groupActsHtml(stepLabel(last));
      wireGroupActs(groupHeadEl, rows, stepLabel(last));
    }

    /** extra: { tag: "Featured" | "Pinned", pin: facet name offered a Pin/Unpin toggle }. */
    function renderGroupRow(title, sub, tracks, step, cover, extra) {
      extra = extra || {};
      var li = document.createElement("li");
      var pinned = extra.pin != null && pins.indexOf(extra.pin) >= 0;
      li.innerHTML =
        '<button type="button" class="ct-music-open" data-open="' +
        esc(stepId(step)) +
        '" aria-label="' +
        esc("Open " + title + ", " + sub) +
        '">' +
        (cover ? '<span class="ct-music-cover" aria-hidden="true"></span>' : "") +
        '<span class="ct-music-meta"><span class="ct-music-title">' +
        esc(title) +
        (extra.tag ? '<span class="ct-music-tag">' + esc(extra.tag) + "</span>" : "") +
        '</span><span class="ct-music-sub">' +
        esc(sub) +
        "</span></span></button>" +
        groupActsHtml(title);
      if (extra.pin != null) {
        var pb = document.createElement("button");
        pb.type = "button";
        pb.setAttribute("data-pin", extra.pin);
        pb.setAttribute("aria-pressed", pinned ? "true" : "false");
        pb.setAttribute("aria-label", (pinned ? "Unpin " : "Pin ") + title);
        pb.textContent = pinned ? "Unpin" : "Pin";
        pb.onclick = function (ev) {
          ev.stopPropagation();
          setPin(extra.pin);
        };
        li.querySelector(".ct-music-acts").appendChild(pb);
      }
      li.querySelector(".ct-music-open").onclick = function (ev) {
        ev.stopPropagation();
        drillInto(step);
      };
      li.onclick = function () {
        drillInto(step);
      };
      wireGroupActs(li, tracks, title);
      browserList.appendChild(li);
    }

    function renderSection(label) {
      var li = document.createElement("li");
      li.className = "ct-music-section";
      li.setAttribute("role", "presentation");
      li.textContent = label;
      browserList.appendChild(li);
    }

    function playFeaturedM3u(e) {
      statusEl.textContent = "Starting " + e.title + "…";
      if (typeof opts.onPlaySource !== "function") {
        statusEl.textContent = "This player can't start playlists";
        return;
      }
      Promise.resolve(opts.onPlaySource({ src: e.m3u, title: e.title })).then(
        function (n) {
          if (destroyed) return;
          statusEl.textContent =
            "Playing " + e.title + (typeof n === "number" && n > 0 ? " · " + plural(n, "track", "tracks") : "");
        },
        function (err) {
          if (destroyed) return;
          statusEl.textContent = "Couldn't play " + e.title + ((err && err.message) ? " (" + err.message + ")" : "");
        }
      );
    }

    function renderM3uRow(e) {
      var li = document.createElement("li");
      var radio = /somafm/i.test(e.m3u);
      var sub = radio
        ? "SomaFM radio" + (e.count ? " · " + plural(e.count, "station", "stations") : "")
        : "Playlist" + (e.count ? " · " + plural(e.count, "track", "tracks") : "");
      li.innerHTML =
        '<span class="ct-music-meta"><span class="ct-music-title">' +
        esc(e.title) +
        '<span class="ct-music-tag">Featured</span></span><span class="ct-music-sub">' +
        esc(sub) +
        "</span></span>" +
        '<span class="ct-music-acts"><button type="button" data-f="play" aria-label="' +
        esc("Play " + e.title) +
        '">Play</button></span>';
      li.onclick = function () {
        playFeaturedM3u(e);
      };
      li.querySelector('[data-f="play"]').onclick = function (ev) {
        ev.stopPropagation();
        playFeaturedM3u(e);
      };
      browserList.appendChild(li);
    }

    /** Playlists root: Featured (repo list, then this device's pins), then every playlist. */
    function renderFeatured(rows) {
      var list = mergeFeatured(featured, pins);
      if (!list.length) return;
      renderSection("Featured");
      list.forEach(function (e) {
        if (e.kind === "m3u") return renderM3uRow(e);
        var tracks = byPlaylist(rows, e.facet);
        renderGroupRow(e.title, plural(tracks.length, "track", "tracks"), tracks, { playlist: e.facet }, false, {
          tag: e.featured ? "Featured" : "Pinned",
          pin: e.pinned ? e.facet : null,
        });
      });
      renderSection("All playlists");
    }

    function renderTracks(rows) {
      var slice = rows.slice(0, MAX_TRACK_ROWS);
      slice.forEach(function (t) {
        var li = document.createElement("li");
        if (!canPlay(t)) li.classList.add("is-unavailable");
        li.innerHTML =
          '<span class="ct-music-cover" aria-hidden="true"></span>' +
          '<span class="ct-music-meta"><span class="ct-music-title">' +
          esc(trackLabel(t)) +
          '</span><span class="ct-music-sub">' +
          esc(trackSub(t) + (canPlay(t) ? "" : " · unavailable on web")) +
          "</span></span>" +
          '<span class="ct-music-acts">' +
          '<button type="button" data-a="add" aria-label="Add ' + esc(trackLabel(t)) + ' to queue">Add</button>' +
          '<button type="button" data-a="play" aria-label="Play ' + esc(trackLabel(t)) + '">Play</button>' +
          "</span>";
        li.querySelector('[data-a="add"]').onclick = function (ev) {
          ev.stopPropagation();
          addTrack(t, false);
        };
        li.querySelector('[data-a="play"]').onclick = function (ev) {
          ev.stopPropagation();
          addTrack(t, true);
        };
        li.onclick = function () {
          selected = t;
          renderDetail();
        };
        browserList.appendChild(li);
      });
      statusEl.textContent =
        "Showing " + slice.length + " of " + rows.length + " · " + allTracks.length + " in catalog";
    }

    function groupStatus(shown, total, noun) {
      statusEl.textContent =
        (shown < total ? "Showing " + shown + " of " : "") +
        total +
        " " +
        noun +
        (shown < total ? " — search to narrow" : "");
    }

    function loadSchedule(force) {
      if (schedule && !force) return;
      schedule = { loading: true };
      fetch(scheduleUrl, { credentials: "omit" })
        .then(function (r) {
          if (!r.ok) throw new Error("HTTP " + r.status);
          return r.text();
        })
        .then(function (text) {
          var blocks = parseSchedule(text);
          schedule = blocks.length ? { blocks: blocks } : { error: "No <ct-schedule> slots in the schedule" };
        })
        .catch(function (err) {
          schedule = { error: "Couldn't load schedule (" + ((err && err.message) || "network") + ")" };
        })
        .then(function () {
          if (!destroyed && filterMode === "schedule") renderBrowser();
        });
    }

    function playScheduled(b, p) {
      if (!p) return;
      var title = b.at + " · " + p.title;
      schedulePlaying = b.at + "\n" + p.src;
      statusEl.textContent = "Starting " + title + "…";
      renderBrowser();
      if (typeof opts.onPlaySource !== "function") {
        statusEl.textContent = "This player can't start playlists";
        return;
      }
      Promise.resolve(opts.onPlaySource({ src: p.src, title: title })).then(
        function (n) {
          if (destroyed) return;
          statusEl.textContent =
            "Playing " + title + (typeof n === "number" && n > 0 ? " · " + plural(n, "track", "tracks") : "");
        },
        function (err) {
          if (destroyed) return;
          statusEl.textContent = "Couldn't play " + p.title + ((err && err.message) ? " (" + err.message + ")" : "");
        }
      );
    }

    function renderSchedule() {
      loadSchedule(false);
      if (!schedule || schedule.loading) {
        statusEl.textContent = "Loading schedule…";
        return;
      }
      if (schedule.error) {
        statusEl.textContent = schedule.error;
        return;
      }
      var d = new Date();
      var live = liveSlot(schedule.blocks, d.getHours() * 60 + d.getMinutes());
      var liveEl = null;
      schedule.blocks.forEach(function (b, i) {
        var li = document.createElement("li");
        li.className = "ct-music-slot" + (i === live ? " is-live" : "");
        li.innerHTML =
          '<span class="ct-music-meta"><span class="ct-music-slot-at">' +
          esc(b.at) +
          "</span>" +
          (i === live ? '<span class="ct-music-tag is-now">Now</span>' : "") +
          (b.random ? '<span class="ct-music-tag">Random pick</span>' : "") +
          (b.stop ? '<span class="ct-music-tag">until ' + esc(b.stop) + "</span>" : "") +
          "</span>" +
          '<span class="ct-music-acts"><button type="button" data-s="run" aria-label="' +
          esc("Run the " + b.at + " slot") +
          '">Run slot</button></span>';
        li.querySelector('[data-s="run"]').onclick = function (ev) {
          ev.stopPropagation();
          playScheduled(b, pickFromSlot(b));
        };
        li.onclick = function () {
          playScheduled(b, pickFromSlot(b));
        };
        browserList.appendChild(li);
        if (i === live) liveEl = li;
        b.playlists.forEach(function (p) {
          var yt = isYouTubeSrc(p.src);
          var row = document.createElement("li");
          row.className = "ct-music-sched-item";
          if (schedulePlaying === b.at + "\n" + p.src) row.classList.add("is-active");
          row.innerHTML =
            '<span class="ct-music-meta"><span class="ct-music-title">' +
            esc(p.title) +
            '</span><span class="ct-music-sub">' +
            esc(yt ? "YouTube Music" : /somafm/i.test(p.src) ? "SomaFM radio" : "Library playlist") +
            "</span></span>" +
            '<span class="ct-music-acts"><button type="button" data-s="play" aria-label="' +
            esc((yt ? "Open " : "Play ") + p.title) +
            '">' +
            (yt ? "Open" : "Play") +
            "</button></span>";
          row.onclick = function () {
            playScheduled(b, p);
          };
          browserList.appendChild(row);
        });
      });
      if (!statusEl.textContent || /^(Showing|Loading)/.test(statusEl.textContent)) {
        statusEl.textContent =
          plural(schedule.blocks.length, "slot", "slots") + " daily · tap a slot to run it, or a playlist to play it";
      }
      if (liveEl && !scheduleTimer) {
        liveEl.scrollIntoView({ block: "nearest" });
      }
      if (!scheduleTimer) {
        scheduleTimer = setInterval(function () {
          if (!destroyed && filterMode === "schedule") renderBrowser();
        }, 60000);
      }
    }

    function renderBrowser() {
      browserList.textContent = "";
      renderNav();
      searchEl.disabled = facetEl.disabled = filterMode === "schedule";
      if (filterMode === "schedule") return renderSchedule();
      if (!loaded) return;
      var rows = filteredTracks();
      var kind = levelKind();
      var groups;
      if (kind === "artists") {
        groups = artists(rows);
        groups.slice(0, MAX_GROUP_ROWS).forEach(function (g) {
          renderGroupRow(
            g.name,
            plural(g.albums, "album", "albums") + " · " + plural(g.tracks.length, "track", "tracks"),
            g.tracks,
            { artist: g.name },
            false
          );
        });
        groupStatus(Math.min(groups.length, MAX_GROUP_ROWS), groups.length, "artists");
        return;
      }
      if (kind === "albums") {
        groups = albums(rows);
        groups.slice(0, MAX_GROUP_ROWS).forEach(function (g) {
          renderGroupRow(
            g.album,
            g.artist + " · " + plural(g.tracks.length, "track", "tracks"),
            g.tracks,
            { album: g.album, artist: g.artist },
            true
          );
        });
        groupStatus(Math.min(groups.length, MAX_GROUP_ROWS), groups.length, "albums");
        return;
      }
      if (kind === "genres") {
        groups = genres(rows);
        groups.slice(0, MAX_GROUP_ROWS).forEach(function (g) {
          renderGroupRow(
            g.name,
            plural(g.artists, "artist", "artists") + " · " + plural(g.tracks.length, "track", "tracks"),
            g.tracks,
            { genre: g.name },
            false
          );
        });
        groupStatus(Math.min(groups.length, MAX_GROUP_ROWS), groups.length, "genres");
        return;
      }
      if (kind === "playlists") {
        if (!drill.length && !query.trim() && !filterPl) renderFeatured(rows);
        groups = playlists(rows);
        groups.slice(0, MAX_GROUP_ROWS).forEach(function (g) {
          var feat = isFeaturedFacet(featured, g.name);
          renderGroupRow(
            g.name,
            plural(g.tracks.length, "track", "tracks"),
            g.tracks,
            { playlist: g.name },
            false,
            feat ? { tag: "Featured" } : { pin: g.name }
          );
        });
        groupStatus(Math.min(groups.length, MAX_GROUP_ROWS), groups.length, "playlists");
        return;
      }
      renderTracks(rows);
    }

    function renderDetail() {
      if (!selected) {
        detailEl.hidden = true;
        return;
      }
      detailEl.hidden = false;
      var gs = (selected.genres || []).filter(function (g) {
        return str(g).trim();
      });
      detailEl.innerHTML =
        "<strong>" +
        esc(trackLabel(selected)) +
        "</strong><br>" +
        esc(trackSub(selected)) +
        "<br>" +
        "id: " +
        esc(selected.id || "") +
        (selected.album_artist ? "<br>album artist: " + esc(selected.album_artist) : "") +
        (gs.length ? "<br>genres: " + esc(gs.join(" · ")) : "") +
        (selected.youtube_id ? "<br>youtube: " + esc(selected.youtube_id) : "") +
        (selected.url ? "<br>url: " + esc(selected.url) : "") +
        (selected.playlists && selected.playlists.length
          ? "<br>playlists: " + esc(selected.playlists.join(" · "))
          : "");
    }

    function fillFacets() {
      facetEl.innerHTML = '<option value="">All playlists</option>';
      facets.slice(0, 80).forEach(function (f) {
        var opt = document.createElement("option");
        opt.value = f.name;
        opt.textContent = f.name + " (" + f.count + ")";
        facetEl.appendChild(opt);
      });
    }

    el.querySelector('[data-act="close"]').onclick = function () {
      if (typeof opts.onClose === "function") opts.onClose();
    };
    el.querySelector('[data-act="reset"]').onclick = function () {
      if (typeof opts.onResetLobby === "function") opts.onResetLobby();
    };
    el.querySelector('[data-act="clear-queue"]').onclick = function () {
      queue = [];
      index = 0;
      emitQueue();
      renderQueue();
    };
    backEl.onclick = function () {
      goUp(1);
    };
    el.addEventListener("keydown", function (ev) {
      if (ev.key !== "Escape" || !drill.length) return;
      ev.preventDefault();
      ev.stopPropagation();
      goUp(1);
    });
    searchEl.oninput = function () {
      query = searchEl.value || "";
      renderBrowser();
    };
    modeEl.onchange = function () {
      filterMode = modeEl.value || "songs";
      drill = [];
      renderBrowser();
    };
    facetEl.onchange = function () {
      filterPl = facetEl.value || "";
      if (filterMode === "playlists") {
        filterMode = "songs";
        modeEl.value = "songs";
        drill = [];
      }
      renderBrowser();
    };

    renderQueue();
    Promise.all([loadCatalog(catalogUrl), loadFacets(facetsUrl), loadFeatured(featuredUrl)]).then(
      function (pair) {
        if (destroyed) return;
        allTracks = pair[0].tracks || [];
        facets = pair[1] || [];
        featured = pair[2] || [];
        loaded = true;
        fillFacets();
        renderBrowser();
      },
      function (err) {
        if (destroyed) return;
        statusEl.textContent = "Couldn't load catalog";
        console.warn("[ct-music] catalog", err);
      }
    );

    return {
      destroy: function () {
        destroyed = true;
        if (scheduleTimer) clearInterval(scheduleTimer);
        el.textContent = "";
      },
      setQueue: function (q, idx) {
        queue = Array.isArray(q) ? q.slice() : [];
        index = idx | 0;
        renderQueue();
      },
      setIndex: function (idx) {
        index = idx | 0;
        renderQueue();
      },
      render: function () {
        renderQueue();
        renderBrowser();
      },
    };
  }

  var api = {
    mount: mount,
    loadCatalog: loadCatalog,
    browse: browse,
    featured: featuredApi,
    parseSchedule: parseSchedule,
    liveSlot: liveSlot,
  };
  root.ClevertreeMusicLibrary = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);

/**
 * Clevertree Music library sheet — current queue + catalog browser.
 * Host (ct-music) owns playback and localStorage; this module is chrome only.
 *
 * ClevertreeMusicLibrary.mount(el, opts) → { destroy, render, setQueue, setIndex }
 * opts: {
 *   queue, index,
 *   catalogUrl, facetsUrl,
 *   savedPlaylists: [{id,name,tracks:[]}],
 *   onQueueChange(queue, index),
 *   onPlaylistsChange(list),
 *   onPlayTrack(track, index),
 *   onClose(),
 *   onResetLobby()
 * }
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
    ".ct-music-list{list-style:none;margin:0;padding:0;overflow:auto;flex:1}" +
    ".ct-music-list li{display:flex;align-items:flex-start;gap:6px;padding:6px 8px;border-bottom:1px solid color-mix(in srgb,currentColor 8%,transparent);cursor:pointer}" +
    ".ct-music-list li:hover{background:color-mix(in srgb,currentColor 7%,transparent)}" +
    ".ct-music-list li.is-active{background:color-mix(in srgb,#39855e 22%,transparent)}" +
    ".ct-music-list li.is-unavailable{opacity:0.55}" +
    ".ct-music-list .ct-music-meta{flex:1;min-width:0}" +
    ".ct-music-list .ct-music-title{display:block;font-size:0.9rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}" +
    ".ct-music-list .ct-music-sub{display:block;font-size:0.75rem;opacity:0.75;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}" +
    ".ct-music-list .ct-music-acts{display:flex;gap:4px;flex-shrink:0}" +
    ".ct-music-list .ct-music-acts button{appearance:none;border:0;background:color-mix(in srgb,currentColor 10%,transparent);color:inherit;border-radius:4px;padding:2px 6px;font-size:0.75rem;cursor:pointer}" +
    ".ct-music-status{padding:6px 10px;font-size:0.8rem;opacity:0.8}" +
    ".ct-music-detail{padding:8px 10px;font-size:0.8rem;border-top:1px solid color-mix(in srgb,currentColor 12%,transparent);max-height:120px;overflow:auto}" +
    ".ct-music-cover{width:48px;height:48px;border-radius:4px;background:color-mix(in srgb,currentColor 12%,transparent);flex-shrink:0}";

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

  function norm(s) {
    return String(s || "")
      .toLowerCase()
      .trim();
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
    var allTracks = [];
    var facets = [];
    var filterPl = "";
    var filterMode = "songs"; // songs | albums | playlists
    var query = "";
    var selected = null;
    var destroyed = false;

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
      '<ul class="ct-music-list" data-role="queue-list"></ul>' +
      "</section>" +
      '<section class="ct-music-pane" data-pane="browser">' +
      "<h4>Browser</h4>" +
      '<div class="ct-music-pane-tools">' +
      '<input type="search" data-role="search" placeholder="Search title, artist, album…" autocomplete="off">' +
      '<select data-role="mode">' +
      '<option value="songs">Songs</option>' +
      '<option value="albums">Albums</option>' +
      '<option value="playlists">Playlists</option>' +
      "</select>" +
      '<select data-role="facet"><option value="">All playlists</option></select>' +
      "</div>" +
      '<ul class="ct-music-list" data-role="browser-list"></ul>' +
      '<div class="ct-music-status" data-role="status">Loading catalog…</div>' +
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

    function emitQueue() {
      if (typeof opts.onQueueChange === "function") opts.onQueueChange(queue.slice(), index);
    }

    function emitPlaylists() {
      if (typeof opts.onPlaylistsChange === "function") opts.onPlaylistsChange(saved.slice());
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

    function filteredTracks() {
      var q = norm(query);
      return allTracks.filter(function (t) {
        if (filterPl) {
          var pls = t.playlists || [];
          var hit = false;
          for (var i = 0; i < pls.length; i++) {
            if (pls[i] === filterPl) {
              hit = true;
              break;
            }
          }
          if (!hit) return false;
        }
        if (!q) return true;
        return (
          norm(t.title).indexOf(q) >= 0 ||
          norm(t.artist).indexOf(q) >= 0 ||
          norm(t.album).indexOf(q) >= 0 ||
          norm((t.playlists || []).join(" ")).indexOf(q) >= 0
        );
      });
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

    function renderBrowser() {
      browserList.textContent = "";
      var rows = filteredTracks();
      if (filterMode === "albums") {
        var albums = {};
        rows.forEach(function (t) {
          var key = (t.album || "(No album)") + "\0" + (t.artist || "");
          if (!albums[key]) albums[key] = { album: t.album || "(No album)", artist: t.artist || "", tracks: [] };
          albums[key].tracks.push(t);
        });
        Object.keys(albums)
          .sort()
          .slice(0, 200)
          .forEach(function (key) {
            var a = albums[key];
            var li = document.createElement("li");
            li.innerHTML =
              '<span class="ct-music-cover" aria-hidden="true"></span>' +
              '<span class="ct-music-meta"><span class="ct-music-title">' +
              esc(a.album) +
              '</span><span class="ct-music-sub">' +
              esc(a.artist + " · " + a.tracks.length + " tracks") +
              "</span></span>" +
              '<span class="ct-music-acts"><button type="button" data-a="add">Add all</button></span>';
            li.querySelector("button").onclick = function (ev) {
              ev.stopPropagation();
              a.tracks.forEach(function (t) {
                addTrack(t, false);
              });
            };
            browserList.appendChild(li);
          });
        statusEl.textContent = Object.keys(albums).length + " albums";
        return;
      }
      if (filterMode === "playlists") {
        (facets.length ? facets : []).forEach(function (f) {
          var li = document.createElement("li");
          li.innerHTML =
            '<span class="ct-music-meta"><span class="ct-music-title">' +
            esc(f.name) +
            '</span><span class="ct-music-sub">' +
            esc(String(f.count) + " tracks") +
            "</span></span>" +
            '<span class="ct-music-acts"><button type="button" data-a="open">Open</button></span>';
          li.querySelector("button").onclick = function (ev) {
            ev.stopPropagation();
            filterPl = f.name;
            filterMode = "songs";
            modeEl.value = "songs";
            facetEl.value = f.name;
            renderBrowser();
          };
          browserList.appendChild(li);
        });
        statusEl.textContent = facets.length + " playlists";
        return;
      }
      var slice = rows.slice(0, 250);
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
          '<button type="button" data-a="add">Add</button>' +
          '<button type="button" data-a="play">Play</button>' +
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

    function renderDetail() {
      if (!selected) {
        detailEl.hidden = true;
        return;
      }
      detailEl.hidden = false;
      detailEl.innerHTML =
        "<strong>" +
        esc(trackLabel(selected)) +
        "</strong><br>" +
        esc(trackSub(selected)) +
        "<br>" +
        "id: " +
        esc(selected.id || "") +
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
    searchEl.oninput = function () {
      query = searchEl.value || "";
      renderBrowser();
    };
    modeEl.onchange = function () {
      filterMode = modeEl.value || "songs";
      renderBrowser();
    };
    facetEl.onchange = function () {
      filterPl = facetEl.value || "";
      filterMode = "songs";
      modeEl.value = "songs";
      renderBrowser();
    };

    renderQueue();
    Promise.all([loadCatalog(catalogUrl), loadFacets(facetsUrl)]).then(
      function (pair) {
        if (destroyed) return;
        allTracks = pair[0].tracks || [];
        facets = pair[1] || [];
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

  root.ClevertreeMusicLibrary = { mount: mount, loadCatalog: loadCatalog };
})(typeof window !== "undefined" ? window : globalThis);

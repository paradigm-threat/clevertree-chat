/**
 * Clevertree geo: place.v1 helpers, KML/GeoJSON, Open-Meteo forecast/geocode,
 * RainViewer radar metadata, plus web custom elements <ct-map> and <ct-weather>.
 *
 * Load after Leaflet (CDN) for map tiles when available; degrades gracefully.
 */
(function (root, factory) {
  var api = factory(root);
  root.ClevertreeGeo = api;
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  }
})(typeof globalThis !== "undefined" ? globalThis : typeof self !== "undefined" ? self : this, function (root) {
  "use strict";

  var WEATHER_PREFS_KEY = "clevertree.weather.v1";
  /** Default forecast/radar poll interval (seconds). `refresh="0"` disables. */
  var WEATHER_REFRESH_DEFAULT_SEC = 900;
  var WMO = {
    0: "clear",
    1: "clear",
    2: "partly_cloudy",
    3: "cloudy",
    45: "fog",
    48: "fog",
    51: "drizzle",
    61: "rain",
    63: "rain",
    65: "rain",
    71: "snow",
    73: "snow",
    75: "snow",
    80: "rain",
    95: "storm",
  };
  var ICON = {
    clear: "☀",
    partly_cloudy: "⛅",
    cloudy: "☁",
    fog: "fog",
    drizzle: "🌦",
    rain: "🌧",
    snow: "❄",
    storm: "⛈",
  };

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function num(v) {
    var n = Number(v);
    return isFinite(n) ? n : null;
  }

  function normalizePlace(raw) {
    if (!raw || typeof raw !== "object") return null;
    var lat = num(raw.lat != null ? raw.lat : raw.latitude);
    var lon = num(raw.lon != null ? raw.lon : raw.longitude != null ? raw.longitude : raw.lng);
    if (lat == null || lon == null) return null;
    if (lat < -90 || lat > 90 || lon < -180 || lon > 180) return null;
    return {
      id: raw.id != null ? String(raw.id) : "",
      label: String(raw.label || raw.name || raw.title || "").trim(),
      lat: lat,
      lon: lon,
      href: raw.href ? String(raw.href) : "",
    };
  }

  function parseKmlCoordinates(text) {
    var parts = String(text || "")
      .trim()
      .split(/[\s,]+/)
      .filter(Boolean);
    if (parts.length < 2) return null;
    var lon = num(parts[0]);
    var lat = num(parts[1]);
    if (lat == null || lon == null) return null;
    return { lat: lat, lon: lon };
  }

  /** Parse KML string → place.v1[]. */
  function parseKml(xmlText) {
    var out = [];
    var text = String(xmlText || "");
    var re =
      /<Placemark\b[\s\S]*?<\/Placemark>/gi;
    var m;
    while ((m = re.exec(text))) {
      var block = m[0];
      var nameM = block.match(/<name\b[^>]*>([\s\S]*?)<\/name>/i);
      var coordM = block.match(/<coordinates\b[^>]*>([\s\S]*?)<\/coordinates>/i);
      if (!coordM) continue;
      var xy = parseKmlCoordinates(coordM[1]);
      if (!xy) continue;
      var label = nameM
        ? String(nameM[1])
            .replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, "$1")
            .replace(/<[^>]+>/g, "")
            .trim()
        : "";
      var p = normalizePlace({
        label: label,
        lat: xy.lat,
        lon: xy.lon,
      });
      if (p) out.push(p);
    }
    return out;
  }

  function parseGeoJson(obj) {
    var out = [];
    var data = typeof obj === "string" ? JSON.parse(obj) : obj;
    if (!data) return out;
    var features = data.type === "FeatureCollection" ? data.features || [] : data.type === "Feature" ? [data] : [];
    for (var i = 0; i < features.length; i++) {
      var f = features[i] || {};
      var g = f.geometry || {};
      if (g.type !== "Point" || !Array.isArray(g.coordinates)) continue;
      var props = f.properties || {};
      var p = normalizePlace({
        id: f.id,
        label: props.label || props.name || props.title,
        lon: g.coordinates[0],
        lat: g.coordinates[1],
        href: props.href || props.url,
      });
      if (p) out.push(p);
    }
    return out;
  }

  function readWeatherPrefs() {
    try {
      var raw = localStorage.getItem(WEATHER_PREFS_KEY);
      if (!raw) return null;
      var o = JSON.parse(raw);
      return o && typeof o === "object" ? o : null;
    } catch (e) {
      return null;
    }
  }

  function writeWeatherPrefs(prefs) {
    try {
      localStorage.setItem(WEATHER_PREFS_KEY, JSON.stringify(prefs || {}));
    } catch (e) {}
  }

  function wmoCode(code) {
    var c = Number(code);
    if (WMO[c]) return WMO[c];
    if (c >= 50 && c < 70) return "rain";
    if (c >= 70 && c < 80) return "snow";
    if (c >= 80) return "storm";
    return "cloudy";
  }

  function iconFor(code) {
    return ICON[code] || ICON.cloudy;
  }

  function geocodeOpenMeteo(query, lang) {
    var q = String(query || "").trim();
    if (!q) return Promise.resolve([]);
    var url =
      "https://geocoding-api.open-meteo.com/v1/search?name=" +
      encodeURIComponent(q) +
      "&count=6&language=" +
      encodeURIComponent(lang || "en") +
      "&format=json";
    return fetch(url, { credentials: "omit" })
      .then(function (r) {
        return r.ok ? r.json() : null;
      })
      .then(function (data) {
        var rows = (data && data.results) || [];
        var out = [];
        for (var i = 0; i < rows.length; i++) {
          var row = rows[i];
          var p = normalizePlace({
            label: [row.name, row.admin1, row.country]
              .filter(Boolean)
              .join(", "),
            lat: row.latitude,
            lon: row.longitude,
            id: String(row.id || ""),
          });
          if (p) out.push(p);
        }
        return out;
      })
      .catch(function () {
        return [];
      });
  }

  function hostWeatherUrl(lat, lon, units) {
    try {
      var base =
        (root.ClevertreeRoomApiBase && String(root.ClevertreeRoomApiBase)) ||
        (root.location && /clevertree\.chat|localhost|127\.0\.0\.1/.test(root.location.host)
          ? root.location.origin
          : "");
      if (!base && root.location) {
        /* room embeds often set data-api on shell; try relative */
        base = "";
      }
      if (!base) return "";
      return (
        String(base).replace(/\/$/, "") +
        "/api/weather?lat=" +
        encodeURIComponent(lat) +
        "&lon=" +
        encodeURIComponent(lon) +
        "&units=" +
        encodeURIComponent(units || "metric")
      );
    } catch (e) {
      return "";
    }
  }

  function fetchOpenMeteoForecast(lat, lon, units) {
    var metric = String(units || "metric") !== "us";
    var unitKey = metric ? "metric" : "us";
    var proxy = hostWeatherUrl(lat, lon, unitKey);
    var tryProxy = proxy
      ? fetch(proxy, { credentials: "omit" }).then(function (r) {
          if (!r.ok) throw new Error("proxy");
          return r.json().then(function (body) {
            if (body && body.error) throw new Error("proxy");
            return body;
          });
        })
      : Promise.reject(new Error("no-proxy"));

    var tempUnit = metric ? "celsius" : "fahrenheit";
    var url =
      "https://api.open-meteo.com/v1/forecast?latitude=" +
      encodeURIComponent(lat) +
      "&longitude=" +
      encodeURIComponent(lon) +
      "&current=temperature_2m,weather_code" +
      "&daily=weather_code,temperature_2m_max,temperature_2m_min&forecast_days=7" +
      "&temperature_unit=" +
      tempUnit +
      "&timezone=auto";

    return tryProxy.catch(function () {
      return fetch(url, { credentials: "omit" }).then(function (r) {
        if (!r.ok) throw new Error("forecast " + r.status);
        return r.json();
      }).then(function (data) {
        var daily = [];
        var times = (data.daily && data.daily.time) || [];
        for (var i = 0; i < times.length; i++) {
          daily.push({
            date: times[i],
            high: data.daily.temperature_2m_max[i],
            low: data.daily.temperature_2m_min[i],
            code: wmoCode(data.daily.weather_code[i]),
          });
        }
        var curCode = wmoCode(data.current && data.current.weather_code);
        return {
          placeLabel: "",
          lat: Number(lat),
          lon: Number(lon),
          units: unitKey,
          current: {
            temp: data.current && data.current.temperature_2m,
            code: curCode,
            summary: curCode.replace(/_/g, " "),
          },
          daily: daily,
          hourly: null,
          attribution: "Open-Meteo",
          fetchedAt: new Date().toISOString(),
        };
      });
    });
  }

  function fetchRainViewerMeta() {
    return fetch("https://api.rainviewer.com/public/weather-maps.json", {
      credentials: "omit",
    })
      .then(function (r) {
        return r.ok ? r.json() : null;
      })
      .catch(function () {
        return null;
      });
  }

  function rainViewerTileUrl(meta, framePath, z, x, y) {
    if (!meta || !framePath) return "";
    return (
      String(meta.host || "").replace(/\/$/, "") +
      framePath +
      "/256/" +
      z +
      "/" +
      x +
      "/" +
      y +
      "/2/1_1.png"
    );
  }

  function loadLeaflet(cb) {
    if (root.L) {
      cb(null, root.L);
      return;
    }
    if (typeof document === "undefined") {
      cb(new Error("no document"));
      return;
    }
    if (!document.querySelector('link[data-ct-leaflet]')) {
      var link = document.createElement("link");
      link.rel = "stylesheet";
      link.href = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.css";
      link.setAttribute("data-ct-leaflet", "1");
      document.head.appendChild(link);
    }
    var existing = document.querySelector("script[data-ct-leaflet]");
    if (existing) {
      existing.addEventListener("load", function () {
        cb(null, root.L);
      });
      return;
    }
    var s = document.createElement("script");
    s.src = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js";
    s.setAttribute("data-ct-leaflet", "1");
    s.onload = function () {
      cb(null, root.L);
    };
    s.onerror = function () {
      cb(new Error("leaflet failed"));
    };
    document.head.appendChild(s);
  }

  function uiLang() {
    try {
      var api = root.ClevertreeI18n;
      if (api && api.lang) return String(api.lang).slice(0, 2);
    } catch (e) {}
    try {
      return (document.documentElement.lang || "en").slice(0, 2);
    } catch (e2) {
      return "en";
    }
  }

  function isRtl() {
    return uiLang() === "he";
  }

  /* -------------------- <ct-map> -------------------- */

  function defineMap() {
    if (typeof customElements === "undefined") return;
    if (customElements.get("ct-map")) return;

    class CtMap extends HTMLElement {
      connectedCallback() {
        if (this._ready) return;
        this._ready = true;
        this._pins = [];
        this._map = null;
        this._fsMap = null;
        this.classList.add("ct-map");
        this.setAttribute("dir", isRtl() ? "rtl" : "ltr");
        this.renderShell();
        this.loadPins().then(
          function () {
            this.mountPreview();
          }.bind(this)
        );
      }

      disconnectedCallback() {
        try {
          if (this._map) this._map.remove();
        } catch (e) {}
        this._map = null;
      }

      sizeClass() {
        var s = (this.getAttribute("size") || "m").toLowerCase();
        if (s === "s" || s === "small") return "ct-map-size-s";
        if (s === "full" || s === "l" || s === "large") return "ct-map-size-full";
        return "ct-map-size-m";
      }

      renderShell() {
        this.innerHTML =
          '<button type="button" class="ct-map-preview ' +
          this.sizeClass() +
          '" data-role="ct-map-open" aria-label="Open map">' +
          '<div class="ct-map-canvas" data-role="ct-map-canvas"></div>' +
          '<span class="ct-map-hint">Open map</span></button>';
        var btn = this.querySelector('[data-role="ct-map-open"]');
        if (btn) {
          btn.addEventListener(
            "click",
            function (ev) {
              ev.preventDefault();
              this.openFullscreen();
            }.bind(this)
          );
        }
      }

      attrPin() {
        var lat = num(this.getAttribute("lat"));
        var lon = num(this.getAttribute("lon"));
        if (lat == null || lon == null) return null;
        return normalizePlace({
          lat: lat,
          lon: lon,
          label: this.getAttribute("label") || this.getAttribute("title") || "",
        });
      }

      loadPins() {
        var self = this;
        var pins = [];
        var one = this.attrPin();
        if (one) pins.push(one);
        var src = (this.getAttribute("src") || "").trim();
        if (!src) {
          this._pins = pins;
          return Promise.resolve(pins);
        }
        var url = src;
        try {
          url = new URL(src, (root.location && root.location.href) || undefined).toString();
        } catch (e) {}
        return fetch(url, { credentials: "omit" })
          .then(function (r) {
            if (!r.ok) throw new Error("src");
            var ct = String(r.headers.get("content-type") || "");
            return r.text().then(function (text) {
              if (/json/i.test(ct) || /\.json(\?|$)/i.test(url)) {
                return parseGeoJson(text);
              }
              return parseKml(text);
            });
          })
          .then(function (more) {
            self._pins = pins.concat(more || []);
            return self._pins;
          })
          .catch(function () {
            self._pins = pins;
            return pins;
          });
      }

      mountPreview() {
        var el = this.querySelector('[data-role="ct-map-canvas"]');
        if (!el) return;
        var pins = this._pins || [];
        loadLeaflet(
          function (err, L) {
            if (err || !L) {
              el.textContent =
                pins.length
                  ? pins
                      .map(function (p) {
                        return p.label || p.lat + "," + p.lon;
                      })
                      .join(" · ")
                  : "Map";
              return;
            }
            if (this._map) {
              try {
                this._map.remove();
              } catch (e) {}
            }
            var map = L.map(el, {
              zoomControl: false,
              attributionControl: true,
              dragging: false,
              scrollWheelZoom: false,
              doubleClickZoom: false,
            });
            L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
              attribution: "&copy; OpenStreetMap",
              maxZoom: 19,
            }).addTo(map);
            var bounds = [];
            for (var i = 0; i < pins.length; i++) {
              var p = pins[i];
              L.marker([p.lat, p.lon]).addTo(map).bindPopup(esc(p.label || ""));
              bounds.push([p.lat, p.lon]);
            }
            if (bounds.length === 1) map.setView(bounds[0], 11);
            else if (bounds.length > 1) map.fitBounds(bounds, { padding: [12, 12] });
            else map.setView([32.08, 34.78], 7);
            this._map = map;
            setTimeout(function () {
              try {
                map.invalidateSize();
              } catch (e2) {}
            }, 50);
          }.bind(this)
        );
      }

      openFullscreen() {
        var searchOn = this.getAttribute("search") !== "0";
        var overlay = document.createElement("div");
        overlay.className = "ct-map-fs";
        overlay.setAttribute("dir", isRtl() ? "rtl" : "ltr");
        overlay.innerHTML =
          '<div class="ct-map-fs-chrome">' +
          '<button type="button" class="ct-map-fs-close" data-role="ct-map-close" aria-label="Close">×</button>' +
          (searchOn
            ? '<form class="ct-map-fs-search" data-role="ct-map-search"><input type="search" name="q" placeholder="Search…" autocomplete="off" /><button type="submit">Go</button></form>'
            : "") +
          "</div>" +
          '<div class="ct-map-fs-canvas" data-role="ct-map-fs-canvas"></div>' +
          '<p class="ct-map-fs-attr">© OpenStreetMap</p>';
        document.body.appendChild(overlay);
        var close = function () {
          try {
            if (this._fsMap) this._fsMap.remove();
          } catch (e) {}
          this._fsMap = null;
          if (overlay.parentNode) overlay.parentNode.removeChild(overlay);
        }.bind(this);
        overlay.querySelector('[data-role="ct-map-close"]').onclick = close;
        overlay.addEventListener("keydown", function (ev) {
          if (ev.key === "Escape") close();
        });

        var pins = this._pins || [];
        loadLeaflet(
          function (err, L) {
            var canvas = overlay.querySelector('[data-role="ct-map-fs-canvas"]');
            if (err || !L || !canvas) return;
            var map = L.map(canvas, { attributionControl: true });
            L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
              attribution: "&copy; OpenStreetMap",
              maxZoom: 19,
            }).addTo(map);
            var bounds = [];
            for (var i = 0; i < pins.length; i++) {
              var p = pins[i];
              L.marker([p.lat, p.lon]).addTo(map).bindPopup(esc(p.label || ""));
              bounds.push([p.lat, p.lon]);
            }
            if (bounds.length === 1) map.setView(bounds[0], 12);
            else if (bounds.length > 1) map.fitBounds(bounds, { padding: [24, 24] });
            else map.setView([32.08, 34.78], 7);
            this._fsMap = map;
            setTimeout(function () {
              map.invalidateSize();
            }, 80);

            var form = overlay.querySelector('[data-role="ct-map-search"]');
            if (form) {
              form.addEventListener("submit", function (ev) {
                ev.preventDefault();
                var q = (form.q && form.q.value) || "";
                geocodeOpenMeteo(q, uiLang()).then(function (hits) {
                  if (!hits.length) return;
                  var hit = hits[0];
                  L.marker([hit.lat, hit.lon])
                    .addTo(map)
                    .bindPopup(esc(hit.label))
                    .openPopup();
                  map.setView([hit.lat, hit.lon], 13);
                });
              });
            }
          }.bind(this)
        );
      }
    }

    customElements.define("ct-map", CtMap);
  }

  /* -------------------- <ct-weather> -------------------- */

  function defineWeather() {
    if (typeof customElements === "undefined") return;
    if (customElements.get("ct-weather")) return;

    class CtWeather extends HTMLElement {
      connectedCallback() {
        if (this._ready) return;
        this._ready = true;
        this.classList.add("ct-weather");
        this.setAttribute("dir", isRtl() ? "rtl" : "ltr");
        this._forecast = null;
        this._radarMeta = null;
        this._refreshTimer = null;
        this._onVis = null;
        this.boot();
      }

      disconnectedCallback() {
        this.stopRefresh();
      }

      /** Refresh interval in seconds; default 900 (15m); 0 = off. */
      refreshSec() {
        var raw = this.getAttribute("refresh");
        if (raw == null || raw === "") return WEATHER_REFRESH_DEFAULT_SEC;
        var n = Number(raw);
        if (!isFinite(n) || n < 0) return WEATHER_REFRESH_DEFAULT_SEC;
        return Math.floor(n);
      }

      stopRefresh() {
        if (this._refreshTimer) {
          clearInterval(this._refreshTimer);
          this._refreshTimer = null;
        }
        if (this._onVis && typeof document !== "undefined") {
          document.removeEventListener("visibilitychange", this._onVis);
          this._onVis = null;
        }
      }

      startRefresh() {
        this.stopRefresh();
        var sec = this.refreshSec();
        if (sec <= 0 || !this._place) return;
        var self = this;
        var tick = function () {
          if (typeof document !== "undefined" && document.hidden) return;
          self.refreshData(true);
        };
        this._refreshTimer = setInterval(tick, sec * 1000);
        this._onVis = function () {
          if (!document.hidden) self.refreshData(true);
        };
        document.addEventListener("visibilitychange", this._onVis);
      }

      /** Re-fetch forecast (and radar tiles if that view is active). Quiet = no loading flash. */
      refreshData(quiet) {
        var place = this._place;
        if (!place || place.lat == null || place.lon == null) return;
        var self = this;
        if (!quiet) {
          this.innerHTML = '<div class="ct-weather-loading">Loading…</div>';
        }
        fetchOpenMeteoForecast(place.lat, place.lon, this.units())
          .then(function (fc) {
            fc.placeLabel = place.label || fc.placeLabel;
            self._forecast = fc;
            self.renderMain();
          })
          .catch(function () {
            if (!quiet) {
              self.innerHTML =
                '<div class="ct-weather-err">Could not load forecast.</div>';
            }
          });
      }

      fixedPlace() {
        var lat = num(this.getAttribute("lat"));
        var lon = num(this.getAttribute("lon"));
        var place = (this.getAttribute("place") || "").trim();
        if (lat != null && lon != null) {
          return normalizePlace({
            lat: lat,
            lon: lon,
            label: this.getAttribute("label") || place,
          });
        }
        return place ? { placeQuery: place } : null;
      }

      viewMode() {
        var v = (this.getAttribute("view") || "week").toLowerCase();
        return v === "radar" ? "radar" : "week";
      }

      units() {
        return (this.getAttribute("units") || "metric").toLowerCase() === "us"
          ? "us"
          : "metric";
      }

      boot() {
        var fixed = this.fixedPlace();
        var prefs = readWeatherPrefs();
        if (fixed && fixed.lat != null) {
          this.resolveAndShow(fixed, true);
          return;
        }
        if (fixed && fixed.placeQuery) {
          var self = this;
          geocodeOpenMeteo(fixed.placeQuery, uiLang()).then(function (hits) {
            if (hits[0]) self.resolveAndShow(hits[0], true);
            else self.renderEnable("Could not find that place.");
          });
          return;
        }
        if (prefs && prefs.lat != null && prefs.lon != null) {
          this.resolveAndShow(
            normalizePlace(prefs) || {
              lat: prefs.lat,
              lon: prefs.lon,
              label: prefs.place || "",
            },
            false
          );
          return;
        }
        this.renderEnable("");
      }

      renderEnable(err) {
        this.innerHTML =
          '<div class="ct-weather-enable">' +
          "<p>Enable weather — enter a location</p>" +
          (err ? '<p class="ct-weather-err">' + esc(err) + "</p>" : "") +
          '<form data-role="ct-wx-form">' +
          '<input type="search" name="place" placeholder="City…" required />' +
          '<button type="submit">Save</button>' +
          '<button type="button" data-role="ct-wx-geo">Use my location</button>' +
          "</form></div>";
        var form = this.querySelector('[data-role="ct-wx-form"]');
        var self = this;
        form.addEventListener("submit", function (ev) {
          ev.preventDefault();
          var q = form.place.value;
          geocodeOpenMeteo(q, uiLang()).then(function (hits) {
            if (!hits[0]) {
              self.renderEnable("No matches.");
              return;
            }
            writeWeatherPrefs({
              place: hits[0].label,
              lat: hits[0].lat,
              lon: hits[0].lon,
              units: self.units(),
              provider: "open-meteo",
              view: self.viewMode(),
            });
            self.resolveAndShow(hits[0], false);
          });
        });
        var geoBtn = this.querySelector('[data-role="ct-wx-geo"]');
        if (geoBtn) {
          geoBtn.onclick = function () {
            if (!navigator.geolocation) {
              self.renderEnable("Geolocation unavailable.");
              return;
            }
            navigator.geolocation.getCurrentPosition(
              function (pos) {
                var p = normalizePlace({
                  lat: pos.coords.latitude,
                  lon: pos.coords.longitude,
                  label: "Current location",
                });
                writeWeatherPrefs({
                  place: p.label,
                  lat: p.lat,
                  lon: p.lon,
                  units: self.units(),
                  provider: "open-meteo",
                  view: self.viewMode(),
                });
                self.resolveAndShow(p, false);
              },
              function () {
                self.renderEnable("Could not get location.");
              }
            );
          };
        }
      }

      resolveAndShow(place, locked) {
        this._place = place;
        this._locked = !!locked;
        this.refreshData(false);
        this.startRefresh();
      }

      renderMain() {
        var view = this.viewMode();
        if (view === "radar") this.renderRadar();
        else this.renderWeek();
      }

      renderWeek() {
        var fc = this._forecast;
        if (!fc) return;
        var days = fc.daily || [];
        var html =
          '<div class="ct-weather-week" data-role="ct-wx-root">' +
          '<header class="ct-weather-head"><strong>' +
          esc(fc.placeLabel || "Weather") +
          "</strong>" +
          '<button type="button" data-role="ct-wx-fs" aria-label="Fullscreen">⛶</button>' +
          (this.viewMode() !== "radar"
            ? '<button type="button" data-role="ct-wx-radar">Radar</button>'
            : "") +
          '</header><div class="ct-weather-days">';
        for (var i = 0; i < days.length; i++) {
          var d = days[i];
          var dow = "";
          try {
            dow = new Date(d.date + "T12:00:00").toLocaleDateString(uiLang(), {
              weekday: "short",
            });
          } catch (e) {
            dow = d.date;
          }
          html +=
            '<div class="ct-weather-day"><span class="ct-weather-dow">' +
            esc(dow) +
            '</span><span class="ct-weather-ico" aria-hidden="true">' +
            iconFor(d.code) +
            '</span><span class="ct-weather-hi">' +
            Math.round(d.high) +
            '°</span><span class="ct-weather-lo">' +
            Math.round(d.low) +
            "°</span></div>";
        }
        html +=
          '</div><p class="ct-weather-attr">' +
          esc(fc.attribution || "") +
          "</p></div>";
        this.innerHTML = html;
        this.bindChrome();
      }

      renderRadar() {
        var fc = this._forecast;
        var place = this._place;
        var self = this;
        this.innerHTML =
          '<div class="ct-weather-radar" data-role="ct-wx-root">' +
          '<header class="ct-weather-head"><strong>' +
          esc((fc && fc.placeLabel) || place.label || "Radar") +
          '</strong><button type="button" data-role="ct-wx-week">Week</button>' +
          '<button type="button" data-role="ct-wx-fs" aria-label="Fullscreen">⛶</button></header>' +
          '<div class="ct-weather-radar-canvas" data-role="ct-wx-radar-canvas"></div>' +
          '<p class="ct-weather-attr">Weather data by <a href="https://www.rainviewer.com/" rel="noopener" target="_blank">RainViewer</a></p></div>';
        this.bindChrome();
        this.mountRadar(
          this.querySelector('[data-role="ct-wx-radar-canvas"]'),
          false
        );
      }

      bindChrome() {
        var self = this;
        var fs = this.querySelector('[data-role="ct-wx-fs"]');
        if (fs)
          fs.onclick = function () {
            self.openFullscreen();
          };
        var rad = this.querySelector('[data-role="ct-wx-radar"]');
        if (rad)
          rad.onclick = function () {
            self.setAttribute("view", "radar");
            self.renderRadar();
          };
        var week = this.querySelector('[data-role="ct-wx-week"]');
        if (week)
          week.onclick = function () {
            self.setAttribute("view", "week");
            self.renderWeek();
          };
      }

      mountRadar(canvas, interactive) {
        if (!canvas || !this._place) return;
        var place = this._place;
        var self = this;
        Promise.all([fetchRainViewerMeta(), new Promise(function (res) {
          loadLeaflet(function (err, L) {
            res({ err: err, L: L });
          });
        })]).then(function (pair) {
          var meta = pair[0];
          var Lpack = pair[1];
          if (Lpack.err || !Lpack.L) {
            canvas.textContent = "Map unavailable";
            return;
          }
          var L = Lpack.L;
          var map = L.map(canvas, {
            zoomControl: !!interactive,
            dragging: !!interactive,
            scrollWheelZoom: !!interactive,
          }).setView([place.lat, place.lon], interactive ? 7 : 6);
          L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
            attribution: "&copy; OSM",
            maxZoom: 19,
          }).addTo(map);
          L.marker([place.lat, place.lon]).addTo(map);
          var frames =
            (meta && meta.radar && (meta.radar.past || meta.radar.nowcast)) ||
            [];
          var last = frames.length ? frames[frames.length - 1] : null;
          if (last && last.path) {
            L.tileLayer(
              String(meta.host).replace(/\/$/, "") +
                last.path +
                "/256/{z}/{x}/{y}/2/1_1.png",
              { opacity: 0.65, maxZoom: 7 }
            ).addTo(map);
          }
          self._radarMeta = meta;
          setTimeout(function () {
            try {
              map.invalidateSize();
            } catch (e) {}
          }, 80);
          return map;
        });
      }

      openFullscreen() {
        var fc = this._forecast;
        var place = this._place;
        if (!place) return;
        var overlay = document.createElement("div");
        overlay.className = "ct-weather-fs";
        overlay.setAttribute("dir", isRtl() ? "rtl" : "ltr");
        var cur = (fc && fc.current) || {};
        overlay.innerHTML =
          '<div class="ct-weather-fs-chrome">' +
          '<button type="button" data-role="ct-wx-fs-close" aria-label="Close">×</button>' +
          "<div class=\"ct-weather-fs-overlay\">" +
          "<strong>" +
          esc((fc && fc.placeLabel) || place.label || "") +
          "</strong>" +
          "<span>" +
          (cur.temp != null ? Math.round(cur.temp) + "° · " : "") +
          esc(cur.summary || "") +
          "</span>" +
          '<div class="ct-weather-fs-days"></div>' +
          '<p class="ct-weather-attr">Weather data by <a href="https://www.rainviewer.com/" rel="noopener" target="_blank">RainViewer</a>' +
          (fc && fc.attribution ? " · " + esc(fc.attribution) : "") +
          "</p></div></div>" +
          '<div class="ct-weather-fs-canvas" data-role="ct-wx-fs-canvas"></div>';
        document.body.appendChild(overlay);
        var daysEl = overlay.querySelector(".ct-weather-fs-days");
        if (daysEl && fc && fc.daily) {
          daysEl.innerHTML = fc.daily
            .slice(0, 7)
            .map(function (d) {
              return (
                "<span>" +
                iconFor(d.code) +
                " " +
                Math.round(d.high) +
                "°/" +
                Math.round(d.low) +
                "°</span>"
              );
            })
            .join("");
        }
        var close = function () {
          if (overlay.parentNode) overlay.parentNode.removeChild(overlay);
        };
        overlay.querySelector('[data-role="ct-wx-fs-close"]').onclick = close;
        this.mountRadar(
          overlay.querySelector('[data-role="ct-wx-fs-canvas"]'),
          true
        );
      }
    }

    customElements.define("ct-weather", CtWeather);
  }

  function injectStyles() {
    if (typeof document === "undefined") return;
    if (document.getElementById("ct-geo-style")) return;
    var st = document.createElement("style");
    st.id = "ct-geo-style";
    st.textContent =
      ".ct-map{display:block;border:1px solid var(--line,#ccc);border-radius:8px;overflow:hidden;background:var(--card,#fff)}" +
      ".ct-map-preview{display:block;width:100%;padding:0;border:0;background:transparent;cursor:pointer;position:relative;text-align:start}" +
      ".ct-map-size-s .ct-map-canvas{height:120px}" +
      ".ct-map-size-m .ct-map-canvas{height:180px}" +
      ".ct-map-size-full .ct-map-canvas{height:280px}" +
      ".ct-map-canvas{width:100%;background:#dce6df}" +
      ".ct-map-hint{position:absolute;inset-inline-end:8px;bottom:8px;font:12px/1.2 sans-serif;background:rgba(0,0,0,.55);color:#fff;padding:4px 8px;border-radius:4px}" +
      ".ct-map-fs,.ct-weather-fs{position:fixed;inset:0;z-index:99999;background:#111;display:flex;flex-direction:column}" +
      ".ct-map-fs-chrome,.ct-weather-fs-chrome{flex:none;display:flex;gap:8px;align-items:center;padding:8px;background:#1a1a1a;color:#fff}" +
      ".ct-map-fs-canvas,.ct-weather-fs-canvas{flex:1;min-height:0}" +
      ".ct-map-fs-close,.ct-weather-fs-chrome button{font-size:22px;line-height:1;border:0;background:transparent;color:#fff;cursor:pointer}" +
      ".ct-map-fs-search{display:flex;gap:6px;flex:1}" +
      ".ct-map-fs-search input{flex:1;padding:6px 8px;border-radius:6px;border:1px solid #444;background:#222;color:#fff}" +
      ".ct-map-fs-attr{margin:0;padding:4px 8px;font:11px/1.2 sans-serif;color:#aaa}" +
      ".ct-weather{display:block;border:1px solid var(--line,#ccc);border-radius:8px;padding:8px 10px;background:var(--card,#fff);font:13px/1.3 system-ui,sans-serif}" +
      ".ct-weather-enable form{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px}" +
      ".ct-weather-enable input{flex:1;min-width:10rem;padding:6px}" +
      ".ct-weather-head{display:flex;gap:8px;align-items:center;margin-bottom:6px}" +
      ".ct-weather-head button{font:12px/1 sans-serif;padding:4px 8px;cursor:pointer}" +
      ".ct-weather-days{display:flex;gap:6px;overflow:auto}" +
      ".ct-weather-day{flex:0 0 auto;text-align:center;min-width:3.2rem}" +
      ".ct-weather-ico{display:block;font-size:1.25rem}" +
      ".ct-weather-hi{font-weight:600}" +
      ".ct-weather-lo{opacity:.7;margin-inline-start:2px}" +
      ".ct-weather-attr{margin:6px 0 0;font-size:11px;opacity:.75}" +
      ".ct-weather-radar-canvas{height:200px;background:#dce6df}" +
      ".ct-weather-fs-overlay{flex:1;font:13px/1.3 sans-serif}" +
      ".ct-weather-fs-days{display:flex;flex-wrap:wrap;gap:8px;margin-top:6px}" +
      ".ct-weather-err{color:#a40}" +
      ".ct-weather-loading{opacity:.7}";
    document.head.appendChild(st);
  }

  function upgrade(rootEl) {
    injectStyles();
    defineMap();
    defineWeather();
    if (!rootEl || !rootEl.querySelectorAll) return;
    /* custom elements upgrade automatically when defined */
  }

  injectStyles();
  defineMap();
  defineWeather();

  return {
    WEATHER_PREFS_KEY: WEATHER_PREFS_KEY,
    WEATHER_REFRESH_DEFAULT_SEC: WEATHER_REFRESH_DEFAULT_SEC,
    normalizePlace: normalizePlace,
    parseKml: parseKml,
    parseGeoJson: parseGeoJson,
    parseKmlCoordinates: parseKmlCoordinates,
    geocodeOpenMeteo: geocodeOpenMeteo,
    fetchOpenMeteoForecast: fetchOpenMeteoForecast,
    fetchRainViewerMeta: fetchRainViewerMeta,
    rainViewerTileUrl: rainViewerTileUrl,
    wmoCode: wmoCode,
    iconFor: iconFor,
    readWeatherPrefs: readWeatherPrefs,
    writeWeatherPrefs: writeWeatherPrefs,
    upgrade: upgrade,
    defineMap: defineMap,
    defineWeather: defineWeather,
  };
});

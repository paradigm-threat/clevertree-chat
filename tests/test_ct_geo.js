#!/usr/bin/env node
"use strict";

const fs = require("fs");
const path = require("path");
const assert = require("assert");

require("../fronts/room/ct-geo.js");
const G = globalThis.ClevertreeGeo;
assert.ok(G && G.normalizePlace, "ClevertreeGeo exported");

const telAviv = G.normalizePlace({ label: "תל אביב", lat: 32.0853, lon: 34.7818 });
assert.ok(telAviv);
assert.strictEqual(telAviv.label, "תל אביב");
assert.strictEqual(G.normalizePlace({ lat: 99, lon: 0 }), null);

const kml = fs.readFileSync(path.join(__dirname, "../fixtures/maps/il-demo.kml"), "utf8");
const pins = G.parseKml(kml);
assert.strictEqual(pins.length, 3, "il-demo.kml pins");
assert.strictEqual(pins[0].label, "תל אביב");
assert.ok(Math.abs(pins[0].lat - 32.0853) < 0.001);

const geojson = fs.readFileSync(path.join(__dirname, "../fixtures/maps/il-demo.geojson"), "utf8");
const gj = G.parseGeoJson(geojson);
assert.strictEqual(gj.length, 3);
assert.strictEqual(gj[2].label, "Haifa");

assert.strictEqual(G.wmoCode(61), "rain");
assert.ok(G.iconFor("clear"));
assert.strictEqual(G.WEATHER_REFRESH_DEFAULT_SEC, 900, "15m default refresh");

const sample = JSON.parse(
  fs.readFileSync(path.join(__dirname, "../fixtures/weather/sample-forecast.json"), "utf8")
);
assert.ok(Array.isArray(sample.daily) && sample.daily.length >= 1);

const builtins = fs.readFileSync(path.join(__dirname, "../fronts/room/ct-builtins.js"), "utf8");
assert.ok(/\bct-map\b/.test(builtins) && /\bct-weather\b/.test(builtins), "builtins allowlist");
assert.ok(/CT_TAG_RE[\s\S]*ct-map/.test(builtins) || /ct-map\|ct-weather/.test(builtins));
assert.ok(/\brefresh:\s*1\b/.test(builtins), "refresh attr allowlisted");

const room = fs.readFileSync(path.join(__dirname, "../fronts/room/clevertree-room.js"), "utf8");
assert.ok(/ct-geo\.js/.test(room), "room loads ct-geo");

const mapsDoc = fs.readFileSync(path.join(__dirname, "../docs/maps.md"), "utf8");
assert.ok(/RainViewer|OpenStreetMap|place\.v1|Hebrew|Israel/i.test(mapsDoc));
const wxDoc = fs.readFileSync(path.join(__dirname, "../docs/weather.md"), "utf8");
assert.ok(/RainViewer/.test(wxDoc) && /week/.test(wxDoc));
assert.ok(/attribution|Weather data by RainViewer/i.test(wxDoc));
assert.ok(/15 minutes|900/.test(wxDoc), "docs mention default refresh");

console.log("test_ct_geo: ok");

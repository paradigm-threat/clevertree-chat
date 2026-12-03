# Maps component (`ct-map` / native MapView)

Standalone **location** unit. Not weather. Pins from attributes or a data file; preview sizes; tap opens fullscreen pan / zoom / search.

## Place model (`place.v1`)

```json
{ "id": "", "label": "תל אביב", "lat": 32.0853, "lon": 34.7818, "href": "" }
```

- `lat` / `lon` required for a pin; `label` shown on the pin / list.
- Multiple pins only via `src` (KML or GeoJSON) or repeated host-passed pin arrays on native.

## Data files

| Format | Notes |
|---|---|
| **KML** | XML `Placemark` + `Point`/`coordinates` (`lon,lat[,alt]`). Preferred “XML with all the locations.” |
| **GeoJSON** | `FeatureCollection` of `Point` features; `properties.name` / `properties.label` → label. |

Unsafe `javascript:` / `data:` URLs are rejected. Relative `src` resolves against the page / `data-ct-site-origin`.

Fixtures: [`fixtures/maps/il-demo.kml`](../fixtures/maps/il-demo.kml), [`fixtures/maps/il-demo.geojson`](../fixtures/maps/il-demo.geojson).

## Web

```html
<ct-map size="s|m|full" lat="32.08" lon="34.78" label="תל אביב" src="/fixtures/maps/il-demo.kml" search="1"></ct-map>
```

- **Preview** — bounded map + pins (`size` controls footprint).
- **Fullscreen** — tap preview: close, drag, zoom, search (geocode). Search uses Open-Meteo geocoding (Hebrew OK with `language=he`).
- Base tiles: OpenStreetMap via Leaflet (CDN). Attribution required.

## Native (no WebView)

- Android: Compose `chat.clevertree.geo.MapView`
- iOS: SwiftUI `ClevertreeGeo.MapView` (MapKit)

Same config: size, pins / src URL, search enabled.

## Israel / Hebrew

Geocoding language follows UI lang (`he` when Hebrew). OSM + MapKit cover Israel. Compact/fullscreen search fields use `dir=rtl` when the room/UI lang is Hebrew.

## Keys

None for tiles or Open-Meteo geocoding. Nominatim (if used) needs a clear User-Agent and caching.

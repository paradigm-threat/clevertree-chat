# Weather component (`ct-weather` / native WeatherView)

Standalone **weather** unit (not the maps pin browser). **Single location only.**

## Location / enable

| Config | Behavior |
|---|---|
| Fixed `place` and/or `lat`+`lon` | No location UI; weather locked to that place |
| No attrs and no prefs | Enable UI: enter city and/or **Use approximate location** (Android: one-shot COARSE) |
| Prefs only (`clevertree.weather.v1`) | Auto-show until cleared |

Prefs shape: `{ place, lat, lon, units, provider, view }`. **Android native:** lat/lon always **snapped to 0.1°** (~11 km) before prefs and forecast; never FINE / continuous. Denial → manual city.

## Modes

| `view` | UI |
|---|---|
| `week` (default) | 7-day strip: **icon + high/low** |
| `radar` | Bounded map + RainViewer radar at the place |
| (fullscreen) | Full-screen radar + overlay of forecast API fields |

## Auto-refresh

Default poll is **15 minutes** (`refresh` omitted). Quiet re-fetch of forecast (and radar frames when `view=radar`); skips ticks while the tab is hidden; refreshes once when the tab becomes visible again.

| Attr | Meaning |
|---|---|
| *(omit)* | 900s (15m) |
| `refresh="600"` | Custom interval in seconds |
| `refresh="0"` | Disable auto-refresh |

```html
<ct-weather view="week"></ct-weather>
<ct-weather view="radar" place="תל אביב" units="metric"></ct-weather>
<ct-weather place="Atlanta" refresh="0"></ct-weather>
```

## Providers

| Provider | Role | Key |
|---|---|---|
| **Open-Meteo** (default) | Forecast + geocoding | None (non-commercial free tier) |
| **Visual Crossing** | Production forecast | `VISUAL_CROSSING_API_KEY` on host → `/api/weather` proxy (clients never see the key) |
| **RainViewer** | Radar frames (~2h past) | None; attribute “Weather data by RainViewer”. Free personal/edu/community — OK for QuizGate edu / nonprofit posture; not a commercial SLA. Revisit only if product terms outgrow RainViewer’s free tier. |

Host proxy: `GET /api/weather?lat=&lon=&units=metric|us` when `VISUAL_CROSSING_API_KEY` is set (503 otherwise — clients use Open-Meteo).

Normalized forecast fixture: [`fixtures/weather/sample-forecast.json`](../fixtures/weather/sample-forecast.json).

## Attribution (required)

UI must show **Weather data by RainViewer** wherever radar tiles appear, plus the forecast provider name (Open-Meteo or Visual Crossing).

## Native (no WebView)

- Android: Compose `chat.clevertree.geo.WeatherView`
- iOS: SwiftUI `ClevertreeGeo.WeatherView`

## Israel

Place names and geocoding work with Hebrew. Radar coverage includes IL via RainViewer composites.

package chat.clevertree.geo

/**
 * Shared place.v1 pin model (maps + weather single-location).
 * See docs/maps.md.
 */
data class Place(
    val id: String = "",
    val label: String = "",
    val lat: Double,
    val lon: Double,
    val href: String = "",
) {
    init {
        require(lat in -90.0..90.0) { "lat out of range: $lat" }
        require(lon in -180.0..180.0) { "lon out of range: $lon" }
    }

    companion object {
        /** City-scale grid (~11 km). Used before prefs and forecast API. */
        const val SNAP_DEG = 0.1

        fun normalize(
            lat: Double?,
            lon: Double?,
            label: String? = null,
            id: String? = null,
            href: String? = null,
        ): Place? {
            if (lat == null || lon == null) return null
            if (lat !in -90.0..90.0 || lon !in -180.0..180.0) return null
            return Place(
                id = id?.trim().orEmpty(),
                label = label?.trim().orEmpty(),
                lat = lat,
                lon = lon,
                href = href?.trim().orEmpty(),
            )
        }

        fun snapCoord(value: Double, step: Double = SNAP_DEG): Double {
            if (step <= 0.0) return value
            return kotlin.math.round(value / step) * step
        }

        /**
         * Quantize to [SNAP_DEG] so stored / requested coords stay city-scale,
         * never raw GPS. Label falls back to "Approximate location".
         */
        fun snap(
            lat: Double,
            lon: Double,
            label: String? = null,
            id: String? = null,
        ): Place? {
            val sLat = snapCoord(lat).coerceIn(-90.0, 90.0)
            val sLon = snapCoord(lon).coerceIn(-180.0, 180.0)
            val lbl =
                label?.trim()?.takeIf { it.isNotEmpty() }
                    ?: "Approximate location"
            return normalize(sLat, sLon, lbl, id)
        }
    }
}

/** Prefer [Place.snap]; keeps call sites readable for weather prefs. */
fun snapPlace(lat: Double, lon: Double, label: String? = null): Place? =
    Place.snap(lat, lon, label)

enum class MapSize { S, M, FULL }

data class MapConfig(
    val size: MapSize = MapSize.M,
    val pins: List<Place> = emptyList(),
    val srcUrl: String? = null,
    val searchEnabled: Boolean = true,
)

enum class WeatherViewMode { WEEK, RADAR }

data class WeatherConfig(
    val place: Place? = null,
    val placeQuery: String? = null,
    val units: String = "metric",
    val view: WeatherViewMode = WeatherViewMode.WEEK,
    val provider: String = "open-meteo",
    /** Auto-refresh interval in seconds; default 900 (15m); 0 disables. */
    val refreshSec: Long = 900L,
)

data class WeatherDay(
    val date: String,
    val high: Double,
    val low: Double,
    val code: String,
)

data class WeatherForecast(
    val placeLabel: String,
    val lat: Double,
    val lon: Double,
    val units: String,
    val currentTemp: Double?,
    val currentCode: String,
    val currentSummary: String,
    val daily: List<WeatherDay>,
    val attribution: String,
)

package chat.clevertree.geo

import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.nio.charset.StandardCharsets

object Wmo {
    private val map =
        mapOf(
            0 to "clear",
            1 to "clear",
            2 to "partly_cloudy",
            3 to "cloudy",
            45 to "fog",
            48 to "fog",
            51 to "drizzle",
            61 to "rain",
            63 to "rain",
            65 to "rain",
            71 to "snow",
            73 to "snow",
            75 to "snow",
            80 to "rain",
            95 to "storm",
        )

    fun code(raw: Int): String {
        map[raw]?.let { return it }
        return when {
            raw in 50 until 70 -> "rain"
            raw in 70 until 80 -> "snow"
            raw >= 80 -> "storm"
            else -> "cloudy"
        }
    }

    fun icon(code: String): String =
        when (code) {
            "clear" -> "☀"
            "partly_cloudy" -> "⛅"
            "cloudy" -> "☁"
            "fog" -> "fog"
            "drizzle" -> "🌦"
            "rain" -> "🌧"
            "snow" -> "❄"
            "storm" -> "⛈"
            else -> "☁"
        }
}

internal fun httpGet(url: String): String? {
    val conn =
        (URL(url).openConnection() as HttpURLConnection).apply {
            connectTimeout = 12_000
            readTimeout = 12_000
            requestMethod = "GET"
            setRequestProperty("Accept", "application/json")
        }
    return try {
        if (conn.responseCode !in 200..299) null
        else conn.inputStream.bufferedReader().use { it.readText() }
    } catch (_: Exception) {
        null
    } finally {
        conn.disconnect()
    }
}

object OpenMeteo {
    fun geocode(query: String, lang: String = "en"): List<Place> {
        val q = query.trim()
        if (q.isEmpty()) return emptyList()
        val url =
            "https://geocoding-api.open-meteo.com/v1/search?name=" +
                URLEncoder.encode(q, StandardCharsets.UTF_8) +
                "&count=6&language=" +
                URLEncoder.encode(lang, StandardCharsets.UTF_8) +
                "&format=json"
        val body = httpGet(url) ?: return emptyList()
        val results = JSONObject(body).optJSONArray("results") ?: return emptyList()
        val out = mutableListOf<Place>()
        for (i in 0 until results.length()) {
            val row = results.optJSONObject(i) ?: continue
            val label =
                listOfNotNull(
                    row.optString("name").takeIf { it.isNotBlank() },
                    row.optString("admin1").takeIf { it.isNotBlank() },
                    row.optString("country").takeIf { it.isNotBlank() },
                ).joinToString(", ")
            Place.normalize(
                lat = row.optDouble("latitude"),
                lon = row.optDouble("longitude"),
                label = label,
                id = row.opt("id")?.toString(),
            )?.let { out.add(it) }
        }
        return out
    }

    /** Nearest place label for snapped coords (city-scale). Null if reverse fails. */
    fun reverseLabel(lat: Double, lon: Double, lang: String = "en"): String? {
        val url =
            "https://geocoding-api.open-meteo.com/v1/reverse?latitude=$lat&longitude=$lon" +
                "&language=" +
                URLEncoder.encode(lang, StandardCharsets.UTF_8) +
                "&format=json"
        val body = httpGet(url) ?: return null
        val results = JSONObject(body).optJSONArray("results") ?: return null
        if (results.length() == 0) return null
        val row = results.optJSONObject(0) ?: return null
        return listOfNotNull(
            row.optString("name").takeIf { it.isNotBlank() },
            row.optString("admin1").takeIf { it.isNotBlank() },
            row.optString("country").takeIf { it.isNotBlank() },
        ).joinToString(", ").ifBlank { null }
    }

    fun forecast(lat: Double, lon: Double, units: String = "metric"): WeatherForecast {
        val metric = units != "us"
        val tempUnit = if (metric) "celsius" else "fahrenheit"
        val url =
            "https://api.open-meteo.com/v1/forecast?latitude=$lat&longitude=$lon" +
                "&current=temperature_2m,weather_code" +
                "&daily=weather_code,temperature_2m_max,temperature_2m_min&forecast_days=7" +
                "&temperature_unit=$tempUnit&timezone=auto"
        val body = httpGet(url) ?: throw IllegalStateException("forecast fetch failed")
        val data = JSONObject(body)
        val daily = data.getJSONObject("daily")
        val times = daily.getJSONArray("time")
        val highs = daily.getJSONArray("temperature_2m_max")
        val lows = daily.getJSONArray("temperature_2m_min")
        val codes = daily.getJSONArray("weather_code")
        val days = mutableListOf<WeatherDay>()
        for (i in 0 until times.length()) {
            val c = Wmo.code(codes.getInt(i))
            days.add(
                WeatherDay(
                    date = times.getString(i),
                    high = highs.getDouble(i),
                    low = lows.getDouble(i),
                    code = c,
                ),
            )
        }
        val cur = data.optJSONObject("current")
        val curCode = Wmo.code(cur?.optInt("weather_code") ?: 3)
        return WeatherForecast(
            placeLabel = "",
            lat = lat,
            lon = lon,
            units = if (metric) "metric" else "us",
            currentTemp = cur?.optDouble("temperature_2m"),
            currentCode = curCode,
            currentSummary = curCode.replace('_', ' '),
            daily = days,
            attribution = "Open-Meteo",
        )
    }
}

object RainViewer {
    /** Latest radar frame path + host for tile overlays (no API key). */
    data class Frame(val host: String, val path: String)

    fun latestFrame(): Frame? {
        val text = httpGet("https://api.rainviewer.com/public/weather-maps.json") ?: return null
        val root = JSONObject(text)
        val host = root.optString("host").trimEnd('/')
        val radar = root.optJSONObject("radar") ?: return null
        val frames = radar.optJSONArray("past") ?: radar.optJSONArray("nowcast") ?: return null
        if (frames.length() == 0) return null
        val last = frames.getJSONObject(frames.length() - 1)
        val path = last.optString("path")
        if (host.isBlank() || path.isBlank()) return null
        return Frame(host, path)
    }

    fun tileUrlTemplate(frame: Frame): String =
        "${frame.host}${frame.path}/256/{z}/{x}/{y}/2/1_1.png"
}

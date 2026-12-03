package chat.clevertree.geo

import org.json.JSONArray
import org.json.JSONObject
import java.util.regex.Pattern

/** KML / GeoJSON → place.v1[] (no Android map dependency). */
object GeoParsers {
    private val placemarkRe =
        Pattern.compile("<Placemark\\b[\\s\\S]*?</Placemark>", Pattern.CASE_INSENSITIVE)
    private val nameRe =
        Pattern.compile("<name\\b[^>]*>([\\s\\S]*?)</name>", Pattern.CASE_INSENSITIVE)
    private val coordRe =
        Pattern.compile(
            "<coordinates\\b[^>]*>([\\s\\S]*?)</coordinates>",
            Pattern.CASE_INSENSITIVE,
        )

    fun parseKmlCoordinates(text: String): Pair<Double, Double>? {
        val parts = text.trim().split(Regex("[\\s,]+")).filter { it.isNotEmpty() }
        if (parts.size < 2) return null
        val lon = parts[0].toDoubleOrNull() ?: return null
        val lat = parts[1].toDoubleOrNull() ?: return null
        return Place.normalize(lat, lon)?.let { it.lat to it.lon }
    }

    fun parseKml(xml: String): List<Place> {
        val out = mutableListOf<Place>()
        val m = placemarkRe.matcher(xml)
        while (m.find()) {
            val block = m.group()
            val coordM = coordRe.matcher(block)
            if (!coordM.find()) continue
            val xy = parseKmlCoordinates(coordM.group(1) ?: continue) ?: continue
            var label = ""
            val nameM = nameRe.matcher(block)
            if (nameM.find()) {
                label =
                    (nameM.group(1) ?: "")
                        .replace(Regex("<!\\[CDATA\\[([\\s\\S]*?)]]>"), "$1")
                        .replace(Regex("<[^>]+>"), "")
                        .trim()
            }
            Place.normalize(xy.first, xy.second, label)?.let { out.add(it) }
        }
        return out
    }

    fun parseGeoJson(text: String): List<Place> {
        val out = mutableListOf<Place>()
        val root = JSONObject(text)
        val features: JSONArray =
            when (root.optString("type")) {
                "FeatureCollection" -> root.optJSONArray("features") ?: JSONArray()
                "Feature" -> JSONArray().put(root)
                else -> JSONArray()
            }
        for (i in 0 until features.length()) {
            val f = features.optJSONObject(i) ?: continue
            val g = f.optJSONObject("geometry") ?: continue
            if (g.optString("type") != "Point") continue
            val coords = g.optJSONArray("coordinates") ?: continue
            if (coords.length() < 2) continue
            val lon = jsonCoord(coords, 0) ?: continue
            val lat = jsonCoord(coords, 1) ?: continue
            val props = f.optJSONObject("properties")
            val label =
                props?.optString("label")?.takeIf { it.isNotBlank() }
                    ?: props?.optString("name")?.takeIf { it.isNotBlank() }
                    ?: props?.optString("title").orEmpty()
            Place.normalize(
                lat = lat,
                lon = lon,
                label = label,
                id = f.optString("id").takeIf { it.isNotBlank() },
                href = props?.optString("href")?.takeIf { it.isNotBlank() }
                    ?: props?.optString("url")?.takeIf { it.isNotBlank() },
            )?.let { out.add(it) }
        }
        return out
    }

    private fun jsonCoord(arr: JSONArray, index: Int): Double? {
        if (index < 0 || index >= arr.length() || arr.isNull(index)) return null
        return try {
            val n = arr.getDouble(index)
            if (n.isNaN()) null else n
        } catch (_: Exception) {
            arr.optString(index).toDoubleOrNull()
        }
    }
}

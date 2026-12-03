package chat.clevertree.geo

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class GeoParsersTest {
    @Test
    fun normalizePlace_rejectsBadLat() {
        assertEquals(null, Place.normalize(100.0, 34.0, "x"))
    }

    @Test
    fun parseKml_israelPins() {
        val kml =
            """
            <?xml version="1.0" encoding="UTF-8"?>
            <kml xmlns="http://www.opengis.net/kml/2.2">
              <Document>
                <Placemark>
                  <name>תל אביב</name>
                  <Point><coordinates>34.7818,32.0853,0</coordinates></Point>
                </Placemark>
                <Placemark>
                  <name>ירושלים</name>
                  <Point><coordinates>35.2137,31.7683,0</coordinates></Point>
                </Placemark>
              </Document>
            </kml>
            """.trimIndent()
        val pins = GeoParsers.parseKml(kml)
        assertEquals(2, pins.size)
        assertEquals("תל אביב", pins[0].label)
        assertEquals(32.0853, pins[0].lat, 0.0001)
        assertEquals(34.7818, pins[0].lon, 0.0001)
        assertEquals("ירושלים", pins[1].label)
    }

    @Test
    fun parseGeoJson_points() {
        val json =
            """
            {
              "type": "FeatureCollection",
              "features": [
                {
                  "type": "Feature",
                  "geometry": { "type": "Point", "coordinates": [34.9896, 32.7940] },
                  "properties": { "name": "Haifa" }
                }
              ]
            }
            """.trimIndent()
        val pins = GeoParsers.parseGeoJson(json)
        assertEquals(1, pins.size)
        assertEquals("Haifa", pins[0].label)
        assertEquals(32.7940, pins[0].lat, 0.0001)
    }

    @Test
    fun wmoCode_mapsRain() {
        assertEquals("rain", Wmo.code(61))
        assertNotNull(Wmo.icon("rain"))
        assertTrue(Wmo.icon("clear").isNotEmpty())
    }
}

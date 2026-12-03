import XCTest
@testable import ClevertreeRoom

final class GeoParsersTests: XCTestCase {
    func testNormalizeRejectsBadLat() {
        XCTAssertNil(Place.normalize(lat: 100, lon: 34, label: "x"))
    }

    func testParseKmlIsraelPins() {
        let kml = """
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
        """
        let pins = GeoParsers.parseKml(kml)
        XCTAssertEqual(pins.count, 2)
        XCTAssertEqual(pins[0].label, "תל אביב")
        XCTAssertEqual(pins[0].lat, 32.0853, accuracy: 0.0001)
        XCTAssertEqual(pins[1].label, "ירושלים")
    }

    func testParseGeoJSON() throws {
        let json = """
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
        """
        let pins = try GeoParsers.parseGeoJSON(json)
        XCTAssertEqual(pins.count, 1)
        XCTAssertEqual(pins[0].label, "Haifa")
    }

    func testWmo() {
        XCTAssertEqual(Wmo.code(61), "rain")
        XCTAssertFalse(Wmo.icon("clear").isEmpty)
    }
}

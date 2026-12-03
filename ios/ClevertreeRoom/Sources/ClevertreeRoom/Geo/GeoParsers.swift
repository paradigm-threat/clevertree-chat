import Foundation

public enum GeoParsers {
    public static func parseKmlCoordinates(_ text: String) -> (lat: Double, lon: Double)? {
        let parts = text.trimmingCharacters(in: .whitespacesAndNewlines)
            .split { $0 == "," || $0.isWhitespace }
            .map(String.init)
            .filter { !$0.isEmpty }
        guard parts.count >= 2,
              let lon = Double(parts[0]),
              let lat = Double(parts[1]),
              Place.normalize(lat: lat, lon: lon) != nil
        else { return nil }
        return (lat, lon)
    }

    public static func parseKml(_ xml: String) -> [Place] {
        var out: [Place] = []
        guard let placemarkRe = try? NSRegularExpression(
            pattern: #"<Placemark\b[\s\S]*?</Placemark>"#,
            options: [.caseInsensitive]
        ) else { return out }
        let ns = xml as NSString
        let matches = placemarkRe.matches(in: xml, range: NSRange(location: 0, length: ns.length))
        let nameRe = try? NSRegularExpression(
            pattern: #"<name\b[^>]*>([\s\S]*?)</name>"#,
            options: [.caseInsensitive]
        )
        let coordRe = try? NSRegularExpression(
            pattern: #"<coordinates\b[^>]*>([\s\S]*?)</coordinates>"#,
            options: [.caseInsensitive]
        )
        for m in matches {
            let block = ns.substring(with: m.range)
            guard let coordRe,
                  let cm = coordRe.firstMatch(in: block, range: NSRange(location: 0, length: (block as NSString).length)),
                  cm.numberOfRanges > 1
            else { continue }
            let coordText = (block as NSString).substring(with: cm.range(at: 1))
            guard let xy = parseKmlCoordinates(coordText) else { continue }
            var label = ""
            if let nameRe,
               let nm = nameRe.firstMatch(in: block, range: NSRange(location: 0, length: (block as NSString).length)),
               nm.numberOfRanges > 1
            {
                label = (block as NSString).substring(with: nm.range(at: 1))
                label = label.replacingOccurrences(
                    of: #"<!\[CDATA\[([\s\S]*?)\]\]>"#,
                    with: "$1",
                    options: .regularExpression
                )
                label = label.replacingOccurrences(of: #"<[^>]+>"#, with: "", options: .regularExpression)
                label = label.trimmingCharacters(in: .whitespacesAndNewlines)
            }
            if let p = Place.normalize(lat: xy.lat, lon: xy.lon, label: label) {
                out.append(p)
            }
        }
        return out
    }

    public static func parseGeoJSON(_ text: String) throws -> [Place] {
        guard let data = text.data(using: .utf8) else { return [] }
        let obj = try JSONSerialization.jsonObject(with: data) as? [String: Any] ?? [:]
        let features: [[String: Any]]
        switch obj["type"] as? String {
        case "FeatureCollection":
            features = obj["features"] as? [[String: Any]] ?? []
        case "Feature":
            features = [obj]
        default:
            features = []
        }
        var out: [Place] = []
        for f in features {
            guard let g = f["geometry"] as? [String: Any],
                  g["type"] as? String == "Point",
                  let coords = g["coordinates"] as? [Any],
                  coords.count >= 2,
                  let lon = coords[0] as? Double,
                  let lat = coords[1] as? Double
            else { continue }
            let props = f["properties"] as? [String: Any]
            let label =
                (props?["label"] as? String)?.nilIfEmpty
                ?? (props?["name"] as? String)?.nilIfEmpty
                ?? (props?["title"] as? String) ?? ""
            if let p = Place.normalize(
                lat: lat,
                lon: lon,
                label: label,
                id: f["id"].map { "\($0)" },
                href: (props?["href"] as? String) ?? (props?["url"] as? String)
            ) {
                out.append(p)
            }
        }
        return out
    }
}

private extension String {
    var nilIfEmpty: String? {
        let t = trimmingCharacters(in: .whitespacesAndNewlines)
        return t.isEmpty ? nil : t
    }
}

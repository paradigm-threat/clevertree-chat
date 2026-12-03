import Foundation

public enum Wmo {
    private static let map: [Int: String] = [
        0: "clear", 1: "clear", 2: "partly_cloudy", 3: "cloudy",
        45: "fog", 48: "fog", 51: "drizzle",
        61: "rain", 63: "rain", 65: "rain",
        71: "snow", 73: "snow", 75: "snow",
        80: "rain", 95: "storm",
    ]

    public static func code(_ raw: Int) -> String {
        if let v = map[raw] { return v }
        switch raw {
        case 50..<70: return "rain"
        case 70..<80: return "snow"
        case 80...: return "storm"
        default: return "cloudy"
        }
    }

    public static func icon(_ code: String) -> String {
        switch code {
        case "clear": return "☀"
        case "partly_cloudy": return "⛅"
        case "cloudy": return "☁"
        case "fog": return "fog"
        case "drizzle": return "🌦"
        case "rain": return "🌧"
        case "snow": return "❄"
        case "storm": return "⛈"
        default: return "☁"
        }
    }
}

public enum OpenMeteo {
    public static func geocode(query: String, lang: String = "en") async throws -> [Place] {
        let q = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !q.isEmpty else { return [] }
        var comps = URLComponents(string: "https://geocoding-api.open-meteo.com/v1/search")!
        comps.queryItems = [
            URLQueryItem(name: "name", value: q),
            URLQueryItem(name: "count", value: "6"),
            URLQueryItem(name: "language", value: lang),
            URLQueryItem(name: "format", value: "json"),
        ]
        let (data, _) = try await URLSession.shared.data(from: comps.url!)
        let root = try JSONSerialization.jsonObject(with: data) as? [String: Any] ?? [:]
        let results = root["results"] as? [[String: Any]] ?? []
        return results.compactMap { row in
            let label = [row["name"], row["admin1"], row["country"]]
                .compactMap { $0 as? String }
                .filter { !$0.isEmpty }
                .joined(separator: ", ")
            return Place.normalize(
                lat: row["latitude"] as? Double,
                lon: row["longitude"] as? Double,
                label: label,
                id: row["id"].map { "\($0)" }
            )
        }
    }

    public static func forecast(lat: Double, lon: Double, units: String = "metric") async throws -> WeatherForecast {
        let metric = units != "us"
        var comps = URLComponents(string: "https://api.open-meteo.com/v1/forecast")!
        comps.queryItems = [
            URLQueryItem(name: "latitude", value: "\(lat)"),
            URLQueryItem(name: "longitude", value: "\(lon)"),
            URLQueryItem(name: "current", value: "temperature_2m,weather_code"),
            URLQueryItem(name: "daily", value: "weather_code,temperature_2m_max,temperature_2m_min"),
            URLQueryItem(name: "forecast_days", value: "7"),
            URLQueryItem(name: "temperature_unit", value: metric ? "celsius" : "fahrenheit"),
            URLQueryItem(name: "timezone", value: "auto"),
        ]
        let (data, _) = try await URLSession.shared.data(from: comps.url!)
        let root = try JSONSerialization.jsonObject(with: data) as? [String: Any] ?? [:]
        let daily = root["daily"] as? [String: Any] ?? [:]
        let times = daily["time"] as? [String] ?? []
        let highs = daily["temperature_2m_max"] as? [Double] ?? []
        let lows = daily["temperature_2m_min"] as? [Double] ?? []
        let codes = daily["weather_code"] as? [Int] ?? []
        var days: [WeatherDay] = []
        for i in times.indices {
            let c = Wmo.code(codes.indices.contains(i) ? codes[i] : 3)
            days.append(
                WeatherDay(
                    date: times[i],
                    high: highs.indices.contains(i) ? highs[i] : 0,
                    low: lows.indices.contains(i) ? lows[i] : 0,
                    code: c
                )
            )
        }
        let cur = root["current"] as? [String: Any]
        let curCode = Wmo.code(cur?["weather_code"] as? Int ?? 3)
        return WeatherForecast(
            placeLabel: "",
            lat: lat,
            lon: lon,
            units: metric ? "metric" : "us",
            currentTemp: cur?["temperature_2m"] as? Double,
            currentCode: curCode,
            currentSummary: curCode.replacingOccurrences(of: "_", with: " "),
            daily: days,
            attribution: "Open-Meteo"
        )
    }
}

public enum RainViewer {
    public struct Frame: Sendable {
        public var host: String
        public var path: String
    }

    public static func latestFrame() async throws -> Frame? {
        let url = URL(string: "https://api.rainviewer.com/public/weather-maps.json")!
        let (data, _) = try await URLSession.shared.data(from: url)
        let root = try JSONSerialization.jsonObject(with: data) as? [String: Any] ?? [:]
        let hostFull = (root["host"] as? String)?.trimmingCharacters(in: CharacterSet(charactersIn: "/")) ?? ""
        let radar = root["radar"] as? [String: Any] ?? [:]
        let frames = (radar["past"] as? [[String: Any]]) ?? (radar["nowcast"] as? [[String: Any]]) ?? []
        guard let last = frames.last, let path = last["path"] as? String, !hostFull.isEmpty, !path.isEmpty else {
            return nil
        }
        return Frame(host: hostFull, path: path)
    }

    public static func tileURL(frame: Frame, z: Int, x: Int, y: Int) -> URL? {
        URL(string: "\(frame.host)\(frame.path)/256/\(z)/\(x)/\(y)/2/1_1.png")
    }
}

import Foundation

/// Shared place.v1 pin model — see docs/maps.md.
public struct Place: Equatable, Sendable {
    public var id: String
    public var label: String
    public var lat: Double
    public var lon: Double
    public var href: String

    public init(id: String = "", label: String = "", lat: Double, lon: Double, href: String = "") {
        self.id = id
        self.label = label
        self.lat = lat
        self.lon = lon
        self.href = href
    }

    public static func normalize(
        lat: Double?,
        lon: Double?,
        label: String? = nil,
        id: String? = nil,
        href: String? = nil
    ) -> Place? {
        guard let lat, let lon else { return nil }
        guard (-90...90).contains(lat), (-180...180).contains(lon) else { return nil }
        return Place(
            id: id?.trimmingCharacters(in: .whitespacesAndNewlines) ?? "",
            label: label?.trimmingCharacters(in: .whitespacesAndNewlines) ?? "",
            lat: lat,
            lon: lon,
            href: href?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        )
    }
}

public enum MapSize: String, Sendable {
    case s, m, full
}

public struct MapConfig: Sendable {
    public var size: MapSize
    public var pins: [Place]
    public var srcURL: URL?
    public var searchEnabled: Bool

    public init(
        size: MapSize = .m,
        pins: [Place] = [],
        srcURL: URL? = nil,
        searchEnabled: Bool = true
    ) {
        self.size = size
        self.pins = pins
        self.srcURL = srcURL
        self.searchEnabled = searchEnabled
    }
}

public enum WeatherViewMode: String, Sendable {
    case week
    case radar
}

public struct WeatherConfig: Sendable {
    public var place: Place?
    public var placeQuery: String?
    public var units: String
    public var view: WeatherViewMode
    public var provider: String
    /// Auto-refresh interval in seconds; default 900 (15m); 0 disables.
    public var refreshSec: Int

    public init(
        place: Place? = nil,
        placeQuery: String? = nil,
        units: String = "metric",
        view: WeatherViewMode = .week,
        provider: String = "open-meteo",
        refreshSec: Int = 900
    ) {
        self.place = place
        self.placeQuery = placeQuery
        self.units = units
        self.view = view
        self.provider = provider
        self.refreshSec = refreshSec
    }
}

public struct WeatherDay: Equatable, Sendable {
    public var date: String
    public var high: Double
    public var low: Double
    public var code: String
}

public struct WeatherForecast: Equatable, Sendable {
    public var placeLabel: String
    public var lat: Double
    public var lon: Double
    public var units: String
    public var currentTemp: Double?
    public var currentCode: String
    public var currentSummary: String
    public var daily: [WeatherDay]
    public var attribution: String
}

public struct WeatherPrefs: Codable, Equatable, Sendable {
    public var place: String
    public var lat: Double
    public var lon: Double
    public var units: String
    public var provider: String
    public var view: String

    public static let storageKey = "clevertree.weather.v1"
}

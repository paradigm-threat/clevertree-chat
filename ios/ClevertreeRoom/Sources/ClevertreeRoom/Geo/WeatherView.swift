import MapKit
import SwiftUI

/// Native SwiftUI weather unit — **no WebView**. Single location; week / radar / fullscreen.
public struct WeatherView: View {
    public var config: WeatherConfig
    public var lang: String
    public var prefs: WeatherPrefs?
    public var onPrefsChange: (WeatherPrefs?) -> Void

    @State private var place: Place?
    @State private var forecast: WeatherForecast?
    @State private var mode: WeatherViewMode
    @State private var error: String?
    @State private var loading = false
    @State private var enableQuery = ""
    @State private var showFull = false
    @State private var radarFrame: RainViewer.Frame?
    @State private var region = MKCoordinateRegion(
        center: CLLocationCoordinate2D(latitude: 32.08, longitude: 34.78),
        span: MKCoordinateSpan(latitudeDelta: 1.5, longitudeDelta: 1.5)
    )

    public init(
        config: WeatherConfig,
        lang: String = "en",
        prefs: WeatherPrefs? = nil,
        onPrefsChange: @escaping (WeatherPrefs?) -> Void = { _ in }
    ) {
        self.config = config
        self.lang = lang
        self.prefs = prefs
        self.onPrefsChange = onPrefsChange
        _mode = State(initialValue: config.view)
    }

    private var locked: Bool {
        config.place != nil || !(config.placeQuery ?? "").isEmpty
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if loading {
                Text("Loading…")
            } else if place == nil, !locked {
                enableForm
            } else if let error, forecast == nil {
                Text(error).foregroundColor(.orange)
            } else if let forecast {
                header(forecast)
                if mode == .week {
                    weekStrip(forecast)
                } else {
                    radarPreview
                }
                Text([forecast.attribution, "Weather data by RainViewer"].joined(separator: " · "))
                    .font(.caption2)
                    .foregroundColor(.secondary)
            }
        }
        .padding(10)
        .background(Color.gray.opacity(0.12))
        .cornerRadius(8)
        .task { await boot() }
        .task(id: place.map { "\($0.lat),\($0.lon)-\(config.refreshSec)" }) {
            await refreshLoop()
        }
        #if os(iOS)
        .fullScreenCover(isPresented: $showFull) {
            if let place, let forecast {
                WeatherFullscreen(place: place, forecast: forecast, onClose: { showFull = false })
            }
        }
        #else
        .sheet(isPresented: $showFull) {
            if let place, let forecast {
                WeatherFullscreen(place: place, forecast: forecast, onClose: { showFull = false })
            }
        }
        #endif
        .environment(\.layoutDirection, lang == "he" ? .rightToLeft : .leftToRight)
    }

    private func refreshLoop() async {
        guard let place, config.refreshSec > 0 else { return }
        while !Task.isCancelled {
            try? await Task.sleep(nanoseconds: UInt64(config.refreshSec) * 1_000_000_000)
            if Task.isCancelled { break }
            await load(place, quiet: true)
            if mode == .radar {
                radarFrame = try? await RainViewer.latestFrame()
            }
        }
    }

    private var enableForm: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Enable weather — enter a location")
            if let error { Text(error).foregroundColor(.orange).font(.caption) }
            HStack {
                TextField("City…", text: $enableQuery)
                    .textFieldStyle(RoundedBorderTextFieldStyle())
                Button("Save") {
                    Task { await savePlace() }
                }
            }
        }
    }

    private func header(_ fc: WeatherForecast) -> some View {
        HStack {
            Text(fc.placeLabel.isEmpty ? "Weather" : fc.placeLabel).fontWeight(.semibold)
            Spacer()
            if mode == .week {
                Button("Radar") { mode = .radar }
            } else {
                Button("Week") { mode = .week }
            }
            Button("⛶") { showFull = true }
        }
        .font(.caption)
    }

    private func weekStrip(_ fc: WeatherForecast) -> some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 10) {
                ForEach(Array(fc.daily.enumerated()), id: \.offset) { _, d in
                    VStack(spacing: 2) {
                        Text(String(d.date.suffix(5))).font(.caption2)
                        Text(Wmo.icon(d.code))
                        Text("\(Int(d.high))°").fontWeight(.semibold).font(.caption)
                        Text("\(Int(d.low))°").font(.caption2).foregroundColor(.secondary)
                    }
                    .frame(minWidth: 40)
                }
            }
        }
    }

    private var radarPreview: some View {
        Map(
            coordinateRegion: $region,
            annotationItems: place.map { [PinAnno(id: 0, place: $0)] } ?? []
        ) { item in
            MapMarker(coordinate: item.coordinate, tint: .blue)
        }
        .frame(height: 200)
        .overlay(
            Text("Weather data by RainViewer")
                .font(.caption2)
                .padding(4)
                .background(Color.white.opacity(0.85)),
            alignment: .bottom
        )
        .onTapGesture { showFull = true }
        .task {
            radarFrame = try? await RainViewer.latestFrame()
        }
    }

    private func boot() async {
        if let p = config.place {
            await load(p)
            return
        }
        if let q = config.placeQuery, !q.isEmpty {
            if let hit = try? await OpenMeteo.geocode(query: q, lang: lang).first {
                await load(hit)
            } else {
                error = "Could not find that place."
            }
            return
        }
        if let prefs, let p = Place.normalize(lat: prefs.lat, lon: prefs.lon, label: prefs.place) {
            await load(p)
        }
    }

    private func savePlace() async {
        guard let hit = try? await OpenMeteo.geocode(query: enableQuery, lang: lang).first else {
            error = "No matches."
            return
        }
        onPrefsChange(
            WeatherPrefs(
                place: hit.label,
                lat: hit.lat,
                lon: hit.lon,
                units: config.units,
                provider: config.provider,
                view: mode.rawValue
            )
        )
        await load(hit)
    }

    private func load(_ p: Place, quiet: Bool = false) async {
        place = p
        if !quiet {
            loading = true
            error = nil
        }
        region = MKCoordinateRegion(
            center: CLLocationCoordinate2D(latitude: p.lat, longitude: p.lon),
            span: MKCoordinateSpan(latitudeDelta: 1.5, longitudeDelta: 1.5)
        )
        do {
            var fc = try await OpenMeteo.forecast(lat: p.lat, lon: p.lon, units: config.units)
            if !p.label.isEmpty { fc.placeLabel = p.label }
            forecast = fc
        } catch {
            if !quiet { self.error = "Could not load forecast." }
        }
        if !quiet { loading = false }
    }
}

private struct PinAnno: Identifiable {
    var id: Int
    var place: Place
    var coordinate: CLLocationCoordinate2D {
        CLLocationCoordinate2D(latitude: place.lat, longitude: place.lon)
    }
}

private struct WeatherFullscreen: View {
    var place: Place
    var forecast: WeatherForecast
    var onClose: () -> Void

    @State private var region: MKCoordinateRegion

    init(place: Place, forecast: WeatherForecast, onClose: @escaping () -> Void) {
        self.place = place
        self.forecast = forecast
        self.onClose = onClose
        _region = State(
            initialValue: MKCoordinateRegion(
                center: CLLocationCoordinate2D(latitude: place.lat, longitude: place.lon),
                span: MKCoordinateSpan(latitudeDelta: 2.5, longitudeDelta: 2.5)
            )
        )
    }

    var body: some View {
        NavigationView {
            ZStack(alignment: .topLeading) {
                Map(
                    coordinateRegion: $region,
                    annotationItems: [PinAnno(id: 0, place: place)]
                ) { item in
                    MapMarker(coordinate: item.coordinate, tint: .red)
                }
                .edgesIgnoringSafeArea(.all)
                VStack(alignment: .leading, spacing: 6) {
                    Text(forecast.placeLabel.isEmpty ? place.label : forecast.placeLabel)
                        .fontWeight(.semibold)
                    Text(
                        [
                            forecast.currentTemp.map { "\(Int($0))°" },
                            forecast.currentSummary,
                        ].compactMap { $0 }.joined(separator: " · ")
                    )
                    .font(.caption)
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack {
                            ForEach(Array(forecast.daily.prefix(7).enumerated()), id: \.offset) { _, d in
                                Text("\(Wmo.icon(d.code)) \(Int(d.high))°/\(Int(d.low))°")
                                    .font(.caption2)
                            }
                        }
                    }
                    Text("Weather data by RainViewer · \(forecast.attribution)")
                        .font(.caption2)
                        .foregroundColor(.secondary)
                }
                .padding(12)
                .background(Color.white.opacity(0.9))
                .cornerRadius(10)
                .padding()
            }
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Close", action: onClose)
                }
            }
        }
    }
}

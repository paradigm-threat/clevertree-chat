import MapKit
import SwiftUI

/// Native SwiftUI maps unit — **MapKit, no WebView**.
public struct MapView: View {
    public var config: MapConfig
    public var lang: String

    @State private var pins: [Place]
    @State private var showFull = false
    @State private var region: MKCoordinateRegion
    @State private var search = ""

    public init(config: MapConfig, lang: String = "en") {
        self.config = config
        self.lang = lang
        _pins = State(initialValue: config.pins)
        let first = config.pins.first
        _region = State(
            initialValue: MKCoordinateRegion(
                center: CLLocationCoordinate2D(
                    latitude: first?.lat ?? 32.08,
                    longitude: first?.lon ?? 34.78
                ),
                span: MKCoordinateSpan(latitudeDelta: 1.2, longitudeDelta: 1.2)
            )
        )
    }

    private var previewHeight: CGFloat {
        switch config.size {
        case .s: return 120
        case .m: return 180
        case .full: return 280
        }
    }

    public var body: some View {
        Button {
            showFull = true
        } label: {
            ZStack(alignment: .bottomTrailing) {
                Map(coordinateRegion: .constant(region), annotationItems: pinItems) { item in
                    MapMarker(coordinate: item.coordinate, tint: .red)
                }
                .disabled(true)
                Text("Open map")
                    .font(.caption2)
                    .padding(6)
                    .background(Color.black.opacity(0.55))
                    .foregroundColor(.white)
                    .cornerRadius(4)
                    .padding(8)
            }
            .frame(height: previewHeight)
            .cornerRadius(8)
        }
        .buttonStyle(.plain)
        .task(id: config.srcURL?.absoluteString) {
            await loadSrc()
        }
        #if os(iOS)
        .fullScreenCover(isPresented: $showFull) {
            MapFullscreen(
                pins: $pins,
                region: $region,
                searchEnabled: config.searchEnabled,
                lang: lang,
                search: $search,
                onClose: { showFull = false }
            )
        }
        #else
        .sheet(isPresented: $showFull) {
            MapFullscreen(
                pins: $pins,
                region: $region,
                searchEnabled: config.searchEnabled,
                lang: lang,
                search: $search,
                onClose: { showFull = false }
            )
        }
        #endif
        .environment(\.layoutDirection, lang == "he" ? .rightToLeft : .leftToRight)
    }

    private var pinItems: [PinItem] {
        pins.enumerated().map { PinItem(id: $0.offset, place: $0.element) }
    }

    private func loadSrc() async {
        var next = config.pins
        guard let url = config.srcURL else {
            pins = next
            fit(next)
            return
        }
        do {
            let (data, _) = try await URLSession.shared.data(from: url)
            let text = String(data: data, encoding: .utf8) ?? ""
            let more: [Place]
            if url.pathExtension.lowercased() == "json" || text.trimmingCharacters(in: .whitespacesAndNewlines).hasPrefix("{") {
                more = try GeoParsers.parseGeoJSON(text)
            } else {
                more = GeoParsers.parseKml(text)
            }
            next.append(contentsOf: more)
        } catch {
            // keep attr pins
        }
        pins = next
        fit(next)
    }

    private func fit(_ list: [Place]) {
        guard let first = list.first else { return }
        if list.count == 1 {
            region = MKCoordinateRegion(
                center: CLLocationCoordinate2D(latitude: first.lat, longitude: first.lon),
                span: MKCoordinateSpan(latitudeDelta: 0.15, longitudeDelta: 0.15)
            )
        } else {
            let lats = list.map(\.lat)
            let lons = list.map(\.lon)
            let minLat = lats.min()!, maxLat = lats.max()!
            let minLon = lons.min()!, maxLon = lons.max()!
            region = MKCoordinateRegion(
                center: CLLocationCoordinate2D(
                    latitude: (minLat + maxLat) / 2,
                    longitude: (minLon + maxLon) / 2
                ),
                span: MKCoordinateSpan(
                    latitudeDelta: max(0.2, (maxLat - minLat) * 1.4),
                    longitudeDelta: max(0.2, (maxLon - minLon) * 1.4)
                )
            )
        }
    }
}

private struct PinItem: Identifiable {
    var id: Int
    var place: Place
    var coordinate: CLLocationCoordinate2D {
        CLLocationCoordinate2D(latitude: place.lat, longitude: place.lon)
    }
}

private struct MapFullscreen: View {
    @Binding var pins: [Place]
    @Binding var region: MKCoordinateRegion
    var searchEnabled: Bool
    var lang: String
    @Binding var search: String
    var onClose: () -> Void

    private var pinItems: [PinItem] {
        pins.enumerated().map { PinItem(id: $0.offset, place: $0.element) }
    }

    var body: some View {
        NavigationView {
            VStack(spacing: 0) {
                if searchEnabled {
                    HStack {
                        TextField(lang == "he" ? "חיפוש…" : "Search…", text: $search)
                            .textFieldStyle(RoundedBorderTextFieldStyle())
                        Button("Go") {
                            Task { await runSearch() }
                        }
                    }
                    .padding(8)
                }
                Map(coordinateRegion: $region, annotationItems: pinItems) { item in
                    MapMarker(coordinate: item.coordinate, tint: .red)
                }
                Text("© Apple Maps / OSM · Open-Meteo geocoding")
                    .font(.caption2)
                    .foregroundColor(.secondary)
                    .padding(6)
            }
            .navigationTitle("Map")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Close", action: onClose)
                }
            }
        }
        .environment(\.layoutDirection, lang == "he" ? .rightToLeft : .leftToRight)
    }

    private func runSearch() async {
        guard let hit = try? await OpenMeteo.geocode(query: search, lang: lang).first else { return }
        pins.append(hit)
        region = MKCoordinateRegion(
            center: CLLocationCoordinate2D(latitude: hit.lat, longitude: hit.lon),
            span: MKCoordinateSpan(latitudeDelta: 0.08, longitudeDelta: 0.08)
        )
    }
}

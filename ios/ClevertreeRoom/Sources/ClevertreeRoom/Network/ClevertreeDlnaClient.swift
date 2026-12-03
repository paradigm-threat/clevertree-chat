#if canImport(UIKit) && !os(watchOS)
import Darwin
import Foundation

struct ClevertreeDlnaServer: Sendable {
    let id: String
    let name: String
    let location: String
    let controlUrl: String
}

enum ClevertreeDlnaClient {
    private static var servers: [String: ClevertreeDlnaServer] = [:]
    private static let lock = NSLock()

    static func discover(timeoutMs: Int) async -> [[String: Any]] {
        lock.lock()
        servers.removeAll()
        lock.unlock()

        await withCheckedContinuation { (cont: CheckedContinuation<Void, Never>) in
            DispatchQueue.global().async {
                Self.ssdpSearch(timeoutMs: timeoutMs)
                cont.resume()
            }
        }

        lock.lock()
        let list = Array(servers.values)
        lock.unlock()
        return list.map { ["id": $0.id, "name": $0.name, "location": $0.location] }
    }

    private static func ssdpSearch(timeoutMs: Int) {
        let message =
            "M-SEARCH * HTTP/1.1\r\n" +
            "HOST: 239.255.255.250:1900\r\n" +
            "MAN: \"ssdp:discover\"\r\n" +
            "MX: 2\r\n" +
            "ST: urn:schemas-upnp-org:device:MediaServer:1\r\n\r\n"
        let fd = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP)
        guard fd >= 0 else { return }
        defer { close(fd) }
        var ttl: Int32 = 2
        setsockopt(fd, IPPROTO_IP, IP_MULTICAST_TTL, &ttl, socklen_t(MemoryLayout.size(ofValue: ttl)))
        var timeout = timeval(tv_sec: 0, tv_usec: 400_000)
        setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, socklen_t(MemoryLayout.size(ofValue: timeout)))

        var addr = sockaddr_in()
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = in_port_t(UInt16(1900).bigEndian)
        addr.sin_addr.s_addr = inet_addr("239.255.255.250")
        message.withCString { cstr in
            let len = strlen(cstr)
            withUnsafePointer(to: &addr) {
                $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { sa in
                    _ = sendto(fd, cstr, len, 0, sa, socklen_t(MemoryLayout<sockaddr_in>.size))
                }
            }
        }

        let deadline = Date().addingTimeInterval(Double(timeoutMs) / 1000.0)
        var buf = [UInt8](repeating: 0, count: 4096)
        while Date() < deadline {
            let n = recv(fd, &buf, buf.count, 0)
            if n <= 0 { continue }
            let text = String(bytes: buf.prefix(n), encoding: .utf8) ?? ""
            if let locLine = text.split(separator: "\r\n").first(where: { $0.lowercased().hasPrefix("location:") }) {
                let loc = locLine.split(separator: ":", maxSplits: 1).last?
                    .trimmingCharacters(in: .whitespaces) ?? ""
                if !loc.isEmpty {
                    let sem = DispatchSemaphore(value: 0)
                    Task {
                        await ingest(location: loc)
                        sem.signal()
                    }
                    _ = sem.wait(timeout: .now() + 3)
                }
            }
        }
    }

    static func browse(serverId: String, objectId: String) async -> [String: Any] {
        lock.lock()
        let server = servers[serverId]
        lock.unlock()
        guard let server else { return ["ok": false, "error": "unknown_server"] }
        let oid = objectId.isEmpty ? "0" : objectId
        let soap = """
        <?xml version="1.0" encoding="utf-8"?>
        <s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">
          <s:Body>
            <u:Browse xmlns:u="urn:schemas-upnp-org:service:ContentDirectory:1">
              <ObjectID>\(oid)</ObjectID>
              <BrowseFlag>BrowseDirectChildren</BrowseFlag>
              <Filter>*</Filter>
              <StartingIndex>0</StartingIndex>
              <RequestedCount>200</RequestedCount>
              <SortCriteria></SortCriteria>
            </u:Browse>
          </s:Body>
        </s:Envelope>
        """
        guard let url = URL(string: server.controlUrl) else {
            return ["ok": false, "error": "bad_control_url"]
        }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("text/xml; charset=\"utf-8\"", forHTTPHeaderField: "Content-Type")
        req.setValue(
            "\"urn:schemas-upnp-org:service:ContentDirectory:1#Browse\"",
            forHTTPHeaderField: "SOAPAction"
        )
        req.httpBody = Data(soap.utf8)
        do {
            let (data, _) = try await URLSession.shared.data(for: req)
            let resp = String(data: data, encoding: .utf8) ?? ""
            let result = extractTag(resp, "Result") ?? resp
            let decoded = unescape(result)
            var entries: [[String: Any]] = []
            for m in matches(decoded, pattern: #"<container\b([^>]*)>(.*?)</container>"#) {
                guard let id = attr(m.0, "id") else { continue }
                let title = extractTag(m.1, "title") ?? id
                entries.append([
                    "id": id, "name": title, "kind": "container", "path": id, "isDir": true,
                ])
            }
            for m in matches(decoded, pattern: #"<item\b([^>]*)>(.*?)</item>"#) {
                guard let id = attr(m.0, "id") else { continue }
                let title = extractTag(m.1, "title") ?? id
                guard let http = extractResHttp(m.1) else { continue }
                let clazz = extractTag(m.1, "class") ?? ""
                if !clazz.lowercased().contains("video"), !looksVideo(http) { continue }
                entries.append([
                    "id": id, "name": title, "kind": "file", "path": id,
                    "httpUrl": http, "dlna_http": http, "isDir": false,
                ])
            }
            return [
                "ok": true,
                "path": oid,
                "parent": oid == "0" ? NSNull() : "0",
                "entries": entries,
            ]
        } catch {
            return ["ok": false, "error": error.localizedDescription]
        }
    }

    static func open(serverId: String, objectId: String?, httpUrl: String?) async -> [String: Any] {
        if let httpUrl, httpUrl.hasPrefix("http") {
            return [
                "ok": true,
                "src": httpUrl,
                "dlna_http": httpUrl,
                "title": URL(string: httpUrl)?.lastPathComponent ?? "video",
                "locator": objectId ?? httpUrl,
                "network": [
                    "kind": "dlna",
                    "locator": objectId ?? "",
                    "dlna_http": httpUrl,
                ],
            ]
        }
        return ["ok": false, "error": "no_http_url"]
    }

    private static func ingest(location: String) async {
        guard let url = URL(string: location) else { return }
        do {
            let (data, _) = try await URLSession.shared.data(from: url)
            let xml = String(data: data, encoding: .utf8) ?? ""
            let name = extractTag(xml, "friendlyName") ?? "MediaServer"
            guard let control = contentDirectoryControlURL(xml: xml, location: location) else { return }
            let id = "dlna-" + String(abs(location.hashValue), radix: 16)
            let server = ClevertreeDlnaServer(id: id, name: name, location: location, controlUrl: control)
            lock.lock()
            servers[id] = server
            lock.unlock()
        } catch {}
    }

    private static func contentDirectoryControlURL(xml: String, location: String) -> String? {
        guard let base = URL(string: location) else { return nil }
        for m in matches(xml, pattern: #"<service>(.*?)</service>"#) {
            let body = m.1.isEmpty ? m.0 : m.1
            let type = extractTag(body, "serviceType") ?? ""
            guard type.contains("ContentDirectory") else { continue }
            guard let ctrlRaw = extractTag(body, "controlURL") else { continue }
            let ctrl = ctrlRaw
            if ctrl.hasPrefix("http") { return ctrl }
            if ctrl.hasPrefix("/") {
                let port = base.port.map { ":\($0)" } ?? ""
                return "\(base.scheme ?? "http")://\(base.host ?? "")\(port)\(ctrl)"
            }
            return base.deletingLastPathComponent().appendingPathComponent(ctrl).absoluteString
        }
        return nil
    }

    private static func extractTag(_ xml: String, _ local: String) -> String? {
        let pattern = "<(?:[^:>]+:)?\(local)\\b[^>]*>(.*?)</(?:[^:>]+:)?\(local)>"
        return matches(xml, pattern: pattern).first.map { $0.1.isEmpty ? $0.0 : $0.1 }
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
    }

    private static func extractResHttp(_ body: String) -> String? {
        matches(body, pattern: #"<res\b[^>]*>(https?://[^<]+)</res>"#).first.map { $0.1.isEmpty ? $0.0 : $0.1 }
    }

    private static func attr(_ attrs: String, _ name: String) -> String? {
        matches(attrs, pattern: #"\#(name)\s*=\s*"([^"]+)""#).first.map { $0.1 }
    }

    private static func unescape(_ s: String) -> String {
        s.replacingOccurrences(of: "&lt;", with: "<")
            .replacingOccurrences(of: "&gt;", with: ">")
            .replacingOccurrences(of: "&quot;", with: "\"")
            .replacingOccurrences(of: "&apos;", with: "'")
            .replacingOccurrences(of: "&amp;", with: "&")
    }

    private static func looksVideo(_ url: String) -> Bool {
        let p = url.lowercased()
        return [".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v", ".ts"].contains { p.contains($0) }
    }

    /// Returns (group1, group2) for each match.
    private static func matches(_ text: String, pattern: String) -> [(String, String)] {
        guard let re = try? NSRegularExpression(
            pattern: pattern,
            options: [.caseInsensitive, .dotMatchesLineSeparators]
        ) else { return [] }
        let range = NSRange(text.startIndex..<text.endIndex, in: text)
        return re.matches(in: text, range: range).compactMap { m in
            guard m.numberOfRanges >= 2, let r1 = Range(m.range(at: 1), in: text) else { return nil }
            if m.numberOfRanges >= 3, let r2 = Range(m.range(at: 2), in: text) {
                return (String(text[r1]), String(text[r2]))
            }
            return (String(text[r1]), "")
        }
    }
}
#endif

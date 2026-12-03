#if canImport(UIKit) && !os(watchOS)
import Foundation
#if canImport(AMSMB2)
import AMSMB2
#endif

/// SMB browse/open via AMSMB2 when linked; otherwise returns auth/unavailable errors.
enum ClevertreeSmbClient {
    private static var sessions: [String: Any] = [:]
    private static let lock = NSLock()
    private static let videoExt: Set<String> = [
        "mp4", "m4v", "webm", "mkv", "mov", "avi", "ts", "m2ts", "mpg", "mpeg", "wmv", "flv", "ogv",
    ]

    struct Parsed {
        let host: String
        let share: String
        let path: String
    }

    static func parseLocator(_ locator: String) -> Parsed? {
        let pattern = #"^smb://([^/]+)/([^/]+)(/.*)?$"#
        guard let re = try? NSRegularExpression(pattern: pattern, options: .caseInsensitive),
              let m = re.firstMatch(in: locator, range: NSRange(locator.startIndex..., in: locator)),
              let h = Range(m.range(at: 1), in: locator),
              let s = Range(m.range(at: 2), in: locator)
        else { return nil }
        let path: String
        if m.numberOfRanges >= 4, let p = Range(m.range(at: 3), in: locator), !locator[p].isEmpty {
            path = String(locator[p])
        } else {
            path = "/"
        }
        return Parsed(host: String(locator[h]), share: String(locator[s]), path: path)
    }

    static func connect(
        host: String,
        share: String,
        username: String,
        password: String,
        label: String,
        connectionId: String?
    ) async -> [String: Any] {
        #if canImport(AMSMB2)
        let id = connectionId ?? "smb-" + UUID().uuidString.prefix(8)
        guard let url = URL(string: "smb://\(host)") else {
            return ["ok": false, "error": "bad_host"]
        }
        let manager = SMB2Manager(url: url, username: username.isEmpty ? "guest" : username, password: password)
        do {
            try await manager.connectShare(share)
            lock.lock()
            sessions[String(id)] = manager
            lock.unlock()
            ClevertreeKeychain.save(account: String(id), password: "\(username)\n\(password)\n\(host)\n\(share)\n\(label)")
            return [
                "ok": true,
                "connectionId": String(id),
                "label": label,
                "host": host,
                "share": share,
            ]
        } catch {
            return ["ok": false, "error": error.localizedDescription]
        }
        #else
        _ = (host, share, username, password, label, connectionId)
        return ["ok": false, "error": "smb_unavailable", "detail": "AMSMB2 not linked"]
        #endif
    }

    static func connectSaved(connectionId: String) async -> [String: Any] {
        #if canImport(AMSMB2)
        lock.lock()
        let existing = sessions[connectionId] != nil
        lock.unlock()
        if existing { return ["ok": true, "connectionId": connectionId] }
        guard let blob = ClevertreeKeychain.load(account: connectionId) else {
            return ["ok": false, "error": "unknown_share"]
        }
        let parts = blob.split(separator: "\n", omittingEmptySubsequences: false).map(String.init)
        guard parts.count >= 4 else { return ["ok": false, "error": "bad_cred"] }
        return await connect(
            host: parts[2],
            share: parts[3],
            username: parts[0],
            password: parts[1],
            label: parts.count > 4 ? parts[4] : parts[2],
            connectionId: connectionId
        )
        #else
        return ["ok": false, "error": "smb_unavailable"]
        #endif
    }

    static func listDir(connectionId: String, path: String) async -> [String: Any] {
        #if canImport(AMSMB2)
        lock.lock()
        let manager = sessions[connectionId] as? SMB2Manager
        lock.unlock()
        guard let manager else { return ["ok": false, "error": "not_connected"] }
        let norm = normalize(path)
        do {
            let files = try await manager.contentsOfDirectory(atPath: norm == "/" ? "" : String(norm.dropFirst()))
            var entries: [[String: Any]] = []
            for f in files {
                let name = f.name
                if name == "." || name == ".." { continue }
                let child = norm == "/" ? "/\(name)" : "\(norm)/\(name)"
                if f.isDirectory {
                    entries.append(["name": name, "kind": "dir", "path": child, "isDir": true])
                } else {
                    let ext = (name as NSString).pathExtension.lowercased()
                    guard videoExt.contains(ext) else { continue }
                    let locator = await locator(connectionId: connectionId, path: child)
                    entries.append([
                        "name": name, "kind": "file", "path": child, "locator": locator, "isDir": false,
                    ])
                }
            }
            let parent: Any = (norm == "/" || norm.isEmpty) ? NSNull() : (norm as NSString).deletingLastPathComponent
            return ["ok": true, "path": norm, "parent": parent, "entries": entries]
        } catch {
            return ["ok": false, "error": error.localizedDescription]
        }
        #else
        return ["ok": false, "error": "smb_unavailable"]
        #endif
    }

    static func open(connectionId: String, path: String) async -> [String: Any] {
        #if canImport(AMSMB2)
        lock.lock()
        let manager = sessions[connectionId] as? SMB2Manager
        lock.unlock()
        guard let manager else { return ["ok": false, "error": "not_connected"] }
        let norm = normalize(path)
        let remote = String(norm.dropFirst())
        do {
            let tmp = FileManager.default.temporaryDirectory
                .appendingPathComponent("ct-smb-\(UUID().uuidString)")
            try await manager.downloadItem(atPath: remote, to: tmp)
            let token = UUID().uuidString.replacingOccurrences(of: "-", with: "").prefix(16)
            let source = FileStreamSource(url: tmp, type: guessType(norm))
            let src = try ClevertreeLocalHttpProxy.shared.register(token: String(token), source: source)
            let loc = await locator(connectionId: connectionId, path: norm)
            return [
                "ok": true,
                "src": src,
                "title": (norm as NSString).lastPathComponent,
                "locator": loc,
                "network": ["kind": "smb", "locator": loc, "dlna_http": NSNull()],
            ]
        } catch {
            return ["ok": false, "error": error.localizedDescription]
        }
        #else
        return ["ok": false, "error": "smb_unavailable"]
        #endif
    }

    static func openLocator(_ locator: String) async -> [String: Any] {
        guard let parsed = parseLocator(locator) else {
            return ["ok": false, "error": "bad_locator"]
        }
        #if canImport(AMSMB2)
        lock.lock()
        let existingId = sessions.keys.first
        lock.unlock()
        if let existingId {
            return await open(connectionId: existingId, path: parsed.path)
        }
        let trial = "smb-peer-\(parsed.host.hashValue)"
        let connected = await connectSaved(connectionId: trial)
        if connected["ok"] as? Bool == true {
            return await open(connectionId: trial, path: parsed.path)
        }
        let guest = await connect(
            host: parsed.host,
            share: parsed.share,
            username: "",
            password: "",
            label: "\(parsed.host)/\(parsed.share)",
            connectionId: trial
        )
        if guest["ok"] as? Bool == true {
            return await open(connectionId: trial, path: parsed.path)
        }
        return ["ok": false, "error": "auth_required"]
        #else
        _ = parsed
        return ["ok": false, "error": "smb_unavailable"]
        #endif
    }

    static func forget(connectionId: String) {
        lock.lock()
        sessions.removeValue(forKey: connectionId)
        lock.unlock()
        ClevertreeKeychain.delete(account: connectionId)
    }

    private static func locator(connectionId: String, path: String) async -> String {
        #if canImport(AMSMB2)
        if let blob = ClevertreeKeychain.load(account: connectionId) {
            let parts = blob.split(separator: "\n", omittingEmptySubsequences: false).map(String.init)
            if parts.count >= 4 {
                let p = normalize(path).dropFirst()
                return "smb://\(parts[2])/\(parts[3])/\(p)"
            }
        }
        #endif
        return "smb://host/share\(normalize(path))"
    }

    private static func normalize(_ path: String) -> String {
        var p = path.replacingOccurrences(of: "\\", with: "/")
        if !p.hasPrefix("/") { p = "/" + p }
        while p.contains("//") { p = p.replacingOccurrences(of: "//", with: "/") }
        if p.count > 1, p.hasSuffix("/") { p = String(p.dropLast()) }
        return p
    }

    private static func guessType(_ path: String) -> String {
        switch (path as NSString).pathExtension.lowercased() {
        case "mp4", "m4v": return "video/mp4"
        case "webm": return "video/webm"
        case "mkv": return "video/x-matroska"
        case "mov": return "video/quicktime"
        default: return "application/octet-stream"
        }
    }

    final class FileStreamSource: ClevertreeLocalHttpProxy.StreamSource {
        let url: URL
        let type: String
        var contentLength: Int64 {
            (try? FileManager.default.attributesOfItem(atPath: url.path)[.size] as? NSNumber)?.int64Value ?? -1
        }
        var contentType: String { type }
        init(url: URL, type: String) {
            self.url = url
            self.type = type
        }
        func openStream(offset: Int64) throws -> InputStream {
            guard let handle = try? FileHandle(forReadingFrom: url) else {
                throw URLError(.cannotOpenFile)
            }
            if offset > 0 {
                try handle.seek(toOffset: UInt64(offset))
            }
            // Bridge FileHandle → InputStream via remaining Data for simplicity on Range slices.
            let data = handle.readDataToEndOfFile()
            try? handle.close()
            return InputStream(data: data)
        }
    }
}
#endif

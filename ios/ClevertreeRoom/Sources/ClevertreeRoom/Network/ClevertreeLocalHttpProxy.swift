#if canImport(UIKit) && !os(watchOS)
import Foundation
import Network

/// Loopback Range-capable HTTP proxy for WebView video (SMB streams).
final class ClevertreeLocalHttpProxy {
    static let shared = ClevertreeLocalHttpProxy()

    protocol StreamSource: AnyObject {
        var contentLength: Int64 { get }
        var contentType: String { get }
        func openStream(offset: Int64) throws -> InputStream
    }

    private var listener: NWListener?
    private(set) var port: UInt16 = 0
    private var sources: [String: StreamSource] = [:]
    private let lock = NSLock()
    private let queue = DispatchQueue(label: "chat.clevertree.http-proxy")

    func ensureStarted() throws -> UInt16 {
        lock.lock()
        defer { lock.unlock() }
        if listener != nil, port > 0 { return port }
        let params = NWParameters.tcp
        params.allowLocalEndpointReuse = true
        let listener = try NWListener(using: params, on: .any)
        listener.newConnectionHandler = { [weak self] conn in
            self?.handle(conn)
        }
        let sem = DispatchSemaphore(value: 0)
        var err: Error?
        listener.stateUpdateHandler = { state in
            if case .ready = state { sem.signal() }
            if case let .failed(e) = state {
                err = e
                sem.signal()
            }
        }
        listener.start(queue: queue)
        _ = sem.wait(timeout: .now() + 2)
        if let err { throw err }
        guard let nwPort = listener.port else { throw URLError(.cannotConnectToHost) }
        self.listener = listener
        self.port = nwPort.rawValue
        return self.port
    }

    func register(token: String, source: StreamSource) throws -> String {
        let p = try ensureStarted()
        lock.lock()
        sources[token] = source
        lock.unlock()
        return "http://127.0.0.1:\(p)/n/\(token)/media"
    }

    func unregister(token: String) {
        lock.lock()
        sources.removeValue(forKey: token)
        lock.unlock()
    }

    func stop() {
        lock.lock()
        listener?.cancel()
        listener = nil
        port = 0
        sources.removeAll()
        lock.unlock()
    }

    private func handle(_ connection: NWConnection) {
        connection.start(queue: queue)
        receiveHeader(connection, buffer: Data())
    }

    private func receiveHeader(_ connection: NWConnection, buffer: Data) {
        connection.receive(minimumIncompleteLength: 1, maximumLength: 64 * 1024) { [weak self] data, _, _, error in
            guard let self else { return }
            if let error {
                connection.cancel()
                return
            }
            var buf = buffer
            if let data { buf.append(data) }
            guard let range = buf.range(of: Data("\r\n\r\n".utf8)) else {
                self.receiveHeader(connection, buffer: buf)
                return
            }
            let head = String(data: buf.subdata(in: buf.startIndex..<range.lowerBound), encoding: .isoLatin1) ?? ""
            let lines = head.split(separator: "\r\n", omittingEmptySubsequences: false)
            guard let first = lines.first else {
                connection.cancel()
                return
            }
            let parts = first.split(separator: " ")
            guard parts.count >= 2 else {
                connection.cancel()
                return
            }
            let method = String(parts[0])
            let path = String(parts[1])
            var headers: [String: String] = [:]
            for line in lines.dropFirst() {
                if let i = line.firstIndex(of: ":") {
                    let k = line[..<i].trimmingCharacters(in: .whitespaces).lowercased()
                    let v = line[line.index(after: i)...].trimmingCharacters(in: .whitespaces)
                    headers[k] = String(v)
                }
            }
            self.serve(connection: connection, method: method, path: path, headers: headers)
        }
    }

    private func serve(connection: NWConnection, method: String, path: String, headers: [String: String]) {
        guard let m = path.range(of: #"^/n/([^/]+)/"#, options: .regularExpression) else {
            send(connection, status: 404, reason: "Not Found", headers: [:], body: Data())
            return
        }
        let tokenPart = String(path[m])
        let token = tokenPart.split(separator: "/").dropFirst().first.map(String.init) ?? ""
        lock.lock()
        let source = sources[token]
        lock.unlock()
        guard let source else {
            send(connection, status: 404, reason: "Not Found", headers: [:], body: Data())
            return
        }
        let length = source.contentLength
        let type = source.contentType
        let headOnly = method == "HEAD"
        if let range = headers["range"], range.hasPrefix("bytes="), length >= 0 {
            let spec = String(range.dropFirst("bytes=".count))
            let bounds = spec.split(separator: "-", maxSplits: 1)
            let start = Int64(bounds.first ?? "0") ?? 0
            let end: Int64 =
                bounds.count > 1 && !bounds[1].isEmpty
                ? min(Int64(bounds[1]) ?? (length - 1), length - 1)
                : (length - 1)
            let contentLen = end - start + 1
            var hdr: [String: String] = [
                "Content-Type": type,
                "Accept-Ranges": "bytes",
                "Content-Range": "bytes \(start)-\(end)/\(length)",
                "Content-Length": "\(contentLen)",
                "Connection": "close",
            ]
            if headOnly {
                send(connection, status: 206, reason: "Partial Content", headers: hdr, body: Data())
                return
            }
            do {
                let stream = try source.openStream(offset: start)
                sendStream(connection, status: 206, reason: "Partial Content", headers: hdr, stream: stream, count: contentLen)
            } catch {
                send(connection, status: 500, reason: "Error", headers: [:], body: Data())
            }
        } else {
            var hdr: [String: String] = [
                "Content-Type": type,
                "Accept-Ranges": "bytes",
                "Connection": "close",
            ]
            if length >= 0 { hdr["Content-Length"] = "\(length)" }
            if headOnly {
                send(connection, status: 200, reason: "OK", headers: hdr, body: Data())
                return
            }
            do {
                let stream = try source.openStream(offset: 0)
                sendStream(connection, status: 200, reason: "OK", headers: hdr, stream: stream, count: length >= 0 ? length : Int64.max)
            } catch {
                send(connection, status: 500, reason: "Error", headers: [:], body: Data())
            }
        }
    }

    private func send(connection: NWConnection, status: Int, reason: String, headers: [String: String], body: Data) {
        var msg = "HTTP/1.1 \(status) \(reason)\r\n"
        for (k, v) in headers { msg += "\(k): \(v)\r\n" }
        if headers["Content-Length"] == nil {
            msg += "Content-Length: \(body.count)\r\n"
        }
        msg += "\r\n"
        var data = Data(msg.utf8)
        data.append(body)
        connection.send(content: data, completion: .contentProcessed { _ in
            connection.cancel()
        })
    }

    private func sendStream(
        connection: NWConnection,
        status: Int,
        reason: String,
        headers: [String: String],
        stream: InputStream,
        count: Int64
    ) {
        var msg = "HTTP/1.1 \(status) \(reason)\r\n"
        for (k, v) in headers { msg += "\(k): \(v)\r\n" }
        msg += "\r\n"
        connection.send(content: Data(msg.utf8), completion: .contentProcessed { [weak self] _ in
            self?.pump(connection, stream: stream, remaining: count)
        })
    }

    private func pump(_ connection: NWConnection, stream: InputStream, remaining: Int64) {
        if remaining <= 0 {
            stream.close()
            connection.cancel()
            return
        }
        if stream.streamStatus == .notOpen { stream.open() }
        let chunk = min(Int(remaining), 64 * 1024)
        var buf = [UInt8](repeating: 0, count: chunk)
        let n = stream.read(&buf, maxLength: chunk)
        if n <= 0 {
            stream.close()
            connection.cancel()
            return
        }
        let data = Data(buf.prefix(n))
        connection.send(content: data, completion: .contentProcessed { [weak self] _ in
            self?.pump(connection, stream: stream, remaining: remaining - Int64(n))
        })
    }
}
#endif

#if canImport(UIKit) && !os(watchOS)
import Foundation
import Network

/// UDP multicast watch-together bridge (parity with Android ClevertreeLan).
final class ClevertreeLanBridge {
    static let shared = ClevertreeLanBridge()
    static let port: UInt16 = 38472
    static let group = "239.255.77.88"

    private var connection: NWConnectionGroup?
    private weak var webView: AnyObject?
    private let queue = DispatchQueue(label: "chat.clevertree.lan")
    private var deliver: ((String) -> Void)?

    func attach(deliverTo: @escaping (String) -> Void) {
        deliver = deliverTo
    }

    func start() {
        if connection != nil { return }
        guard let multicast = try? NWMulticastGroup(for: [
            .hostPort(host: NWEndpoint.Host(Self.group), port: NWEndpoint.Port(rawValue: Self.port)!),
        ]) else { return }
        let params = NWParameters.udp
        params.allowLocalEndpointReuse = true
        let group = NWConnectionGroup(with: multicast, using: params)
        group.setReceiveHandler { [weak self] _, content, _ in
            guard let content, let text = String(data: content, encoding: .utf8) else { return }
            self?.deliver?(text)
        }
        group.stateUpdateHandler = { _ in }
        group.start(queue: queue)
        connection = group
    }

    func stop() {
        connection?.cancel()
        connection = nil
    }

    func send(_ json: String) {
        guard let data = json.data(using: .utf8) else { return }
        if connection == nil { start() }
        connection?.send(content: data) { _ in }
    }
}
#endif

#if canImport(UIKit) && !os(watchOS)
import Foundation
import WebKit

/// WKScriptMessageHandler for network-library.js (`clevertreeNetwork`) + LAN inject.
@MainActor
final class ClevertreeNetworkHandler: NSObject, WKScriptMessageHandler {
    weak var webView: WKWebView?

    func attach(to configuration: WKWebViewConfiguration) {
        configuration.userContentController.add(self, name: "clevertreeNetwork")
        configuration.userContentController.add(self, name: "clevertreeLan")
        let boot = """
        (function(){
          if (!window.ClevertreeNativeNetwork) {
            window.ClevertreeNativeNetwork = {
              available: function(){ return true; }
            };
          }
        })();
        """
        let script = WKUserScript(source: boot, injectionTime: .atDocumentStart, forMainFrameOnly: true)
        configuration.userContentController.addUserScript(script)
    }

    func userContentController(
        _ userContentController: WKUserContentController,
        didReceive message: WKScriptMessage
    ) {
        if message.name == "clevertreeLan" {
            guard let body = message.body as? [String: Any],
                  let op = body["op"] as? String
            else { return }
            switch op {
            case "start": ClevertreeLanBridge.shared.start()
            case "stop": ClevertreeLanBridge.shared.stop()
            case "send":
                if let json = body["json"] as? String { ClevertreeLanBridge.shared.send(json) }
            default: break
            }
            return
        }

        guard message.name == "clevertreeNetwork",
              let body = message.body as? [String: Any],
              let method = body["method"] as? String,
              let reqId = body["reqId"] as? String
        else { return }
        let args = body["args"] as? [String: Any] ?? [:]
        Task { await handle(reqId: reqId, method: method, args: args) }
    }

    func bindWebView(_ webView: WKWebView) {
        self.webView = webView
        ClevertreeLanBridge.shared.attach { [weak self] json in
            Task { @MainActor in
                self?.deliverLan(json)
            }
        }
    }

    private func deliverLan(_ json: String) {
        guard let webView else { return }
        let quoted = json
            .replacingOccurrences(of: "\\", with: "\\\\")
            .replacingOccurrences(of: "'", with: "\\'")
        let js =
            "(function(){try{var W=window.ClevertreeWatchTogether;" +
            "if(W&&W.onLanMessage){W.onLanMessage('\(quoted)');}}catch(e){}})();"
        webView.evaluateJavaScript(js, completionHandler: nil)
    }

    private func deliver(reqId: String, result: [String: Any]) {
        guard let webView,
              let data = try? JSONSerialization.data(withJSONObject: result),
              let json = String(data: data, encoding: .utf8)
        else { return }
        let qId = reqId.replacingOccurrences(of: "\\", with: "\\\\").replacingOccurrences(of: "\"", with: "\\\"")
        let qJson = json.replacingOccurrences(of: "\\", with: "\\\\").replacingOccurrences(of: "\"", with: "\\\"")
        // Prefer JSON.parse with properly escaped string via base64 to avoid quote hell
        let b64 = Data(json.utf8).base64EncodedString()
        let js =
            "(function(){try{var N=window.ClevertreeNetworkLibrary;" +
            "var raw=atob('\(b64)');var obj=JSON.parse(raw);" +
            "if(N&&N.onNativeResult){N.onNativeResult(\"\(qId)\",obj);}}catch(e){}})();"
        webView.evaluateJavaScript(js, completionHandler: nil)
        _ = qJson
    }

    private func handle(reqId: String, method: String, args: [String: Any]) async {
        let result: [String: Any]
        switch method {
        case "smbConnect":
            result = await ClevertreeSmbClient.connect(
                host: args["host"] as? String ?? "",
                share: args["share"] as? String ?? "",
                username: args["username"] as? String ?? "",
                password: args["password"] as? String ?? "",
                label: args["label"] as? String ?? "",
                connectionId: nil
            )
        case "smbConnectSaved":
            result = await ClevertreeSmbClient.connectSaved(connectionId: args["connectionId"] as? String ?? "")
        case "smbListDir":
            result = await ClevertreeSmbClient.listDir(
                connectionId: args["connectionId"] as? String ?? "",
                path: args["path"] as? String ?? "/"
            )
        case "smbOpen":
            result = await ClevertreeSmbClient.open(
                connectionId: args["connectionId"] as? String ?? "",
                path: args["path"] as? String ?? ""
            )
        case "smbForget":
            ClevertreeSmbClient.forget(connectionId: args["connectionId"] as? String ?? "")
            result = ["ok": true]
        case "networkOpenLocator":
            let kind = args["kind"] as? String ?? ""
            if kind == "smb" {
                result = await ClevertreeSmbClient.openLocator(args["locator"] as? String ?? "")
            } else if kind == "dlna" {
                result = await ClevertreeDlnaClient.open(
                    serverId: args["serverId"] as? String ?? "",
                    objectId: args["locator"] as? String,
                    httpUrl: args["dlna_http"] as? String
                )
            } else {
                result = ["ok": false, "error": "bad_kind"]
            }
        case "dlnaDiscover":
            let servers = await ClevertreeDlnaClient.discover(timeoutMs: args["timeoutMs"] as? Int ?? 4000)
            result = ["ok": true, "servers": servers]
        case "dlnaBrowse":
            result = await ClevertreeDlnaClient.browse(
                serverId: args["serverId"] as? String ?? "",
                objectId: args["objectId"] as? String ?? "0"
            )
        case "dlnaOpen":
            result = await ClevertreeDlnaClient.open(
                serverId: args["serverId"] as? String ?? "",
                objectId: args["objectId"] as? String,
                httpUrl: (args["httpUrl"] as? String) ?? (args["dlna_http"] as? String)
            )
        case "networkClose":
            ClevertreeLocalHttpProxy.shared.stop()
            result = ["ok": true]
        default:
            result = ["ok": false, "error": "unknown_method"]
        }
        await MainActor.run { deliver(reqId: reqId, result: result) }
    }
}
#endif

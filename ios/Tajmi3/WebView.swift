import SwiftUI
import UniformTypeIdentifiers
import WebKit

/// The same app page as Android and Windows (web/index.html), served from the app bundle
/// on a private scheme so its saved data (localStorage / IndexedDB) stays on this iPhone.
struct WebView: UIViewRepresentable {
    static let scheme = "tajmi3web"
    static let start = URL(string: "\(scheme)://app/index.html")!

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeUIView(context: Context) -> WKWebView {
        let cfg = WKWebViewConfiguration()
        cfg.setURLSchemeHandler(BundleSchemeHandler(), forURLScheme: Self.scheme)
        cfg.websiteDataStore = .default()
        cfg.allowsInlineMediaPlayback = true
        cfg.preferences.javaScriptCanOpenWindowsAutomatically = false

        let uc = cfg.userContentController
        uc.add(WeakHandler(context.coordinator), name: "tajmi")
        let build = Bundle.main.infoDictionary?["CFBundleVersion"] as? String ?? ""
        let short = Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? ""
        let live = LiveController.shared.enabled
        uc.addUserScript(WKUserScript(
            source: "window.__TAJMI_IOS__={version:\(AppModel.lit(short + "." + build)),liveOK:\(live)};",
            injectionTime: .atDocumentStart, forMainFrameOnly: true))
        if let u = Bundle.main.url(forResource: "bridge", withExtension: "js"),
           let js = try? String(contentsOf: u, encoding: .utf8) {
            uc.addUserScript(WKUserScript(source: js, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        }

        let web = WKWebView(frame: .zero, configuration: cfg)
        // opaque is much cheaper to draw than a see-through web view
        let bg = UIColor(red: 18 / 255, green: 13 / 255, blue: 8 / 255, alpha: 1)
        web.isOpaque = true
        web.backgroundColor = bg
        web.scrollView.backgroundColor = bg
        web.scrollView.contentInsetAdjustmentBehavior = .never   // the page handles safe areas itself (viewport-fit=cover)
        web.allowsBackForwardNavigationGestures = false
        web.navigationDelegate = context.coordinator
        web.uiDelegate = context.coordinator
        web.allowsLinkPreview = false          // no long-press link previews: feels like an app, not a browser
        if #available(iOS 16.4, *) { web.isInspectable = true }
        // back swipe from the right edge (the app is right to left), as in iPhone apps
        let edge = UIScreenEdgePanGestureRecognizer(target: context.coordinator, action: #selector(Coordinator.edgePan(_:)))
        edge.edges = .right
        web.addGestureRecognizer(edge)
        AppModel.shared.web = web
        web.load(URLRequest(url: Self.start))
        return web
    }

    func updateUIView(_ web: WKWebView, context: Context) {}

    @MainActor
    final class Coordinator: NSObject, WKScriptMessageHandler, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
        private var downloads: [ObjectIdentifier: URL] = [:]

        @objc func edgePan(_ g: UIScreenEdgePanGestureRecognizer) {
            let m = AppModel.shared
            guard m.chrome.canBack else { m.swipe = 0; return }
            let dx = -g.translation(in: g.view).x
            switch g.state {
            case .began, .changed:
                let p = max(0.01, min(1, dx / 90))
                if p >= 1 && m.swipe < 1 { UIImpactFeedbackGenerator(style: .light).impactOccurred() }
                m.swipe = p
            case .ended:
                let v = -g.velocity(in: g.view).x
                if dx >= 90 || (dx > 40 && v > 600) { m.back() }
                withAnimation(.spring(response: 0.3, dampingFraction: 0.85)) { m.swipe = 0 }
            default:
                withAnimation(.spring(response: 0.3, dampingFraction: 0.85)) { m.swipe = 0 }
            }
        }

        func userContentController(_ uc: WKUserContentController, didReceive m: WKScriptMessage) {
            guard let b = m.body as? [String: Any], let t = b["t"] as? String else { return }
            let v = b["v"]
            Task { @MainActor in AppModel.shared.handle(t, v) }
        }

        // links to other sites (store pages, the website) open in Safari; files the page saves become a share sheet
        func webView(_ web: WKWebView, decidePolicyFor a: WKNavigationAction, decisionHandler: @escaping @MainActor @Sendable (WKNavigationActionPolicy) -> Void) {
            if a.shouldPerformDownload { decisionHandler(.download); return }
            guard let url = a.request.url, let s = url.scheme?.lowercased() else { decisionHandler(.allow); return }
            if s == WebView.scheme || s == "about" || s == "blob" || s == "data" { decisionHandler(.allow); return }
            if a.targetFrame?.isMainFrame ?? true {
                UIApplication.shared.open(url)
                decisionHandler(.cancel)
                return
            }
            decisionHandler(.allow)
        }

        func webView(_ web: WKWebView, decidePolicyFor r: WKNavigationResponse, decisionHandler: @escaping @MainActor @Sendable (WKNavigationResponsePolicy) -> Void) {
            decisionHandler(r.canShowMIMEType ? .allow : .download)
        }

        func webView(_ web: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) { download.delegate = self }
        func webView(_ web: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) { download.delegate = self }

        func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String, completionHandler: @escaping @MainActor @Sendable (URL?) -> Void) {
            let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
            try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            let url = dir.appendingPathComponent(suggestedFilename.isEmpty ? "tajmi3.json" : suggestedFilename)
            downloads[ObjectIdentifier(download)] = url
            completionHandler(url)
        }

        func downloadDidFinish(_ download: WKDownload) {
            guard let url = downloads.removeValue(forKey: ObjectIdentifier(download)) else { return }
            Task { @MainActor in Self.share(url) }
        }

        func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
            downloads.removeValue(forKey: ObjectIdentifier(download))
        }

        @MainActor static func share(_ url: URL) {
            guard let scene = UIApplication.shared.connectedScenes.first as? UIWindowScene,
                  let root = scene.keyWindow?.rootViewController else { return }
            var top = root
            while let p = top.presentedViewController { top = p }
            let vc = UIActivityViewController(activityItems: [url], applicationActivities: nil)
            vc.popoverPresentationController?.sourceView = top.view
            vc.popoverPresentationController?.sourceRect = CGRect(x: top.view.bounds.midX, y: top.view.bounds.maxY - 80, width: 1, height: 1)
            top.present(vc, animated: true)
        }

        // window.open / target=_blank: open outside
        func webView(_ web: WKWebView, createWebViewWith c: WKWebViewConfiguration, for a: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
            if let url = a.request.url, url.scheme != WebView.scheme { UIApplication.shared.open(url) }
            return nil
        }

        func webView(_ web: WKWebView, didStartProvisionalNavigation n: WKNavigation!) {
            Task { @MainActor in AppModel.shared.pageReloading() }
        }

        // iOS can stop the page's process in the background: load it again
        func webViewWebContentProcessDidTerminate(_ web: WKWebView) {
            Task { @MainActor in AppModel.shared.pageReloading() }
            web.load(URLRequest(url: WebView.start))
        }
    }
}

/// keeps the message handler from holding the coordinator forever
@MainActor
final class WeakHandler: NSObject, WKScriptMessageHandler {
    weak var target: WKScriptMessageHandler?
    init(_ t: WKScriptMessageHandler) { target = t }
    func userContentController(_ uc: WKUserContentController, didReceive m: WKScriptMessage) {
        target?.userContentController(uc, didReceive: m)
    }
}

/// serves web/ from the app bundle at tajmi3web://app/...
@MainActor
final class BundleSchemeHandler: NSObject, WKURLSchemeHandler {
    private let root = Bundle.main.resourceURL!.appendingPathComponent("web", isDirectory: true).standardizedFileURL

    func webView(_ webView: WKWebView, start task: WKURLSchemeTask) {
        guard let url = task.request.url else { return }
        var path = url.path
        if path.isEmpty || path == "/" { path = "/index.html" }
        let file = root.appendingPathComponent(String(path.dropFirst())).standardizedFileURL
        guard file.path.hasPrefix(root.path), let data = try? Data(contentsOf: file) else {
            task.didReceive(HTTPURLResponse(url: url, statusCode: 404, httpVersion: "HTTP/1.1", headerFields: nil)!)
            task.didFinish()
            return
        }
        let mime = UTType(filenameExtension: file.pathExtension)?.preferredMIMEType ?? "application/octet-stream"
        let type = mime.hasPrefix("text/") || mime.contains("javascript") ? mime + "; charset=utf-8" : mime
        task.didReceive(HTTPURLResponse(url: url, statusCode: 200, httpVersion: "HTTP/1.1",
                                        headerFields: ["Content-Type": type, "Content-Length": String(data.count), "Cache-Control": "no-cache"])!)
        task.didReceive(data)
        task.didFinish()
    }

    func webView(_ webView: WKWebView, stop task: WKURLSchemeTask) {}
}

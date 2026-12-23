import SwiftUI
import UIKit
import WebKit
import WidgetKit

/// What the page reports about its own screen, so the native glass tab bar can follow it.
struct Chrome: Equatable {
    struct Tab: Equatable, Hashable { var v: String; var l: String }
    var tabs: [Tab] = []
    var tab = "home"
    var hidden = true       // no pages yet, a sheet, the keyboard or a full-screen picture is open
    var wide = false        // iPad layout: the page keeps its own side rail
    var acc = "#f5a300"
    var onAcc = "#1a1200"   // text colour on the accent (the page's --ai)
    var dark = true
    var canBack = false     // a sheet, a picture or another tab is open: the edge swipe goes back
    var compact = false     // scrolling down: the bar gets smaller, like iOS 26 tab bars
}

@MainActor
final class AppModel: ObservableObject {
    static let shared = AppModel()

    @Published var chrome = Chrome()
    /// 0...1 while the finger drags from the screen edge to go back
    @Published var swipe: CGFloat = 0
    weak var web: WKWebView?
    private var jsReady = false

    var showBar: Bool { !chrome.hidden && !chrome.wide && !chrome.tabs.isEmpty }
    var accent: Color { Color(hex: chrome.acc) ?? .orange }

    // MARK: messages from the page (bridge.js)

    func handle(_ type: String, _ value: Any?) {
        switch type {
        case "state":
            guard let json = value as? String, let snap = Snapshot(json: json) else { return }
            let changed = Store.snapshot != snap
            Store.snapshot = snap
            if changed { WidgetCenter.shared.reloadAllTimelines() }
            let active = UIApplication.shared.applicationState == .active
            Task { await LiveController.shared.sync(snap, canStart: active); self.reportLive() }
        case "chrome":
            guard let o = value as? [String: Any] else { return }
            var c = chrome
            c.tab = o["tab"] as? String ?? c.tab
            c.hidden = (o["hidden"] as? Bool) ?? false
            c.wide = (o["wide"] as? Bool) ?? false
            if let a = o["acc"] as? String, !a.isEmpty { c.acc = a }
            if let a = o["onAcc"] as? String, !a.isEmpty { c.onAcc = a }
            c.dark = (o["dark"] as? Bool) ?? c.dark
            c.canBack = (o["canBack"] as? Bool) ?? false
            c.compact = (o["compact"] as? Bool) ?? false
            if let t = o["tabs"] as? [[String: Any]] {
                c.tabs = t.compactMap { x in (x["v"] as? String).map { Chrome.Tab(v: $0, l: x["l"] as? String ?? "") } }
            }
            if c != chrome {
                withAnimation(.spring(response: 0.38, dampingFraction: 0.82)) { chrome = c }
            }
        case "ready":
            jsReady = true
            deliverPending()
            deliverAsk()
            deliverPage()
        case "hap":
            let ms = (value as? NSNumber)?.doubleValue ?? 10
            UIImpactFeedbackGenerator(style: ms >= 25 ? .medium : .light).impactOccurred()
        case "liveStart":
            Task { await LiveController.shared.sync(Store.snapshot, canStart: true); self.reportLive() }
        case "settings":
            if let u = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(u) }
        default:
            break
        }
    }

    func pageReloading() { jsReady = false }

    /// the Live Activity status, for the account page
    func reportLive() {
        let l = LiveController.shared
        let json = "{\"on\":\(l.on),\"msg\":\(Self.lit(l.status))}"
        js("if(window.TajmiIOS)TajmiIOS.live=\(json)")
    }

    // MARK: calls into the page

    func selectTab(_ v: String) {
        UISelectionFeedbackGenerator().selectionChanged()
        js("window.iosNav&&iosNav(\(Self.lit(v)))")
    }

    /// amounts added through Siri: logged by the page like amounts from the watch
    func deliverPending() {
        let list = Store.pending
        guard jsReady, !list.isEmpty,
              let data = try? JSONEncoder().encode(list), let json = String(data: data, encoding: .utf8) else { return }
        web?.evaluateJavaScript("window.iosPending?iosPending(\(json)):false") { r, _ in
            if (r as? Bool) == true || (r as? NSNumber)?.boolValue == true {
                Task { @MainActor in Store.dropPending(list.count) }
            }
        }
    }

    /// the page's own back step (closes a picture or sheet, else goes to the home tab)
    func back() {
        UIImpactFeedbackGenerator(style: .light).impactOccurred()
        js("window.onBack&&onBack()")
    }

    /// tajmi3://page/<id> from a widget opens that page
    private var wantPage: Int?
    func open(_ url: URL) {
        guard url.host == "page", let id = Int(url.lastPathComponent) else { return }
        wantPage = id
        deliverPage()
    }

    func deliverPage() {
        guard jsReady, let id = wantPage else { return }
        web?.evaluateJavaScript("window.iosPage?iosPage(\(id)):false") { [weak self] r, _ in
            if (r as? Bool) == true || (r as? NSNumber)?.boolValue == true {
                Task { @MainActor in self?.wantPage = nil }
            }
        }
    }

    func ask(_ q: String) {
        Store.ask = q
        deliverAsk()
    }

    func deliverAsk() {
        guard jsReady, let q = Store.ask, !q.isEmpty else { return }
        web?.evaluateJavaScript("window.iosAsk?iosAsk(\(Self.lit(q))):false") { r, _ in
            if (r as? Bool) == true || (r as? NSNumber)?.boolValue == true {
                Task { @MainActor in Store.ask = nil }
            }
        }
    }

    func becameActive() {
        Task { await LiveController.shared.sync(Store.snapshot, canStart: true); self.reportLive() }
        deliverPending()
        deliverAsk()
        js("window.onAppResume&&onAppResume()")
    }

    private func js(_ code: String) { web?.evaluateJavaScript(code, completionHandler: nil) }

    /// a JavaScript string literal
    static func lit(_ s: String) -> String {
        let data = try? JSONSerialization.data(withJSONObject: [s])
        let arr = data.flatMap { String(data: $0, encoding: .utf8) } ?? "[\"\"]"
        return String(arr.dropFirst().dropLast())
    }
}

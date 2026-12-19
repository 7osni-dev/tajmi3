import Foundation

/// Shared with the widget extension through the App Group (if the installer kept it).
let appGroup = "group.com.tajmi3.app"

/// One savings page as the widgets show it
struct PageInfo: Codable, Equatable, Hashable {
    var id: Int
    var name: String
    var saved: Double
    var target: Double
    var acc: String
    var dark: Bool
}

/// What the page last reported (open page, amounts, colour), kept so Siri and the
/// Live Activity work while the page is closed. Pictures are left out.
struct Snapshot: Codable, Equatable {
    var empty = true
    var name = ""
    var saved: Double = 0
    var target: Double = 0
    var cur = "₪"
    var acc = "#f5a300"
    var dark = true
    var app = "tajmi3"
    var notif = true
    var pid = 0
    var pages: [PageInfo] = []

    init() {}

    init?(json: String) {
        guard let d = json.data(using: .utf8),
              let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] else { return nil }
        func num(_ k: String) -> Double { (o[k] as? NSNumber)?.doubleValue ?? Double(o[k] as? String ?? "") ?? 0 }
        empty = (o["empty"] as? Bool) ?? false
        name = o["name"] as? String ?? ""
        saved = num("saved")
        target = num("target")
        cur = o["cur"] as? String ?? "₪"
        acc = o["acc"] as? String ?? "#f5a300"
        dark = (o["dark"] as? Bool) ?? true
        app = (o["app"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? "tajmi3"
        notif = (o["notif"] as? Bool) ?? true
        pid = (o["pid"] as? NSNumber)?.intValue ?? 0
        pages = (o["pages"] as? [[String: Any]] ?? []).compactMap { g in
            guard let id = (g["id"] as? NSNumber)?.intValue else { return nil }
            return PageInfo(id: id, name: g["name"] as? String ?? "",
                            saved: (g["saved"] as? NSNumber)?.doubleValue ?? 0,
                            target: (g["target"] as? NSNumber)?.doubleValue ?? 0,
                            acc: g["acc"] as? String ?? acc, dark: (g["dark"] as? Bool) ?? dark)
        }
    }

    /// the open page gets an amount (from Siri) before the page itself logs it
    mutating func add(_ a: Double) {
        saved += a
        if let i = pages.firstIndex(where: { $0.id == pid }) { pages[i].saved += a }
    }

    func page(_ id: Int?) -> PageInfo? {
        if let id, let p = pages.first(where: { $0.id == id }) { return p }
        if let p = pages.first(where: { $0.id == pid }) { return p }
        return empty ? nil : PageInfo(id: pid, name: name, saved: saved, target: target, acc: acc, dark: dark)
    }

    var state: TajmiActivityAttributes.ContentState {
        .init(name: name, saved: saved, target: target, cur: cur, acc: acc, dark: dark)
    }

    /// What Siri says for "how much have I saved"
    var spoken: String {
        let s = state
        let label = name.isEmpty ? "" : " لـ«\(name)»"
        if s.done { return "أكملت هدفك\(label)! جمعت \(Money.text(saved, cur)) من \(Money.text(target, cur))." }
        if target <= 0 { return "جمعت \(Money.text(saved, cur))\(label)." }
        return "جمعت \(Money.text(saved, cur)) من \(Money.text(target, cur))\(label). المتبقي \(Money.text(s.remaining, cur)) (\(s.percent)٪)."
    }
}

/// An amount added from Siri while the page was closed; the page logs it on its next start.
struct PendingAdd: Codable {
    var a: Double
    var n: String
    var ts: Double
}

enum Store {
    private static let d = UserDefaults(suiteName: appGroup) ?? .standard

    static var snapshot: Snapshot? {
        get { d.data(forKey: "snap").flatMap { try? JSONDecoder().decode(Snapshot.self, from: $0) } }
        set { d.set(newValue.flatMap { try? JSONEncoder().encode($0) }, forKey: "snap") }
    }

    static var pending: [PendingAdd] {
        get { d.data(forKey: "pending").flatMap { try? JSONDecoder().decode([PendingAdd].self, from: $0) } ?? [] }
        set { d.set(try? JSONEncoder().encode(newValue), forKey: "pending") }
    }

    static func addPending(_ a: Double, note: String) {
        pending.append(PendingAdd(a: a, n: note, ts: Date().timeIntervalSince1970 * 1000))
    }

    /// drop the first n entries once the page has logged them
    static func dropPending(_ n: Int) {
        var p = pending
        p.removeFirst(min(n, p.count))
        pending = p
    }

    /// a question asked through Siri, handed to the AI screen when the page is ready
    static var ask: String? {
        get { d.string(forKey: "ask") }
        set { d.set(newValue, forKey: "ask") }
    }
}

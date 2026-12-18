import Foundation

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
    private static let d = UserDefaults.standard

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

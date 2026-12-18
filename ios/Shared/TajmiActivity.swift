import ActivityKit
import SwiftUI

/// The live progress shown in the Dynamic Island and on the Lock Screen.
/// Everything changes with the open page, so it all lives in the content state
/// (well under ActivityKit's 4 KB limit: no pictures, only text and numbers).
struct TajmiActivityAttributes: ActivityAttributes {
    struct ContentState: Codable, Hashable {
        var name: String
        var saved: Double
        var target: Double
        var cur: String
        var acc: String
        var dark: Bool
    }

    var app: String
}

extension TajmiActivityAttributes.ContentState {
    /// 0...1, or 0 when the page has no price yet
    var progress: Double { target > 0 ? min(1, max(0, saved / target)) : 0 }
    var percent: Int { Int((progress * 100).rounded(.down)) }
    var remaining: Double { max(0, target - saved) }
    var done: Bool { target > 0 && saved >= target }
    var accent: Color { Color(hex: acc) ?? Color(red: 0.96, green: 0.64, blue: 0) }
}

enum Money {
    /// 1,650 ₪ (the same digits and grouping as the app page)
    static func text(_ v: Double, _ cur: String) -> String {
        let f = NumberFormatter()
        f.locale = Locale(identifier: "en_US")
        f.numberStyle = .decimal
        f.maximumFractionDigits = v.rounded() == v ? 0 : 2
        let n = f.string(from: NSNumber(value: v)) ?? String(Int(v))
        return cur.isEmpty ? n : "\(n) \(cur)"
    }
}

extension Color {
    /// "#f5a300", "#fa0" or "rgb(245, 163, 0)" as the page reports its accent colour
    init?(hex raw: String) {
        let s = raw.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if s.hasPrefix("rgb") {
            let nums = s.split(whereSeparator: { !"0123456789.".contains($0) }).compactMap { Double($0) }
            guard nums.count >= 3 else { return nil }
            self.init(red: nums[0] / 255, green: nums[1] / 255, blue: nums[2] / 255)
            return
        }
        var h = s.hasPrefix("#") ? String(s.dropFirst()) : s
        if h.count == 3 { h = h.map { "\($0)\($0)" }.joined() }
        guard h.count == 6, let n = UInt32(h, radix: 16) else { return nil }
        self.init(red: Double((n >> 16) & 0xff) / 255, green: Double((n >> 8) & 0xff) / 255, blue: Double(n & 0xff) / 255)
    }
}

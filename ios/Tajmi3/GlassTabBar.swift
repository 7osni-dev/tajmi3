import SwiftUI

/// The bottom tab bar, drawn natively in Liquid Glass (iOS 26) over the page,
/// in place of the page's own CSS bar. Older iOS gets the system material instead.
/// Apple: "Applying Liquid Glass to custom views" (glassEffect, GlassEffectContainer, interactive()).
struct GlassTabBar: View {
    @EnvironmentObject var model: AppModel
    @Namespace private var ns

    var body: some View {
        let acc = model.accent
        HStack(spacing: 2) {
            ForEach(model.chrome.tabs, id: \.self) { t in
                let on = t.v == model.chrome.tab
                Button { model.selectTab(t.v) } label: {
                    VStack(spacing: 3) {
                        Image(systemName: Self.symbol(t.v))
                            .font(.system(size: 18, weight: .semibold))
                            .symbolEffect(.bounce, value: on)
                        Text(t.l)
                            .font(.system(size: 10.5, weight: .bold))
                            .lineLimit(1)
                            .minimumScaleFactor(0.7)
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 8)
                    .foregroundStyle(on ? acc : Color.primary.opacity(0.75))
                    .background {
                        if on {
                            Capsule()
                                .fill(acc.opacity(0.2))
                                .matchedGeometryEffect(id: "sel", in: ns)
                        }
                    }
                    .contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(t.l)
                .accessibilityAddTraits(on ? .isSelected : [])
            }
        }
        .padding(5)
        .modifier(GlassBackground())
        .padding(.horizontal, 14)
        .frame(maxWidth: 480)
        .environment(\.layoutDirection, .rightToLeft)
    }

    /// the page's tabs as SF Symbols
    static func symbol(_ v: String) -> String {
        switch v {
        case "home": return "house.fill"
        case "prod": return "bag.fill"
        case "ai": return "sparkles"
        case "hist": return "clock.arrow.circlepath"
        case "set": return "paintpalette.fill"
        case "acct": return "person.crop.circle.fill"
        default: return "circle.fill"
        }
    }
}

struct GlassBackground: ViewModifier {
    func body(content: Content) -> some View {
        if #available(iOS 26.0, *) {
            GlassEffectContainer {
                content.glassEffect(.regular.interactive(), in: .capsule)
            }
        } else {
            content
                .background(.ultraThinMaterial, in: Capsule())
                .overlay(Capsule().strokeBorder(Color.white.opacity(0.15)))
                .shadow(color: .black.opacity(0.25), radius: 18, y: 8)
        }
    }
}

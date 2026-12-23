import SwiftUI

/// The bottom tab bar, drawn natively in Liquid Glass (iOS 26) over the page, in place of the page's
/// own CSS bar. Like iOS 26 tab bars it gets smaller while scrolling down, and away from the home tab a
/// round glass back button grows out of it. Older iOS gets the system material instead.
/// Apple: "Applying Liquid Glass to custom views" (glassEffect, GlassEffectContainer, glassEffectID, interactive()).
struct GlassTabBar: View {
    @EnvironmentObject var model: AppModel
    @Namespace private var ns

    var body: some View {
        let c = model.chrome
        let showBack = c.canBack
        GlassGroup {
            HStack(spacing: 10) {
                bar(c)
                if showBack {
                    Button { model.back() } label: {
                        Image(systemName: "chevron.right")
                            .font(.system(size: 19, weight: .bold))
                            .foregroundStyle(Color.primary)
                            .frame(width: c.compact ? 46 : 58, height: c.compact ? 46 : 58)
                            .contentShape(Circle())
                    }
                    .buttonStyle(.plain)
                    .modifier(GlassCircle(id: "back", ns: ns))
                    .accessibilityLabel("رجوع")
                    .transition(.scale(scale: 0.4).combined(with: .opacity))
                }
            }
        }
        .padding(.horizontal, 14)
        .frame(maxWidth: 520)
        .environment(\.layoutDirection, .rightToLeft)
        .animation(.spring(response: 0.38, dampingFraction: 0.8), value: c.tab)
        .animation(.spring(response: 0.38, dampingFraction: 0.8), value: c.compact)
        .animation(.spring(response: 0.38, dampingFraction: 0.8), value: showBack)
    }

    private func bar(_ c: Chrome) -> some View {
        let acc = model.accent
        return HStack(spacing: 2) {
            ForEach(c.tabs, id: \.self) { t in
                let on = t.v == c.tab
                if t.v == "add" {
                    // 7.0: the round "add an amount" button in the middle of the bar
                    Button { model.selectTab(t.v) } label: {
                        Image(systemName: "plus")
                            .font(.system(size: c.compact ? 18 : 21, weight: .bold))
                            .foregroundStyle(Color(hex: c.onAcc) ?? .black)
                            .frame(width: c.compact ? 40 : 50, height: c.compact ? 40 : 50)
                            .background(Circle().fill(acc))
                            .shadow(color: acc.opacity(0.45), radius: 10, y: 4)
                            .frame(maxWidth: .infinity)
                            .contentShape(Circle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(t.l)
                } else {
                Button { model.selectTab(t.v) } label: {
                    VStack(spacing: 3) {
                        Image(systemName: Self.symbol(t.v))
                            .font(.system(size: c.compact ? 16 : 18, weight: .semibold))
                            .symbolEffect(.bounce, value: on)
                        if !c.compact {
                            Text(t.l)
                                .font(.system(size: 10.5, weight: .bold))
                                .lineLimit(1)
                                .minimumScaleFactor(0.7)
                                .transition(.opacity)
                        }
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, c.compact ? 6 : 8)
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
        }
        .padding(5)
        .modifier(GlassCapsule(id: "bar", ns: ns))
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
        case "lvl": return "trophy.fill"
        case "add": return "plus"
        default: return "circle.fill"
        }
    }
}

/// GlassEffectContainer on iOS 26 so the bar and the back button blend and morph into each other
struct GlassGroup<Content: View>: View {
    @ViewBuilder var content: Content
    var body: some View {
        if #available(iOS 26.0, *) {
            GlassEffectContainer(spacing: 14) { content }
        } else {
            content
        }
    }
}

struct GlassCapsule: ViewModifier {
    var id: String
    var ns: Namespace.ID
    func body(content: Content) -> some View {
        if #available(iOS 26.0, *) {
            content
                .glassEffect(.regular.interactive(), in: .capsule)
                .glassEffectID(id, in: ns)
        } else {
            content
                .background(.ultraThinMaterial, in: Capsule())
                .overlay(Capsule().strokeBorder(Color.white.opacity(0.15)))
                .shadow(color: .black.opacity(0.25), radius: 18, y: 8)
        }
    }
}

struct GlassCircle: ViewModifier {
    var id: String? = nil
    var ns: Namespace.ID? = nil
    func body(content: Content) -> some View {
        if #available(iOS 26.0, *) {
            if let id, let ns {
                content.glassEffect(.regular.interactive(), in: .circle).glassEffectID(id, in: ns)
            } else {
                content.glassEffect(.regular, in: .circle)
            }
        } else {
            content
                .background(.ultraThinMaterial, in: Circle())
                .overlay(Circle().strokeBorder(Color.white.opacity(0.15)))
                .shadow(color: .black.opacity(0.25), radius: 14, y: 6)
        }
    }
}

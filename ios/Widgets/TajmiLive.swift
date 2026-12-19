import ActivityKit
import SwiftUI
import WidgetKit

@main
struct TajmiWidgets: WidgetBundle {
    var body: some Widget {
        TajmiProgressWidget()
        TajmiLiveActivity()
    }
}

/// Live Activity: Lock Screen + every Dynamic Island presentation (compact, minimal, expanded),
/// as Apple's "Displaying live data with Live Activities" asks for.
struct TajmiLiveActivity: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: TajmiActivityAttributes.self) { context in
            LockScreenView(s: context.state)
                .activityBackgroundTint(Color.black.opacity(0.25))
                .activitySystemActionForegroundColor(context.state.accent)
                .widgetURL(URL(string: "tajmi3://open"))
        } dynamicIsland: { context in
            let s = context.state
            return DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    Ring(progress: s.progress, color: s.accent, width: 5)
                        .overlay(Image(systemName: s.done ? "checkmark" : "banknote.fill")
                            .font(.system(size: 15, weight: .bold))
                            .foregroundStyle(s.accent))
                        .frame(width: 44, height: 44)
                        .padding(.leading, 4)
                        .accessibilityLabel("التقدّم \(s.percent) بالمئة")
                }
                DynamicIslandExpandedRegion(.trailing) {
                    Text("\(s.percent)%")
                        .font(.system(size: 26, weight: .heavy, design: .rounded))
                        .foregroundStyle(s.accent)
                        .contentTransition(.numericText())
                        .padding(.trailing, 4)
                }
                DynamicIslandExpandedRegion(.center) {
                    Text(s.name.isEmpty ? "tajmi3" : s.name)
                        .font(.system(size: 15, weight: .bold))
                        .lineLimit(1)
                }
                DynamicIslandExpandedRegion(.bottom) {
                    VStack(spacing: 6) {
                        Bar(progress: s.progress, color: s.accent)
                            .frame(height: 8)
                        HStack {
                            Text("جمعت \(Money.text(s.saved, s.cur))")
                            Spacer()
                            Text(s.done ? "اكتمل الهدف" : (s.target > 0 ? "المتبقي \(Money.text(s.remaining, s.cur))" : ""))
                                .foregroundStyle(s.done ? s.accent : .secondary)
                        }
                        .font(.system(size: 13, weight: .semibold))
                    }
                    .environment(\.layoutDirection, .rightToLeft)
                    .padding(.horizontal, 6)
                }
            } compactLeading: {
                Ring(progress: s.progress, color: s.accent, width: 3)
                    .frame(width: 20, height: 20)
                    .accessibilityLabel("tajmi3")
            } compactTrailing: {
                Text("\(s.percent)%")
                    .font(.system(size: 14, weight: .heavy, design: .rounded))
                    .foregroundStyle(s.accent)
                    .contentTransition(.numericText())
            } minimal: {
                Ring(progress: s.progress, color: s.accent, width: 3)
                    .frame(width: 20, height: 20)
            }
            .widgetURL(URL(string: "tajmi3://open"))
            .keylineTint(s.accent)
        }
    }
}

struct LockScreenView: View {
    let s: TajmiActivityAttributes.ContentState

    var body: some View {
        HStack(spacing: 14) {
            ZStack {
                Ring(progress: s.progress, color: s.accent, width: 6)
                Text("\(s.percent)%")
                    .font(.system(size: 15, weight: .heavy, design: .rounded))
                    .contentTransition(.numericText())
            }
            .frame(width: 58, height: 58)

            VStack(alignment: .leading, spacing: 6) {
                HStack {
                    Text(s.name.isEmpty ? "tajmi3" : s.name)
                        .font(.system(size: 16, weight: .bold))
                        .lineLimit(1)
                    Spacer(minLength: 6)
                    Text("tajmi3")
                        .font(.system(size: 11, weight: .bold))
                        .foregroundStyle(s.accent)
                }
                Bar(progress: s.progress, color: s.accent)
                    .frame(height: 7)
                HStack {
                    Text("جمعت \(Money.text(s.saved, s.cur))")
                    Spacer(minLength: 6)
                    if s.done {
                        Text("اكتمل الهدف").foregroundStyle(s.accent)
                    } else if s.target > 0 {
                        Text("المتبقي \(Money.text(s.remaining, s.cur))").foregroundStyle(.secondary)
                    }
                }
                .font(.system(size: 13, weight: .semibold))
            }
        }
        .padding(16)
        .environment(\.layoutDirection, .rightToLeft)
        .accessibilityElement(children: .combine)
    }
}

struct Ring: View {
    let progress: Double
    let color: Color
    var width: CGFloat = 4

    var body: some View {
        ZStack {
            Circle().stroke(color.opacity(0.25), lineWidth: width)
            Circle()
                .trim(from: 0, to: max(0.001, progress))
                .stroke(color, style: StrokeStyle(lineWidth: width, lineCap: .round))
                .rotationEffect(.degrees(-90))
        }
        .padding(width / 2)
    }
}

struct Bar: View {
    let progress: Double
    let color: Color

    var body: some View {
        GeometryReader { g in
            ZStack(alignment: .leading) {
                Capsule().fill(color.opacity(0.22))
                Capsule().fill(color)
                    .frame(width: max(g.size.height, g.size.width * progress))
            }
        }
        .environment(\.layoutDirection, .rightToLeft)
    }
}

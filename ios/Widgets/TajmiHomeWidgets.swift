import AppIntents
import SwiftUI
import WidgetKit

// Home Screen and Lock Screen widgets (WidgetKit, iOS 17 AppIntentConfiguration).
// The data comes from the app through the App Group (Store.snapshot); the app reloads the widgets when it changes.

struct PageEntity: AppEntity {
    static var typeDisplayRepresentation: TypeDisplayRepresentation = "صفحة"
    static var defaultQuery = PageQuery()

    var id: Int
    var name: String

    var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(name)") }
}

struct PageQuery: EntityQuery {
    func entities(for identifiers: [Int]) async throws -> [PageEntity] {
        all().filter { identifiers.contains($0.id) }
    }

    func suggestedEntities() async throws -> [PageEntity] { all() }

    private func all() -> [PageEntity] {
        (Store.snapshot?.pages ?? []).map { PageEntity(id: $0.id, name: $0.name.isEmpty ? "بدون اسم" : $0.name) }
    }
}

struct SelectPageIntent: WidgetConfigurationIntent {
    static var title: LocalizedStringResource = "اختر الصفحة"
    static var description = IntentDescription("الصفحة التي يعرضها الويدجت. اتركها فارغة ليعرض الصفحة المفتوحة في التطبيق.")

    @Parameter(title: "الصفحة")
    var page: PageEntity?
}

struct PageEntry: TimelineEntry {
    let date: Date
    let page: PageInfo?
    let cur: String
}

struct PageProvider: AppIntentTimelineProvider {
    func placeholder(in context: Context) -> PageEntry {
        PageEntry(date: .now, page: PageInfo(id: 0, name: "DJI Mini 5 Pro", saved: 1350, target: 3000, acc: "#f5a300", dark: true), cur: "₪")
    }

    func snapshot(for configuration: SelectPageIntent, in context: Context) async -> PageEntry {
        let e = entry(configuration)
        return e.page == nil && context.isPreview ? placeholder(in: context) : e
    }

    func timeline(for configuration: SelectPageIntent, in context: Context) async -> Timeline<PageEntry> {
        Timeline(entries: [entry(configuration)], policy: .never)
    }

    private func entry(_ c: SelectPageIntent) -> PageEntry {
        let s = Store.snapshot
        return PageEntry(date: .now, page: s?.page(c.page?.id), cur: s?.cur ?? "₪")
    }
}

struct TajmiProgressWidget: Widget {
    var body: some WidgetConfiguration {
        AppIntentConfiguration(kind: "tajmi3.progress", intent: SelectPageIntent.self, provider: PageProvider()) { e in
            WidgetView(e: e)
        }
        .configurationDisplayName("تقدّم الجمع")
        .description("كم جمعت وكم بقي لهدفك.")
        .supportedFamilies([.systemSmall, .systemMedium, .accessoryCircular, .accessoryRectangular, .accessoryInline])
    }
}

private extension PageInfo {
    var state: TajmiActivityAttributes.ContentState {
        .init(name: name, saved: saved, target: target, cur: "", acc: acc, dark: dark)
    }
}

struct WidgetView: View {
    let e: PageEntry
    @Environment(\.widgetFamily) private var family

    var body: some View {
        Group {
            if let p = e.page {
                content(p, p.state)
                    .widgetURL(URL(string: "tajmi3://page/\(p.id)"))
            } else {
                VStack(spacing: 6) {
                    Image(systemName: "banknote.fill").font(.title2).foregroundStyle(.orange)
                    Text("افتح tajmi3").font(.system(size: 13, weight: .bold))
                }
                .widgetURL(URL(string: "tajmi3://open"))
            }
        }
        .environment(\.layoutDirection, .rightToLeft)
        .containerBackground(for: .widget) { background }
    }

    private var background: some View {
        let acc = e.page.map { $0.state.accent } ?? .orange
        let dark = e.page?.dark ?? true
        return ZStack {
            (dark ? Color(red: 0.09, green: 0.10, blue: 0.13) : Color(red: 0.97, green: 0.97, blue: 0.98))
            RadialGradient(colors: [acc.opacity(dark ? 0.35 : 0.22), .clear], center: .topTrailing, startRadius: 0, endRadius: 190)
        }
    }

    @ViewBuilder
    private func content(_ p: PageInfo, _ s: TajmiActivityAttributes.ContentState) -> some View {
        let acc = s.accent
        let name = p.name.isEmpty ? "tajmi3" : p.name
        switch family {
        case .accessoryCircular:
            Gauge(value: s.progress) { Text("tajmi3") } currentValueLabel: { Text("\(s.percent)") }
                .gaugeStyle(.accessoryCircularCapacity)
        case .accessoryRectangular:
            VStack(alignment: .leading, spacing: 3) {
                Text(name).font(.system(size: 14, weight: .bold)).lineLimit(1)
                ProgressView(value: s.progress)
                Text(s.done ? "اكتمل الهدف" : "المتبقي \(Money.text(s.remaining, e.cur))")
                    .font(.system(size: 12, weight: .semibold)).lineLimit(1)
            }
        case .accessoryInline:
            Text("\(name) · \(s.percent)%")
        case .systemMedium:
            HStack(spacing: 16) {
                ZStack {
                    Ring(progress: s.progress, color: acc, width: 10)
                    Text("\(s.percent)%").font(.system(size: 22, weight: .heavy, design: .rounded))
                }
                .frame(width: 104, height: 104)
                VStack(alignment: .leading, spacing: 8) {
                    Text(name).font(.system(size: 17, weight: .bold)).lineLimit(1)
                    Bar(progress: s.progress, color: acc).frame(height: 8)
                    Text("جمعت \(Money.text(p.saved, e.cur)) من \(Money.text(p.target, e.cur))")
                        .font(.system(size: 12.5, weight: .semibold)).foregroundStyle(.secondary).lineLimit(1)
                        .minimumScaleFactor(0.8)
                    Text(s.done ? "اكتمل الهدف" : "المتبقي \(Money.text(s.remaining, e.cur))")
                        .font(.system(size: 15, weight: .heavy)).foregroundStyle(acc).lineLimit(1)
                        .minimumScaleFactor(0.8)
                }
            }
        default:
            VStack(alignment: .leading, spacing: 6) {
                ZStack {
                    Ring(progress: s.progress, color: acc, width: 8)
                    Text("\(s.percent)%").font(.system(size: 18, weight: .heavy, design: .rounded))
                }
                .frame(width: 74, height: 74)
                .frame(maxWidth: .infinity)
                Text(name).font(.system(size: 13, weight: .bold)).lineLimit(1)
                Text(s.done ? "اكتمل الهدف" : "المتبقي \(Money.text(s.remaining, e.cur))")
                    .font(.system(size: 12, weight: .heavy)).foregroundStyle(acc).lineLimit(1)
                    .minimumScaleFactor(0.75)
            }
        }
    }
}

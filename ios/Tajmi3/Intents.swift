import AppIntents
import Foundation

// Siri and the Shortcuts app (App Intents + App Shortcuts).
// The phrases work with no setup as soon as the app is installed; each one has to name the app,
// as Apple's AppShortcutsProvider asks. English phrases are in en.lproj/AppShortcuts.strings.

struct ProgressIntent: AppIntent {
    static var title: LocalizedStringResource = "كم جمعت"
    static var description = IntentDescription("يخبرك بما جمعته للهدف المفتوح وبالمبلغ المتبقي.")

    @MainActor
    func perform() async throws -> some IntentResult & ProvidesDialog {
        guard let s = Store.snapshot, !s.empty else {
            return .result(dialog: "لا يوجد هدف بعد. افتح tajmi3 وأضف ما تريد أن تجمع له.")
        }
        return .result(dialog: "\(s.spoken)")
    }
}

struct AddAmountIntent: AppIntent {
    static var title: LocalizedStringResource = "أضف مبلغاً"
    static var description = IntentDescription("يضيف مبلغاً إلى الهدف المفتوح في tajmi3.")

    @Parameter(title: "المبلغ", requestValueDialog: "كم المبلغ الذي تريد إضافته؟")
    var amount: Double

    static var parameterSummary: some ParameterSummary {
        Summary("أضف \(\.$amount) إلى tajmi3")
    }

    @MainActor
    func perform() async throws -> some IntentResult & ProvidesDialog {
        guard amount > 0 else { throw $amount.needsValueError("كم المبلغ الذي تريد إضافته؟") }
        guard var s = Store.snapshot, !s.empty else {
            return .result(dialog: "لا يوجد هدف بعد. افتح tajmi3 وأضف ما تريد أن تجمع له أولاً.")
        }
        // the page logs it (note "من Siri") the next time it is open; Siri and the Live Activity show it now
        Store.addPending(amount, note: "من Siri")
        s.saved += amount
        Store.snapshot = s
        await LiveController.shared.sync(s, canStart: false)
        AppModel.shared.deliverPending()
        return .result(dialog: "تمت إضافة \(Money.text(amount, s.cur)). \(s.spoken)")
    }
}

struct AskAIIntent: AppIntent {
    static var title: LocalizedStringResource = "اسأل tajmi3 AI"
    static var description = IntentDescription("يفتح tajmi3 AI ويبحث عن سعر ما تسأل عنه.")
    static var openAppWhenRun: Bool = true

    @Parameter(title: "السؤال", requestValueDialog: "ماذا تريد أن تسأل tajmi3 AI؟")
    var question: String

    @MainActor
    func perform() async throws -> some IntentResult {
        AppModel.shared.ask(question)
        return .result()
    }
}

struct TajmiShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(
            intent: ProgressIntent(),
            phrases: [
                "كم جمعت في \(.applicationName)",
                "كم باقي لي في \(.applicationName)",
                "\(.applicationName) كم جمعت"
            ],
            shortTitle: "كم جمعت",
            systemImageName: "chart.pie.fill")
        AppShortcut(
            intent: AddAmountIntent(),
            phrases: [
                "أضف مبلغ في \(.applicationName)",
                "أضف مبلغاً إلى \(.applicationName)",
                "\(.applicationName) أضف مبلغ"
            ],
            shortTitle: "أضف مبلغاً",
            systemImageName: "plus.circle.fill")
        AppShortcut(
            intent: AskAIIntent(),
            phrases: [
                "اسأل \(.applicationName)",
                "اسأل \(.applicationName) AI",
                "\(.applicationName) ابحث عن سعر"
            ],
            shortTitle: "اسأل tajmi3 AI",
            systemImageName: "sparkles")
    }

    static var shortcutTileColor: ShortcutTileColor = .orange
}

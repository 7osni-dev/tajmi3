import SwiftUI

@main
struct Tajmi3App: App {
    @StateObject private var model = AppModel.shared
    @Environment(\.scenePhase) private var phase

    var body: some Scene {
        WindowGroup {
            RootView()
                .environmentObject(model)
                .onOpenURL { _ in }   // tajmi3://open from the Live Activity just brings the app forward
        }
        .onChange(of: phase) { _, p in
            if p == .active { model.becameActive() }
        }
    }
}

struct RootView: View {
    @EnvironmentObject var model: AppModel

    var body: some View {
        ZStack(alignment: .bottom) {
            (model.chrome.dark ? Color(red: 15 / 255, green: 17 / 255, blue: 21 / 255) : Color(red: 236 / 255, green: 238 / 255, blue: 242 / 255))
                .ignoresSafeArea()
            WebView()
                .ignoresSafeArea()
            if model.showBar {
                GlassTabBar()
                    .padding(.bottom, 2)
                    .transition(.move(edge: .bottom).combined(with: .opacity))
            }
        }
        .preferredColorScheme(model.chrome.dark ? .dark : .light)
    }
}

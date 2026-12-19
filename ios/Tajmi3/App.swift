import SwiftUI

@main
struct Tajmi3App: App {
    @StateObject private var model = AppModel.shared
    @Environment(\.scenePhase) private var phase

    var body: some Scene {
        WindowGroup {
            RootView()
                .environmentObject(model)
                .onOpenURL { model.open($0) }   // tajmi3://open (Live Activity) or tajmi3://page/<id> (widget)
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
        .overlay(alignment: .trailing) {
            // the back swipe from the screen edge (right edge: the app is right to left), with a glass bubble
            if model.swipe > 0 {
                Image(systemName: "chevron.right")
                    .font(.system(size: 20, weight: .bold))
                    .foregroundStyle(model.swipe >= 1 ? model.accent : Color.primary)
                    .frame(width: 48, height: 48)
                    .modifier(GlassCircle())
                    .scaleEffect(0.6 + 0.4 * model.swipe)
                    .offset(x: 56 - 72 * model.swipe)
                    .opacity(Double(min(1, model.swipe * 1.6)))
                    .allowsHitTesting(false)
            }
        }
        .preferredColorScheme(model.chrome.dark ? .dark : .light)
    }
}

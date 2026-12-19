import ActivityKit
import Foundation

/// Starts, updates and ends the Live Activity (Dynamic Island + Lock Screen).
/// One activity at a time; it follows the page that is open in the app.
@MainActor
final class LiveController {
    static let shared = LiveController()
    private var last: TajmiActivityAttributes.ContentState?

    var enabled: Bool { ActivityAuthorizationInfo().areActivitiesEnabled }

    private var running: [Activity<TajmiActivityAttributes>] {
        Activity<TajmiActivityAttributes>.activities.filter { $0.activityState == .active || $0.activityState == .stale }
    }

    /// canStart: ActivityKit only lets the app start an activity while it is in the foreground;
    /// from Siri in the background we only update one that is already running.
    func sync(_ snap: Snapshot?, canStart: Bool) async {
        guard let snap, snap.notif, !snap.empty else { await endAll(); return }
        let state = snap.state
        let list = running
        if let a = list.first {
            for extra in list.dropFirst() { await extra.end(nil, dismissalPolicy: .immediate) }
            if state != last || a.activityState == .stale {
                last = state
                await a.update(ActivityContent(state: state, staleDate: nil))
            }
            return
        }
        guard canStart, enabled else { return }
        do {
            _ = try Activity.request(
                attributes: TajmiActivityAttributes(app: snap.app),
                content: ActivityContent(state: state, staleDate: nil),
                pushType: nil)
            last = state
        } catch {
            print("tajmi3: could not start the Live Activity: \(error)")
        }
    }

    func endAll() async {
        last = nil
        for a in Activity<TajmiActivityAttributes>.activities {
            await a.end(nil, dismissalPolicy: .immediate)
        }
    }
}

import SwiftUI

struct MainTabView: View {
    @EnvironmentObject private var session: SessionStore
    @EnvironmentObject private var activityStore: MaintenanceActivityStore
    @EnvironmentObject private var offlineStore: OfflineReportStore
    @State private var localChat = LocalChatState()

    var body: some View {
        TabView {
            if session.canView(.home) {
                NavigationStack {
                    HomeView()
                }
                .tabItem {
                    Label("Inicio", systemImage: "house.fill")
                }
            }

            if session.canView(.preventive) {
                NavigationStack {
                    PreventiveListView()
                }
                .tabItem {
                    Label("Preventivos", systemImage: "checklist")
                }
            }

            if session.canView(.corrective) {
                NavigationStack {
                    DatabaseCorrectiveListView()
                }
                .tabItem {
                    Label("Correctivos", systemImage: "wrench.and.screwdriver")
                }
            }

            if session.canView(.pcon) {
                NavigationStack {
                    PCONPlanningView()
                }
                .tabItem {
                    Label("PCON", systemImage: "calendar.badge.clock")
                }
            }
/** TODO: BORRAR
            if session.canView(.atsLine) {
                NavigationStack {
                    ATSLineView()
                }
                .tabItem {
                    Label("Línea", systemImage: "point.bottomleft.forward.to.point.topright.scurvepath")
                }
            }
 */
            if session.canView(.equipment) {
                NavigationStack {
                    AssetSearchView()
                }
                .tabItem {
                    Label("Equipos", systemImage: "square.stack.3d.up")
                }
            }
/** TODO: BORRAR
            if session.isAuthenticated {
                NavigationStack {
                    LocalChatView(chat: localChat)
                }
                .tabItem {
                    Label("Chatbot", systemImage: "bubble.left.and.bubble.right")
                }
            }
 */
/** TODO: BORRAR
            if session.canView(.schedule) {
                NavigationStack {
                    TeamScheduleView()
                }
                .tabItem {
                    Label("Horario", systemImage: "calendar.day.timeline.leading")
                }
            }
 */
            if session.currentUser?.role == .administrator {
                NavigationStack {
                    StockListView()
                }
                .tabItem {
                    Label("Stock", systemImage: "shippingbox.fill")
                }
            }
            if session.canView(.tools) {
                NavigationStack {
                    ToolAdministrationView()
                }
                .tabItem {
                    Label("Herramientas", systemImage: "wrench.and.screwdriver.fill")
                }
            }
            if session.currentUser?.role == .administrator {
                NavigationStack {
                    AdministrationView()
                }
                .tabItem {
                    Label("Administracion", systemImage: "person.2.badge.gearshape.fill")
                }
            }

            if session.canView(.profile) {
                NavigationStack {
                    ProfileView()
                }
                .tabItem {
                    Label("Perfil", systemImage: "person.crop.circle")
                }
            }
        }
        // Keep the connectivity notice away from iPadOS's adaptive tab bar.
        .safeAreaInset(edge: .bottom, spacing: 0) {
            OfflineStatusBar()
        }
        .onChange(of: offlineStore.lastReconciledActivity?.id) { _, _ in
            guard let reconciliation = offlineStore.lastReconciledActivity else { return }
            activityStore.cacheDetail(reconciliation.detail)
            guard offlineStore.isNetworkAvailable else { return }
            Task { await refreshDashboard() }
        }
    }

    private func refreshDashboard() async {
        let calendar = Calendar.current
        let start = calendar.startOfDay(for: Date())
        guard let end = calendar.date(byAdding: .day, value: 1, to: start) else { return }
        await activityStore.loadDashboard(dayFrom: start, dayTo: end, session: session)
    }
}

struct PlaceholderTabView: View {
    let title: String
    let systemImage: String

    var body: some View {
        NavigationStack {
            ContentUnavailableView(title, systemImage: systemImage, description: Text("Pendiente para siguientes slices."))
                .navigationTitle(title)
        }
    }
}

struct MainTabView_Previews: PreviewProvider {
    static var previews: some View {
        MainTabView()
            .environmentObject(SessionStore())
            .environmentObject(AssetStore())
            .environmentObject(MaintenanceActivityStore())
            .environmentObject(OfflineReportStore())
    }
}

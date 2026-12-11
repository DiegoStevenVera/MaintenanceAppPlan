import MessageUI
import SwiftUI
import WebKit

private struct ActivityNotificationRequest: Encodable {
    let day: String
    let shift: String
    let kind: String
    let activities: [NotificationActivityRow]
    let confirm_operational: Bool
    let confirm_sap_upload: Bool
}

private struct ActivityNotificationPreview: Decodable {
    let recipient: String
    let subject: String
    let html: String
    let ready_to_send: Bool
    let warnings: [String]
}

struct ActivityNotificationsView: View {
    @EnvironmentObject private var session: SessionStore
    @EnvironmentObject private var offlineStore: OfflineReportStore
    var initialActivityID: String? = nil
    @State private var day = Date()
    @State private var shift = "DAY"
    @State private var kind = "CONFORMITY"
    @State private var rows: [NotificationActivityRow] = []
    @State private var selected: Set<String> = []
    @State private var confirmOperational = false
    @State private var confirmSAP = false
    @State private var loading = false
    @State private var preparing = false
    @State private var preview: ActivityNotificationPreview?
    @State private var mailDraft: ReportEmailDraft?
    @State private var message: String?
    @State private var revision = UUID()
    @State private var loadedSourceKey: String?
    @State private var loadRequestID: UUID?

    init(initialActivityID: String? = nil, finishedAt: Date? = nil) {
        self.initialActivityID = initialActivityID
        let date = finishedAt ?? Date()
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "America/Lima")!
        let time = calendar.dateComponents([.hour, .minute, .second], from: date)
        let seconds = (time.hour ?? 0) * 3600 + (time.minute ?? 0) * 60 + (time.second ?? 0)
        let isDay = seconds > 8 * 3600 && seconds <= 20 * 3600
        _shift = State(initialValue: isDay ? "DAY" : "NIGHT")
        _day = State(initialValue: seconds <= 8 * 3600 ? calendar.date(byAdding: .day, value: -1, to: date) ?? date : date)
    }

    private var calendar: Calendar {
        var result = Calendar(identifier: .gregorian)
        result.timeZone = TimeZone(identifier: "America/Lima")!
        return result
    }

    private var dayString: String {
        let formatter = DateFormatter()
        formatter.calendar = calendar
        formatter.timeZone = calendar.timeZone
        formatter.dateFormat = "yyyy-MM-dd"
        return formatter.string(from: day)
    }

    private var sourceKey: String {
        "\(session.currentUser?.id ?? "")|\(session.currentUser?.email ?? "")|\(session.canEdit(.preventive))|\(dayString)|\(shift)|\(offlineStore.isNetworkAvailable)"
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: AppSpacing.lg) {
                GlassPanel {
                    VStack(alignment: .leading, spacing: AppSpacing.md) {
                        Text("Notificación de actividades").font(.title2.bold())
                        Text("Para: \(session.currentUser?.email ?? "Sin sesión")").foregroundStyle(.secondary)
                        DatePicker("Fecha del turno", selection: $day, displayedComponents: .date)
                        Picker("Turno", selection: $shift) {
                            Text("Día · 08:00–20:00").tag("DAY")
                            Text("Noche · 20:00–08:00").tag("NIGHT")
                        }.pickerStyle(.segmented)
                        Text("Solo preventivos terminados en este turno con reporte finalizado. Los ajustes de esta pantalla se usan únicamente en los correos.")
                            .font(.footnote).foregroundStyle(.secondary)
                    }
                }
                if loading {
                    ProgressView("Cargando actividades").frame(maxWidth: .infinity)
                } else if rows.isEmpty {
                    ContentUnavailableView {
                        Label("Sin actividades disponibles", systemImage: "calendar")
                    } description: {
                        Text("Selecciona otra fecha o turno, o verifica que los reportes estén finalizados.")
                    } actions: {
                        Button("Recargar") { Task { await load(force: true) } }
                    }
                } else {
                    HStack {
                        Text("\(selected.count) de \(rows.count) actividades").font(.headline)
                        Spacer()
                        Button(selected.count == rows.count ? "Ninguna" : "Todas") {
                            selected = selected.count == rows.count ? [] : Set(rows.map(\.id))
                        }
                    }
                    ForEach(rows) { row in
                        ContentGlassPanel {
                            VStack(alignment: .leading, spacing: AppSpacing.md) {
                                Toggle(isOn: Binding(get: { selected.contains(row.id) }, set: { value in
                                    guard rows.contains(where: { $0.id == row.id }) else { return }
                                    if value { selected.insert(row.id) } else { selected.remove(row.id) }
                                })) { Text(row.name).font(.headline) }
                                if selected.contains(row.id) { activityEditor(row.binding(in: $rows)) }
                            }
                        }
                    }
                    GlassPanel {
                        VStack(alignment: .leading, spacing: AppSpacing.md) {
                            Picker("Correo", selection: $kind) {
                                Text("Conformidad").tag("CONFORMITY")
                                Text("Resumen del turno").tag("SUMMARY")
                            }.pickerStyle(.segmented)
                            if kind == "CONFORMITY" {
                                Toggle("Confirmo que el equipamiento puede operarse y no hay comentarios complementarios.", isOn: $confirmOperational)
                            } else {
                                Toggle("Confirmo que los archivos ya están cargados en las OT de SAP.", isOn: $confirmSAP)
                            }
                            Button {
                                Task { await prepare() }
                            } label: {
                                Label(preparing ? "Preparando correo" : "Vista previa", systemImage: "envelope.open")
                            }
                            .buttonStyle(ActionTileButtonStyle(prominent: true))
                            .disabled(selected.isEmpty || loading || preparing || !offlineStore.isNetworkAvailable)
                        }
                    }
                }
                if let preview {
                    ContentGlassPanel {
                        VStack(alignment: .leading, spacing: AppSpacing.md) {
                            Text(preview.subject).font(.headline).textSelection(.enabled)
                            Text("Para: \(preview.recipient)").foregroundStyle(.secondary)
                            NotificationHTMLView(html: preview.html).frame(height: 460)
                            ForEach(preview.warnings, id: \.self) { Text($0).foregroundStyle(BrandColor.amber) }
                            Button("Enviar correo", systemImage: "envelope") { openMail(preview) }
                                .buttonStyle(ActionTileButtonStyle(prominent: true))
                                .disabled(!preview.ready_to_send)
                        }
                    }
                }
                if let message { Text(message).foregroundStyle(.secondary).textSelection(.enabled) }
            }
            .padding(AppSpacing.lg)
            .frame(maxWidth: 1100)
            .frame(maxWidth: .infinity)
        }
        .background(MaintenanceScreenBackground())
        .navigationTitle("Notificar actividades")
        .environment(\.calendar, calendar)
        .environment(\.timeZone, calendar.timeZone)
        .task(id: sourceKey) { await load() }
        .onChange(of: rows) { _, _ in invalidate() }
        .onChange(of: selected) { _, _ in invalidate() }
        .onChange(of: kind) { _, _ in invalidate() }
        .onChange(of: confirmOperational) { _, _ in invalidate() }
        .onChange(of: confirmSAP) { _, _ in invalidate() }
        .sheet(item: $mailDraft) { draft in
            ReportMailComposer(draft: draft) { result in
                switch result {
                case .success(.sent): message = "Correo entregado a Mail para envío."
                case .success(.saved): message = "Borrador guardado en Mail."
                case .success(.cancelled): message = "Envío cancelado."
                case .success: message = "Mail no pudo enviar el correo."
                case .failure(let error): message = error.localizedDescription
                }
            }
        }
    }

    private func activityEditor(_ row: Binding<NotificationActivityRow>) -> some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 280), alignment: .topLeading)], alignment: .leading, spacing: AppSpacing.md) {
            field("Orden de trabajo SAP", text: row.work_order, limit: 120)
            field("Nombre de la actividad", text: row.name, limit: 280)
            field("Ubicación", text: row.location, limit: 2000)
            field("Responsable del Servicio", text: row.responsible, limit: 2000)
            timeField("Inicio", value: row.started_at)
            timeField("Fin", value: row.ended_at)
            field("Descripción de la actividad", text: row.description, limit: 20000)
            field("Estatus final del sistema", text: row.final_status, limit: 120)
        }
    }

    private func field(_ title: String, text: Binding<String>, limit: Int) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title).font(.caption).foregroundStyle(.secondary)
            TextField(title, text: Binding(get: { text.wrappedValue }, set: { text.wrappedValue = String($0.prefix(limit)) }), axis: .vertical)
                .textFieldStyle(.roundedBorder)
        }
    }

    @ViewBuilder
    private func timeField(_ title: String, value: Binding<String?>) -> some View {
        if let date = Self.parseDate(value.wrappedValue) {
            DatePicker(title, selection: Binding(get: { Self.parseDate(value.wrappedValue) ?? date }, set: {
                value.wrappedValue = ISO8601DateFormatter().string(from: $0)
            }), displayedComponents: [.date, .hourAndMinute])
        } else {
            Button("Definir \(title.lowercased())") {
                let start = calendar.date(bySettingHour: shift == "DAY" ? 8 : 20, minute: 0, second: 0, of: day) ?? day
                value.wrappedValue = ISO8601DateFormatter().string(from: start)
            }
        }
    }

    private static func parseDate(_ value: String?) -> Date? {
        guard let value else { return nil }
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let result = formatter.date(from: value) { return result }
        formatter.formatOptions = [.withInternetDateTime]
        return formatter.date(from: value)
    }

    private func invalidate() {
        revision = UUID()
        preview = nil
        message = nil
    }

    @MainActor private func load(force: Bool = false) async {
        let key = sourceKey
        guard force || loadedSourceKey != key else { return }
        let requestID = UUID()
        loadRequestID = requestID
        loadedSourceKey = nil
        let requestedDay = dayString
        let requestedShift = shift
        defer {
            if loadRequestID == requestID {
                loading = false
                loadRequestID = nil
            }
        }
        invalidate()
        mailDraft = nil
        rows = []
        selected = []
        confirmOperational = false
        confirmSAP = false
        guard offlineStore.isNetworkAvailable, session.canEdit(.preventive) else {
            loading = false
            message = "Se necesita conexión y permiso de edición de preventivos para preparar las notificaciones."
            return
        }
        loading = true
        do {
            let items: [NotificationActivityRow] = try await session.withValidAccessToken { token in
                try await APIClient(baseURLString: UserDefaults.standard.string(forKey: "apiBaseURL") ?? "")
                    .get("api/v1/activity-notifications/activities", bearerToken: token,
                         queryItems: [URLQueryItem(name: "day", value: requestedDay), URLQueryItem(name: "shift", value: requestedShift)])
            }
            guard !Task.isCancelled, key == sourceKey, loadRequestID == requestID else { return }
            rows = items
            selected = Set(items.filter { initialActivityID == nil || $0.id == initialActivityID }.map(\.id))
            loadedSourceKey = key
            loading = false
        } catch {
            guard !Task.isCancelled, key == sourceKey, loadRequestID == requestID else { return }
            loading = false
            message = error.localizedDescription
        }
    }

    @MainActor private func prepare() async {
        let key = sourceKey
        let generation = revision
        let payload = ActivityNotificationRequest(day: dayString, shift: shift, kind: kind,
            activities: rows.filter { selected.contains($0.id) }, confirm_operational: confirmOperational, confirm_sap_upload: confirmSAP)
        preparing = true
        defer { preparing = false }
        do {
            let result: ActivityNotificationPreview = try await session.withValidAccessToken { token in
                try await APIClient(baseURLString: UserDefaults.standard.string(forKey: "apiBaseURL") ?? "")
                    .post("api/v1/activity-notifications/preview", body: payload, bearerToken: token)
            }
            guard key == sourceKey, generation == revision else { return }
            preview = result
            message = nil
        } catch {
            guard key == sourceKey, generation == revision else { return }
            message = error.localizedDescription
        }
    }

    private func openMail(_ preview: ActivityNotificationPreview) {
        guard preview.ready_to_send, preview.recipient == session.currentUser?.email,
              session.canEdit(.preventive), offlineStore.isNetworkAvailable else { return }
        guard MFMailComposeViewController.canSendMail() else {
            message = "Configura una cuenta en Mail del iPad para enviar estos correos. En el simulador Mail puede no estar disponible."
            return
        }
        mailDraft = ReportEmailDraft(recipient: preview.recipient, subject: preview.subject,
                                    body: preview.html, attachments: [], isHTML: true)
    }
}

private struct NotificationHTMLView: UIViewRepresentable {
    let html: String
    func makeUIView(context: Context) -> WKWebView {
        let configuration = WKWebViewConfiguration()
        configuration.defaultWebpagePreferences.allowsContentJavaScript = false
        return WKWebView(frame: .zero, configuration: configuration)
    }
    func makeCoordinator() -> Coordinator { Coordinator() }
    func updateUIView(_ view: WKWebView, context: Context) {
        guard context.coordinator.lastHTML != html else { return }
        context.coordinator.lastHTML = html
        view.loadHTMLString(html, baseURL: nil)
    }
    final class Coordinator { var lastHTML: String? }
}

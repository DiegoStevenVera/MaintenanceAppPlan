import SwiftUI

struct TrainingRecordContent: Codable, Equatable {
    struct Attendee: Codable, Identifiable, Equatable {
        var id = UUID().uuidString.lowercased()
        var name = ""
        var company = ""
        var identity = ""
    }

    var topic: String
    var date: String
    var kind: Int
    var startTime: String
    var endTime: String
    var trainerRole: String
    var attendees: [Attendee]

    static let empty = Self(topic: "", date: "", kind: 8, startTime: "", endTime: "",
                            trainerRole: "", attendees: [])

    var headerReady: Bool {
        !topic.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            && !trainerRole.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            && startTime < endTime
    }

    enum CodingKeys: String, CodingKey {
        case topic, date, kind, attendees
        case startTime = "start_time", endTime = "end_time", trainerRole = "trainer_role"
    }
}

struct TrainingRecordState: Decodable {
    let required: Bool
    let editable: Bool
    let trainer: String?
    let content: TrainingRecordContent?
    let revision: Int?
    let signed: [String]
    let ready: Bool
    let document: APIGeneratedReport?

    func finalized(with document: APIGeneratedReport) -> Self {
        Self(required: required, editable: false, trainer: trainer, content: nil,
             revision: nil, signed: [], ready: false, document: document)
    }
}

struct TrainingRecordService {
    let id: String
    private let client = APIClient(baseURLString: UserDefaults.standard.string(forKey: "apiBaseURL") ?? "")
    private var path: String { "/api/v1/maintenance-activities/\(id)/training-record" }

    private struct Save: Encodable {
        let revision: Int
        let content: TrainingRecordContent
    }

    private struct Signature: Encodable {
        let revision: Int
        let participant_id: String?
        let strokes: [[APISignaturePoint]]
    }

    func load(_ token: String) async throws -> TrainingRecordState {
        try await client.get(path, bearerToken: token)
    }

    func prepare(_ token: String) async throws -> TrainingRecordState {
        try await client.post(path, bearerToken: token)
    }

    func save(_ content: TrainingRecordContent, revision: Int, token: String) async throws -> TrainingRecordState {
        try await client.put(path, body: Save(revision: revision, content: content), bearerToken: token)
    }

    func sign(_ strokes: [[APISignaturePoint]], id: String, revision: Int, token: String) async throws -> TrainingRecordState {
        try await client.post("\(path)/sign", body: Signature(
            revision: revision, participant_id: id == "trainer" ? nil : id, strokes: strokes
        ), bearerToken: token)
    }

    func generate(_ token: String) async throws -> APIGeneratedReport {
        try await client.post("\(path)/generate-pdf", bearerToken: token, timeoutInterval: 60)
    }

    func download(_ token: String) async throws -> Data {
        try await client.getData("\(path)/pdf", bearerToken: token)
    }
}

struct PreventiveTrainingView: View {
    private struct Signer: Identifiable {
        let id: String
        let name: String
    }

    private enum PresentedSheet: Identifiable {
        case signature(Signer)
        case pdf(Data)

        var id: String {
            switch self {
            case .signature(let signer): "signature-\(signer.id)"
            case .pdf: "pdf"
            }
        }
    }

    let activityID: String
    @EnvironmentObject private var session: SessionStore
    @Environment(\.dismiss) private var dismiss
    @State private var state: TrainingRecordState?
    @State private var draft = TrainingRecordContent.empty
    @State private var progress: String?
    @State private var error: String?
    @State private var presentedSheet: PresentedSheet?
    @State private var strokes: [[CGPoint]] = []
    @State private var confirmClose = false

    private var service: TrainingRecordService { TrainingRecordService(id: activityID) }
    private var dirty: Bool { state?.content.map { draft != $0 } ?? false }
    private var canEdit: Bool { state?.editable == true && session.canEdit(.preventive) }
    private var busy: Bool { progress != nil }
    private var canGenerate: Bool { canEdit && !busy && !dirty && state?.ready == true }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: AppSpacing.md) {
                    if let state {
                        if state.document != nil {
                            panel("Reporte firmado") {
                                LabeledContent("Capacitador", value: state.trainer ?? "")
                                Button("Abrir PDF", systemImage: "doc.richtext") { openPDF(generate: false) }
                                    .buttonStyle(ActionTileButtonStyle(prominent: true))
                            }
                        } else if canEdit, state.content != nil {
                            editor($draft)
                        } else if canEdit {
                            Button("Preparar reporte como capacitador", systemImage: "doc.badge.plus") {
                                run { apply(try await session.withValidAccessToken { try await service.prepare($0) }) }
                            }
                            .buttonStyle(ActionTileButtonStyle(prominent: true))
                        } else {
                            Text(state.trainer.map { "Reporte en preparación por \($0)." } ?? "Esta actividad no tiene un reporte de charla firmado.")
                                .foregroundStyle(.secondary)
                        }
                    } else if !busy {
                        Button("Reintentar", systemImage: "arrow.clockwise") {
                            run("Cargando reporte…") { try await refresh() }
                        }
                    }
                }
                .padding(AppSpacing.lg)
                .frame(maxWidth: 800)
                .frame(maxWidth: .infinity)
            }
            .id(state?.document != nil)
            .disabled(busy)
            .background(MaintenanceScreenBackground())
            .overlay {
                if let progress {
                    ProgressView(progress)
                        .padding(AppSpacing.lg)
                        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 12))
                }
            }
            .tint(BrandColor.red)
            .navigationTitle("Reporte de Charla")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cerrar") { if dirty { confirmClose = true } else { dismiss() } }
                        .disabled(busy)
                }
            }
            .interactiveDismissDisabled(busy || dirty)
            .confirmationDialog("¿Salir sin guardar los cambios?", isPresented: $confirmClose) {
                Button("Salir sin guardar", role: .destructive) { dismiss() }
            }
        }
        .task { run("Cargando reporte…") { try await refresh() } }
        .alert("Reporte de Charla", isPresented: Binding(
            get: { error != nil },
            set: { if !$0 { error = nil } }
        )) {
            Button("Aceptar", role: .cancel) { error = nil }
        } message: {
            Text(error ?? "")
        }
        .sheet(item: $presentedSheet) { item in
            switch item {
            case .pdf(let data):
                PDFDocumentViewer(data: data)
            case .signature(let target):
                SignatureCaptureSheet(participantName: target.name, strokes: $strokes) {
                    let points = strokes.map(\.apiPoints)
                    presentedSheet = nil
                    run("Guardando firma…") {
                        try await persist()
                        guard let revision = state?.revision else { throw APIClient.APIError.invalidResponse }
                        apply(try await session.withValidAccessToken {
                            try await service.sign(points, id: target.id, revision: revision, token: $0)
                        })
                    }
                }
            }
        }
    }

    @ViewBuilder
    private func editor(_ content: Binding<TrainingRecordContent>) -> some View {
        let current = content.wrappedValue
        panel("Datos de la charla") {
            Picker("Tipo", selection: content.kind) {
                Text("(6) Inducción").tag(6)
                Text("(7) Capacitación").tag(7)
                Text("(8) Entrenamiento o reunión de inicio de jornada").tag(8)
                Text("(9) Simulacro de emergencia").tag(9)
            }
            TextField("Tema", text: content.topic)
                .textFieldStyle(.roundedBorder)
            DatePicker("Fecha", selection: dateBinding(content.date, format: "yyyy-MM-dd"), displayedComponents: .date)
            DatePicker("Hora de inicio", selection: dateBinding(content.startTime, format: "HH:mm"), displayedComponents: .hourAndMinute)
            DatePicker("Hora de término", selection: dateBinding(content.endTime, format: "HH:mm"), displayedComponents: .hourAndMinute)
            let times = [current.startTime, current.endTime].map {
                $0.split(separator: ":").compactMap { Int($0) }
            }
            if times.allSatisfy({ $0.count == 2 }) {
                let minutes = (times[1][0] - times[0][0]) * 60 + times[1][1] - times[0][1]
                LabeledContent("Duración", value: minutes > 0 ? "\(minutes) min" : "Revisa el horario")
            }
        }
        .environment(\.timeZone, TimeZone(secondsFromGMT: 0) ?? .current)
        panel("Capacitador y responsable del registro") {
            LabeledContent("Nombre", value: state?.trainer ?? "")
            TextField("Cargo", text: content.trainerRole)
                .textFieldStyle(.roundedBorder)
            signatureButton(id: "trainer", name: state?.trainer ?? "", enabled: current.headerReady)
        }
        panel("Asistentes") {
            ForEach(current.attendees) { person in
                let attendee = attendeeBinding(for: person)
                VStack(alignment: .leading, spacing: AppSpacing.sm) {
                    TextField("Nombres y apellidos", text: attendee.name)
                    TextField("Empresa / área", text: attendee.company)
                    TextField("DNI, CE o pasaporte", text: attendee.identity)
                        .textInputAutocapitalization(.characters)
                        .autocorrectionDisabled()
                    signatureButton(id: person.id, name: person.name, enabled: current.headerReady
                        && !person.name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                        && !person.company.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                        && person.identity.trimmingCharacters(in: .whitespacesAndNewlines).range(
                            of: "^[A-Za-z0-9]{5,20}$", options: .regularExpression
                        ) != nil)
                    Button("Quitar asistente", systemImage: "trash", role: .destructive) {
                        content.attendees.wrappedValue.removeAll { $0.id == person.id }
                    }
                }
                .textFieldStyle(.roundedBorder)
                Divider()
            }
            Button("Agregar asistente", systemImage: "person.badge.plus") {
                content.attendees.wrappedValue.append(.init())
            }
            .disabled(current.attendees.count >= 20)
        }
        ActionButtonGrid {
            Button("Generar reporte", systemImage: "doc.badge.plus") { openPDF(generate: true) }
                .buttonStyle(ActionTileButtonStyle(prominent: canGenerate))
                .disabled(!canGenerate)
                .opacity(canGenerate ? 1 : 0.5)
            Button("Guardar borrador", systemImage: "checkmark") { run { try await persist() } }
                .buttonStyle(ActionTileButtonStyle())
                .disabled(!dirty)
        }
    }

    private func attendeeBinding(for person: TrainingRecordContent.Attendee) -> Binding<TrainingRecordContent.Attendee> {
        Binding(
            get: { draft.attendees.first { $0.id == person.id } ?? person },
            set: { updated in
                guard let index = draft.attendees.firstIndex(where: { $0.id == person.id }) else { return }
                draft.attendees[index] = updated
            }
        )
    }

    private func signatureButton(id: String, name: String, enabled: Bool) -> some View {
        Button {
            strokes = []
            presentedSheet = .signature(Signer(id: id, name: name))
        } label: {
            Label(!dirty && state?.signed.contains(id) == true ? "Firmado" : "Firmar", systemImage: "signature")
        }
        .disabled(!enabled)
    }

    private func panel<Content: View>(_ title: String, @ViewBuilder content: () -> Content) -> some View {
        GlassPanel {
            VStack(alignment: .leading, spacing: AppSpacing.sm) {
                Text(title).font(.headline)
                content()
            }
        }
    }

    private func dateBinding(_ binding: Binding<String>, format: String) -> Binding<Date> {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = TimeZone(secondsFromGMT: 0)
        formatter.dateFormat = format
        return Binding(
            get: { formatter.date(from: binding.wrappedValue) ?? .now },
            set: { binding.wrappedValue = formatter.string(from: $0) }
        )
    }

    private func apply(_ value: TrainingRecordState) {
        // Outgoing editor controls can still read their bindings after finalization.
        if let content = value.content {
            draft = content
        }
        state = value
    }

    private func refresh() async throws {
        apply(try await session.withValidAccessToken { try await service.load($0) })
    }

    private func persist() async throws {
        guard dirty, let revision = state?.revision else { return }
        let pendingDraft = draft
        apply(try await session.withValidAccessToken { try await service.save(pendingDraft, revision: revision, token: $0) })
    }

    private func openPDF(generate: Bool) {
        guard !generate || canGenerate else { return }
        run(generate ? "Generando reporte…" : "Abriendo PDF…") {
            if generate, let state {
                let document = try await session.withValidAccessToken { try await service.generate($0) }
                apply(state.finalized(with: document))
                progress = "Abriendo PDF…"
            }
            do {
                let data = try await session.withValidAccessToken { try await service.download($0) }
                presentedSheet = .pdf(data)
            } catch {
                self.error = "El reporte ya está firmado. No se pudo abrir el PDF: \(error.localizedDescription)"
            }
        }
    }

    private func run(_ message: String = "Guardando…", _ work: @escaping @MainActor () async throws -> Void) {
        guard !busy else { return }
        progress = message
        error = nil
        Task {
            defer { progress = nil }
            do { try await work() } catch { self.error = error.localizedDescription }
        }
    }
}

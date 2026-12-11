import SwiftUI

struct PreventiveATSState: Decodable {
    struct Person: Decodable, Identifiable {
        let id: String
        let name: String
        let role: String
    }

    struct Supervisor: Decodable {
        let id: String
        let name: String
        let time: Date
    }

    let required: Bool
    let editable: Bool
    let ready: Bool
    let revision: Int?
    let isSample: Bool
    let content: PreventiveATSContent?
    let options: [String: [String]]
    let candidates: [Person]
    let signed: [String: Date]
    let supervisor: Supervisor?
    let startedAt: Date?
    let document: APIGeneratedReport?

    enum CodingKeys: String, CodingKey {
        case required, editable, ready, revision, content, options, candidates, signed, supervisor, document
        case isSample = "is_sample"
        case startedAt = "started_at"
    }
}

struct PreventiveATSContent: Codable, Equatable {
    struct Hazard: Codable, Equatable {
        var hazard = ""
        var risk = ""
        var consequence = ""
        var control = ""
    }

    struct Row: Codable, Equatable {
        var task = ""
        var hazards: [Hazard] = [.init()]

        private enum LegacyKeys: String, CodingKey { case hazard, risk, consequence, control }
        private enum CodingKeys: String, CodingKey { case task, hazards }

        init() {}

        init(from decoder: Decoder) throws {
            let values = try decoder.container(keyedBy: CodingKeys.self)
            task = try values.decode(String.self, forKey: .task)
            if let hazards = try values.decodeIfPresent([Hazard].self, forKey: .hazards) {
                self.hazards = hazards
            } else {
                let old = try decoder.container(keyedBy: LegacyKeys.self)
                hazards = [try Hazard(
                    hazard: old.decode(String.self, forKey: .hazard),
                    risk: old.decode(String.self, forKey: .risk),
                    consequence: old.decode(String.self, forKey: .consequence),
                    control: old.decode(String.self, forKey: .control)
                )]
            }
        }
    }

    var task: String
    var location: String
    var rows: [Row]
    var requirements: [String]
    var ppe: [String]
    var collective: [String]
    var otherPPE: String
    var otherCollective: String
    var participants: [String]
    var reviewed: Bool

    enum CodingKeys: String, CodingKey {
        case task, location, rows, requirements, ppe, collective, participants, reviewed
        case otherPPE = "other_ppe"
        case otherCollective = "other_collective"
    }
}

struct PreventiveATSService {
    private let client = APIClient(baseURLString: UserDefaults.standard.string(forKey: "apiBaseURL") ?? "")
    let id: String
    private var path: String { "/api/v1/maintenance-activities/\(id)/safety-analysis" }

    private struct Save: Encodable {
        let revision: Int
        let content: PreventiveATSContent
    }

    private struct Signature: Encodable {
        let revision: Int
        let participantID: String?
        let strokes: [[APISignaturePoint]]

        enum CodingKeys: String, CodingKey {
            case revision, strokes
            case participantID = "participant_id"
        }
    }

    func load(_ token: String) async throws -> PreventiveATSState {
        try await client.get(path, bearerToken: token)
    }

    func prepare(_ token: String) async throws -> PreventiveATSState {
        try await client.post(path, bearerToken: token)
    }

    func save(_ content: PreventiveATSContent, revision: Int, token: String) async throws -> PreventiveATSState {
        try await client.put(path, body: Save(revision: revision, content: content), bearerToken: token)
    }

    func sign(_ strokes: [[APISignaturePoint]], participant: String?, revision: Int, token: String) async throws -> PreventiveATSState {
        try await client.post(
            "\(path)/sign",
            body: Signature(revision: revision, participantID: participant, strokes: strokes),
            bearerToken: token
        )
    }

    func generate(_ token: String) async throws -> APIGeneratedReport {
        try await client.post("\(path)/generate-pdf", bearerToken: token, timeoutInterval: 60)
    }

    func download(_ token: String) async throws -> Data {
        try await client.getData("\(path)/pdf", bearerToken: token)
    }
}

struct PreventiveATSView: View {
    private struct Signer: Identifiable {
        let participantID: String?
        let name: String
        var id: String { participantID ?? "supervisor" }
    }

    private struct Preview: Identifiable {
        let id = UUID()
        let data: Data
    }

    @Environment(\.dismiss) private var dismiss
    @EnvironmentObject private var session: SessionStore
    let activityID: String

    @State private var state: PreventiveATSState?
    @State private var draft: PreventiveATSContent?
    @State private var busy = false
    @State private var error: String?
    @State private var signer: Signer?
    @State private var pendingSigner: Signer?
    @State private var strokes: [[CGPoint]] = []
    @State private var confirmingSave = false
    @State private var preview: Preview?

    private var service: PreventiveATSService { PreventiveATSService(id: activityID) }
    private var dirty: Bool { draft != state?.content }
    private var canEdit: Bool { session.canEdit(.preventive) && state?.editable == true }
    private var canGenerateDraft: Bool { canEdit && !busy && !dirty && state?.ready == true }
    private var hasSignatures: Bool { state?.signed.isEmpty == false || state?.supervisor != nil }

    private func atsTime(_ date: Date?) -> String? {
        guard let date else { return nil }
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = TimeZone(identifier: "America/Lima")
        formatter.dateFormat = "HH:mm"
        return formatter.string(from: date)
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: AppSpacing.md) {
                    if let error {
                        panel("No se pudo actualizar el ATS") {
                            Label(error, systemImage: "exclamationmark.triangle")
                                .foregroundStyle(.red)
                            Button("Recargar ATS") { run { try await refresh() } }
                                .buttonStyle(CompactActionButtonStyle())
                        }
                    }
                    if let state {
                        if state.isSample {
                            panel("Datos de prueba") {
                                Label("Datos de prueba. No autoriza trabajo real.", systemImage: "exclamationmark.triangle.fill")
                                    .foregroundStyle(.orange)
                            }
                        }
                        if let startedAt = state.startedAt {
                            panel("ATS firmado") {
                                LabeledContent("Hora de inicio en el ATS", value: atsTime(startedAt) ?? "")
                                if let supervisor = state.supervisor {
                                    LabeledContent("Supervisor o ingeniero a cargo", value: supervisor.name)
                                }
                                if session.canEdit(.preventive) || state.document != nil {
                                    Button(state.document == nil ? "Generar ATS" : "Abrir PDF", systemImage: "doc.richtext") {
                                        openPDF(generate: state.document == nil)
                                    }
                                    .buttonStyle(ActionTileButtonStyle(prominent: true))
                                }
                            }
                        } else if canEdit, let binding = Binding($draft) {
                            editor(state, binding)
                        } else if canEdit {
                            panel("Preparación") {
                                Button("Preparar ATS", systemImage: "doc.badge.plus") {
                                    run { apply(try await session.withValidAccessToken { try await service.prepare($0) }) }
                                }
                                .buttonStyle(ActionTileButtonStyle(prominent: true))
                            }
                        } else {
                                Text(state.content != nil ? "El ATS de esta actividad aún no se ha generado." : "Esta actividad no tiene un ATS.")
                                .foregroundStyle(.secondary)
                        }
                    } else if error == nil {
                        ProgressView("Cargando ATS")
                            .frame(maxWidth: .infinity, minHeight: 110)
                    }
                }
                .padding(AppSpacing.lg)
                .frame(maxWidth: 800)
                .frame(maxWidth: .infinity)
            }
            .disabled(busy)
            .background(MaintenanceScreenBackground())
            .tint(BrandColor.red)
            .navigationTitle("Análisis de Trabajo Seguro")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cerrar") { dismiss() } } }
            .interactiveDismissDisabled(busy || dirty)
            .task { run { try await refresh() } }
            .sheet(item: $signer) { target in
                SignatureCaptureSheet(participantName: target.name, strokes: $strokes) {
                    guard let revision = state?.revision else { return }
                    let points = strokes.map(\.apiPoints)
                    let pendingDraft = dirty ? draft : nil
                    guard let first = points.first?.first,
                          points.contains(where: { stroke in stroke.contains { $0 != first } }) else {
                        signer = nil
                        error = "Dibuja una firma válida."
                        return
                    }
                    signer = nil
                    run {
                        var signingRevision = revision
                        if let pendingDraft {
                            let saved = try await session.withValidAccessToken {
                                try await service.save(pendingDraft, revision: revision, token: $0)
                            }
                            apply(saved)
                            guard let savedRevision = saved.revision else {
                                throw APIClient.APIError.invalidResponse
                            }
                            signingRevision = savedRevision
                        }
                        let currentRevision = signingRevision
                        apply(try await session.withValidAccessToken {
                            try await service.sign(points, participant: target.participantID, revision: currentRevision, token: $0)
                        })
                    }
                }
            }
            .sheet(item: $preview) { item in
                PDFDocumentViewer(data: item.data)
            }
            .confirmationDialog("¿Guardar cambios y reiniciar firmas?", isPresented: $confirmingSave, titleVisibility: .visible) {
                if let pendingSigner {
                    Button("Continuar a la firma") { beginSignature(pendingSigner) }
                } else {
                    Button("Guardar cambios") { save() }
                }
            } message: { Text("El personal y el supervisor deberán firmar el ATS actualizado.") }
        }
    }

    @ViewBuilder
    private func editor(_ state: PreventiveATSState, _ content: Binding<PreventiveATSContent>) -> some View {
        panel("Datos del trabajo") {
            TextField("Tarea", text: content.task)
            TextField("Lugar / nivel", text: content.location)
        }
        choices("Requisitos", options: state.options["requirements"] ?? [], selected: content.requirements)
        choices("Equipo de protección personal", options: state.options["ppe"] ?? [], selected: content.ppe, other: content.otherPPE)
        choices("Equipo de protección colectiva", options: state.options["collective"] ?? [], selected: content.collective, other: content.otherCollective)
        panel("Secuencia de tareas") {
            ForEach(content.rows.indices, id: \.self) { index in
                DisclosureGroup("Tarea \(index + 1): \(content.rows[index].wrappedValue.task)") {
                    TextField("Secuencia de tareas", text: content.rows[index].task, axis: .vertical)
                    hazardEditor(content.rows[index])
                    if content.rows.count > 1 {
                        Button("Quitar tarea", role: .destructive) { content.rows.wrappedValue.remove(at: index) }
                    }
                }
            }
            if content.rows.count < 30 {
                Button("Añadir tarea", systemImage: "plus") { content.rows.wrappedValue.append(.init()) }
                    .buttonStyle(CompactActionButtonStyle())
            }
        }
        panel("Personal ejecutante") {
            ForEach(state.candidates) { user in
                Toggle(user.name, isOn: selection(user.id, in: content.participants))
            }
        }
        panel("Revisión de las condiciones") {
            Toggle("Revisé los datos y las condiciones del trabajo", isOn: content.reviewed)
        }
        panel("Firmas del personal") {
            ForEach(state.candidates.filter { content.participants.wrappedValue.contains($0.id) }) { user in
                Button {
                    requestSignature(Signer(participantID: user.id, name: user.name))
                } label: {
                    LabeledContent(user.name, value: (dirty ? nil : atsTime(state.signed[user.id])) ?? "Firmar")
                }
                .disabled(!content.reviewed.wrappedValue)
            }
        }
        panel("Superv./Ing. a cargo") {
            Button {
                requestSignature(Signer(participantID: nil, name: session.currentUser?.name ?? "Supervisor"))
            } label: {
                LabeledContent(
                    (dirty ? nil : state.supervisor?.name) ?? "Firmar como supervisor o ingeniero",
                    value: (dirty ? nil : atsTime(state.supervisor?.time)) ?? ""
                )
            }
            .disabled(!content.reviewed.wrappedValue || content.participants.wrappedValue.isEmpty)
        }
        ActionButtonGrid {
            Button(busy ? "Procesando..." : "Generar ATS", systemImage: "doc.badge.plus") {
                openPDF(generate: true)
            }
            .buttonStyle(ActionTileButtonStyle(prominent: canGenerateDraft))
            .disabled(!canGenerateDraft)
            .opacity(canGenerateDraft ? 1 : 0.5)

            Button("Guardar borrador", systemImage: "checkmark") {
                pendingSigner = nil
                if hasSignatures { confirmingSave = true } else { save() }
            }
            .buttonStyle(ActionTileButtonStyle())
            .disabled(!dirty)
            .opacity(dirty ? 1 : 0.5)
        }
    }

    @ViewBuilder
    private func hazardEditor(_ row: Binding<PreventiveATSContent.Row>) -> some View {
        ForEach(row.hazards.indices, id: \.self) { index in
            VStack(alignment: .leading, spacing: AppSpacing.sm) {
                Divider()
                Text("Peligro \(index + 1)").font(.subheadline.weight(.semibold))
                TextField("Peligro", text: row.hazards[index].hazard, axis: .vertical)
                TextField("Riesgo", text: row.hazards[index].risk, axis: .vertical)
                TextField("Consecuencia", text: row.hazards[index].consequence, axis: .vertical)
                TextField("Medida de control", text: row.hazards[index].control, axis: .vertical)
                if row.hazards.count > 1 {
                    Button("Quitar peligro", role: .destructive) { row.hazards.wrappedValue.remove(at: index) }
                }
            }
        }
        if row.hazards.count < 4 {
            Button("Añadir peligro", systemImage: "plus") { row.hazards.wrappedValue.append(.init()) }
                .buttonStyle(CompactActionButtonStyle())
        }
    }

    private func panel<Content: View>(_ title: String, @ViewBuilder content: () -> Content) -> some View {
        GlassPanel {
            VStack(alignment: .leading, spacing: AppSpacing.sm) {
                SectionHeaderText(title: title)
                content()
            }
            .textFieldStyle(.roundedBorder)
        }
    }

    private func choices(_ title: String, options: [String], selected: Binding<[String]>, other: Binding<String>? = nil) -> some View {
        panel(title) {
            ForEach(options, id: \.self) { name in
                Toggle(name, isOn: selection(name, in: selected))
            }
            if let other, selected.wrappedValue.contains("Otros") {
                TextField("Especificar otros", text: other)
            }
        }
    }

    private func selection(_ value: String, in items: Binding<[String]>) -> Binding<Bool> {
        Binding(get: { items.wrappedValue.contains(value) }, set: { selected in
            items.wrappedValue.removeAll { $0 == value }
            if selected { items.wrappedValue.append(value) }
        })
    }

    private func requestSignature(_ person: Signer) {
        if dirty && hasSignatures {
            pendingSigner = person
            confirmingSave = true
        } else {
            beginSignature(person)
        }
    }

    private func beginSignature(_ person: Signer) {
        strokes = []
        signer = person
    }

    private func save() {
        guard let draft, let revision = state?.revision else { return }
        run {
            apply(try await session.withValidAccessToken { try await service.save(draft, revision: revision, token: $0) })
        }
    }

    private func openPDF(generate: Bool) {
        // Older signed ATS records may still need their PDF exported.
        let canExportSignedATS = session.canEdit(.preventive) && state?.startedAt != nil && state?.document == nil
        guard !generate || canGenerateDraft || canExportSignedATS else { return }
        run {
            if generate {
                let _: APIGeneratedReport = try await session.withValidAccessToken { try await service.generate($0) }
                try await refresh()
            }
            let data = try await session.withValidAccessToken { try await service.download($0) }
            preview = Preview(data: data)
        }
    }

    private func apply(_ value: PreventiveATSState) {
        state = value
        draft = value.content
    }

    private func refresh() async throws {
        apply(try await session.withValidAccessToken { try await service.load($0) })
    }

    private func run(_ operation: @escaping @MainActor () async throws -> Void) {
        guard !busy else { return }
        busy = true
        error = nil
        Task { @MainActor in
            defer { busy = false }
            do { try await operation() } catch { self.error = error.localizedDescription }
        }
    }
}

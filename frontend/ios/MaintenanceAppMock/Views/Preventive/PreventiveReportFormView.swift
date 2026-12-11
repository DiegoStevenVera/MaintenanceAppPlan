import PhotosUI
import SwiftUI
import UIKit

enum OperationalChecklistCategory: String, CaseIterable, Identifiable {
    case accessKey = "ACCESS_KEY"
    case manualTool = "MANUAL_TOOL"
    case consumable = "CONSUMABLE"
    case equipment = "EQUIPMENT"

    var id: String { rawValue }

    var title: String {
        switch self {
        case .accessKey: "Llaves y accesos"
        case .manualTool: "Herramientas manuales"
        case .consumable: "Consumibles"
        case .equipment: "Equipos"
        }
    }

    var systemImage: String {
        switch self {
        case .accessKey: "key.fill"
        case .manualTool: "wrench.and.screwdriver.fill"
        case .consumable: "shippingbox.fill"
        case .equipment: "bolt.fill"
        }
    }
}

private enum PreventiveReportSection: Int, CaseIterable, Identifiable {
    case general
    case checklist
    case steps
    case evidence
    case participants
    case conclusions

    var id: Int { rawValue }

    var title: String {
        switch self {
        case .general: "Datos generales"
        case .checklist: "Checklist"
        case .steps: "Pasos del mantenimiento"
        case .evidence: "Evidencias"
        case .participants: "Participantes y firmas"
        case .conclusions: "Conclusiones"
        }
    }

    var systemImage: String {
        switch self {
        case .general: "doc.text.fill"
        case .checklist: "checklist.checked"
        case .steps: "list.number"
        case .evidence: "photo.on.rectangle.angled"
        case .participants: "person.2.fill"
        case .conclusions: "checkmark.seal.fill"
        }
    }
}

struct PreventiveReportFormView: View {
    @EnvironmentObject private var session: SessionStore
    @EnvironmentObject private var activityStore: MaintenanceActivityStore
    @EnvironmentObject private var offlineStore: OfflineReportStore
    @Environment(\.dismiss) private var dismiss
    @Environment(\.scenePhase) private var scenePhase
    let activityID: String

    @State private var editor: APIReportEditor?
    @State private var baseReportVersionID: String?
    @State private var steps: [APIPreventiveStepWrite] = []
    @State private var participants: [ReportFormParticipant] = []
    @State private var evidence: [APIReportEvidenceWrite] = []
    @State private var sapOrder = ""
    @State private var operationalChecklist: [APIOperationalChecklistItemWrite] = []
    @State private var conclusion = "Equipo operativo"
    @State private var additionalComments = ""
    @State private var endTime = Date()
    @State private var calibrationFrequency = ""
    @State private var transmitterJumpers = ""
    @State private var receiverCount = 1
    @State private var selectedReceiver = 1
    @State private var calibrationReceivers: [APICalibrationReceiverWrite] = [
        APICalibrationReceiverWrite(
            sequence: 1,
            jumpers: "",
            tca9: "",
            railCurrent: ""
        )
    ]
    @State private var signingParticipantID: String?
    @State private var selectedPhotos: [PhotosPickerItem] = []
    @State private var isShowingCamera = false
    @State private var isLoading = true
    @State private var isSaving = false
    @State private var errorMessage: String?
    @State private var successMessage: String?
    @State private var hasLoadedState = false
    @State private var didFinalize = false
    @State private var lastAutosavedPayload: APIReportDraftWrite?
    @State private var autosaveTask: Task<Void, Never>?
    @State private var selectedReportSection = PreventiveReportSection.general

    private var detail: APIActivityDetail? {
        activityStore.details[activityID]
    }

    private var currentPayload: APIReportDraftWrite {
        APIReportDraftWrite(
            baseReportVersionID: baseReportVersionID,
            enforceBaseVersion: true,
            preventive: APIPreventiveReportWrite(
                sapOrder: sapOrder.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? nil : sapOrder,
                activityEndedAt: endTime,
                finalResult: conclusion,
                additionalComments: additionalComments,
                steps: steps,
                participants: participants.map(\.apiWrite),
                evidence: evidence,
                tools: [],
                operationalChecklist: operationalChecklist
            ),
            corrective: nil,
            calibration: editor?.calibrationRequired == true
                ? APICalibrationReportWrite(
                    frequency: calibrationFrequency,
                    transmitterJumpers: transmitterJumpers,
                    receivers: calibrationReceivers
                )
                : nil
        )
    }

    var body: some View {
        Group {
            if isLoading {
                ProgressView("Cargando formulario")
            } else if let detail, let editor {
                ScrollView {
                    LazyVStack(
                        alignment: .leading,
                        spacing: AppSpacing.md,
                        pinnedViews: [.sectionHeaders]
                    ) {
                        reportTitleBar
                        OfflineDraftBanner(
                            draft: offlineStore.draft(for: activityID),
                            isNetworkAvailable: offlineStore.isNetworkAvailable
                        ) {
                            Task { await offlineStore.retry(activityID: activityID) }
                        }
                        header(detail)
                        Section {
                            selectedSectionContent(detail: detail, editor: editor)
                            savePanel
                        } header: {
                            reportSectionSelector
                                .padding(.vertical, 4)
                                .background(.ultraThinMaterial)
                        }
                    }
                    .padding(AppSpacing.lg)
                    .frame(maxWidth: 1_420, alignment: .leading)
                    .frame(maxWidth: .infinity)
                }
            } else {
                ContentUnavailableView(
                    "No se pudo cargar el reporte",
                    systemImage: "doc.badge.exclamationmark",
                    description: Text(errorMessage ?? "No se encontró el mantenimiento.")
                )
            }
        }
        .background(MaintenanceScreenBackground())
        .navigationTitle("")
        .navigationBarTitleDisplayMode(.inline)
        .task { await load() }
        .onChange(of: currentPayload) { _, payload in
            scheduleAutosave(payload)
        }
        .onChange(of: scenePhase) { _, phase in
            guard phase != .active,
                  hasLoadedState,
                  currentPayload != lastAutosavedPayload else {
                return
            }
            autosaveTask?.cancel()
            Task {
                await persistOffline(
                    payload: currentPayload,
                    queueForSync: true
                )
            }
        }
        .onChange(of: offlineStore.lastSyncEvent?.id) { _, _ in
            guard let event = offlineStore.lastSyncEvent,
                  event.activityID == activityID else {
                return
            }
            baseReportVersionID = event.reportVersionID
            successMessage = "Borrador sincronizado con el servidor."
            lastAutosavedPayload = currentPayload
        }
        .onDisappear {
            autosaveTask?.cancel()
            guard hasLoadedState,
                  !didFinalize,
                  currentPayload != lastAutosavedPayload else {
                return
            }
            Task {
                await persistOffline(
                    payload: currentPayload,
                    queueForSync: false
                )
            }
        }
        .onChange(of: selectedPhotos) { _, items in
            guard !items.isEmpty else { return }
            Task { await addEvidence(from: items) }
        }
        .sheet(isPresented: signatureSheetBinding) {
            if let participantID = signingParticipantID,
               let index = participants.firstIndex(where: { $0.id == participantID }) {
                SignatureCaptureSheet(
                    participantName: participants[index].name,
                    strokes: signatureBinding(for: participantID)
                ) {
                    signingParticipantID = nil
                }
            }
        }
        .sheet(isPresented: $isShowingCamera) {
            CameraPhotoPicker(
                savesCapturedImageToPhotoLibrary: true,
                onImageCaptured: { image in
                    Task { await addEvidence(from: image) }
                },
                onPhotoLibrarySaveError: { message in
                    errorMessage = message
                }
            )
            .ignoresSafeArea()
        }
    }

    private func header(_ detail: APIActivityDetail) -> some View {
        VStack(alignment: .leading, spacing: AppSpacing.md) {
            Text(detail.title)
                .font(.system(.largeTitle, design: .rounded).weight(.black))
            HStack {
                APIStatusBadge(status: detail.status)
                Text(detail.subsystem).foregroundStyle(.secondary)
            }
        }
    }

    private var reportTitleBar: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: AppSpacing.lg) {
                Text("Reporte preventivo")
                    .font(.title3.weight(.bold))
                    .fixedSize(horizontal: true, vertical: false)

                Spacer(minLength: AppSpacing.xl)
                reportActionButtons
            }
            .frame(maxWidth: .infinity)

            VStack(alignment: .leading, spacing: AppSpacing.sm) {
                Text("Reporte preventivo")
                    .font(.title3.weight(.bold))

                reportActionButtons
                    .frame(maxWidth: .infinity, alignment: .trailing)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(.vertical, AppSpacing.xs)
    }

    private var reportActionButtons: some View {
        HStack(spacing: AppSpacing.sm) {
            Button {
                Task { await save(finalize: false) }
            } label: {
                HStack(spacing: AppSpacing.xs) {
                    Image(systemName: "square.and.arrow.down.fill")
                    Text("Guardar borrador")
                }
                .font(.subheadline.weight(.semibold))
                .padding(.horizontal, 4)
                .fixedSize(horizontal: true, vertical: false)
            }
            .buttonStyle(.glass)
            .disabled(isSaving || editor == nil)

            if offlineStore.isNetworkAvailable {
                Button {
                    Task { await save(finalize: true) }
                } label: {
                    HStack(spacing: AppSpacing.xs) {
                        Image(systemName: "checkmark.seal.fill")
                        Text("Finalizar versión")
                    }
                    .font(.subheadline.weight(.semibold))
                    .padding(.horizontal, 4)
                    .fixedSize(horizontal: true, vertical: false)
                }
                .buttonStyle(.glassProminent)
                .disabled(isSaving || editor == nil)
            }
        }
        .fixedSize(horizontal: true, vertical: false)
    }

    private var reportSectionSelector: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 0) {
                ForEach(Array(PreventiveReportSection.allCases.enumerated()), id: \.element.id) {
                    index, section in
                    Button {
                        withAnimation(.snappy) {
                            selectedReportSection = section
                        }
                    } label: {
                        HStack(spacing: AppSpacing.sm) {
                            Image(systemName: section.systemImage)
                                .font(.headline)
                            Text(String(index + 1))
                                .font(.caption.monospacedDigit())
                                .foregroundStyle(.secondary)
                            Text(section.title)
                                .font(.subheadline.weight(.semibold))
                                .lineLimit(1)
                        }
                        .foregroundStyle(
                            selectedReportSection == section ? BrandColor.red : .primary
                        )
                        .frame(minWidth: 185, minHeight: 48)
                        .padding(.horizontal, AppSpacing.sm)
                        .background(
                            selectedReportSection == section
                                ? BrandColor.red.opacity(0.08)
                                : Color.clear,
                            in: RoundedRectangle(cornerRadius: 8)
                        )
                        .overlay {
                            if selectedReportSection == section {
                                RoundedRectangle(cornerRadius: 8)
                                    .stroke(BrandColor.red.opacity(0.45), lineWidth: 1)
                            }
                        }
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Paso \(index + 1), \(section.title)")

                    if section != PreventiveReportSection.allCases.last {
                        Divider().frame(height: 26)
                    }
                }
            }
            .padding(4)
        }
        .background(.thinMaterial, in: RoundedRectangle(cornerRadius: 10))
        .overlay {
            RoundedRectangle(cornerRadius: 10)
                .stroke(BrandColor.glassStroke, lineWidth: 1)
        }
        .sensoryFeedback(.selection, trigger: selectedReportSection)
    }

    @ViewBuilder
    private func selectedSectionContent(
        detail: APIActivityDetail,
        editor: APIReportEditor
    ) -> some View {
        switch selectedReportSection {
        case .general:
            generalData(detail, editor: editor)
        case .checklist:
            checklistSection(editor)
        case .steps:
            stepsSection(editor)
        case .evidence:
            evidencePanel
        case .participants:
            participantsPanel
        case .conclusions:
            conclusionsPanel
        }
    }

    private func checklistSection(_ editor: APIReportEditor) -> some View {
        LazyVGrid(
            columns: [GridItem(.adaptive(minimum: 520), spacing: AppSpacing.md)],
            alignment: .leading,
            spacing: AppSpacing.md
        ) {
            manualChecklistPanel(editor)
                .frame(maxHeight: .infinity, alignment: .top)
            operationalChecklistPanel(editor)
                .frame(maxHeight: .infinity, alignment: .top)
        }
    }

    @ViewBuilder
    private func stepsSection(_ editor: APIReportEditor) -> some View {
        stepsPanel
        if editor.calibrationRequired {
            calibrationPanel
        }
    }

    private func generalData(_ detail: APIActivityDetail, editor: APIReportEditor) -> some View {
        return GlassPanel {
            VStack(alignment: .leading, spacing: AppSpacing.md) {
                SectionHeaderText(title: "Datos generales", subtitle: "Datos definidos por la programación")
                LazyVGrid(columns: reportFieldColumns, alignment: .leading, spacing: AppSpacing.md) {
                    DetailTile(title: "Actividad", value: detail.title)
                    if editor.sapOrderEditable {
                        MaintenanceTextField(
                            title: "Orden SAP",
                            placeholder: "Ingresar Orden SAP",
                            text: $sapOrder,
                            systemImage: "number",
                            autocapitalization: .characters,
                            disablesAutocorrection: true
                        )
                    } else if let sapOrder = editor.sapOrder, !sapOrder.isEmpty {
                        DetailTile(title: "Orden SAP", value: sapOrder)
                    }
                    DetailTile(title: "Equipos", value: detail.assets.map(\.name).joined(separator: ", "))
                    DetailTile(title: "Sede", value: detail.site ?? "No registrada")
                    DetailTile(title: "Proyecto", value: detail.project ?? "No registrado")
                    DetailTile(title: "Etapa", value: detail.stage ?? "No registrada")
                    DetailTile(title: "Sistema", value: detail.system ?? "No registrado")
                    DetailTile(title: "Subsistema", value: detail.subsystem)
                    DetailTile(
                        title: "Fecha",
                        value: PeruvianDateFormat.display(editor.actualDate)
                    )
                    DetailTile(title: "Hora de inicio", value: Self.dateTimeFormatter.string(from: editor.activityStartedAt))
                    MaintenanceDateTimeField(
                        title: "Hora fin de la actividad",
                        selection: $endTime
                    )
                    DetailTile(title: "Ubicación física", value: detail.locationPath ?? "No registrada")
                }
            }
        }
    }

    private var reportFieldColumns: [GridItem] {
        [GridItem(.adaptive(minimum: 320, maximum: 440), spacing: AppSpacing.md)]
    }

    private var stepsPanel: some View {
        GlassPanel {
            VStack(alignment: .leading, spacing: AppSpacing.md) {
                SectionHeaderText(title: "Pasos del mantenimiento")
                LazyVGrid(
                    columns: [GridItem(.adaptive(minimum: 360), spacing: AppSpacing.md)],
                    alignment: .leading,
                    spacing: AppSpacing.md
                ) {
                    ForEach($steps) { $step in
                        preventiveStepCard(step: $step)
                    }
                }
            }
        }
    }

    private func preventiveStepCard(step: Binding<APIPreventiveStepWrite>) -> some View {
        VStack(alignment: .leading, spacing: AppSpacing.sm) {
            Toggle(step.wrappedValue.title, isOn: step.isCompleted)
                .font(.headline)
            if let page = step.wrappedValue.manualPage {
                Label("Manual, página \(page)", systemImage: "book.pages.fill")
                    .font(.subheadline)
                    .foregroundStyle(BrandColor.red)
            }
            ForEach(step.tests) { $test in
                VStack(alignment: .leading, spacing: AppSpacing.xs) {
                    Text(test.name).font(.subheadline.weight(.semibold))
                    MaintenanceChoiceField(
                        "Resultado",
                        systemImage: "checkmark.circle",
                        selection: $test.selectedResult
                    ) {
                        ForEach(resultOptions(for: test), id: \.self) { option in
                            Text(option).tag(option)
                        }
                    }
                }
                .padding(AppSpacing.sm)
                .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 10))
            }
            MaintenanceTextArea(
                title: "Comentario del paso",
                placeholder: "Registrar hallazgos u observaciones",
                text: Binding(step.comment, replacingNilWith: ""),
                systemImage: "text.alignleft",
                minimumLines: 2,
                maximumLines: 3
            )
        }
        .padding(AppSpacing.md)
        .background(.background.opacity(0.72), in: RoundedRectangle(cornerRadius: 12))
    }

    private var evidencePanel: some View {
        GlassPanel {
            VStack(alignment: .leading, spacing: AppSpacing.md) {
                SectionHeaderText(title: "Evidencias", subtitle: "Fotografías persistidas con esta versión")
                ActionButtonGrid {
                    PhotosPicker(
                        selection: $selectedPhotos,
                        maxSelectionCount: 20,
                        matching: .images
                    ) {
                        Label("Agregar desde galería", systemImage: "photo.badge.plus")
                    }
                    .buttonStyle(ActionTileButtonStyle(prominent: true))
                    Button {
                        isShowingCamera = true
                    } label: {
                        Label("Tomar foto", systemImage: "camera.fill")
                    }
                    .buttonStyle(ActionTileButtonStyle(prominent: true))
                    .disabled(!isCameraAvailable)
                    .opacity(isCameraAvailable ? 1 : 0.55)
                }
                EditableReportEvidenceGrid(evidence: $evidence)
            }
        }
    }

    private func manualChecklistPanel(_ editor: APIReportEditor) -> some View {
        GlassPanel {
            VStack(alignment: .leading, spacing: AppSpacing.md) {
                SectionHeaderText(
                    title: "Checklist según manual",
                    subtitle: "Referencia documental; no se modifica durante la ejecución"
                )
                if let items = editor.manualChecklist, !items.isEmpty {
                    ForEach(items.sorted { $0.sequence < $1.sequence }) { item in
                        HStack(spacing: AppSpacing.md) {
                            Image(systemName: "book.closed.fill")
                                .foregroundStyle(BrandColor.red)
                                .frame(width: 34, height: 34)
                                .background(
                                    BrandColor.red.opacity(0.10),
                                    in: RoundedRectangle(cornerRadius: 8)
                                )
                            Text(item.name)
                                .font(.subheadline.weight(.semibold))
                            Spacer()
                            Text(quantityText(item.quantity, unit: item.unit))
                                .font(.subheadline.monospacedDigit())
                                .foregroundStyle(.secondary)
                        }
                        .padding(AppSpacing.sm)
                        .background(
                            .background.opacity(0.62),
                            in: RoundedRectangle(cornerRadius: 10)
                        )
                    }
                } else {
                    pendingChecklistLabel
                }
            }
        }
    }

    private func operationalChecklistPanel(_ editor: APIReportEditor) -> some View {
        let items = editor.operationalChecklist ?? []
        let groupedItems = Dictionary(grouping: items, by: \.category).mapValues {
            $0.sorted { $0.sequence < $1.sequence }
        }
        let categories = OperationalChecklistCategory.allCases.filter { category in
            groupedItems[category.rawValue]?.isEmpty == false
        }

        return GlassPanel {
            VStack(alignment: .leading, spacing: AppSpacing.md) {
                SectionHeaderText(
                    title: "Checklist operativo",
                    subtitle: "Confirma lo que se llevó y ajusta la cantidad real"
                )
                if items.isEmpty {
                    pendingChecklistLabel
                } else {
                    ForEach(categories) { category in
                        VStack(alignment: .leading, spacing: AppSpacing.sm) {
                            Label(category.title, systemImage: category.systemImage)
                                .font(.headline)
                                .foregroundStyle(BrandColor.red)
                            ForEach(groupedItems[category.rawValue] ?? []) { item in
                                operationalChecklistRow(
                                    item,
                                    entry: operationalChecklistBinding(for: item),
                                    availableTools: editor.availableTools
                                )
                            }
                        }
                        .padding(AppSpacing.md)
                        .background(
                            .background.opacity(0.62),
                            in: RoundedRectangle(cornerRadius: 12)
                        )
                    }
                }
            }
        }
    }

    private func operationalChecklistRow(
        _ item: APIOperationalChecklistItem,
        entry: Binding<APIOperationalChecklistItemWrite>,
        availableTools: [APIEditorTool]
    ) -> some View {
        VStack(alignment: .leading, spacing: AppSpacing.sm) {
            Toggle(isOn: Binding(
                get: { entry.wrappedValue.isChecked },
                set: { isChecked in
                    entry.wrappedValue.isChecked = isChecked
                    if isChecked, entry.wrappedValue.quantity == nil {
                        entry.wrappedValue.quantity = item.defaultQuantity ?? 1
                    } else if !isChecked {
                        entry.wrappedValue.selectedToolIDs = []
                    }
                }
            )) {
                VStack(alignment: .leading, spacing: 3) {
                    Text(item.name)
                        .font(.subheadline.weight(.semibold))
                    Text("Recomendado: \(quantityText(item.defaultQuantity, unit: item.unit))")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                    if let notes = item.notes, !notes.isEmpty {
                        Text(notes)
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }

                if item.requiresIdentifiedUnit == true {
                    identifiedToolSelector(
                        item: item,
                        entry: entry,
                        availableTools: availableTools
                    )
                }
            }
            .toggleStyle(.switch)

            if entry.wrappedValue.isChecked {
                Stepper(
                    value: Binding(
                        get: { max(1, Int(entry.wrappedValue.quantity ?? 1)) },
                        set: { entry.wrappedValue.quantity = Double($0) }
                    ),
                    in: 1...999
                ) {
                    Text(
                        "Cantidad llevada: \(quantityText(entry.wrappedValue.quantity, unit: item.unit))"
                    )
                    .font(.subheadline.monospacedDigit())
                }
            }
        }
        .padding(.vertical, AppSpacing.xs)
    }

    private func operationalChecklistBinding(
        for item: APIOperationalChecklistItem
    ) -> Binding<APIOperationalChecklistItemWrite> {
        Binding(
            get: {
                operationalChecklist.first { $0.templateItemID == item.id }
                    ?? APIOperationalChecklistItemWrite(
                        templateItemID: item.id,
                        isChecked: false,
                        quantity: item.defaultQuantity,
                        notes: nil,
                        selectedToolIDs: []
                    )
            },
            set: { updated in
                if let index = operationalChecklist.firstIndex(
                    where: { $0.templateItemID == item.id }
                ) {
                    operationalChecklist[index] = updated
                } else {
                    operationalChecklist.append(updated)
                }
            }
        )
    }

    @ViewBuilder
    private func identifiedToolSelector(
        item: APIOperationalChecklistItem,
        entry: Binding<APIOperationalChecklistItemWrite>,
        availableTools: [APIEditorTool]
    ) -> some View {
        let eligibleTools = availableTools.filter { tool in
            if let catalogItemID = item.catalogItemID,
               let toolCatalogItemID = tool.catalogItemID {
                return catalogItemID == toolCatalogItemID
            }
            return normalizedToolName(tool.toolType ?? tool.name)
                == normalizedToolName(item.name)
        }
        let selectedIDs = Set(entry.wrappedValue.selectedToolIDs ?? [])
        let expectedCount = max(1, Int(entry.wrappedValue.quantity ?? 1))

        if eligibleTools.isEmpty {
            Label(
                "No hay unidades identificadas registradas para seleccionar",
                systemImage: "exclamationmark.circle"
            )
            .font(.caption)
            .foregroundStyle(.orange)
        } else {
            Menu {
                ForEach(eligibleTools) { tool in
                    Button {
                        var updated = entry.wrappedValue
                        var ids = updated.selectedToolIDs ?? []
                        if let index = ids.firstIndex(of: tool.id) {
                            ids.remove(at: index)
                        } else if expectedCount == 1 {
                            ids = [tool.id]
                        } else if ids.count < expectedCount {
                            ids.append(tool.id)
                        }
                        updated.selectedToolIDs = ids
                        entry.wrappedValue = updated
                    } label: {
                        Label(
                            "\(tool.name) · Serie \(tool.serialNumber) · \(toolAvailabilityLabel(tool))",
                            systemImage: selectedIDs.contains(tool.id)
                                ? "checkmark.circle.fill"
                                : "circle"
                        )
                    }
                    .disabled(tool.isSelectable == false)
                }
            } label: {
                HStack {
                    Image(systemName: "barcode.viewfinder")
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Seleccionar equipo específico")
                            .font(.subheadline.weight(.semibold))
                        Text("\(selectedIDs.count) de \(expectedCount) seleccionado(s)")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                    Spacer()
                    Image(systemName: "chevron.up.chevron.down")
                        .font(.caption)
                }
                .padding(AppSpacing.sm)
                .background(
                    .background.opacity(0.62),
                    in: RoundedRectangle(cornerRadius: 10)
                )
            }

            ForEach(eligibleTools.filter { selectedIDs.contains($0.id) }) { tool in
                VStack(alignment: .leading, spacing: 2) {
                    Text("Serie: \(tool.serialNumber)")
                        .font(.caption.weight(.semibold))
                    if let certificate = tool.certificationNumber {
                        Text("Certificado: \(certificate)")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                    if let validUntil = tool.certificationValidUntil {
                        Text("Vigente hasta: \(validUntil)")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }
            }
        }
    }

    private func normalizedToolName(_ value: String) -> String {
        value.folding(options: [.diacriticInsensitive, .caseInsensitive], locale: .current)
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private func toolAvailabilityLabel(_ tool: APIEditorTool) -> String {
        if tool.availabilityStatus.uppercased() != "AVAILABLE" {
            return "No disponible"
        }
        switch tool.certificationStatus {
        case "VALID":
            return "Certificación vigente"
        case "EXPIRED":
            return "Certificación vencida"
        case "MISSING":
            return "Sin certificación"
        default:
            return "Disponible"
        }
    }

    private var pendingChecklistLabel: some View {
        Label("Pendiente de agregar", systemImage: "clock.fill")
            .font(.subheadline.weight(.semibold))
            .foregroundStyle(.secondary)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(AppSpacing.md)
            .background(
                .background.opacity(0.58),
                in: RoundedRectangle(cornerRadius: 10)
            )
    }

    private func quantityText(_ quantity: Double?, unit: String) -> String {
        guard let quantity else { return "Por definir" }
        return "\(quantity.formatted(.number.precision(.fractionLength(0...2)))) \(unit)"
    }

    private var isCameraAvailable: Bool {
        UIImagePickerController.isSourceTypeAvailable(.camera)
    }

    private var calibrationPanel: some View {
        GlassPanel {
            VStack(alignment: .leading, spacing: AppSpacing.md) {
                SectionHeaderText(
                    title: "Calibración del circuito de vía",
                    subtitle: "Genera un reporte de calibración independiente"
                )

                MaintenanceFieldGrid {
                    MaintenanceTextField(
                        title: "Frecuencia del circuito de vía (Hz)",
                        placeholder: "0",
                        text: $calibrationFrequency,
                        systemImage: "waveform.path.ecg",
                        disablesAutocorrection: true
                    )
                    .keyboardType(.decimalPad)
                    MaintenanceTextField(
                        title: "Jumpers del transmisor",
                        placeholder: "Registrar jumpers",
                        text: $transmitterJumpers,
                        systemImage: "cable.connector"
                    )
                }

                Stepper(
                    "Cantidad de receptores: \(receiverCount)",
                    value: $receiverCount,
                    in: 1...4
                )
                .padding(AppSpacing.md)
                .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 10))

                if receiverCount > 1 {
                    Picker("Receptor", selection: $selectedReceiver) {
                        ForEach(1...receiverCount, id: \.self) { receiver in
                            Text("RX\(receiver)").tag(receiver)
                        }
                    }
                    .pickerStyle(.segmented)
                }

                if let index = calibrationReceivers.firstIndex(
                    where: { $0.sequence == selectedReceiver }
                ) {
                    VStack(alignment: .leading, spacing: AppSpacing.sm) {
                        Label(
                            "Receptor \(selectedReceiver)",
                            systemImage: "dot.radiowaves.left.and.right"
                        )
                        .font(.headline)
                        .foregroundStyle(BrandColor.red)

                        MaintenanceFieldGrid {
                            MaintenanceTextField(
                                title: "Jumpers del receptor \(selectedReceiver)",
                                placeholder: "Registrar jumpers",
                                text: $calibrationReceivers[index].jumpers,
                                systemImage: "cable.connector"
                            )
                            MaintenanceTextField(
                                title: "TCA9 del receptor \(selectedReceiver)",
                                placeholder: "Registrar TCA9",
                                text: $calibrationReceivers[index].tca9,
                                systemImage: "dot.radiowaves.left.and.right"
                            )
                            MaintenanceTextField(
                                title: "Corriente de riel del receptor \(selectedReceiver) (mA)",
                                placeholder: "0",
                                text: $calibrationReceivers[index].railCurrent,
                                systemImage: "bolt",
                                disablesAutocorrection: true
                            )
                            .keyboardType(.decimalPad)
                        }
                    }
                    .padding(AppSpacing.md)
                    .background(
                        .background.opacity(0.72),
                        in: RoundedRectangle(cornerRadius: 12)
                    )
                }
            }
        }
        .onChange(of: receiverCount) { _, newCount in
            resizeCalibrationReceivers(to: newCount)
        }
    }

    private var participantsPanel: some View {
        ReportParticipantsPanel(participants: $participants, keepsSelectedInPicker: true) { participantID in
            signingParticipantID = participantID
        }
    }

    private var conclusionsPanel: some View {
        GlassPanel {
            VStack(alignment: .leading, spacing: AppSpacing.md) {
                SectionHeaderText(title: "Conclusiones")
                LazyVGrid(
                    columns: [GridItem(.adaptive(minimum: 420), spacing: AppSpacing.md)],
                    alignment: .leading,
                    spacing: AppSpacing.md
                ) {
                    MaintenanceChoiceField(
                        "Estado final del equipo",
                        systemImage: "checkmark.seal",
                        selection: $conclusion
                    ) {
                        Text("Equipo operativo").tag("Equipo operativo")
                        Text("Equipo no operativo").tag("Equipo no operativo")
                        Text("Equipo medio operativo").tag("Equipo medio operativo")
                    }
                    if editor?.calibrationRequired == true {
                        let options = editor?.conclusionOptions ?? []
                        MaintenanceChoiceField(
                            "Comentarios adicionales del mantenimiento",
                            systemImage: "text.bubble",
                            selection: $additionalComments
                        ) {
                            Text("Seleccionar conclusión").tag("")
                            ForEach(options) { option in
                                Text(option.summary).tag(option.description)
                            }
                        }
                        if options.isEmpty {
                            Label(
                                "No hay conclusiones configuradas para este mantenimiento.",
                                systemImage: "exclamationmark.triangle"
                            )
                            .font(.caption)
                            .foregroundStyle(BrandColor.amber)
                        }
                    } else {
                        MaintenanceTextArea(
                            title: "Comentarios adicionales del mantenimiento",
                            placeholder: "Registrar conclusiones, restricciones u observaciones",
                            text: $additionalComments,
                            systemImage: "text.bubble",
                            minimumLines: 3,
                            maximumLines: 5
                        )
                    }
                }
            }
        }
    }

    @ViewBuilder
    private var savePanel: some View {
        if errorMessage != nil || successMessage != nil || isSaving {
            GlassPanel {
                VStack(alignment: .leading, spacing: AppSpacing.sm) {
                    if let errorMessage {
                        Label(errorMessage, systemImage: "exclamationmark.triangle.fill")
                            .foregroundStyle(BrandColor.red)
                    }
                    if let successMessage {
                        Label(successMessage, systemImage: "checkmark.circle.fill")
                            .foregroundStyle(BrandColor.green)
                    }
                    if isSaving { ProgressView("Guardando reporte") }
                }
            }
        }
    }

    @MainActor
    private func load() async {
        isLoading = true
        errorMessage = nil
        hasLoadedState = false
        let localDraft = offlineStore.draft(for: activityID)
        let workPackage = offlineStore.workPackage(for: activityID)
        if let localDraft {
            activityStore.cacheDetail(localDraft.activityDetail)
        } else if let workPackage {
            activityStore.cacheDetail(workPackage.activityDetail)
        }
        if offlineStore.isNetworkAvailable {
            await activityStore.loadDetail(
                id: activityID,
                session: session,
                force: localDraft != nil
            )
        }
        do {
            var loaded: APIReportEditor
            if !offlineStore.isNetworkAvailable, let workPackage {
                loaded = workPackage.editor
                await offlineStore.markWorkPackageOpened(activityID: activityID)
            } else {
                loaded = try await session.withValidAccessToken { token in
                    try await service.editor(activityID: activityID, accessToken: token)
                }
            }
            editor = loaded
            baseReportVersionID = localDraft?.payload.baseReportVersionID
                ?? loaded.reportVersionID
            if let localDraft {
                loaded.operationalChecklist = localDraft.editor.operationalChecklist
                editor = loaded
            }
            apply(editor: loaded, localPayload: localDraft?.payload)
            if localDraft != nil {
                successMessage = "Se recuperó el borrador guardado en este iPad."
            }
        } catch {
            if let localDraft {
                editor = localDraft.editor
                baseReportVersionID = localDraft.payload.baseReportVersionID
                activityStore.cacheDetail(localDraft.activityDetail)
                apply(
                    editor: localDraft.editor,
                    localPayload: localDraft.payload
                )
                successMessage = "Modo offline: se recuperó el borrador de este iPad."
            } else if let workPackage {
                editor = workPackage.editor
                activityStore.cacheDetail(workPackage.activityDetail)
                apply(editor: workPackage.editor, localPayload: nil)
                successMessage = "Modo offline: se abrió el trabajo descargado en este iPad."
            } else {
                errorMessage = error.localizedDescription
            }
        }
        hasLoadedState = editor != nil && detail != nil
        lastAutosavedPayload = hasLoadedState ? currentPayload : nil
        isLoading = false
    }

    @MainActor
    private func save(finalize: Bool) async {
        isSaving = true
        errorMessage = nil
        successMessage = nil
        let payload = currentPayload
        await persistOffline(
            payload: payload,
            queueForSync: true
        )
        if !offlineStore.isNetworkAvailable {
            lastAutosavedPayload = payload
            successMessage = "Borrador guardado en este iPad. Finaliza la versión al recuperar conexión."
            dismiss()
            isSaving = false
            return
        }
        do {
            let result = try await session.withValidAccessToken { token in
                try await service.save(
                    activityID: activityID,
                    draft: payload,
                    finalize: finalize,
                    accessToken: token
                )
            }
            await offlineStore.markSynchronized(
                activityID: activityID,
                synchronizedPayload: payload,
                reportVersionID: result.versionID,
                announce: false
            )
            baseReportVersionID = result.versionID
            lastAutosavedPayload = currentPayload
            successMessage = finalize
                ? "Versión \(result.versionNumber) finalizada."
                : "Borrador guardado."
            await activityStore.loadDetail(id: activityID, session: session, force: true)
            if let detail = activityStore.details[activityID] {
                await offlineStore.reconcileWorkPackage(with: detail)
            }
            if finalize {
                didFinalize = true
                dismiss()
            }
        } catch {
            await offlineStore.markFailed(activityID: activityID, error: error)
            if error.isReportConnectivityFailure {
                successMessage = "Borrador protegido en este iPad."
                errorMessage = finalize
                    ? "No se pudo finalizar sin conexión. Reintenta cuando el servidor esté disponible."
                    : nil
            } else {
                errorMessage = error.localizedDescription
            }
        }
        isSaving = false
    }

    private func apply(
        editor loaded: APIReportEditor,
        localPayload: APIReportDraftWrite?
    ) {
        let localReport = localPayload?.preventive
        endTime = localReport?.activityEndedAt
            ?? loaded.preventiveDraft?.activityEndedAt
            ?? loaded.activityEndedAt
            ?? Date()
        conclusion = localReport?.finalResult
            ?? loaded.preventiveDraft?.finalResult
            ?? "Equipo operativo"
        additionalComments = localReport?.additionalComments
            ?? loaded.preventiveDraft?.additionalComments
            ?? ""
        sapOrder = localReport?.sapOrder ?? loaded.preventiveDraft?.sapOrder ?? loaded.sapOrder ?? ""
        let savedOperationalChecklist = localReport?.operationalChecklist
            ?? loaded.preventiveDraft?.operationalChecklist
            ?? []
        operationalChecklist = savedOperationalChecklist.isEmpty
            ? (loaded.operationalChecklist ?? []).map { item in
                let deliveries = (loaded.toolDeliveries ?? []).filter { $0.catalog_item_id == item.catalogItemID }
                return APIOperationalChecklistItemWrite(
                    templateItemID: item.id,
                    isChecked: false,
                    quantity: deliveries.isEmpty ? item.defaultQuantity : deliveries.reduce(0) { $0 + $1.quantity },
                    notes: nil,
                    selectedToolIDs: deliveries.compactMap(\.tool_id)
                )
            }
            : savedOperationalChecklist
        let calibration = localPayload?.calibration ?? loaded.calibrationDraft
        calibrationFrequency = calibration?.frequency ?? ""
        transmitterJumpers = calibration?.transmitterJumpers ?? ""
        calibrationReceivers = calibration?.receivers.isEmpty == false
            ? calibration?.receivers ?? []
            : [
                APICalibrationReceiverWrite(
                    sequence: 1,
                    jumpers: "",
                    tca9: "",
                    railCurrent: ""
                )
            ]
        receiverCount = max(1, min(calibrationReceivers.count, 4))
        resizeCalibrationReceivers(to: receiverCount)
        selectedReceiver = min(selectedReceiver, receiverCount)
        steps = localReport?.steps
            ?? loaded.preventiveDraft?.steps
            ?? loaded.templateSteps.map { step in
                APIPreventiveStepWrite(
                    templateStepID: step.id,
                    title: step.title,
                    manualPage: step.manualPage,
                    sequence: step.sequence,
                    isCompleted: true,
                    comment: step.defaultComment,
                    tests: step.tests.map {
                        APIPreventiveTestWrite(
                            templateTestID: $0.id,
                            name: $0.name,
                            selectedResult: $0.defaultResult,
                            numericValue: nil,
                            notes: nil
                        )
                    }
                )
            }
        if let localReport {
            participants = loaded.formParticipants(
                preferredWrites: localReport.participants
            )
            evidence = localReport.evidence.map { $0.reconcilingAttachment(with: loaded.evidence) }
        } else {
            participants = participantDrafts(from: loaded)
            evidence = loaded.evidence.map {
                APIReportEvidenceWrite(
                    clientID: $0.id,
                    attachmentID: $0.id,
                    originalFileName: $0.originalFileName ?? "evidencia",
                    mediaType: $0.mediaType ?? "application/octet-stream",
                    title: $0.title,
                    description: $0.description,
                    capturedAt: $0.capturedAt,
                    contentBase64: nil,
                    preventiveStepID: nil,
                    correctiveActivityClientID: nil
                )
            }
        }
    }

    @MainActor
    private func scheduleAutosave(_ payload: APIReportDraftWrite) {
        guard hasLoadedState, payload != lastAutosavedPayload else { return }
        autosaveTask?.cancel()
        autosaveTask = Task {
            try? await Task.sleep(for: .seconds(1.5))
            guard !Task.isCancelled else { return }
            await persistOffline(
                payload: payload,
                queueForSync: !offlineStore.isNetworkAvailable
            )
            lastAutosavedPayload = payload
        }
    }

    @MainActor
    private func persistOffline(
        payload: APIReportDraftWrite,
        queueForSync: Bool
    ) async {
        guard let editor, let detail else { return }
        await offlineStore.persist(
            activityID: activityID,
            payload: payload,
            editor: editor,
            activityDetail: detail,
            queueForSync: queueForSync
        )
    }

    private func resizeCalibrationReceivers(to count: Int) {
        if calibrationReceivers.count < count {
            for sequence in (calibrationReceivers.count + 1)...count {
                calibrationReceivers.append(
                    APICalibrationReceiverWrite(
                        sequence: sequence,
                        jumpers: "",
                        tca9: "",
                        railCurrent: ""
                    )
                )
            }
        } else if calibrationReceivers.count > count {
            calibrationReceivers.removeAll { $0.sequence > count }
        }
        if selectedReceiver > count {
            selectedReceiver = count
        }
    }

    @MainActor
    private func addEvidence(from items: [PhotosPickerItem]) async {
        for item in items {
            do {
                guard let sourceData = try await item.loadTransferable(type: Data.self),
                      let image = UIImage(data: sourceData) else {
                    throw EvidenceImportError.invalidImage
                }
                await addEvidence(from: image)
            } catch {
                errorMessage = error.localizedDescription
            }
        }
        selectedPhotos = []
    }

    @MainActor
    private func addEvidence(from image: UIImage) async {
        guard let jpegData = normalizedJPEGData(for: image) else {
            errorMessage = EvidenceImportError.invalidImage.localizedDescription
            return
        }
        evidence.append(
            APIReportEvidenceWrite(
                clientID: UUID().uuidString,
                attachmentID: nil,
                originalFileName: "evidencia-\(evidence.count + 1).jpg",
                mediaType: "image/jpeg",
                title: "Evidencia de mantenimiento",
                description: nil,
                capturedAt: Date(),
                contentBase64: jpegData.base64EncodedString(),
                preventiveStepID: nil,
                correctiveActivityClientID: nil
            )
        )
    }

    private func normalizedJPEGData(for image: UIImage) -> Data? {
        let maximumDimension: CGFloat = 1_920
        let largestDimension = max(image.size.width, image.size.height)
        let scale = min(1, maximumDimension / largestDimension)
        let targetSize = CGSize(
            width: image.size.width * scale,
            height: image.size.height * scale
        )
        let renderer = UIGraphicsImageRenderer(size: targetSize)
        let normalizedImage = renderer.image { _ in
            image.draw(in: CGRect(origin: .zero, size: targetSize))
        }
        return normalizedImage.jpegData(compressionQuality: 0.86)
    }

    private func resultOptions(for test: APIPreventiveTestWrite) -> [String] {
        let configured = editor?.templateSteps
            .flatMap(\.tests)
            .first(where: { $0.id == test.templateTestID })?
            .resultOptions ?? []
        if configured.contains(test.selectedResult) {
            return configured
        }
        return test.selectedResult.isEmpty
            ? configured
            : [test.selectedResult] + configured
    }

    private func participantDrafts(from editor: APIReportEditor) -> [ReportFormParticipant] {
        let stored = Dictionary(uniqueKeysWithValues: editor.participants.map { ($0.userID, $0) })
        return editor.availableParticipants.map { user in
            let participant = stored[user.id]
            return ReportFormParticipant(
                id: user.id,
                name: user.name,
                role: user.role,
                isSelected: participant?.selected ?? false,
                strokes: participant?.signatureStrokes.map(\.cgPoints) ?? []
            )
        }
    }

    private var service: ReportAPIService {
        ReportAPIService(
            baseURLString: UserDefaults.standard.string(forKey: "apiBaseURL") ?? ""
        )
    }

    private var signatureSheetBinding: Binding<Bool> {
        Binding(
            get: { signingParticipantID != nil },
            set: { if !$0 { signingParticipantID = nil } }
        )
    }

    private func signatureBinding(for participantID: String) -> Binding<[[CGPoint]]> {
        Binding {
            participants.first(where: { $0.id == participantID })?.strokes ?? []
        } set: { value in
            guard let index = participants.firstIndex(where: { $0.id == participantID }) else { return }
            participants[index].strokes = value
        }
    }

    private static let dateTimeFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "es_PE")
        formatter.dateStyle = .medium
        formatter.timeStyle = .short
        return formatter
    }()
}

private enum EvidenceImportError: LocalizedError {
    case invalidImage

    var errorDescription: String? {
        "No se pudo procesar una de las imágenes seleccionadas."
    }
}

private extension Binding where Value == String {
    init(_ source: Binding<String?>, replacingNilWith fallback: String) {
        self.init(
            get: { source.wrappedValue ?? fallback },
            set: { source.wrappedValue = $0.isEmpty ? nil : $0 }
        )
    }
}

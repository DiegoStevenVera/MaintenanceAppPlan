import SwiftUI

struct LocalChatView: View {
    @EnvironmentObject private var session: SessionStore
    @EnvironmentObject private var offlineStore: OfflineReportStore
    @Environment(\.dynamicTypeSize) private var typeSize
    @State private var draft = ""
    @State private var showsHistory = false
    @FocusState private var composerFocused: Bool

    let chat: LocalChatState

    private static let suggestions = [
        (icon: "doc.text", text: "¿Qué intervención registra el reporte correctivo …?"),
        (icon: "checklist", text: "¿Qué pruebas se documentaron para el equipo …?"),
        (icon: "magnifyingglass", text: "¿Hay antecedentes para el código SAP …?"),
        (icon: "exclamationmark.triangle", text: "¿Qué síntomas se registraron en el caso …?")
    ]

    private var question: String { draft.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var exceedsLimit: Bool { !LocalChatState.fitsMessageLimit(question) }
    private var canSend: Bool {
        !question.isEmpty && !exceedsLimit && offlineStore.isNetworkAvailable && chat.request == nil
    }

    var body: some View {
        let pending = chat.request
        GeometryReader { proxy in
            let showsSidebar = proxy.size.width >= 900 && !typeSize.isAccessibilitySize
            VStack(alignment: .leading, spacing: AppSpacing.md) {
                header(showsSidebar: showsSidebar)
                HStack(alignment: .top, spacing: AppSpacing.md) {
                    if showsSidebar {
                        sidebar.frame(width: min(300, proxy.size.width * 0.27))
                    }
                    chatPanel
                }
                .frame(maxHeight: .infinity)
            }
            .padding(.horizontal, AppSpacing.lg)
            .padding(.vertical, AppSpacing.sm)
        }
        .background(MaintenanceScreenBackground())
        .sheet(isPresented: $showsHistory) {
            NavigationStack {
                sidebar
                    .padding(AppSpacing.lg)
                    .navigationTitle("Conversaciones")
                    .navigationBarTitleDisplayMode(.inline)
                    .toolbar {
                        ToolbarItem(placement: .cancellationAction) {
                            Button("Cerrar") { showsHistory = false }
                        }
                    }
            }
        }
        .task(id: pending?.requestID) {
            if let pending { await generate(pending) }
        }
        .onDisappear { chat.stop() }
    }

    private func header(showsSidebar: Bool) -> some View {
        HStack(alignment: .top, spacing: AppSpacing.sm) {
            VStack(alignment: .leading, spacing: 4) {
                Text("Chatbot de Mantenimiento")
                    .font(showsSidebar ? .largeTitle.bold() : .title2.bold())
                    .accessibilityAddTraits(.isHeader)
                Text("Consulta las fuentes documentales de mantenimiento.")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
            }
            Spacer(minLength: 0)
            if !showsSidebar {
                Button {
                    composerFocused = false
                    showsHistory = true
                } label: {
                    Label("Conversaciones", systemImage: "clock.arrow.circlepath")
                        .labelStyle(.iconOnly)
                        .frame(minWidth: 44, minHeight: 44)
                }
                .buttonStyle(.glass)
                .help("Conversaciones recientes")
            }
        }
    }

    private var sidebar: some View {
        VStack(alignment: .leading, spacing: AppSpacing.md) {
            Button {
                openConversation(nil)
            } label: {
                Label("Nueva conversación", systemImage: "plus")
                    .font(.headline)
                    .frame(maxWidth: .infinity, minHeight: 44)
                    .padding(.horizontal, AppSpacing.sm)
                    .foregroundStyle(BrandColor.red)
                    .background(BrandColor.red.opacity(0.09), in: .rect(cornerRadius: 8))
            }
            .buttonStyle(.plain)

            Text("Conversaciones recientes")
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(.secondary)
                .accessibilityAddTraits(.isHeader)
            if chat.conversations.isEmpty {
                Text("Sin conversaciones en esta sesión")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
            ScrollView {
                LazyVStack(spacing: 4) {
                    ForEach(chat.conversations) { item in
                        let selected = item.id == chat.selection
                        Button {
                            openConversation(item.id)
                        } label: {
                            HStack(alignment: .top, spacing: AppSpacing.sm) {
                                Image(systemName: "bubble.left")
                                    .foregroundStyle(selected ? BrandColor.red : .secondary)
                                    .frame(width: 32, height: 32)
                                    .background(.primary.opacity(0.05), in: Circle())
                                    .accessibilityHidden(true)
                                VStack(alignment: .leading, spacing: 4) {
                                    Text(item.title).font(.subheadline.weight(.semibold)).lineLimit(2)
                                    Text(item.createdAt, style: .relative)
                                        .font(.caption).foregroundStyle(.secondary)
                                }
                                Spacer(minLength: 0)
                            }
                            .padding(AppSpacing.sm)
                            .background(selected ? BrandColor.red.opacity(0.08) : .clear,
                                        in: .rect(cornerRadius: 8))
                            .contentShape(.rect)
                        }
                        .buttonStyle(.plain)
                        .accessibilityAddTraits(selected ? .isSelected : [])
                    }
                }
            }
        }
        .frame(maxHeight: .infinity, alignment: .topLeading)
    }

    private var chatPanel: some View {
        ContentGlassPanel {
            VStack(spacing: 0) {
                if let conversation = chat.conversation, !conversation.turns.isEmpty {
                    transcript(conversation)
                } else {
                    welcome
                }
                if !offlineStore.isNetworkAvailable {
                    Label("Sin conexión con la red. El chat requiere la Mac y el servidor local.",
                          systemImage: "wifi.slash")
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.bottom, AppSpacing.sm)
                }
                composer
            }
        }
        .frame(maxHeight: .infinity)
    }

    private var welcome: some View {
        GeometryReader { proxy in
            ScrollView {
                VStack(spacing: AppSpacing.md) {
                    Image(systemName: "square.stack.3d.up.fill")
                        .font(.system(size: 62))
                        .foregroundStyle(BrandColor.red)
                        .symbolRenderingMode(.hierarchical)
                        .accessibilityHidden(true)
                    Text("¡Hola! Soy tu asistente de mantenimiento")
                        .font(.title2.bold())
                        .accessibilityAddTraits(.isHeader)
                    Text("Consulta antecedentes de la bitácora y manuales cargados. Las respuestas incluyen extractos y su fuente.")
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                        .frame(maxWidth: 470)
                    LazyVGrid(columns: Array(
                        repeating: GridItem(.flexible(), spacing: AppSpacing.sm),
                        count: proxy.size.width >= 480 && !typeSize.isAccessibilitySize ? 2 : 1
                    ), spacing: AppSpacing.sm) {
                        ForEach(Self.suggestions, id: \.icon) { item in
                            Button {
                                draft = item.text
                                composerFocused = true
                            } label: {
                                Label {
                                    Text(item.text)
                                        .font(.subheadline.weight(.semibold))
                                        .multilineTextAlignment(.leading)
                                } icon: {
                                    Image(systemName: item.icon).foregroundStyle(BrandColor.red)
                                }
                                .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                                .padding(.horizontal, AppSpacing.sm)
                                .padding(.vertical, 4)
                                .background(.background.opacity(0.62), in: .rect(cornerRadius: 8))
                            }
                            .buttonStyle(.plain)
                        }
                    }
                    .frame(maxWidth: 680)
                }
                .multilineTextAlignment(.center)
                .padding(.vertical, AppSpacing.md)
                .frame(maxWidth: .infinity, minHeight: proxy.size.height)
            }
            .scrollBounceBehavior(.basedOnSize)
            .scrollDismissesKeyboard(.interactively)
        }
    }

    private func transcript(_ conversation: LocalChatConversation) -> some View {
        ScrollViewReader { scroll in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: AppSpacing.lg) {
                    ForEach(conversation.turns) { turn in
                        VStack(spacing: AppSpacing.md) {
                            Text(turn.question)
                                .textSelection(.enabled)
                                .padding(AppSpacing.sm)
                                .background(BrandColor.red.opacity(0.10), in: .rect(cornerRadius: 8))
                                .frame(maxWidth: .infinity, alignment: .trailing)
                            reply(turn, isLast: turn.id == conversation.turns.last?.id)
                                .frame(maxWidth: .infinity, alignment: .leading)
                        }
                        .id(turn.id)
                    }
                }
                .frame(maxWidth: 760)
                .padding(.bottom, AppSpacing.md)
                .frame(maxWidth: .infinity)
            }
            .defaultScrollAnchor(.bottom)
            .scrollDismissesKeyboard(.interactively)
            .onChange(of: conversation.turns.last?.id) { _, id in
                if let id { scroll.scrollTo(id, anchor: .bottom) }
            }
        }
        .id(conversation.id)
    }

    private func reply(_ turn: LocalChatTurn, isLast: Bool) -> some View {
        VStack(alignment: .leading, spacing: AppSpacing.sm) {
            Label("Asistente", systemImage: "square.stack.3d.up.fill")
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(BrandColor.red)
            if !turn.reply.isEmpty {
                ChatMarkdownView(source: turn.reply)
            }
            switch turn.status {
            case .generating where turn.reply.isEmpty:
                ProgressView("Preparando respuesta…").font(.footnote)
            case .truncated:
                Text("Se alcanzó el límite de esta respuesta. Puedes pedir una versión más breve o por partes.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            case .stopped:
                Text("Respuesta detenida").font(.footnote).foregroundStyle(.secondary)
            case .failed(let message):
                Label(message, systemImage: "exclamationmark.circle")
                    .font(.footnote).foregroundStyle(BrandColor.amber)
            default: EmptyView()
            }
            if isLast && turn.status.canRetry {
                Button("Reintentar", systemImage: "arrow.clockwise") { chat.retry() }
                    .buttonStyle(.glass)
                    .disabled(!offlineStore.isNetworkAvailable)
            }
        }
    }

    private var composer: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .bottom, spacing: AppSpacing.sm) {
                TextField("Escribe tu consulta…", text: $draft, axis: .vertical)
                    .lineLimit(1...4)
                    .focused($composerFocused)
                    .padding(.horizontal, AppSpacing.md)
                    .frame(minHeight: 44)

                if chat.request != nil {
                    Button { chat.stop() } label: {
                        Image(systemName: "stop.fill").frame(width: 44, height: 44)
                    }
                    .buttonStyle(.glass)
                    .accessibilityLabel("Detener respuesta")
                    .help("Detener respuesta")
                } else {
                    Button {
                        guard canSend else { return }
                        chat.send(question)
                        draft = ""
                        composerFocused = false
                    } label: {
                        Image(systemName: "paperplane.fill").frame(width: 44, height: 44)
                    }
                    .buttonStyle(.glassProminent)
                    .tint(BrandColor.red)
                    .disabled(!canSend)
                    .accessibilityLabel("Enviar mensaje")
                    .help("Enviar mensaje")
                }
            }
            .padding(4)
            .background(.regularMaterial, in: .rect(cornerRadius: 24))
            if exceedsLimit {
                Text("El mensaje supera el límite de texto. Acórtalo para enviarlo.")
                    .font(.footnote).foregroundStyle(BrandColor.red)
            }
        }
    }

    private func openConversation(_ id: UUID?) {
        if id == nil || chat.selection != id { draft = "" }
        chat.select(id)
        showsHistory = false
        composerFocused = false
    }

    private func generate(_ pending: LocalChatRequest) async {
        let sessionID = session.sessionViewID
        do {
            guard offlineStore.isNetworkAvailable else { throw APIClient.APIError.localServerUnavailable }
            let api = APIClient(baseURLString: UserDefaults.standard.string(forKey: "apiBaseURL") ?? "")
            try await session.withValidAccessToken { token in
                try Task.checkCancellation()
                guard session.sessionViewID == sessionID else { throw CancellationError() }
                try await api.streamLocalChat(pending, bearerToken: token) { event in
                    guard !Task.isCancelled, session.sessionViewID == sessionID else { return }
                    chat.accept(event, requestID: pending.requestID)
                }
            }
        } catch {
            guard session.sessionViewID == sessionID else { return }
            if Task.isCancelled || error is CancellationError {
                chat.finish(pending.requestID, with: .stopped)
                return
            }
            let message: String
            if let apiError = error as? APIClient.APIError {
                message = apiError.localizedDescription
            } else if error is URLError {
                message = "No se pudo mantener la conexión. Verifica que la Mac y el servicio local estén activos."
            } else {
                message = "No se pudo completar la respuesta. Reintenta."
            }
            chat.finish(pending.requestID, with: .failed(message))
        }
    }
}

private struct ChatMarkdownView: View {
    let source: String

    var body: some View {
        let blocks = ChatMarkdown.blocks(source)
        VStack(alignment: .leading, spacing: AppSpacing.sm) {
            ForEach(blocks.indices, id: \.self) { index in
                blockView(blocks[index])
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .textSelection(.enabled)
    }

    @ViewBuilder
    private func blockView(_ block: ChatMarkdown.Block) -> some View {
        switch block {
        case let .text(content, heading, marker, depth, quoted):
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                if let marker {
                    Text(marker).foregroundStyle(.secondary).accessibilityHidden(true)
                }
                Text(content)
                    .font(headingFont(heading))
                    .accessibilityAddTraits(heading == nil ? [] : .isHeader)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .padding(.leading, CGFloat(max(0, min(depth, 5) - 1)) * 16)
            .padding(.leading, quoted ? 12 : 0)
            .overlay(alignment: .leading) {
                if quoted { Rectangle().fill(.secondary.opacity(0.35)).frame(width: 2) }
            }
        case .code(let code):
            ScrollView(.horizontal) {
                Text(code)
                    .font(.system(.callout, design: .monospaced))
                    .fixedSize(horizontal: true, vertical: false)
                    .padding(AppSpacing.sm)
            }
            .background(.primary.opacity(0.05), in: .rect(cornerRadius: 8))
        case .rule:
            Divider().accessibilityHidden(true)
        case let .table(columns, rows):
            tableView(columns: columns, rows: rows)
        }
    }

    private func tableView(columns: Int, rows: [ChatMarkdown.Row]) -> some View {
        let widths: [CGFloat] = (0..<columns).map { column in
            let longest = rows.map { $0.cells[column]?.characters.count ?? 0 }.max() ?? 0
            return longest <= 10 ? 76 : (longest <= 24 ? 148 : 240)
        }
        return ScrollView(.horizontal) {
            VStack(alignment: .leading, spacing: 1) {
                ForEach(rows.indices, id: \.self) { index in
                    HStack(alignment: .top, spacing: 0) {
                        ForEach(widths.indices, id: \.self) { column in
                            Text(rows[index].cells[column] ?? AttributedString())
                                .font(rows[index].header ? .subheadline.bold() : .subheadline)
                                .fixedSize(horizontal: false, vertical: true)
                                .padding(8)
                                .frame(width: widths[column], alignment: .leading)
                        }
                    }
                    .background(.primary.opacity(rows[index].header ? 0.09 : index.isMultiple(of: 2) ? 0.04 : 0.02))
                    .accessibilityAddTraits(rows[index].header ? .isHeader : [])
                }
            }
            .clipShape(.rect(cornerRadius: 8))
        }
    }

    private func headingFont(_ level: Int?) -> Font {
        switch level {
        case 1: .title2.bold()
        case 2: .title3.bold()
        case .some: .headline
        case nil: .body
        }
    }
}

import Foundation
import Observation

struct LocalChatMessage: Encodable {
    let role: String
    let content: String
}

struct LocalChatRequest: Encodable {
    let requestID: UUID
    let messages: [LocalChatMessage]

    enum CodingKeys: String, CodingKey {
        case requestID = "request_id"
        case messages
    }
}

struct LocalChatEvent: Decodable {
    enum Kind: String, Decodable { case delta, done, cancelled, error }

    let type: Kind
    let text: String?
    let reason: String?
    let message: String?
}

struct LocalChatTurn: Identifiable {
    enum Status: Equatable {
        case generating, complete, truncated, stopped, failed(String)

        var canRetry: Bool {
            switch self {
            case .stopped, .failed: true
            default: false
            }
        }
    }

    let id = UUID()
    let question: String
    var reply = ""
    var status = Status.generating
}

struct LocalChatConversation: Identifiable {
    let id = UUID()
    let createdAt = Date()
    var turns: [LocalChatTurn] = []
    var title: String { turns.first?.question ?? "Nueva conversación" }
}

@MainActor @Observable
final class LocalChatState {
    private(set) var conversations: [LocalChatConversation] = []
    private(set) var selection: UUID?
    private(set) var request: LocalChatRequest?

    var conversation: LocalChatConversation? {
        conversations.first { $0.id == selection }
    }

    func select(_ id: UUID?) {
        guard selection != id else { return }
        stop()
        selection = id
    }

    func send(_ question: String) {
        guard request == nil, !question.isEmpty, Self.fitsMessageLimit(question) else { return }
        if selection == nil {
            let conversation = LocalChatConversation()
            selection = conversation.id
            conversations.insert(conversation, at: 0)
        }
        guard let index = conversations.firstIndex(where: { $0.id == selection }) else { return }
        let messages = Self.history(from: conversations[index].turns, question: question)
        conversations[index].turns.append(LocalChatTurn(question: question))
        request = LocalChatRequest(requestID: UUID(), messages: messages)
    }

    func retry() {
        guard request == nil, let index = conversations.firstIndex(where: { $0.id == selection }),
              let turn = conversations[index].turns.last, turn.status.canRetry else { return }
        conversations[index].turns.removeLast()
        send(turn.question)
    }

    func stop() {
        guard let request else { return }
        finish(request.requestID, with: .stopped)
    }

    func accept(_ event: LocalChatEvent, requestID: UUID) {
        switch event.type {
        case .delta:
            guard let (conversation, turn) = activeTurn(requestID) else { return }
            conversations[conversation].turns[turn].reply += event.text ?? ""
        case .done:
            finish(requestID, with: event.reason == "length" ? .truncated : .complete)
        case .cancelled:
            finish(requestID, with: .stopped)
        case .error:
            finish(requestID, with: .failed(event.message ?? "El modelo local no pudo responder."))
        }
    }

    func finish(_ id: UUID, with status: LocalChatTurn.Status) {
        guard let (conversation, turn) = activeTurn(id) else { return }
        if status == .complete && conversations[conversation].turns[turn].reply.isEmpty {
            conversations[conversation].turns[turn].status = .failed("El modelo no devolvió texto.")
        } else {
            conversations[conversation].turns[turn].status = status
        }
        request = nil
    }

    private func activeTurn(_ id: UUID) -> (Int, Int)? {
        guard request?.requestID == id,
              let index = conversations.firstIndex(where: { $0.id == selection }),
              !conversations[index].turns.isEmpty else { return nil }
        return (index, conversations[index].turns.count - 1)
    }

    static func fitsMessageLimit(_ text: String) -> Bool {
        text.unicodeScalars.count <= 3000 && text.utf8.count <= 10_000
    }

    static func history(from turns: [LocalChatTurn], question: String) -> [LocalChatMessage] {
        var remaining = 10_000 - question.utf8.count
        var pairs: [[LocalChatMessage]] = []
        for turn in turns.reversed() where turn.status == .complete && !turn.reply.isEmpty {
            let reply = String(turn.reply.unicodeScalars.prefix(3000))
            let cost = turn.question.utf8.count + reply.utf8.count
            guard pairs.count < 7, cost <= remaining else { break }
            pairs.append([LocalChatMessage(role: "user", content: turn.question),
                          LocalChatMessage(role: "assistant", content: reply)])
            remaining -= cost
        }
        return pairs.reversed().flatMap { $0 } + [LocalChatMessage(role: "user", content: question)]
    }
}

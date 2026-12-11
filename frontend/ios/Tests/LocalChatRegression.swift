import Foundation

@main
struct LocalChatRegression {
    @MainActor
    static func main() throws {
        let chat = LocalChatState()
        chat.send(String(repeating: "🙂", count: 3000))
        precondition(chat.request == nil && chat.conversations.isEmpty)
        chat.send("Hola")
        let first = chat.request!.requestID
        let original = chat.selection
        let delta = try JSONDecoder().decode(
            LocalChatEvent.self, from: Data(#"{"type":"delta","text":"¡Hola!"}"#.utf8)
        )
        chat.accept(delta, requestID: first)
        chat.accept(.init(type: .done, text: nil, reason: "stop", message: nil), requestID: first)
        precondition(chat.conversation?.turns.last?.reply == "¡Hola!")
        chat.send("Otra pregunta")
        let second = chat.request!
        precondition(second.messages.map(\.role) == ["user", "assistant", "user"])
        chat.accept(delta, requestID: second.requestID)
        chat.stop()
        precondition(chat.conversation?.turns.last?.status == .stopped)
        chat.retry()
        let retry = chat.request!
        precondition(retry.requestID != second.requestID)
        precondition(retry.messages.map(\.content) == ["Hola", "¡Hola!", "Otra pregunta"])
        chat.accept(delta, requestID: second.requestID)
        precondition(chat.conversation?.turns.last?.reply == "")
        chat.select(nil)
        precondition(chat.request == nil && chat.conversation == nil)
        chat.send("Conversación privada")
        precondition(chat.request?.messages.count == 1)
        chat.select(original)
        precondition(chat.conversation?.turns.count == 2)

        let short = LocalChatTurn(question: "a", reply: "b", status: .complete)
        let long = LocalChatTurn(question: String(repeating: "a", count: 3000),
                                 reply: String(repeating: "🙂", count: 1500), status: .complete)
        let messages = LocalChatState.history(from: Array(repeating: short, count: 12), question: "c")
        precondition(messages.count == 15)
        precondition(LocalChatState.history(from: [short, long],
                                           question: String(repeating: "c", count: 1500)).count == 1)
        print("Chat: validación, flujo, cancelación, reintento, historial y aislamiento correctos.")
    }
}

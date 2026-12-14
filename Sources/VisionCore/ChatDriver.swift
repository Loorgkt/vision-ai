import Foundation

/// Абстракция «драйвера модели»: локальной или облачной.
/// Всё в приложении общается только с этим протоколом.
public protocol ChatDriver: Sendable {
    var descriptor: ModelDescriptor { get }

    /// Потоковая генерация ответа.
    /// `history` — сообщения диалога (последнее, как правило, — только что отправленное пользователем).
    func stream(history: [ChatMessage], systemPrompt: String?) -> AsyncThrowingStream<ChatStreamEvent, Error>
}

// MARK: - Wire-типы OpenAI Chat Completions

struct WireMessage: Encodable, Sendable {
    let role: String
    let content: String
}

struct ChatCompletionRequest: Encodable, Sendable {
    let model: String
    let messages: [WireMessage]
    let stream: Bool
}

struct ChatCompletionChunk: Decodable, Sendable {
    struct Choice: Decodable, Sendable {
        struct Delta: Decodable, Sendable { let content: String? }
        struct Message: Decodable, Sendable { let content: String? }
        let delta: Delta?
        let message: Message?
        let finish_reason: String?
    }
    struct Usage: Decodable, Sendable {
        let prompt_tokens: Int?
        let completion_tokens: Int?
    }
    let choices: [Choice]?
    let usage: Usage?
}

struct ChatCompletionResponse: Decodable, Sendable {
    struct Choice: Decodable, Sendable {
        struct Message: Decodable, Sendable { let content: String? }
        let message: Message?
    }
    let choices: [Choice]?
    let usage: ChatCompletionChunk.Usage?
}

import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

/// Драйвер любого OpenAI-совместимого endpoint (Groq, OpenRouter, Gemini, Mistral, свой сервер).
/// Стриминг через SSE; при не-стримовом ответе — автоматический фолбэк.
///
/// Транспорт:
/// - Darwin (iOS/macOS): `URLSession.bytes` — настоящий поток байтов из сети;
/// - Linux (юнит-тесты ядра): `URLSession.data` — тело целиком, SSE разбирается
///   построчно; сценарий парсера и событий идентичен.
public struct OpenAICompatibleDriver: ChatDriver {
    public let descriptor: ModelDescriptor

    private let baseURL: URL
    private let apiKey: String
    private let modelName: String
    private let providerName: String

    public init(
        descriptor: ModelDescriptor,
        baseURL: URL,
        apiKey: String,
        modelName: String,
        providerName: String
    ) {
        self.descriptor = descriptor
        self.baseURL = baseURL
        self.apiKey = apiKey
        self.modelName = modelName
        self.providerName = providerName
    }

    // MARK: - ChatDriver

    public func stream(
        history: [ChatMessage],
        systemPrompt: String?
    ) -> AsyncThrowingStream<ChatStreamEvent, Error> {
        AsyncThrowingStream { continuation in
            let task = Task {
                do {
                    try Task.checkCancellation()

                    let endpoint = baseURL.appendingPathComponent("chat/completions")
                    var request = URLRequest(url: endpoint)
                    request.httpMethod = "POST"
                    request.setValue("Bearer \(apiKey)", forHTTPHeaderField: "Authorization")
                    request.setValue("application/json", forHTTPHeaderField: "Content-Type")
                    request.timeoutInterval = 120

                    let body = ChatCompletionRequest(
                        model: modelName,
                        messages: Self.wireMessages(history: history, systemPrompt: systemPrompt),
                        stream: true
                    )
                    request.httpBody = try JSONEncoder().encode(body)

                    // Разбор SSE-полезных нагрузок: общий для обеих платформ.
                    var sawDone = false
                    var streamUsage: TokenUsage?
                    func handle(payload: String) {
                        guard !sawDone else { return }
                        if let usage = Self.usage(fromSSEPayload: payload) {
                            streamUsage = usage
                        }
                        for event in Self.events(fromSSEPayload: payload, done: &sawDone) {
                            continuation.yield(event)
                        }
                    }

                    #if canImport(Darwin)

                    let (bytes, response) = try await URLSession.shared.bytes(for: request)
                    guard let http = response as? HTTPURLResponse else {
                        throw VisionError.network("Сервер не вернул HTTP-ответ.")
                    }
                    guard http.statusCode == 200 else {
                        var data = Data()
                        for try await byte in bytes {
                            data.append(byte)
                            if data.count > 16_384 { break }
                        }
                        throw Self.mapHTTPError(
                            status: http.statusCode,
                            body: String(data: data, encoding: .utf8) ?? "",
                            provider: providerName
                        )
                    }

                    continuation.yield(.started(descriptor))
                    let contentType = http.value(forHTTPHeaderField: "Content-Type") ?? ""

                    if contentType.contains("text/event-stream") {
                        var parser = SSEParser()
                        for try await line in bytes.lines {
                            try Task.checkCancellation()
                            for payload in parser.feed(line + "\n") {
                                handle(payload: payload)
                            }
                        }
                        for payload in parser.finish() {
                            handle(payload: payload)
                        }
                        continuation.yield(.finished(streamUsage))
                    } else {
                        var data = Data()
                        for try await byte in bytes { data.append(byte) }
                        try Self.emitNonStream(data: data, yield: { continuation.yield($0) })
                    }

                    #else

                    let (data, response) = try await URLSession.shared.data(for: request)
                    guard let http = response as? HTTPURLResponse else {
                        throw VisionError.network("Сервер не вернул HTTP-ответ.")
                    }
                    guard http.statusCode == 200 else {
                        throw Self.mapHTTPError(
                            status: http.statusCode,
                            body: String(data: data, encoding: .utf8) ?? "",
                            provider: providerName
                        )
                    }

                    continuation.yield(.started(descriptor))
                    let contentType = http.value(forHTTPHeaderField: "Content-Type") ?? ""

                    if contentType.contains("text/event-stream") {
                        guard let text = String(data: data, encoding: .utf8) else {
                            throw VisionError.decoding("Тело SSE-ответа не является UTF-8.")
                        }
                        var parser = SSEParser()
                        for line in text.split(separator: "\n", omittingEmptySubsequences: false) {
                            for payload in parser.feed(String(line) + "\n") {
                                handle(payload: payload)
                            }
                        }
                        for payload in parser.finish() {
                            handle(payload: payload)
                        }
                        continuation.yield(.finished(streamUsage))
                    } else {
                        try Self.emitNonStream(data: data, yield: { continuation.yield($0) })
                    }

                    #endif

                    continuation.finish()
                } catch {
                    continuation.finish(throwing: VisionError.wrap(error, provider: providerName))
                }
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }

    // MARK: - Разбор событий

    /// Преобразует data-нагрузку SSE в события; выставляет `done` при [DONE].
    static func events(fromSSEPayload payload: String, done: inout Bool) -> [ChatStreamEvent] {
        guard !done else { return [] }
        if payload == "[DONE]" {
            done = true
            return []
        }
        guard let data = payload.data(using: .utf8),
              let chunk = try? JSONDecoder().decode(ChatCompletionChunk.self, from: data) else {
            return [] // служебные/мусорные события пропускаем
        }
        if let piece = chunk.choices?.first?.delta?.content, !piece.isEmpty {
            return [.delta(piece)]
        }
        if let piece = chunk.choices?.first?.message?.content, !piece.isEmpty {
            return [.delta(piece)]
        }
        return []
    }

    /// Не-стримовый ответ: {choices:[{message:{content}}]} → события.
    static func emitNonStream(data: Data, yield: (ChatStreamEvent) -> Void) throws {
        let decoded = try? JSONDecoder().decode(ChatCompletionResponse.self, from: data)
        if let text = decoded?.choices?.first?.message?.content, !text.isEmpty {
            yield(.delta(text))
            yield(.finished(usage(from: decoded?.usage)))
        } else {
            let detail = String(data: data.prefix(300), encoding: .utf8) ?? ""
            throw VisionError.decoding("Пустой ответ модели (не-стримовый формат). \(detail)")
        }
    }

    private static func usage(from usage: ChatCompletionChunk.Usage?) -> TokenUsage? {
        guard let usage else { return nil }
        return TokenUsage(
            promptTokens: usage.prompt_tokens ?? 0,
            completionTokens: usage.completion_tokens ?? 0
        )
    }

    // MARK: - Сообщения

    static func wireMessages(history: [ChatMessage], systemPrompt: String?) -> [WireMessage] {
        var messages: [WireMessage] = []
        if let systemPrompt, !systemPrompt.isEmpty {
            messages.append(WireMessage(role: "system", content: systemPrompt))
        }
        // Ограничиваем историю, чтобы не раздувать контекст бесплатных моделей
        for message in history.suffix(40) where !message.content.isEmpty {
            messages.append(WireMessage(role: message.role.rawValue, content: message.content))
        }
        return messages
    }

    // MARK: - Ошибки HTTP (чистая функция — тестируется)

    static func mapHTTPError(status: Int, body: String, provider: String) -> VisionError {
        switch status {
        case 401, 403:
            return .unauthorized(provider: provider)
        case 429:
            // Для лимитов берём только JSON-сообщение: HTML-заглушку пользователю показывать бессмысленно.
            return .rateLimited(provider: provider, detail: jsonMessage(body))
        case 400:
            // Gemini отдаёт 400 вместо 401, когда ключа/заголовка нет — эвристика по тексту.
            let detail = shortDetail(body)
            if Self.looksLikeAuthProblem(detail) {
                return .unauthorized(provider: provider)
            }
            return .httpError(provider: provider, status: status, detail: detail)
        case 404, 422:
            return .httpError(provider: provider, status: status, detail: shortDetail(body))
        default:
            return .httpError(provider: provider, status: status, detail: shortDetail(body))
        }
    }

    /// Эвристика: текст ошибки похож на проблему авторизации (ключ не задан/неверен).
    static func looksLikeAuthProblem(_ detail: String) -> Bool {
        let lower = detail.lowercased()
        let markers = ["authorization", "api key", "apikey", "api_key", "credential", "unauthenticated", "missing or invalid auth"]
        return markers.contains { lower.contains($0) }
    }

    /// Usage-чанк потока ({"usage":{...}}) → TokenUsage, если встречается.
    static func usage(fromSSEPayload payload: String) -> TokenUsage? {
        guard let data = payload.data(using: .utf8),
              let chunk = try? JSONDecoder().decode(ChatCompletionChunk.self, from: data),
              let usage = chunk.usage else { return nil }
        return TokenUsage(
            promptTokens: usage.prompt_tokens ?? 0,
            completionTokens: usage.completion_tokens ?? 0
        )
    }

    /// Сообщение из JSON-тела ошибки ({"error":{"message":"…"}}, {"message":"…"},
    /// {"detail":"…"} или массив вида Gemini); nil, если это не JSON.
    static func jsonMessage(_ body: String) -> String? {
        guard let data = body.data(using: .utf8),
              let root = try? JSONSerialization.jsonObject(with: data) else {
            return nil
        }
        // Gemini оборачивает ошибку в массив: [{"error":{...}}]
        if let array = root as? [[String: Any]] {
            guard let object = array.first else { return nil }
            return messageFromJSONObject(object)
        }
        if let object = root as? [String: Any] {
            return messageFromJSONObject(object)
        }
        return nil
    }

    private static func messageFromJSONObject(_ object: [String: Any]) -> String? {
        if let error = object["error"] as? [String: Any], let message = error["message"] as? String {
            return String(message.prefix(300))
        }
        if let message = object["message"] as? String {
            return String(message.prefix(300))
        }
        if let detail = object["detail"] as? String {           // конвенция FastAPI/Mistral
            return String(detail.prefix(300))
        }
        return nil
    }

    /// Достаёт человекочитаемое сообщение из JSON-тела ошибки; для не-JSON — первый кусок тела.
    static func shortDetail(_ body: String) -> String {
        if let message = jsonMessage(body) { return message }
        return String(body.prefix(300))
    }
}

import Foundation
#if canImport(FoundationModels)
import FoundationModels
#endif

/// Локальный драйвер Apple Foundation Models (on-device, iOS 26+).
/// Бесплатно, работает офлайн, данные не покидают устройство.
public struct OnDeviceDriver: ChatDriver {
    public let descriptor = ModelDescriptor(
        driverID: ProviderCatalog.onDeviceDriverID,
        displayName: "Apple · на устройстве",
        modelName: "Foundation Model"
    )

    public init() {}

    // MARK: - Доступность

    public enum Status: Sendable, Equatable {
        case available
        case unavailable(String)
    }

    public static func status() -> Status {
        #if canImport(FoundationModels)
        guard #available(iOS 26.0, *) else {
            return .unavailable("Требуется iOS 26 или новее.")
        }
        switch SystemLanguageModel.default.availability {
        case .available:
            return .available
        case .unavailable(let reason):
            switch reason {
            case .deviceNotEligible:
                return .unavailable("Устройство не поддерживает Apple Intelligence.")
            case .appleIntelligenceNotEnabled:
                return .unavailable("Включите Apple Intelligence: Настройки → Общие → Язык и регион → Apple Intelligence.")
            case .modelNotReady:
                return .unavailable("Модель ещё скачивается — подключитесь к Wi-Fi и подождите.")
            @unknown default:
                return .unavailable("Модель недоступна (неизвестная причина).")
            }
        }
        #else
        return .unavailable("Фреймворк FoundationModels отсутствует в этой сборке.")
        #endif
    }

    // MARK: - ChatDriver

    public func stream(
        history: [ChatMessage],
        systemPrompt: String?
    ) -> AsyncThrowingStream<ChatStreamEvent, Error> {
        AsyncThrowingStream { continuation in
            let task = Task {
                #if canImport(FoundationModels)
                guard #available(iOS 26.0, *) else {
                    continuation.finish(throwing: VisionError.onDeviceUnavailable(reason: "Требуется iOS 26 или новее."))
                    return
                }
                switch Self.status() {
                case .available:
                    break
                case .unavailable(let reason):
                    continuation.finish(throwing: VisionError.onDeviceUnavailable(reason: reason))
                    return
                }

                do {
                    let instructions = systemPrompt ?? Self.defaultInstructions
                    let session = LanguageModelSession(instructions: instructions)
                    let prompt = Self.buildPrompt(history: history)

                    continuation.yield(.started(descriptor))

                    for try await partial in session.streamResponse(to: prompt) {
                        try Task.checkCancellation()
                        continuation.yield(.delta("\(partial.content)"))
                    }
                    continuation.yield(.finished(nil))
                    continuation.finish()
                } catch is CancellationError {
                    continuation.finish(throwing: VisionError.cancelled)
                } catch {
                    continuation.finish(throwing: VisionError.wrap(error, provider: "Apple"))
                }
                #else
                continuation.finish(
                    throwing: VisionError.onDeviceUnavailable(reason: "Фреймворк FoundationModels отсутствует в этой сборке.")
                )
                #endif
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }

    // MARK: - Сборка промпта

    static let defaultInstructions = """
    Ты — VISION AI, персональный искусственный интеллект и автономный программист. \
    Помогаешь пользователю решать задачи, объясняешь сложные темы и создаёшь программный код. \
    Отвечай на языке пользователя. Пиши код аккуратно и полностью. \
    Если задача тебе не по силам — честно скажи об этом и предложи варианты, ничего не выдумывай.
    """

    /// Локальная модель маленькая (8K контекста): отдаём ей краткую форму последних сообщений.
    static func buildPrompt(history: [ChatMessage], maxMessages: Int = 12) -> String {
        let recent = history.suffix(maxMessages)
        guard recent.count > 1 else {
            return recent.last?.content ?? ""
        }
        var lines: [String] = ["Диалог с пользователем:"]
        for message in recent {
            let speaker = message.role == .user ? "Пользователь" : "VISION AI"
            lines.append("\(speaker): \(message.content)")
        }
        lines.append("Продолжи диалог. Ответь на последнее сообщение пользователя.")
        return lines.joined(separator: "\n")
    }
}

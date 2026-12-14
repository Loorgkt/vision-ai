import Foundation

/// Проверка подключения к модели: минимальный реальный запрос через драйвер.
/// Ничего не имитирует — если модель ответила, подключение работает; если нет,
/// возвращается человекочитаемая причина (нет ключа, лимит, сеть и т.п.).
public enum ConnectionProbe {
    public enum Result: Sendable, Equatable {
        /// Модель ответила (первые символы ответа — для отображения).
        case ok(response: String)
        /// Подключение не удалось — с причиной на языке пользователя.
        case failed(message: String)
    }

    /// Пробный запрос: одно короткое сообщение, без системного промпта.
    public static func test(driver: any ChatDriver) async -> Result {
        let probeMessage = ChatMessage(
            conversationID: "connection-probe",
            role: .user,
            content: "Ответь одним словом: ок"
        )
        var response = ""
        do {
            for try await event in driver.stream(history: [probeMessage], systemPrompt: nil) {
                if case .delta(let piece) = event {
                    response += piece
                }
            }
        } catch {
            let visionError = VisionError.wrap(error, provider: driver.descriptor.displayName)
            return .failed(message: visionError.localizedDescription)
        }

        let trimmed = response.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else {
            return .failed(message: "Модель завершила ответ без текста — подключение не подтверждено.")
        }
        return .ok(response: String(trimmed.prefix(200)))
    }
}

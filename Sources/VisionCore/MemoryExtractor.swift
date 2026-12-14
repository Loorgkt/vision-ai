import Foundation

/// Извлечение долговровременных фактов из диалога силами выбранной модели
/// (локальной или облачной — работает через общий протокол `ChatDriver`).
public enum MemoryExtractor {
    /// Извлечение запускается каждые N сообщений пользователя (см. `shouldExtract`).
    public static let extractionInterval = 3

    /// Максимум сообщений истории, передаваемых модели для извлечения.
    public static let historyLimit = 12

    /// Политика: извлекать раз в `extractionInterval` сообщений пользователя, если включено.
    public static func shouldExtract(userMessageCount: Int, enabled: Bool) -> Bool {
        guard enabled, userMessageCount > 0 else { return false }
        return userMessageCount % extractionInterval == 0
    }

    public static let extractionSystemPrompt = """
    Ты — система долговровременной памяти ассистента VISION AI. \
    Из диалога извлеки только устойчивые факты о пользователе: имя, предпочтения, цели, \
    проекты, важные обстоятельства. Не извлекай приветствия, благодарности, разовые поручения, \
    содержимое кода и временные детали. Отвечай ТОЛЬКО JSON-массивом строк на языке пользователя, \
    без пояснений и без markdown. Если фактов нет — верни [].
    """

    /// Запрос модели: собрать факты из последних сообщений диалога.
    public static func extract(messages: [ChatMessage], driver: ChatDriver) async throws -> [String] {
        guard !messages.isEmpty else { return [] }
        let recent = Array(messages.suffix(historyLimit))
        var response = ""
        for try await event in driver.stream(history: recent, systemPrompt: extractionSystemPrompt) {
            if case .delta(let piece) = event {
                response += piece
            }
        }
        return parseFacts(from: response)
    }

    /// Разбор ответа модели: JSON-массив строк (допускаются ```json-ограждения
    /// и объект вида {"facts": [...]}). Мусор → пустой массив, без ошибок.
    public static func parseFacts(from raw: String) -> [String] {
        var candidate = raw.trimmingCharacters(in: .whitespacesAndNewlines)

        // Снять markdown-ограждение ```json ... ```
        if candidate.hasPrefix("```") {
            if let firstNewline = candidate.firstIndex(of: "\n") {
                candidate = String(candidate[candidate.index(after: firstNewline)...])
            }
            if candidate.hasSuffix("```") {
                candidate = String(candidate.dropLast(3))
            }
            candidate = candidate.trimmingCharacters(in: .whitespacesAndNewlines)
        }

        // Вырезать первый [...] или {...}
        if let start = candidate.firstIndex(where: { $0 == "[" || $0 == "{" }),
           let end = candidate.lastIndex(where: { $0 == "]" || $0 == "}" }),
           start < end {
            candidate = String(candidate[start...end])
        }

        guard let data = candidate.data(using: .utf8),
              let object = try? JSONSerialization.jsonObject(with: data) else {
            return []
        }

        let array: [Any]
        if let list = object as? [Any] {
            array = list
        } else if let dict = object as? [String: Any], let list = dict["facts"] as? [Any] {
            array = list
        } else {
            return []
        }

        return array.compactMap { item in
            guard let text = item as? String else { return nil }
            let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !trimmed.isEmpty, trimmed.count <= 500 else { return nil }
            return trimmed
        }
    }

    /// Сохранить факты с защитой от дубликатов. Возвращает число реально сохранённых.
    @discardableResult
    public static func store(
        _ facts: [String],
        into store: MemoryStore,
        conversationID: String? = nil
    ) throws -> Int {
        var stored = 0
        for fact in facts {
            guard try !store.containsSimilar(fact) else { continue }
            try store.add(text: fact, conversationID: conversationID)
            stored += 1
        }
        return stored
    }
}

/// Сборка системного промпта чата с учётом долговровременной памяти.
public enum MemoryContext {
    public static let maxFacts = 20

    /// `nil`, если передавать нечего (модель получает `systemPrompt: nil` как раньше).
    public static func chatSystemPrompt(facts: [String], base: String? = nil) -> String? {
        func isMeaningful(_ text: String) -> Bool {
            !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        }
        let active = Array(
            facts.filter(isMeaningful).prefix(maxFacts)
        )
        let trimmedBase = base?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let hasBase = !trimmedBase.isEmpty
        guard !active.isEmpty || hasBase else { return nil }

        var parts: [String] = []
        if hasBase {
            parts.append(trimmedBase)
        }
        if !active.isEmpty {
            let list = active.map { "- \($0)" }.joined(separator: "\n")
            parts.append(
                "Долговременная память о пользователе (учитывай, когда уместно, не пересказывай в ответе):\n\(list)"
            )
        }
        return parts.joined(separator: "\n\n")
    }
}

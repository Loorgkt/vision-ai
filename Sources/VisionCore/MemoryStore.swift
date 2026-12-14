import Foundation

// MARK: - Модель

/// Долговровременный факт о пользователе (хранится вне диалогов, попадает в контекст модели).
public struct MemoryFact: Codable, Identifiable, Sendable, Equatable {
    public let id: String
    public var text: String
    public var category: String
    public var conversationID: String?
    public var createdAt: Date
    public var archived: Bool

    public init(
        id: String = UUID().uuidString,
        text: String,
        category: String = MemoryCategory.fact.rawValue,
        conversationID: String? = nil,
        createdAt: Date = Date(),
        archived: Bool = false
    ) {
        self.id = id
        self.text = text
        self.category = category
        self.conversationID = conversationID
        self.createdAt = createdAt
        self.archived = archived
    }
}

/// Категории фактов (для группировки и фильтрации в интерфейсе).
public enum MemoryCategory: String, CaseIterable, Sendable {
    case fact
    case preference
    case project
    case person

    public var title: String {
        switch self {
        case .fact: return "Факт"
        case .preference: return "Предпочтение"
        case .project: return "Проект"
        case .person: return "Человек"
        }
    }

    public var systemImage: String {
        switch self {
        case .fact: return "info.circle"
        case .preference: return "star"
        case .project: return "folder"
        case .person: return "person"
        }
    }
}

public enum MemoryStoreError: Error, Sendable, Equatable {
    case emptyText
    case notFound
}

// MARK: - Хранилище

/// Хранилище долговровременной памяти: SQLite + полнотекстовый поиск (FTS5).
/// Память переживает перезапуски и не привязана к конкретному диалогу.
public final class MemoryStore: @unchecked Sendable {
    private let db: SQLiteDB

    public init(db: SQLiteDB) {
        self.db = db
    }

    /// Добавить факт. Дубликаты (по нормализованному тексту) не проверяются здесь —
    /// см. `containsSimilar` / `MemoryExtractor.store`.
    @discardableResult
    public func add(
        text: String,
        category: String = MemoryCategory.fact.rawValue,
        conversationID: String? = nil,
        createdAt: Date = Date()
    ) throws -> MemoryFact {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { throw MemoryStoreError.emptyText }

        let fact = MemoryFact(
            text: trimmed,
            category: category,
            conversationID: conversationID,
            createdAt: createdAt
        )
        try db.execute(
            """
            INSERT INTO memories (id, text, category, conversation_id, created_at, archived)
            VALUES (?, ?, ?, ?, ?, 0);
            """,
            [
                .text(fact.id),
                .text(fact.text),
                .text(fact.category),
                fact.conversationID.map(SQLValue.text) ?? .null,
                .real(fact.createdAt.timeIntervalSince1970),
            ]
        )
        try db.execute(
            "INSERT INTO memories_fts (text, id) VALUES (?, ?);",
            [.text(fact.text), .text(fact.id)]
        )
        return fact
    }

    /// Список фактов (новые сверху). Архивные — только по явному запросу.
    public func facts(includeArchived: Bool = false) throws -> [MemoryFact] {
        let sql = includeArchived
            ? """
            SELECT id, text, category, conversation_id, created_at, archived
            FROM memories ORDER BY created_at DESC, rowid DESC;
            """
            : """
            SELECT id, text, category, conversation_id, created_at, archived
            FROM memories WHERE archived = 0 ORDER BY created_at DESC, rowid DESC;
            """
        return try mapFacts(db.query(sql))
    }

    /// Полнотекстовый поиск по активным фактам. Недопустимые символы запроса отбрасываются.
    public func search(query: String) throws -> [MemoryFact] {
        let ftsQuery = Self.sanitizeFTSQuery(query)
        guard !ftsQuery.isEmpty else { return [] }
        // FTS5: MATCH только по неалиасному имени fts-таблицы (алиас даёт «no such column»).
        let rows = try db.query(
            """
            SELECT m.id, m.text, m.category, m.conversation_id, m.created_at, m.archived
            FROM memories_fts
            JOIN memories m ON m.id = memories_fts.id
            WHERE memories_fts MATCH ? AND m.archived = 0
            ORDER BY m.created_at DESC, m.rowid DESC;
            """,
            [.text(ftsQuery)]
        )
        return try mapFacts(rows)
    }

    public func fact(id: String) throws -> MemoryFact? {
        let rows = try db.query(
            """
            SELECT id, text, category, conversation_id, created_at, archived
            FROM memories WHERE id = ? LIMIT 1;
            """,
            [.text(id)]
        )
        return try rows.first.map { try mapFact($0) }
    }

    public func delete(id: String) throws {
        try db.execute("DELETE FROM memories WHERE id = ?;", [.text(id)])
        try db.execute("DELETE FROM memories_fts WHERE id = ?;", [.text(id)])
    }

    public func setArchived(_ archived: Bool, id: String) throws {
        try db.execute(
            "UPDATE memories SET archived = ? WHERE id = ?;",
            [.integer(archived ? 1 : 0), .text(id)]
        )
    }

    public func count(includeArchived: Bool = false) throws -> Int {
        let sql = includeArchived
            ? "SELECT COUNT(*) AS cnt FROM memories;"
            : "SELECT COUNT(*) AS cnt FROM memories WHERE archived = 0;"
        let rows = try db.query(sql)
        if case .integer(let value) = rows.first?["cnt"] ?? .null { return Int(value) }
        return 0
    }

    /// Похож ли текст на уже сохранённый факт (нормализованное равенство или вхождение).
    /// Защита от дубликатов при автоматическом извлечении.
    public func containsSimilar(_ text: String) throws -> Bool {
        let candidate = Self.normalize(text)
        guard !candidate.isEmpty else { return false }
        let existing = try facts(includeArchived: true).map { Self.normalize($0.text) }
        for fact in existing {
            if fact == candidate { return true }
            let shorter = fact.count <= candidate.count ? fact : candidate
            let longer = fact.count <= candidate.count ? candidate : fact
            // Вхождение считаем дубликатом только для осмысленно длинных строк,
            // чтобы «да» не совпадало с любым текстом.
            if shorter.count >= 10 && longer.contains(shorter) { return true }
        }
        return false
    }

    /// Факты для вставки в системный промпт чата (свежие, без архива, лимит штук).
    public func contextFacts(limit: Int = 20) throws -> [String] {
        try facts().prefix(limit).map(\.text)
    }

    // MARK: - Внутреннее

    private func mapFacts(_ rows: [[String: SQLValue]]) throws -> [MemoryFact] {
        try rows.map { try mapFact($0) }
    }

    private func mapFact(_ row: [String: SQLValue]) throws -> MemoryFact {
        guard let id = row.string("id"),
              let text = row.string("text"),
              let category = row.string("category"),
              let created = row.double("created_at") else {
            throw SQLiteDBError.stepFailed("Строка memories повреждена.")
        }
        let archived: Bool
        if case .integer(let value) = row["archived"] ?? .null {
            archived = value != 0
        } else {
            archived = false
        }
        return MemoryFact(
            id: id,
            text: text,
            category: category,
            conversationID: row.optionalString("conversation_id"),
            createdAt: Date(timeIntervalSince1970: created),
            archived: archived
        )
    }

    /// Запрос в синтаксис FTS5: слова в кавычках + префиксный wildcard, связка OR.
    static func sanitizeFTSQuery(_ raw: String) -> String {
        let words = raw
            .split { !$0.isLetter && !$0.isNumber }
            .map(String.init)
            .filter { !$0.isEmpty }
        guard !words.isEmpty else { return "" }
        return words
            .map { "\"\($0)\"*" }
            .joined(separator: " OR ")
    }

    /// Нормализация для сравнения дубликатов: нижний регистр, слова через пробел.
    static func normalize(_ text: String) -> String {
        text
            .lowercased()
            .split(whereSeparator: { !$0.isLetter && !$0.isNumber })
            .joined(separator: " ")
    }
}

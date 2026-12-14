import Foundation

/// Расположение базы приложения.
public enum AppDatabase {
    public static func defaultPath() throws -> String {
        let support = try FileManager.default.url(
            for: .applicationSupportDirectory,
            in: .userDomainMask,
            appropriateFor: nil,
            create: true
        )
        let directory = support.appendingPathComponent("VisionAI", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        return directory.appendingPathComponent("vision.db").path
    }

    public static func openDefault() throws -> SQLiteDB {
        try SQLiteDB(path: defaultPath())
    }
}

/// Работа с диалогами и сообщениями (Etап 1: история переживает перезапуск).
public final class ConversationRepository: @unchecked Sendable {
    private let db: SQLiteDB

    public init(db: SQLiteDB) {
        self.db = db
    }

    // MARK: - Диалоги

    public func createConversation(title: String = "Новый диалог") throws -> Conversation {
        let conversation = Conversation(title: title)
        try db.execute(
            "INSERT INTO conversations (id, title, created_at, updated_at) VALUES (?, ?, ?, ?);",
            [
                .text(conversation.id),
                .text(conversation.title),
                .real(conversation.createdAt.timeIntervalSince1970),
                .real(conversation.updatedAt.timeIntervalSince1970),
            ]
        )
        return conversation
    }

    public func conversations() throws -> [Conversation] {
        let rows = try db.query(
            "SELECT id, title, created_at, updated_at FROM conversations ORDER BY updated_at DESC;"
        )
        return rows.compactMap { row in
            guard let id = row.string("id"),
                  let title = row.string("title"),
                  let created = row.double("created_at"),
                  let updated = row.double("updated_at") else { return nil }
            return Conversation(
                id: id,
                title: title,
                createdAt: Date(timeIntervalSince1970: created),
                updatedAt: Date(timeIntervalSince1970: updated)
            )
        }
    }

    public func conversation(id: String) throws -> Conversation? {
        let rows = try db.query(
            "SELECT id, title, created_at, updated_at FROM conversations WHERE id = ? LIMIT 1;",
            [.text(id)]
        )
        guard let row = rows.first,
              let title = row.string("title"),
              let created = row.double("created_at"),
              let updated = row.double("updated_at") else { return nil }
        return Conversation(
            id: id,
            title: title,
            createdAt: Date(timeIntervalSince1970: created),
            updatedAt: Date(timeIntervalSince1970: updated)
        )
    }

    public func renameConversation(id: String, title: String) throws {
        try db.execute(
            "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?;",
            [.text(title), .real(Date().timeIntervalSince1970), .text(id)]
        )
    }

    public func touchConversation(id: String) throws {
        try db.execute(
            "UPDATE conversations SET updated_at = ? WHERE id = ?;",
            [.real(Date().timeIntervalSince1970), .text(id)]
        )
    }

    public func deleteConversation(id: String) throws {
        try db.execute("DELETE FROM messages WHERE conversation_id = ?;", [.text(id)])
        try db.execute("DELETE FROM conversations WHERE id = ?;", [.text(id)])
    }

    // MARK: - Сообщения

    public func appendMessage(_ message: ChatMessage) throws {
        try db.execute(
            """
            INSERT INTO messages (id, conversation_id, role, content, driver_id, model_name, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?);
            """,
            [
                .text(message.id),
                .text(message.conversationID),
                .text(message.role.rawValue),
                .text(message.content),
                message.driverID.map(SQLValue.text) ?? .null,
                message.modelName.map(SQLValue.text) ?? .null,
                .real(message.createdAt.timeIntervalSince1970),
            ]
        )
        try touchConversation(id: message.conversationID)
    }

    /// Заменить содержимое сообщения (ассистент дописывает ответ — используем при потоковой генерации).
    public func updateMessageContent(id: String, content: String) throws {
        try db.execute("UPDATE messages SET content = ? WHERE id = ?;", [.text(content), .text(id)])
    }

    public func messages(conversationID: String) throws -> [ChatMessage] {
        let rows = try db.query(
            """
            SELECT id, conversation_id, role, content, driver_id, model_name, created_at
            FROM messages WHERE conversation_id = ? ORDER BY created_at ASC, rowid ASC;
            """,
            [.text(conversationID)]
        )
        return rows.compactMap { row in
            guard let id = row.string("id"),
                  let roleRaw = row.string("role"),
                  let role = ChatRole(rawValue: roleRaw),
                  let content = row.string("content"),
                  let created = row.double("created_at") else { return nil }
            return ChatMessage(
                id: id,
                conversationID: conversationID,
                role: role,
                content: content,
                driverID: row.optionalString("driver_id"),
                modelName: row.optionalString("model_name"),
                createdAt: Date(timeIntervalSince1970: created)
            )
        }
    }

    public func messageCount(conversationID: String) throws -> Int {
        let rows = try db.query(
            "SELECT COUNT(*) AS cnt FROM messages WHERE conversation_id = ?;",
            [.text(conversationID)]
        )
        if case .integer(let count) = rows.first?["cnt"] ?? .null { return Int(count) }
        return 0
    }
}

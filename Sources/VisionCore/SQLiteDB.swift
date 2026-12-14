import Foundation
#if canImport(SQLite3)
import SQLite3
#else
import CSQLite
#endif

/// Значение параметра SQL.
public enum SQLValue: Sendable, Equatable {
    case null
    case integer(Int64)
    case real(Double)
    case text(String)
}

public enum SQLiteDBError: Error, Sendable, Equatable {
    case openFailed(String)
    case prepareFailed(String)
    case stepFailed(String)
    case bindFailed(String)
    case transactionFailed(String)

    var message: String {
        switch self {
        case .openFailed(let m), .prepareFailed(let m), .stepFailed(let m),
             .bindFailed(let m), .transactionFailed(let m):
            return m
        }
    }
}

/// Тонкая обёртка над SQLite3 (системная библиотека, без внешних зависимостей).
/// Один поток — один объект; потокобезопасность — через внутреннюю блокировку.
public final class SQLiteDB: @unchecked Sendable {
    private var db: OpaquePointer?
    private let lock = NSLock()
    public let path: String

    /// Открыть базу (создав каталоги) и выполнить миграции.
    public init(path: String) throws {
        self.path = path
        let directory = (path as NSString).deletingLastPathComponent
        if !directory.isEmpty {
            try FileManager.default.createDirectory(
                atPath: directory,
                withIntermediateDirectories: true,
                attributes: nil
            )
        }

        var handle: OpaquePointer?
        let flags = SQLITE_OPEN_CREATE | SQLITE_OPEN_READWRITE | SQLITE_OPEN_FULLMUTEX
        guard sqlite3_open_v2(path, &handle, flags, nil) == SQLITE_OK, let handle else {
            let message = handle.map { String(cString: sqlite3_errmsg($0)) } ?? "нет описания"
            throw SQLiteDBError.openFailed("Не удалось открыть базу: \(message)")
        }
        db = handle

        do {
            try execute("PRAGMA journal_mode=WAL;")
            try execute("PRAGMA foreign_keys=ON;")
            try migrateIfNeeded()
        } catch {
            sqlite3_close(db)
            db = nil
            throw error
        }
    }

    deinit {
        if db != nil {
            sqlite3_close(db)
        }
    }

    // MARK: - Миграции

    private func migrateIfNeeded() throws {
        let current = try userVersion()
        if current < 1 {
            try execute("""
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
            """)
            try execute("""
                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL
                        REFERENCES conversations(id) ON DELETE CASCADE,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    driver_id TEXT,
                    model_name TEXT,
                    created_at REAL NOT NULL
                );
            """)
            try execute("""
                CREATE INDEX IF NOT EXISTS idx_messages_conversation
                    ON messages(conversation_id, created_at);
            """)
            try execute("PRAGMA user_version = 1;")
        }
        if current < 2 {
            // Этап 2: долговровременная память (факты о пользователе) + полнотекстовый поиск.
            try execute(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    id TEXT PRIMARY KEY,
                    text TEXT NOT NULL,
                    category TEXT NOT NULL,
                    conversation_id TEXT,
                    created_at REAL NOT NULL,
                    archived INTEGER NOT NULL DEFAULT 0
                );
                """
            )
            try execute(
                "CREATE INDEX IF NOT EXISTS idx_memories_created ON memories(created_at);"
            )
            // Отдельная fts5-таблица (не external-content): проще и надёжнее при удалении/добавлении.
            try execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
                    text,
                    id UNINDEXED,
                    tokenize = 'unicode61'
                );
                """
            )
            try execute("PRAGMA user_version = 2;")
        }
    }

    private func userVersion() throws -> Int {
        let rows = try query("PRAGMA user_version;")
        guard let value = rows.first?["user_version"] else { return 0 }
        if case .integer(let version) = value { return Int(version) }
        return 0
    }

    // MARK: - Выполнение

    /// Выполнить SQL без результата (INSERT/UPDATE/DDL/PRAGMA).
    public func execute(_ sql: String, _ params: [SQLValue] = []) throws {
        lock.lock()
        defer { lock.unlock() }
        guard let db else { throw SQLiteDBError.prepareFailed("База закрыта.") }

        var statement: OpaquePointer?
        guard sqlite3_prepare_v2(db, sql, -1, &statement, nil) == SQLITE_OK, let statement else {
            throw SQLiteDBError.prepareFailed("SQL: \(sql.prefix(200))\n\(lastError())")
        }
        defer { sqlite3_finalize(statement) }

        try bind(params, to: statement)

        let result = sqlite3_step(statement)
        guard result == SQLITE_DONE || result == SQLITE_ROW else {
            throw SQLiteDBError.stepFailed("SQL: \(sql.prefix(200))\n\(lastError())")
        }
    }

    /// Выполнить SELECT и получить строки в виде словарей.
    public func query(_ sql: String, _ params: [SQLValue] = []) throws -> [[String: SQLValue]] {
        lock.lock()
        defer { lock.unlock() }
        guard let db else { throw SQLiteDBError.prepareFailed("База закрыта.") }

        var statement: OpaquePointer?
        guard sqlite3_prepare_v2(db, sql, -1, &statement, nil) == SQLITE_OK, let statement else {
            throw SQLiteDBError.prepareFailed("SQL: \(sql.prefix(200))\n\(lastError())")
        }
        defer { sqlite3_finalize(statement) }

        try bind(params, to: statement)

        var rows: [[String: SQLValue]] = []
        while true {
            let step = sqlite3_step(statement)
            if step == SQLITE_DONE { break }
            guard step == SQLITE_ROW else {
                throw SQLiteDBError.stepFailed("SQL: \(sql.prefix(200))\n\(lastError())")
            }

            var row: [String: SQLValue] = [:]
            let columnCount = sqlite3_column_count(statement)
            for index in 0..<columnCount {
                guard let nameC = sqlite3_column_name(statement, index) else { continue }
                let name = String(cString: nameC)
                row[name] = value(at: index, in: statement)
            }
            rows.append(row)
        }
        return rows
    }

    // MARK: - Внутреннее

    private func bind(_ params: [SQLValue], to statement: OpaquePointer) throws {
        for (index, param) in params.enumerated() {
            let i = Int32(index + 1)
            var bindResult: Int32 = SQLITE_OK
            switch param {
            case .null:
                bindResult = sqlite3_bind_null(statement, i)
            case .integer(let value):
                bindResult = sqlite3_bind_int64(statement, i, value)
            case .real(let value):
                bindResult = sqlite3_bind_double(statement, i, value)
            case .text(let value):
                bindResult = sqlite3_bind_text(statement, i, value, -1, SQLITE_TRANSIENT)
            }
            guard bindResult == SQLITE_OK else {
                throw SQLiteDBError.bindFailed("Параметр #\(i): \(lastError())")
            }
        }
    }

    private func value(at index: Int32, in statement: OpaquePointer) -> SQLValue {
        switch sqlite3_column_type(statement, index) {
        case SQLITE_INTEGER:
            return .integer(sqlite3_column_int64(statement, index))
        case SQLITE_FLOAT:
            return .real(sqlite3_column_double(statement, index))
        case SQLITE_TEXT:
            if let cString = sqlite3_column_text(statement, index) {
                return .text(String(cString: cString))
            }
            return .null
        default:
            return .null
        }
    }

    private func lastError() -> String {
        guard let db else { return "база закрыта" }
        return String(cString: sqlite3_errmsg(db))
    }
}

/// SQLITE_TRANSIENT: SQLite копирует строку сам (Swift-строка может освободиться).
private let SQLITE_TRANSIENT = unsafeBitCast(-1, to: sqlite3_destructor_type.self)

// MARK: - Удобные извлечения

public extension Array where Element == [String: SQLValue] {
    func strings(_ key: String) -> [String] {
        compactMap { row in
            if case .text(let value) = row[key] { return value }
            return nil
        }
    }
}

public extension Dictionary where Key == String, Value == SQLValue {
    func string(_ key: String) -> String? {
        if case .text(let value) = self[key] { return value }
        return nil
    }

    func double(_ key: String) -> Double? {
        switch self[key] {
        case .real(let value): return value
        case .integer(let value): return Double(value)
        default: return nil
        }
    }

    func optionalString(_ key: String) -> String? {
        guard let value = self[key], value != .null else { return nil }
        if case .text(let text) = value { return text }
        return nil
    }
}

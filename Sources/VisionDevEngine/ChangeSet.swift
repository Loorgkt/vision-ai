// ChangeSet.swift — протокол правок ИИ: разбор файл-блоков и применение к
// проекту. Поддерживает потоковый ввод (правки приходят вместе со
// стриминговым ответом модели).

import Foundation

public struct FileChange: Equatable, Sendable {
    public var path: String
    public var content: String
    public var isNew: Bool

    public init(path: String, content: String, isNew: Bool) {
        self.path = path
        self.content = content
        self.isNew = isNew
    }
}

public enum ChangeSetError: Error, Equatable, CustomStringConvertible {
    case malformedHeader(String)
    case unterminatedBlock(path: String)
    case invalidPath(String)

    public var description: String {
        switch self {
        case .malformedHeader(let h): return "Некорректная строка заголовка файла: \(h)"
        case .unterminatedBlock(let p): return "Незавершённый блок файла: \(p)"
        case .invalidPath(let p): return "Недопустимый путь: \(p)"
        }
    }
}

/// Разбор блоков вида:
///
///     ```vision-file path="index.html" new
///     …содержимое файла…
///     ```
///
/// Заголовок обязателен: `path="…"`. Опциональный флаг `new` помечает
/// создание нового файла. Пустое содержимое допустимо (файл-заглушка
/// разрешён только явно через `new`? нет — просто пишем как есть).
public final class ChangeSetParser: @unchecked Sendable {
    private var pendingLine: String?
    private var openPath: String?
    private var openIsNew = false
    private var openLines: [String] = []
    private let lock = NSLock()

    public init() {}

    /// Частичный или полный текст. Возвращает завершённые блоки.
    /// Незавершённые строки/блоки остаются во внутреннем буфере.
    public func ingest(_ text: String) throws -> [FileChange] {
        lock.lock()
        defer { lock.unlock() }

        var input = text
        if let pending = pendingLine {
            input = pending + input
            pendingLine = nil
        }
        guard input.contains("\n") else {
            if !input.isEmpty { pendingLine = input }
            return []
        }
        var lines = input.components(separatedBy: "\n")
        let tail = lines.removeLast()
        if !tail.isEmpty { pendingLine = tail }

        var completed: [FileChange] = []
        for line in lines {
            if let change = try processLine(line) {
                completed.append(change)
            }
        }
        return completed
    }

    private func processLine(_ line: String) throws -> FileChange? {
        if openPath != nil {
            if line.trimmingCharacters(in: .whitespaces) == "```" {
                let path = try ProjectPath.normalize(openPath!)
                let change = FileChange(
                    path: path,
                    content: openLines.joined(separator: "\n"),
                    isNew: openIsNew
                )
                openPath = nil
                openLines = []
                openIsNew = false
                return change
            }
            openLines.append(line)
            return nil
        }

        let trimmed = line.trimmingCharacters(in: .whitespaces)
        guard trimmed.hasPrefix("```vision-file") else { return nil }
        let header = String(trimmed.dropFirst("```vision-file".count))
        let (path, isNew) = try Self.parseHeader(header)
        openPath = path
        openIsNew = isNew
        openLines = []
        return nil
    }

    /// Завершает приём: добивает последнюю (незавершённую по \n) строку;
    /// открытый без закрытия блок — ошибка.
    public func flush() throws -> [FileChange] {
        lock.lock()
        defer { lock.unlock() }

        var completed: [FileChange] = []
        if let pending = pendingLine {
            pendingLine = nil
            if let change = try processLine(pending) {
                completed.append(change)
            }
        }
        if let path = openPath {
            openPath = nil
            openLines = []
            openIsNew = false
            throw ChangeSetError.unterminatedBlock(path: path)
        }
        return completed
    }

    /// Разбор готового текста (one-shot). Учитывает блоки, чья закрывающая
    /// строка пришла без завершающего перевода строки (flush).
    public static func parse(_ text: String) throws -> [FileChange] {
        let parser = ChangeSetParser()
        var changes = try parser.ingest(text)
        changes += try parser.flush()
        return changes
    }

    static func parseHeader(_ raw: String) throws -> (path: String, isNew: Bool) {
        var path: String?
        var isNew = false
        let parts = raw.split(separator: " ", omittingEmptySubsequences: true)
        for part in parts {
            let token = String(part)
            if token == "new" {
                isNew = true
                continue
            }
            if token.hasPrefix("path=") {
                var value = String(token.dropFirst("path=".count))
                if value.hasPrefix("\""), value.hasSuffix("\""), value.count >= 2 {
                    value = String(value.dropFirst().dropLast())
                }
                guard !value.isEmpty else {
                    throw ChangeSetError.malformedHeader(raw)
                }
                path = value
                continue
            }
            throw ChangeSetError.malformedHeader(raw)
        }
        guard let p = path else {
            throw ChangeSetError.malformedHeader(raw)
        }
        return (p, isNew)
    }
}

/// Применение правок к проекту через хранилище.
public struct ChangeSetApplier {
    public let store: ProjectStore

    public init(store: ProjectStore) {
        self.store = store
    }

    /// Записывает все изменения; возвращает отсортированный список путей.
    @discardableResult
    public func apply(projectID: String, changes: [FileChange]) throws -> [String] {
        guard !changes.isEmpty else { return [] }
        var applied: [String] = []
        for change in changes {
            let normalized = try ProjectPath.normalize(change.path)
            try store.saveFile(projectID: projectID, path: normalized, content: change.content)
            applied.append(normalized)
        }
        return applied.sorted()
    }
}

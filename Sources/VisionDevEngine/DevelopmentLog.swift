// DevelopmentLog.swift — история разработки проекта (JSONL в песочнице
// проекта). Каждое действие движка фиксируется: план, генерация, проверки,
// исправления, экспорт. Хранится отдельно от файлов проекта (не попадает
// в экспорт и в список файлов).

import Foundation

public struct DevelopmentEvent: Codable, Equatable, Sendable {
    public enum Kind: String, Codable, Sendable {
        case created
        case planned
        case filesApplied
        case checkPassed
        case checkFailed
        case fixAttempt
        case executionRan
        case exported
        case note
    }

    public var kind: Kind
    public var at: Date
    public var message: String
    public var details: [String]

    public init(kind: Kind, at: Date = Date(), message: String, details: [String] = []) {
        self.kind = kind
        self.at = at
        self.message = message
        self.details = details
    }
}

public enum DevelopmentLog {
    public static let fileName = "history.jsonl"

    private static let encoder: JSONEncoder = {
        let e = JSONEncoder()
        e.dateEncodingStrategy = .iso8601
        return e
    }()

    private static let decoder: JSONDecoder = {
        let d = JSONDecoder()
        d.dateDecodingStrategy = .iso8601
        return d
    }()

    /// Дополняет журнал проекта событием (вызывается из ProjectStore-контекста).
    public static func append(root: URL, projectID: String, event: DevelopmentEvent) throws {
        let dir = root.appendingPathComponent(projectID, isDirectory: true)
        guard FileManager.default.fileExists(atPath: dir.path) else {
            throw ProjectError.projectNotFound(projectID)
        }
        let url = dir.appendingPathComponent(fileName)
        var line = try encoder.encode(event)
        line.append(0x0A) // \n
        if FileManager.default.fileExists(atPath: url.path),
           let existing = try? Data(contentsOf: url) {
            var combined = existing
            combined.append(line)
            try combined.write(to: url, options: .atomic)
        } else {
            try line.write(to: url, options: .atomic)
        }
    }

    public static func read(root: URL, projectID: String) throws -> [DevelopmentEvent] {
        let url = root.appendingPathComponent(projectID, isDirectory: true)
            .appendingPathComponent(fileName)
        guard let data = try? Data(contentsOf: url) else { return [] }
        let text = String(data: data, encoding: .utf8) ?? ""
        var events: [DevelopmentEvent] = []
        for line in text.split(separator: "\n") {
            guard let lineData = line.data(using: .utf8),
                  let event = try? decoder.decode(DevelopmentEvent.self, from: lineData) else {
                continue
            }
            events.append(event)
        }
        return events
    }
}

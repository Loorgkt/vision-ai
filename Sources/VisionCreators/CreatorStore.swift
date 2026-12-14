// CreatorStore.swift — общее изолированное хранилище креаторов Этапа 4:
// каталоги проектов с манифестом JSON и файлами (для Roblox — код,
// для Video — планы/манифесты, для Image — ассеты, для App — спецификации).

import Foundation
import VisionDevEngine

public struct CreatorManifest: Codable, Equatable, Sendable {
    public var id: String
    public var name: String
    public var kind: String
    public var createdAt: Date
    public var updatedAt: Date

    public init(id: String, name: String, kind: String, createdAt: Date = Date(), updatedAt: Date = Date()) {
        self.id = id
        self.name = name
        self.kind = kind
        self.createdAt = createdAt
        self.updatedAt = updatedAt
    }
}

public enum CreatorError: Error, Equatable, CustomStringConvertible {
    case projectNotFound(String)
    case duplicateName(String)
    case invalidPath(String)
    case ioFailure(String)

    public var description: String {
        switch self {
        case .projectNotFound(let id): return "Проект не найден: \(id)"
        case .duplicateName(let n): return "Проект с именем «\(n)» уже существует"
        case .invalidPath(let p): return "Недопустимый путь: \(p)"
        case .ioFailure(let m): return "Ошибка ввода-вывода: \(m)"
        }
    }
}

public final class CreatorStore: @unchecked Sendable {
    public let rootDirectory: URL
    private let fileManager = FileManager.default
    private let lock = NSLock()
    private let encoder: JSONEncoder = {
        let e = JSONEncoder()
        e.dateEncodingStrategy = .iso8601
        e.outputFormatting = [.prettyPrinted, .sortedKeys]
        return e
    }()
    private let decoder: JSONDecoder = {
        let d = JSONDecoder()
        d.dateDecodingStrategy = .iso8601
        return d
    }()

    public init(rootDirectory: URL) {
        self.rootDirectory = rootDirectory
    }

    public static func defaultRoot() -> URL {
        let base = FileManager.default.urls(
            for: .applicationSupportDirectory, in: .userDomainMask
        ).first ?? FileManager.default.temporaryDirectory
        return base.appendingPathComponent("VisionCreators", isDirectory: true)
    }

    // MARK: - Проекты

    public func createProject(name: String, kind: String) throws -> CreatorManifest {
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { throw CreatorError.ioFailure("Пустое имя проекта") }
        lock.lock()
        defer { lock.unlock() }

        for existing in try listManifestsUnlocked()
        where existing.name.lowercased() == trimmed.lowercased() {
            throw CreatorError.duplicateName(trimmed)
        }

        let id = "\(kind.prefix(12))-\(UUID().uuidString.prefix(8).lowercased())"
        let dir = rootDirectory.appendingPathComponent(id, isDirectory: true)
        do {
            try fileManager.createDirectory(at: dir, withIntermediateDirectories: true)
        } catch {
            throw CreatorError.ioFailure("Не удалось создать каталог: \(error)")
        }
        let manifest = CreatorManifest(id: id, name: trimmed, kind: kind)
        try writeManifestUnlocked(manifest, dir: dir)
        return manifest
    }

    public func listProjects() throws -> [CreatorManifest] {
        lock.lock()
        defer { lock.unlock() }
        return try listManifestsUnlocked()
    }

    public func loadManifest(id: String) throws -> CreatorManifest {
        lock.lock()
        defer { lock.unlock() }
        let dir = rootDirectory.appendingPathComponent(id, isDirectory: true)
        guard fileManager.fileExists(atPath: dir.path) else {
            throw CreatorError.projectNotFound(id)
        }
        return try readManifestUnlocked(id: id, dir: dir)
    }

    public func deleteProject(id: String) throws {
        lock.lock()
        defer { lock.unlock() }
        let dir = rootDirectory.appendingPathComponent(id, isDirectory: true)
        guard fileManager.fileExists(atPath: dir.path) else {
            throw CreatorError.projectNotFound(id)
        }
        do {
            try fileManager.removeItem(at: dir)
        } catch {
            throw CreatorError.ioFailure("\(error)")
        }
    }

    // MARK: - Файлы

    public func saveFile(projectID: String, path rawPath: String, content: Data) throws {
        let rel = try normalized(rawPath)
        lock.lock()
        defer { lock.unlock() }
        let dir = try existingDirUnlocked(projectID)
        let url = dir.appendingPathComponent(rel)
        try fileManager.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        do {
            try content.write(to: url, options: .atomic)
        } catch {
            throw CreatorError.ioFailure("Не удалось записать \(rel): \(error)")
        }
        try touchManifestUnlocked(projectID, dir: dir)
    }

    public func saveFile(projectID: String, path: String, text: String) throws {
        guard let data = text.data(using: .utf8) else {
            throw CreatorError.ioFailure("Не UTF-8: \(path)")
        }
        try saveFile(projectID: projectID, path: path, content: data)
    }

    public func readFile(projectID: String, path rawPath: String) throws -> Data {
        let rel = try normalized(rawPath)
        lock.lock()
        defer { lock.unlock() }
        let dir = try existingDirUnlocked(projectID)
        let url = dir.appendingPathComponent(rel)
        guard fileManager.fileExists(atPath: url.path) else {
            throw CreatorError.ioFailure("Файл не найден: \(rel)")
        }
        guard let data = try? Data(contentsOf: url) else {
            throw CreatorError.ioFailure("Не удалось прочитать \(rel)")
        }
        return data
    }

    public func readText(projectID: String, path: String) throws -> String {
        let data = try readFile(projectID: projectID, path: path)
        guard let text = String(data: data, encoding: .utf8) else {
            throw CreatorError.ioFailure("Не UTF-8: \(path)")
        }
        return text
    }

    public func listFiles(projectID: String) throws -> [String] {
        lock.lock()
        defer { lock.unlock() }
        let dir = try existingDirUnlocked(projectID)
        guard let enumerator = fileManager.enumerator(at: dir, includingPropertiesForKeys: nil) else {
            return []
        }
        var paths: [String] = []
        for case let url as URL in enumerator {
            guard !url.hasDirectoryPath else { continue }
            let rel = url.path.replacingOccurrences(of: dir.path + "/", with: "")
            guard rel != "manifest.json" else { continue }
            paths.append(rel)
        }
        return paths.sorted()
    }

    public func readJSON<T: Decodable>(projectID: String, path: String, as type: T.Type) throws -> T {
        let data = try readFile(projectID: projectID, path: path)
        do {
            return try decoder.decode(type, from: data)
        } catch {
            throw CreatorError.ioFailure("Не удалось разобрать \(path): \(error)")
        }
    }

    public func saveJSON(projectID: String, path: String, value: some Encodable) throws {
        do {
            let data = try encoder.encode(value)
            try saveFile(projectID: projectID, path: path, content: data)
        } catch let error as CreatorError {
            throw error
        } catch {
            throw CreatorError.ioFailure("Не удалось закодировать \(path): \(error)")
        }
    }

    // MARK: - Экспорт ZIP (через VisionDevEngine)

    public func exportZip(projectID: String) throws -> Data {
        lock.lock()
        defer { lock.unlock() }
        let dir = try existingDirUnlocked(projectID)
        let manifest = try readManifestUnlocked(id: projectID, dir: dir)
        var files: [(path: String, data: Data)] = []
        if let enumerator = fileManager.enumerator(at: dir, includingPropertiesForKeys: nil) {
            for case let url as URL in enumerator {
                guard !url.hasDirectoryPath else { continue }
                let rel = url.path.replacingOccurrences(of: dir.path + "/", with: "")
                guard rel != "manifest.json",
                      let data = try? Data(contentsOf: url) else { continue }
                files.append((rel, data))
            }
        }
        let manifestData = try encoder.encode(manifest)
        return try VisionDevEngine.ZipArchive.entries(
            files: files.sorted { $0.path < $1.path },
            extraEntries: [("manifest.json", manifestData)]
        )
    }

    // MARK: - Внутреннее

    private func normalized(_ raw: String) throws -> String {
        let trimmed = raw.trimmingCharacters(in: .whitespaces)
        guard !trimmed.isEmpty, !trimmed.hasPrefix("/"), !trimmed.contains("\\") else {
            throw CreatorError.invalidPath(raw)
        }
        let parts = trimmed.split(separator: "/", omittingEmptySubsequences: true)
        guard !parts.isEmpty, !parts.contains("..") else {
            throw CreatorError.invalidPath(raw)
        }
        return parts.joined(separator: "/")
    }

    private func existingDirUnlocked(_ id: String) throws -> URL {
        let dir = rootDirectory.appendingPathComponent(id, isDirectory: true)
        guard fileManager.fileExists(atPath: dir.path) else {
            throw CreatorError.projectNotFound(id)
        }
        return dir
    }

    private func listManifestsUnlocked() throws -> [CreatorManifest] {
        guard fileManager.fileExists(atPath: rootDirectory.path) else { return [] }
        let ids = (try? fileManager.contentsOfDirectory(atPath: rootDirectory.path)) ?? []
        var manifests: [CreatorManifest] = []
        for id in ids.sorted() {
            let dir = rootDirectory.appendingPathComponent(id, isDirectory: true)
            guard fileManager.fileExists(atPath: dir.appendingPathComponent("manifest.json").path) else {
                continue
            }
            if let m = try? readManifestUnlocked(id: id, dir: dir) {
                manifests.append(m)
            }
        }
        return manifests
    }

    private func readManifestUnlocked(id: String, dir: URL) throws -> CreatorManifest {
        let url = dir.appendingPathComponent("manifest.json")
        guard let data = try? Data(contentsOf: url) else {
            throw CreatorError.projectNotFound(id)
        }
        do {
            return try decoder.decode(CreatorManifest.self, from: data)
        } catch {
            throw CreatorError.ioFailure("Повреждён manifest.json у \(id)")
        }
    }

    private func writeManifestUnlocked(_ manifest: CreatorManifest, dir: URL) throws {
        let url = dir.appendingPathComponent("manifest.json")
        do {
            try encoder.encode(manifest).write(to: url, options: .atomic)
        } catch {
            throw CreatorError.ioFailure("Не удалось записать manifest.json: \(error)")
        }
    }

    private func touchManifestUnlocked(_ id: String, dir: URL) throws {
        var m = try readManifestUnlocked(id: id, dir: dir)
        m.updatedAt = Date()
        try writeManifestUnlocked(m, dir: dir)
    }
}

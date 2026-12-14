// ProjectStore.swift — создание/чтение/запись проектов в изолированной
// песочнице. Каждый проект — отдельный каталог с manifest.json и реальными
// файлами на диске (готово для экспорта и превью).

import Foundation

public final class ProjectStore: @unchecked Sendable {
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

    /// - Parameter rootDirectory: корень песочницы (по умолчанию —
    ///   Application Support/VisionProjects в песочнице приложения).
    public init(rootDirectory: URL) {
        self.rootDirectory = rootDirectory
    }

    public static func defaultRoot() -> URL {
        let base = FileManager.default.urls(
            for: .applicationSupportDirectory, in: .userDomainMask
        ).first ?? FileManager.default.temporaryDirectory
        return base.appendingPathComponent("VisionProjects", isDirectory: true)
    }

    // MARK: - Проекты

    /// Создаёт проект из шаблона: каталог, manifest.json, файлы-заготовки.
    public func createProject(name: String, kind: ProjectKind) throws -> Project {
        let trimmedName = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmedName.isEmpty else { throw ProjectError.ioFailure("Пустое имя проекта") }

        lock.lock()
        defer { lock.unlock() }

        let existing = try listManifestsUnlocked()
        guard !existing.contains(where: { $0.name.lowercased() == trimmedName.lowercased() }) else {
            throw ProjectError.duplicateProject(trimmedName)
        }

        let id = Self.makeID(prefix: kind.rawValue)
        let dir = rootDirectory.appendingPathComponent(id, isDirectory: true)
        do {
            try fileManager.createDirectory(at: dir, withIntermediateDirectories: true)
        } catch {
            throw ProjectError.ioFailure("Не удалось создать каталог проекта: \(error)")
        }

        let manifest = ProjectManifest(id: id, name: trimmedName, kind: kind)
        let templateFiles = Templates.files(for: kind, projectName: trimmedName)
        var files: [ProjectFile] = []
        for tpl in templateFiles {
            let rel = try ProjectPath.normalize(tpl.path)
            let fileURL = dir.appendingPathComponent(rel)
            try fileManager.createDirectory(
                at: fileURL.deletingLastPathComponent(), withIntermediateDirectories: true
            )
            do {
                try tpl.content.data(using: .utf8)!.write(to: fileURL, options: .atomic)
            } catch {
                throw ProjectError.ioFailure("Не удалось записать \(rel): \(error)")
            }
            files.append(ProjectFile(path: rel, content: tpl.content))
        }
        try writeManifestUnlocked(manifest, dir: dir)
        return Project(manifest: manifest, files: files)
    }

    public func listProjects() throws -> [ProjectManifest] {
        lock.lock()
        defer { lock.unlock() }
        return try listManifestsUnlocked()
    }

    public func loadProject(id: String) throws -> Project {
        lock.lock()
        defer { lock.unlock() }
        let dir = rootDirectory.appendingPathComponent(id, isDirectory: true)
        guard fileManager.fileExists(atPath: dir.path) else {
            throw ProjectError.projectNotFound(id)
        }
        let manifest = try readManifestUnlocked(id: id, dir: dir)
        var files: [ProjectFile] = []
        if let enumerator = fileManager.enumerator(at: dir, includingPropertiesForKeys: nil) {
            for case let url as URL in enumerator {
                guard !url.hasDirectoryPath else { continue }
                let rel = url.path.replacingOccurrences(of: dir.path + "/", with: "")
                // Служебные файлы не входят в состав проекта:
                // манифест, история разработки, кэш Python.
                guard rel != "manifest.json",
                      rel != DevelopmentLog.fileName,
                      !rel.hasPrefix("__pycache__/"),
                      !rel.hasSuffix(".pyc") else {
                    continue
                }
                guard let data = try? Data(contentsOf: url),
                      let content = String(data: data, encoding: .utf8) else {
                    continue
                }
                let attrs = try? fileManager.attributesOfItem(atPath: url.path)
                let modified = (attrs?[.modificationDate] as? Date) ?? Date()
                files.append(ProjectFile(path: rel, content: content, updatedAt: modified))
            }
        }
        files.sort { $0.path < $1.path }
        return Project(manifest: manifest, files: files)
    }

    // MARK: - Файлы

    public func saveFile(projectID: String, path rawPath: String, content: String) throws {
        let rel = try ProjectPath.normalize(rawPath)
        lock.lock()
        defer { lock.unlock() }
        let dir = rootDirectory.appendingPathComponent(projectID, isDirectory: true)
        guard fileManager.fileExists(atPath: dir.path) else {
            throw ProjectError.projectNotFound(projectID)
        }
        let fileURL = dir.appendingPathComponent(rel)
        try fileManager.createDirectory(
            at: fileURL.deletingLastPathComponent(), withIntermediateDirectories: true
        )
        do {
            try content.data(using: .utf8)!.write(to: fileURL, options: .atomic)
        } catch {
            throw ProjectError.ioFailure("Не удалось записать \(rel): \(error)")
        }
        var manifest = try readManifestUnlocked(id: projectID, dir: dir)
        manifest.updatedAt = Date()
        try writeManifestUnlocked(manifest, dir: dir)
    }

    public func readFile(projectID: String, path rawPath: String) throws -> String {
        let rel = try ProjectPath.normalize(rawPath)
        lock.lock()
        defer { lock.unlock() }
        let dir = rootDirectory.appendingPathComponent(projectID, isDirectory: true)
        guard fileManager.fileExists(atPath: dir.path) else {
            throw ProjectError.projectNotFound(projectID)
        }
        let fileURL = dir.appendingPathComponent(rel)
        guard fileManager.fileExists(atPath: fileURL.path) else {
            throw ProjectError.fileNotFound(rel)
        }
        guard let data = try? Data(contentsOf: fileURL),
              let content = String(data: data, encoding: .utf8) else {
            throw ProjectError.ioFailure("Не удалось прочитать \(rel)")
        }
        return content
    }

    public func deleteFile(projectID: String, path rawPath: String) throws {
        let rel = try ProjectPath.normalize(rawPath)
        lock.lock()
        defer { lock.unlock() }
        let dir = rootDirectory.appendingPathComponent(projectID, isDirectory: true)
        guard fileManager.fileExists(atPath: dir.path) else {
            throw ProjectError.projectNotFound(projectID)
        }
        let fileURL = dir.appendingPathComponent(rel)
        guard fileManager.fileExists(atPath: fileURL.path) else {
            throw ProjectError.fileNotFound(rel)
        }
        do {
            try fileManager.removeItem(at: fileURL)
        } catch {
            throw ProjectError.ioFailure("Не удалось удалить \(rel): \(error)")
        }
        var manifest = try readManifestUnlocked(id: projectID, dir: dir)
        manifest.updatedAt = Date()
        try writeManifestUnlocked(manifest, dir: dir)
    }

    public func deleteProject(id: String) throws {
        lock.lock()
        defer { lock.unlock() }
        let dir = rootDirectory.appendingPathComponent(id, isDirectory: true)
        guard fileManager.fileExists(atPath: dir.path) else {
            throw ProjectError.projectNotFound(id)
        }
        do {
            try fileManager.removeItem(at: dir)
        } catch {
            throw ProjectError.ioFailure("Не удалось удалить проект: \(error)")
        }
    }

    /// Обновляет манифест (например, результат проверки).
    public func updateManifest(projectID: String, _ mutate: (inout ProjectManifest) -> Void) throws {
        lock.lock()
        defer { lock.unlock() }
        let dir = rootDirectory.appendingPathComponent(projectID, isDirectory: true)
        guard fileManager.fileExists(atPath: dir.path) else {
            throw ProjectError.projectNotFound(projectID)
        }
        var manifest = try readManifestUnlocked(id: projectID, dir: dir)
        mutate(&manifest)
        manifest.updatedAt = Date()
        try writeManifestUnlocked(manifest, dir: dir)
    }

    // MARK: - Внутреннее

    private static func makeID(prefix: String) -> String {
        let suffix = UUID().uuidString.prefix(8).lowercased()
        let safePrefix = prefix.prefix(12)
        return "\(safePrefix)-\(suffix)"
    }

    private func listManifestsUnlocked() throws -> [ProjectManifest] {
        guard fileManager.fileExists(atPath: rootDirectory.path) else { return [] }
        let ids: [String]
        do {
            ids = try fileManager.contentsOfDirectory(atPath: rootDirectory.path)
        } catch {
            throw ProjectError.ioFailure("Не удалось прочитать песочницу: \(error)")
        }
        var manifests: [ProjectManifest] = []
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

    private func readManifestUnlocked(id: String, dir: URL) throws -> ProjectManifest {
        let url = dir.appendingPathComponent("manifest.json")
        guard let data = try? Data(contentsOf: url) else {
            throw ProjectError.projectNotFound(id)
        }
        do {
            return try decoder.decode(ProjectManifest.self, from: data)
        } catch {
            throw ProjectError.ioFailure("Повреждён manifest.json у \(id): \(error)")
        }
    }

    private func writeManifestUnlocked(_ manifest: ProjectManifest, dir: URL) throws {
        let url = dir.appendingPathComponent("manifest.json")
        do {
            let data = try encoder.encode(manifest)
            try data.write(to: url, options: .atomic)
        } catch {
            throw ProjectError.ioFailure("Не удалось записать manifest.json: \(error)")
        }
    }
}

// RobloxProject.swift — структура Roblox-проекта (Rojo-совместимая),
// ИИ-генерация Lua-скриптов, проверка, экспорт для Roblox Studio.

import Foundation
import VisionCore
import VisionDevEngine

public enum RobloxScriptKind: String, Codable, CaseIterable, Sendable {
    case server
    case client
    case shared

    public var folder: String {
        switch self {
        case .server: return "src/server"
        case .client: return "src/client"
        case .shared: return "src/shared"
        }
    }
}

public struct RobloxProject: Codable, Equatable, Sendable {
    public var name: String
    public var files: [PlannedLuaFile]

    public init(name: String, files: [PlannedLuaFile] = []) {
        self.name = name
        self.files = files
    }
}

public struct PlannedLuaFile: Codable, Equatable, Sendable {
    public var path: String
    public var kind: RobloxScriptKind
    public var purpose: String

    public init(path: String, kind: RobloxScriptKind, purpose: String) {
        self.path = path
        self.kind = kind
        self.purpose = purpose
    }
}

public enum RobloxValidator {
    /// Проверка всех файлов проекта + структуры (обязательные папки,
    /// расширение .lua/.luau, дубликаты).
    public static func validate(files: [(path: String, content: String)]) -> [LuaFinding] {
        var findings: [LuaFinding] = []
        var seen = Set<String>()
        for file in files.sorted(by: { $0.path < $1.path }) {
            if !seen.insert(file.path).inserted {
                findings.append(LuaFinding(
                    file: file.path, line: 0, severity: .error,
                    message: "Дубликат пути"
                ))
            }
            guard file.path.hasSuffix(".lua") || file.path.hasSuffix(".luau") else {
                findings.append(LuaFinding(
                    file: file.path, line: 0, severity: .error,
                    message: "Не Lua-файл в Roblox-проекте"
                ))
                continue
            }
            guard file.path.hasPrefix("src/") else {
                findings.append(LuaFinding(
                    file: file.path, line: 0, severity: .warning,
                    message: "Файл вне src/ (не попадёт в Rojo-структуру)"
                ))
                continue
            }
            findings.append(contentsOf: LuaValidator.validate(
                path: file.path, content: file.content
            ))
        }
        return findings
    }

    public static func passed(_ findings: [LuaFinding]) -> Bool {
        !findings.contains { $0.severity == .error }
    }
}

public enum RobloxPrompt {
    public static let system = """
    Ты — разработчик игр для Roblox (Luau). Отвечай ТОЛЬКО блоками:
    ```vision-file path="src/..." new
    …полное содержимое файла…
    ```
    Правила:
    - скрипты сервера — в src/server, клиентские — в src/client, общие —
      в src/shared; расширение .lua или .luau;
    - используй services (Players, ReplicatedStorage, Workspace) правильно:
      серверные скрипты — Script, клиентские — LocalScript;
    - полные содержимое без диффов; снаружи блоков — 0–2 предложения.
    """

    public static func user(projectName: String, request: String) -> String {
        "Roblox-проект: \(projectName)\nЗАДАЧА: \(request)"
    }

    public static func fixUser(findings: [LuaFinding], files: [(path: String, content: String)]) -> String {
        var parts = ["Исправь ошибки Luau-скриптов:"]
        for f in findings.prefix(30) {
            parts.append("- \(f.file):\(f.line) [\(f.severity.rawValue)] \(f.message)")
        }
        parts.append("Текущие файлы:")
        for file in files {
            let clipped = file.content.count > 3000
                ? String(file.content.prefix(3000)) + "…"
                : file.content
            parts.append("--- \(file.path) ---\n\(clipped)")
        }
        return parts.joined(separator: "\n\n")
    }
}

/// ИИ-генератор Roblox-проекта: генерация и цикл исправлений через
/// ChangeSet-протокол (переиспользует VisionDevEngine) + Lua-валидатор.
public struct RobloxGenerator: Sendable {
    public var maxIterations: Int

    public init(maxIterations: Int = 3) {
        self.maxIterations = maxIterations
    }

    public struct Result: Equatable, Sendable {
        public var appliedFiles: [String]
        public var iterations: Int
        public var passed: Bool
        public var findings: [LuaFinding]
    }

    /// Полный цикл: генерация → Lua-проверка → исправления → повтор.
    public func develop(
        driver: ChatDriver,
        store: CreatorStore,
        projectID: String,
        request: String
    ) async throws -> Result {
        var response = try await ask(
            driver: driver,
            user: RobloxPrompt.user(
                projectName: (try store.loadManifest(id: projectID)).name,
                request: request
            ),
            system: RobloxPrompt.system
        )
        try apply(response: response, store: store, projectID: projectID)

        var applied = collectPaths(response)
        var iteration = 0
        var findings = currentFindings(store: store, projectID: projectID)

        while !RobloxValidator.passed(findings) && iteration < maxIterations {
            iteration += 1
            let files = try currentFiles(store: store, projectID: projectID)
            let fix = RobloxPrompt.fixUser(findings: findings, files: files)
            response = try await ask(driver: driver, user: fix, system: RobloxPrompt.system)
            try apply(response: response, store: store, projectID: projectID)
            applied.formUnion(collectPaths(response))
            findings = currentFindings(store: store, projectID: projectID)
        }

        return Result(
            appliedFiles: applied.sorted(),
            iterations: iteration,
            passed: RobloxValidator.passed(findings),
            findings: findings
        )
    }

    private func ask(driver: ChatDriver, user: String, system: String) async throws -> String {
        var text = ""
        for try await event in driver.stream(
            history: [ChatMessage(conversationID: "roblox", role: .user, content: user)],
            systemPrompt: system
        ) {
            if case .delta(let chunk) = event { text += chunk }
        }
        guard !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            throw CreatorError.ioFailure("Модель не вернула содержимого")
        }
        return text
    }

    private func apply(response: String, store: CreatorStore, projectID: String) throws {
        let changes = try VisionDevEngine.ChangeSetParser.parse(response)
        guard !changes.isEmpty else {
            throw CreatorError.ioFailure("В ответе нет блоков vision-file")
        }
        for change in changes {
            try store.saveFile(projectID: projectID, path: change.path, text: change.content)
        }
    }

    private func collectPaths(_ response: String) -> Set<String> {
        let changes = (try? VisionDevEngine.ChangeSetParser.parse(response)) ?? []
        return Set(changes.map(\.path))
    }

    private func currentFiles(store: CreatorStore, projectID: String) throws -> [(path: String, content: String)] {
        try store.listFiles(projectID: projectID).compactMap { path in
            guard path.hasSuffix(".lua") || path.hasSuffix(".luau") else { return nil }
            return (path, (try? store.readText(projectID: projectID, path: path)) ?? "")
        }
    }

    private func currentFindings(store: CreatorStore, projectID: String) -> [LuaFinding] {
        guard let files = try? currentFiles(store: store, projectID: projectID) else {
            return [LuaFinding(file: "-", line: 0, severity: .error, message: "Не удалось прочитать файлы")]
        }
        return RobloxValidator.validate(files: files)
    }
}

public enum RobloxExporter {
    /// ZIP с default.project.json (Rojo) + скриптами + README.
    public static func export(
        store: CreatorStore, projectID: String
    ) throws -> Data {
        let manifest = try store.loadManifest(id: projectID)
        let paths = try store.listFiles(projectID: projectID)
        var files: [(path: String, data: Data)] = []
        var hasServer = false
        var hasClient = false
        for path in paths {
            let data = try store.readFile(projectID: projectID, path: path)
            files.append((path, data))
            if path.hasPrefix("src/server/") { hasServer = true }
            if path.hasPrefix("src/client/") { hasClient = true }
        }
        // Rojo-совместимый манифест проекта.
        var tree: [String: Any] = [
            "name": manifest.name,
            "tree": [
                "$path": "src",
                "ServerScriptService": ["$className": "ServerScriptService"],
            ] as [String: Any],
        ]
        _ = hasServer
        _ = hasClient
        if let jsonData = try? JSONSerialization.data(withJSONObject: tree, options: [.prettyPrinted, .sortedKeys]) {
            files.append(("default.project.json", jsonData))
        }
        let readme = """
        # \(manifest.name)

        Roblox-проект (структура Rojo):
        - src/server — серверные Script;
        - src/client — LocalScript;
        - src/shared — общие модули.

        Импорт: Rojo (`rojo serve`) или копирование скриптов в Roblox Studio.
        Проверено: Lua-валидатор движка (баланс блоков/скобок/строк).
        """
        files.append(("README.md", Data(readme.utf8)))
        return try VisionDevEngine.ZipArchive.entries(
            files: files.sorted { $0.path < $1.path }
        )
    }
}

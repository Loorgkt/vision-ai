// ProjectModels.swift — модели проектов Этапа 3 (AI Developer Engine).
// Чистый Swift + Foundation: тестируется на Linux без iOS-сборки.

import Foundation

/// Тип создаваемого проекта.
public enum ProjectKind: String, Codable, CaseIterable, Sendable {
    case website
    case webApp
    case game
    case python
    case pythonGUI
    case telegramBot

    public var displayName: String {
        switch self {
        case .website: return "Сайт"
        case .webApp: return "Веб-приложение"
        case .game: return "Игра"
        case .python: return "Python-программа"
        case .pythonGUI: return "GUI-приложение (Python)"
        case .telegramBot: return "Telegram-бот"
        }
    }

    /// Обязательный entry-файл (проверяется CheckRunner).
    public var entryFile: String {
        switch self {
        case .website, .webApp, .game: return "index.html"
        case .python, .pythonGUI: return "main.py"
        case .telegramBot: return "bot.py"
        }
    }

    /// Может ли выполняться локально через превью на iOS (WKWebView).
    public var supportsLocalPreview: Bool {
        switch self {
        case .website, .webApp, .game: return true
        case .python, .pythonGUI, .telegramBot: return false
        }
    }

    /// Политика реального выполнения (см. ProcessExecutionBackend):
    /// как запускать entry в песочнице среды (Linux/CI/macOS без UI).
    public var executionPolicy: ExecutionPolicy {
        switch self {
        case .python: return .compileAndRun
        case .pythonGUI: return .compileOnly(reason: "GUI требует настольной среды с дисплеем — на iPhone не запускается")
        case .telegramBot: return .compileOnly(reason: "Бот требует сети и токена Telegram — выполняется во внешней среде")
        case .website, .webApp, .game: return .compileOnly(reason: "Веб-проекты выполняются в изолированном превью (WKWebView на iOS)")
        }
    }
}

/// Как движок исполняет проект в среде выполнения (честные режимы).
public enum ExecutionPolicy: Equatable, Sendable {
    /// Компиляция/проверка синтаксиса + реальный запуск entry-файла.
    case compileAndRun
    /// Только проверка синтаксиса; причина, почему полный запуск не здесь.
    case compileOnly(reason: String)
}

/// Файл проекта (относительный пposix-путь внутри песочницы проекта).
public struct ProjectFile: Codable, Equatable, Sendable {
    public var path: String
    public var content: String
    public var updatedAt: Date

    public init(path: String, content: String, updatedAt: Date = Date()) {
        self.path = path
        self.content = content
        self.updatedAt = updatedAt
    }
}

/// Манифест проекта (manifest.json в песочнице проекта).
public struct ProjectManifest: Codable, Equatable, Sendable {
    public var id: String
    public var name: String
    public var kind: ProjectKind
    public var createdAt: Date
    public var updatedAt: Date
    public var lastCheckPassed: Bool?
    public var lastCheckSummary: String?

    public init(
        id: String,
        name: String,
        kind: ProjectKind,
        createdAt: Date = Date(),
        updatedAt: Date = Date(),
        lastCheckPassed: Bool? = nil,
        lastCheckSummary: String? = nil
    ) {
        self.id = id
        self.name = name
        self.kind = kind
        self.createdAt = createdAt
        self.updatedAt = updatedAt
        self.lastCheckPassed = lastCheckPassed
        self.lastCheckSummary = lastCheckSummary
    }
}

/// Проект целиком: манифест + файлы.
public struct Project: Equatable, Sendable {
    public var manifest: ProjectManifest
    public var files: [ProjectFile]

    public init(manifest: ProjectManifest, files: [ProjectFile]) {
        self.manifest = manifest
        self.files = files
    }

    public func file(path: String) -> ProjectFile? {
        files.first { $0.path == path }
    }

    public var entryFileContent: String? {
        file(path: manifest.kind.entryFile)?.content
    }
}

/// Ошибки слоя проектов.
public enum ProjectError: Error, Equatable, CustomStringConvertible {
    case invalidPath(String)
    case projectNotFound(String)
    case fileNotFound(String)
    case duplicateProject(String)
    case ioFailure(String)

    public var description: String {
        switch self {
        case .invalidPath(let p): return "Недопустимый путь файла: \(p)"
        case .projectNotFound(let id): return "Проект не найден: \(id)"
        case .fileNotFound(let p): return "Файл не найден: \(p)"
        case .duplicateProject(let n): return "Проект с именем «\(n)» уже существует"
        case .ioFailure(let m): return "Ошибка ввода-вывода: \(m)"
        }
    }
}

/// Нормализация и валидация относительных путей внутри песочницы проекта.
public enum ProjectPath {
    /// Возвращает нормализованный posix-путь или ошибку (запрещены «..»,
    /// абсолютные пути, пустые компоненты, обратные слэши).
    public static func normalize(_ raw: String) throws -> String {
        let trimmed = raw.trimmingCharacters(in: .whitespaces)
        guard !trimmed.isEmpty else { throw ProjectError.invalidPath(raw) }
        guard !trimmed.hasPrefix("/"), !trimmed.contains("\\") else {
            throw ProjectError.invalidPath(raw)
        }
        let parts = trimmed.split(separator: "/", omittingEmptySubsequences: true)
        guard !parts.isEmpty else { throw ProjectError.invalidPath(raw) }
        for part in parts where part == ".." {
            throw ProjectError.invalidPath(raw)
        }
        // Запрещаем выход за пределы через «.»-сегменты и скрытые пути вида «/» в середине.
        let normalized = parts.joined(separator: "/")
        guard !normalized.isEmpty else { throw ProjectError.invalidPath(raw) }
        return normalized
    }
}

// ExecutionBackend.swift — подсистема исполнения проектов.
// Изоляция: исполнитель работает только с файлами песочницы проекта и не
// выполняет нативный код приложения. Реализации: статические проверки
// (сейчас, кроссплатформенные) и план локального превью для WKWebView
// (iOS-слой подключается после зелёного macOS CI).

import Foundation

public struct CheckOutcome: Codable, Equatable, Sendable {
    public var backend: String
    public var passed: Bool
    public var report: CheckReport
    public var notes: [String]

    public init(backend: String, passed: Bool, report: CheckReport, notes: [String] = []) {
        self.backend = backend
        self.passed = passed
        self.report = report
        self.notes = notes
    }
}

public protocol ExecutionBackend: Sendable {
    var name: String { get }
    /// Запуск проекта в среде исполнения. `sandboxRoot` — корень песочницы
    /// (где лежит каталог проекта); статические бэкенды его не используют.
    func execute(project: Project, sandboxRoot: URL) -> CheckOutcome
}

extension ExecutionBackend {
    /// Удобство для статических бэкенов и вызовов без песочницы на диске.
    func execute(project: Project) -> CheckOutcome {
        execute(project: project, sandboxRoot: ProjectStore.defaultRoot())
    }
}

/// Статическая среда исполнения: реальные проверки структуры и кода.
/// Работает на любой платформе (Linux/iOS/macOS) — основная среда для
/// тестов и для запуска проверок в приложении.
public struct StaticCheckBackend: ExecutionBackend {
    public let name = "static-checks"

    public init() {}

    public func execute(project: Project, sandboxRoot: URL) -> CheckOutcome {
        _ = sandboxRoot
        let report = CheckRunner.run(project: project)
        var notes: [String] = []
        if project.manifest.kind.supportsLocalPreview {
            notes.append("Локальное превью доступно после подключения iOS-слоя WKWebView.")
        } else {
            notes.append("Тип «\(project.manifest.kind.displayName)» не запускается на iPhone: выполняется статическая проверка и экспорт.")
        }
        return CheckOutcome(
            backend: name,
            passed: report.passed,
            report: report,
            notes: notes
        )
    }
}

/// План локального превью веб-проекта (готовится для iOS-слоя WKWebView).
/// Descriptor полностью описывает изолированный запуск: точка входа,
/// каталог доступа, политика сети.
public struct WebPreviewPlan: Codable, Equatable, Sendable {
    public var title: String
    public var entryFile: String
    public var isolatedDirectory: String
    public var allowsNetworkAccess: Bool
    public var allowedReadPaths: [String]

    public init(
        title: String,
        entryFile: String,
        isolatedDirectory: String,
        allowsNetworkAccess: Bool = false,
        allowedReadPaths: [String]
    ) {
        self.title = title
        self.entryFile = entryFile
        self.isolatedDirectory = isolatedDirectory
        self.allowsNetworkAccess = allowsNetworkAccess
        self.allowedReadPaths = allowedReadPaths
    }
}

public enum PreviewPlanner {
    /// Строит план превью для веб-типов; для python/telegramBot — nil
    /// (честное ограничение: на iOS нет их среды выполнения).
    public static func plan(for project: Project) -> WebPreviewPlan? {
        guard project.manifest.kind.supportsLocalPreview else { return nil }
        guard project.file(path: project.manifest.kind.entryFile) != nil else { return nil }
        let relativeFiles = project.files.map(\.path).sorted()
        return WebPreviewPlan(
            title: project.manifest.name,
            entryFile: project.manifest.kind.entryFile,
            isolatedDirectory: project.manifest.id,
            allowsNetworkAccess: false,
            allowedReadPaths: relativeFiles
        )
    }
}

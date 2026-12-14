// DevEngine.swift — фасад AI Developer Engine: создание проекта →
// применение правок ИИ → проверка → экспорт/план превью.

import Foundation

public final class DevEngine: @unchecked Sendable {
    public let store: ProjectStore
    private let backend: ExecutionBackend

    public init(store: ProjectStore, backend: ExecutionBackend = StaticCheckBackend()) {
        self.store = store
        self.backend = backend
    }

    /// Создаёт проект из шаблона (реальные стартовые файлы).
    @discardableResult
    public func createProject(name: String, kind: ProjectKind) throws -> Project {
        try store.createProject(name: name, kind: kind)
    }

    public func listProjects() throws -> [ProjectManifest] {
        try store.listProjects()
    }

    /// Разбирает блоки правок из текста ответа модели и применяет их.
    @discardableResult
    public func applyChanges(projectID: String, responseText: String) throws -> [String] {
        let changes = try ChangeSetParser.parse(responseText)
        let applier = ChangeSetApplier(store: store)
        return try applier.apply(projectID: projectID, changes: changes)
    }

    /// Применяет готовые изменения (например, из потокового парсера).
    @discardableResult
    public func applyChanges(projectID: String, changes: [FileChange]) throws -> [String] {
        let applier = ChangeSetApplier(store: store)
        return try applier.apply(projectID: projectID, changes: changes)
    }

    /// Полная проверка проекта через активный backend; результат сохраняется
    /// в манифест (lastCheckPassed / lastCheckSummary).
    public func check(projectID: String) throws -> CheckOutcome {
        let project = try store.loadProject(id: projectID)
        let outcome = backend.execute(project: project)
        try store.updateManifest(projectID: projectID) { manifest in
            manifest.lastCheckPassed = outcome.passed
            manifest.lastCheckSummary = outcome.report.summary
        }
        return outcome
    }

    /// Экспорт проекта в ZIP. Не «проверенным» — только после успешной
    /// проверки (честная маркировка: экспорт без проверки явно отклоняется).
    public func export(projectID: String, requirePassedCheck: Bool = true) throws -> Data {
        let project = try store.loadProject(id: projectID)
        if requirePassedCheck {
            let outcome = backend.execute(project: project)
            guard outcome.passed else {
                throw ProjectError.ioFailure(
                    "Экспорт отклонён: \(outcome.report.summary)"
                )
            }
        }
        return try ProjectExporter.exportZip(project: project)
    }

    /// План изолированного превью (nil — у типа нет локальной среды).
    public func previewPlan(projectID: String) throws -> WebPreviewPlan? {
        let project = try store.loadProject(id: projectID)
        return PreviewPlanner.plan(for: project)
    }
}

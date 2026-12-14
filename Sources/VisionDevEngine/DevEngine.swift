// DevEngine.swift — фасад AI Developer Engine: создание проекта →
// применение правок ИИ → проверка → экспорт/план превью.

import Foundation
import VisionCore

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
        let outcome = backend.execute(project: project, sandboxRoot: store.rootDirectory)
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
            let outcome = backend.execute(project: project, sandboxRoot: store.rootDirectory)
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

    // MARK: - Просмотр и редактирование файлов

    public func listFiles(projectID: String) throws -> [ProjectFile] {
        try store.loadProject(id: projectID).files
    }

    public func readFile(projectID: String, path: String) throws -> String {
        try store.readFile(projectID: projectID, path: path)
    }

    public func writeFile(projectID: String, path: String, content: String) throws {
        try store.saveFile(projectID: projectID, path: path, content: content)
        try DevelopmentLog.append(
            root: store.rootDirectory, projectID: projectID,
            event: DevelopmentEvent(
                kind: .note, message: "Файл отредактирован вручную", details: [path]
            )
        )
    }

    // MARK: - История разработки

    public func history(projectID: String) throws -> [DevelopmentEvent] {
        try DevelopmentLog.read(root: store.rootDirectory, projectID: projectID)
    }

    // MARK: - Планирование архитектуры (ИИ)

    public func makePlan(
        projectID: String, driver: ChatDriver, request: String
    ) async throws -> ArchitecturePlan {
        let project = try store.loadProject(id: projectID)
        let plan = try await PlanGenerator().generate(
            driver: driver,
            projectName: project.manifest.name,
            kind: project.manifest.kind,
            request: request
        )
        try DevelopmentLog.append(
            root: store.rootDirectory, projectID: projectID,
            event: DevelopmentEvent(
                kind: .planned,
                message: "План архитектуры от \(driver.descriptor.chipLabel)",
                details: [plan.summary] + plan.files.map(\.path)
            )
        )
        return plan
    }

    // MARK: - Генерация и исправление кода (ИИ)

    /// Один проход генерации/правок через модель.
    @discardableResult
    public func generateChanges(
        projectID: String,
        driver: ChatDriver,
        instruction: String,
        plan: ArchitecturePlan? = nil
    ) async throws -> [String] {
        try await GenerationLoop().generateOnce(
            store: store, projectID: projectID, driver: driver,
            instruction: instruction, plan: plan
        )
    }

    /// Полный цикл: генерация → проверка (статика + реальные процессы) →
    /// исправления → повтор, до зелёной проверки или лимита итераций.
    public func develop(
        projectID: String,
        driver: ChatDriver,
        instruction: String,
        plan: ArchitecturePlan? = nil
    ) async throws -> GenerationResult {
        try await GenerationLoop(
            backend: ProcessExecutionBackend(), maxIterations: 3
        ).run(
            store: store, projectID: projectID, driver: driver,
            instruction: instruction, plan: plan
        )
    }

    /// Проверка с реальным выполнением (процессы), если среда их поддерживает.
    public func checkWithExecution(projectID: String) throws -> CheckOutcome {
        let project = try store.loadProject(id: projectID)
        let outcome = ProcessExecutionBackend().execute(project: project, sandboxRoot: store.rootDirectory)
        try store.updateManifest(projectID: projectID) { manifest in
            manifest.lastCheckPassed = outcome.passed
            manifest.lastCheckSummary = outcome.report.summary
        }
        try DevelopmentLog.append(
            root: store.rootDirectory, projectID: projectID,
            event: DevelopmentEvent(
                kind: outcome.passed ? .checkPassed : .checkFailed,
                message: "Проверка с выполнением: \(outcome.report.summary)",
                details: [outcome.backend] + outcome.notes
            )
        )
        return outcome
    }
}

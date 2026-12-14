// GenerationLoop.swift — подключение ИИ-моделей (ChatDriver) к созданию и
// изменению кода: генерация файлов по запросу/плану, цикл
// «проверить → найти ошибки → исправить → перепроверить» с ограниченным
// числом итераций. Каждый шаг пишется в историю разработки.

import Foundation
import VisionCore

public struct GenerationResult: Equatable, Sendable {
    public var appliedFiles: [String]
    public var iterations: Int
    public var passed: Bool
    public var finalSummary: String
    public var notes: [String]

    public init(
        appliedFiles: [String],
        iterations: Int,
        passed: Bool,
        finalSummary: String,
        notes: [String] = []
    ) {
        self.appliedFiles = appliedFiles
        self.iterations = iterations
        self.passed = passed
        self.finalSummary = finalSummary
        self.notes = notes
    }
}

public enum GenerationError: Error, Equatable, CustomStringConvertible {
    case noModelResponse
    case noChangesInResponse(String)
    case iterationsExceeded(Int, summary: String)

    public var description: String {
        switch self {
        case .noModelResponse: return "Модель не вернула содержимого"
        case .noChangesInResponse(let text):
            return "В ответе нет блоков vision-file: \(text.prefix(200))"
        case .iterationsExceeded(let n, let summary):
            return "Исчерпано итераций (\(n)): \(summary)"
        }
    }
}

public enum CodePrompt {
    public static let system = """
    Ты — инженер, пишешь код проекта. Отвечай ТОЛЬКО блоками вида:
    ```vision-file path="относительный/путь.ext" new
    …полное содержимое файла…
    ```
    Правила:
    - только полные содержимое файлов, без диффов и сокращений;
    - можно несколько блоков подряд;
    - снаружи блоков — короткий комментарий (0–2 предложения);
    - пути без «..» и ведущих «/».
    """

    public static func userContext(
        project: Project,
        instruction: String,
        plan: ArchitecturePlan?,
        findings: [ValidationFinding]?
    ) -> String {
        var parts: [String] = []
        parts.append("Проект: \(project.manifest.name) (\(project.manifest.kind.displayName))")
        if let plan {
            parts.append("Архитектура: \(plan.summary)")
            parts.append("Шаги: \(plan.steps.joined(separator: " → "))")
        }
        parts.append("Файлы: \(project.files.map(\.path).sorted().joined(separator: ", "))")
        // Контекст файлов (ограничен по размеру, чтобы не раздувать промпт).
        for file in project.files.sorted(by: { $0.path < $1.path }) {
            let content = file.content
            let clipped = content.count > 4000
                ? String(content.prefix(4000)) + "\n…(обрезано)"
                : content
            parts.append("--- \(file.path) ---\n\(clipped)")
        }
        parts.append("ЗАДАЧА: \(instruction)")
        if let findings, !findings.isEmpty {
            parts.append("ОШИБКИ ПРОВЕРКИ (исправь):")
            for f in findings.prefix(30) {
                parts.append("- \(f.file):\(f.line) [\(f.severity.rawValue)] \(f.message)")
            }
        }
        return parts.joined(separator: "\n\n")
    }
}

public struct GenerationLoop: Sendable {
    public let backend: ExecutionBackend
    public let maxIterations: Int

    public init(backend: ExecutionBackend = ProcessExecutionBackend(), maxIterations: Int = 3) {
        self.backend = backend
        self.maxIterations = maxIterations
    }

    /// Один проход: запрос к модели → разбор vision-file → применение.
    public func generateOnce(
        store: ProjectStore,
        projectID: String,
        driver: ChatDriver,
        instruction: String,
        plan: ArchitecturePlan? = nil
    ) async throws -> [String] {
        let project = try store.loadProject(id: projectID)
        let userText = CodePrompt.userContext(
            project: project, instruction: instruction, plan: plan, findings: nil
        )
        var response = ""
        for try await event in driver.stream(
            history: [ChatMessage(conversationID: "dev", role: .user, content: userText)],
            systemPrompt: CodePrompt.system
        ) {
            if case .delta(let chunk) = event {
                response += chunk
            }
        }
        guard !response.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            throw GenerationError.noModelResponse
        }
        let changes = try ChangeSetParser.parse(response)
        guard !changes.isEmpty else {
            throw GenerationError.noChangesInResponse(response)
        }
        let applied = try ChangeSetApplier(store: store)
            .apply(projectID: projectID, changes: changes)
        try DevelopmentLog.append(
            root: store.rootDirectory, projectID: projectID,
            event: DevelopmentEvent(
                kind: .filesApplied,
                message: "Модель \(driver.descriptor.chipLabel) записала файлы",
                details: applied
            )
        )
        return applied
    }

    /// Полный цикл: генерация/исправления до зелёной проверки или лимита.
    public func run(
        store: ProjectStore,
        projectID: String,
        driver: ChatDriver,
        instruction: String,
        plan: ArchitecturePlan? = nil
    ) async throws -> GenerationResult {
        var appliedAll = Set<String>()
        var lastSummary = ""
        var notes: [String] = []

        // Первичная генерация (если нужно создать/переписать файлы).
        let firstApplied = try await generateOnce(
            store: store, projectID: projectID, driver: driver,
            instruction: instruction, plan: plan
        )
        appliedAll.formUnion(firstApplied)

        var iteration = 0
        var outcome = backend.execute(project: try store.loadProject(id: projectID), sandboxRoot: store.rootDirectory)
        logCheck(store: store, projectID: projectID, outcome: outcome, iteration: 0)

        while !outcome.passed && iteration < maxIterations {
            iteration += 1
            try DevelopmentLog.append(
                root: store.rootDirectory, projectID: projectID,
                event: DevelopmentEvent(
                    kind: .fixAttempt,
                    message: "Итерация исправления \(iteration)",
                    details: ["ошибок: \(outcome.report.errorCount)"]
                )
            )
            let project = try store.loadProject(id: projectID)
            let fixText = CodePrompt.userContext(
                project: project,
                instruction: "Исправь ошибки проверки, сохранив остальное поведение.",
                plan: plan,
                findings: outcome.report.allFindings.filter { $0.severity == .error }
            )
            var response = ""
            for try await event in driver.stream(
                history: [ChatMessage(conversationID: "dev", role: .user, content: fixText)],
                systemPrompt: CodePrompt.system
            ) {
                if case .delta(let chunk) = event {
                    response += chunk
                }
            }
            guard !response.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
                throw GenerationError.noModelResponse
            }
            let changes = try ChangeSetParser.parse(response)
            guard !changes.isEmpty else {
                throw GenerationError.noChangesInResponse(response)
            }
            let applied = try ChangeSetApplier(store: store)
                .apply(projectID: projectID, changes: changes)
            appliedAll.formUnion(applied)
            try DevelopmentLog.append(
                root: store.rootDirectory, projectID: projectID,
                event: DevelopmentEvent(
                    kind: .filesApplied,
                    message: "Исправления (итерация \(iteration)) от \(driver.descriptor.chipLabel)",
                    details: applied
                )
            )
            outcome = backend.execute(project: try store.loadProject(id: projectID), sandboxRoot: store.rootDirectory)
            logCheck(store: store, projectID: projectID, outcome: outcome, iteration: iteration)
            notes.append(contentsOf: outcome.notes)
        }

        lastSummary = outcome.report.summary
        if !outcome.passed {
            try DevelopmentLog.append(
                root: store.rootDirectory, projectID: projectID,
                event: DevelopmentEvent(
                    kind: .checkFailed,
                    message: "Цикл завершён без зелёной проверки",
                    details: ["итераций: \(iteration)", lastSummary]
                )
            )
            throw GenerationError.iterationsExceeded(
                maxIterations, summary: lastSummary
            )
        }
        return GenerationResult(
            appliedFiles: appliedAll.sorted(),
            iterations: iteration,
            passed: true,
            finalSummary: lastSummary,
            notes: notes
        )
    }

    private func logCheck(
        store: ProjectStore, projectID: String, outcome: CheckOutcome, iteration: Int
    ) {
        let kind: DevelopmentEvent.Kind = outcome.passed ? .checkPassed : .checkFailed
        try? DevelopmentLog.append(
            root: store.rootDirectory, projectID: projectID,
            event: DevelopmentEvent(
                kind: kind,
                message: "Проверка (итерация \(iteration)): \(outcome.report.summary)",
                details: [outcome.backend] + outcome.notes
            )
        )
        try? store.updateManifest(projectID: projectID) { m in
            m.lastCheckPassed = outcome.passed
            m.lastCheckSummary = outcome.report.summary
        }
    }
}

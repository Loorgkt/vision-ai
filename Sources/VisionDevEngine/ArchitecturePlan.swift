// ArchitecturePlan.swift — самостоятельное планирование архитектуры:
// структура плана, промпт, разбор ответа модели (```vision-plan JSON```),
// детерминированная валидация. Генерация — через ChatDriver (ИИ-модель).

import Foundation
import VisionCore

public struct PlannedFile: Codable, Equatable, Sendable {
    public var path: String
    public var purpose: String
    public var language: String

    public init(path: String, purpose: String, language: String) {
        self.path = path
        self.purpose = purpose
        self.language = language
    }
}

public struct ArchitecturePlan: Codable, Equatable, Sendable {
    public var summary: String
    public var steps: [String]
    public var files: [PlannedFile]

    public init(summary: String, steps: [String], files: [PlannedFile]) {
        self.summary = summary
        self.steps = steps
        self.files = files
    }
}

public enum PlanError: Error, Equatable, CustomStringConvertible {
    case noPlanInResponse
    case malformedJSON(String)
    case validation([String])

    public var description: String {
        switch self {
        case .noPlanInResponse:
            return "В ответе модели нет блока ```vision-plan"
        case .malformedJSON(let detail):
            return "Некорректный JSON плана: \(detail)"
        case .validation(let problems):
            return "План не прошёл проверку: \(problems.joined(separator: "; "))"
        }
    }
}

public enum PlanPrompt {
    public static let system = """
    Ты — архитектор программных проектов. Ответь ТОЛЬКО одним блоком
    ```vision-plan, содержащим JSON вида:
    {"summary": "...", "steps": ["..."], "files": [{"path": "...", "purpose": "...", "language": "..."}]}
    Требования:
    - файлы — полная структура проекта (включая обязательный entry-файл типа);
    - пути относительные, без «..» и ведущих «/»;
    - steps — порядок разработки (3–8 пунктов);
    - без текста вне блока.
    """

    public static func user(projectName: String, kind: ProjectKind, request: String) -> String {
        """
        Проект: \(projectName)
        Тип: \(kind.displayName) (обязательный entry-файл: \(kind.entryFile))
        Запрос пользователя: \(request)
        """
    }
}

public enum PlanParser {
    /// Извлекает и валидирует план из текста ответа модели.
    public static func parse(_ text: String) throws -> ArchitecturePlan {
        guard let start = text.range(of: "```vision-plan"),
              let end = text.range(of: "```", range: start.upperBound..<text.endIndex) else {
            throw PlanError.noPlanInResponse
        }
        var jsonPart = String(text[start.upperBound..<end.lowerBound])
        // Убираем возможный языковой маркер первой строки.
        if let nl = jsonPart.firstIndex(of: "\n") {
            let firstLine = jsonPart[jsonPart.startIndex..<nl]
            if !firstLine.contains("{") {
                jsonPart = String(jsonPart[jsonPart.index(after: nl)...])
            }
        }
        guard let data = jsonPart.data(using: .utf8) else {
            throw PlanError.malformedJSON("не UTF-8")
        }
        let plan: ArchitecturePlan
        do {
            plan = try JSONDecoder().decode(ArchitecturePlan.self, from: data)
        } catch {
            throw PlanError.malformedJSON("\(error)")
        }
        try validate(plan)
        return plan
    }

    /// Детерминированная проверка плана (без модели).
    public static func validate(_ plan: ArchitecturePlan) throws {
        var problems: [String] = []
        if plan.summary.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            problems.append("пустое summary")
        }
        if plan.steps.isEmpty {
            problems.append("нет шагов")
        }
        if plan.files.isEmpty {
            problems.append("нет файлов")
        }
        var seen = Set<String>()
        for file in plan.files {
            guard let normalized = try? ProjectPath.normalize(file.path) else {
                problems.append("недопустимый путь: \(file.path)")
                continue
            }
            if !seen.insert(normalized).inserted {
                problems.append("дубликат пути: \(normalized)")
            }
        }
        guard problems.isEmpty else { throw PlanError.validation(problems) }
        return ()
    }

    /// Entry-файл типа присутствует в плане?
    public static func containsEntry(_ plan: ArchitecturePlan, kind: ProjectKind) -> Bool {
        plan.files.contains {
            (try? ProjectPath.normalize($0.path)) == kind.entryFile
        }
    }
}

/// Генерация плана через ИИ-модель (ChatDriver).
public struct PlanGenerator: Sendable {
    public init() {}

    public func generate(
        driver: ChatDriver,
        projectName: String,
        kind: ProjectKind,
        request: String
    ) async throws -> ArchitecturePlan {
        let history = [ChatMessage(
            conversationID: "plan",
            role: .user,
            content: PlanPrompt.user(projectName: projectName, kind: kind, request: request)
        )]
        var text = ""
        for try await event in driver.stream(history: history, systemPrompt: PlanPrompt.system) {
            if case .delta(let chunk) = event {
                text += chunk
            }
        }
        let plan = try PlanParser.parse(text)
        guard PlanParser.containsEntry(plan, kind: kind) else {
            throw PlanError.validation(["в плане нет обязательного entry-файла \(kind.entryFile)"])
        }
        return plan
    }
}

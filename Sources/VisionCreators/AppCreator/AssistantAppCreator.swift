// AssistantAppCreator.swift — AI App Creator: специализированные
// ИИ-ассистенты. Спецификация (поведение, память, модель, интерфейс) →
// валидация → тест через реальный ChatDriver → экспорт готового
// приложения-определения (JSON), загружаемого платформой VISION AI.

import Foundation
import VisionDevEngine
import VisionCore

public struct AssistantAppSpec: Codable, Equatable, Sendable {
    public struct UIHints: Codable, Equatable, Sendable {
        public var greeting: String
        public var suggestedPrompts: [String]
        public var accentColorHex: String

        public init(greeting: String, suggestedPrompts: [String] = [], accentColorHex: String = "#4F8CFF") {
            self.greeting = greeting
            self.suggestedPrompts = suggestedPrompts
            self.accentColorHex = accentColorHex
        }
    }

    public var name: String
    public var role: String
    public var systemPrompt: String
    public var preferredDriverID: String?
    public var preferredModel: String?
    public var memoryEnabled: Bool
    public var ui: UIHints

    public init(
        name: String,
        role: String,
        systemPrompt: String,
        preferredDriverID: String? = nil,
        preferredModel: String? = nil,
        memoryEnabled: Bool = true,
        ui: UIHints = UIHints(greeting: "")
    ) {
        self.name = name
        self.role = role
        self.systemPrompt = systemPrompt
        self.preferredDriverID = preferredDriverID
        self.preferredModel = preferredModel
        self.memoryEnabled = memoryEnabled
        self.ui = ui
    }
}

public enum AppCreatorError: Error, Equatable, CustomStringConvertible {
    case validation([String])
    case testFailed(String)
    case exportFailed(String)

    public var description: String {
        switch self {
        case .validation(let p): return "Спецификация невалидна: \(p.joined(separator: "; "))"
        case .testFailed(let m): return "Тест ассистента не прошёл: \(m)"
        case .exportFailed(let m): return "Экспорт не удался: \(m)"
        }
    }
}

public enum AppSpecValidator {
    public static func validate(_ spec: AssistantAppSpec) -> [String] {
        var problems: [String] = []
        if spec.name.trimmingCharacters(in: .whitespacesAndNewlines).count < 2 {
            problems.append("имя слишком короткое")
        }
        if spec.name.count > 80 {
            problems.append("имя слишком длинное")
        }
        if spec.systemPrompt.trimmingCharacters(in: .whitespacesAndNewlines).count < 20 {
            problems.append("systemPrompt должен содержать ≥20 символов инструкции")
        }
        if spec.systemPrompt.count > 20_000 {
            problems.append("systemPrompt слишком длинный")
        }
        if spec.ui.suggestedPrompts.count > 8 {
            problems.append("не более 8 подсказок")
        }
        for prompt in spec.ui.suggestedPrompts
        where prompt.trimmingCharacters(in: .whitespaces).isEmpty {
            problems.append("пустая подсказка")
        }
        if !spec.ui.accentColorHex.hasPrefix("#") || spec.ui.accentColorHex.count != 7 {
            problems.append("accentColorHex должен быть в формате #RRGGBB")
        }
        if let model = spec.preferredModel, model.trimmingCharacters(in: .whitespaces).isEmpty {
            problems.append("пустой preferredModel")
        }
        return problems
    }

    public static func assertValid(_ spec: AssistantAppSpec) throws {
        let problems = validate(spec)
        guard problems.isEmpty else { throw AppCreatorError.validation(problems) }
    }
}

/// Тест собранного ассистента: реальный запрос через ChatDriver.
public struct AssistantAppTester: Sendable {
    public init() {}

    public struct Result: Equatable, Sendable {
        public var passed: Bool
        public var replyPreview: String
        public var detail: String
    }

    public func test(spec: AssistantAppSpec, driver: ChatDriver, probe: String = "Привет! Кто ты?") async throws -> Result {
        try AppSpecValidator.assertValid(spec)
        var system = spec.systemPrompt
        if !spec.ui.greeting.isEmpty {
            system += "\nПриветствие при старте: \(spec.ui.greeting)"
        }
        var reply = ""
        for try await event in driver.stream(
            history: [ChatMessage(conversationID: "app-test", role: .user, content: probe)],
            systemPrompt: system
        ) {
            if case .delta(let chunk) = event { reply += chunk }
        }
        let trimmed = reply.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else {
            return Result(passed: false, replyPreview: "", detail: "модель вернула пустой ответ")
        }
        return Result(
            passed: true,
            replyPreview: String(trimmed.prefix(200)),
            detail: "ответ получен (\(trimmed.count) символов), провайдер \(driver.descriptor.chipLabel)"
        )
    }
}

/// Экспорт готового приложения-определения.
public enum AssistantAppExporter {
    public struct Bundle: Codable, Equatable, Sendable {
        public var format: String
        public var version: Int
        public var spec: AssistantAppSpec
        public var exportedAt: Date

        public init(spec: AssistantAppSpec) {
            self.format = "vision-assistant-app"
            self.version = 1
            self.spec = spec
            self.exportedAt = Date()
        }
    }

    /// JSON-определение (загружается платформой как пресет ассистента).
    public static func json(spec: AssistantAppSpec) throws -> Data {
        try AppSpecValidator.assertValid(spec)
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        do {
            return try encoder.encode(Bundle(spec: spec))
        } catch {
            throw AppCreatorError.exportFailed("\(error)")
        }
    }

    /// ZIP с определением + README (готовое приложение для передачи).
    public static func zip(spec: AssistantAppSpec) throws -> Data {
        let json = try json(spec: spec)
        let readme = """
        # \(spec.name)

        Готовое определение ИИ-ассистента для VISION AI.

        Роль: \(spec.role)
        Память: \(spec.memoryEnabled ? "включена" : "выключена")
        Модель: \(spec.preferredModel ?? "по умолчанию платформы")

        Установка: импорт vision-assistant-app.json в VISION AI.
        """
        return try VisionDevEngine.ZipArchive.entries(
            files: [
                ("vision-assistant-app.json", json),
                ("README.md", Data(readme.utf8)),
            ]
        )
    }
}

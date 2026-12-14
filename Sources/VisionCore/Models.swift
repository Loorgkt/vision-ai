import Foundation

// MARK: - Роли и сообщения

public enum ChatRole: String, Codable, Sendable {
    case user
    case assistant
}

/// Сообщение чата (модель уровня данных — используется и в UI, и в БД, и в роутере).
public struct ChatMessage: Codable, Identifiable, Sendable, Equatable {
    public var id: String
    public var conversationID: String
    public var role: ChatRole
    public var content: String
    public var driverID: String?
    public var modelName: String?
    public var createdAt: Date

    public init(
        id: String = UUID().uuidString,
        conversationID: String,
        role: ChatRole,
        content: String,
        driverID: String? = nil,
        modelName: String? = nil,
        createdAt: Date = Date()
    ) {
        self.id = id
        self.conversationID = conversationID
        self.role = role
        self.content = content
        self.driverID = driverID
        self.modelName = modelName
        self.createdAt = createdAt
    }
}

/// Диалог (сессия чата).
public struct Conversation: Codable, Identifiable, Sendable, Equatable {
    public var id: String
    public var title: String
    public var createdAt: Date
    public var updatedAt: Date

    public init(
        id: String = UUID().uuidString,
        title: String,
        createdAt: Date = Date(),
        updatedAt: Date = Date()
    ) {
        self.id = id
        self.title = title
        self.createdAt = createdAt
        self.updatedAt = updatedAt
    }
}

// MARK: - Модели и события генерации

/// Описание активной модели для отображения и журналирования.
public struct ModelDescriptor: Sendable, Equatable {
    public let driverID: String
    public let displayName: String
    public let modelName: String

    public init(driverID: String, displayName: String, modelName: String) {
        self.driverID = driverID
        self.displayName = displayName
        self.modelName = modelName
    }

    /// Короткая подпись для чипа в интерфейсе: «Apple · на устройстве», «Groq · gpt-oss-120b».
    public var chipLabel: String {
        if displayName == modelName { return displayName }
        return "\(displayName) · \(modelName)"
    }
}

public struct TokenUsage: Sendable, Equatable, Codable {
    public let promptTokens: Int
    public let completionTokens: Int

    public init(promptTokens: Int, completionTokens: Int) {
        self.promptTokens = promptTokens
        self.completionTokens = completionTokens
    }

    public var total: Int { promptTokens + completionTokens }
}

/// События потока ответа модели.
public enum ChatStreamEvent: Sendable, Equatable {
    case started(ModelDescriptor)
    case delta(String)
    case finished(TokenUsage?)
}

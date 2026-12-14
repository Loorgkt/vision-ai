import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

/// Единый тип ошибок VISION AI: человекочитаемые русские сообщения без выдумок.
public enum VisionError: Error, Sendable, Equatable {
    /// Локальная модель Apple недоступна (причина — пояснение для пользователя).
    case onDeviceUnavailable(reason: String)
    /// У провайдера нет API-ключа.
    case missingAPIKey(provider: String, keyURL: String)
    /// Эндпоинт не настроен (например, «Свой сервер» без адреса).
    case notConfigured(message: String)
    /// Исчерпан бесплатный лимит провайдера.
    case rateLimited(provider: String, detail: String?)
    /// Неверный или отозванный ключ.
    case unauthorized(provider: String)
    /// Ошибка HTTP от провайдера.
    case httpError(provider: String, status: Int, detail: String)
    /// Сетевая проблема.
    case network(String)
    /// Ошибка разбора ответа.
    case decoding(String)
    /// Ошибка локальной базы данных.
    case database(String)
    /// Пользователь или система отменила операцию.
    case cancelled
    /// Запрошенный драйвер не найден.
    case noDriver(id: String)
    case unknown(String)
}

extension VisionError: LocalizedError {
    public var errorDescription: String? {
        switch self {
        case .onDeviceUnavailable(let reason):
            return "Локальная модель недоступна: \(reason). Можно выбрать облачную модель в настройках."
        case .missingAPIKey(let provider, let keyURL):
            return "Для \(provider) не задан API-ключ. Получите бесплатный ключ: \(keyURL) и введите его в Настройках."
        case .notConfigured(let message):
            return message
        case .rateLimited(let provider, let detail):
            var text = "\(provider): исчерпан бесплатный лимит запросов. Подождите или переключитесь на другую модель в Настройках."
            if let detail, !detail.isEmpty { text += "\n(\(detail))" }
            return text
        case .unauthorized(let provider):
            return "\(provider): ключ отклонён. Проверьте API-ключ в Настройках."
        case .httpError(let provider, let status, let detail):
            var text = "\(provider): ошибка сервера (HTTP \(status))."
            if !detail.isEmpty { text += "\n\(detail)" }
            return text
        case .network(let detail):
            return "Сетевая ошибка: \(detail). Проверьте подключение к интернету."
        case .decoding(let detail):
            return "Не удалось разобрать ответ модели: \(detail)"
        case .database(let detail):
            return "Ошибка локальной базы данных: \(detail)"
        case .cancelled:
            return "Операция отменена."
        case .noDriver(let id):
            return "Модель «\(id)» не найдена."
        case .unknown(let detail):
            return "Непредвиденная ошибка: \(detail)"
        }
    }

    /// Честное предложение следующего шага (для UI).
    public var suggestedAction: String? {
        switch self {
        case .onDeviceUnavailable:
            return "Открыть Настройки"
        case .missingAPIKey:
            return "Открыть Настройки"
        case .rateLimited:
            return "Сменить модель"
        case .unauthorized:
            return "Проверить ключ"
        default:
            return nil
        }
    }
}

extension VisionError {
    /// Преобразование системных/сетевых ошибок в VisionError с учётом провайдера.
    public static func wrap(_ error: Error, provider: String) -> VisionError {
        if let e = error as? VisionError { return e }
        if error is CancellationError { return .cancelled }
        if let urlError = error as? URLError {
            if urlError.code == .cancelled { return .cancelled }
            return .network(urlError.localizedDescription)
        }
        return .unknown(String(describing: error))
    }
}

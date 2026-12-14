import Foundation

/// Провайдер облачной модели (OpenAI-совместимый endpoint).
public struct ProviderPreset: Sendable, Identifiable, Hashable {
    public let id: String
    public let name: String
    public let baseURL: URL
    public let requiresKey: Bool
    public let defaultModel: String
    /// Страница, где можно получить бесплатный ключ (для честной подсказки в UI).
    public let keyPageURL: URL
    /// Короткая справка о бесплатных лимитах (декабрь 2026; может меняться провайдером).
    public let notes: String

    public init(
        id: String,
        name: String,
        baseURL: URL,
        requiresKey: Bool = true,
        defaultModel: String,
        keyPageURL: URL,
        notes: String
    ) {
        self.id = id
        self.name = name
        self.baseURL = baseURL
        self.requiresKey = requiresKey
        self.defaultModel = defaultModel
        self.keyPageURL = keyPageURL
        self.notes = notes
    }
}

/// Каталог встроенных провайдеров. Не привязывает систему к одному AI-провайдеру.
public enum ProviderCatalog {
    /// Идентификатор локального драйвера Apple.
    public static let onDeviceDriverID = "ondevice"
    /// Идентификатор драйвера «Свой сервер».
    public static let customDriverID = "custom"

    public static let presets: [ProviderPreset] = [
        ProviderPreset(
            id: "groq",
            name: "Groq",
            baseURL: URL(string: "https://api.groq.com/openai/v1")!,
            defaultModel: "openai/gpt-oss-120b",
            keyPageURL: URL(string: "https://console.groq.com/keys")!,
            notes: "Бесплатно без карты: ~1000 запросов и 200K токенов в день. Быстрый Whisper для речи (Этап 3)."
        ),
        ProviderPreset(
            id: "openrouter",
            name: "OpenRouter",
            baseURL: URL(string: "https://openrouter.ai/api/v1")!,
            defaultModel: "openrouter/free",
            keyPageURL: URL(string: "https://openrouter.ai/keys")!,
            notes: "Бесплатные модели (суффикс :free): 20 запросов/мин, 50/день (1000/день после разового пополнения)."
        ),
        ProviderPreset(
            id: "gemini",
            name: "Google Gemini",
            baseURL: URL(string: "https://generativelanguage.googleapis.com/v1beta/openai/")!,
            defaultModel: "gemini-3.6-flash",
            keyPageURL: URL(string: "https://aistudio.google.com/apikey")!,
            notes: "Бесплатный тариф Flash-моделей без карты; лимиты видны в AI Studio."
        ),
        ProviderPreset(
            id: "mistral",
            name: "Mistral",
            baseURL: URL(string: "https://api.mistral.ai/v1")!,
            defaultModel: "mistral-small-latest",
            keyPageURL: URL(string: "https://console.mistral.ai/api-keys")!,
            notes: "Free mode для новых аккаунтов; лимиты — в консоли провайдера."
        ),
    ]

    /// Все драйверы в порядке отображения (локальный — первый).
    public static var allDriverIDs: [String] {
        [onDeviceDriverID] + presets.map(\.id) + [customDriverID]
    }

    public static func preset(id: String) -> ProviderPreset? {
        presets.first { $0.id == id }
    }

    /// Человекочитаемое имя драйвера для любого идентификатора.
    public static func displayName(driverID: String) -> String {
        if driverID == onDeviceDriverID { return "Apple · на устройстве" }
        if driverID == customDriverID { return "Свой сервер" }
        return preset(id: driverID)?.name ?? driverID
    }
}

/// Состояние доступности драйвера — для честных бейджей в UI.
public struct DriverAvailability: Sendable, Equatable {
    public let driverID: String
    public let enabled: Bool
    public let reason: String?

    public init(driverID: String, enabled: Bool, reason: String?) {
        self.driverID = driverID
        self.enabled = enabled
        self.reason = reason
    }
}

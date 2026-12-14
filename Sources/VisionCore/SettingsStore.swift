import Foundation

/// Настройки пользователя (UserDefaults): выбранная модель, переопределения, свой сервер.
/// UserDefaults потокобезопасен для отдельных операций — помечаем @unchecked Sendable.
public struct SettingsStore: @unchecked Sendable {
    private let defaults: UserDefaults

    public init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
    }

    private enum Keys {
        static let selectedDriver = "vision.selectedDriverID"
        static func modelOverride(_ providerID: String) -> String { "vision.model.\(providerID)" }
        static let customBaseURL = "vision.customBaseURL"
        static let customModel = "vision.customModel"
        static let launchCount = "vision.launchCount"
    }

    /// Активный драйвер по умолчанию — локальная модель Apple (бесплатно и приватно).
    public var selectedDriverID: String {
        get { defaults.string(forKey: Keys.selectedDriver) ?? ProviderCatalog.onDeviceDriverID }
        set { defaults.set(newValue, forKey: Keys.selectedDriver) }
    }

    /// Пользовательское имя модели для провайдера (иначе — дефолт из каталога).
    public func modelOverride(for providerID: String) -> String? {
        defaults.string(forKey: Keys.modelOverride(providerID))
    }

    public func setModelOverride(_ model: String?, for providerID: String) {
        let trimmed = model?.trimmingCharacters(in: .whitespacesAndNewlines)
        if let trimmed, !trimmed.isEmpty {
            defaults.set(trimmed, forKey: Keys.modelOverride(providerID))
        } else {
            defaults.removeObject(forKey: Keys.modelOverride(providerID))
        }
    }

    public func resolvedModel(for preset: ProviderPreset) -> String {
        modelOverride(for: preset.id) ?? preset.defaultModel
    }

    /// Base-URL «Своего сервера» (например, https://мой-сервер/v1 или Ollama-прокси).
    public var customBaseURL: String {
        get { defaults.string(forKey: Keys.customBaseURL) ?? "" }
        set { defaults.set(newValue, forKey: Keys.customBaseURL) }
    }

    public var customModel: String {
        get { defaults.string(forKey: Keys.customModel) ?? "" }
        set { defaults.set(newValue, forKey: Keys.customModel) }
    }

    /// Счётчик запусков (диагностика, будущие напоминания).
    public var launchCount: Int {
        get { defaults.integer(forKey: Keys.launchCount) }
        set { defaults.set(newValue, forKey: Keys.launchCount) }
    }
}

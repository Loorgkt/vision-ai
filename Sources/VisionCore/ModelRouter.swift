import Foundation

/// Точка доступа к моделям: выбор драйвера, проверка готовности, создание потока.
/// Единственный модуль, знающий о конкретных провайдерах (по ТЗ — переключение без привязки).
public struct ModelRouter: Sendable {
    private let keychain: KeychainStore
    private let settings: SettingsStore

    public init(keychain: KeychainStore = KeychainStore(), settings: SettingsStore = SettingsStore()) {
        self.keychain = keychain
        self.settings = settings
    }

    /// Доступность драйвера для UI (бейджи, блокировка выбора).
    public func availability(driverID: String) -> DriverAvailability {
        if driverID == ProviderCatalog.onDeviceDriverID {
            switch OnDeviceDriver.status() {
            case .available:
                return DriverAvailability(driverID: driverID, enabled: true, reason: nil)
            case .unavailable(let reason):
                return DriverAvailability(driverID: driverID, enabled: false, reason: reason)
            }
        }
        if driverID == ProviderCatalog.customDriverID {
            let url = settings.customBaseURL.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !url.isEmpty else {
                return DriverAvailability(
                    driverID: driverID,
                    enabled: false,
                    reason: "Задайте адрес сервера в Настройках."
                )
            }
            guard URL(string: url)?.scheme == "https" || url.hasPrefix("http://") else {
                return DriverAvailability(
                    driverID: driverID,
                    enabled: false,
                    reason: "Адрес должен начинаться с https:// (или http:// для локального сервера)."
                )
            }
            return DriverAvailability(driverID: driverID, enabled: true, reason: nil)
        }

        guard let preset = ProviderCatalog.preset(id: driverID) else {
            return DriverAvailability(driverID: driverID, enabled: false, reason: "Неизвестный провайдер.")
        }
        if keychain.load(account: preset.id) == nil {
            return DriverAvailability(
                driverID: driverID,
                enabled: false,
                reason: "Нужен бесплатный API-ключ (см. Настройки)."
            )
        }
        return DriverAvailability(driverID: driverID, enabled: true, reason: nil)
    }

    /// Создать драйвер по идентификатору. Бросает VisionError с человекочитаемой причиной.
    public func makeDriver(driverID: String) throws -> any ChatDriver {
        if driverID == ProviderCatalog.onDeviceDriverID {
            return OnDeviceDriver()
        }

        if driverID == ProviderCatalog.customDriverID {
            let raw = settings.customBaseURL.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !raw.isEmpty else {
                throw VisionError.notConfigured(
                    message: "Свой сервер не настроен: укажите base-URL (например, https://мой-сервер/v1) в Настройках."
                )
            }
            guard let url = URL(string: raw), url.scheme == "http" || url.scheme == "https" else {
                throw VisionError.notConfigured(message: "Некорректный адрес сервера: «\(raw)».")
            }
            let model = settings.customModel.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !model.isEmpty else {
                throw VisionError.notConfigured(message: "Для своего сервера укажите имя модели в Настройках.")
            }
            return OpenAICompatibleDriver(
                descriptor: ModelDescriptor(driverID: driverID, displayName: "Свой сервер", modelName: model),
                baseURL: url,
                apiKey: keychain.load(account: driverID) ?? "",
                modelName: model,
                providerName: "Свой сервер"
            )
        }

        guard let preset = ProviderCatalog.preset(id: driverID) else {
            throw VisionError.noDriver(id: driverID)
        }
        guard let apiKey = keychain.load(account: preset.id), !apiKey.isEmpty else {
            throw VisionError.missingAPIKey(provider: preset.name, keyURL: preset.keyPageURL.absoluteString)
        }
        let model = settings.resolvedModel(for: preset)
        return OpenAICompatibleDriver(
            descriptor: ModelDescriptor(driverID: preset.id, displayName: preset.name, modelName: model),
            baseURL: preset.baseURL,
            apiKey: apiKey,
            modelName: model,
            providerName: preset.name
        )
    }

    /// Драйвер, выбранный в настройках; если он недоступен — внятная ошибка.
    public func makeSelectedDriver() throws -> any ChatDriver {
        let selected = settings.selectedDriverID
        let availability = availability(driverID: selected)
        guard availability.enabled else {
            // Честный фолбэк-сообщение с причиной, а не тихая подмена
            if selected == ProviderCatalog.onDeviceDriverID,
               case .unavailable(let reason) = OnDeviceDriver.status() {
                throw VisionError.onDeviceUnavailable(reason: reason)
            }
            if let preset = ProviderCatalog.preset(id: selected),
               keychain.load(account: preset.id) == nil {
                throw VisionError.missingAPIKey(provider: preset.name, keyURL: preset.keyPageURL.absoluteString)
            }
            throw VisionError.notConfigured(message: availability.reason ?? "Выбранная модель недоступна.")
        }
        return try makeDriver(driverID: selected)
    }

    /// Краткая сводка всех драйверов для настроек/чипа чата.
    public func allAvailability() -> [DriverAvailability] {
        ProviderCatalog.allDriverIDs.map { availability(driverID: $0) }
    }
}

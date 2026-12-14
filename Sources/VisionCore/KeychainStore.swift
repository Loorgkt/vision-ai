import Foundation
#if canImport(Security)
import Security
#endif

/// Хранение API-ключей в системном Keychain (никогда не в UserDefaults и не в коде).
/// На Linux (юнит-тесты ядра в CI-песочнице) используется in-memory заглушка —
/// на iOS всегда настоящий Keychain.
public struct KeychainStore: Sendable {
    public let service: String

    public init(service: String = "ai.vision.apikeys") {
        self.service = service
    }

#if canImport(Security)

    private func baseQuery(account: String) -> [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
    }

    public func save(_ value: String, account: String) throws {
        let query = baseQuery(account: account)
        let attributes: [String: Any] = [
            kSecValueData as String: Data(value.utf8),
            kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly,
        ]

        let status = SecItemUpdate(query as CFDictionary, attributes as CFDictionary)
        if status == errSecSuccess { return }

        var addQuery = query
        addQuery[kSecValueData as String] = Data(value.utf8)
        addQuery[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        let addStatus = SecItemAdd(addQuery as CFDictionary, nil)
        guard addStatus == errSecSuccess else {
            throw VisionError.database("Keychain: не удалось сохранить ключ (код \(addStatus)).")
        }
    }

    public func load(account: String) -> String? {
        var query = baseQuery(account: account)
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne

        var result: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        guard status == errSecSuccess, let data = result as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    public func has(account: String) -> Bool {
        load(account: account) != nil
    }

    public func delete(account: String) {
        SecItemDelete(baseQuery(account: account) as CFDictionary)
    }

#else

    // MARK: - Linux-заглушка (только для юнит-тестов ядра)

    public func save(_ value: String, account: String) throws {
        LinuxKeychainBox.shared.save(value, service: service, account: account)
    }

    public func load(account: String) -> String? {
        LinuxKeychainBox.shared.load(service: service, account: account)
    }

    public func has(account: String) -> Bool {
        load(account: account) != nil
    }

    public func delete(account: String) {
        LinuxKeychainBox.shared.delete(service: service, account: account)
    }

#endif
}

#if !canImport(Security)
/// In-memory хранилище для Linux-среды (юнит-тесты). На iOS не компилируется.
final class LinuxKeychainBox: @unchecked Sendable {
    static let shared = LinuxKeychainBox()
    private var storage: [String: String] = [:]
    private let lock = NSLock()

    private func key(service: String, account: String) -> String {
        "\(service)\u{0}\(account)"
    }

    func save(_ value: String, service: String, account: String) {
        lock.lock()
        defer { lock.unlock() }
        storage[key(service: service, account: account)] = value
    }

    func load(service: String, account: String) -> String? {
        lock.lock()
        defer { lock.unlock() }
        return storage[key(service: service, account: account)]
    }

    func delete(service: String, account: String) {
        lock.lock()
        defer { lock.unlock() }
        storage.removeValue(forKey: key(service: service, account: account))
    }
}
#endif

import XCTest
@testable import VisionCore

final class ModelRouterTests: XCTestCase {
    private var defaults: UserDefaults!
    private var suiteName: String!
    private var router: ModelRouter!

    override func setUpWithError() throws {
        suiteName = "vision-tests-\(UUID().uuidString)"
        defaults = UserDefaults(suiteName: suiteName)
        router = ModelRouter(keychain: KeychainStore(service: suiteName), settings: SettingsStore(defaults: defaults))
    }

    override func tearDownWithError() throws {
        defaults.removePersistentDomain(forName: suiteName)
        defaults = nil
        router = nil
    }

    func testOnDeviceDriverBuilds() throws {
        let driver = try router.makeDriver(driverID: ProviderCatalog.onDeviceDriverID)
        XCTAssertEqual(driver.descriptor.driverID, ProviderCatalog.onDeviceDriverID)
    }

    func testUnknownDriverThrows() {
        XCTAssertThrowsError(try router.makeDriver(driverID: "does-not-exist")) { error in
            guard case VisionError.noDriver = error else {
                return XCTFail("ожидали noDriver, получили \(error)")
            }
        }
    }

    func testCloudDriverWithoutKeyThrowsMissingKey() {
        XCTAssertThrowsError(try router.makeDriver(driverID: "groq")) { error in
            guard case VisionError.missingAPIKey(let provider, _) = error else {
                return XCTFail("ожидали missingAPIKey, получили \(error)")
            }
            XCTAssertEqual(provider, "Groq")
        }
    }

    func testAvailabilityReflectsMissingKey() {
        let availability = router.availability(driverID: "groq")
        XCTAssertFalse(availability.enabled)
        XCTAssertNotNil(availability.reason)
    }

    func testCustomServerNotConfigured() {
        XCTAssertThrowsError(try router.makeDriver(driverID: ProviderCatalog.customDriverID)) { error in
            guard case VisionError.notConfigured = error else {
                return XCTFail("ожидали notConfigured, получили \(error)")
            }
        }
    }

    func testCustomServerWithKeyAndConfigBuilds() throws {
        defaults.set("https://example.com/v1", forKey: "vision.customBaseURL")
        defaults.set("some-model", forKey: "vision.customModel")
        let driver = try router.makeDriver(driverID: ProviderCatalog.customDriverID)
        XCTAssertEqual(driver.descriptor.modelName, "some-model")
        XCTAssertEqual(driver.descriptor.displayName, "Свой сервер")
    }

    func testSelectedDriverDefaultsToLocal() {
        XCTAssertEqual(SettingsStore(defaults: defaults).selectedDriverID, ProviderCatalog.onDeviceDriverID)
    }

    func testModelOverrideRoundtrip() {
        let settings = SettingsStore(defaults: defaults)
        let groq = ProviderCatalog.preset(id: "groq")!
        XCTAssertEqual(settings.resolvedModel(for: groq), groq.defaultModel)
        settings.setModelOverride("qwen/qwen3.8-27b", for: "groq")
        XCTAssertEqual(settings.resolvedModel(for: groq), "qwen/qwen3.8-27b")
        settings.setModelOverride("", for: "groq")
        XCTAssertEqual(settings.resolvedModel(for: groq), groq.defaultModel)
    }

    func testWireMessagesIncludeSystemAndCapHistory() {
        let system = "Ты — VISION AI."
        let history = (0..<50).map { index in
            ChatMessage(
                conversationID: "c1",
                role: index.isMultiple(of: 2) ? .user : .assistant,
                content: "msg-\(index)"
            )
        }
        let wire = OpenAICompatibleDriver.wireMessages(history: history, systemPrompt: system)
        XCTAssertEqual(wire.first?.role, "system")
        XCTAssertEqual(wire.first?.content, system)
        XCTAssertLessThanOrEqual(wire.count, 41, "system + максимум 40 сообщений истории")
        XCTAssertEqual(wire.last?.content, "msg-49")
    }

    func testWireMessagesSkipEmptyContent() {
        let history = [
            ChatMessage(conversationID: "c", role: .user, content: ""),
            ChatMessage(conversationID: "c", role: .user, content: "hello"),
        ]
        let wire = OpenAICompatibleDriver.wireMessages(history: history, systemPrompt: nil)
        XCTAssertEqual(wire.count, 1)
        XCTAssertEqual(wire.first?.content, "hello")
    }
}

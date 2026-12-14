import XCTest
@testable import VisionCore

final class ProviderCatalogTests: XCTestCase {

    func testDriverIDsAreUnique() {
        let ids = ProviderCatalog.allDriverIDs
        XCTAssertEqual(ids.count, Set(ids).count, "идентификаторы драйверов должны быть уникальны")
    }

    func testOnDeviceIsFirst() {
        XCTAssertEqual(ProviderCatalog.allDriverIDs.first, ProviderCatalog.onDeviceDriverID)
    }

    func testPresetBasics() {
        for preset in ProviderCatalog.presets {
            XCTAssertEqual(preset.baseURL.scheme, "https", "\(preset.id): только https")
            XCTAssertFalse(preset.defaultModel.isEmpty)
            XCTAssertFalse(preset.notes.isEmpty)
            XCTAssertEqual(preset.keyPageURL.scheme, "https")
        }
    }

    func testKnownPresetsExist() {
        XCTAssertNotNil(ProviderCatalog.preset(id: "groq"))
        XCTAssertNotNil(ProviderCatalog.preset(id: "openrouter"))
        XCTAssertNotNil(ProviderCatalog.preset(id: "gemini"))
        XCTAssertNotNil(ProviderCatalog.preset(id: "mistral"))
        XCTAssertNil(ProviderCatalog.preset(id: "unknown-provider"))
    }

    func testDisplayNameFallbacks() {
        XCTAssertEqual(ProviderCatalog.displayName(driverID: ProviderCatalog.onDeviceDriverID), "Apple · на устройстве")
        XCTAssertEqual(ProviderCatalog.displayName(driverID: ProviderCatalog.customDriverID), "Свой сервер")
        XCTAssertEqual(ProviderCatalog.displayName(driverID: "groq"), "Groq")
        XCTAssertEqual(ProviderCatalog.displayName(driverID: "nope"), "nope")
    }

    func testModelChipLabel() {
        let descriptor = ModelDescriptor(driverID: "groq", displayName: "Groq", modelName: "openai/gpt-oss-120b")
        XCTAssertEqual(descriptor.chipLabel, "Groq · openai/gpt-oss-120b")
        let same = ModelDescriptor(driverID: "x", displayName: "Same", modelName: "Same")
        XCTAssertEqual(same.chipLabel, "Same")
    }
}

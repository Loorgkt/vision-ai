import XCTest
@testable import VisionDevEngine

/// ZIP-экспорт: структура архива, CRC32, наличие файлов.
final class ExporterTests: XCTestCase {

    func testCRC32KnownVector() {
        // Стандартный вектор CRC-32 (IEEE): "123456789" → 0xCBF43926.
        let data = Data("123456789".utf8)
        XCTAssertEqual(crc32(data), 0xCBF43926)
    }

    func testExportProducesZipWithEntries() throws {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("export-tests-\(UUID().uuidString)", isDirectory: true)
        defer { try? FileManager.default.removeItem(at: root) }
        let store = ProjectStore(rootDirectory: root)
        let project = try store.createProject(name: "Экспорт", kind: .website)

        let zip = try ProjectExporter.exportZip(project: project)
        XCTAssertGreaterThan(zip.count, 100)

        // Сигнатура локального заголовка в начале.
        XCTAssertEqual(zip[0], 0x50)
        XCTAssertEqual(zip[1], 0x4B)

        let asString = String(decoding: zip, as: UTF8.self)
        XCTAssertTrue(asString.contains("index.html"))
        XCTAssertTrue(asString.contains("styles.css"))
        XCTAssertTrue(asString.contains("manifest.json"))

        // EOCD-подпись (PK\x05\x06) в хвосте.
        let eocd = Data([0x50, 0x4B, 0x05, 0x06])
        XCTAssertNotNil(zip.range(of: eocd, options: .backwards))
    }

    func testExportedManifestIsDecodable() throws {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("export-manifest-\(UUID().uuidString)", isDirectory: true)
        defer { try? FileManager.default.removeItem(at: root) }
        let store = ProjectStore(rootDirectory: root)
        let project = try store.createProject(name: "Манифест", kind: .python)

        let zip = try ProjectExporter.exportZip(project: project)
        // Ищем фрагмент JSON манифеста в архиве (метод store — данные не сжаты).
        let text = String(decoding: zip, as: UTF8.self)
        XCTAssertTrue(text.contains("\"kind\""))
        XCTAssertTrue(text.contains("python"))
    }

    func testExportIncludesAllProjectFiles() throws {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("export-all-\(UUID().uuidString)", isDirectory: true)
        defer { try? FileManager.default.removeItem(at: root) }
        let store = ProjectStore(rootDirectory: root)
        let project = try store.createProject(name: "Полный", kind: .game)
        try store.saveFile(projectID: project.manifest.id, path: "extra/level.txt", content: "L1")

        let updated = try store.loadProject(id: project.manifest.id)
        let zip = try ProjectExporter.exportZip(project: updated)
        let text = String(decoding: zip, as: UTF8.self)
        XCTAssertTrue(text.contains("extra/level.txt"))
        XCTAssertTrue(text.contains("game.js"))
    }
}

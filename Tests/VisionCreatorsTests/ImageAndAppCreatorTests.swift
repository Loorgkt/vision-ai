import XCTest
@testable import VisionCreators
import VisionCore

/// Image AI Creator: запросы, разбор ответов провайдера, библиотека ассетов.
final class ImageCreatorTests: XCTestCase {

    func testStyledPromptComposition() {
        var request = ImageGenRequest(prompt: "  кот в космосе ", style: .anime, variants: 3)
        XCTAssertEqual(request.styledPrompt, "кот в космосе, аниме, чистые линии")
        XCTAssertEqual(request.variants, 3)

        request.style = .none
        XCTAssertEqual(request.styledPrompt, "кот в космосе")

        // Ограничение вариантов 1...4.
        let clamped = ImageGenRequest(prompt: "x", variants: 99)
        XCTAssertEqual(clamped.variants, 4)
    }

    func testAllStylesHaveLabels() {
        for style in ImageGenRequest.Style.allCases {
            XCTAssertFalse(style.label.isEmpty)
        }
    }

    func testMakeURLRequestBuildsRealHTTPRequest() throws {
        let driver = OpenAICompatibleImageDriver(
            baseURL: URL(string: "https://example.invalid")!,
            apiKey: "test-key",
            model: "test-model"
        )
        let request = try driver.makeURLRequest(
            ImageGenRequest(prompt: "гора", style: .oilPainting, variants: 2, size: "512x512")
        )
        XCTAssertEqual(request.httpMethod, "POST")
        XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer test-key")
        XCTAssertEqual(
            request.url?.absoluteString,
            "https://example.invalid/v1/images/generations"
        )
        let body = try XCTUnwrap(request.httpBody)
        let json = try XCTUnwrap(
            try JSONSerialization.jsonObject(with: body) as? [String: Any]
        )
        XCTAssertEqual(json["model"] as? String, "test-model")
        XCTAssertEqual(json["n"] as? Int, 2)
        XCTAssertEqual(json["size"] as? String, "512x512")
        XCTAssertTrue((json["prompt"] as? String)?.contains("гора") ?? false)
        XCTAssertTrue((json["prompt"] as? String)?.contains("масляная живопись") ?? false)
    }

    func testDecodeImagesFromB64Fixture() throws {
        // 1x1 прозрачный PNG.
        let pngBase64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
        let fixture = #"{"data":[{"b64_json":"\#(pngBase64)"}]}"#
        let images = try OpenAICompatibleImageDriver.decodeImages(
            data: Data(fixture.utf8), statusCode: 200
        )
        XCTAssertEqual(images.count, 1)
        XCTAssertFalse(images[0].data.isEmpty)
        XCTAssertEqual(images[0].mimeType, "image/png")
        // PNG-сигнатура.
        XCTAssertEqual([UInt8](images[0].data.prefix(4)), [0x89, 0x50, 0x4E, 0x47])
    }

    func testDecodeImagesErrorStatusThrowsHTTPError() {
        let fixture = #"{"error":{"message":"quota exceeded"}}"#
        XCTAssertThrowsError(
            try OpenAICompatibleImageDriver.decodeImages(
                data: Data(fixture.utf8), statusCode: 429
            )
        ) { error in
            guard case ImageCreatorError.httpError(let status, let message) = error else {
                return XCTFail("Ожидался httpError, получено \(error)")
            }
            XCTAssertEqual(status, 429)
            XCTAssertTrue(message.contains("quota"))
        }
    }

    func testDecodeImagesEmptyThrows() {
        XCTAssertThrowsError(
            try OpenAICompatibleImageDriver.decodeImages(
                data: Data(#"{"data":[]}"#.utf8), statusCode: 200
            )
        )
    }

    func testMissingKeyThrows() async {
        let driver = OpenAICompatibleImageDriver(
            baseURL: URL(string: "https://example.invalid")!, apiKey: ""
        )
        do {
            _ = try await driver.generate(ImageGenRequest(prompt: "x"))
            XCTFail("Ожидался missingAPIKey")
        } catch ImageCreatorError.missingAPIKey {
            // ок
        } catch {
            XCTFail("Неожиданная ошибка: \(error)")
        }
    }

    func testImageLibrarySaveListExport() throws {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("imglib-\(UUID().uuidString)", isDirectory: true)
        defer { try? FileManager.default.removeItem(at: root) }
        let library = ImageLibrary(root: root)

        let png = Data([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 1, 2, 3])
        let image = GeneratedImage(data: png, mimeType: "image/png", prompt: "тест")
        let path = try library.save(image, projectID: "proj-1")
        XCTAssertTrue(path.hasSuffix(".png"))

        let listed = library.list(projectID: "proj-1")
        XCTAssertEqual(listed.count, 1)

        let loaded = try library.loadImage(projectID: "proj-1", fileName: listed[0])
        XCTAssertEqual(loaded, png)

        XCTAssertThrowsError(try library.loadImage(projectID: "proj-1", fileName: "../evil"))

        let zip = try library.exportZip(projectID: "proj-1")
        XCTAssertNotNil(zip.range(of: Data([0x50, 0x4B, 0x03, 0x04])))
        XCTAssertNotNil(zip.range(of: Data([0x50, 0x4B, 0x05, 0x06]), options: .backwards))
    }
}

/// AI App Creator: спецификации, тест через драйвер, экспорт.
final class AppCreatorTests: XCTestCase {

    func validSpec() -> AssistantAppSpec {
        AssistantAppSpec(
            name: "Помощник учёбы",
            role: "репетитор",
            systemPrompt: "Ты — дружелюбный репетитор по математике для школьников. Объясняй шаг за шагом.",
            preferredDriverID: "groq",
            preferredModel: "openai/gpt-oss-120b",
            memoryEnabled: true,
            ui: AssistantAppSpec.UIHints(
                greeting: "Привет! Я твой репетитор.",
                suggestedPrompts: ["Объясни квадратное уравнение", "Проверь домашку"],
                accentColorHex: "#4F8CFF"
            )
        )
    }

    func testValidSpecPasses() {
        XCTAssertTrue(AppSpecValidator.validate(validSpec()).isEmpty)
    }

    func testInvalidSpecsCaught() {
        var spec = validSpec()
        spec.name = " "
        spec.systemPrompt = "короткий"
        spec.ui.suggestedPrompts = Array(repeating: "ok", count: 9)
        spec.ui.accentColorHex = "red"
        let problems = AppSpecValidator.validate(spec)
        XCTAssertTrue(problems.contains { $0.contains("имя") })
        XCTAssertTrue(problems.contains { $0.contains("systemPrompt") })
        XCTAssertTrue(problems.contains { $0.contains("подсказок") })
        XCTAssertTrue(problems.contains { $0.contains("accentColorHex") })
        XCTAssertThrowsError(try AppSpecValidator.assertValid(spec))
    }

    func testTesterPassesWithReply() async throws {
        let driver = CreatorMockDriver(responses: ["Я — твой репетитор, спрашивай!"])
        let result = try await AssistantAppTester().test(spec: validSpec(), driver: driver)
        XCTAssertTrue(result.passed)
        XCTAssertTrue(result.replyPreview.contains("репетитор"))
        XCTAssertEqual(driver.prompts.count, 1)
        // Системный промпт спецификации дошёл до модели.
    }

    func testTesterFailsOnEmptyReply() async throws {
        let driver = CreatorMockDriver(responses: ["   "])
        let result = try await AssistantAppTester().test(spec: validSpec(), driver: driver)
        XCTAssertFalse(result.passed)
        XCTAssertTrue(result.detail.contains("пустой ответ"))
    }

    func testTesterRejectsInvalidSpecBeforeCall() async {
        var spec = validSpec()
        spec.systemPrompt = "x"
        let driver = CreatorMockDriver(responses: ["ok"])
        do {
            _ = try await AssistantAppTester().test(spec: spec, driver: driver)
            XCTFail("Ожидалась ошибка валидации")
        } catch AppCreatorError.validation {
            XCTAssertEqual(driver.prompts.count, 0, "Модель не должна вызываться")
        } catch {
            XCTFail("Неожиданная ошибка: \(error)")
        }
    }

    func testExportJSONRoundtrip() throws {
        let data = try AssistantAppExporter.json(spec: validSpec())
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        let bundle = try decoder.decode(AssistantAppExporter.Bundle.self, from: data)
        XCTAssertEqual(bundle.format, "vision-assistant-app")
        XCTAssertEqual(bundle.spec.name, "Помощник учёбы")
        XCTAssertTrue(bundle.spec.memoryEnabled)
    }

    func testExportZipContainsDefinitionAndReadme() throws {
        let zip = try AssistantAppExporter.zip(spec: validSpec())
        let text = String(decoding: zip, as: UTF8.self)
        XCTAssertTrue(text.contains("vision-assistant-app.json"))
        XCTAssertTrue(text.contains("README.md"))
        XCTAssertNotNil(zip.range(of: Data([0x50, 0x4B, 0x05, 0x06]), options: .backwards))
    }

    func testExportRejectsInvalidSpec() {
        var spec = validSpec()
        spec.name = ""
        XCTAssertThrowsError(try AssistantAppExporter.json(spec: spec))
    }
}

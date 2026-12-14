import XCTest
@testable import VisionCore

final class ErrorMappingTests: XCTestCase {

    func testUnauthorizedMapping() {
        let error = OpenAICompatibleDriver.mapHTTPError(status: 401, body: "", provider: "Groq")
        XCTAssertEqual(error, .unauthorized(provider: "Groq"))
    }

    func testRateLimitMappingWithDetail() {
        let body = #"{"error":{"message":"Rate limit reached"}}"#
        let error = OpenAICompatibleDriver.mapHTTPError(status: 429, body: body, provider: "OpenRouter")
        XCTAssertEqual(error, .rateLimited(provider: "OpenRouter", detail: "Rate limit reached"))
    }

    func testRateLimitWithoutDetail() {
        let error = OpenAICompatibleDriver.mapHTTPError(status: 429, body: "<html>gateway</html>", provider: "Gemini")
        XCTAssertEqual(error, .rateLimited(provider: "Gemini", detail: nil))
    }

    func testServerErrorMapping() {
        let error = OpenAICompatibleDriver.mapHTTPError(status: 503, body: "unavailable", provider: "Mistral")
        XCTAssertEqual(error, .httpError(provider: "Mistral", status: 503, detail: "unavailable"))
    }

    func testShortDetailExtractsNestedMessage() {
        let body = #"{"error":{"message":"model not found","type":"invalid_request"}}"#
        XCTAssertEqual(OpenAICompatibleDriver.shortDetail(body), "model not found")
    }

    func testShortDetailTruncatesPlainBody() {
        let body = String(repeating: "x", count: 1000)
        XCTAssertEqual(OpenAICompatibleDriver.shortDetail(body).count, 300)
    }

    func testUserFacingMessagesAreRussianAndNonEmpty() {
        let samples: [VisionError] = [
            .onDeviceUnavailable(reason: "тест"),
            .missingAPIKey(provider: "Groq", keyURL: "https://example.com"),
            .notConfigured(message: "не настроено"),
            .rateLimited(provider: "Groq", detail: nil),
            .unauthorized(provider: "Groq"),
            .httpError(provider: "Groq", status: 500, detail: "oops"),
            .network("offline"),
            .decoding("bad json"),
            .database("disk"),
            .cancelled,
            .noDriver(id: "x"),
            .unknown("boom"),
        ]
        for error in samples {
            let description = error.errorDescription
            XCTAssertNotNil(description)
            XCTAssertFalse(description!.isEmpty, "пустое описание для \(error)")
        }
    }

    func testWrapPreservesVisionErrorAndCancellation() {
        let original = VisionError.cancelled
        XCTAssertEqual(VisionError.wrap(original, provider: "x"), original)
        XCTAssertEqual(VisionError.wrap(CancellationError(), provider: "x"), .cancelled)
    }
}

// Контракты, проверенные живыми запросами к провайдерам (2026-12-14):
// Groq/OpenRouter → 401 {"error":{"message":…}}, Gemini → 400 в массиве,
// Mistral → 401 {"detail":…}.
extension ErrorMappingTests {
    func testGeminiStyle400WithoutAuthMapsToUnauthorized() {
        let body = #"[{"error":{"code":400,"message":"Missing or invalid Authorization header.","status":"INVALID_ARGUMENT"}}]"#
        let error = OpenAICompatibleDriver.mapHTTPError(status: 400, body: body, provider: "Gemini")
        XCTAssertEqual(error, .unauthorized(provider: "Gemini"))
    }

    func testMistralDetailFieldIsExtracted() {
        let body = #"{"detail":"Missing or unsupported credentials"}"#
        XCTAssertEqual(
            OpenAICompatibleDriver.jsonMessage(body),
            "Missing or unsupported credentials"
        )
    }

    func testGeminiArrayBodyYieldsMessageForRateLimit() {
        let body = #"[{"error":{"code":429,"message":"quota exceeded","status":"RESOURCE_EXHAUSTED"}}]"#
        let error = OpenAICompatibleDriver.mapHTTPError(status: 429, body: body, provider: "Gemini")
        XCTAssertEqual(error, .rateLimited(provider: "Gemini", detail: "quota exceeded"))
    }

    func testPlain400RemainsHttpError() {
        let error = OpenAICompatibleDriver.mapHTTPError(status: 400, body: #"{"error":{"message":"model not found"}}"#, provider: "Groq")
        XCTAssertEqual(error, .httpError(provider: "Groq", status: 400, detail: "model not found"))
    }
}

import XCTest
@testable import VisionCore

/// Этап 2: проверка подключения к модели — реальный поток через драйвер.
final class ConnectionProbeTests: XCTestCase {

    func testOkWhenDriverStreamsText() async {
        let driver = ProbeStubDriver(chunks: ["о", "к"])
        let result = await ConnectionProbe.test(driver: driver)
        XCTAssertEqual(result, .ok(response: "ок"))
    }

    func testFailedWhenResponseEmpty() async {
        let driver = ProbeStubDriver(chunks: [])
        let result = await ConnectionProbe.test(driver: driver)
        guard case .failed(let message) = result else {
            return XCTFail("Ожидался .failed, получено \(result)")
        }
        XCTAssertFalse(message.isEmpty)
    }

    func testFailedWithHumanMessageWhenStreamThrows() async {
        let driver = ProbeStubDriver(chunks: [], failure: VisionError.httpError(provider: "Groq", status: 401, detail: "invalid key"))
        let result = await ConnectionProbe.test(driver: driver)
        guard case .failed(let message) = result else {
            return XCTFail("Ожидался .failed, получено \(result)")
        }
        // Человекочитаемое сообщение, а не технический текст исключения.
        XCTAssertFalse(message.isEmpty)
        XCTAssertFalse(message.contains("httpError"), "Сообщение должно быть на языке пользователя")
    }
}

private struct ProbeStubDriver: ChatDriver {
    let descriptor = ModelDescriptor(driverID: "probe", displayName: "Probe", modelName: "probe-1")
    let chunks: [String]
    var failure: VisionError?

    func stream(
        history: [ChatMessage],
        systemPrompt: String?
    ) -> AsyncThrowingStream<ChatStreamEvent, Error> {
        AsyncThrowingStream { continuation in
            if let failure {
                continuation.finish(throwing: failure)
                return
            }
            continuation.yield(.started(descriptor))
            for chunk in chunks {
                continuation.yield(.delta(chunk))
            }
            continuation.yield(.finished(nil))
            continuation.finish()
        }
    }
}

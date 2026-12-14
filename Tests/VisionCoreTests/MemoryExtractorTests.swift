import XCTest
@testable import VisionCore

/// Этап 2: извлечение долговровременных фактов моделью + сборка контекста промпта.
final class MemoryExtractorTests: XCTestCase {

    // MARK: - Разбор ответа модели

    func testParsePlainArray() {
        let facts = MemoryExtractor.parseFacts(from: #"["Любит кофе", "Проект: VISION AI"]"#)
        XCTAssertEqual(facts, ["Любит кофе", "Проект: VISION AI"])
    }

    func testParseFencedArray() {
        let raw = """
        ```json
        ["Живёт в Таллине"]
        ```
        """
        XCTAssertEqual(MemoryExtractor.parseFacts(from: raw), ["Живёт в Таллине"])
    }

    func testParseObjectWithFactsKey() {
        let facts = MemoryExtractor.parseFacts(from: #"{"facts": ["Имя — Алиса"]}"#)
        XCTAssertEqual(facts, ["Имя — Алиса"])
    }

    func testParseArrayEmbeddedInProse() {
        let raw = "Вот факты: [\"Факт один\", \"Факт два\"]. Готово."
        XCTAssertEqual(MemoryExtractor.parseFacts(from: raw), ["Факт один", "Факт два"])
    }

    func testParseGarbageReturnsEmpty() {
        XCTAssertTrue(MemoryExtractor.parseFacts(from: "просто текст без массива").isEmpty)
        XCTAssertTrue(MemoryExtractor.parseFacts(from: "").isEmpty)
        XCTAssertTrue(MemoryExtractor.parseFacts(from: #"[1, 2, 3]"#).isEmpty, "Не-строки отбрасываются")
    }

    func testParseDropsOversizedAndWhitespaceEntries() {
        let long = String(repeating: "а", count: 501)
        let facts = MemoryExtractor.parseFacts(from: #"[" ", "\#(long)", "нормальный"]"#)
        XCTAssertEqual(facts, ["нормальный"])
    }

    // MARK: - Политика извлечения

    func testShouldExtractPolicy() {
        XCTAssertTrue(MemoryExtractor.shouldExtract(userMessageCount: 3, enabled: true))
        XCTAssertTrue(MemoryExtractor.shouldExtract(userMessageCount: 6, enabled: true))
        XCTAssertFalse(MemoryExtractor.shouldExtract(userMessageCount: 1, enabled: true))
        XCTAssertFalse(MemoryExtractor.shouldExtract(userMessageCount: 4, enabled: true))
        XCTAssertFalse(MemoryExtractor.shouldExtract(userMessageCount: 3, enabled: false))
        XCTAssertFalse(MemoryExtractor.shouldExtract(userMessageCount: 0, enabled: true))
    }

    // MARK: - Извлечение через драйвер

    func testExtractJoinsStreamedDeltas() async throws {
        let recorder = PromptRecorder()
        let driver = StubDriver(
            recorder: recorder,
            chunks: ["[\"Факт ", "из потока\"]"]
        )
        let messages = [
            ChatMessage(conversationID: "c1", role: .user, content: "Меня зовут Алиса"),
            ChatMessage(conversationID: "c1", role: .assistant, content: "Приятно познакомиться!"),
        ]

        let facts = try await MemoryExtractor.extract(messages: messages, driver: driver)

        XCTAssertEqual(facts, ["Факт из потока"])
        XCTAssertEqual(recorder.systemPrompt, MemoryExtractor.extractionSystemPrompt)
        XCTAssertEqual(recorder.history.count, 2, "История передаётся модели целиком")
    }

    func testExtractEmptyMessagesReturnsEmptyWithoutCallingDriver() async throws {
        let driver = StubDriver(recorder: PromptRecorder(), chunks: ["[\"x\"]"])
        let facts = try await MemoryExtractor.extract(messages: [], driver: driver)
        XCTAssertTrue(facts.isEmpty)
    }

    // MARK: - Сохранение с дедупликацией

    func testStoreSkipsDuplicates() throws {
        let db = try SQLiteDB(path: ":memory:")
        let store = MemoryStore(db: db)

        let stored1 = try MemoryExtractor.store(["Любит кофе", "Проект VISION AI"], into: store)
        let stored2 = try MemoryExtractor.store(["любит кофе!", "Новый факт"], into: store)

        XCTAssertEqual(stored1, 2)
        XCTAssertEqual(stored2, 1, "Дубликат «Любит кофе» не сохраняется повторно")
        XCTAssertEqual(try store.count(), 3)
    }

    // MARK: - Контекст промпта

    func testChatSystemPromptNilWhenNothingToPass() {
        XCTAssertNil(MemoryContext.chatSystemPrompt(facts: []))
        XCTAssertNil(MemoryContext.chatSystemPrompt(facts: ["  "], base: nil))
        XCTAssertNil(MemoryContext.chatSystemPrompt(facts: [], base: "  "))
    }

    func testChatSystemPromptContainsFactsAndBase() {
        let prompt = MemoryContext.chatSystemPrompt(
            facts: ["Любит кофе", "Проект VISION AI"],
            base: "Ты — VISION AI."
        )
        XCTAssertNotNil(prompt)
        XCTAssertTrue(prompt!.hasPrefix("Ты — VISION AI."))
        XCTAssertTrue(prompt!.contains("- Любит кофе"))
        XCTAssertTrue(prompt!.contains("- Проект VISION AI"))
        XCTAssertTrue(prompt!.contains("Долговременная память"))
    }

    func testChatSystemPromptLimitsFacts() {
        let many = (1...30).map { "Факт \($0)" }
        let prompt = MemoryContext.chatSystemPrompt(facts: many)
        XCTAssertNotNil(prompt)
        XCTAssertTrue(prompt!.contains("- Факт 20"))
        XCTAssertFalse(prompt!.contains("- Факт 21"), "Лимит — 20 фактов")
    }
}

// MARK: - Тестовые дублёры

/// Запоминает, что ушло в драйвер (systemPrompt и историю).
private final class PromptRecorder: @unchecked Sendable {
    var systemPrompt: String?
    var history: [ChatMessage] = []
}

/// Драйвер-заглушка: отдаёт заранее заданные куски ответа.
private struct StubDriver: ChatDriver {
    let descriptor = ModelDescriptor(driverID: "stub", displayName: "Stub", modelName: "stub-1")
    let recorder: PromptRecorder
    let chunks: [String]

    func stream(
        history: [ChatMessage],
        systemPrompt: String?
    ) -> AsyncThrowingStream<ChatStreamEvent, Error> {
        recorder.systemPrompt = systemPrompt
        recorder.history = history
        return AsyncThrowingStream { continuation in
            continuation.yield(.started(descriptor))
            for chunk in chunks {
                continuation.yield(.delta(chunk))
            }
            continuation.yield(.finished(nil))
            continuation.finish()
        }
    }
}

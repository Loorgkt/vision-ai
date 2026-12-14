import XCTest
@testable import VisionCore

final class ConversationRepositoryTests: XCTestCase {
    private var dbPath: String!
    private var db: SQLiteDB!
    private var repo: ConversationRepository!

    override func setUpWithError() throws {
        dbPath = FileManager.default.temporaryDirectory
            .appendingPathComponent("vision-tests-\(UUID().uuidString).db")
            .path
        db = try SQLiteDB(path: dbPath)
        repo = ConversationRepository(db: db)
    }

    override func tearDownWithError() throws {
        db = nil
        repo = nil
        for suffix in ["", "-wal", "-shm"] {
            try? FileManager.default.removeItem(atPath: dbPath + suffix)
        }
    }

    func testCreateAndListConversations() throws {
        let first = try repo.createConversation(title: "Первый")
        Thread.sleep(forTimeInterval: 0.01)
        let second = try repo.createConversation(title: "Второй")

        let list = try repo.conversations()
        XCTAssertEqual(list.count, 2)
        XCTAssertEqual(list.first?.id, second.id, "сортировка: свежие сверху")
        XCTAssertEqual(list.last?.id, first.id)
    }

    func testAppendAndReadMessages() throws {
        let conversation = try repo.createConversation(title: "Диалог")
        try repo.appendMessage(
            ChatMessage(conversationID: conversation.id, role: .user, content: "Привет")
        )
        Thread.sleep(forTimeInterval: 0.01)
        try repo.appendMessage(
            ChatMessage(
                conversationID: conversation.id,
                role: .assistant,
                content: "Здравствуйте!",
                driverID: "ondevice",
                modelName: "Foundation Model"
            )
        )

        let messages = try repo.messages(conversationID: conversation.id)
        XCTAssertEqual(messages.count, 2)
        XCTAssertEqual(messages[0].role, .user)
        XCTAssertEqual(messages[0].content, "Привет")
        XCTAssertEqual(messages[1].role, .assistant)
        XCTAssertEqual(messages[1].driverID, "ondevice")
        XCTAssertEqual(messages[1].modelName, "Foundation Model")
    }

    func testHistoryPersistsAcrossReopen() throws {
        // Первое «открытие» приложения
        let conversation = try repo.createConversation(title: "Сохранить")
        try repo.appendMessage(
            ChatMessage(conversationID: conversation.id, role: .user, content: "Важный факт: мне нравится тёмная тема")
        )
        db = nil
        repo = nil

        // Второе «открытие» — данные на месте
        let reopenedDB = try SQLiteDB(path: dbPath)
        let reopenedRepo = ConversationRepository(db: reopenedDB)
        let list = try reopenedRepo.conversations()
        XCTAssertEqual(list.count, 1)
        let messages = try reopenedRepo.messages(conversationID: list[0].id)
        XCTAssertEqual(messages.count, 1)
        XCTAssertTrue(messages[0].content.contains("тёмная тема"))
    }

    func testDeleteConversationRemovesMessages() throws {
        let conversation = try repo.createConversation(title: "Удалить")
        try repo.appendMessage(ChatMessage(conversationID: conversation.id, role: .user, content: "x"))
        try repo.deleteConversation(id: conversation.id)

        XCTAssertTrue(try repo.conversations().isEmpty)
        XCTAssertTrue(try repo.messages(conversationID: conversation.id).isEmpty)
    }

    func testRenameAndTouch() throws {
        let conversation = try repo.createConversation(title: "Старое имя")
        try repo.renameConversation(id: conversation.id, title: "Новое имя")
        let updated = try repo.conversation(id: conversation.id)
        XCTAssertEqual(updated?.title, "Новое имя")
    }

    func testUpdateMessageContent() throws {
        let conversation = try repo.createConversation(title: "Правка")
        let message = ChatMessage(conversationID: conversation.id, role: .assistant, content: "черновик")
        try repo.appendMessage(message)
        try repo.updateMessageContent(id: message.id, content: "готовый ответ")
        let messages = try repo.messages(conversationID: conversation.id)
        XCTAssertEqual(messages.first?.content, "готовый ответ")
    }

    func testMessageCount() throws {
        let conversation = try repo.createConversation(title: "Счётчик")
        XCTAssertEqual(try repo.messageCount(conversationID: conversation.id), 0)
        try repo.appendMessage(ChatMessage(conversationID: conversation.id, role: .user, content: "1"))
        try repo.appendMessage(ChatMessage(conversationID: conversation.id, role: .assistant, content: "2"))
        XCTAssertEqual(try repo.messageCount(conversationID: conversation.id), 2)
    }
}

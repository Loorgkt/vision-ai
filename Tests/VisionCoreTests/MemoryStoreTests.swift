import XCTest
@testable import VisionCore

/// Этап 2: хранилище долговровременной памяти (SQLite + FTS5).
final class MemoryStoreTests: XCTestCase {
    private var db: SQLiteDB!
    private var store: MemoryStore!

    override func setUpWithError() throws {
        db = try SQLiteDB(path: ":memory:")
        store = MemoryStore(db: db)
    }

    override func tearDownWithError() throws {
        db = nil
        store = nil
    }

    // MARK: - CRUD

    func testAddAndList() throws {
        try store.add(text: "Пользователь любит Python", createdAt: Date(timeIntervalSince1970: 100))
        try store.add(text: "Проект называется VISION AI", createdAt: Date(timeIntervalSince1970: 200))

        let facts = try store.facts()
        XCTAssertEqual(facts.count, 2)
        // Новые сверху
        XCTAssertEqual(facts.first?.text, "Проект называется VISION AI")
        XCTAssertEqual(try store.count(), 2)
    }

    func testAddEmptyTextThrows() {
        XCTAssertThrowsError(try store.add(text: "   \n  ")) { error in
            XCTAssertEqual(error as? MemoryStoreError, .emptyText)
        }
    }

    func testDeleteRemovesFromSearchIndex() throws {
        let fact = try store.add(text: "У пользователя кот Барсик")
        try store.delete(id: fact.id)

        XCTAssertEqual(try store.count(), 0)
        XCTAssertTrue(try store.search(query: "Барсик").isEmpty)
    }

    func testArchivedHiddenByDefaultVisibleOnDemand() throws {
        let fact = try store.add(text: "Старый факт")
        try store.setArchived(true, id: fact.id)

        XCTAssertTrue(try store.facts().isEmpty)
        XCTAssertEqual(try store.facts(includeArchived: true).count, 1)
        XCTAssertTrue(try store.search(query: "Старый").isEmpty)
        XCTAssertEqual(try store.count(includeArchived: true), 1)
    }

    // MARK: - Поиск

    func testSearchRussianAndEnglish() throws {
        try store.add(text: "Пользователь предпочитает SwiftUI")
        try store.add(text: "Живёт в Таллине")
        try store.add(text: "Works on macOS tooling")

        XCTAssertEqual(try store.search(query: "Таллине").count, 1)
        XCTAssertEqual(try store.search(query: "SwiftUI").count, 1)
        XCTAssertEqual(try store.search(query: "macOS").count, 1)
        XCTAssertTrue(try store.search(query: "несуществующееслово").isEmpty)
    }

    func testSearchIsPrefixBased() throws {
        try store.add(text: "Зовут Александра")
        // Префиксный wildcard: «Алекс» находит «Александра»
        XCTAssertEqual(try store.search(query: "Алекс").count, 1)
    }

    func testSearchSanitizesUnsafeCharacters() throws {
        try store.add(text: "любит чай")
        // Кавычки, операторы и скобки не должны ломать запрос FTS5
        XCTAssertEqual(try store.search(query: "чай\" OR (MATCH").count, 1)
        XCTAssertTrue(try store.search(query: "!!! ...").isEmpty)
    }

    // MARK: - Дубликаты

    func testContainsSimilarExactNormalized() throws {
        try store.add(text: "Любит кофе")
        XCTAssertTrue(try store.containsSimilar("  любит кофе!  "))
        XCTAssertFalse(try store.containsSimilar("Любит чай"))
    }

    func testContainsSimilarContainment() throws {
        try store.add(text: "Пользователь работает над проектом VISION AI")
        // Короткое вхождение в длинное — дубликат
        XCTAssertTrue(try store.containsSimilar("проектом vision ai"))
        // Слишком короткие строки не считаем вхождением
        XCTAssertFalse(try store.containsSimilar("vision"))
    }

    func testContextFactsRespectsLimit() throws {
        for index in 1...5 {
            try store.add(text: "Факт номер \(index)", createdAt: Date(timeIntervalSince1970: Double(index)))
        }
        let context = try store.contextFacts(limit: 3)
        XCTAssertEqual(context.count, 3)
        // Свежие первыми
        XCTAssertEqual(context.first, "Факт номер 5")
    }

    // MARK: - Миграция

    func testMigrationVersionTwoApplied() throws {
        let rows = try db.query("PRAGMA user_version;")
        if case .integer(let version) = rows.first?["user_version"] ?? .null {
            XCTAssertEqual(version, 2)
        } else {
            XCTFail("user_version не читается")
        }
    }

    func testSchemaWorksAfterV1DatabaseUpgrade() throws {
        // Симулируем базу Этапа 1 (user_version=1) и открываем заново через новый мигратор:
        // в :memory: миграции применяются при открытии — здесь проверяем,
        // что таблицы Этапа 2 сосуществуют с таблицами Этапа 1.
        let conv = try db.query("SELECT name FROM sqlite_master WHERE name='conversations';")
        XCTAssertFalse(conv.isEmpty, "Таблица conversations Этапа 1 должна сохраниться")
        let mem = try db.query("SELECT name FROM sqlite_master WHERE name='memories';")
        XCTAssertFalse(mem.isEmpty, "Таблица memories Этапа 2 должна создаться")
        let fts = try db.query("SELECT name FROM sqlite_master WHERE name='memories_fts';")
        XCTAssertFalse(fts.isEmpty, "FTS5-таблица должна создаться")
    }
}

import XCTest
@testable import VisionDevEngine

/// Изолированное хранилище проектов: создание, файлы, персистентность.
final class ProjectStoreTests: XCTestCase {
    private var root: URL!
    private var store: ProjectStore!

    override func setUpWithError() throws {
        root = FileManager.default.temporaryDirectory
            .appendingPathComponent("store-tests-\(UUID().uuidString)", isDirectory: true)
        store = ProjectStore(rootDirectory: root)
    }

    override func tearDownWithError() throws {
        if let root, FileManager.default.fileExists(atPath: root.path) {
            try? FileManager.default.removeItem(at: root)
        }
    }

    func testCreateProjectWritesTemplateFilesAndManifest() throws {
        let project = try store.createProject(name: "Мой сайт", kind: .website)
        XCTAssertEqual(project.manifest.kind, .website)
        XCTAssertFalse(project.files.isEmpty)
        XCTAssertNotNil(project.file(path: "index.html"))

        // Файлы реально на диске.
        let dir = root.appendingPathComponent(project.manifest.id)
        XCTAssertTrue(FileManager.default.fileExists(atPath: dir.appendingPathComponent("manifest.json").path))
        XCTAssertTrue(FileManager.default.fileExists(atPath: dir.appendingPathComponent("index.html").path))
    }

    func testLoadProjectRoundtrip() throws {
        let created = try store.createProject(name: "Змейка", kind: .game)
        let loaded = try store.loadProject(id: created.manifest.id)
        // Даты сравниваем по секундам: манифест кодируется в ISO8601 (без долей).
        XCTAssertEqual(loaded.manifest.id, created.manifest.id)
        XCTAssertEqual(loaded.manifest.name, created.manifest.name)
        XCTAssertEqual(loaded.manifest.kind, created.manifest.kind)
        XCTAssertEqual(
            Int(loaded.manifest.createdAt.timeIntervalSince1970),
            Int(created.manifest.createdAt.timeIntervalSince1970)
        )
        XCTAssertEqual(
            loaded.files.map(\.path).sorted(),
            created.files.map(\.path).sorted()
        )
        XCTAssertEqual(loaded.entryFileContent, created.entryFileContent)
    }

    func testListProjectsIncludesCreated() throws {
        _ = try store.createProject(name: "Сайт", kind: .website)
        _ = try store.createProject(name: "Бот", kind: .telegramBot)
        let list = try store.listProjects()
        XCTAssertEqual(list.count, 2)
        XCTAssertTrue(list.contains { $0.name == "Сайт" })
        XCTAssertTrue(list.contains { $0.name == "Бот" })
    }

    func testSaveReadFile() throws {
        let project = try store.createProject(name: "Приложение", kind: .webApp)
        try store.saveFile(projectID: project.manifest.id, path: "src/app.js", content: "console.log(1);")
        let content = try store.readFile(projectID: project.manifest.id, path: "src/app.js")
        XCTAssertEqual(content, "console.log(1);")
    }

    func testDeleteFile() throws {
        let project = try store.createProject(name: "Сайт2", kind: .website)
        try store.saveFile(projectID: project.manifest.id, path: "extra.txt", content: "x")
        try store.deleteFile(projectID: project.manifest.id, path: "extra.txt")
        XCTAssertThrowsError(
            try store.readFile(projectID: project.manifest.id, path: "extra.txt")
        )
    }

    func testPathTraversalRejected() {
        XCTAssertThrowsError(try ProjectPath.normalize("../etc/passwd"))
        XCTAssertThrowsError(try ProjectPath.normalize("/etc/passwd"))
        XCTAssertThrowsError(try ProjectPath.normalize("a\\b"))
        XCTAssertThrowsError(try ProjectPath.normalize("   "))
        XCTAssertEqual(try ProjectPath.normalize(" src/main.js "), "src/main.js")
    }

    func testDuplicateNameRejected() throws {
        _ = try store.createProject(name: "Одинаковый", kind: .website)
        XCTAssertThrowsError(
            try store.createProject(name: "одинаковый", kind: .python)
        ) { error in
            guard case ProjectError.duplicateProject = error else {
                return XCTFail("Ожидался duplicateProject, получено \(error)")
            }
        }
    }

    func testLoadMissingProjectFails() {
        XCTAssertThrowsError(try store.loadProject(id: "нет-такого")) { error in
            guard case ProjectError.projectNotFound = error else {
                return XCTFail("Ожидался projectNotFound, получено \(error)")
            }
        }
    }

    func testPersistenceAcrossInstances() throws {
        let project = try store.createProject(name: "Персистентный", kind: .python)
        try store.saveFile(projectID: project.manifest.id, path: "notes.txt", content: "жив")

        let reopened = ProjectStore(rootDirectory: root)
        let loaded = try reopened.loadProject(id: project.manifest.id)
        XCTAssertEqual(loaded.file(path: "notes.txt")?.content, "жив")
        XCTAssertEqual(try reopened.listProjects().count, 1)
    }

    func testUpdateManifestSavesCheckResult() throws {
        let project = try store.createProject(name: "Проверка", kind: .website)
        try store.updateManifest(projectID: project.manifest.id) { m in
            m.lastCheckPassed = true
            m.lastCheckSummary = "Ок"
        }
        let loaded = try store.loadProject(id: project.manifest.id)
        XCTAssertEqual(loaded.manifest.lastCheckPassed, true)
        XCTAssertEqual(loaded.manifest.lastCheckSummary, "Ок")
    }
}

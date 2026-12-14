import XCTest
@testable import VisionDevEngine

/// Шаблоны: каждый тип проекта создаётся и проходит полную проверку.
final class TemplateTests: XCTestCase {
    private var root: URL!
    private var store: ProjectStore!

    override func setUpWithError() throws {
        root = FileManager.default.temporaryDirectory
            .appendingPathComponent("template-tests-\(UUID().uuidString)", isDirectory: true)
        store = ProjectStore(rootDirectory: root)
    }

    override func tearDownWithError() throws {
        if let root, FileManager.default.fileExists(atPath: root.path) {
            try? FileManager.default.removeItem(at: root)
        }
    }

    func testEveryTemplatePassesFullCheck() throws {
        for kind in ProjectKind.allCases {
            let project = try store.createProject(name: "Тест \(kind.rawValue)", kind: kind)
            let report = CheckRunner.run(project: project)
            XCTAssertTrue(
                report.passed,
                "Шаблон \(kind.rawValue) не прошёл проверку: \(report.allFindings)"
            )
            XCTAssertEqual(report.errorCount, 0)
        }
    }

    func testEntryFilePresentForEveryKind() throws {
        for kind in ProjectKind.allCases {
            let project = try store.createProject(name: "Entry \(kind.rawValue)", kind: kind)
            XCTAssertNotNil(
                project.file(path: kind.entryFile),
                "Нет entry-файла \(kind.entryFile) у \(kind.rawValue)"
            )
        }
    }

    func testTemplatesAreUniquePerProjectName() throws {
        let a = Templates.files(for: .website, projectName: "Alpha")
        let b = Templates.files(for: .website, projectName: "Beta")
        XCTAssertEqual(a.count, b.count)
        XCTAssertNotEqual(a.first?.content, b.first?.content, "Имя должно подставляться")
    }

    func testMissingEntryFileFailsStructureCheck() throws {
        var project = try store.createProject(name: "Без Entry", kind: .website)
        project.files.removeAll { $0.path == "index.html" }
        let report = CheckRunner.run(project: project)
        XCTAssertFalse(report.passed)
        XCTAssertTrue(
            report.structureFindings.contains { $0.message.contains("entry-файл") }
        )
    }

    func testSupportsLocalPreviewFlagMatchesKind() {
        XCTAssertTrue(ProjectKind.website.supportsLocalPreview)
        XCTAssertTrue(ProjectKind.webApp.supportsLocalPreview)
        XCTAssertTrue(ProjectKind.game.supportsLocalPreview)
        XCTAssertFalse(ProjectKind.python.supportsLocalPreview)
        XCTAssertFalse(ProjectKind.telegramBot.supportsLocalPreview)
    }
}

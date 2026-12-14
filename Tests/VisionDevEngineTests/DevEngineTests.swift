import XCTest
@testable import VisionDevEngine

/// Фасад движка: полный цикл создания → правок → проверки → экспорта,
/// плюс план изолированного превью.
final class DevEngineTests: XCTestCase {
    private var root: URL!
    private var engine: DevEngine!

    override func setUpWithError() throws {
        root = FileManager.default.temporaryDirectory
            .appendingPathComponent("engine-tests-\(UUID().uuidString)", isDirectory: true)
        engine = DevEngine(store: ProjectStore(rootDirectory: root))
    }

    override func tearDownWithError() throws {
        if let root, FileManager.default.fileExists(atPath: root.path) {
            try? FileManager.default.removeItem(at: root)
        }
    }

    func testFullCycleCreateCheckExport() throws {
        let project = try engine.createProject(name: "Сайт-цикл", kind: .website)
        let outcome = try engine.check(projectID: project.manifest.id)
        XCTAssertTrue(outcome.passed, "\(outcome.report.allFindings)")
        XCTAssertEqual(outcome.backend, "static-checks")

        // Манифест запомнил результат.
        let reloaded = try engine.store.loadProject(id: project.manifest.id)
        XCTAssertEqual(reloaded.manifest.lastCheckPassed, true)

        let zip = try engine.export(projectID: project.manifest.id)
        XCTAssertGreaterThan(zip.count, 100)
    }

    func testApplyBrokenChangeThenFix() throws {
        let project = try engine.createProject(name: "Цикл-ошибок", kind: .website)

        // 1) Ломаем HTML правкой ИИ.
        let broken = """
        ```vision-file path="index.html"
        <!DOCTYPE html>
        <html><body><div>обрыв
        ```
        """
        let applied1 = try engine.applyChanges(projectID: project.manifest.id, responseText: broken)
        XCTAssertEqual(applied1, ["index.html"])

        let badOutcome = try engine.check(projectID: project.manifest.id)
        XCTAssertFalse(badOutcome.passed)
        XCTAssertGreaterThan(badOutcome.report.errorCount, 0)

        // 2) Чиним.
        let fixed = """
        ```vision-file path="index.html"
        <!DOCTYPE html>
        <html><body><div>ок</div></body></html>
        ```
        """
        _ = try engine.applyChanges(projectID: project.manifest.id, responseText: fixed)
        let goodOutcome = try engine.check(projectID: project.manifest.id)
        XCTAssertTrue(goodOutcome.passed, "\(goodOutcome.report.allFindings)")
    }

    func testExportBlockedWhenCheckFails() throws {
        let project = try engine.createProject(name: "Сломанный", kind: .python)
        // Ломаем entry-файл: незакрытая скобка.
        try engine.store.saveFile(
            projectID: project.manifest.id, path: "main.py", content: "def f(:\n    pass\n"
        )
        XCTAssertThrowsError(try engine.export(projectID: project.manifest.id)) { error in
            guard case ProjectError.ioFailure = error else {
                return XCTFail("Ожидался ioFailure(экспорт отклонён), получено \(error)")
            }
        }
        // Явный обход только для служебных нужд — не для пользовательского пути.
        let forced = try engine.export(projectID: project.manifest.id, requirePassedCheck: false)
        XCTAssertGreaterThan(forced.count, 0)
    }

    func testPreviewPlanForWebAndNilForPython() throws {
        let site = try engine.createProject(name: "Сайт-план", kind: .website)
        let plan = try engine.previewPlan(projectID: site.manifest.id)
        XCTAssertNotNil(plan)
        XCTAssertEqual(plan?.entryFile, "index.html")
        XCTAssertEqual(plan?.allowsNetworkAccess, false)
        XCTAssertEqual(plan?.isolatedDirectory, site.manifest.id)
        XCTAssertTrue(plan?.allowedReadPaths.contains("index.html") ?? false)

        let py = try engine.createProject(name: "Питон-план", kind: .python)
        let pyPlan = try engine.previewPlan(projectID: py.manifest.id)
        XCTAssertNil(pyPlan, "У python нет локальной среды на iOS — план не строится")
    }

    func testPreviewPlanNilWhenEntryMissing() throws {
        let project = try engine.createProject(name: "Без индекса", kind: .game)
        try engine.store.deleteFile(projectID: project.manifest.id, path: "index.html")
        let plan = try engine.previewPlan(projectID: project.manifest.id)
        XCTAssertNil(plan)
    }

    func testStaticBackendNotesExplainIsolation() throws {
        let py = try engine.createProject(name: "Заметки", kind: .python)
        let outcome = try engine.check(projectID: py.manifest.id)
        XCTAssertTrue(outcome.notes.contains {
            $0.contains("статическая проверка и экспорт")
        })
        let site = try engine.createProject(name: "Сайт-заметки", kind: .website)
        let webOutcome = try engine.check(projectID: site.manifest.id)
        XCTAssertTrue(webOutcome.notes.contains { $0.contains("WKWebView") })
    }

    func testListShowsCreatedProjects() throws {
        _ = try engine.createProject(name: "Один", kind: .website)
        _ = try engine.createProject(name: "Два", kind: .telegramBot)
        let list = try engine.listProjects()
        XCTAssertEqual(list.count, 2)
    }
}

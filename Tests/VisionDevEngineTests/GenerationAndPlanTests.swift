import XCTest
@testable import VisionDevEngine
import VisionCore

/// Мок-драйвер: отдаёт подготовленные ответы по очереди, пишет промпты.
final class MockDriver: ChatDriver, @unchecked Sendable {
    let descriptor = ModelDescriptor(driverID: "mock", displayName: "Mock", modelName: "mock-1")
    private let lock = NSLock()
    private var queue: [String]
    private(set) var prompts: [String] = []

    init(responses: [String]) {
        self.queue = responses
    }

    func stream(
        history: [ChatMessage], systemPrompt: String?
    ) -> AsyncThrowingStream<ChatStreamEvent, Error> {
        let prompt = history.last?.content ?? ""
        lock.lock()
        prompts.append(prompt)
        let response = queue.isEmpty ? "" : queue.removeFirst()
        lock.unlock()
        let descriptor = self.descriptor
        return AsyncThrowingStream { continuation in
            continuation.yield(.started(descriptor))
            // Дробим на куски — проверяем потоковую сборку.
            var index = response.startIndex
            while index < response.endIndex {
                let next = response.index(index, offsetBy: 7, limitedBy: response.endIndex)
                    ?? response.endIndex
                continuation.yield(.delta(String(response[index..<next])))
                index = next
            }
            continuation.yield(.finished(nil))
            continuation.finish()
        }
    }
}

/// Планирование архитектуры: разбор, валидация, генерация через модель.
final class PlanTests: XCTestCase {

    func testParseValidPlan() throws {
        let text = """
        Вот план:
        ```vision-plan
        {"summary":"Калькулятор","steps":["Создать UI","Логика"],"files":[{"path":"index.html","purpose":"Разметка","language":"html"},{"path":"app.js","purpose":"Логика","language":"js"}]}
        ```
        """
        let plan = try PlanParser.parse(text)
        XCTAssertEqual(plan.summary, "Калькулятор")
        XCTAssertEqual(plan.steps.count, 2)
        XCTAssertEqual(plan.files.count, 2)
        XCTAssertTrue(PlanParser.containsEntry(plan, kind: .website))
    }

    func testParseWithoutBlockThrows() {
        XCTAssertThrowsError(try PlanParser.parse("просто текст без плана")) { error in
            guard case PlanError.noPlanInResponse = error else {
                return XCTFail("Ожидался noPlanInResponse, получено \(error)")
            }
        }
    }

    func testInvalidPathRejected() {
        let plan = ArchitecturePlan(
            summary: "x", steps: ["s"],
            files: [PlannedFile(path: "../evil", purpose: "p", language: "js")]
        )
        XCTAssertThrowsError(try PlanParser.validate(plan)) { error in
            guard case PlanError.validation = error else {
                return XCTFail("Ожидался validation, получено \(error)")
            }
        }
    }

    func testDuplicatePathsRejected() {
        let plan = ArchitecturePlan(
            summary: "x", steps: ["s"],
            files: [
                PlannedFile(path: "a.js", purpose: "1", language: "js"),
                PlannedFile(path: "a.js", purpose: "2", language: "js"),
            ]
        )
        XCTAssertThrowsError(try PlanParser.validate(plan))
    }

    func testGeneratePlanThroughDriver() async throws {
        let planJSON = #"{"summary":"Сайт-визитка","steps":["Структура","Стили"],"files":[{"path":"index.html","purpose":"Entry","language":"html"},{"path":"styles.css","purpose":"Стили","language":"css"}]}"#
        let driver = MockDriver(responses: ["```vision-plan\n\(planJSON)\n```"])
        let plan = try await PlanGenerator().generate(
            driver: driver, projectName: "Визитка", kind: .website, request: "сайт"
        )
        XCTAssertEqual(plan.summary, "Сайт-визитка")
        XCTAssertEqual(driver.prompts.count, 1)
        XCTAssertTrue(driver.prompts[0].contains("Визитка"))
    }

    func testGeneratePlanRequiresEntryFile() async {
        let planJSON = #"{"summary":"Плохой","steps":["s"],"files":[{"path":"readme.md","purpose":"x","language":"md"}]}"#
        let driver = MockDriver(responses: ["```vision-plan\n\(planJSON)\n```"])
        do {
            _ = try await PlanGenerator().generate(
                driver: driver, projectName: "X", kind: .website, request: "сайт"
            )
            XCTFail("Ожидалась ошибка отсутствия entry-файла")
        } catch let PlanError.validation(problems) {
            XCTAssertTrue(problems.contains { $0.contains("entry-файла") })
        } catch {
            XCTFail("Неожиданная ошибка: \(error)")
        }
    }
}

/// Цикл генерации/исправления через модель + история разработки.
final class GenerationLoopTests: XCTestCase {
    private var root: URL!
    private var store: ProjectStore!

    override func setUpWithError() throws {
        root = FileManager.default.temporaryDirectory
            .appendingPathComponent("gen-tests-\(UUID().uuidString)", isDirectory: true)
        store = ProjectStore(rootDirectory: root)
    }

    override func tearDownWithError() throws {
        if let root, FileManager.default.fileExists(atPath: root.path) {
            try? FileManager.default.removeItem(at: root)
        }
    }

    func testGenerateOnceAppliesVisionFileBlocks() async throws {
        let project = try store.createProject(name: "Генерация", kind: .python)
        let response = """
        ```vision-file path="main.py" new
        print("сгенерировано")
        ```
        """
        let driver = MockDriver(responses: [response])
        let applied = try await GenerationLoop().generateOnce(
            store: store, projectID: project.manifest.id,
            driver: driver, instruction: "напиши hello"
        )
        XCTAssertEqual(applied, ["main.py"])
        let content = try store.readFile(projectID: project.manifest.id, path: "main.py")
        XCTAssertTrue(content.contains("сгенерировано"))
    }

    func testFullLoopBrokenThenFixedPasses() async throws {
        guard ProcessRunner.isAvailable("python3") else {
            throw XCTSkip("python3 недоступен")
        }
        let project = try store.createProject(name: "ЦиклИИ", kind: .python)

        let broken = """
        ```vision-file path="main.py" new
        def compute():
            return 1 // 0


        if __name__ == "__main__":
            print(compute())
        ```
        """
        let fixed = """
        ```vision-file path="main.py" new
        def compute():
            return 42


        if __name__ == "__main__":
            print(compute())
        ```
        """
        let driver = MockDriver(responses: [broken, fixed])
        let result = try await GenerationLoop(
            backend: ProcessExecutionBackend(), maxIterations: 3
        ).run(
            store: store, projectID: project.manifest.id,
            driver: driver, instruction: "калькулятор"
        )

        XCTAssertTrue(result.passed)
        XCTAssertEqual(result.iterations, 1, "Сломанная → исправленная = 1 итерация")
        XCTAssertEqual(result.appliedFiles, ["main.py"])

        // Модель получила промпт исправления с найденными ошибками.
        XCTAssertEqual(driver.prompts.count, 2)
        XCTAssertTrue(driver.prompts[1].contains("ОШИБКИ ПРОВЕРКИ"))

        // История содержит полную цепочку.
        let events = try DevelopmentLog.read(root: root, projectID: project.manifest.id)
        let kinds = events.map(\.kind)
        XCTAssertTrue(kinds.contains(.filesApplied))
        XCTAssertTrue(kinds.contains(.checkFailed))
        XCTAssertTrue(kinds.contains(.fixAttempt))
        XCTAssertTrue(kinds.contains(.checkPassed))
    }

    func testLoopFailsAfterMaxIterations() async throws {
        guard ProcessRunner.isAvailable("python3") else {
            throw XCTSkip("python3 недоступен")
        }
        let project = try store.createProject(name: "Бесконечно", kind: .python)
        let alwaysBroken = """
        ```vision-file path="main.py" new
        def f(:
            pass
        ```
        """
        let driver = MockDriver(responses: [
            alwaysBroken, alwaysBroken, alwaysBroken, alwaysBroken,
        ])
        do {
            _ = try await GenerationLoop(
                backend: ProcessExecutionBackend(), maxIterations: 2
            ).run(
                store: store, projectID: project.manifest.id,
                driver: driver, instruction: "сломай"
            )
            XCTFail("Ожидался iterationsExceeded")
        } catch let GenerationError.iterationsExceeded(limit, summary) {
            XCTAssertEqual(limit, 2)
            XCTAssertFalse(summary.isEmpty)
        } catch {
            XCTFail("Неожиданная ошибка: \(error)")
        }
    }

    func testResponseWithoutChangesThrows() async throws {
        let project = try store.createProject(name: "Молчит", kind: .website)
        let driver = MockDriver(responses: ["Извините, я не могу."])
        do {
            _ = try await GenerationLoop().generateOnce(
                store: store, projectID: project.manifest.id,
                driver: driver, instruction: "напиши"
            )
            XCTFail("Ожидался noChangesInResponse")
        } catch let GenerationError.noChangesInResponse(text) {
            XCTAssertTrue(text.contains("не могу"))
        } catch {
            XCTFail("Неожиданная ошибка: \(error)")
        }
    }

    func testHistoryIsNotPartOfProjectFilesOrExport() throws {
        let project = try store.createProject(name: "История", kind: .website)
        try DevelopmentLog.append(
            root: root, projectID: project.manifest.id,
            event: DevelopmentEvent(kind: .note, message: "тест")
        )
        let loaded = try store.loadProject(id: project.manifest.id)
        XCTAssertFalse(loaded.files.contains { $0.path == DevelopmentLog.fileName })

        let zip = try ProjectExporter.exportZip(project: loaded)
        let text = String(decoding: zip, as: UTF8.self)
        XCTAssertFalse(text.contains("history.jsonl"))

        let events = try DevelopmentLog.read(root: root, projectID: project.manifest.id)
        XCTAssertEqual(events.count, 1)
        XCTAssertEqual(events[0].kind, .note)
    }

    func testEngineHistoryFacadeAndManualEdit() throws {
        let engine = DevEngine(store: store)
        let project = try engine.createProject(name: "Ручной", kind: .website)
        try engine.writeFile(
            projectID: project.manifest.id, path: "notes.md", content: "# Заметки"
        )
        let content = try engine.readFile(
            projectID: project.manifest.id, path: "notes.md"
        )
        XCTAssertEqual(content, "# Заметки")
        let events = try engine.history(projectID: project.manifest.id)
        XCTAssertTrue(events.contains { $0.kind == .note && $0.details.contains("notes.md") })
        let files = try engine.listFiles(projectID: project.manifest.id)
        XCTAssertTrue(files.contains { $0.path == "notes.md" })
    }
}

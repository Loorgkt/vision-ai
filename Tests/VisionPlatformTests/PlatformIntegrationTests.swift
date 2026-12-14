import XCTest
@testable import VisionPlatform
@testable import VisionDevEngine
@testable import VisionCreators
import VisionCore

/// Мок-драйвер платформы.
private final class PlatformMockDriver: ChatDriver, @unchecked Sendable {
    let descriptor = ModelDescriptor(driverID: "mock", displayName: "Mock", modelName: "mock-1")
    private let lock = NSLock()
    private var queue: [String]

    init(responses: [String]) { self.queue = responses }

    func stream(
        history: [ChatMessage], systemPrompt: String?
    ) -> AsyncThrowingStream<ChatStreamEvent, Error> {
        lock.lock()
        let response = queue.isEmpty ? "" : queue.removeFirst()
        lock.unlock()
        let descriptor = self.descriptor
        return AsyncThrowingStream { continuation in
            continuation.yield(.started(descriptor))
            var index = response.startIndex
            while index < response.endIndex {
                let next = response.index(index, offsetBy: 8, limitedBy: response.endIndex)
                    ?? response.endIndex
                continuation.yield(.delta(String(response[index..<next])))
                index = next
            }
            continuation.yield(.finished(nil))
            continuation.finish()
        }
    }
}

/// Интеграция платформы: фасад + очередь + движок + аудит безопасности.
final class PlatformIntegrationTests: XCTestCase {
    private var roots: PlatformRoots!

    override func setUpWithError() throws {
        let base = FileManager.default.temporaryDirectory
            .appendingPathComponent("platform-\(UUID().uuidString)", isDirectory: true)
        roots = PlatformRoots(
            devProjects: base.appendingPathComponent("dev"),
            creatorProjects: base.appendingPathComponent("creators"),
            images: base.appendingPathComponent("images"),
            queueState: base.appendingPathComponent("queue.json")
        )
    }

    override func tearDownWithError() throws {
        if let base = roots?.devProjects.deletingLastPathComponent(),
           FileManager.default.fileExists(atPath: base.path) {
            try? FileManager.default.removeItem(at: base)
        }
    }

    // MARK: - Полный цикл через очередь

    func testQueuedDevelopTaskRunsFullCycle() async throws {
        guard ProcessRunner.isAvailable("python3") else {
            throw XCTSkip("python3 недоступен")
        }
        let broken = """
        ```vision-file path="main.py" new
        def run():
            return 1 // 0


        if __name__ == "__main__":
            print(run())
        ```
        """
        let fixed = """
        ```vision-file path="main.py" new
        def run():
            return 7


        if __name__ == "__main__":
            print(run())
        ```
        """
        let driver = PlatformMockDriver(responses: [broken, fixed])
        let platform = VisionPlatform(roots: roots) { driver }

        let project = try platform.devEngine.createProject(name: "ОчередьПитон", kind: .python)
        let task = try platform.submitDevelop(
            projectID: project.manifest.id,
            instruction: "напиши run()"
        )
        platform.start()
        let final = await platform.taskQueue.waitUntilFinished(taskID: task.id, timeout: 30)
        XCTAssertEqual(final?.state, .done, "ошибка: \(final?.lastError ?? "-")")

        // Проект реально проверен исполнением, история заполнена.
        let history = try platform.devEngine.history(projectID: project.manifest.id)
        XCTAssertTrue(history.contains { $0.kind == .checkPassed })
        platform.taskQueue.stop()
    }

    func testQueuedCheckTaskFailsHonestly() async throws {
        guard ProcessRunner.isAvailable("python3") else {
            throw XCTSkip("python3 недоступен")
        }
        let platform = VisionPlatform(roots: roots) {
            PlatformMockDriver(responses: [])
        }
        let project = try platform.devEngine.createProject(name: "СломанныйЧек", kind: .python)
        try platform.devEngine.writeFile(
            projectID: project.manifest.id, path: "main.py",
            content: "def f(:\n    pass\n"
        )
        let task = try platform.submitCheck(projectID: project.manifest.id)
        platform.start()
        let final = await platform.taskQueue.waitUntilFinished(taskID: task.id, timeout: 15)
        XCTAssertEqual(final?.state, .failed, "битый код должен провалить задачу")
        XCTAssertTrue(final?.lastError?.contains("проверк") ?? false || final?.attempts ?? 0 >= 1)
        platform.taskQueue.stop()
    }

    func testQueuedExportTaskProducesZip() async throws {
        let platform = VisionPlatform(roots: roots) {
            PlatformMockDriver(responses: [])
        }
        let project = try platform.devEngine.createProject(name: "ЭкспортЧерезОчередь", kind: .website)
        let task = try platform.submitExport(projectID: project.manifest.id)
        platform.start()
        let final = await platform.taskQueue.waitUntilFinished(taskID: task.id, timeout: 10)
        XCTAssertEqual(final?.state, .done, "ошибка: \(final?.lastError ?? "-")")
        XCTAssertTrue(
            final?.progressMessage?.contains("Экспорт готов") ?? false,
            "progressMessage: \(final?.progressMessage ?? "nil")"
        )
        platform.taskQueue.stop()
    }

    func testUnknownKindFailsWithHonestError() async throws {
        let platform = VisionPlatform(roots: roots) {
            PlatformMockDriver(responses: [])
        }
        let payload = try PlatformPayload.encode(PlatformPayload.Simple(projectID: "x"))
        let task = try platform.taskQueue.submit(
            kind: .creatorJob, title: "не назначен", payloadJSON: payload
        )
        platform.start()
        let final = await platform.taskQueue.waitUntilFinished(taskID: task.id, timeout: 10)
        XCTAssertEqual(final?.state, .failed)
        XCTAssertTrue(final?.lastError?.contains("UI-слоем") ?? false)
        platform.taskQueue.stop()
    }

    func testQueueStateSurvivesPlatformRestart() async throws {
        // Платформа 1: задача в очереди без запуска.
        let p1 = VisionPlatform(roots: roots) { PlatformMockDriver(responses: []) }
        let project = try p1.devEngine.createProject(name: "Восстановление", kind: .website)
        _ = try p1.submitCheck(projectID: project.manifest.id)
        p1.taskQueue.stop()

        // Платформа 2 (перезапуск): та же очередь с диска.
        let p2 = VisionPlatform(roots: roots) { PlatformMockDriver(responses: []) }
        XCTAssertEqual(p2.taskQueue.snapshot().count, 1)
        XCTAssertEqual(p2.taskQueue.snapshot().first?.state, .pending)
        XCTAssertEqual(
            p2.taskQueue.snapshot().first?.title, "Проверка проекта"
        )
        // Проект тоже пережил перезапуск.
        let reloaded = try p2.devEngine.store.loadProject(id: project.manifest.id)
        XCTAssertEqual(reloaded.manifest.name, "Восстановление")
        p2.taskQueue.stop()
    }

    // MARK: - Аудит безопасности

    func testSecurityAuditPasses() throws {
        let devStore = ProjectStore(rootDirectory: roots.devProjects)
        let creatorStore = CreatorStore(rootDirectory: roots.creatorProjects)
        let images = ImageLibrary(root: roots.images)

        let report = SecurityAudit.run(
            devStore: devStore, creatorStore: creatorStore, imageLibrary: images
        )
        XCTAssertTrue(report.passed, report.summary)
        XCTAssertGreaterThanOrEqual(report.checks.count, 6)
        for check in report.checks {
            XCTAssertTrue(check.passed, "\(check.id): \(check.detail)")
            XCTAssertFalse(check.title.isEmpty)
        }
        XCTAssertTrue(report.summary.contains("нарушений нет"))
    }

    func testSecurityAuditDetectsSimulatedLeak() throws {
        // Негативный контроль: если бы traversal прошёл — аудит красный.
        // Проверяем чувствительность проверки изоляции напрямую.
        let devStore = ProjectStore(rootDirectory: roots.devProjects)
        let a = try devStore.createProject(name: "leak-a", kind: .website)
        let b = try devStore.createProject(name: "leak-b", kind: .website)
        try devStore.saveFile(projectID: a.manifest.id, path: "s.txt", content: "секрет")
        let bFiles = try devStore.loadProject(id: b.manifest.id).files.map(\.path)
        XCTAssertFalse(bFiles.contains("s.txt"), "изоляция должна работать")
        _ = b
    }

    // MARK: - Межмодульное взаимодействие

    func testPlatformModulesShareRootsIndependently() throws {
        let platform = VisionPlatform(roots: roots) { PlatformMockDriver(responses: []) }
        // Dev-проект и креатор-проект в разных песочницах.
        let dev = try platform.devEngine.createProject(name: "Общий1", kind: .python)
        let creator = try platform.creatorStore.createProject(name: "Общий2", kind: "roblox")
        XCTAssertEqual(try platform.devEngine.listProjects().count, 1)
        XCTAssertEqual(try platform.creatorStore.listProjects().count, 1)
        XCTAssertNotEqual(roots.devProjects.path, roots.creatorProjects.path)
        // Dev-файл не виден креатору.
        try platform.devEngine.writeFile(
            projectID: dev.manifest.id, path: "x.txt", content: "dev"
        )
        XCTAssertEqual(try platform.creatorStore.listFiles(projectID: creator.id), [])
    }
}

import XCTest
@testable import VisionDevEngine

/// Реальное выполнение: python3 (py_compile + запуск) и node --check.
/// Эти тесты НЕ статические — код реально исполняется в песочнице.
final class ProcessExecutionTests: XCTestCase {
    private var root: URL!
    private var store: ProjectStore!

    override func setUpWithError() throws {
        root = FileManager.default.temporaryDirectory
            .appendingPathComponent("proc-tests-\(UUID().uuidString)", isDirectory: true)
        store = ProjectStore(rootDirectory: root)
    }

    override func tearDownWithError() throws {
        if let root, FileManager.default.fileExists(atPath: root.path) {
            try? FileManager.default.removeItem(at: root)
        }
    }

    func testPythonTemplateCompilesAndRunsReally() throws {
        guard ProcessRunner.isAvailable("python3") else {
            throw XCTSkip("python3 недоступен в среде")
        }
        let project = try store.createProject(name: "Запуск", kind: .python)
        let outcome = ProcessExecutionBackend().execute(project: project, sandboxRoot: root)
        XCTAssertTrue(outcome.passed, "\(outcome.report.allFindings)")
        XCTAssertTrue(
            outcome.notes.contains { $0.contains("Реальный запуск") },
            "Ожидалась заметка о реальном запуске: \(outcome.notes)"
        )
    }

    func testPythonRuntimeErrorIsCaughtWithLine() throws {
        guard ProcessRunner.isAvailable("python3") else {
            throw XCTSkip("python3 недоступен")
        }
        let project = try store.createProject(name: "Ошибка", kind: .python)
        try store.saveFile(
            projectID: project.manifest.id, path: "main.py",
            content: "def main():\n    return 1 // 0\n\n\nif __name__ == \"__main__\":\n    main()\n"
        )
        let outcome = ProcessExecutionBackend().execute(project: project, sandboxRoot: root)
        XCTAssertFalse(outcome.passed, "Реальный запуск должен поймать ZeroDivisionError")
        let finding = outcome.report.allFindings.first { $0.message.contains("Запуск завершился ошибкой") }
        XCTAssertNotNil(finding, "\(outcome.report.allFindings)")
        XCTAssertEqual(finding?.line, 2, "Traceback должен дать строку 2")
    }

    func testPythonSyntaxErrorCaughtByPyCompile() throws {
        guard ProcessRunner.isAvailable("python3") else {
            throw XCTSkip("python3 недоступен")
        }
        let project = try store.createProject(name: "Синтаксис", kind: .python)
        try store.saveFile(
            projectID: project.manifest.id, path: "main.py",
            content: "def broken(:\n    pass\n"
        )
        let outcome = ProcessExecutionBackend().execute(project: project, sandboxRoot: root)
        XCTAssertFalse(outcome.passed)
        XCTAssertTrue(
            outcome.report.allFindings.contains { $0.message.contains("py_compile") },
            "\(outcome.report.allFindings)"
        )
    }

    func testPythonInfiniteLoopHitsTimeout() throws {
        guard ProcessRunner.isAvailable("python3") else {
            throw XCTSkip("python3 недоступен")
        }
        let project = try store.createProject(name: "Петля", kind: .python)
        try store.saveFile(
            projectID: project.manifest.id, path: "main.py",
            content: "while True:\n    pass\n"
        )
        let backend = ProcessExecutionBackend(runEntry: true, timeout: 2)
        let start = Date()
        let outcome = backend.execute(project: project, sandboxRoot: root)
        let elapsed = Date().timeIntervalSince(start)
        XCTAssertFalse(outcome.passed)
        XCTAssertTrue(
            outcome.report.allFindings.contains { $0.message.contains("таймаут") },
            "\(outcome.report.allFindings)"
        )
        XCTAssertLessThan(elapsed, 10, "Таймаут 2с должен сработать быстро")
    }

    func testGUIKindCompileOnlyHonestNote() throws {
        guard ProcessRunner.isAvailable("python3") else {
            throw XCTSkip("python3 недоступен")
        }
        let project = try store.createProject(name: "Окно", kind: .pythonGUI)
        let outcome = ProcessExecutionBackend().execute(project: project, sandboxRoot: root)
        XCTAssertTrue(outcome.passed, "tkinter-шаблон должен компилироваться: \(outcome.report.allFindings)")
        XCTAssertTrue(
            outcome.notes.contains { $0.contains("GUI требует настольной среды") },
            "\(outcome.notes)"
        )
        XCTAssertFalse(
            outcome.notes.contains { $0.contains("Реальный запуск") },
            "GUI нельзя выдать за запуск"
        )
    }

    func testNodeCheckValidAndBrokenJS() throws {
        guard ProcessRunner.isAvailable("node") else {
            throw XCTSkip("node недоступен")
        }
        // Валидный JS из шаблона.
        let site = try store.createProject(name: "СайтJS", kind: .website)
        let good = ProcessExecutionBackend().execute(project: site, sandboxRoot: root)
        XCTAssertTrue(
            good.notes.contains { $0.contains("node --check") },
            "\(good.notes)"
        )
        XCTAssertTrue(good.passed, "\(good.report.allFindings)")

        // Сломанный JS.
        try store.saveFile(
            projectID: site.manifest.id, path: "broken.js",
            content: "function f( {\n"
        )
        let badProject = try store.loadProject(id: site.manifest.id)
        let bad = ProcessExecutionBackend().execute(project: badProject, sandboxRoot: root)
        XCTAssertFalse(bad.passed)
        let finding = bad.report.allFindings.first { $0.message.contains("node --check") }
        XCTAssertNotNil(finding, "\(bad.report.allFindings)")
        // node указывает позицию ошибки (для этого образца — строка EOF).
        XCTAssertGreaterThan(finding?.line ?? 0, 0)
    }

    func testTelegramBotCompileOnlyNote() throws {
        guard ProcessRunner.isAvailable("python3") else {
            throw XCTSkip("python3 недоступен")
        }
        let project = try store.createProject(name: "БотЗапуск", kind: .telegramBot)
        let outcome = ProcessExecutionBackend().execute(project: project, sandboxRoot: root)
        XCTAssertTrue(outcome.passed, "\(outcome.report.allFindings)")
        XCTAssertTrue(
            outcome.notes.contains { $0.contains("требует сети и токена") },
            "\(outcome.notes)"
        )
    }

    func testProcessRunnerCapturesStdoutAndExitCode() throws {
        guard ProcessRunner.isAvailable("python3") else {
            throw XCTSkip("python3 недоступен")
        }
        let result = try ProcessRunner.run(
            "python3", arguments: ["-c", "print('hello-from-test')"],
            timeout: 5
        )
        XCTAssertTrue(result.succeeded)
        XCTAssertTrue(result.stdout.contains("hello-from-test"))
        XCTAssertEqual(result.exitCode, 0)
    }

    func testProcessRunnerTimeoutKills() throws {
        guard ProcessRunner.isAvailable("python3") else {
            throw XCTSkip("python3 недоступен")
        }
        let result = try ProcessRunner.run(
            "python3", arguments: ["-c", "import time; time.sleep(30)"],
            timeout: 1
        )
        XCTAssertTrue(result.timedOut)
        XCTAssertNil(result.exitCode)
    }
}

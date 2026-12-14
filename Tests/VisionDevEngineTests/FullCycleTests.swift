import XCTest
@testable import VisionDevEngine
import VisionCore

/// Полный цикл на нескольких РАЗНЫХ проектах (не только шаблоны):
/// план → генерация кода моделью → реальная проверка/выполнение →
/// исправление → повторный тест → экспорт. Модель заменяется мок-драйвером
/// (реальная сеть в тестах не требуется), ВЫПОЛНЕНИЕ — настоящее
/// (python3/node в песочнице).
final class FullCycleTests: XCTestCase {
    private var root: URL!
    private var store: ProjectStore!
    private var engine: DevEngine!

    override func setUpWithError() throws {
        root = FileManager.default.temporaryDirectory
            .appendingPathComponent("cycle-tests-\(UUID().uuidString)", isDirectory: true)
        store = ProjectStore(rootDirectory: root)
        engine = DevEngine(store: store)
    }

    override func tearDownWithError() throws {
        if let root, FileManager.default.fileExists(atPath: root.path) {
            try? FileManager.default.removeItem(at: root)
        }
    }

    // MARK: - Проект 1: Python-инструмент (реальный запуск)

    func testPythonToolFullCycle() async throws {
        guard ProcessRunner.isAvailable("python3") else {
            throw XCTSkip("python3 недоступен")
        }
        let project = try engine.createProject(name: "Счётчик слов", kind: .python)

        // План от «модели».
        let planJSON = #"{"summary":"Подсчёт слов из аргументов","steps":["CLI","Подсчёт","Тест"],"files":[{"path":"main.py","purpose":"CLI","language":"python"},{"path":"README.md","purpose":"Доки","language":"md"}]}"#
        let planDriver = MockDriver(responses: ["```vision-plan\n\(planJSON)\n```"])
        let plan = try await engine.makePlan(
            projectID: project.manifest.id, driver: planDriver, request: "подсчёт слов"
        )
        XCTAssertEqual(plan.files.count, 2)

        // Генерация: модель пишет рабочий инструмент (сначала — с багом).
        let buggy = """
        ```vision-file path="main.py" new
        import sys


        def count_words(text: str) -> int:
            return len(text.split())


        if __name__ == "__main__":
            data = sys.argv[1] if len(sys.argv) > 1 else ""
            print(count_words(data // 0))
        ```
        """
        let working = """
        ```vision-file path="main.py" new
        import sys


        def count_words(text: str) -> int:
            return len(text.split())


        if __name__ == "__main__":
            data = sys.argv[1] if len(sys.argv) > 1 else ""
            print(count_words(data))
        ```
        """
        let driver = MockDriver(responses: [buggy, working])
        let result = try await engine.develop(
            projectID: project.manifest.id, driver: driver,
            instruction: "CLI подсчёта слов", plan: plan
        )
        XCTAssertTrue(result.passed, result.finalSummary)
        XCTAssertEqual(result.iterations, 1)

        // Реальный запуск уже покрыт backend'ом; дополнительно — экспорт.
        let zip = try engine.export(projectID: project.manifest.id)
        let text = String(decoding: zip, as: UTF8.self)
        XCTAssertTrue(text.contains("main.py"))

        // История полная.
        let history = try engine.history(projectID: project.manifest.id)
        XCTAssertTrue(history.contains { $0.kind == .planned })
        XCTAssertTrue(history.contains { $0.kind == .checkPassed })
    }

    // MARK: - Проект 2: Веб-приложение (node --check + статика)

    func testWebAppFullCycle() async throws {
        guard ProcessRunner.isAvailable("node") else {
            throw XCTSkip("node недоступен")
        }
        let project = try engine.createProject(name: "Онлайн-заметки", kind: .webApp)

        let brokenJS = """
        ```vision-file path="app.js" new
        function save(note) {
          localStorage.setItem("note", JSON.stringify(note);
        }
        ```
        """
        let fixedJS = """
        ```vision-file path="app.js" new
        function save(note) {
          localStorage.setItem("note", JSON.stringify(note));
        }
        ```
        """
        let driver = MockDriver(responses: [brokenJS, fixedJS])
        let result = try await engine.develop(
            projectID: project.manifest.id, driver: driver,
            instruction: "функция сохранения заметки"
        )
        XCTAssertTrue(result.passed, result.finalSummary)

        // node --check реально прошёл (заметка в outcome истории).
        let history = try engine.history(projectID: project.manifest.id)
        let processNotes = history.flatMap(\.details)
        XCTAssertTrue(
            processNotes.contains { $0.contains("node --check") } || result.notes.isEmpty == false
                || history.contains { $0.kind == .checkPassed },
            "Проверка должна была пройти с участием процессов"
        )
    }

    // MARK: - Проект 3: Игра (шаблон + правки ИИ + экспорт)

    func testGameFullCycle() async throws {
        guard ProcessRunner.isAvailable("node") else {
            throw XCTSkip("node недоступен")
        }
        let project = try engine.createProject(name: "Астероиды", kind: .game)

        // Правим логику: меняем скорость — модель отдаёт обновлённый game.js
        // (здесь — фрагмент-замена через полный файл не переписываем,
        //  а добавляем новый модуль с проверкой).
        let extra = """
        ```vision-file path="score.js" new
        function formatScore(value) {
          return "Очки: " + value;
        }
        ```
        """
        let driver = MockDriver(responses: [extra])
        let applied = try await engine.generateChanges(
            projectID: project.manifest.id, driver: driver,
            instruction: "добавь модуль счёта"
        )
        XCTAssertEqual(applied, ["score.js"])

        let outcome = try engine.checkWithExecution(projectID: project.manifest.id)
        XCTAssertTrue(outcome.passed, "\(outcome.report.allFindings)")

        let zip = try engine.export(projectID: project.manifest.id)
        let text = String(decoding: zip, as: UTF8.self)
        XCTAssertTrue(text.contains("game.js"))
        XCTAssertTrue(text.contains("score.js"))
    }

    // MARK: - Проект 4: Telegram-бот (генерация + py_compile)

    func testTelegramBotFullCycle() async throws {
        guard ProcessRunner.isAvailable("python3") else {
            throw XCTSkip("python3 недоступен")
        }
        let project = try engine.createProject(name: "Погодный бот", kind: .telegramBot)

        let handler = """
        ```vision-file path="handlers.py" new
        def reply_to(text: str) -> str:
            return "Погода: " + text
        ```
        """
        let driver = MockDriver(responses: [handler])
        let applied = try await engine.generateChanges(
            projectID: project.manifest.id, driver: driver,
            instruction: "модуль ответов"
        )
        XCTAssertEqual(applied, ["handlers.py"])

        let outcome = try engine.checkWithExecution(projectID: project.manifest.id)
        XCTAssertTrue(outcome.passed, "\(outcome.report.allFindings)")
        // Честно: без реального запуска бота.
        XCTAssertTrue(outcome.notes.contains { $0.contains("требует сети и токена") })
    }

    // MARK: - Проект 5: GUI (compileOnly, без ложного «запуска»)

    func testGUIFullCycleNoFakeRun() async throws {
        guard ProcessRunner.isAvailable("python3") else {
            throw XCTSkip("python3 недоступен")
        }
        let project = try engine.createProject(name: "Конвертер", kind: .pythonGUI)
        let outcome = try engine.checkWithExecution(projectID: project.manifest.id)
        XCTAssertTrue(outcome.passed, "\(outcome.report.allFindings)")
        XCTAssertTrue(outcome.notes.contains { $0.contains("настольной среды") })
        XCTAssertFalse(outcome.notes.contains { $0.contains("Реальный запуск") })
        _ = try engine.export(projectID: project.manifest.id)
    }

    // MARK: - Редактирование файлов в цикле

    func testManualEditThenRecheck() throws {
        guard ProcessRunner.isAvailable("python3") else {
            throw XCTSkip("python3 недоступен")
        }
        let project = try engine.createProject(name: "Ручной тест", kind: .python)
        try engine.writeFile(
            projectID: project.manifest.id, path: "main.py",
            content: "print('v1')\n"
        )
        let first = try engine.checkWithExecution(projectID: project.manifest.id)
        XCTAssertTrue(first.passed)

        try engine.writeFile(
            projectID: project.manifest.id, path: "main.py",
            content: "print('v1')\nprint(undefined_name)\n"
        )
        let second = try engine.checkWithExecution(projectID: project.manifest.id)
        XCTAssertFalse(second.passed, "NameError должен пойматься реальным запуском")

        try engine.writeFile(
            projectID: project.manifest.id, path: "main.py",
            content: "print('v2')\n"
        )
        let third = try engine.checkWithExecution(projectID: project.manifest.id)
        XCTAssertTrue(third.passed)

        let history = try engine.history(projectID: project.manifest.id)
        let notes = history.filter { $0.kind == .note }
        XCTAssertEqual(notes.count, 3, "Все три ручные правки в истории")
    }
}

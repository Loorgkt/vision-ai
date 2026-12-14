import XCTest
@testable import VisionCreators

/// Roblox AI Creator: Lua-валидатор, полный цикл генерации, экспорт.
/// Хранилище креаторов — тоже здесь.
final class RobloxCreatorTests: XCTestCase {
    private var root: URL!
    private var store: CreatorStore!

    override func setUpWithError() throws {
        root = FileManager.default.temporaryDirectory
            .appendingPathComponent("roblox-tests-\(UUID().uuidString)", isDirectory: true)
        store = CreatorStore(rootDirectory: root)
    }

    override func tearDownWithError() throws {
        if let root, FileManager.default.fileExists(atPath: root.path) {
            try? FileManager.default.removeItem(at: root)
        }
    }

    // MARK: - Lua-валидатор

    func testValidLuaPasses() {
        let code = """
        local Players = game:GetService("Players")

        -- комментарий с end и ) внутри
        local function greet(name)
            if name then
                print("Привет, " .. name)
            else
                print("аноним")
            end
            return true
        end

        for i = 1, 10 do
            task.wait()
        end

        while true do
            break
        end

        repeat
            task.wait(1)
        until false
        """
        let findings = LuaValidator.validate(path: "src/server/main.lua", content: code)
        XCTAssertTrue(findings.isEmpty, "\(findings)")
    }

    func testMissingEndCaught() {
        let code = """
        local function broken()
            print("нет end")
        """
        let findings = LuaValidator.validate(path: "a.lua", content: code)
        XCTAssertTrue(
            findings.contains { $0.message.contains("Незакрытый блок «function»") },
            "\(findings)"
        )
    }

    func testExtraEndCaught() {
        let findings = LuaValidator.validate(path: "a.lua", content: "end\n")
        XCTAssertTrue(findings.contains { $0.message.contains("Лишний end") })
    }

    func testStringWithKeywordNotCounted() {
        let code = #"local s = "function if end do""#
        let findings = LuaValidator.validate(path: "a.lua", content: code)
        XCTAssertTrue(findings.isEmpty, "\(findings)")
    }

    func testCommentWithKeywordNotCounted() {
        let code = "-- function if end\nlocal x = 1"
        let findings = LuaValidator.validate(path: "a.lua", content: code)
        XCTAssertTrue(findings.isEmpty, "\(findings)")
    }

    func testLongStringAndBlockComment() {
        let code = """
        local s = [[много
        строк function end]]
        --[[ блочный
             комментарий end ]]
        print(s)
        """
        let findings = LuaValidator.validate(path: "a.lua", content: code)
        XCTAssertTrue(findings.isEmpty, "\(findings)")
    }

    func testUnclosedLongStringCaught() {
        let findings = LuaValidator.validate(path: "a.lua", content: "local s = [[обрыв")
        XCTAssertTrue(findings.contains { $0.message.contains("[[") })
    }

    func testUnterminatedStringCaught() {
        let findings = LuaValidator.validate(path: "a.lua", content: "local s = \"обрыв")
        XCTAssertTrue(findings.contains { $0.message.contains("Незакрытая строка") })
    }

    func testUnbalancedBracketsCaught() {
        let findings = LuaValidator.validate(path: "a.lua", content: "print((1 + 2)\n")
        XCTAssertFalse(findings.isEmpty)
    }

    func testRepeatUntilPairing() {
        let findings = LuaValidator.validate(path: "a.lua", content: "print(1)\nuntil false\n")
        XCTAssertTrue(
            findings.contains { $0.message.contains("until без repeat") },
            "\(findings)"
        )
    }

    // MARK: - Валидатор проекта

    func testProjectValidatorFlagsNonLuaAndOutsideSrc() {
        let findings = RobloxValidator.validate(files: [
            ("src/server/main.lua", "print(1)"),
            ("notes.txt", "не lua"),
            ("stray.lua", "print(2)"),
        ])
        XCTAssertTrue(findings.contains { $0.message.contains("Не Lua-файл") })
        XCTAssertTrue(findings.contains { $0.message.contains("вне src/") })
        // Не-Lua файл — ошибка (блокирует).
        XCTAssertFalse(RobloxValidator.passed(findings))

        // Только предупреждения (файл вне src/) не блокируют.
        let warningOnly = RobloxValidator.validate(files: [
            ("stray.lua", "print(2)"),
        ])
        XCTAssertTrue(RobloxValidator.passed(warningOnly))
    }

    func testEndInsteadOfUntilCaught() {
        let findings = LuaValidator.validate(path: "a.lua", content: "repeat\nprint(1)\nend\n")
        XCTAssertTrue(
            findings.contains { $0.message.contains("end вместо until") },
            "\(findings)"
        )
    }

    // MARK: - Полный цикл генерации

    func testFullCycleBrokenThenFixed() async throws {
        let manifest = try store.createProject(name: "Оборона", kind: "roblox")
        let broken = """
        ```vision-file path="src/server/wave.lua" new
        local function spawnWave(count)
            for i = 1, count do
                print("волна " .. i)
        ```
        """
        let fixed = """
        ```vision-file path="src/server/wave.lua" new
        local function spawnWave(count)
            for i = 1, count do
                print("волна " .. i)
            end
        end

        return spawnWave
        ```
        """
        let driver = CreatorMockDriver(responses: [broken, fixed])
        let result = try await RobloxGenerator(maxIterations: 3).develop(
            driver: driver, store: store, projectID: manifest.id,
            request: "волновая система"
        )
        XCTAssertTrue(result.passed, "\(result.findings)")
        XCTAssertEqual(result.iterations, 1)
        XCTAssertEqual(result.appliedFiles, ["src/server/wave.lua"])
        // Файл реально сохранился и валиден.
        let content = try store.readText(projectID: manifest.id, path: "src/server/wave.lua")
        XCTAssertTrue(content.contains("spawnWave"))
        XCTAssertEqual(driver.prompts.count, 2)
        XCTAssertTrue(driver.prompts[1].contains("Исправь ошибки Luau"))
    }

    // MARK: - Экспорт

    func testExportContainsScriptsAndRojoManifest() throws {
        let manifest = try store.createProject(name: "Экспорт-роблокс", kind: "roblox")
        try store.saveFile(
            projectID: manifest.id, path: "src/server/main.lua",
            text: "print(\"server\")\n"
        )
        try store.saveFile(
            projectID: manifest.id, path: "src/client/main.client.lua",
            text: "print(\"client\")\n"
        )
        let zip = try RobloxExporter.export(store: store, projectID: manifest.id)
        let text = String(decoding: zip, as: UTF8.self)
        XCTAssertTrue(text.contains("src/server/main.lua"))
        XCTAssertTrue(text.contains("default.project.json"))
        XCTAssertTrue(text.contains("README.md"))
        XCTAssertNotNil(zip.range(of: Data([0x50, 0x4B, 0x05, 0x06]), options: .backwards))
    }

    // MARK: - CreatorStore

    func testCreatorStoreLifecycle() throws {
        let m = try store.createProject(name: "Тест", kind: "video")
        try store.saveFile(projectID: m.id, path: "plan/edl.json", text: "{\"a\":1}")
        XCTAssertEqual(try store.listFiles(projectID: m.id), ["plan/edl.json"])
        XCTAssertEqual(try store.readText(projectID: m.id, path: "plan/edl.json"), "{\"a\":1}")
        XCTAssertEqual(try store.listProjects().count, 1)

        XCTAssertThrowsError(
            try store.createProject(name: "тест", kind: "video")
        ) { error in
            guard case CreatorError.duplicateName = error else {
                return XCTFail("Ожидался duplicateName, получено \(error)")
            }
        }
        XCTAssertThrowsError(try store.readFile(projectID: m.id, path: "../etc/passwd"))

        try store.deleteProject(id: m.id)
        XCTAssertThrowsError(try store.loadManifest(id: m.id))
    }
}

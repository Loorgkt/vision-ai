import XCTest
@testable import VisionDevEngine

/// Протокол правок ИИ: разбор блоков (one-shot и потоково) и применение.
final class ChangeSetTests: XCTestCase {

    func testParseSingleBlock() throws {
        let text = """
        Готово, вот файл:

        ```vision-file path="index.html" new
        <!DOCTYPE html>
        <html><body>Привет</body></html>
        ```

        Проверьте результат.
        """
        let changes = try ChangeSetParser.parse(text)
        guard changes.count == 1 else {
            return XCTFail("Ожидался 1 блок, получено \(changes.count)")
        }
        XCTAssertEqual(changes[0].path, "index.html")
        XCTAssertTrue(changes[0].isNew)
        XCTAssertTrue(changes[0].content.contains("Привет"))
    }

    func testParseMultipleBlocks() throws {
        let text = """
        ```vision-file path="a.js"
        console.log(1);
        ```
        и ещё файл:
        ```vision-file path="src/b.css" new
        body { margin: 0; }
        ```
        """
        let changes = try ChangeSetParser.parse(text)
        guard changes.count == 2 else {
            return XCTFail("Ожидалось 2 блока, получено \(changes.count): \(changes.map(\.path))")
        }
        XCTAssertEqual(changes[0].path, "a.js")
        XCTAssertFalse(changes[0].isNew)
        XCTAssertEqual(changes[1].path, "src/b.css")
        XCTAssertTrue(changes[1].isNew)
        XCTAssertTrue(changes[1].content.contains("margin"))
    }

    func testStreamingIngestAcrossChunks() throws {
        let parser = ChangeSetParser()
        let full = """
        ```vision-file path="hello.txt" new
        строка одна
        строка два
        ```
        """
        // Режем посередине строки и посередине маркера.
        let cut = full.index(full.startIndex, offsetBy: 30)
        var collected: [FileChange] = []
        collected += try parser.ingest(String(full[full.startIndex..<cut]))
        collected += try parser.ingest(String(full[cut...]))
        collected += try parser.flush()
        XCTAssertEqual(collected.count, 1)
        XCTAssertEqual(collected[0].path, "hello.txt")
        XCTAssertEqual(collected[0].content, "строка одна\nстрока два")
    }

    func testStreamingSplitInsideContentLine() throws {
        let parser = ChangeSetParser()
        var collected: [FileChange] = []
        collected += try parser.ingest("```vision-file path=\"x.txt\" new\nпервая стр")
        collected += try parser.ingest("ока вторая\n```\n")
        collected += try parser.flush()
        XCTAssertEqual(collected.count, 1)
        XCTAssertEqual(collected[0].content, "первая строка вторая")
    }

    func testFlushUnterminatedBlockThrows() throws {
        let parser = ChangeSetParser()
        _ = try parser.ingest("```vision-file path=\"a.txt\" new\nобрыв")
        XCTAssertThrowsError(try parser.flush()) { error in
            guard case ChangeSetError.unterminatedBlock(let path) = error else {
                return XCTFail("Ожидался unterminatedBlock, получено \(error)")
            }
            XCTAssertEqual(path, "a.txt")
        }
    }

    func testMalformedHeaderThrows() {
        XCTAssertThrowsError(
            try ChangeSetParser.parse("```vision-file без-пути\nx\n```")
        ) { error in
            guard case ChangeSetError.malformedHeader = error else {
                return XCTFail("Ожидался malformedHeader, получено \(error)")
            }
        }
    }

    func testInvalidPathRejectedOnParse() {
        XCTAssertThrowsError(
            try ChangeSetParser.parse("```vision-file path=\"../evil.txt\"\nx\n```")
        )
    }

    func testApplyCreatesFilesInStore() throws {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("changeset-tests-\(UUID().uuidString)", isDirectory: true)
        defer { try? FileManager.default.removeItem(at: root) }
        let store = ProjectStore(rootDirectory: root)
        let project = try store.createProject(name: "Частичный", kind: .website)

        let text = """
        ```vision-file path="index.html"
        <!DOCTYPE html>
        <html><body>Обновлено</body></html>
        ```
        ```vision-file path="extra.js" new
        console.log("new");
        ```
        """
        let changes = try ChangeSetParser.parse(text)
        guard changes.count == 2 else {
            return XCTFail("Ожидалось 2 изменения, получено \(changes.count)")
        }
        let applier = ChangeSetApplier(store: store)
        let applied = try applier.apply(projectID: project.manifest.id, changes: changes)
        XCTAssertEqual(applied, ["extra.js", "index.html"])

        let index = try store.readFile(projectID: project.manifest.id, path: "index.html")
        XCTAssertTrue(index.contains("Обновлено"))
        let extra = try store.readFile(projectID: project.manifest.id, path: "extra.js")
        XCTAssertTrue(extra.contains("new"))
    }
}

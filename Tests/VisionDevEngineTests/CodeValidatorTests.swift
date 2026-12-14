import XCTest
@testable import VisionDevEngine

/// Статическая проверка кода: положительные и отрицательные образцы.
final class CodeValidatorTests: XCTestCase {

    // MARK: - JSON

    func testJSONValid() {
        let findings = CodeValidator.validate(
            path: "a.json",
            content: "{\"a\": [1, 2, {\"b\": true}]}"
        )
        XCTAssertTrue(findings.isEmpty, "\(findings)")
    }

    func testJSONMissingBraceReportsLine() {
        let content = """
        {
          "a": 1,
          "b": [1, 2
        }
        """
        let findings = CodeValidator.validateJSON(path: "bad.json", content: content)
        XCTAssertEqual(findings.count, 1)
        XCTAssertEqual(findings[0].severity, .error)
        XCTAssertGreaterThan(findings[0].line, 0)
    }

    func testJSONUnterminatedString() {
        let findings = CodeValidator.validateJSON(path: "bad.json", content: #"{"a": "oops}"#)
        XCTAssertFalse(findings.isEmpty)
    }

    // MARK: - HTML

    func testHTMLValid() {
        let content = """
        <!DOCTYPE html>
        <html>
        <head><meta charset="utf-8"><title>x</title></head>
        <body>
          <br>
          <p>Привет</p>
          <img src="a.png" alt="a">
        </body>
        </html>
        """
        let findings = CodeValidator.validateHTML(path: "a.html", content: content)
        XCTAssertTrue(findings.isEmpty, "\(findings)")
    }

    func testHTMLMismatchedTags() {
        let content = "<div><span></div></span>"
        let findings = CodeValidator.validateHTML(path: "bad.html", content: content)
        XCTAssertFalse(findings.isEmpty)
        XCTAssertTrue(findings.contains { $0.message.contains("Несовпадение тегов") })
    }

    func testHTMLUnclosedTag() {
        let findings = CodeValidator.validateHTML(path: "bad.html", content: "<html><body><div>")
        XCTAssertTrue(findings.contains { $0.message.contains("Незакрытый тег <div>") })
    }

    func testHTMLScriptContentIgnored() {
        // Внутри <script> операторы < > не парсятся как теги.
        let content = """
        <html><body><script>
          if (a < b && c > d) { console.log("ok"); }
        </script></body></html>
        """
        let findings = CodeValidator.validateHTML(path: "a.html", content: content)
        XCTAssertTrue(findings.isEmpty, "\(findings)")
    }

    func testHTMLCommentWithTagsIgnored() {
        let content = "<html><!-- <div> не тег --><body></body></html>"
        let findings = CodeValidator.validateHTML(path: "a.html", content: content)
        XCTAssertTrue(findings.isEmpty, "\(findings)")
    }

    // MARK: - CSS

    func testCSSValid() {
        let content = """
        body { color: #fff; }
        .a::after { content: "}"; }
        /* комментарий { */
        """
        let findings = CodeValidator.validateCSS(path: "a.css", content: content)
        XCTAssertTrue(findings.isEmpty, "\(findings)")
    }

    func testCSSUnbalancedBrace() {
        let findings = CodeValidator.validateCSS(path: "bad.css", content: "body { color: red;")
        XCTAssertTrue(findings.contains { $0.message.contains("Незакрытая фигурная скобка") })
    }

    func testCSSExtraClosingBrace() {
        let findings = CodeValidator.validateCSS(path: "bad.css", content: "body { } }")
        XCTAssertTrue(findings.contains { $0.message.contains("Лишняя закрывающая") })
    }

    // MARK: - JavaScript

    func testJSValid() {
        let content = """
        function add(a, b) {
          const re = /^[a-z]+$/i;
          const text = "скобки (внутри) строки";
          const tpl = `сумма ${a + b}`;
          /* комментарий { [ ( */
          return a + b;
        }
        add(1, 2);
        """
        let findings = CodeValidator.validateJavaScript(path: "a.js", content: content)
        XCTAssertTrue(findings.isEmpty, "\(findings)")
    }

    func testJSUnclosedParen() {
        let findings = CodeValidator.validateJavaScript(path: "bad.js", content: "console.log('x';")
        XCTAssertFalse(findings.isEmpty)
    }

    func testJSUnbalancedBrace() {
        let findings = CodeValidator.validateJavaScript(path: "bad.js", content: "function f() { if (x) { }")
        XCTAssertTrue(findings.contains { $0.message.contains("Незакрытая скобка") })
    }

    func testJSExtraClosing() {
        let findings = CodeValidator.validateJavaScript(path: "bad.js", content: "const a = 1);")
        XCTAssertTrue(findings.contains { $0.message.contains("Лишний символ") })
    }

    func testJSUnterminatedString() {
        let findings = CodeValidator.validateJavaScript(path: "bad.js", content: "const a = 'oops")
        XCTAssertTrue(findings.contains { $0.message.contains("Незакрытая строка") })
    }

    func testJSTemplateWithNestedBraces() {
        let content = "const x = `a ${ { b: 1 }.b } c`;"
        let findings = CodeValidator.validateJavaScript(path: "a.js", content: content)
        XCTAssertTrue(findings.isEmpty, "\(findings)")
    }

    // MARK: - Python

    func testPythonValid() {
        let content = """
        # комментарий с (скобкой)
        def main(argv: list[str]) -> int:
            text = "скобки (внутри)"
            data = {'a': [1, 2]}
            triple = '''
            много строк { и скобок }
            '''
            print(text, data, triple)
            return 0
        """
        let findings = CodeValidator.validatePython(path: "a.py", content: content)
        XCTAssertTrue(findings.isEmpty, "\(findings)")
    }

    func testPythonMixedIndent() {
        // Таб и пробел в ОДНОМ отступе — ошибка.
        let content = "def f():\n\t return 1\n"
        let findings = CodeValidator.validatePython(path: "bad.py", content: content)
        XCTAssertTrue(
            findings.contains { $0.message.contains("Смешение табов и пробелов в отступе") },
            "\(findings)"
        )
    }

    func testPythonTabsAndSpacesInDifferentLinesWarns() {
        let content = "def f():\n\treturn 1\n    return 2\n"
        let findings = CodeValidator.validatePython(path: "mix.py", content: content)
        XCTAssertTrue(
            findings.contains {
                $0.severity == .warning && $0.message.contains("и табы, и пробелы")
            },
            "\(findings)"
        )
    }

    func testPythonUnclosedBracket() {
        let findings = CodeValidator.validatePython(path: "bad.py", content: "x = (1 + 2\n")
        XCTAssertTrue(findings.contains { $0.message.contains("Незакрытая скобка") })
    }

    func testPythonUnterminatedString() {
        let findings = CodeValidator.validatePython(path: "bad.py", content: "x = 'oops\n")
        XCTAssertFalse(findings.isEmpty)
    }

    func testPythonTripleQuoteUnterminated() {
        let findings = CodeValidator.validatePython(path: "bad.py", content: "x = '''oops")
        XCTAssertTrue(findings.contains { $0.message.contains("Незакрытая тройная кавычка") })
    }

    // MARK: - Диспетчеризация

    func testUnknownExtensionSkipped() {
        XCTAssertTrue(CodeValidator.validate(path: "a.md", content: "# hi").isEmpty)
        XCTAssertTrue(CodeValidator.validate(path: "README", content: "x").isEmpty)
    }
}

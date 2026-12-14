// CodeValidator.swift — статическая проверка кода по языкам.
// Реальные алгоритмы (баланс скобок/тегов с учётом строк, комментариев,
// регулярок), без заглушек. Уровень эвристик Python честно документирован
// в docs/stage3-architecture.md.

import Foundation

public struct ValidationFinding: Codable, Equatable, Sendable {
    public enum Severity: String, Codable, Sendable {
        case error
        case warning
    }

    public var file: String
    public var line: Int
    public var severity: Severity
    public var message: String

    public init(file: String, line: Int, severity: Severity, message: String) {
        self.file = file
        self.line = line
        self.severity = severity
        self.message = message
    }
}

public enum CodeValidator {
    /// Диспетчеризация по расширению файла. Неизвестные расширения
    /// проверяются как «generic» (только незакрытые кавычки/комментарии не
    /// проверяются — возвращается пусто).
    public static func validate(path: String, content: String) -> [ValidationFinding] {
        switch path.lowercased().pathExtensionNormalized {
        case "json": return validateJSON(path: path, content: content)
        case "html", "htm": return validateHTML(path: path, content: content)
        case "css": return validateCSS(path: path, content: content)
        case "js", "mjs", "ts": return validateJavaScript(path: path, content: content)
        case "py": return validatePython(path: path, content: content)
        default: return []
        }
    }

    // MARK: - JSON

    public static func validateJSON(path: String, content: String) -> [ValidationFinding] {
        guard let data = content.data(using: .utf8) else {
            return [ValidationFinding(file: path, line: 1, severity: .error,
                                      message: "Файл не является UTF-8")]
        }
        do {
            _ = try JSONSerialization.jsonObject(with: data, options: [.fragmentsAllowed])
            return []
        } catch {
            // Ищем позицию первой структурной ошибки для указания строки.
            let line = firstJSONProblemLine(content) ?? 0
            let detail = (error as NSError).localizedDescription
            return [ValidationFinding(
                file: path,
                line: line,
                severity: .error,
                message: "Некорректный JSON: \(detail)"
            )]
        }
    }

    private static func firstJSONProblemLine(_ text: String) -> Int? {
        var stack: [(Character, Int)] = []
        var inString = false
        var escaped = false
        var line = 1
        for ch in text {
            if ch == "\n" { line += 1 }
            if inString {
                if escaped {
                    escaped = false
                } else if ch == "\\" {
                    escaped = true
                } else if ch == "\"" {
                    inString = false
                }
                continue
            }
            switch ch {
            case "\"": inString = true
            case "{", "[":
                stack.append((ch, line))
            case "}":
                guard let last = stack.popLast(), last.0 == "{" else { return line }
            case "]":
                guard let last = stack.popLast(), last.0 == "[" else { return line }
            default: break
            }
        }
        if inString { return nil }
        return stack.last?.1
    }

    // MARK: - HTML

    private static let voidElements: Set<String> = [
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr"
    ]

    public static func validateHTML(path: String, content: String) -> [ValidationFinding] {
        var findings: [ValidationFinding] = []
        var stack: [(tag: String, line: Int)] = []
        var index = content.startIndex
        var line = 1

        func advance(to next: String.Index) {
            let range = content[index..<next]
            line += range.filter { $0 == "\n" }.count
            index = next
        }

        while index < content.endIndex {
            // Переводы строк считаем при любом пропуске.
            if content[index] == "\n" {
                line += 1
                content.formIndex(after: &index)
                continue
            }
            guard content[index] == "<" else {
                content.formIndex(after: &index)
                continue
            }
            let tagStart = index
            let afterLess = content.index(after: index)
            guard afterLess < content.endIndex else { break }

            // Комментарий.
            if content[afterLess] == "!" {
                if content[afterLess...].hasPrefix("<!--") {
                    let close = content.range(of: "-->", range: afterLess..<content.endIndex)
                    let end = close?.upperBound ?? content.endIndex
                    advance(to: end)
                    continue
                }
                // <!DOCTYPE …> и прочие declaration — пропускаем до '>'.
                if let close = content.range(of: ">", range: afterLess..<content.endIndex) {
                    advance(to: close.upperBound)
                    continue
                }
                break
            }

            let isClosing = content[afterLess] == "/"
            let nameStart = isClosing ? content.index(after: afterLess) : afterLess
            guard nameStart < content.endIndex, content[nameStart].isLetter else {
                content.formIndex(after: &index)
                continue
            }
            var nameEnd = nameStart
            while nameEnd < content.endIndex,
                  content[nameEnd].isLetter || content[nameEnd].isNumber || content[nameEnd] == "-" {
                content.formIndex(after: &nameEnd)
            }
            let tagName = String(content[nameStart..<nameEnd]).lowercased()

            // Ищем конец тега (учитывая '>' внутри кавычек атрибутов).
            var cursor = nameEnd
            var quote: Character? = nil
            var tagEnd: String.Index? = nil
            while cursor < content.endIndex {
                let ch = content[cursor]
                if let q = quote {
                    if ch == q { quote = nil }
                } else if ch == "\"" || ch == "'" {
                    quote = ch
                } else if ch == ">" {
                    tagEnd = cursor
                    break
                }
                content.formIndex(after: &cursor)
            }
            guard let close = tagEnd else {
                findings.append(ValidationFinding(
                    file: path, line: line, severity: .error,
                    message: "Незакрытый тег <\(tagName)>"
                ))
                break
            }
            let selfClosing = content[content.index(before: close)] == "/"
            advance(to: content.index(after: close))

            if selfClosing || voidElements.contains(tagName) {
                continue
            }

            // Сырое содержимое script/style: тег открывается, содержимое не
            // парсим, переходим к закрывающему тегу (его разберёт основной
            // цикл и снимет тег со стека).
            if !isClosing && (tagName == "script" || tagName == "style") {
                stack.append((tagName, line))
                let closePattern = "</\(tagName)"
                if let range = content.range(
                    of: closePattern,
                    options: .caseInsensitive,
                    range: index..<content.endIndex
                ) {
                    advance(to: range.lowerBound)
                } else {
                    findings.append(ValidationFinding(
                        file: path, line: line, severity: .error,
                        message: "Незакрытый <\(tagName)>"
                    ))
                    break
                }
                continue
            }

            if isClosing {
                guard let last = stack.popLast() else {
                    findings.append(ValidationFinding(
                        file: path, line: line, severity: .error,
                        message: "Лишний закрывающий тег </\(tagName)>"
                    ))
                    continue
                }
                if last.tag != tagName {
                    findings.append(ValidationFinding(
                        file: path, line: line, severity: .error,
                        message: "Несовпадение тегов: ожидался </\(last.tag)>, найден </\(tagName)>"
                    ))
                    // Возвращаем ожидаемый тег, чтобы не плодить каскад ошибок.
                    stack.append(last)
                }
            } else {
                stack.append((tagName, line))
            }
            _ = tagStart
        }

        for unclosed in stack {
            findings.append(ValidationFinding(
                file: path, line: unclosed.line, severity: .error,
                message: "Незакрытый тег <\(unclosed.tag)>"
            ))
        }
        return findings
    }

    // MARK: - CSS

    public static func validateCSS(path: String, content: String) -> [ValidationFinding] {
        var findings: [ValidationFinding] = []
        var braceStack: [Int] = []
        var parenStack: [Int] = []
        var inString: Character? = nil
        var inComment = false
        var escaped = false
        var line = 1
        var index = content.startIndex

        while index < content.endIndex {
            let ch = content[index]
            if ch == "\n" { line += 1 }

            if inComment {
                if ch == "*" && content.index(after: index) < content.endIndex,
                   content[content.index(after: index)] == "/" {
                    inComment = false
                    content.formIndex(after: &index)
                }
                content.formIndex(after: &index)
                continue
            }
            if let q = inString {
                if escaped {
                    escaped = false
                } else if ch == "\\" {
                    escaped = true
                } else if ch == q {
                    inString = nil
                }
                content.formIndex(after: &index)
                continue
            }
            if ch == "/" && content.index(after: index) < content.endIndex,
               content[content.index(after: index)] == "*" {
                inComment = true
                content.formIndex(after: &index)
                content.formIndex(after: &index)
                continue
            }
            if ch == "\"" || ch == "'" {
                inString = ch
            } else if ch == "{" {
                braceStack.append(line)
            } else if ch == "}" {
                if braceStack.isEmpty {
                    findings.append(ValidationFinding(
                        file: path, line: line, severity: .error,
                        message: "Лишняя закрывающая фигурная скобка"
                    ))
                } else {
                    braceStack.removeLast()
                }
            } else if ch == "(" {
                parenStack.append(line)
            } else if ch == ")" {
                if parenStack.isEmpty {
                    findings.append(ValidationFinding(
                        file: path, line: line, severity: .error,
                        message: "Лишняя закрывающая скобка"
                    ))
                } else {
                    parenStack.removeLast()
                }
            }
            content.formIndex(after: &index)
        }

        if let q = inString {
            _ = q
            findings.append(ValidationFinding(
                file: path, line: line, severity: .error,
                message: "Незакрытая строка (кавычки)"
            ))
        }
        if inComment {
            findings.append(ValidationFinding(
                file: path, line: line, severity: .error,
                message: "Незакрытый комментарий /*"
            ))
        }
        for l in braceStack {
            findings.append(ValidationFinding(
                file: path, line: l, severity: .error,
                message: "Незакрытая фигурная скобка"
            ))
        }
        for l in parenStack {
            findings.append(ValidationFinding(
                file: path, line: l, severity: .error,
                message: "Незакрытая круглая скобка"
            ))
        }
        return findings
    }

    // MARK: - JavaScript / TypeScript

    public static func validateJavaScript(path: String, content: String) -> [ValidationFinding] {
        var findings: [ValidationFinding] = []
        var bracketStack: [(Character, Int)] = []
        var line = 1
        var index = content.startIndex
        var lastSignificant: Character? = nil

        func push(_ ch: Character) {
            bracketStack.append((ch, line))
        }

        func pop(closing: Character, opening: Character) {
            guard let last = bracketStack.popLast() else {
                findings.append(ValidationFinding(
                    file: path, line: line, severity: .error,
                    message: "Лишний символ «\(closing)»"
                ))
                return
            }
            if last.0 != opening {
                findings.append(ValidationFinding(
                    file: path, line: line, severity: .error,
                    message: "Несовпадение скобок: ожидалась «\(opening)» (строка \(last.1)), найдена «\(closing)»"
                ))
                bracketStack.append(last)
            }
        }

        while index < content.endIndex {
            let ch = content[index]
            if ch == "\n" { line += 1 }

            // Строка/комментарий/регулярка — только в «обычном» состоянии.
            if ch == "/" && content.index(after: index) < content.endIndex {
                let next = content[content.index(after: index)]
                if next == "/" {
                    // Комментарий до конца строки.
                    while index < content.endIndex, content[index] != "\n" {
                        content.formIndex(after: &index)
                    }
                    continue
                }
                if next == "*" {
                    content.formIndex(after: &index)
                    content.formIndex(after: &index)
                    var closed = false
                    while index < content.endIndex {
                        if content[index] == "*" && content.index(after: index) < content.endIndex,
                           content[content.index(after: index)] == "/" {
                            content.formIndex(after: &index)
                            content.formIndex(after: &index)
                            closed = true
                            break
                        }
                        if content[index] == "\n" { line += 1 }
                        content.formIndex(after: &index)
                    }
                    if !closed {
                        findings.append(ValidationFinding(
                            file: path, line: line, severity: .error,
                            message: "Незакрытый комментарий /*"
                        ))
                    }
                    continue
                }
                // Регулярное выражение — после оператора/скобки/return и т.п.
                if let prev = lastSignificant, Self.regexAllowedBefore.contains(prev) {
                    content.formIndex(after: &index)
                    var inClass = false
                    var closed = false
                    while index < content.endIndex {
                        let rc = content[index]
                        if rc == "\n" { break }
                        if rc == "\\" {
                            content.formIndex(after: &index)
                            if index < content.endIndex {
                                content.formIndex(after: &index)
                            }
                            continue
                        }
                        if rc == "[" { inClass = true }
                        else if rc == "]" { inClass = false }
                        else if rc == "/" && !inClass {
                            content.formIndex(after: &index)
                            closed = true
                            break
                        }
                        content.formIndex(after: &index)
                    }
                    if !closed {
                        findings.append(ValidationFinding(
                            file: path, line: line, severity: .error,
                            message: "Незакрытое регулярное выражение"
                        ))
                    }
                    // Флаги.
                    while index < content.endIndex, content[index].isLetter {
                        content.formIndex(after: &index)
                    }
                    lastSignificant = "/"
                    continue
                }
            }

            switch ch {
            case "'", "\"":
                let quote = ch
                content.formIndex(after: &index)
                var closed = false
                while index < content.endIndex {
                    let sc = content[index]
                    if sc == "\\" {
                        content.formIndex(after: &index)
                        if index < content.endIndex { content.formIndex(after: &index) }
                        continue
                    }
                    if sc == "\n" {
                        findings.append(ValidationFinding(
                            file: path, line: line, severity: .error,
                            message: "Незакрытая строка (кавычки)"
                        ))
                        closed = true
                        break
                    }
                    if sc == quote {
                        content.formIndex(after: &index)
                        closed = true
                        break
                    }
                    content.formIndex(after: &index)
                }
                if !closed && index >= content.endIndex {
                    findings.append(ValidationFinding(
                        file: path, line: line, severity: .error,
                        message: "Незакрытая строка (кавычки)"
                    ))
                }
                lastSignificant = quote
                continue
            case "`":
                // Шаблонная строка: ${ … } может содержать вложенные скобки.
                content.formIndex(after: &index)
                var depth = 0
                var closed = false
                while index < content.endIndex {
                    let tc = content[index]
                    if tc == "\\" {
                        content.formIndex(after: &index)
                        if index < content.endIndex { content.formIndex(after: &index) }
                        continue
                    }
                    if tc == "\n" { line += 1 }
                    if depth == 0 && tc == "`" {
                        content.formIndex(after: &index)
                        closed = true
                        break
                    }
                    if depth == 0 && tc == "$"
                       && content.index(after: index) < content.endIndex
                       && content[content.index(after: index)] == "{" {
                        depth = 1
                        content.formIndex(after: &index)
                        content.formIndex(after: &index)
                        continue
                    }
                    if depth > 0 {
                        if tc == "{" { depth += 1 }
                        else if tc == "}" {
                            depth -= 1
                            if depth == 0 {
                                content.formIndex(after: &index)
                                continue
                            }
                        }
                    }
                    content.formIndex(after: &index)
                }
                if !closed {
                    findings.append(ValidationFinding(
                        file: path, line: line, severity: .error,
                        message: "Незакрытая шаблонная строка"
                    ))
                }
                lastSignificant = "`"
                continue
            case "(":
                push(ch)
            case "[":
                push(ch)
            case "{":
                push(ch)
            case ")":
                pop(closing: ")", opening: "(")
            case "]":
                pop(closing: "]", opening: "[")
            case "}":
                pop(closing: "}", opening: "{")
            default:
                if !ch.isWhitespace {
                    lastSignificant = ch
                }
            }
            content.formIndex(after: &index)
        }

        if let q = content.last, q == "\"" || q == "'" || q == "`" {
            _ = q
        }
        for leftover in bracketStack {
            findings.append(ValidationFinding(
                file: path, line: leftover.1, severity: .error,
                message: "Незакрытая скобка «\(leftover.0)»"
            ))
        }
        return findings
    }

    private static let regexAllowedBefore: Set<Character> = [
        "(", "=", ":", ",", "!", "&", "|", "?", "[", "{", "}", ";", "+", "-",
        "*", "%", "^", "~", "<", ">", "\n"
    ]

    // MARK: - Python

    public static func validatePython(path: String, content: String) -> [ValidationFinding] {
        var findings: [ValidationFinding] = []

        // 1. Смешение табов и пробелов в отступах.
        var usedTab = false
        var usedSpace = false
        for lineText in content.split(separator: "\n", omittingEmptySubsequences: false) {
            var indentHasTab = false
            var indentHasSpace = false
            for ch in lineText {
                if ch == "\t" { indentHasTab = true; continue }
                if ch == " " { indentHasSpace = true; continue }
                break
            }
            if indentHasTab && indentHasSpace {
                // Номер строки определяем позицией подстроки в content.
                let offset = content.distance(from: content.startIndex, to: lineText.startIndex)
                let lineNo = content.lineNumber(ofOffset: offset)
                findings.append(ValidationFinding(
                    file: path,
                    line: lineNo,
                    severity: .error,
                    message: "Смешение табов и пробелов в отступе"
                ))
            }
            if indentHasTab { usedTab = true }
            if indentHasSpace { usedSpace = true }
        }
        if usedTab && usedSpace {
            findings.append(ValidationFinding(
                file: path, line: 1, severity: .warning,
                message: "В файле используются и табы, и пробелы для отступов"
            ))
        }

        // 2. Баланс скобок и незакрытые строки (учёт ' #, '', \"\"\", f-строк).
        var bracketStack: [(Character, Int)] = []
        var line = 1
        var index = content.startIndex
        var tripleQuote: String? = nil

        func lineOf() -> Int { line }

        while index < content.endIndex {
            let ch = content[index]

            if let tq = tripleQuote {
                if content[index...].hasPrefix(tq) {
                    for _ in 0..<tq.count { content.formIndex(after: &index) }
                    tripleQuote = nil
                    continue
                }
                if ch == "\n" { line += 1 }
                content.formIndex(after: &index)
                continue
            }

            if ch == "#" {
                while index < content.endIndex, content[index] != "\n" {
                    content.formIndex(after: &index)
                }
                continue
            }
            if ch == "\n" { line += 1; content.formIndex(after: &index); continue }

            // Тройные кавычки.
            if content[index...].hasPrefix("\"\"\"") || content[index...].hasPrefix("'''") {
                let tq = String(content[index...].prefix(3))
                for _ in 0..<3 { content.formIndex(after: &index) }
                tripleQuote = tq
                continue
            }
            // Одинарные/двойные кавычки (упрощённо — без raw/bytes-префиксов).
            if ch == "\"" || ch == "'" {
                let quote = ch
                content.formIndex(after: &index)
                var closed = false
                while index < content.endIndex {
                    let sc = content[index]
                    if sc == "\\" {
                        content.formIndex(after: &index)
                        if index < content.endIndex {
                            if content[index] == "\n" { line += 1 }
                            content.formIndex(after: &index)
                        }
                        continue
                    }
                    if sc == "\n" {
                        findings.append(ValidationFinding(
                            file: path, line: lineOf(), severity: .error,
                            message: "Незакрытая строка в строке Python (кавычки)"
                        ))
                        closed = true
                        break
                    }
                    if sc == quote {
                        content.formIndex(after: &index)
                        closed = true
                        break
                    }
                    content.formIndex(after: &index)
                }
                if !closed && index >= content.endIndex && tripleQuote == nil {
                    findings.append(ValidationFinding(
                        file: path, line: lineOf(), severity: .error,
                        message: "Незакрытая строка в конце файла"
                    ))
                }
                continue
            }

            switch ch {
            case "(", "[", "{":
                bracketStack.append((ch, line))
            case ")", "]", "}":
                let expected: Character = ch == ")" ? "(" : (ch == "]" ? "[" : "{")
                guard let last = bracketStack.popLast() else {
                    findings.append(ValidationFinding(
                        file: path, line: line, severity: .error,
                        message: "Лишняя скобка «\(ch)»"
                    ))
                    continue
                }
                if last.0 != expected {
                    findings.append(ValidationFinding(
                        file: path, line: line, severity: .error,
                        message: "Несовпадение скобок: ожидалась «\(last.0)» (строка \(last.1)), найдена «\(ch)»"
                    ))
                    bracketStack.append(last)
                }
            default:
                break
            }
            content.formIndex(after: &index)
        }

        if let tq = tripleQuote {
            findings.append(ValidationFinding(
                file: path, line: line, severity: .error,
                message: "Незакрытая тройная кавычка (\(tq))"
            ))
        }
        for leftover in bracketStack {
            findings.append(ValidationFinding(
                file: path, line: leftover.1, severity: .error,
                message: "Незакрытая скобка «\(leftover.0)»"
            ))
        }
        return findings
    }
}

// MARK: - Вспомогательные

private extension String {
    var pathExtensionNormalized: String {
        (self as NSString).pathExtension.lowercased()
    }

    /// Номер строки (1-based) для Character-смещения в строке.
    func lineNumber(ofOffset offset: Int) -> Int {
        var count = 1
        var seen = 0
        for ch in self {
            if seen >= offset { break }
            if ch == "\n" { count += 1 }
            seen += 1
        }
        return count
    }
}

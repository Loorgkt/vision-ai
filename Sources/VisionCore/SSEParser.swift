import Foundation

/// Парсер Server-Sent Events (формат OpenAI-совместимых потоков).
/// Чистая логика без сети — полностью покрывается юнит-тестами.
///
/// Правила SSE:
/// - строки разделяются переводом строки (\n, \r\n или \r);
/// - строки, начинающиеся с «:», — комментарии;
/// - «data:<значение>» — полезная нагрузка (один пробел после двоеточия опционален);
/// - пустая строка — конец события; данные нескольких `data:`-строк склеиваются `\n`.
public struct SSEParser: Sendable {
    private var buffer: String = ""
    private var dataLines: [String] = []

    public init() {}

    /// Принять кусок потока (без учёта границ строк), вернуть завершённые события.
    public mutating func feed(_ chunk: String) -> [String] {
        buffer += chunk
        buffer = Self.normalizeNewlines(buffer)
        var events: [String] = []

        while let newlineIndex = buffer.firstIndex(of: "\n") {
            var line = String(buffer[buffer.startIndex..<newlineIndex])
            buffer = String(buffer[buffer.index(after: newlineIndex)...])
            if line.hasSuffix("\r") { line.removeLast() }
            appendLine(line, to: &events)
        }
        return events
    }

    /// SSE допускает \r\n, \n и \r как разделители строк (спецификация HTML).
    /// В Swift «\r\n» — одна графема: без нормализации поиск "\n" находит её не всегда.
    static func normalizeNewlines(_ text: String) -> String {
        text
            .replacingOccurrences(of: "\r\n", with: "\n")
            .replacingOccurrences(of: "\r", with: "\n")
    }

    /// Завершить поток: вернуть хвостовые события (последний блок может не закрываться пустой строкой).
    public mutating func finish() -> [String] {
        var events: [String] = []
        let tail = Self.normalizeNewlines(buffer)
        buffer = ""
        if !tail.isEmpty {
            for rawLine in tail.split(separator: "\n", omittingEmptySubsequences: false) {
                appendLine(String(rawLine), to: &events)
            }
        }
        flushData(to: &events)
        return events
    }

    private mutating func appendLine(_ line: String, to events: inout [String]) {
        if line.isEmpty {
            flushData(to: &events)
            return
        }
        if line.hasPrefix(":") { return }               // комментарий
        if line.hasPrefix("data:") {
            var value = String(line.dropFirst(5))
            if value.hasPrefix(" ") { value.removeFirst() }
            dataLines.append(value)
            return
        }
        // event:, id:, retry: — для chat/completions не нужны, игнорируем
    }

    private mutating func flushData(to events: inout [String]) {
        guard !dataLines.isEmpty else { return }
        events.append(dataLines.joined(separator: "\n"))
        dataLines.removeAll()
    }
}

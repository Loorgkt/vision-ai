// Subtitles.swift — работа с субтитрами (SRT): разбор, сериализация,
// валидация, нарезка по таймлайну. Полностью текстовый формат —
// реальная логика, тестируемая на любой платформе.

import Foundation

public struct SubtitleCue: Codable, Equatable, Sendable {
    public var index: Int
    public var start: TimeInterval
    public var end: TimeInterval
    public var text: String

    public init(index: Int, start: TimeInterval, end: TimeInterval, text: String) {
        self.index = index
        self.start = start
        self.end = end
        self.text = text
    }
}

public struct SubtitleTrack: Codable, Equatable, Sendable {
    public var cues: [SubtitleCue]

    public init(cues: [SubtitleCue] = []) {
        self.cues = cues
    }

    public func cue(at time: TimeInterval) -> SubtitleCue? {
        cues.first { time >= $0.start && time <= $0.end }
    }
}

public enum SubtitleError: Error, Equatable, CustomStringConvertible {
    case malformedTimestamp(String)
    case malformedCue(Int)
    case invalidRange(Int)

    public var description: String {
        switch self {
        case .malformedTimestamp(let s): return "Некорректная метка времени: \(s)"
        case .malformedCue(let i): return "Некорректный блок субтитра #\(i)"
        case .invalidRange(let i): return "end <= start в субтитре #\(i)"
        }
    }
}

public enum SRT {
    /// Разбор SRT-текста в дорожку.
    public static func parse(_ text: String) throws -> SubtitleTrack {
        let normalized = text.replacingOccurrences(of: "\r\n", with: "\n")
        let blocks = normalized.components(separatedBy: "\n\n")
        var cues: [SubtitleCue] = []
        var expectedIndex = 1
        for block in blocks {
            let lines = block.split(separator: "\n", omittingEmptySubsequences: false)
                .map(String.init)
                .filter { !$0.trimmingCharacters(in: .whitespaces).isEmpty }
            guard !lines.isEmpty else { continue }
            guard lines.count >= 2 else { throw SubtitleError.malformedCue(expectedIndex) }
            // Индекс (необязателен, но ожидается).
            var lineOffset = 0
            if Int(lines[0].trimmingCharacters(in: .whitespaces)) != nil {
                lineOffset = 1
            }
            guard lines.count > lineOffset + 1 else {
                throw SubtitleError.malformedCue(expectedIndex)
            }
            let times = lines[lineOffset]
                .replacingOccurrences(of: "-->", with: "|")
                .split(separator: "|")
                .map { $0.trimmingCharacters(in: .whitespaces) }
            guard times.count == 2 else {
                throw SubtitleError.malformedCue(expectedIndex)
            }
            let start = try parseTimestamp(times[0])
            let end = try parseTimestamp(times[1])
            guard end > start else {
                throw SubtitleError.invalidRange(expectedIndex)
            }
            let content = lines[(lineOffset + 1)...].joined(separator: "\n")
            cues.append(SubtitleCue(
                index: expectedIndex, start: start, end: end, text: content
            ))
            expectedIndex += 1
        }
        return SubtitleTrack(cues: cues)
    }

    /// Сериализация дорожки в SRT (нумерация сквозная, временна́я метка
    /// в формате 00:00:00,000).
    public static func serialize(_ track: SubtitleTrack) -> String {
        var blocks: [String] = []
        for (offset, cue) in track.cues.enumerated() {
            let block = """
            \(offset + 1)
            \(timestamp(cue.start)) --> \(timestamp(cue.end))
            \(cue.text)
            """
            blocks.append(block)
        }
        return blocks.joined(separator: "\n\n") + (blocks.isEmpty ? "" : "\n")
    }

    /// Нарезка дорожки по интервалам монтажа (длительности, выходящие за
    /// пределы, обрезаются; попавшие целиком — отбрасываются).
    public static func trim(_ track: SubtitleTrack, to duration: TimeInterval) -> SubtitleTrack {
        var cues: [SubtitleCue] = []
        for cue in track.cues {
            if cue.start >= duration { continue }
            var c = cue
            if c.end > duration { c.end = duration }
            if c.end > c.start { cues.append(c) }
        }
        return SubtitleTrack(cues: cues)
    }

    /// Наложение: объединение двух дорожек с перенумерацией.
    public static func merge(_ a: SubtitleTrack, _ b: SubtitleTrack) -> SubtitleTrack {
        let all = (a.cues + b.cues).sorted { $0.start < $1.start }
        var renumbered: [SubtitleCue] = []
        for (i, cue) in all.enumerated() {
            var c = cue
            c.index = i + 1
            renumbered.append(c)
        }
        return SubtitleTrack(cues: renumbered)
    }

    // MARK: - Время

    public static func parseTimestamp(_ raw: String) throws -> TimeInterval {
        // 00:00:01,500 или 00:00:01.500
        let cleaned = raw.replacingOccurrences(of: ",", with: ".")
        let parts = cleaned.split(separator: ":")
        guard parts.count == 3,
              let h = Double(parts[0]),
              let m = Double(parts[1]),
              parts[2].count >= 3,
              let s = Double(parts[2]) else {
            throw SubtitleError.malformedTimestamp(raw)
        }
        return h * 3600 + m * 60 + s
    }

    public static func timestamp(_ t: TimeInterval) -> String {
        let totalMs = Int((max(0, t) * 1000).rounded())
        let ms = totalMs % 1000
        let totalSec = totalMs / 1000
        let s = totalSec % 60
        let m = (totalSec / 60) % 60
        let h = totalSec / 3600
        return String(format: "%02d:%02d:%02d,%03d", h, m, s, ms)
    }
}

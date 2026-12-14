// AIEditPlanner.swift — ИИ-планирование монтажа: промпт → ответ модели
// (```vision-edl JSON) → разбор → валидация → применение к таймлайну.

import Foundation
import VisionCore

public struct EditPlan: Codable, Equatable, Sendable {
    public var summary: String
    public var timeline: VideoTimeline
    public var subtitlesSRT: String?

    public init(summary: String, timeline: VideoTimeline, subtitlesSRT: String? = nil) {
        self.summary = summary
        self.timeline = timeline
        self.subtitlesSRT = subtitlesSRT
    }
}

public enum EditPlanError: Error, Equatable, CustomStringConvertible {
    case noBlockInResponse
    case malformedJSON(String)
    case validation([String])

    public var description: String {
        switch self {
        case .noBlockInResponse: return "В ответе нет блока ```vision-edl"
        case .malformedJSON(let d): return "Некорректный JSON плана монтажа: \(d)"
        case .validation(let p): return "План монтажа отклонён: \(p.joined(separator: "; "))"
        }
    }
}

public enum EditPlannerPrompt {
    public static let system = """
    Ты — видеомонтажёр. Ответь ТОЛЬКО одним блоком ```vision-edl с JSON:
    {"summary":"...", "timeline":{"clips":[{"id":"c1","name":"...","duration":12.5,"hasAudio":true}],
     "segments":[{"clipID":"c1","startInClip":0,"endInClip":5,"transitionAfter":"crossfade","effects":[]}],
     "audio":[{"source":{"clipAudio":{"clipID":"c1"}},"volume":1,"fadeIn":0,"fadeOut":0}],
     "width":1920,"height":1080,"fps":30},
     "subtitlesSRT":"опционально, строка SRT"}
    Допустимые переходы: cut, crossfade, dissolve, wipeLeft.
    Допустимые эффекты: grayscale, sepia, speedUp, slowDown, reverse, fadeIn, fadeOut.
    Диапазоны сегментов — внутри длительности клипов, end > start.
    """

    public static func user(clips: [VideoClip], request: String) -> String {
        let list = clips.map {
            "- \($0.id): «\($0.name)», \($0.duration) с, аудио: \($0.hasAudio ? "да" : "нет")"
        }.joined(separator: "\n")
        return "Исходники:\n\(list)\n\nЗАДАЧА МОНТАЖА: \(request)"
    }
}

public enum EditPlanParser {
    public static func parse(_ text: String) throws -> EditPlan {
        guard let start = text.range(of: "```vision-edl"),
              let end = text.range(of: "```", range: start.upperBound..<text.endIndex) else {
            throw EditPlanError.noBlockInResponse
        }
        var jsonPart = String(text[start.upperBound..<end.lowerBound])
        if let nl = jsonPart.firstIndex(of: "\n") {
            let firstLine = jsonPart[jsonPart.startIndex..<nl]
            if !firstLine.contains("{") {
                jsonPart = String(jsonPart[jsonPart.index(after: nl)...])
            }
        }
        guard let data = jsonPart.data(using: .utf8) else {
            throw EditPlanError.malformedJSON("не UTF-8")
        }
        let plan: EditPlan
        do {
            plan = try JSONDecoder().decode(EditPlan.self, from: data)
        } catch {
            throw EditPlanError.malformedJSON("\(error)")
        }
        try validate(plan)
        return plan
    }

    public static func validate(_ plan: EditPlan) throws {
        var problems = VideoValidator.validate(plan.timeline)
        if plan.summary.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            problems.append("пустое summary")
        }
        if let srt = plan.subtitlesSRT, !srt.isEmpty {
            do {
                let track = try SRT.parse(srt)
                for cue in track.cues where cue.end <= cue.start {
                    problems.append("субтитр #\(cue.index): end <= start")
                }
            } catch {
                problems.append("SRT: \(error)")
            }
        }
        guard problems.isEmpty else { throw EditPlanError.validation(problems) }
    }
}

public struct AIEditPlanner: Sendable {
    public init() {}

    public func plan(
        driver: ChatDriver, clips: [VideoClip], request: String
    ) async throws -> EditPlan {
        let history = [ChatMessage(
            conversationID: "video", role: .user,
            content: EditPlannerPrompt.user(clips: clips, request: request)
        )]
        var text = ""
        for try await event in driver.stream(history: history, systemPrompt: EditPlannerPrompt.system) {
            if case .delta(let chunk) = event { text += chunk }
        }
        return try EditPlanParser.parse(text)
    }
}

/// Сборка итогового манифеста экспорта.
public enum VideoExportBuilder {
    public static func build(plan: EditPlan, outputName: String) throws -> VideoExportManifest {
        guard VideoValidator.validate(plan.timeline).isEmpty else {
            throw VideoProjectError.invalidPlan(VideoValidator.validate(plan.timeline))
        }
        var subtitles: SubtitleTrack?
        if let srt = plan.subtitlesSRT, !srt.isEmpty {
            subtitles = try SRT.parse(srt)
            subtitles = SRT.trim(subtitles!, to: plan.timeline.totalDuration())
        }
        return VideoExportManifest(
            timeline: plan.timeline,
            subtitles: subtitles,
            outputName: outputName
        )
    }
}

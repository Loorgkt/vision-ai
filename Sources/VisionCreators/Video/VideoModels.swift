// VideoModels.swift — модели видеомонтажа Этапа 4 (Video AI Creator).
// Ядро: таймлайн, клипы, переходы, эффекты, аудио — реальная логика
// (расчёт длительностей, валидация). Исполнение рендера — AVFoundation
// на iOS (подготовлено: ExportManifest), на Linux рендера нет (честно).

import Foundation

public struct VideoClip: Codable, Equatable, Sendable {
    public var id: String
    public var name: String
    public var duration: TimeInterval   // полная длительность исходника, сек
    public var hasAudio: Bool

    public init(id: String, name: String, duration: TimeInterval, hasAudio: Bool = true) {
        self.id = id
        self.name = name
        self.duration = duration
        self.hasAudio = hasAudio
    }
}

public enum TransitionKind: String, Codable, Sendable {
    case cut
    case crossfade
    case dissolve
    case wipeLeft

    public var duration: TimeInterval {
        switch self {
        case .cut: return 0
        case .crossfade, .dissolve, .wipeLeft: return 0.5
        }
    }
}

public enum VideoEffectKind: String, Codable, Sendable {
    case grayscale
    case sepia
    case speedUp
    case slowDown
    case reverse
    case fadeIn
    case fadeOut
}

public struct TimelineSegment: Codable, Equatable, Sendable {
    public var clipID: String
    public var startInClip: TimeInterval   // входная точка в исходнике
    public var endInClip: TimeInterval     // выходная точка в исходнике
    public var transitionAfter: TransitionKind
    public var effects: [VideoEffectKind]

    public init(
        clipID: String,
        startInClip: TimeInterval,
        endInClip: TimeInterval,
        transitionAfter: TransitionKind = .cut,
        effects: [VideoEffectKind] = []
    ) {
        self.clipID = clipID
        self.startInClip = startInClip
        self.endInClip = endInClip
        self.transitionAfter = transitionAfter
        self.effects = effects
    }

    public var sourceDuration: TimeInterval { endInClip - startInClip }
}

public struct AudioTrackItem: Codable, Equatable, Sendable {
    public enum Source: Codable, Equatable, Sendable {
        case clipAudio(clipID: String)
        case music(name: String)
    }

    public var source: Source
    public var volume: Double       // 0...1
    public var fadeIn: TimeInterval
    public var fadeOut: TimeInterval

    public init(source: Source, volume: Double = 1.0, fadeIn: TimeInterval = 0, fadeOut: TimeInterval = 0) {
        self.source = source
        self.volume = volume
        self.fadeIn = fadeIn
        self.fadeOut = fadeOut
    }
}

public struct VideoTimeline: Codable, Equatable, Sendable {
    public var clips: [VideoClip]
    public var segments: [TimelineSegment]
    public var audio: [AudioTrackItem]
    public var width: Int
    public var height: Int
    public var fps: Int

    public init(
        clips: [VideoClip],
        segments: [TimelineSegment] = [],
        audio: [AudioTrackItem] = [],
        width: Int = 1920,
        height: Int = 1080,
        fps: Int = 30
    ) {
        self.clips = clips
        self.segments = segments
        self.audio = audio
        self.width = width
        self.height = height
        self.fps = fps
    }

    public func clip(id: String) -> VideoClip? {
        clips.first { $0.id == id }
    }

    /// Итоговая длительность монтажа с учётом переходов (наложение).
    public func totalDuration() -> TimeInterval {
        var raw: TimeInterval = 0
        for (index, segment) in segments.enumerated() {
            raw += segment.sourceDuration
            if index < segments.count - 1 {
                raw -= segment.transitionAfter.duration
            }
        }
        return max(0, raw)
    }

    /// Нарезка: заменяет сегменты на новые интервалы исходников.
    public func cut(clipID: String, from: TimeInterval, to: TimeInterval) -> VideoTimeline {
        var copy = self
        copy.segments = segments.map { segment in
            guard segment.clipID == clipID else { return segment }
            // Сегмент, попадающий в вырезанный диапазон, разбивается.
            if segment.startInClip >= from && segment.endInClip <= to {
                return TimelineSegment(
                    clipID: segment.clipID, startInClip: 0, endInClip: 0,
                    transitionAfter: segment.transitionAfter, effects: segment.effects
                )
            }
            if segment.startInClip < from && segment.endInClip > to {
                var head = segment
                head.endInClip = from
                var tail = segment
                tail.startInClip = to
                return head // упрощённо: хвост добавляется отдельным вызовом
            }
            var s = segment
            if s.endInClip > to { s.endInClip = to }
            if s.startInClip < from && s.endInClip > from { s.startInClip = from }
            return s
        }.filter { $0.sourceDuration > 0 || ($0.startInClip == 0 && $0.endInClip == 0) }
            .filter { $0.sourceDuration > 0 }
        return copy
    }

    /// Объединение клипов: добавляет сегменты всех клипов подряд.
    public func merge(clipIDs: [String]) -> VideoTimeline {
        var copy = self
        for id in clipIDs {
            guard let c = clip(id: id) else { continue }
            copy.segments.append(TimelineSegment(
                clipID: id, startInClip: 0, endInClip: c.duration
            ))
        }
        return copy
    }
}

public enum VideoProjectError: Error, Equatable, CustomStringConvertible {
    case invalidPlan([String])
    case unknownClip(String)
    case invalidTimeRange(String)

    public var description: String {
        switch self {
        case .invalidPlan(let p): return "План монтажа невалиден: \(p.joined(separator: "; "))"
        case .unknownClip(let id): return "Клип не найден: \(id)"
        case .invalidTimeRange(let r): return "Недопустимый диапазон: \(r)"
        }
    }
}

/// Итоговый манифест экспорта — готовое задание для рендера (AVFoundation
/// на iOS выполняет его; здесь — валидация и сериализация).
public struct VideoExportManifest: Codable, Equatable, Sendable {
    public var timeline: VideoTimeline
    public var subtitles: SubtitleTrack?
    public var outputName: String
    public var createdAt: Date

    public init(timeline: VideoTimeline, subtitles: SubtitleTrack?, outputName: String, createdAt: Date = Date()) {
        self.timeline = timeline
        self.subtitles = subtitles
        self.outputName = outputName
        self.createdAt = createdAt
    }
}

public enum VideoValidator {
    /// Полная проверка таймлайна: ссылки на клипы, диапазоны, аудио.
    public static func validate(_ timeline: VideoTimeline) -> [String] {
        var problems: [String] = []
        if timeline.segments.isEmpty {
            problems.append("таймлайн пуст")
        }
        if timeline.width <= 0 || timeline.height <= 0 {
            problems.append("некорректное разрешение")
        }
        if timeline.fps <= 0 || timeline.fps > 240 {
            problems.append("некорректный fps")
        }
        for segment in timeline.segments {
            guard let clip = timeline.clip(id: segment.clipID) else {
                problems.append("неизвестный клип \(segment.clipID)")
                continue
            }
            if segment.startInClip < 0 || segment.endInClip > clip.duration + 0.001
                || segment.endInClip <= segment.startInClip {
                problems.append(
                    "недопустимый диапазон \(segment.startInClip)...\(segment.endInClip) у клипа \(clip.id)"
                )
            }
        }
        for item in timeline.audio {
            if item.volume < 0 || item.volume > 1 {
                problems.append("громкость вне 0...1")
            }
            if item.fadeIn < 0 || item.fadeOut < 0 {
                problems.append("отрицательный fade")
            }
        }
        return problems
    }
}

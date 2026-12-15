import Foundation

/// Условия простого последовательного рендера: неподдерживаемые данные не теряются молча.
public enum VideoRenderSupport {
    public static func problems(timeline: VideoTimeline, subtitles: String) -> [String] {
        var issues = VideoValidator.validate(timeline)
        if !subtitles.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            issues.append("Рендер субтитров не поддерживается")
        }
        if !timeline.audio.isEmpty {
            issues.append("Отдельные аудиодорожки не поддерживаются")
        }
        if timeline.segments.contains(where: { $0.transitionAfter != .cut }) {
            issues.append("Переходы кроме склейки не поддерживаются")
        }
        if timeline.segments.contains(where: { !$0.effects.isEmpty }) {
            issues.append("Видеоэффекты не поддерживаются")
        }
        return issues
    }
}

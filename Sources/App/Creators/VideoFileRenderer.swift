import Foundation
import AVFoundation
import VisionCreators

/// Ограниченный рендер локальных клипов: последовательная склейка без эффектов.
/// Планы с неподдерживаемыми возможностями отклоняются, а не экспортируются молча.
enum VideoFileRenderer {
    enum RenderError: LocalizedError {
        case unsupported(String)
        case missingVideo(String)
        case exportFailed(String)
        var errorDescription: String? {
            switch self {
            case .unsupported(let message): return message
            case .missingVideo(let id): return "Исходный видеофайл для клипа \(id) не найден."
            case .exportFailed(let message): return "Не удалось экспортировать видео: \(message)"
            }
        }
    }

    static func render(timeline: VideoTimeline, subtitles: String, store: CreatorStore, projectID: String) async throws -> URL {
        let problems = VideoRenderSupport.problems(timeline: timeline, subtitles: subtitles)
        guard problems.isEmpty else { throw RenderError.unsupported(problems.joined(separator: "\n")) }
        let scratch = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: scratch, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: scratch) }
        let composition = AVMutableComposition()
        guard let videoTrack = composition.addMutableTrack(withMediaType: .video, preferredTrackID: kCMPersistentTrackID_Invalid),
              let audioTrack = composition.addMutableTrack(withMediaType: .audio, preferredTrackID: kCMPersistentTrackID_Invalid) else {
            throw RenderError.exportFailed("не удалось создать дорожки")
        }
        var position = CMTime.zero
        var sourceTransform: CGAffineTransform?
        var sourceSize: CGSize?
        for segment in timeline.segments {
            let data: Data
            do { data = try store.readFile(projectID: projectID, path: "media/\(segment.clipID).source") }
            catch { throw RenderError.missingVideo(segment.clipID) }
            let file = scratch.appendingPathComponent("\(UUID().uuidString).mov")
            try data.write(to: file, options: .atomic)
            let asset = AVURLAsset(url: file)
            guard let sourceVideo = try await asset.loadTracks(withMediaType: .video).first else {
                throw RenderError.missingVideo(segment.clipID)
            }
            let transform = try await sourceVideo.load(.preferredTransform)
            let size = try await sourceVideo.load(.naturalSize)
            if let existing = sourceTransform, let priorSize = sourceSize, (existing != transform || priorSize != size) {
                throw RenderError.unsupported("Для склейки нужны исходники с одинаковым размером и ориентацией.")
            }
            sourceTransform = transform
            sourceSize = size
            let range = CMTimeRange(start: CMTime(seconds: segment.startInClip, preferredTimescale: 600),
                                    duration: CMTime(seconds: segment.endInClip - segment.startInClip, preferredTimescale: 600))
            try videoTrack.insertTimeRange(range, of: sourceVideo, at: position)
            if let sourceAudio = try await asset.loadTracks(withMediaType: .audio).first {
                try audioTrack.insertTimeRange(range, of: sourceAudio, at: position)
            }
            position = CMTimeAdd(position, range.duration)
        }
        if let transform = sourceTransform { videoTrack.preferredTransform = transform }
        guard let session = AVAssetExportSession(asset: composition, presetName: AVAssetExportPresetHighestQuality) else {
            throw RenderError.exportFailed("формат экспорта недоступен")
        }
        let outputDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: outputDir, withIntermediateDirectories: true)
        let output = outputDir.appendingPathComponent("vision-video.mp4")
        session.outputURL = output
        session.outputFileType = .mp4
        await withCheckedContinuation { (continuation: CheckedContinuation<Void, Never>) in
            session.exportAsynchronously { continuation.resume() }
        }
        guard session.status == .completed else {
            try? FileManager.default.removeItem(at: outputDir)
            throw RenderError.exportFailed(session.error?.localizedDescription ?? "код \(session.status.rawValue)")
        }
        return output
    }
}

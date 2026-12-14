import XCTest
@testable import VisionCreators
import VisionCore

/// Мок-драйвер для тестов креаторов.
final class CreatorMockDriver: ChatDriver, @unchecked Sendable {
    let descriptor = ModelDescriptor(driverID: "mock", displayName: "Mock", modelName: "mock-1")
    private let lock = NSLock()
    private var queue: [String]
    private(set) var prompts: [String] = []

    init(responses: [String]) { self.queue = responses }

    func stream(
        history: [ChatMessage], systemPrompt: String?
    ) -> AsyncThrowingStream<ChatStreamEvent, Error> {
        let prompt = history.last?.content ?? ""
        lock.lock()
        prompts.append(prompt)
        let response = queue.isEmpty ? "" : queue.removeFirst()
        lock.unlock()
        let descriptor = self.descriptor
        return AsyncThrowingStream { continuation in
            continuation.yield(.started(descriptor))
            var index = response.startIndex
            while index < response.endIndex {
                let next = response.index(index, offsetBy: 9, limitedBy: response.endIndex)
                    ?? response.endIndex
                continuation.yield(.delta(String(response[index..<next])))
                index = next
            }
            continuation.yield(.finished(nil))
            continuation.finish()
        }
    }
}

/// Video AI Creator: субтитры, таймлайн, план монтажа, экспорт.
final class VideoCreatorTests: XCTestCase {

    // MARK: - SRT

    func testSRTRoundtrip() throws {
        let srt = """
        1
        00:00:01,000 --> 00:00:03,500
        Привет, мир!

        2
        00:00:04,000 --> 00:00:06,000
        Вторая строка
        """
        let track = try SRT.parse(srt)
        XCTAssertEqual(track.cues.count, 2)
        XCTAssertEqual(track.cues[0].start, 1.0, accuracy: 0.001)
        XCTAssertEqual(track.cues[0].end, 3.5, accuracy: 0.001)
        XCTAssertEqual(track.cues[1].text, "Вторая строка")

        let serialized = SRT.serialize(track)
        let reparsed = try SRT.parse(serialized)
        XCTAssertEqual(reparsed.cues.map(\.text), ["Привет, мир!", "Вторая строка"])
        XCTAssertEqual(reparsed.cues[0].start, 1.0, accuracy: 0.001)
    }

    func testSRTInvalidTimestampThrows() {
        XCTAssertThrowsError(try SRT.parse("1\nxx --> yy\nтекст"))
    }

    func testSRTInvalidRangeThrows() {
        XCTAssertThrowsError(try SRT.parse("1\n00:00:05,000 --> 00:00:01,000\nx"))
    }

    func testSRTTrimAndMerge() throws {
        let a = SubtitleTrack(cues: [
            SubtitleCue(index: 1, start: 0, end: 2, text: "a"),
            SubtitleCue(index: 2, start: 5, end: 7, text: "b"),
        ])
        let trimmed = SRT.trim(a, to: 3)
        XCTAssertEqual(trimmed.cues.count, 1)
        XCTAssertEqual(trimmed.cues[0].text, "a")

        let b = SubtitleTrack(cues: [
            SubtitleCue(index: 1, start: 1, end: 3, text: "x"),
        ])
        let merged = SRT.merge(a, b)
        XCTAssertEqual(merged.cues.count, 3)
        XCTAssertEqual(merged.cues.map(\.index), [1, 2, 3])
        XCTAssertEqual(merged.cues.map(\.start), [0, 1, 5])
    }

    // MARK: - Таймлайн

    func testTotalDurationAccountsForTransitions() {
        let clips = [VideoClip(id: "c1", name: "A", duration: 10),
                     VideoClip(id: "c2", name: "B", duration: 8)]
        var timeline = VideoTimeline(clips: clips)
        timeline.segments = [
            TimelineSegment(clipID: "c1", startInClip: 0, endInClip: 5, transitionAfter: .crossfade),
            TimelineSegment(clipID: "c2", startInClip: 0, endInClip: 6),
        ]
        // 5 + 6 - 0.5 (наложение crossfade) = 10.5
        XCTAssertEqual(timeline.totalDuration(), 10.5, accuracy: 0.001)
    }

    func testMergeAddsSegments() {
        let clips = [VideoClip(id: "c1", name: "A", duration: 10),
                     VideoClip(id: "c2", name: "B", duration: 8)]
        let timeline = VideoTimeline(clips: clips).merge(clipIDs: ["c1", "c2"])
        XCTAssertEqual(timeline.segments.count, 2)
        XCTAssertEqual(timeline.totalDuration(), 18, accuracy: 0.001)
    }

    func testValidatorCatchesUnknownClipAndBadRange() {
        var timeline = VideoTimeline(clips: [VideoClip(id: "c1", name: "A", duration: 10)])
        timeline.segments = [
            TimelineSegment(clipID: "ghost", startInClip: 0, endInClip: 5),
            TimelineSegment(clipID: "c1", startInClip: 5, endInClip: 20),
        ]
        let problems = VideoValidator.validate(timeline)
        XCTAssertTrue(problems.contains { $0.contains("неизвестный клип") })
        XCTAssertTrue(problems.contains { $0.contains("недопустимый диапазон") })
    }

    func testEmptyTimelineInvalid() {
        let timeline = VideoTimeline(clips: [VideoClip(id: "c1", name: "A", duration: 1)])
        XCTAssertTrue(VideoValidator.validate(timeline).contains("таймлайн пуст"))
    }

    // MARK: - План монтажа ИИ

    func testParseEditPlanThroughMockDriver() async throws {
        let clips = [VideoClip(id: "c1", name: "Открытие", duration: 12),
                     VideoClip(id: "c2", name: "Финал", duration: 9)]
        let planJSON = """
        {"summary":"Собрать ролик из двух клипов",
         "timeline":{"clips":[{"id":"c1","name":"Открытие","duration":12,"hasAudio":true},
                              {"id":"c2","name":"Финал","duration":9,"hasAudio":true}],
          "segments":[{"clipID":"c1","startInClip":0,"endInClip":6,"transitionAfter":"dissolve","effects":["fadeIn"]},
                      {"clipID":"c2","startInClip":0,"endInClip":8,"transitionAfter":"cut","effects":[]}],
          "audio":[{"source":{"clipAudio":{"clipID":"c1"}},"volume":0.9,"fadeIn":1,"fadeOut":2}],
          "width":1920,"height":1080,"fps":30},
         "subtitlesSRT":"1\\n00:00:00,000 --> 00:00:02,000\\nСтарт"}
        """
        let driver = CreatorMockDriver(responses: ["```vision-edl\n\(planJSON)\n```"])
        let plan = try await AIEditPlanner().plan(driver: driver, clips: clips, request: "ролик 15 сек")
        XCTAssertEqual(plan.timeline.segments.count, 2)
        XCTAssertNotNil(plan.subtitlesSRT)
        XCTAssertEqual(driver.prompts.count, 1)
        XCTAssertTrue(driver.prompts[0].contains("Открытие"))

        let manifest = try VideoExportBuilder.build(plan: plan, outputName: "final.mp4")
        XCTAssertEqual(manifest.outputName, "final.mp4")
        XCTAssertNotNil(manifest.subtitles)
        XCTAssertEqual(manifest.timeline.totalDuration(), 13.5, accuracy: 0.001) // 6+8-0.5
    }

    func testParseEditPlanRejectsInvalidTimeline() {
        let badJSON = """
        {"summary":"x","timeline":{"clips":[{"id":"c1","name":"A","duration":5,"hasAudio":true}],
         "segments":[{"clipID":"c1","startInClip":0,"endInClip":99,"transitionAfter":"cut","effects":[]}],
         "audio":[],"width":1920,"height":1080,"fps":30}}
        """
        XCTAssertThrowsError(try EditPlanParser.parse("```vision-edl\n\(badJSON)\n```")) { error in
            guard case EditPlanError.validation = error else {
                return XCTFail("Ожидался validation, получено \(error)")
            }
        }
    }

    func testParseEditPlanWithoutBlockThrows() {
        XCTAssertThrowsError(try EditPlanParser.parse("просто текст"))
    }
}

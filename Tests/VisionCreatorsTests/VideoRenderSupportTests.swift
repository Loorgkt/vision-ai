import XCTest
@testable import VisionCreators

final class VideoRenderSupportTests: XCTestCase {
    private func timeline(_ segment: TimelineSegment) -> VideoTimeline {
        VideoTimeline(clips: [VideoClip(id: "c", name: "clip", duration: 10)], segments: [segment])
    }
    func testSimpleCutAccepted() {
        let t = timeline(TimelineSegment(clipID: "c", startInClip: 0, endInClip: 5))
        XCTAssertTrue(VideoRenderSupport.problems(timeline: t, subtitles: "").isEmpty)
    }
    func testUnsupportedIsReported() {
        let t = timeline(TimelineSegment(clipID: "c", startInClip: 0, endInClip: 5, transitionAfter: .crossfade, effects: [.sepia]))
        let problems = VideoRenderSupport.problems(timeline: t, subtitles: "subtitles")
        XCTAssertEqual(problems.count, 3)
    }
    func testInvalidRangeIsReported() {
        let t = timeline(TimelineSegment(clipID: "c", startInClip: 0, endInClip: 50))
        XCTAssertFalse(VideoRenderSupport.problems(timeline: t, subtitles: "").isEmpty)
    }
}

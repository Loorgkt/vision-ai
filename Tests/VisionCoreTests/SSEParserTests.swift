import XCTest
@testable import VisionCore

final class SSEParserTests: XCTestCase {

    func testSingleEvent() {
        var parser = SSEParser()
        let events = parser.feed("data: {\"a\":1}\n\n")
        XCTAssertEqual(events, ["{\"a\":1}"])
    }

    func testEventSplitAcrossChunks() {
        var parser = SSEParser()
        var events: [String] = []
        events += parser.feed("da")
        events += parser.feed("ta: hello")
        events += parser.feed(" world\n")
        events += parser.feed("\n")
        XCTAssertEqual(events, ["hello world"])
    }

    func testMultipleEventsInOneChunk() {
        var parser = SSEParser()
        let events = parser.feed("data: one\n\ndata: two\n\n")
        XCTAssertEqual(events, ["one", "two"])
    }

    func testCRLFLineEndings() {
        var parser = SSEParser()
        let events = parser.feed("data: payload\r\n\r\n")
        XCTAssertEqual(events, ["payload"])
    }

    func testCROnlyLineEndings() {
        // Спецификация SSE допускает и один \r как разделитель строк.
        var parser = SSEParser()
        let events = parser.feed("data: payload\r\r")
        XCTAssertEqual(events, ["payload"])
    }

    func testCRLFSplitAcrossChunks() {
        // Граница чанка между \r и \n — типичный случай для сетевых потоков.
        var parser = SSEParser()
        var events: [String] = []
        events += parser.feed("data: part\r")
        events += parser.feed("\n\r\n")
        XCTAssertEqual(events, ["part"])
    }

    func testCommentLinesIgnored() {
        var parser = SSEParser()
        let events = parser.feed(": keep-alive\ndata: real\n\n")
        XCTAssertEqual(events, ["real"])
    }

    func testDoneMarkerPassedThrough() {
        var parser = SSEParser()
        let events = parser.feed("data: [DONE]\n\n")
        XCTAssertEqual(events, ["[DONE]"])
    }

    func testFinishReturnsUnterminatedTail() {
        var parser = SSEParser()
        _ = parser.feed("data: tail-event")
        let events = parser.finish()
        XCTAssertEqual(events, ["tail-event"])
    }

    func testFinishFlushesDataWithoutTrailingNewline() {
        var parser = SSEParser()
        var events: [String] = []
        events += parser.feed("data: a\n")
        events += parser.feed("data: b")
        events += parser.finish()
        XCTAssertEqual(events, ["a\nb"])
    }

    func testEmptyInputProducesNoEvents() {
        var parser = SSEParser()
        XCTAssertTrue(parser.feed("").isEmpty)
        XCTAssertTrue(parser.finish().isEmpty)
    }

    func testMultipleDataLinesJoinWithNewline() {
        var parser = SSEParser()
        let events = parser.feed("data: line1\ndata: line2\n\n")
        XCTAssertEqual(events, ["line1\nline2"])
    }
}

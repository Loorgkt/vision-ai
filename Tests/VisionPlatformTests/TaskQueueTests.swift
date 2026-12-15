import XCTest
@testable import VisionPlatform
@testable import VisionDevEngine

/// Очередь задач: выполнение, повторы, отмена, события, восстановление.
final class TaskQueueTests: XCTestCase {
    private var dir: URL!

    override func setUpWithError() throws {
        dir = FileManager.default.temporaryDirectory
            .appendingPathComponent("queue-tests-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    }

    override func tearDownWithError() throws {
        if let dir, FileManager.default.fileExists(atPath: dir.path) {
            try? FileManager.default.removeItem(at: dir)
        }
    }

    private var stateFile: URL { dir.appendingPathComponent("queue.json") }

    func testCorruptStateIsNotOverwritten() throws {
        let original = Data("{broken".utf8)
        try original.write(to: stateFile)
        let queue = TaskQueue(fileURL: stateFile) { _, _ in }
        XCTAssertThrowsError(try queue.submit(kind: .custom, title: "test"))
        XCTAssertEqual(try Data(contentsOf: stateFile), original)
        XCTAssertTrue(queue.snapshot().isEmpty)
    }

    func testFailedWriteDoesNotAcceptTask() throws {
        let blocker = dir.appendingPathComponent("not-directory")
        try Data("file".utf8).write(to: blocker)
        let queue = TaskQueue(fileURL: blocker.appendingPathComponent("queue.json")) { _, _ in }
        XCTAssertThrowsError(try queue.submit(kind: .custom, title: "test"))
        XCTAssertTrue(queue.snapshot().isEmpty)
    }

    func testSubmitRunDone() async throws {
        let ran = expectation(description: "задача выполнена")
        let queue = TaskQueue(fileURL: stateFile) { task, progress in
            progress(0.5, "половина")
            progress(1.0, "конец")
            ran.fulfill()
        }
        let task = try queue.submit(kind: .custom, title: "тест")
        queue.start()
        let final = await queue.waitUntilFinished(taskID: task.id, timeout: 5)
        await fulfillment(of: [ran], timeout: 5)
        XCTAssertEqual(final?.state, .done)
        XCTAssertEqual(final?.progress, 1.0)
        XCTAssertEqual(final?.attempts, 1)
    }

    func testFailureRetriesThenFails() async throws {
        let attempts = Counter()
        let queue = TaskQueue(fileURL: stateFile) { _, _ in
            attempts.increment()
            throw TaskQueueError.notRunning
        }
        let task = try queue.submit(kind: .custom, title: "всегда падает", maxAttempts: 3)
        queue.start()
        let final = await queue.waitUntilFinished(taskID: task.id, timeout: 8)
        XCTAssertEqual(final?.state, .failed)
        XCTAssertEqual(final?.attempts, 3, "все разрешённые попытки")
        XCTAssertEqual(attempts.value, 3)
        XCTAssertNotNil(final?.lastError)
    }

    func testRetryThenSuccess() async throws {
        let attempts = Counter()
        let queue = TaskQueue(fileURL: stateFile) { _, _ in
            if attempts.increment() < 2 {
                throw TaskQueueError.notRunning
            }
        }
        let task = try queue.submit(kind: .custom, title: "падает один раз", maxAttempts: 2)
        queue.start()
        let final = await queue.waitUntilFinished(taskID: task.id, timeout: 8)
        XCTAssertEqual(final?.state, .done)
        XCTAssertEqual(final?.attempts, 2)
    }

    func testCancelPendingTask() async throws {
        // Обработчик блокирует первую задачу, вторую отменяем.
        let gate = Gate()
        let queue = TaskQueue(fileURL: stateFile) { _, _ in
            try await gate.wait()
        }
        let first = try queue.submit(kind: .custom, title: "первая")
        let second = try queue.submit(kind: .custom, title: "вторая")
        queue.start()
        // Ждём, пока первая стартует.
        var guardCount = 0
        while queue.task(id: first.id)?.state != .running && guardCount < 100 {
            try await Task.sleep(nanoseconds: 20_000_000)
            guardCount += 1
        }
        queue.cancel(taskID: second.id)
        XCTAssertEqual(queue.task(id: second.id)?.state, .cancelled)
        gate.open()
        let final = await queue.waitUntilFinished(taskID: first.id, timeout: 5)
        XCTAssertEqual(final?.state, .done)
        queue.stop()
    }

    func testStatePersistsAcrossInstances() async throws {
        // Инстанс 1: кладём задачу, НЕ запускаем — состояние на диске.
        let q1 = TaskQueue(fileURL: stateFile) { _, _ in }
        let task = try q1.submit(kind: .developProject, title: "сохранена")
        q1.stop()

        // Инстанс 2: читает то же состояние.
        let q2 = TaskQueue(fileURL: stateFile) { _, _ in }
        XCTAssertEqual(q2.snapshot().count, 1)
        XCTAssertEqual(q2.snapshot().first?.id, task.id)
        XCTAssertEqual(q2.snapshot().first?.state, .pending)
        q2.stop()
    }

    func testInterruptedRunningTaskResumesAsPending() async throws {
        // Симулируем «крэш»: задача в состоянии running в файле состояния.
        let task = QueuedTask(kind: .developProject, title: "прерванная")
        var running = task
        running.state = .running
        running.attempts = 1
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        try encoder.encode([running]).write(to: stateFile)

        let resumed = expectation(description: "событие восстановления")
        let queue = TaskQueue(fileURL: stateFile) { _, _ in }
        var sawResume = false
        let collector = Task { [weak queue] in
            guard let queue else { return }
            for await event in queue.events() {
                if case .queueResumed(let pending) = event, pending == 1 {
                    sawResume = true
                    resumed.fulfill()
                }
            }
        }
        await fulfillment(of: [resumed], timeout: 3)
        collector.cancel()

        XCTAssertTrue(sawResume)
        XCTAssertEqual(queue.task(id: task.id)?.state, .pending, "running → pending после перезапуска")
        XCTAssertNotNil(queue.task(id: task.id)?.lastError)
        queue.stop()
    }

    func testProgressEventsStreamed() async throws {
        let queue = TaskQueue(fileURL: stateFile) { _, progress in
            progress(0.25, "четверть")
            progress(0.75, "три четверти")
        }
        let seen = SeenBox()
        // Подписка ДО запуска: иначе ранние события уходят до регистрации
        // подписчика (гонка, воспроизводилась на медленном CI).
        let collector = Task { [weak queue] in
            guard let queue else { return }
            for await event in queue.events() {
                if case .progress(_, let p, _) = event {
                    seen.append(p)
                }
            }
        }
        try await Task.sleep(nanoseconds: 200_000_000)
        let task = try queue.submit(kind: .custom, title: "прогресс")
        queue.start()
        let final = await queue.waitUntilFinished(taskID: task.id, timeout: 5)
        XCTAssertEqual(final?.state, .done)
        try await Task.sleep(nanoseconds: 300_000_000)
        collector.cancel()
        let values = seen.values
        XCTAssertTrue(values.contains(0.25), "\(values)")
        XCTAssertTrue(values.contains(0.75), "\(values)")
    }

    func testSerialExecutionOrder() async throws {
        let order = Counter()
        let firstStarted = expectation(description: "первая стартовала")
        let gate = Gate()
        let queue = TaskQueue(fileURL: stateFile) { task, _ in
            if task.title == "A" {
                firstStarted.fulfill()
                try await gate.wait()
            }
            _ = order.increment()
        }
        let a = try queue.submit(kind: .custom, title: "A")
        let b = try queue.submit(kind: .custom, title: "B")
        queue.start()
        await fulfillment(of: [firstStarted], timeout: 3)
        // Пока A в работе, B не должна начаться.
        XCTAssertEqual(queue.task(id: b.id)?.state, .pending)
        gate.open()
        _ = await queue.waitUntilFinished(taskID: b.id, timeout: 5)
        XCTAssertEqual(queue.task(id: a.id)?.state, .done)
        XCTAssertEqual(queue.task(id: b.id)?.state, .done)
        queue.stop()
    }
}

// MARK: - Вспомогательные

private final class SeenBox: @unchecked Sendable {
    private let lock = NSLock()
    private var storage: [Double] = []
    var values: [Double] { lock.lock(); defer { lock.unlock() }; return storage }
    func append(_ v: Double) { lock.lock(); storage.append(v); lock.unlock() }
}

private final class Counter: @unchecked Sendable {
    private let lock = NSLock()
    private var count = 0
    var value: Int { lock.lock(); defer { lock.unlock() }; return count }
    @discardableResult
    func increment() -> Int {
        lock.lock(); defer { lock.unlock() }
        count += 1
        return count
    }
}

private final class Gate: @unchecked Sendable {
    private let lock = NSLock()
    private var openFlag = false
    private var waiters: [CheckedContinuation<Void, Error>] = []

    func wait() async throws {
        try await withCheckedThrowingContinuation { continuation in
            lock.lock()
            if openFlag {
                lock.unlock()
                continuation.resume()
            } else {
                waiters.append(continuation)
                lock.unlock()
            }
        }
    }

    func open() {
        lock.lock()
        openFlag = true
        let pending = waiters
        waiters = []
        lock.unlock()
        for w in pending { w.resume() }
    }
}

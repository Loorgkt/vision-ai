// TaskQueue.swift — единая очередь задач платформы (Этап 5): последовательное
// выполнение, сохранение состояния на диск, восстановление незавершённых
// задач после перезапуска, события прогресса, лимиты повторов.

import Foundation

public struct QueuedTask: Codable, Identifiable, Equatable, Sendable {
    public enum State: String, Codable, Sendable {
        case pending
        case running
        case done
        case failed
        case cancelled
    }

    public enum Kind: String, Codable, Sendable {
        case developProject
        case makePlan
        case checkProject
        case exportProject
        case creatorJob
        case custom
    }

    public var id: String
    public var kind: Kind
    public var title: String
    public var payloadJSON: Data?
    public var state: State
    public var attempts: Int
    public var maxAttempts: Int
    public var progress: Double
    public var progressMessage: String?
    public var lastError: String?
    public var createdAt: Date
    public var startedAt: Date?
    public var finishedAt: Date?

    public init(
        id: String = UUID().uuidString,
        kind: Kind,
        title: String,
        payloadJSON: Data? = nil,
        maxAttempts: Int = 2,
        createdAt: Date = Date()
    ) {
        self.id = id
        self.kind = kind
        self.title = title
        self.payloadJSON = payloadJSON
        self.state = .pending
        self.attempts = 0
        self.maxAttempts = max(1, maxAttempts)
        self.progress = 0
        self.createdAt = createdAt
    }
}

public enum TaskQueueEvent: Sendable {
    case added(QueuedTask)
    case started(QueuedTask)
    case progress(taskID: String, progress: Double, message: String)
    case finished(QueuedTask)
    case queueResumed(pendingCount: Int)
}

public enum TaskQueueError: Error, Equatable, CustomStringConvertible {
    case notRunning
    case taskNotFound(String)
    case payloadEncoding(String)
    case persistenceFailure(String)

    public var description: String {
        switch self {
        case .notRunning: return "Очередь не запущена"
        case .taskNotFound(let id): return "Задача не найдена: \(id)"
        case .payloadEncoding(let m): return "Не удалось кодировать payload: \(m)"
        case .persistenceFailure(let m): return "Ошибка хранения очереди: \(m)"
        }
    }
}

/// Обработчик задачи: получает задачу и колбэк прогресса.
public typealias TaskHandler = @Sendable (
    _ task: QueuedTask,
    _ reportProgress: @escaping @Sendable (Double, String) -> Void
) async throws -> Void

public final class TaskQueue: @unchecked Sendable {
    public typealias Snapshot = [QueuedTask]

    private let fileURL: URL
    private let handler: TaskHandler
    private let lock = NSLock()
    private var tasks: [QueuedTask] = []
    private var loadFailure: String?
    private var continuations: [UUID: AsyncStream<TaskQueueEvent>.Continuation] = [:]
    /// Событие восстановления, если подписчик подключился ПОСЛЕ init.
    private var resumeEventToReplay: Int?
    private var pump: Task<Void, Never>?
    private var running = false
    private var processing = false

    private let encoder: JSONEncoder = {
        let e = JSONEncoder()
        e.dateEncodingStrategy = .iso8601
        return e
    }()
    private let decoder: JSONDecoder = {
        let d = JSONDecoder()
        d.dateDecodingStrategy = .iso8601
        return d
    }()

    /// - Parameters:
    ///   - fileURL: файл состояния (JSON); восстановление — при init.
    ///   - handler: исполнитель задач.
    public init(fileURL: URL, handler: @escaping TaskHandler) {
        self.fileURL = fileURL
        self.handler = handler
        loadOrInit()
        recoverInterrupted()
    }

    // MARK: - API

    @discardableResult
    public func submit(
        kind: QueuedTask.Kind,
        title: String,
        payloadJSON: Data? = nil,
        maxAttempts: Int = 2
    ) throws -> QueuedTask {
        lock.lock()
        let task = QueuedTask(
            kind: kind, title: title, payloadJSON: payloadJSON, maxAttempts: maxAttempts
        )
        if let loadFailure {
            lock.unlock()
            throw TaskQueueError.persistenceFailure(loadFailure)
        }
        tasks.append(task)
        do {
            try writeStateLocked()
        } catch {
            tasks.removeLast()
            lock.unlock()
            throw TaskQueueError.persistenceFailure("\(error)")
        }
        lock.unlock()
        emit(.added(task))
        return task
    }

    public func start() {
        lock.lock()
        guard !running else {
            lock.unlock()
            return
        }
        running = true
        lock.unlock()
        spawnPump()
    }

    public func stop() {
        lock.lock()
        running = false
        pump?.cancel()
        pump = nil
        lock.unlock()
    }

    public func cancel(taskID: String) {
        lock.lock()
        guard let index = tasks.firstIndex(where: { $0.id == taskID }) else {
            lock.unlock()
            return
        }
        if tasks[index].state == .pending {
            tasks[index].state = .cancelled
            tasks[index].finishedAt = Date()
            let task = tasks[index]
            persistLocked()
            lock.unlock()
            emit(.finished(task))
            return
        }
        lock.unlock()
    }

    public func snapshot() -> Snapshot {
        lock.lock()
        defer { lock.unlock() }
        return tasks
    }

    public func task(id: String) -> QueuedTask? {
        lock.lock()
        defer { lock.unlock() }
        return tasks.first { $0.id == id }
    }

    /// Подписка на события (broadcast всем подписчикам).
    public func events() -> AsyncStream<TaskQueueEvent> {
        AsyncStream { continuation in
            let id = UUID()
            lock.lock()
            continuations[id] = continuation
            lock.unlock()
            continuation.onTermination = { [weak self] _ in
                guard let self else { return }
                self.lock.lock()
                self.continuations[id] = nil
                self.lock.unlock()
            }
            // Поздний подписчик: повторяем событие восстановления.
            self.lock.lock()
            let replay = self.resumeEventToReplay
            self.lock.unlock()
            if let replay {
                continuation.yield(.queueResumed(pendingCount: replay))
            }
        }
    }

    /// Ожидание завершения конкретной задачи (для тестов и UI).
    public func waitUntilFinished(taskID: String, timeout: TimeInterval = 30) async -> QueuedTask? {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            if let task = task(id: taskID),
               task.state == .done || task.state == .failed || task.state == .cancelled {
                return task
            }
            try? await Task.sleep(nanoseconds: 30_000_000)
        }
        return task(id: taskID)
    }

    // MARK: - Внутреннее

    private func spawnPump() {
        lock.lock()
        guard running, pump == nil else {
            lock.unlock()
            return
        }
        pump = Task { await self.pumpLoop() }
        lock.unlock()
    }

    private func pumpLoop() async {
        while true {
            lock.lock()
            guard running, !processing,
                  let index = tasks.firstIndex(where: { $0.state == .pending }) else {
                lock.unlock()
                if !running { return }
                try? await Task.sleep(nanoseconds: 150_000_000)
                continue
            }
            var task = tasks[index]
            task.state = .running
            task.attempts += 1
            task.startedAt = task.startedAt ?? Date()
            task.progress = 0
            tasks[index] = task
            processing = true
            persistLocked()
            lock.unlock()
            emit(.started(task))

            let taskID = task.id
            do {
                try await handler(task) { [weak self] progress, message in
                    self?.updateProgress(taskID: taskID, progress: progress, message: message)
                }
                finish(taskID: taskID, state: .done, error: nil)
            } catch {
                lock.lock()
                let current = tasks.first { $0.id == taskID }
                let shouldRetry = (current?.attempts ?? 99) < (current?.maxAttempts ?? 1)
                lock.unlock()
                if shouldRetry {
                    // Возврат в очередь на повтор.
                    lock.lock()
                    if let i = tasks.firstIndex(where: { $0.id == taskID }) {
                        tasks[i].state = .pending
                        tasks[i].lastError = "\(error)"
                        persistLocked()
                    }
                    lock.unlock()
                } else {
                    finish(taskID: taskID, state: .failed, error: "\(error)")
                }
            }
            lock.lock()
            processing = false
            lock.unlock()
        }
    }

    private func updateProgress(taskID: String, progress: Double, message: String) {
        lock.lock()
        guard let i = tasks.firstIndex(where: { $0.id == taskID }) else {
            lock.unlock()
            return
        }
        tasks[i].progress = min(1, max(0, progress))
        tasks[i].progressMessage = message
        let actualProgress = tasks[i].progress
        let persist = actualProgress.truncatingRemainder(dividingBy: 0.25) == 0
        if persist { persistLocked() }
        lock.unlock()
        emit(.progress(taskID: taskID, progress: actualProgress, message: message))
    }

    private func finish(taskID: String, state: QueuedTask.State, error: String?) {
        lock.lock()
        guard let i = tasks.firstIndex(where: { $0.id == taskID }) else {
            lock.unlock()
            return
        }
        tasks[i].state = state
        tasks[i].finishedAt = Date()
        tasks[i].lastError = error ?? tasks[i].lastError
        if state == .done { tasks[i].progress = 1 }
        let task = tasks[i]
        persistLocked()
        lock.unlock()
        emit(.finished(task))
    }

    /// Восстановление после перезапуска: running → pending (задача была
    /// прервана — продолжаем с сохранённого состояния).
    private func recoverInterrupted() {
        lock.lock()
        var recovered = 0
        for i in tasks.indices where tasks[i].state == .running {
            tasks[i].state = .pending
            tasks[i].lastError = "Прервано перезапуском — восстановлено"
            recovered += 1
        }
        if recovered > 0 { persistLocked() }
        let pending = tasks.filter { $0.state == .pending }.count
        if recovered > 0 { resumeEventToReplay = pending }
        lock.unlock()
        if recovered > 0 {
            emit(.queueResumed(pendingCount: pending))
        }
    }

    private func loadOrInit() {
        guard fileManager.fileExists(atPath: fileURL.path) else { return }
        do {
            tasks = try decoder.decode([QueuedTask].self, from: Data(contentsOf: fileURL))
        } catch {
            // Не перезаписывать повреждённый или недоступный файл пустой очередью.
            loadFailure = "Не удалось прочитать сохранённую очередь; файл не изменён: \(error)"
        }
    }

    private func persistLocked() {
        do {
            try writeStateLocked()
        } catch {
            NSLog("TaskQueue: не удалось сохранить состояние: \(error)")
        }
    }

    private func writeStateLocked() throws {
        try fileManager.createDirectory(
            at: fileURL.deletingLastPathComponent(), withIntermediateDirectories: true
        )
        try encoder.encode(tasks).write(to: fileURL, options: .atomic)
    }

    private func emit(_ event: TaskQueueEvent) {
        lock.lock()
        let targets = continuations.values
        lock.unlock()
        for continuation in targets {
            continuation.yield(event)
        }
    }

    private var fileManager: FileManager { .default }
}

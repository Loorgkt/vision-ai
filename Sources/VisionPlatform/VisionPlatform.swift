// VisionPlatform.swift — фасад платформы VISION AI (Этап 5): объединяет
// ассистента (VisionCore), AI Developer Engine (VisionDevEngine),
// специализированных креаторов (VisionCreators) и единую очередь задач.
// UI-слой (навигация) подключается после зелёной macOS CI.

import Foundation
import VisionCore
import VisionDevEngine
import VisionCreators

public struct PlatformRoots: Sendable {
    public var devProjects: URL
    public var creatorProjects: URL
    public var images: URL
    public var queueState: URL

    public init(devProjects: URL, creatorProjects: URL, images: URL, queueState: URL) {
        self.devProjects = devProjects
        self.creatorProjects = creatorProjects
        self.images = images
        self.queueState = queueState
    }

    public static func standard() -> PlatformRoots {
        let appSupport = FileManager.default.urls(
            for: .applicationSupportDirectory, in: .userDomainMask
        ).first ?? FileManager.default.temporaryDirectory
        return PlatformRoots(
            devProjects: appSupport.appendingPathComponent("VisionProjects"),
            creatorProjects: appSupport.appendingPathComponent("VisionCreators"),
            images: appSupport.appendingPathComponent("VisionImages"),
            queueState: appSupport.appendingPathComponent("VisionPlatform/queue.json")
        )
    }
}

public enum PlatformPayload {
    /// Payload задачи разработки проекта.
    public struct Develop: Codable, Sendable {
        public var projectID: String
        public var instruction: String

        public init(projectID: String, instruction: String) {
            self.projectID = projectID
            self.instruction = instruction
        }
    }

    public struct Simple: Codable, Sendable {
        public var projectID: String

        public init(projectID: String) {
            self.projectID = projectID
        }
    }

    public static func encode<T: Encodable>(_ value: T) throws -> Data {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        do {
            return try encoder.encode(value)
        } catch {
            throw TaskQueueError.payloadEncoding("\(error)")
        }
    }

    public static func decode<T: Decodable>(_ type: T.Type, from data: Data?) throws -> T {
        guard let data else {
            throw TaskQueueError.payloadEncoding("нет payload")
        }
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        do {
            return try decoder.decode(type, from: data)
        } catch {
            throw TaskQueueError.payloadEncoding("\(error)")
        }
    }
}

/// Фасад: хранилища + очередь. Источник модели (ChatDriver) задаётся
/// провайдером снаружи (ключи — в настройках, keychain).
public final class VisionPlatform: @unchecked Sendable {
    public let roots: PlatformRoots
    public let devEngine: DevEngine
    public let creatorStore: CreatorStore
    public let imageLibrary: ImageLibrary
    public let taskQueue: TaskQueue

    private let driverProvider: @Sendable () async throws -> ChatDriver

    /// - Parameter driverProvider: возвращает драйвер активной модели
    ///   (в тестах — мок; в приложении — из настроек/keychain).
    public init(
        roots: PlatformRoots = .standard(),
        driverProvider: @escaping @Sendable () async throws -> ChatDriver
    ) {
        self.roots = roots
        self.driverProvider = driverProvider
        self.devEngine = DevEngine(store: ProjectStore(rootDirectory: roots.devProjects))
        self.creatorStore = CreatorStore(rootDirectory: roots.creatorProjects)
        self.imageLibrary = ImageLibrary(root: roots.images)

        let provider = driverProvider
        let devEngine = self.devEngine
        self.taskQueue = TaskQueue(fileURL: roots.queueState) { task, progress in
            try await VisionPlatform.execute(
                task: task, progress: progress,
                devEngine: devEngine, driverProvider: provider
            )
        }
    }

    /// Запуск очереди (вызывается при старте приложения).
    public func start() {
        taskQueue.start()
    }

    // MARK: - Постановка задач

    @discardableResult
    public func submitDevelop(projectID: String, instruction: String, title: String? = nil) throws -> QueuedTask {
        let payload = try PlatformPayload.encode(
            PlatformPayload.Develop(projectID: projectID, instruction: instruction)
        )
        return try taskQueue.submit(
            kind: .developProject,
            title: title ?? "Разработка: \(instruction.prefix(60))",
            payloadJSON: payload
        )
    }

    @discardableResult
    public func submitCheck(projectID: String, title: String? = nil) throws -> QueuedTask {
        let payload = try PlatformPayload.encode(PlatformPayload.Simple(projectID: projectID))
        return try taskQueue.submit(
            kind: .checkProject,
            title: title ?? "Проверка проекта",
            payloadJSON: payload
        )
    }

    @discardableResult
    public func submitExport(projectID: String, title: String? = nil) throws -> QueuedTask {
        let payload = try PlatformPayload.encode(PlatformPayload.Simple(projectID: projectID))
        return try taskQueue.submit(
            kind: .exportProject,
            title: title ?? "Экспорт проекта",
            payloadJSON: payload
        )
    }

    // MARK: - Исполнение задач

    static func execute(
        task: QueuedTask,
        progress: @escaping @Sendable (Double, String) -> Void,
        devEngine: DevEngine,
        driverProvider: @Sendable () async throws -> ChatDriver
    ) async throws {
        switch task.kind {
        case .developProject:
            let payload: PlatformPayload.Develop = try PlatformPayload.decode(
                PlatformPayload.Develop.self, from: task.payloadJSON
            )
            progress(0.1, "Загрузка модели")
            let driver = try await driverProvider()
            progress(0.3, "Генерация кода")
            let result = try await devEngine.develop(
                projectID: payload.projectID,
                driver: driver,
                instruction: payload.instruction
            )
            progress(0.9, "Проверка завершена")
            if !result.passed {
                throw TaskQueueError.payloadEncoding(result.finalSummary)
            }
            progress(1.0, "Готово: файлы \(result.appliedFiles.joined(separator: ", "))")

        case .checkProject:
            let payload: PlatformPayload.Simple = try PlatformPayload.decode(
                PlatformPayload.Simple.self, from: task.payloadJSON
            )
            progress(0.3, "Статические проверки")
            let outcome = try devEngine.checkWithExecution(projectID: payload.projectID)
            progress(1.0, outcome.report.summary)
            guard outcome.passed else {
                throw TaskQueueError.payloadEncoding(outcome.report.summary)
            }

        case .exportProject:
            let payload: PlatformPayload.Simple = try PlatformPayload.decode(
                PlatformPayload.Simple.self, from: task.payloadJSON
            )
            progress(0.5, "Упаковка ZIP")
            let data = try devEngine.export(projectID: payload.projectID)
            progress(1.0, "Экспорт готов (\(data.count) байт)")

        case .makePlan, .creatorJob, .custom:
            // Специализированные задачи подключаются при UI-слое
            // (здесь — честная ошибка «обработчик не назначен»).
            throw TaskQueueError.payloadEncoding(
                "Обработчик для \(task.kind.rawValue) будет назначен UI-слоем"
            )
        }
    }
}

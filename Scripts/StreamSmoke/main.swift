import Foundation
import VisionCore

// Интеграционная проверка драйвера OpenAI-совместимого потока:
//   swift run StreamSmoke <baseURL> [apiKey] [model]
// Пример против локального мока: swift run StreamSmoke http://127.0.0.1:8091/v1
// Код выхода 0 = поток событий корректен (started → delta… → finished).

let args = CommandLine.arguments
guard args.count >= 2 else {
    print("usage: StreamSmoke <baseURL> [apiKey] [model]")
    exit(2)
}
guard let baseURL = URL(string: args[1]) else {
    print("SMOKE FAIL: некорректный URL \(args[1])")
    exit(2)
}
let apiKey = args.count > 2 ? args[2] : "test-key"
let modelName = args.count > 3 ? args[3] : "test-model"

let driver = OpenAICompatibleDriver(
    descriptor: ModelDescriptor(driverID: "smoke", displayName: "Smoke", modelName: modelName),
    baseURL: baseURL,
    apiKey: apiKey,
    modelName: modelName,
    providerName: "Smoke"
)

let history = [
    ChatMessage(conversationID: "c1", role: .user, content: "Привет, VISION AI! Назови себя."),
]

let semaphore = DispatchSemaphore(value: 0)

Task {
    var deltas: [String] = []
    var started = false
    var finished = false
    do {
        for try await event in driver.stream(history: history, systemPrompt: "Ты — VISION AI.") {
            switch event {
            case .started(let descriptor):
                started = true
                print("STARTED  \(descriptor.chipLabel)")
            case .delta(let piece):
                deltas.append(piece)
                print("DELTA    \(piece.debugDescription)")
            case .finished(let usage):
                finished = true
                print("FINISHED usage=\(usage.map { "total=\($0.total)" } ?? "нет данных")")
            }
        }
    } catch {
        print("SMOKE FAIL: \(error)")
        exit(1)
    }

    guard started else {
        print("SMOKE FAIL: событие started не пришло")
        exit(1)
    }
    guard !deltas.isEmpty else {
        print("SMOKE FAIL: ни одного delta")
        exit(1)
    }
    guard finished else {
        print("SMOKE FAIL: событие finished не пришло")
        exit(1)
    }
    print("SMOKE OK: started=\(started) deltas=\(deltas.count) finished=\(finished) text=\(deltas.joined())")
    semaphore.signal()
}

semaphore.wait()

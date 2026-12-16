// ProcessRunner.swift — запуск внешних процессов (python3, node) с
// таймаутом и захватом вывода. Используется backend'ом реального
// выполнения НА СРЕДАХ С ПРОЦЕССАМИ (Linux/CI/macOS): это НЕ статический
// анализ — код реально исполняется с рабочим каталогом проекта. Это НЕ песочница безопасности: код наследует права и окружение процесса.
// На iOS подпроцессы недоступны — см. ExecutionPolicy и архитектуру.

import Foundation

public struct ProcessResult: Equatable, Sendable {
    public var exitCode: Int32?
    public var stdout: String
    public var stderr: String
    public var timedOut: Bool

    public init(exitCode: Int32?, stdout: String, stderr: String, timedOut: Bool) {
        self.exitCode = exitCode
        self.stdout = stdout
        self.stderr = stderr
        self.timedOut = timedOut
    }

    public var succeeded: Bool {
        !timedOut && exitCode == 0
    }
}

public enum ProcessRunnerError: Error, Equatable {
    case launchFailed(String)
}

public enum ProcessRunner {
    /// Запускает исполняемый файл с аргументами.
    /// - Parameters:
    ///   - executable: путь или имя из PATH.
    ///   - cwd: рабочий каталог; он НЕ изолирует файловую систему или сеть.
    ///   - timeout: жёсткий лимит; по истечении — SIGTERM.
    ///
    /// На iOS/tvOS/watchOS `Process` недоступен (Apple SDK): метод честно
    /// бросает ошибку, `isAvailable` возвращает false, а backend выполняет
    /// только статическую проверку с пометкой — без заглушек и падений.
    public static func run(
        _ executable: String,
        arguments: [String],
        cwd: String? = nil,
        timeout: TimeInterval = 10
    ) throws -> ProcessResult {
        #if os(iOS) || os(tvOS) || os(watchOS)
        throw ProcessRunnerError.launchFailed(
            "Подпроцессы недоступны на \(ProcessInfo.processInfo.operatingSystemVersionString) — выполнена только статическая проверка."
        )
        #else
        return try runWithProcess(
            executable, arguments: arguments, cwd: cwd, timeout: timeout
        )
        #endif
    }

    #if !(os(iOS) || os(tvOS) || os(watchOS))
    private static func runWithProcess(
        _ executable: String,
        arguments: [String],
        cwd: String?,
        timeout: TimeInterval
    ) throws -> ProcessResult {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: resolve(executable))
        process.arguments = arguments
        if let cwd {
            process.currentDirectoryURL = URL(fileURLWithPath: cwd)
        }
        let outPipe = Pipe()
        let errPipe = Pipe()
        process.standardOutput = outPipe
        process.standardError = errPipe
        process.standardInput = FileHandle.nullDevice

        let outBox = OutputBox()
        let errBox = OutputBox()
        let outDone = DispatchSemaphore(value: 0)
        let errDone = DispatchSemaphore(value: 0)
        DispatchQueue.global(qos: .userInitiated).async {
            outBox.data = outPipe.fileHandleForReading.readDataToEndOfFile()
            outDone.signal()
        }
        DispatchQueue.global(qos: .userInitiated).async {
            errBox.data = errPipe.fileHandleForReading.readDataToEndOfFile()
            errDone.signal()
        }

        do {
            try process.run()
        } catch {
            throw ProcessRunnerError.launchFailed("\(executable): \(error)")
        }

        let deadline = Date().addingTimeInterval(timeout)
        while process.isRunning && Date() < deadline {
            Thread.sleep(forTimeInterval: 0.02)
        }
        var timedOut = false
        if process.isRunning {
            timedOut = true
            process.terminate()
            // Даём грациозно завершиться, иначе — SIGKILL.
            let killDeadline = Date().addingTimeInterval(1)
            while process.isRunning && Date() < killDeadline {
                Thread.sleep(forTimeInterval: 0.02)
            }
            if process.isRunning {
                kill(process.processIdentifier, SIGKILL)
            }
        }
        _ = outDone.wait(timeout: .now() + 5)
        _ = errDone.wait(timeout: .now() + 5)

        return ProcessResult(
            exitCode: timedOut ? nil : process.terminationStatus,
            stdout: String(data: outBox.data, encoding: .utf8) ?? "",
            stderr: String(data: errBox.data, encoding: .utf8) ?? "",
            timedOut: timedOut
        )
    }
    #endif

    /// Проверка доступности инструмента (кэшируется вызывающим кодом).
    public static func isAvailable(_ executable: String) -> Bool {
        #if os(iOS) || os(tvOS) || os(watchOS)
        return false
        #else
        guard let result = try? run(executable, arguments: ["--version"], timeout: 5) else {
            return false
        }
        return !result.timedOut && result.exitCode == 0
        #endif
    }

    private static func resolve(_ executable: String) -> String {
        if executable.hasPrefix("/") { return executable }
        let pathEnv = ProcessInfo.processInfo.environment["PATH"] ?? "/usr/bin:/bin"
        for dir in pathEnv.split(separator: ":") {
            let candidate = "\(dir)/\(executable)"
            if FileManager.default.isExecutableFile(atPath: candidate) {
                return candidate
            }
        }
        return executable
    }
}

private final class OutputBox: @unchecked Sendable {
    private let lock = NSLock()
    private var _data = Data()
    var data: Data {
        get { lock.lock(); defer { lock.unlock() }; return _data }
        set { lock.lock(); defer { lock.unlock() }; _data = newValue }
    }
}

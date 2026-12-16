// ProcessExecutionBackend.swift — backend РЕАЛЬНОГО выполнения:
// статические проверки + компиляция/запуск через python3/node из каталога
// проекта (с таймаутом, без изоляции безопасности). Это не «статический анализ вместо запуска»:
// python-проекты реально выполняются, JS реально проверяется node --check. Рабочий каталог НЕ является безопасной песочницей.
// Работает там, где есть процессы (Linux/CI/macOS-терминал); на iOS —
// честное ограничение (ExecutionPolicy), превью веба — WKWebView.

import Foundation

public struct ProcessExecutionBackend: ExecutionBackend {
    public let name = "process-execution"

    private let runEntry: Bool
    private let timeout: TimeInterval

    /// - Parameter runEntry: выполнять ли entry-файлы (когда политика
    ///   `.compileAndRun`). false — только синтаксис (compileOnly).
    public init(runEntry: Bool = true, timeout: TimeInterval = 10) {
        self.runEntry = runEntry
        self.timeout = timeout
    }

    public func execute(project: Project, sandboxRoot: URL) -> CheckOutcome {
        var report = CheckRunner.run(project: project)
        var notes: [String] = []
        let sandbox = sandboxRoot
            .appendingPathComponent(project.manifest.id, isDirectory: true)

        // 1. Статическая проверка уже выполнена; добавляем реальные процессы.
        var processFindings: [ValidationFinding] = []

        // Python: py_compile всех .py (+ запуск по политике).
        let pyFiles = project.files.filter { $0.path.hasSuffix(".py") }.map(\.path).sorted()
        if !pyFiles.isEmpty {
            let hasPython = ProcessRunner.isAvailable("python3")
            if hasPython {
                for rel in pyFiles {
                    if let finding = pyCompile(sandbox: sandbox, rel: rel) {
                        processFindings.append(finding)
                    }
                }
                let policy = project.manifest.kind.executionPolicy
                if case .compileAndRun = policy, runEntry,
                   processFindings.isEmpty,
                   project.file(path: project.manifest.kind.entryFile) != nil {
                    if let finding = runEntryFile(sandbox: sandbox, project: project) {
                        processFindings.append(finding)
                    } else {
                        notes.append("Реальный запуск \(project.manifest.kind.entryFile): успешно (python3, таймаут \(Int(timeout)) с).")
                    }
                }
                if case .compileOnly(let reason) = policy {
                    notes.append("Синтаксис Python проверен реальным py_compile. \(reason).")
                }
            } else {
                notes.append("python3 недоступен в среде — выполнен только статический анализ.")
            }
        }

        // JavaScript: node --check каждого .js (реальный синтаксис Node).
        let jsFiles = project.files.filter { $0.path.hasSuffix(".js") || $0.path.hasSuffix(".mjs") }
            .map(\.path).sorted()
        if !jsFiles.isEmpty {
            if ProcessRunner.isAvailable("node") {
                for rel in jsFiles {
                    if let finding = nodeCheck(sandbox: sandbox, rel: rel) {
                        processFindings.append(finding)
                    }
                }
                notes.append("Синтаксис JavaScript проверен реальным node --check (\(jsFiles.count) файлов).")
            } else {
                notes.append("node недоступен в среде — JS проверен только статическим анализатором.")
            }
        }

        if !processFindings.isEmpty {
            report.results.append(FileCheckResult(
                path: "(процессы)",
                findings: processFindings
            ))
        }

        let outcome = CheckOutcome(
            backend: name,
            passed: report.passed,
            report: report,
            notes: notes
        )
        return outcome
    }

    // MARK: - Python

    private func pyCompile(sandbox: URL, rel: String) -> ValidationFinding? {
        let fileURL = sandbox.appendingPathComponent(rel)
        guard FileManager.default.fileExists(atPath: fileURL.path) else {
            return ValidationFinding(
                file: rel, line: 0, severity: .error,
                message: "Файл не найден для py_compile"
            )
        }
        guard let result = try? ProcessRunner.run(
            "python3", arguments: ["-m", "py_compile", rel],
            cwd: sandbox.path, timeout: timeout
        ) else {
            return ValidationFinding(
                file: rel, line: 0, severity: .error,
                message: "Не удалось запустить python3 -m py_compile"
            )
        }
        if result.timedOut {
            return ValidationFinding(
                file: rel, line: 0, severity: .error,
                message: "py_compile превысил таймаут"
            )
        }
        guard !result.succeeded else { return nil }
        let line = parsePythonTracebackLine(result.stderr) ?? 0
        let message = result.stderr
            .split(separator: "\n")
            .last.map(String.init) ?? "py_compile завершился с ошибкой"
        return ValidationFinding(
            file: rel, line: line, severity: .error,
            message: "py_compile: \(message)"
        )
    }

    private func runEntryFile(sandbox: URL, project: Project) -> ValidationFinding? {
        let entry = project.manifest.kind.entryFile
        guard let result = try? ProcessRunner.run(
            "python3", arguments: [entry],
            cwd: sandbox.path, timeout: timeout
        ) else {
            return ValidationFinding(
                file: entry, line: 0, severity: .error,
                message: "Не удалось запустить python3 \(entry)"
            )
        }
        if result.timedOut {
            return ValidationFinding(
                file: entry, line: 0, severity: .error,
                message: "Запуск превысил таймаут \(Int(timeout)) с (возможен бесконечный цикл или ожидание ввода)"
            )
        }
        guard !result.succeeded else { return nil }
        let line = parsePythonTracebackLine(result.stderr) ?? 0
        let message = result.stderr
            .split(separator: "\n")
            .last.map(String.init) ?? "ненулевой код выхода"
        return ValidationFinding(
            file: entry, line: line, severity: .error,
            message: "Запуск завершился ошибкой: \(message)"
        )
    }

    private func parsePythonTracebackLine(_ stderr: String) -> Int? {
        // Последняя строка вида:  File "main.py", line 7, in <module>
        let pattern = #"line (\d+)"#
        guard let regex = try? NSRegularExpression(pattern: pattern) else { return nil }
        let range = NSRange(stderr.startIndex..., in: stderr)
        let matches = regex.matches(in: stderr, range: range)
        guard let last = matches.last,
              let swiftRange = Range(last.range(at: 1), in: stderr) else { return nil }
        return Int(stderr[swiftRange])
    }

    // MARK: - JavaScript

    private func nodeCheck(sandbox: URL, rel: String) -> ValidationFinding? {
        let fileURL = sandbox.appendingPathComponent(rel)
        guard FileManager.default.fileExists(atPath: fileURL.path) else {
            return ValidationFinding(
                file: rel, line: 0, severity: .error,
                message: "Файл не найден для node --check"
            )
        }
        guard let result = try? ProcessRunner.run(
            "node", arguments: ["--check", rel],
            cwd: sandbox.path, timeout: timeout
        ) else {
            return ValidationFinding(
                file: rel, line: 0, severity: .error,
                message: "Не удалось запустить node --check"
            )
        }
        if result.timedOut {
            return ValidationFinding(
                file: rel, line: 0, severity: .error,
                message: "node --check превысил таймаут"
            )
        }
        guard !result.succeeded else { return nil }
        // node печатает: rel:line ... / SyntaxError: ...
        let line = parseNodeLine(rel: rel, output: result.stderr + result.stdout)
        let message = (result.stderr + result.stdout)
            .split(separator: "\n")
            .last.map(String.init) ?? "SyntaxError"
        return ValidationFinding(
            file: rel, line: line, severity: .error,
            message: "node --check: \(message)"
        )
    }

    private func parseNodeLine(rel: String, output: String) -> Int {
        let pattern = #"\Q\#(rel)\E:(\d+)"#
        guard let regex = try? NSRegularExpression(pattern: pattern) else { return 0 }
        let range = NSRange(output.startIndex..., in: output)
        guard let match = regex.firstMatch(in: output, range: range),
              let swiftRange = Range(match.range(at: 1), in: output) else { return 0 }
        return Int(output[swiftRange]) ?? 0
    }
}

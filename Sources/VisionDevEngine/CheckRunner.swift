// CheckRunner.swift — прогон статических проверок по всем файлам проекта.

import Foundation

public struct FileCheckResult: Codable, Equatable, Sendable {
    public var path: String
    public var findings: [ValidationFinding]

    public init(path: String, findings: [ValidationFinding]) {
        self.path = path
        self.findings = findings
    }

    public var errorCount: Int {
        findings.filter { $0.severity == .error }.count
    }
}

public struct CheckReport: Codable, Equatable, Sendable {
    public var results: [FileCheckResult]
    public var structureFindings: [ValidationFinding]
    public var generatedAt: Date

    public init(
        results: [FileCheckResult],
        structureFindings: [ValidationFinding],
        generatedAt: Date = Date()
    ) {
        self.results = results
        self.structureFindings = structureFindings
        self.generatedAt = generatedAt
    }

    public var allFindings: [ValidationFinding] {
        structureFindings + results.flatMap(\.findings)
    }

    public var errorCount: Int {
        allFindings.filter { $0.severity == .error }.count
    }

    public var warningCount: Int {
        allFindings.filter { $0.severity == .warning }.count
    }

    public var passed: Bool {
        errorCount == 0
    }

    public var summary: String {
        if passed {
            return warningCount == 0
                ? "Проверка пройдена: ошибок нет."
                : "Проверка пройдена: 0 ошибок, предупреждений — \(warningCount)."
        }
        return "Проверка не пройдена: ошибок — \(errorCount), предупреждений — \(warningCount)."
    }
}

public enum CheckRunner {
    /// Полная проверка проекта: структура (entry-файл по типу) + валидаторы
    /// каждого файла.
    public static func run(project: Project) -> CheckReport {
        var structure: [ValidationFinding] = []

        if project.file(path: project.manifest.kind.entryFile) == nil {
            structure.append(ValidationFinding(
                file: project.manifest.kind.entryFile,
                line: 0,
                severity: .error,
                message: "Отсутствует обязательный entry-файл «\(project.manifest.kind.entryFile)» для типа «\(project.manifest.kind.displayName)»"
            ))
        }

        // Дубликаты путей (защита от некорректного применения правок).
        var seenPaths = Set<String>()
        for file in project.files {
            if !seenPaths.insert(file.path).inserted {
                structure.append(ValidationFinding(
                    file: file.path,
                    line: 0,
                    severity: .error,
                    message: "Дубликат пути в проекте"
                ))
            }
        }

        var results: [FileCheckResult] = []
        for file in project.files.sorted(by: { $0.path < $1.path }) {
            let findings = CodeValidator.validate(path: file.path, content: file.content)
            if !findings.isEmpty {
                results.append(FileCheckResult(path: file.path, findings: findings))
            }
        }
        return CheckReport(results: results, structureFindings: structure)
    }
}

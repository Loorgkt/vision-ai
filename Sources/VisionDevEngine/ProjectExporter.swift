// ProjectExporter.swift — упаковка проекта в ZIP (через ZipArchive:
// метод store, CRC32, чистый Swift — работает на Linux и iOS).

import Foundation

public enum ExportError: Error, Equatable {
    case encodeFailure(String)
}

public enum ProjectExporter {
    public static func exportZip(project: Project) throws -> Data {
        var files: [(path: String, data: Data)] = []
        for file in project.files.sorted(by: { $0.path < $1.path }) {
            guard let data = file.content.data(using: .utf8) else {
                throw ExportError.encodeFailure("Не удалось закодировать \(file.path) в UTF-8")
            }
            files.append((file.path, data))
        }
        let manifestEncoder = JSONEncoder()
        manifestEncoder.dateEncodingStrategy = .iso8601
        manifestEncoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        guard let manifestData = try? manifestEncoder.encode(project.manifest) else {
            throw ExportError.encodeFailure("Не удалось закодировать manifest.json")
        }
        return try ZipArchive.entries(
            files: files,
            extraEntries: [("manifest.json", manifestData)],
            date: project.manifest.updatedAt
        )
    }
}

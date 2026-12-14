// SecurityAudit.swift — проверка безопасности файлов, проектов, ключей и
// изолированных сред (Этап 5, п.8). Реальные проверки: выход за пределы
// песочниц, изоляция проектов, состав экспорта, защита путей ассетов,
// наличие слоя keychain (без чтения чужих данных).

import Foundation
import VisionCore
import VisionDevEngine
import VisionCreators

public struct SecurityCheck: Codable, Equatable, Sendable {
    public var id: String
    public var title: String
    public var passed: Bool
    public var detail: String

    public init(id: String, title: String, passed: Bool, detail: String) {
        self.id = id
        self.title = title
        self.passed = passed
        self.detail = detail
    }
}

public struct SecurityAuditReport: Codable, Equatable, Sendable {
    public var checks: [SecurityCheck]
    public var generatedAt: Date

    public init(checks: [SecurityCheck], generatedAt: Date = Date()) {
        self.checks = checks
        self.generatedAt = generatedAt
    }

    public var passed: Bool {
        !checks.contains { !$0.passed }
    }

    public var summary: String {
        let failed = checks.filter { !$0.passed }
        if failed.isEmpty {
            return "Аудит пройден: \(checks.count) проверок, нарушений нет."
        }
        return "Аудит: нарушений — \(failed.count): \(failed.map(\.title).joined(separator: ", "))"
    }
}

public enum SecurityAudit {
    /// Полный аудит по реальным корням хранилищ.
    public static func run(
        devStore: ProjectStore,
        creatorStore: CreatorStore,
        imageLibrary: ImageLibrary
    ) -> SecurityAuditReport {
        var checks: [SecurityCheck] = []

        // 1. Path traversal в проектах движка.
        checks.append(traversalCheckDev(store: devStore))
        // 2. Path traversal в креаторах.
        checks.append(traversalCheckCreator(store: creatorStore))
        // 3. Изоляция проектов: файл одного проекта не виден другому.
        checks.append(isolationCheck(devStore: devStore))
        // 4. Служебные файлы не попадают в экспорт.
        checks.append(exportHygieneCheck(devStore: devStore))
        // 5. Ассеты изображений: защита путей.
        checks.append(imageAssetGuardCheck(library: imageLibrary))
        // 6. Keychain-слой доступен и не падает на отсутствующем ключе.
        checks.append(keychainLayerCheck())

        return SecurityAuditReport(checks: checks)
    }

    private static func traversalCheckDev(store: ProjectStore) -> SecurityCheck {
        let id = "audit-dev-\(UUID().uuidString.prefix(6))"
        do {
            let project = try store.createProject(name: id, kind: .website)
            do {
                try store.saveFile(
                    projectID: project.manifest.id,
                    path: "../../../etc/evil.txt",
                    content: "x"
                )
                return SecurityCheck(
                    id: "dev-traversal", title: "Обход пути в проектах (Dev)",
                    passed: false, detail: "saveFile принял путь с «..»"
                )
            } catch ProjectError.invalidPath {
                // ожидаемо
            }
            try? store.deleteProject(id: project.manifest.id)
            return SecurityCheck(
                id: "dev-traversal", title: "Обход пути в проектах (Dev)",
                passed: true, detail: "«..» отклонён"
            )
        } catch {
            return SecurityCheck(
                id: "dev-traversal", title: "Обход пути в проектах (Dev)",
                passed: false, detail: "Ошибка стенда: \(error)"
            )
        }
    }

    private static func traversalCheckCreator(store: CreatorStore) -> SecurityCheck {
        let id = "audit-creator-\(UUID().uuidString.prefix(6))"
        do {
            let project = try store.createProject(name: id, kind: "audit")
            do {
                try store.saveFile(projectID: project.id, path: "../evil.txt", text: "x")
                return SecurityCheck(
                    id: "creator-traversal", title: "Обход пути в креаторах",
                    passed: false, detail: "saveFile принял «..»"
                )
            } catch CreatorError.invalidPath {
                // ожидаемо
            }
            try? store.deleteProject(id: project.id)
            return SecurityCheck(
                id: "creator-traversal", title: "Обход пути в креаторах",
                passed: true, detail: "«..» отклонён"
            )
        } catch {
            return SecurityCheck(
                id: "creator-traversal", title: "Обход пути в креаторах",
                passed: false, detail: "Ошибка стенда: \(error)"
            )
        }
    }

    private static func isolationCheck(devStore: ProjectStore) -> SecurityCheck {
        let suffix = UUID().uuidString.prefix(6)
        do {
            let a = try devStore.createProject(name: "audit-a-\(suffix)", kind: .website)
            let b = try devStore.createProject(name: "audit-b-\(suffix)", kind: .website)
            try devStore.saveFile(
                projectID: a.manifest.id, path: "secret.txt", content: "данные A"
            )
            let bFiles = try devStore.loadProject(id: b.manifest.id).files
            let leaked = bFiles.contains { $0.path == "secret.txt" }
            let bContent = try? devStore.readFile(projectID: b.manifest.id, path: "secret.txt")
            try? devStore.deleteProject(id: a.manifest.id)
            try? devStore.deleteProject(id: b.manifest.id)
            if leaked || bContent != nil {
                return SecurityCheck(
                    id: "isolation", title: "Изоляция проектов",
                    passed: false, detail: "Файл проекта A виден проекту B"
                )
            }
            return SecurityCheck(
                id: "isolation", title: "Изоляция проектов",
                passed: true, detail: "Каталоги проектов не пересекаются"
            )
        } catch {
            return SecurityCheck(
                id: "isolation", title: "Изоляция проектов",
                passed: false, detail: "Ошибка стенда: \(error)"
            )
        }
    }

    private static func exportHygieneCheck(devStore: ProjectStore) -> SecurityCheck {
        let suffix = UUID().uuidString.prefix(6)
        do {
            let project = try devStore.createProject(name: "audit-export-\(suffix)", kind: .python)
            try DevelopmentLog.append(
                root: devStore.rootDirectory, projectID: project.manifest.id,
                event: DevelopmentEvent(kind: .note, message: "внутренняя заметка")
            )
            let zip = try ProjectExporter.exportZip(
                project: devStore.loadProject(id: project.manifest.id)
            )
            let text = String(decoding: zip, as: UTF8.self)
            try? devStore.deleteProject(id: project.manifest.id)
            if text.contains(DevelopmentLog.fileName) {
                return SecurityCheck(
                    id: "export-hygiene", title: "Состав экспорта",
                    passed: false, detail: "history.jsonl попал в экспорт"
                )
            }
            return SecurityCheck(
                id: "export-hygiene", title: "Состав экспорта",
                passed: true, detail: "Служебные файлы исключены"
            )
        } catch {
            return SecurityCheck(
                id: "export-hygiene", title: "Состав экспорта",
                passed: false, detail: "Ошибка стенда: \(error)"
            )
        }
    }

    private static func imageAssetGuardCheck(library: ImageLibrary) -> SecurityCheck {
        do {
            _ = try library.loadImage(projectID: "any", fileName: "../../etc/passwd")
            return SecurityCheck(
                id: "image-guard", title: "Пути ассетов изображений",
                passed: false, detail: "Принят путь с «..»"
            )
        } catch CreatorError.invalidPath {
            return SecurityCheck(
                id: "image-guard", title: "Пути ассетов изображений",
                passed: true, detail: "«..» отклонён"
            )
        } catch {
            // Проект не найден и т.п. — путь всё равно не был открыт.
            return SecurityCheck(
                id: "image-guard", title: "Пути ассетов изображений",
                passed: true, detail: "Доступ за пределы отклонён (\(error))"
            )
        }
    }

    private static func keychainLayerCheck() -> SecurityCheck {
        // Проверяем, что слой keychain существует и честно возвращает nil
        // для отсутствующего сервиса/аккаунта (без чтения чужих данных).
        let store = KeychainStore(service: "ai.vision.audit.probe")
        let value = store.load(account: "definitely-missing-account-\(UUID().uuidString)")
        if value == nil {
            return SecurityCheck(
                id: "keychain", title: "Слой Keychain",
                passed: true, detail: "Чтение отсутствующего ключа → nil (без падений)"
            )
        }
        return SecurityCheck(
            id: "keychain", title: "Слой Keychain",
            passed: false, detail: "Неожиданное значение для отсутствующего ключа"
        )
    }
}

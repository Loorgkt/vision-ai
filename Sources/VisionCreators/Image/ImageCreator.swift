// ImageCreator.swift — Image AI Creator: генерация изображений по описанию
// через провайдеров (OpenAI-совместимый /v1/images/generations), стили,
// варианты, сохранение/экспорт ассетов. Реальный HTTP-клиент; ключ
// провайдера — бесплатный ключ пользователя из настроек (без платных
// сервисов с нашей стороны).

import Foundation
import VisionCore
import VisionDevEngine
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

public struct ImageGenRequest: Equatable, Sendable {
    public enum Style: String, CaseIterable, Codable, Sendable {
        case none = ""
        case photorealistic = "фотореализм, детализированное освещение"
        case cartoon = "мультяшный стиль, яркие цвета"
        case anime = "аниме, чистые линии"
        case oilPainting = "масляная живопись, мазки кисти"
        case pixelArt = "пиксель-арт, ретро"
        case threeD = "3D-рендер, объёмное освещение"
        case minimalist = "минимализм, плоский дизайн"

        public var label: String {
            switch self {
            case .none: return "Без стиля"
            case .photorealistic: return "Фотореализм"
            case .cartoon: return "Мультяшный"
            case .anime: return "Аниме"
            case .oilPainting: return "Масло"
            case .pixelArt: return "Пиксель-арт"
            case .threeD: return "3D"
            case .minimalist: return "Минимализм"
            }
        }
    }

    public var prompt: String
    public var style: Style
    public var variants: Int
    public var size: String

    public init(prompt: String, style: Style = .none, variants: Int = 1, size: String = "1024x1024") {
        self.prompt = prompt
        self.style = style
        self.variants = max(1, min(4, variants))
        self.size = size
    }

    /// Итоговый промпт для провайдера.
    public var styledPrompt: String {
        let base = prompt.trimmingCharacters(in: .whitespacesAndNewlines)
        guard style != .none else { return base }
        return "\(base), \(style.rawValue)"
    }
}

public struct GeneratedImage: Equatable, Sendable {
    public var data: Data
    public var mimeType: String
    public var prompt: String

    public init(data: Data, mimeType: String, prompt: String) {
        self.data = data
        self.mimeType = mimeType
        self.prompt = prompt
    }
}

public enum ImageCreatorError: Error, Equatable, CustomStringConvertible {
    case missingAPIKey
    case invalidResponse(String)
    case httpError(status: Int, message: String)
    case emptyResult

    public var description: String {
        switch self {
        case .missingAPIKey:
            return "Нет API-ключа генерации изображений — добавьте бесплатный ключ провайдера в настройках"
        case .invalidResponse(let d): return "Некорректный ответ провайдера: \(d)"
        case .httpError(let s, let m): return "Ошибка провайдера (\(s)): \(m)"
        case .emptyResult: return "Провайдер вернул ноль изображений"
        }
    }
}

/// Провайдер генерации (абстракция — поддерживает разные модели).
public protocol ImageGenerationDriver: Sendable {
    var displayName: String { get }
    func generate(_ request: ImageGenRequest) async throws -> [GeneratedImage]
}

/// OpenAI-совместимый драйвер: POST {base}/v1/images/generations
/// (b64_json ответ). Тот же стиль запросов, что у чат-драйверов.
public struct OpenAICompatibleImageDriver: ImageGenerationDriver {
    public let displayName: String
    private let baseURL: URL
    private let apiKey: String
    private let model: String
    private let session: URLSession

    public init(
        baseURL: URL,
        apiKey: String,
        model: String = "gpt-image-1",
        displayName: String = "OpenAI-совместимый",
        session: URLSession = .shared
    ) {
        self.baseURL = baseURL
        self.apiKey = apiKey
        self.model = model
        self.displayName = displayName
        self.session = session
    }

    struct WireRequest: Encodable {
        struct Prompt: Encodable { let prompt: String; let n: Int; let size: String }
        let model: String
        let prompt: String
        let n: Int
        let size: String
    }

    struct WireResponse: Decodable {
        struct Item: Decodable {
            let b64_json: String?
            let url: String?
        }
        let data: [Item]?
        struct APIError: Decodable { let error: ErrBody? }
        struct ErrBody: Decodable { let message: String? }
        let error: ErrBody?
    }

    /// Сборка HTTP-запроса (тестируется без сети).
    func makeURLRequest(_ request: ImageGenRequest) throws -> URLRequest {
        var urlRequest = URLRequest(url: baseURL.appendingPathComponent("v1/images/generations"))
        urlRequest.httpMethod = "POST"
        urlRequest.setValue("Bearer \(apiKey)", forHTTPHeaderField: "Authorization")
        urlRequest.setValue("application/json", forHTTPHeaderField: "Content-Type")
        let body = WireRequest(
            model: model,
            prompt: request.styledPrompt,
            n: request.variants,
            size: request.size
        )
        urlRequest.httpBody = try JSONEncoder().encode(body)
        return urlRequest
    }

    /// Разбор ответа провайдера (тестируется на фикстурах без сети).
    static func decodeImages(data: Data, statusCode: Int) throws -> [GeneratedImage] {
        if statusCode != 200 {
            let parsed = try? JSONDecoder().decode(WireResponse.self, from: data)
            let message = parsed?.error?.message
                ?? String(data: data.prefix(300), encoding: .utf8) ?? ""
            throw ImageCreatorError.httpError(status: statusCode, message: message)
        }
        let decoded: WireResponse
        do {
            decoded = try JSONDecoder().decode(WireResponse.self, from: data)
        } catch {
            throw ImageCreatorError.invalidResponse("\(error)")
        }
        guard let items = decoded.data, !items.isEmpty else {
            throw ImageCreatorError.emptyResult
        }
        var images: [GeneratedImage] = []
        for item in items {
            if let b64 = item.b64_json, let imageData = Data(base64Encoded: b64) {
                images.append(GeneratedImage(
                    data: imageData, mimeType: "image/png", prompt: ""
                ))
            }
        }
        guard !images.isEmpty else { throw ImageCreatorError.emptyResult }
        return images
    }

    public func generate(_ request: ImageGenRequest) async throws -> [GeneratedImage] {
        guard !apiKey.isEmpty else { throw ImageCreatorError.missingAPIKey }
        let urlRequest = try makeURLRequest(request)

        let (data, response) = try await session.data(for: urlRequest)
        guard let http = response as? HTTPURLResponse else {
            throw ImageCreatorError.invalidResponse("не HTTP")
        }
        var images = try Self.decodeImages(data: data, statusCode: http.statusCode)
        // Подстановка промпта (decodeImages работает без контекста).
        images = images.map { image in
            var copy = image
            copy.prompt = request.styledPrompt
            return copy
        }
        return images
    }
}

/// Хранилище сгенерированных изображений (изолированный каталог).
public final class ImageLibrary: @unchecked Sendable {
    private let root: URL
    private let fileManager = FileManager.default
    private let lock = NSLock()

    public init(root: URL) {
        self.root = root
    }

    public static func defaultRoot() -> URL {
        let base = FileManager.default.urls(
            for: .applicationSupportDirectory, in: .userDomainMask
        ).first ?? FileManager.default.temporaryDirectory
        return base.appendingPathComponent("VisionImages", isDirectory: true)
    }

    @discardableResult
    public func save(_ image: GeneratedImage, projectID: String) throws -> String {
        lock.lock()
        defer { lock.unlock() }
        let dir = root.appendingPathComponent(projectID, isDirectory: true)
        try fileManager.createDirectory(at: dir, withIntermediateDirectories: true)
        let name = "img-\(UUID().uuidString.prefix(8)).png"
        let url = dir.appendingPathComponent(name)
        do {
            try image.data.write(to: url, options: .atomic)
        } catch {
            throw CreatorError.ioFailure("Не удалось сохранить изображение: \(error)")
        }
        // Сопроводительный метаданный JSON.
        let meta: [String: String] = [
            "prompt": image.prompt,
            "mime": image.mimeType,
            "file": name,
        ]
        if let metaData = try? JSONSerialization.data(withJSONObject: meta, options: [.prettyPrinted]) {
            let metaURL = dir.appendingPathComponent("\(name).json")
            try? metaData.write(to: metaURL, options: .atomic)
        }
        return "\(projectID)/\(name)"
    }

    public func list(projectID: String) -> [String] {
        lock.lock()
        defer { lock.unlock() }
        let dir = root.appendingPathComponent(projectID, isDirectory: true)
        guard let items = try? fileManager.contentsOfDirectory(atPath: dir.path) else { return [] }
        return items.filter { $0.hasSuffix(".png") }.sorted()
    }

    public func loadImage(projectID: String, fileName: String) throws -> Data {
        guard !fileName.contains("/") && !fileName.contains("..") else {
            throw CreatorError.invalidPath(fileName)
        }
        let url = root.appendingPathComponent(projectID).appendingPathComponent(fileName)
        guard let data = try? Data(contentsOf: url) else {
            throw CreatorError.ioFailure("Изображение не найдено: \(fileName)")
        }
        return data
    }

    /// Экспорт: ZIP со всеми изображениями и метаданными.
    public func exportZip(projectID: String) throws -> Data {
        lock.lock()
        defer { lock.unlock() }
        let dir = root.appendingPathComponent(projectID, isDirectory: true)
        guard let items = try? fileManager.contentsOfDirectory(atPath: dir.path) else {
            throw CreatorError.projectNotFound(projectID)
        }
        var files: [(path: String, data: Data)] = []
        for name in items.sorted() {
            let url = dir.appendingPathComponent(name)
            guard let data = try? Data(contentsOf: url) else { continue }
            files.append((name, data))
        }
        guard !files.isEmpty else { throw CreatorError.projectNotFound(projectID) }
        return try VisionDevEngine.ZipArchive.entries(files: files)
    }
}

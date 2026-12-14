import Foundation
import Observation
import VisionCore

/// Логика экрана чата: история, отправка, потоковая генерация, выбор модели.
@MainActor
@Observable
final class ChatViewModel {
    private let router: ModelRouter
    private let settings: SettingsStore
    private let repo: ConversationRepository

    // Состояние UI
    var messages: [ChatMessage] = []
    var conversations: [Conversation] = []
    var input: String = ""
    var isStreaming = false
    var errorMessage: String?
    /// Накопленный текст текущего ответа (поток).
    var streamingText: String = ""
    var streamingDriverLabel: String?
    var selectedDriverID: String {
        didSet { settings.selectedDriverID = selectedDriverID }
    }

    private var currentConversationID: String?
    private var streamTask: Task<Void, Never>?
    private var didLoadHistory = false

    init(router: ModelRouter, settings: SettingsStore, conversations: ConversationRepository) {
        self.router = router
        self.settings = settings
        self.conversations = conversations
        self.selectedDriverID = settings.selectedDriverID
    }

    // MARK: - Модели

    struct DriverOption: Identifiable {
        let id: String
        let title: String
        let subtitle: String
        let enabled: Bool
    }

    var driverOptions: [DriverOption] {
        router.allAvailability().map { availability in
            let title = ProviderCatalog.displayName(driverID: availability.driverID)
            let subtitle: String
            if availability.enabled {
                if availability.driverID == ProviderCatalog.onDeviceDriverID {
                    subtitle = "Бесплатно · офлайн · приватно"
                } else if let preset = ProviderCatalog.preset(id: availability.driverID) {
                    subtitle = settings.resolvedModel(for: preset)
                } else {
                    subtitle = settings.customModel.isEmpty ? "Свой сервер" : settings.customModel
                }
            } else {
                subtitle = availability.reason ?? "Недоступно"
            }
            return DriverOption(id: availability.driverID, title: title, subtitle: subtitle, enabled: availability.enabled)
        }
    }

    /// Подпись активной модели для чипа в шапке чата.
    var selectedDriverChip: String {
        let id = selectedDriverID
        if id == ProviderCatalog.onDeviceDriverID {
            switch OnDeviceDriver.status() {
            case .available: return "Apple · на устройстве"
            case .unavailable: return "Apple · недоступна"
            }
        }
        if id == ProviderCatalog.customDriverID {
            let model = settings.customModel
            return model.isEmpty ? "Свой сервер · не настроен" : "Свой сервер · \(model)"
        }
        if let preset = ProviderCatalog.preset(id: id) {
            return "\(preset.name) · \(settings.resolvedModel(for: preset))"
        }
        return id
    }

    var canSend: Bool {
        !input.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && !isStreaming
    }

    // MARK: - Жизненный цикл

    func onAppear() {
        guard !didLoadHistory else { return }
        didLoadHistory = true
        reloadConversations()
        // Открываем последний диалог — история на месте после перезапуска
        if let latest = conversations.first {
            openConversation(id: latest.id)
        }
    }

    private func reloadConversations() {
        do {
            conversations = try repo.conversations()
        } catch {
            errorMessage = VisionError.wrap(error, provider: "хранение").localizedDescription
        }
    }

    // MARK: - Отправка

    func send() {
        let text = input.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !isStreaming else { return
        }
        input = ""
        errorMessage = nil

        do {
            if currentConversationID == nil {
                let title = String(text.prefix(40))
                let conversation = try repo.createConversation(title: title)
                currentConversationID = conversation.id
                conversations.insert(conversation, at: 0)
            }
            guard let conversationID = currentConversationID else { return }

            let userMessage = ChatMessage(conversationID: conversationID, role: .user, content: text)
            try repo.appendMessage(userMessage)
            messages.append(userMessage)
            startStream(conversationID: conversationID)
        } catch {
            errorMessage = VisionError.wrap(error, provider: "хранение").localizedDescription
        }
    }

    func stop() {
        streamTask?.cancel()
    }

    private func startStream(conversationID: String) {
        isStreaming = true
        streamingText = ""
        streamingDriverLabel = nil
        let history = messages

        streamTask = Task {
            var assistantID = UUID().uuidString
            var descriptor: ModelDescriptor?
            do {
                let driver = try router.makeSelectedDriver()
                descriptor = driver.descriptor
                streamingDriverLabel = driver.descriptor.chipLabel

                for try await event in driver.stream(history: history, systemPrompt: nil) {
                    switch event {
                    case .started(let startedDescriptor):
                        descriptor = startedDescriptor
                        streamingDriverLabel = startedDescriptor.chipLabel
                    case .delta(let piece):
                        streamingText += piece
                    case .finished:
                        break
                    }
                }
                try persistAssistant(
                    id: assistantID,
                    conversationID: conversationID,
                    content: streamingText,
                    descriptor: descriptor
                )
                streamingText = ""
            } catch {
                let visionError = VisionError.wrap(error, provider: "модель")
                let partial = streamingText
                if visionError == .cancelled {
                    // Прерывание: сохраняем то, что успело появиться, — честно и без потерь.
                    if !partial.isEmpty {
                        try? persistAssistant(
                            id: assistantID,
                            conversationID: conversationID,
                            content: partial + "\n\n[остановлено пользователем]",
                            descriptor: descriptor
                        )
                    }
                    streamingText = ""
                } else {
                    streamingText = ""
                    errorMessage = visionError.localizedDescription
                }
            }
            isStreaming = false
            streamingDriverLabel = nil
        }
    }

    private func persistAssistant(
        id: String,
        conversationID: String,
        content: String,
        descriptor: ModelDescriptor?
    ) throws {
        guard !content.isEmpty else { return }
        let message = ChatMessage(
            id: id,
            conversationID: conversationID,
            role: .assistant,
            content: content,
            driverID: descriptor?.driverID,
            modelName: descriptor?.modelName
        )
        try repo.appendMessage(message)
        messages.append(message)
    }

    // MARK: - Диалоги

    func newConversation() {
        streamTask?.cancel()
        currentConversationID = nil
        messages = []
        streamingText = ""
        errorMessage = nil
        isStreaming = false
    }

    func selectConversation(_ conversation: Conversation) {
        guard conversation.id != currentConversationID else { return }
        streamTask?.cancel()
        openConversation(id: conversation.id)
    }

    private func openConversation(id: String) {
        do {
            messages = try repo.messages(conversationID: id)
            currentConversationID = id
            streamingText = ""
            errorMessage = nil
        } catch {
            errorMessage = VisionError.wrap(error, provider: "хранение").localizedDescription
        }
    }

    func deleteConversation(_ conversation: Conversation) {
        do {
            try repo.deleteConversation(id: conversation.id)
            conversations.removeAll { $0.id == conversation.id }
            if currentConversationID == conversation.id {
                streamTask?.cancel()
                if let next = conversations.first {
                    openConversation(id: next.id)
                } else {
                    currentConversationID = nil
                    messages = []
                }
            }
        } catch {
            errorMessage = VisionError.wrap(error, provider: "хранение").localizedDescription
        }
    }
}

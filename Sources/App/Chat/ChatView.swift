import SwiftUI
import VisionCore

/// Экран чата: история, потоковые ответы, переключатель модели, честные ошибки.
struct ChatView: View {
    @Environment(AppModel.self) private var app
    @State private var chat: ChatViewModel?

    var body: some View {
        Group {
            if let chat {
                ChatScreen(chat: chat)
            } else {
                ZStack {
                    DesignSystem.backgroundGradient.ignoresSafeArea()
                    ProgressView("Подготовка чата…")
                        .tint(DesignSystem.accent)
                }
            }
        }
        .onAppear {
            if chat == nil {
                let viewModel = ChatViewModel(
                    router: app.router,
                    settings: app.settings,
                    conversations: app.conversations,
                    memory: app.memory,
                    tts: app.tts
                )
                chat = viewModel
                viewModel.onAppear()
            }
        }
    }
}

private struct ChatScreen: View {
    @Environment(AppModel.self) private var app
    @Bindable var chat: ChatViewModel
    @State private var showConversationMenu = false
    @State private var showModelMenu = false

    private var scrollAnchor: String {
        chat.isStreaming && !chat.streamingText.isEmpty ? "streaming" : (chat.messages.last?.id ?? "bottom")
    }

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                messageList
                if let error = chat.errorMessage {
                    errorBanner(error)
                }
                inputBar
            }
            .background(DesignSystem.backgroundGradient.ignoresSafeArea())
            .navigationTitle("VISION AI")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) { conversationMenu }
                ToolbarItem(placement: .topBarTrailing) { modelMenu }
            }
            .onChange(of: app.speech.transcript) {
                // Живой голосовой ввод: распознанный текст попадает в поле ввода.
                if app.speech.isListening {
                    chat.input = app.speech.transcript
                }
            }
            .onChange(of: app.pendingVoiceText) { _, newValue in
                // Вставка из экрана «Голос».
                if let text = newValue, !text.isEmpty {
                    chat.insertVoiceText(text)
                    app.pendingVoiceText = nil
                }
            }
        }
    }

    // MARK: - Список сообщений

    private var messageList: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(spacing: DesignSystem.spacing) {
                    if chat.messages.isEmpty && chat.streamingText.isEmpty {
                        emptyState
                    }

                    ForEach(chat.messages) { message in
                        MessageBubbleView(message: message)
                            .id(message.id)
                    }

                    if !chat.streamingText.isEmpty {
                        MessageBubbleView(
                            message: ChatMessage(
                                conversationID: chat.messages.first?.conversationID ?? "",
                                role: .assistant,
                                content: chat.streamingText
                            ),
                            isStreaming: true
                        )
                        .id("streaming")
                    }

                    Color.clear.frame(height: 1).id("bottom")
                }
                .padding(.horizontal)
                .padding(.top, 8)
                .padding(.bottom, 4)
            }
            .scrollDismissesKeyboard(.interactively)
            .onChange(of: chat.messages.count) {
                withAnimation(.easeOut(duration: 0.25)) {
                    proxy.scrollTo(scrollAnchor, anchor: .bottom)
                }
            }
            .onChange(of: chat.streamingText) {
                proxy.scrollTo(scrollAnchor, anchor: .bottom)
            }
        }
    }

    private var emptyState: some View {
        VStack(spacing: 12) {
            Image(systemName: "sparkles")
                .font(.system(size: 44, weight: .light))
                .foregroundStyle(DesignSystem.headerGradient)
            Text("VISION AI слушает")
                .font(.headline)
                .foregroundStyle(DesignSystem.textPrimary)
            Text("Задайте вопрос или опишите задачу.\nАктивная модель — чип в правом верхнем углу.")
                .font(.subheadline)
                .foregroundStyle(DesignSystem.textSecondary)
                .multilineTextAlignment(.center)
        }
        .padding(.vertical, 60)
        .frame(maxWidth: .infinity)
    }

    // MARK: - Ошибка

    private func errorBanner(_ text: String) -> some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: "exclamationmark.triangle.fill")
                .foregroundStyle(DesignSystem.warning)
            Text(text)
                .font(.footnote)
                .foregroundStyle(DesignSystem.textPrimary)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 4)
            Button {
                chat.errorMessage = nil
            } label: {
                Image(systemName: "xmark")
                    .font(.caption.bold())
                    .foregroundStyle(DesignSystem.textSecondary)
            }
        }
        .padding(10)
        .background(DesignSystem.warning.opacity(0.12), in: RoundedRectangle(cornerRadius: DesignSystem.smallCornerRadius))
        .padding(.horizontal)
        .padding(.bottom, 6)
    }

    // MARK: - Ввод

    private var inputBar: some View {
        VStack(spacing: 6) {
            if let reason = app.speech.unavailableReason {
                Text(reason)
                    .font(.caption2)
                    .foregroundStyle(DesignSystem.warning)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal)
            } else if app.speech.isListening {
                Text("Слушаю… говорите")
                    .font(.caption2.weight(.semibold))
                    .foregroundStyle(DesignSystem.success)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal)
            }

            HStack(alignment: .bottom, spacing: 10) {
                micButton

                TextField("Сообщение или задача…", text: $chat.input, axis: .vertical)
                .lineLimit(1...5)
                .padding(.horizontal, 14)
                .padding(.vertical, 10)
                .background(DesignSystem.surface, in: RoundedRectangle(cornerRadius: DesignSystem.cornerRadius))
                .foregroundStyle(DesignSystem.textPrimary)
                .submitLabel(.send)
                .onSubmit { chat.send() }

            Button {
                if chat.isStreaming {
                    chat.stop()
                } else {
                    chat.send()
                }
            } label: {
                ZStack {
                    Circle()
                        .fill(
                            chat.canSend || chat.isStreaming
                                ? AnyShapeStyle(DesignSystem.buttonGradient)
                                : AnyShapeStyle(DesignSystem.surfaceRaised)
                        )
                        .frame(width: 44, height: 44)
                        .shadow(
                            color: chat.canSend || chat.isStreaming ? DesignSystem.accent.opacity(0.45) : .clear,
                            radius: 8
                        )
                    if chat.isStreaming {
                        Image(systemName: "stop.fill")
                            .font(.system(size: 15, weight: .bold))
                            .foregroundStyle(.white)
                    } else {
                        Image(systemName: "arrow.up")
                            .font(.system(size: 18, weight: .bold))
                            .foregroundStyle(.white)
                            .opacity(chat.canSend ? 1 : 0.4)
                    }
                }
            }
            .disabled(!chat.canSend && !chat.isStreaming)
            }
            .padding(.horizontal)
            .padding(.vertical, 10)
            .background(DesignSystem.surface.opacity(0.6))
        }
    }

    /// Кнопка голосового ввода: тап — начать/остановить; текст приходит в поле ввода.
    private var micButton: some View {
        Button {
            app.speech.toggle()
        } label: {
            ZStack {
                Circle()
                    .fill(
                        app.speech.isListening
                            ? DesignSystem.warning.opacity(0.25)
                            : DesignSystem.surfaceRaised
                    )
                    .frame(width: 44, height: 44)
                if app.speech.isListening {
                    Image(systemName: "waveform")
                        .font(.system(size: 16, weight: .semibold))
                        .foregroundStyle(DesignSystem.warning)
                } else {
                    Image(systemName: "mic.fill")
                        .font(.system(size: 16, weight: .semibold))
                        .foregroundStyle(DesignSystem.textSecondary)
                }
            }
        }
        .accessibilityLabel(app.speech.isListening ? "Остановить голосовой ввод" : "Голосовой ввод")
    }

    // MARK: - Меню

    private var conversationMenu: some View {
        Menu {
            Button {
                chat.newConversation()
            } label: {
                Label("Новый диалог", systemImage: "plus")
            }
            if !chat.conversations.isEmpty {
                Divider()
                ForEach(chat.conversations) { conversation in
                    Button {
                        chat.selectConversation(conversation)
                    } label: {
                        Label(conversation.title, systemImage: "bubble.left")
                    }
                }
                Divider()
                ForEach(chat.conversations) { conversation in
                    Button(role: .destructive) {
                        chat.deleteConversation(conversation)
                    } label: {
                        Label("Удалить «\(conversation.title)»", systemImage: "trash")
                    }
                }
            }
        } label: {
            Image(systemName: "line.3.horizontal")
                .foregroundStyle(DesignSystem.textPrimary)
        }
    }

    private var modelMenu: some View {
        Menu {
            ForEach(chat.driverOptions) { option in
                Button {
                    chat.selectedDriverID = option.id
                } label: {
                    if option.id == chat.selectedDriverID {
                        Label(option.title, systemImage: "checkmark.circle.fill")
                    } else {
                        Text(option.title)
                    }
                }
                .disabled(!option.enabled && option.id != chat.selectedDriverID)
            }
        } label: {
            HStack(spacing: 6) {
                Circle()
                    .fill(chipColor)
                    .frame(width: 7, height: 7)
                Text(chat.selectedDriverChip)
                    .font(.caption2.weight(.semibold))
                    .lineLimit(1)
                    .foregroundStyle(DesignSystem.textPrimary)
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 5)
            .background(DesignSystem.surfaceRaised, in: Capsule())
        }
    }

    private var chipColor: Color {
        if chat.selectedDriverID == ProviderCatalog.onDeviceDriverID {
            switch OnDeviceDriver.status() {
            case .available: return DesignSystem.success
            case .unavailable: return DesignSystem.warning
            }
        }
        return DesignSystem.accent
    }
}

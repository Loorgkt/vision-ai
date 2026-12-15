import SwiftUI
import VisionCore

/// Этап 2: голосовое общение — реальный голосовой ввод (SFSpeechRecognizer)
/// и озвучка ответов (AVSpeechSynthesizer). Все состояния честные, без имитаций.
struct VoiceView: View {
    @Environment(AppModel.self) private var app

    var body: some View {
        NavigationStack {
            Form {
                listeningSection
                transcriptSection
                speechSection
                aboutSection
            }
            .scrollContentBackground(.hidden)
            .background(DesignSystem.backgroundGradient.ignoresSafeArea())
            .navigationTitle("Голос")
            .onAppear {
                // Озвучка и настройка — из общего состояния приложения.
            }
        }
    }

    // MARK: - Голосовой ввод

    private var listeningSection: some View {
        Section {
            HStack {
                Spacer()
                Button {
                    app.speech.toggle()
                } label: {
                    VStack(spacing: 10) {
                        Image(systemName: app.speech.isListening ? "stop.circle.fill" : "mic.circle.fill")
                            .font(.system(size: 64, weight: .light))
                            .foregroundStyle(
                                app.speech.isListening
                                    ? AnyShapeStyle(DesignSystem.warning)
                                    : AnyShapeStyle(DesignSystem.headerGradient)
                            )
                        Text(listenButtonTitle)
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(DesignSystem.textPrimary)
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 12)
                }
                .buttonStyle(.plain)
                Spacer()
            }

            if let reason = app.speech.unavailableReason {
                Label(reason, systemImage: "exclamationmark.triangle.fill")
                    .font(.caption)
                    .foregroundStyle(DesignSystem.warning)
                    .fixedSize(horizontal: false, vertical: true)
            } else if app.speech.isListening {
                Label("Слушаю… говорите", systemImage: "waveform")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(DesignSystem.success)
            }
        } header: {
            Text("Голосовой ввод")
        } footer: {
            Text("Распознавание речи выполняется системным движком Apple на iPhone. Разрешения на микрофон и распознавание запрашиваются один раз; при отказе кнопка честно сообщит причину.")
        }
        .listRowBackground(DesignSystem.surface)
    }

    private var transcriptSection: some View {
        Section("Распознанный текст") {
            if app.speech.transcript.isEmpty {
                Text("Пока ничего не распознано.")
                    .font(.subheadline)
                    .foregroundStyle(DesignSystem.textSecondary)
            } else {
                Text(app.speech.transcript)
                    .font(.body)
                    .foregroundStyle(DesignSystem.textPrimary)
                    .fixedSize(horizontal: false, vertical: true)
            }

            HStack(spacing: 12) {
                Button {
                    app.pendingVoiceText = app.speech.transcript
                    app.speech.clearTranscript()
                } label: {
                    Label("Вставить в чат", systemImage: "bubble.left.and.bubble.right")
                }
                .buttonStyle(.borderedProminent)
                .tint(DesignSystem.accent)
                .disabled(app.speech.transcript.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)

                Button {
                    app.speech.clearTranscript()
                } label: {
                    Label("Очистить", systemImage: "xmark")
                }
                .buttonStyle(.bordered)
                .tint(DesignSystem.accent2)
                .disabled(app.speech.transcript.isEmpty)
            }
            .font(.subheadline)
        }
        .listRowBackground(DesignSystem.surface)
    }

    // MARK: - Озвучка

    private var speechSection: some View {
        Section {
            Toggle("Озвучивать ответы", isOn: Binding(
                get: { app.tts.isEnabled },
                set: { app.tts.isEnabled = $0 }
            ))

            VStack(alignment: .leading, spacing: 6) {
                HStack {
                    Text("Скорость речи")
                        .font(.subheadline)
                    Spacer()
                    Text(speedLabel)
                        .font(.caption)
                        .foregroundStyle(DesignSystem.textSecondary)
                }
                Slider(
                    value: Binding(
                        get: { app.tts.rate },
                        set: { app.tts.rate = $0 }
                    ),
                    in: 0.25...0.75
                )
                .tint(DesignSystem.accent)
                .disabled(!app.tts.isEnabled)
            }

            HStack(spacing: 12) {
                Button {
                    app.tts.speak("Привет! Я VISION AI, голосовой помощник. Готов отвечать на ваши вопросы.")
                } label: {
                    Label("Проверить голос", systemImage: "speaker.wave.2.fill")
                }
                .buttonStyle(.borderedProminent)
                .tint(DesignSystem.accent)
                .disabled(!app.tts.isEnabled)

                if app.tts.isSpeaking {
                    Button {
                        app.tts.stop()
                    } label: {
                        Label("Стоп", systemImage: "stop.fill")
                    }
                    .buttonStyle(.bordered)
                    .tint(DesignSystem.warning)
                }
            }
            .font(.subheadline)
        } header: {
            Text("Озвучка ответов")
        } footer: {
            Text("Ответы ассистента озвучиваются встроенным синтезом голоса iOS — работает офлайн и бесплатно. Выключено по умолчанию.")
        }
        .listRowBackground(DesignSystem.surface)
    }

    private var aboutSection: some View {
        Section("Как это работает") {
            Text("• Голосовой ввод превращает речь в текст сообщения — его можно проверить и отредактировать перед отправкой.\n• Озвучка читает ответы выбранной модели.\n• Обе функции используют только системные сервисы Apple: ничего не отправляется на сторонние голосовые серверы.")
                .font(.caption)
                .foregroundStyle(DesignSystem.textSecondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .listRowBackground(DesignSystem.surface)
    }

    private var listenButtonTitle: String {
        if app.speech.isListening { return "Остановить" }
        if app.speech.unavailableReason != nil { return "Недоступно" }
        return "Нажмите и говорите"
    }

    private var speedLabel: String {
        switch app.tts.rate {
        case ..<0.35: return "Медленно"
        case ..<0.6: return "Обычно"
        default: return "Быстро"
        }
    }
}
